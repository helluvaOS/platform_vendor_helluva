#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check a finished build before a flash or a release, and print one table.

Run it at the top of the source tree. TARGET_FILES is the directory below
obj/PACKAGING/target_files_intermediates, or a target-files zip. The script writes only to a
temporary directory.

    check_build.py [--release] [--ota OTA.zip] TARGET_FILES

--release also requires the user variant and private keys. The exit status is 1 if a check fails. A
check that cannot run fails too; SKIP is only for a check that does not apply to this build.

The AVB keys are not a part of the check: a release keeps the AVB configuration of the build.
"""
import argparse
import base64
import collections
import concurrent.futures
import datetime
import functools
import os
import pathlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

PARTITIONS = ("SYSTEM", "SYSTEM_EXT", "PRODUCT", "VENDOR", "ODM")
BUILD_PROPS = {"SYSTEM": "build.prop", "SYSTEM_EXT": "etc/build.prop", "PRODUCT": "etc/build.prop",
               "VENDOR": "build.prop", "ODM": "etc/build.prop"}
ANDROID = "{http://schemas.android.com/apk/res/android}"
KEYS = "build/make/target/product/security"
# A device can start USB in recovery with a domain <device>_recovery_setup. It may be permissive in a debug build,
# because a missing rule must not stop the repair of a device.
RECOVERY_SETUP = "_recovery_setup"
# CTS updates this module, so each device has it with the public test key, also a Pixel. apexd accepts only the
# versions with a hash in the installed module (system/apex/apexd/apex_shim.cpp), so nobody can use the key.
PUBLIC_BY_DESIGN = "com.android.apex.cts.shim.apex"
# su is permissive in each debug build of AOSP. The others are the test domains of Qualcomm.
DEBUG_PERMISSIVE = {"su", "aoncameraservice_app", "qti-testscripts", "vendor-qti-testscripts",
                    "vendor_cta_app", "vendor_hal_debugutils_default", "vendor_logkit_app", "vendor_pdt_app"}

# Network adb, no SELinux, or a false boot state
DEBUG_INIT = (r"service\.adb\.tcp\.port|setenforce|setprop ro\.(?:debuggable|adb\.secure|secure)\b"
              r"|setprop ro\.boot\.(?:verifiedbootstate|veritymode|flash\.locked|vbmeta\.\w+)")

# The SELinux domain of these users depends on the signature of the app (system/sepolicy/private/seapp_contexts).
SIGNER_LABELS = {"android.uid.system": {"platform"}, "android.uid.bluetooth": {"bluetooth"},
                 "android.uid.networkstack": {"network_stack"}, "android.uid.nfc": {"nfc", "platform"}}

# The framework names these apps, and they come with the system modules. system_server stops at each start if the image does
# not have the metadata package (ModuleInfoProvider.java).
MODULE_APPS = ("config_defaultModuleMetadataProvider", "config_defaultCaptivePortalLoginPackageName",
               "config_incidentReportApproverPackage", "config_servicesExtensionPackage")


class Skip(Exception):
    """The check does not apply to this build."""


class Result(collections.namedtuple("Result", "summary problems")):
    pass


def read_props(path):
    lines = path.read_text(errors="replace").splitlines() if path.is_file() else []
    props = {}
    for line in lines:
        if "=" in line and not line.lstrip().startswith("#"):
            name, value = line.split("=", 1)
            props[name.strip().removesuffix("?")] = value.strip()
    return props


def certificates(path):
    """Return the DER certificates in the signing block of an APK or APEX (schemes v2, v3 and v3.1)."""
    with open(path, "rb") as f:
        size = f.seek(0, 2)
        f.seek(max(0, size - 65557))
        tail = f.read()
        end = tail.rfind(b"PK\5\6")
        if end < 0:
            return []
        directory = struct.unpack_from("<I", tail, end + 16)[0]
        f.seek(max(0, directory - 24))
        footer = f.read(24)
        if footer[8:] != b"APK Sig Block 42":
            return []
        length = struct.unpack("<Q", footer[:8])[0]
        f.seek(directory - length)
        block = f.read(length - 24)

    def chunk(data):
        n = struct.unpack_from("<I", data)[0]
        return data[4:4 + n], data[4 + n:]

    found = []
    while len(block) >= 12:
        n, scheme = struct.unpack_from("<QI", block)
        value, block = block[12:8 + n], block[8 + n:]
        if scheme in (0x7109871A, 0xF05368C0, 0x1B93AD61):
            signers = chunk(value)[0]
            while signers:
                signer, signers = chunk(signers)
                signed, _ = chunk(signer)
                _, rest = chunk(signed)
                certs, _ = chunk(rest)
                while certs:
                    cert, certs = chunk(certs)
                    found.append(cert)
    return found


def pem_to_der(path):
    body = re.search(r"-----BEGIN CERTIFICATE-----(.*?)-----END", path.read_text(), re.S)
    return base64.b64decode(body[1])


def image_size(path):
    """Return the size of the image on the device. A sparse image is smaller on the disk."""
    with open(path, "rb") as f:
        header = f.read(28)
    if len(header) == 28 and struct.unpack_from("<I", header)[0] == 0xED26FF3A:
        block, blocks = struct.unpack_from("<II", header, 12)
        return block * blocks
    return path.stat().st_size


class Build:
    def __init__(self, root, tree, host, work, release=False, ota=None, out=None):
        self.root, self.tree, self.host, self.work = root, tree, host, work
        self.out = out or tree / "out"
        self.release, self.ota = release, ota
        self.props = {p: read_props(root / p / name) for p, name in BUILD_PROPS.items()}
        self.misc = read_props(root / "META/misc_info.txt")
        self.variant = self.props["SYSTEM"].get("ro.system.build.type", "unknown")
        self.user = release or self.variant == "user"

    def run(self, *command, check=True):
        done = subprocess.run([str(c) for c in command], capture_output=True, text=True, cwd=self.tree)
        if check and done.returncode:
            raise RuntimeError(f"{pathlib.Path(str(command[0])).name}: {(done.stderr or done.stdout).strip()[-400:]}")
        return done

    def files(self, pattern, partitions=PARTITIONS):
        return sorted(p for part in partitions for p in (self.root / part).glob(pattern) if p.is_file())

    def name(self, path):
        return str(path.relative_to(self.root))

    @functools.cached_property
    def apks(self):
        """Return the output of "aapt2 dump badging" for each APK outside of the APEX files."""
        paths = self.files("*app/**/*.apk") + self.files("framework/*.apk") + self.files("overlay/**/*.apk")

        def badging(path):
            return self.run(self.host / "aapt2", "dump", "badging", path, check=False).stdout
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            return dict(zip(paths, pool.map(badging, paths)))

    def package(self, path):
        found = re.search(r"^package: name='([^']+)'", self.apks[path], re.M)
        return found and found[1]


def script(build, path, *arguments):
    """Run a check that exists as a script. Its last lines are the problems."""
    done = build.run(sys.executable, path, *arguments, check=False)
    lines = (done.stdout + done.stderr).strip().splitlines()
    if done.returncode == 0:
        return Result(lines[-1] if lines else "no output", [])
    lines = [line for line in lines if not line.startswith("expected: ")]
    return Result(f"exit status {done.returncode}", lines[-20:] or ["no output"])


def device_script(build, name):
    """Run a check of the device tree. It expects the names of the product directory."""
    device = build.props["PRODUCT"].get("ro.product.product.device")
    found = sorted((build.tree / "device").glob(f"*/{device}/tools/{name}"))
    if not found:
        raise Skip(f"the device tree of {device} has no {name}")
    view = build.work / "view"
    view.mkdir(exist_ok=True)
    for part in PARTITIONS:
        link = view / part.lower()
        if not link.is_symlink():
            link.symlink_to((build.root / part).resolve())
    return script(build, found[0], view)


def check_libraries(build):
    return device_script(build, "check_image_libraries.py")


def check_vendor_files(build):
    return device_script(build, "check_vendor_files.py")


def check_recovery(build):
    """Recovery starts USB with scripts of the device, and SELinux can stop them without an error of the build."""
    ramdisk = build.root / "RECOVERY/RAMDISK"
    if not ramdisk.is_dir():
        raise Skip("the build has no recovery image")
    device = build.props["PRODUCT"].get("ro.product.product.device")
    found = sorted((build.tree / "device").glob(f"*/{device}/tools/check_recovery_services.py"))
    if not found:
        raise Skip(f"the device tree of {device} has no check_recovery_services.py")
    name = "recovery_sepolicy.cil"
    cil = build.out / "soong/.intermediates/system/sepolicy" / name / "android_common" / device / name
    return script(build, found[0], ramdisk, cil, build.host)


def check_vintf(build):
    done = build.run(build.host / "check_target_files_vintf", "-v", build.root, check=False)
    lines = (done.stdout + done.stderr).strip().splitlines()
    if done.returncode:
        bad = [re.sub(r"\x1b\[\d*m", "", line) for line in lines if re.search("ERROR|Error:|Exception", line)]
        return Result("the framework and the vendor do not match", bad[-10:] or lines[-10:])
    return Result("the framework, vendor and kernel match", [])


def privileged_permissions(manifest):
    root = ET.parse(manifest).getroot()
    return {p.get(ANDROID + "name") for p in root.iter("permission")
            if "privileged" in p.get(ANDROID + "protectionLevel", "")}


def check_privapp(build):
    """PermissionPolicy.kt reads the allowlist of the partition of the app, also for a platform app."""
    privileged = privileged_permissions(build.tree / "frameworks/base/core/res/AndroidManifest.xml")
    problems, allowed, count = [], collections.defaultdict(set), 0
    side = {"ODM": "VENDOR"}
    for path in build.files("etc/permissions/*.xml") + build.files("etc/sysconfig/*.xml"):
        part = path.relative_to(build.root).parts[0]
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError as error:
            problems.append(f"{build.name(path)}: {error}")
            continue
        for entry in root.iter("privapp-permissions"):
            allowed[side.get(part, part), entry.get("package")] |= {p.get("name") for p in entry}
    for path in build.apks:
        parts = path.relative_to(build.root).parts
        if parts[1] != "priv-app":
            continue
        count += 1
        package = build.package(path)
        if not package:
            problems.append(f"{build.name(path)}: aapt2 cannot read it")
            continue
        # A permission with maxSdkVersion is for older releases.
        wanted = set(re.findall(r"^uses-permission: name='([^']+)'$", build.apks[path], re.M)) & privileged
        missing = wanted - allowed[side.get(parts[0], parts[0]), package]
        if missing:
            problems.append(f"{package} ({parts[0].lower()}): " + ", ".join(sorted(m.split(".")[-1] for m in missing)))
    if not count:
        problems.append("no privileged app found")
    mode = [p["ro.control_privapp_permissions"] for p in build.props.values() if "ro.control_privapp_permissions" in p]
    text = f"{count} privileged apps"
    if mode == ["log"] and not build.user:
        # A debug build can report the missing entries first. The user variant must enforce.
        text += ", Android only logs a missing entry"
    elif mode != ["enforce"]:
        problems.append(f"ro.control_privapp_permissions is {mode or 'not set'}, so Android ignores the allowlist")
    return Result(text, problems)


def check_gms(build):
    path = build.tree / "vendor/gms/check_gms.py"
    if not (build.tree / "vendor/gms").is_dir():
        raise Skip("the tree has no vendor/gms")
    return script(build, path, "--aapt2", build.host / "aapt2")


def permitted_domains(build):
    """The domains that may be permissive. The user variant has none."""
    if build.user:
        return set()
    return DEBUG_PERMISSIVE | {build.props["PRODUCT"].get("ro.product.product.device", "") + RECOVERY_SETUP}


def unknown_labels(build, policy):
    """Return the services with a domain that the policy does not have. init cannot start them."""
    data, problems = policy.read_bytes(), []
    for path in build.files("etc/init/**/*.rc"):
        for service in re.split(r"^(?=service\s)", path.read_text(errors="replace"), flags=re.M)[1:]:
            label = re.search(r"^\s+seclabel\s+u:r:(\w+):s0", service, re.M)
            if not label:
                continue
            # A type in the policy: the length of the name, three numbers, the name (policydb.c, type_read).
            name = label[1].encode()
            if not re.search(re.escape(struct.pack("<I", len(name))) + b".{12}" + re.escape(name), data, re.S):
                problems.append(f"{build.name(path)}: {service.split()[1]} has the unknown domain {label[1]}")
    return problems


def check_sepolicy(build):
    problems = []
    policies = [p for p in (build.root / "ODM/etc/selinux/precompiled_sepolicy",
                            build.root / "VENDOR/etc/selinux/precompiled_sepolicy") if p.is_file()]
    if not policies:
        return Result("no policy", ["the image has no precompiled_sepolicy"])
    recovery = build.root / "RECOVERY/RAMDISK/sepolicy"
    problems += unknown_labels(build, policies[0])
    permitted = permitted_domains(build)
    for policy in [*policies, *([recovery] if recovery.is_file() else [])]:
        domains = set(build.run(build.host / "sepolicy-analyze", policy, "permissive").stdout.split())
        if domains - permitted:
            problems.append(f"{build.name(policy)}: permissive {', '.join(sorted(domains - permitted))}")
    if not build.user:
        return Result("permissive domains; the neverallow rules are for user", problems)
    # The rules of the build are for the user variant, as in CTS.
    name = "sepolicy_neverallows.sepolicy_analyze.conf"
    rules = build.out / "soong/.intermediates/system/sepolicy" / name / "android_common" / name
    if not rules.is_file():
        return Result("neverallow did not run", [*problems, f"{rules} is missing"])
    done = build.run(build.host / "sepolicy-analyze", policies[0], "neverallow", "-w", "-f", rules, check=False)
    if done.returncode:
        problems += (done.stdout + done.stderr).strip().splitlines()[-10:]
    return Result("permissive domains and neverallow rules", problems)


def public_keys(build):
    """Return the certificates and APEX keys that anybody can sign with."""
    certs = {pem_to_der(p): p.name for p in (build.tree / KEYS).glob("*.x509.pem")}
    apex = {}
    for line in (build.root / "META/apexkeys.txt").read_text().splitlines():
        fields = dict(re.findall(r'(\w+)="([^"]*)"', line))
        for field, store, read in (("container_certificate", certs, pem_to_der),
                                   ("public_key", apex, pathlib.Path.read_bytes)):
            path = build.tree / fields.get(field, "PRESIGNED")
            if path.is_file():
                store[read(path)] = path.name
    return certs, apex


def check_keys(build):
    if not build.release:
        raise Skip("only with --release")
    certs, apex_keys = public_keys(build)
    problems = [] if certs else [f"no public keys in {KEYS} to compare"]
    signed = [*build.apks, *build.files("apex/*.*apex")]
    unsigned = []
    for path in signed:
        found = certificates(path)
        if not found:
            unsigned.append(build.name(path))
        if path.name != PUBLIC_BY_DESIGN:
            problems += sorted({f"{build.name(path)}: {certs[c]}" for c in found if c in certs})
        if path.suffix in (".apex", ".capex"):
            with zipfile.ZipFile(path) as package:
                key = package.read("apex_pubkey")
            if key in apex_keys:
                problems.append(f"{build.name(path)}: payload key {apex_keys[key]}")
    if unsigned:
        problems.append(f"no v2 or v3 signature: {', '.join(unsigned)}")
    stores = [build.root / "SYSTEM/etc/security/otacerts.zip",
              build.root / "RECOVERY/RAMDISK/system/etc/security/otacerts.zip"]
    for store in stores:
        if not store.is_file():
            problems.append(f"{build.name(store)} is missing")
            continue
        with zipfile.ZipFile(store) as package:
            for name in package.namelist():
                target = build.work / "otacert.pem"
                target.write_bytes(package.read(name))
                if pem_to_der(target) in certs:
                    problems.append(f"{build.name(store)}: {certs[pem_to_der(target)]}")
    for path in build.files("etc/selinux/*mac_permissions.xml"):
        text = path.read_text().lower()
        problems += [f"{build.name(path)}: {name}" for der, name in certs.items() if der.hex() in text]
    for part, props in build.props.items():
        tags = props.get(f"ro.{part.lower()}.build.tags")
        if tags != "release-keys":
            problems.append(f"{part.lower()}: build tags are {tags}")
    return Result(f"{len(signed)} packages, {len(certs)} public certificates", problems)


def check_debug(build):
    if not build.user:
        raise Skip(f"the variant is {build.variant}")
    merged = {k: v for part in PARTITIONS for k, v in build.props[part].items()}
    problems = [f"{name} is {merged.get(name)}, not {value}" for name, value in
                (("ro.debuggable", "0"), ("ro.secure", "1"), ("ro.adb.secure", "1")) if merged.get(name) != value]
    problems += [f"{part.lower()}: the variant is {props.get(f'ro.{part.lower()}.build.type')}"
                 for part, props in build.props.items() if props.get(f"ro.{part.lower()}.build.type") != "user"]
    if "adb" in merged.get("persist.sys.usb.config", ""):
        problems.append("persist.sys.usb.config starts adb")
    for part in (*PARTITIONS, "ROOT", "INIT_BOOT", "VENDOR_BOOT", "RECOVERY"):
        for path in (build.root / part).rglob("*"):
            if path.name in ("su", "adb_keys", "force_debuggable") and path.is_file():
                problems.append(f"{build.name(path)} is in the image")
            elif path.suffix == ".rc" and path.is_file():
                text = re.sub(r"^\s*#.*", "", path.read_text(errors="replace"), flags=re.M)
                problems += [f"{build.name(path)}: {word}" for word in sorted(set(re.findall(DEBUG_INIT, text)))]
    for path in [p for part in ("BOOT", "VENDOR_BOOT") for p in (build.root / part).glob("*") if p.is_file()]:
        if re.search("cmdline|bootconfig", path.name) and re.search(
                r"selinux=permissive|enforcing=0|verifiedbootstate", path.read_text(errors="replace")):
            problems.append(f"{build.name(path)} changes the SELinux mode or the boot state")
    for path, badging in build.apks.items():
        if re.search(r"^application-debuggable", badging, re.M):
            problems.append(f"{build.name(path)}: debuggable")
    return Result("properties, init files, su, adb keys, apps", problems)


def check_ota(build):
    if not build.ota:
        if build.release:
            return Result("no package", ["--release needs --ota"])
        raise Skip("no --ota")
    with zipfile.ZipFile(build.ota) as package:
        names = set(package.namelist())
        data = dict(line.split("=", 1) for line in
                    package.read("META-INF/com/android/metadata").decode().splitlines() if "=" in line)
        payload = dict(line.split("=", 1) for line in
                       package.read("payload_properties.txt").decode().splitlines() if "=" in line)
    product = build.props["PRODUCT"]
    expected = {
        "ota-type": "AB",
        "pre-device": product.get("ro.product.product.device"),
        "post-build": build.props["VENDOR"].get("ro.vendor.build.fingerprint"),
        "post-build-incremental": build.props["SYSTEM"].get("ro.build.version.incremental"),
        "post-sdk-level": build.props["SYSTEM"].get("ro.build.version.sdk"),
        "post-security-patch-level": build.props["SYSTEM"].get("ro.build.version.security_patch"),
        "post-timestamp": build.props["SYSTEM"].get("ro.build.date.utc"),
    }
    problems = [f"{k} is {data.get(k)}, the image has {v}" for k, v in expected.items() if data.get(k) != v]
    problems += [f"the package has {k}" for k in ("ota-wipe", "ota-downgrade", "spl-downgrade") if data.get(k) == "yes"]
    if "payload.bin" not in names or int(payload.get("FILE_SIZE", 0)) <= 0:
        problems.append("the package has no payload")
    return Result(f"for {data.get('post-build')}", problems)


def check_sizes(build):
    images, problems, count = build.root / "IMAGES", [], 0
    for key, value in sorted(build.misc.items()):
        name = key.removesuffix("_size")
        path = images / f"{name}.img"
        if name != key and value.isdigit() and path.is_file():
            count += 1
            if image_size(path) > int(value):
                problems.append(f"{name}: {image_size(path)} of {value} bytes")
    if not count:
        problems.append("no image with a known size")
    used = []
    for group in build.misc.get("super_partition_groups", "").split():
        limit = int(build.misc[f"super_{group}_group_size"])
        names = build.misc[f"super_{group}_partition_list"].split()
        problems += [f"{n}.img is missing" for n in names if not (images / f"{n}.img").is_file()]
        total = sum(image_size(images / f"{n}.img") for n in names if (images / f"{n}.img").is_file())
        used.append(f"{group} {total / limit:.0%}")
        if total > limit:
            problems.append(f"{group}: {total} of {limit} bytes")
    return Result(f"{count} partitions, " + ", ".join(used), problems)


def resources(build, apk):
    """Return {id: type/name} and {id: file} of the resources."""
    dump = build.run(build.host / "aapt2", "dump", "resources", apk).stdout
    return (dict(re.findall(r"^\s*resource (0x\w+) (\S+/\S+)", dump, re.M)),
            dict(re.findall(r"^\s*resource (0x\w+) \S+\n\s*\(\) \(file\) (\S+)", dump, re.M)))


def overlay_names(build, apk):
    """Return the resources that the overlay replaces in its target."""
    def tree(name):
        return build.run(build.host / "aapt2", "dump", "xmltree", "--file", name, apk).stdout
    names, files = resources(build, apk)
    manifest = tree("AndroidManifest.xml")
    mapped = re.search(r"resourcesMap\(0x\w+\)=@(0x\w+)", manifest)
    if mapped:
        return set(re.findall(r'\btarget="([^"]+)"', tree(files[mapped[1]])))
    # The manifest uses the label and the icon of the overlay itself.
    return {name for number, name in names.items() if f"=@{number}" not in manifest}


def apex_apks(build):
    """Unpack one APEX after the other and return the APKs in it."""
    tools = ["--debugfs_path", build.host / "debugfs_static", "--fsckerofs_path", build.host / "fsck.erofs"]
    for apex in build.files("apex/*.*apex"):
        folder = build.work / "apex"
        shutil.rmtree(folder, ignore_errors=True)
        source = apex
        if apex.suffix == ".capex":
            source = build.work / "original.apex"
            with zipfile.ZipFile(apex) as package, package.open("original_apex") as data, open(source, "wb") as out:
                shutil.copyfileobj(data, out)
        build.run(build.host / "deapexer", *tools, "extract", source, folder)
        yield from sorted(folder.glob("*app/**/*.apk"))


def check_overlays(build):
    """Android ignores a resource name that the target does not have."""
    overlays, problems = {}, []
    for path in build.apks:
        if path.relative_to(build.root).parts[1] == "overlay":
            target = re.search(r"^overlay: targetPackage='([^']+)'", build.apks[path], re.M)
            if target:
                overlays[path] = target[1]
            else:
                problems.append(f"{build.name(path)}: no target")
    # An overlay from outside has names for more than one release. Ours must match completely.
    certs = (build.root / "META/apkcerts.txt").read_text()
    ours = set(re.findall(r'^name="([^"]+)" certificate="(?!PRESIGNED)', certs, re.M))
    targets = {package: path for path in build.apks if (package := build.package(path)) in overlays.values()}
    names = {package: set(resources(build, path)[0].values()) for package, path in targets.items()}
    wanted = set(overlays.values()) - names.keys()
    if wanted:
        for apk in apex_apks(build):
            package = re.search(r"name='([^']+)'", build.run(build.host / "aapt2", "dump", "badging", apk).stdout)[1]
            if package in wanted:
                names[package] = set(resources(build, apk)[0].values())
                wanted.remove(package)
                if not wanted:
                    break
    for path, target in sorted(overlays.items()):
        if target not in names:
            problems.append(f"{path.stem}: the image has no {target}")
            continue
        replaced = overlay_names(build, path)
        unknown = replaced - names[target]
        if unknown and (path.name in ours or unknown == replaced):
            problems.append(f"{path.stem}: {target} has no {', '.join(sorted(unknown)[:6])}"
                            + (f" and {len(unknown) - 6} more" if len(unknown) > 6 else ""))
    return Result(f"{len(overlays)} overlays", problems)


def apex_name(path):
    """Read the module name, which is field 1 of the manifest and can differ from the name of the file."""
    with zipfile.ZipFile(path) as package:
        manifest = package.read("apex_manifest.pb")
    if manifest[:1] != b"\x0a" or manifest[1] > 127:
        raise RuntimeError(f"{path.name}: the manifest does not start with a name")
    return manifest[2:2 + manifest[1]].decode()


def signer_labels(build):
    """Return the SELinux label that each certificate gives to an app."""
    labels = collections.defaultdict(set)
    for path in build.files("etc/selinux/*mac_permissions.xml"):
        for signer in ET.parse(path).getroot().iter("signer"):
            label = signer.find("seinfo")
            if label is not None and signer.get("signature"):
                labels[bytes.fromhex(signer.get("signature"))].add(label.get("value"))
    return labels


def framework_strings(build):
    """Return the strings of the framework that Android uses: the overlay with the highest priority wins."""
    def strings(apk):
        dump = build.run(build.host / "aapt2", "dump", "resources", apk).stdout
        return dict(re.findall(r'^\s*resource 0x\w+ string/(\S+)\n\s*\(\) "([^"]*)"', dump, re.M))
    found, layers = {}, []
    for path, badging in build.apks.items():
        overlay = re.search(r"^overlay: targetPackage='android' priority='(\d+)'", badging, re.M)
        if build.package(path) == "android" or overlay:
            layers.append((int(overlay[1]) if overlay else -1, build.name(path), path))
    for _, _, path in sorted(layers):
        found.update(strings(path))
    return found


def check_modules(build):
    """A module can come from Google or from the source. The two must not mix.

    apexd stops the start of the device if two files have the same module name. The package manager refuses an
    app that shares its user with an app of a different signer. SELinux gives the domain to known signers only.
    """
    problems, names = [], collections.defaultdict(list)
    for path in build.files("apex/*.*apex"):
        names[apex_name(path)].append(build.name(path))
    problems += [f"{name} is in {' and '.join(paths)}" for name, paths in sorted(names.items()) if len(paths) > 1]
    labels, shared = signer_labels(build), {}
    if not labels:
        problems.append("the image has no mac_permissions.xml with a signer")

    def add(name, apk):
        manifest = build.run(build.host / "aapt2", "dump", "xmltree", "--file", "AndroidManifest.xml", apk).stdout
        user = re.search(r'sharedUserId\(0x\w+\)="([^"]+)"', manifest)
        # Android ignores the shared user on a new device if the app wants to leave it.
        if not user or re.search(r"sharedUserMaxSdkVersion", manifest):
            return
        signers = set(certificates(apk))
        if not signers:
            problems.append(f"{name}: shares {user[1]}, but its signature is not of scheme v2 or v3")
            return
        first, common = shared.setdefault(user[1], (name, signers))
        if not common & signers:
            problems.append(f"{name}: shares {user[1]} with {first}, but has a different signer")
        else:
            shared[user[1]] = first, common & signers
        wanted = SIGNER_LABELS.get(user[1])
        if wanted and not any(labels[signer] & wanted for signer in signers):
            problems.append(f"{name}: runs as {user[1]}, but SELinux does not know its signer")
    for path in build.apks:
        add(build.name(path), path)
    packages = {build.package(path) for path in build.apks}
    for apk in apex_apks(build):
        add(f"{apk.name} in a module", apk)
        packages.add(re.search(r"name='([^']+)'", build.run(build.host / "aapt2", "dump", "badging", apk).stdout)[1])
    strings = framework_strings(build)
    problems += [f"{name} names {strings.get(name)}, which is not in the image"
                 for name in MODULE_APPS if strings.get(name) not in packages]
    google = sum(".google." in name for paths in names.values() for name in paths)
    return Result(f"{len(names)} modules, {google} of Google, {len(shared)} shared users", problems)


def check_version(build, today=None):
    problems = []
    tree = re.search(r"^BUILD_ID\s*=\s*(\S+)", (build.tree / "build/make/core/build_id.mk").read_text(), re.M)[1]
    for part, props in build.props.items():
        value = props.get(f"ro.{part.lower()}.build.id")
        if value != tree:
            problems.append(f"{part.lower()}: the build ID is {value}, the tree has {tree}")
    system = build.props["SYSTEM"]
    patch = system.get("ro.build.version.security_patch", "")
    levels = {"product": build.props["PRODUCT"].get("ro.build.version.security_patch", patch),
              "boot": re.search(r"--os_patch_level (\S+)", build.misc.get("mkbootimg_version_args", ""))}
    levels["boot"] = levels["boot"][1] if levels["boot"] else None
    problems += [f"{name}: the security patch is {value}, the system has {patch}"
                 for name, value in levels.items() if value != patch]
    try:
        age = ((today or datetime.date.today()) - datetime.date.fromisoformat(patch)).days
    except ValueError:
        return Result("no security patch level", [*problems, f"the security patch level is {patch!r}"])
    # The number is a part of the fingerprint. With the same fingerprint, Android does not see the update:
    # it keeps the package cache and does not send PRE_BOOT_COMPLETED.
    incremental = system.get("ro.build.version.incremental", "")
    if not re.search(r"\d", incremental):
        problems.append(f"the build number is {incremental!r}: set BUILD_NUMBER")
    # Some files do not depend on the number and keep the old one until `m installclean`.
    stale = [f"{path.relative_to(build.root)}: {name} is {value}"
             for path in sorted(build.root.rglob("*.prop")) for name, value in read_props(path).items()
             if name.endswith("build.version.incremental") and value != incremental]
    stale += [f"META/misc_info.txt: {name} has the fingerprint {found}"
              for name, value in sorted(build.misc.items())
              for found in re.findall(r"\.fingerprint:(\S+)", value) if f"/{incremental}:" not in found]
    if stale:
        problems += [f"{line}, the system has {incremental}" for line in stale]
        problems.append("run `m installclean` before the build")
    vendor = build.props["VENDOR"].get("ro.vendor.build.security_patch")
    return Result(f"{tree}, patch {patch} ({age} days), vendor {vendor}", problems)


def check_variant(build):
    problems = [f"the variant is {build.variant}, not user"] if build.release and build.variant != "user" else []
    return Result(build.variant, problems)


# AOSP apps that find their own classes by a name in the resources.
NAMED_CLASSES = {"com.android.systemui": r"com\.android\.systemui(?:\.\w+)*\.[A-Z]\w*"}


def check_named_classes(build):
    """The shrinker removes a class that only a resource names, and the app then stops at the start."""
    problems, count = [], 0
    for path in build.apks:
        package = build.package(path)
        if package not in NAMED_CLASSES or "overlay" in path.relative_to(build.root).parts:
            continue
        count += 1
        strings = build.run(build.host / "aapt2", "dump", "strings", path).stdout
        names = set(re.findall(rf"^String #\d+ *: *({NAMED_CLASSES[package]})$", strings, re.M))
        # The manifest has its own string pool, so these are names in resource values.
        dump = build.run(build.host / "dexdump", "-l", "plain", path).stdout
        classes = {c.replace("/", ".") for c in re.findall(r"Class descriptor  : 'L([^;]+);'", dump)}
        if not names or not classes:
            problems.append(f"{package}: found {len(names)} names and {len(classes)} classes")
        problems += [f"{package}: the resources name {n}, but the app has no such class" for n in sorted(names - classes)]
    if not count:
        problems.append("no SystemUI found")
    return Result(f"{count} apps", problems)


def check_updates(build):
    """update_engine requires userspace snapshots, and the first stage of init needs snapuserd for them."""
    vendor = build.props["VENDOR"]
    if vendor.get("ro.virtual_ab.enabled") != "true":
        raise Skip("the device has no virtual A/B")
    problems = []
    if vendor.get("ro.virtual_ab.userspace.snapshots.enabled") != "true":
        problems.append("ro.virtual_ab.userspace.snapshots.enabled is not true, so only the recovery can install an update")
    ramdisks = [build.root / part / "RAMDISK" for part in ("INIT_BOOT", "BOOT", "VENDOR_BOOT")]
    if not any(p.is_file() for ramdisk in ramdisks for p in ramdisk.glob("**/bin/snapuserd*")):
        problems.append("no ramdisk has snapuserd, so the device cannot start after such an update")
    return Result("updates while Android runs", problems)


def check_update_app(build):
    """The build system leaves out a package without an error if its repository is not in the tree."""
    found = (build.root / "SYSTEM_EXT/priv-app/helluvaUpdater/helluvaUpdater.apk").is_file()
    return Result("helluvaUpdater", [] if found else ["the image has no helluvaUpdater, so the device gets no updates"])


CHECKS = (("variant", check_variant), ("build ID and patch", check_version), ("image sizes", check_sizes),
          ("libraries", check_libraries), ("vendor files", check_vendor_files), ("VINTF", check_vintf),
          ("recovery services", check_recovery), ("privileged apps", check_privapp),
          ("Google apps", check_gms), ("overlays", check_overlays), ("modules", check_modules),
          ("SELinux", check_sepolicy), ("debug access", check_debug), ("keys", check_keys), ("OTA package", check_ota),
          ("updates", check_updates), ("update app", check_update_app), ("named classes", check_named_classes))


def run_checks(build, checks=CHECKS):
    rows = []
    for name, check in checks:
        try:
            result = check(build)
            rows.append((name, "FAIL" if result.problems else "PASS", result.summary, result.problems))
        except Skip as reason:
            rows.append((name, "SKIP", str(reason), []))
        except Exception as error:  # A check that cannot run must not look like a check that passed.
            rows.append((name, "FAIL", "the check did not run", [f"{type(error).__name__}: {error}"]))
    return rows


def state(root):
    return [(p.name, p.stat().st_mtime_ns) for folder in ("IMAGES", "META") for p in sorted((root / folder).glob("*"))]


def show(rows, limit):
    width = max(len(row[0]) for row in rows)
    for name, status, summary, problems in rows:
        print(f"{name:{width}}  {status}  {summary}" + (f" ({len(problems)} problems)" if problems else ""))
    for name, _, _, problems in rows:
        if problems:
            print(f"\n{name}:")
            for problem in problems[:limit]:
                print(f"  {problem}")
            if len(problems) > limit:
                print(f"  and {len(problems) - limit} more")


def output_folder(target_files, tree):
    """The folder of the build that made the files. Each variant can have its own one."""
    for folder in target_files.parents:
        if folder.name == "target" and (folder.parent / "soong").is_dir():
            return folder.parent
    return tree / os.environ.get("OUT_DIR", "out")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target_files", type=pathlib.Path)
    parser.add_argument("--release", action="store_true", help="require the user variant and private keys")
    parser.add_argument("--ota", type=pathlib.Path)
    parser.add_argument("--tree", type=pathlib.Path, default=pathlib.Path.cwd())
    parser.add_argument("--limit", type=int, default=20, help="problems to print for each check")
    args = parser.parse_args()
    tree = args.tree.resolve()
    with tempfile.TemporaryDirectory(prefix="check_build.") as folder:
        work, root = pathlib.Path(folder), args.target_files.resolve()
        if root.is_file():
            subprocess.run(["unzip", "-q", root, "-d", work / "files"], check=True)
            root = work / "files"
        if not (root / "META/misc_info.txt").is_file():
            sys.exit(f"{args.target_files} is not a target-files package")
        out = output_folder(args.target_files.resolve(), tree)
        build = Build(root, tree, out / "host/linux-x86/bin", work, args.release, args.ota and args.ota.resolve(), out)
        before = state(root)
        rows = run_checks(build)
        if state(root) != before:
            rows.append(("stable input", "FAIL", "a build changed the files during the check", ["run it again"]))
    show(rows, args.limit)
    sys.exit(any(row[1] == "FAIL" for row in rows))


if __name__ == "__main__":
    main()
