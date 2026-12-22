#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Sign a target-files package and make the OTA and fastboot packages of a release.

The keys stay outside the source tree and the build never reads them. The AVB keys of the images do
not change. Build "target-files-package otatools-package" first, then run:

    release.py --keys DIR --otatools DIR --out DIR [--previous SIGNED_TARGET_FILES] TARGET_FILES
"""
import argparse
import hashlib
import pathlib
import re
import subprocess
import sys
import tempfile
import zipfile

import check_build

APK_KEYS = ("bluetooth", "media", "networkstack", "nfc", "platform", "releasekey", "sdk_sandbox", "shared")
TEST_KEYS = pathlib.Path("build/make/target/product/security")


def properties(package):
    for name in ("SYSTEM/build.prop", "SYSTEM/etc/prop.default"):
        if name in package.namelist():
            lines = package.read(name).decode().splitlines()
            return dict(line.split("=", 1) for line in lines if "=" in line and line[0] != "#")
    raise SystemExit("the package has no SYSTEM/build.prop")


def apexes(package):
    """Return the names of the modules that the build signed itself."""
    names = []
    for line in package.read("META/apexkeys.txt").decode().splitlines():
        fields = dict(re.findall(r'(\w+)="([^"]*)"', line))
        if fields and fields.get("private_key") != "PRESIGNED":
            names.append(fields["name"])
    return names


def unlisted(package):
    """Return {name: path} of the APKs without an entry in apkcerts.txt. The build has none for a prebuilt overlay."""
    known = set(re.findall(r'^name="([^"]*)"', package.read("META/apkcerts.txt").decode(), re.M))
    return {path.rsplit("/", 1)[1]: path for path in package.namelist()
            if path.endswith(".apk") and path.rsplit("/", 1)[1] not in known}


def certificates(package, path):
    with tempfile.TemporaryDirectory() as folder:
        return check_build.certificates(package.extract(path, folder))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def problems(package, keys, test_keys=TEST_KEYS):
    """Return the reasons why this package and these keys cannot make a release."""
    found = []
    variant = properties(package).get("ro.system.build.type", properties(package).get("ro.build.type"))
    if variant != "user":
        found.append(f"the build variant is {variant}, not user")
    public = {digest(p) for p in test_keys.glob("*.x509.pem")}
    if not public:
        found.append(f"no test keys to compare in {test_keys}: run this at the top of the source tree")
    names = [*APK_KEYS]
    for apex in apexes(package):
        stem = apex.removesuffix(".apex").removesuffix(".capex")
        names.append(stem)
        if not (keys / f"{stem}.pem").is_file():
            found.append(f"the module key {stem}.pem is missing")
    for name in names:
        certificate = keys / f"{name}.x509.pem"
        if not certificate.is_file() or not (keys / f"{name}.pk8").is_file():
            found.append(f"the key pair {name} is missing")
        elif digest(certificate) in public:
            found.append(f"{name} is a public test key")
    # The signature of these files stays, so it must be a good one.
    test_certificates = [check_build.pem_to_der(p) for p in test_keys.glob("*.x509.pem")]
    for name, path in sorted(unlisted(package).items()):
        signers = certificates(package, path)
        if not signers:
            found.append(f"{name} has no entry in apkcerts.txt and no signature")
        elif any(signer in test_certificates for signer in signers):
            found.append(f"{name} has no entry in apkcerts.txt and a public test key")
    return found


def sign_command(tools, keys, modules, source, target, keep=()):
    command = [tools / "bin/sign_target_files_apks", "-o", "-d", keys]
    # The default mappings of -d do not contain these two.
    for name in ("bluetooth", "nfc"):
        command += ["-k", f"{TEST_KEYS / name}={keys / name}"]
    for name in keep:
        command += ["--extra_apks", f"{name}="]
    for apex in modules:
        stem = apex.removesuffix(".apex").removesuffix(".capex")
        command += ["--extra_apks", f"{apex}={keys / stem}"]
        command += ["--extra_apex_payload_key", f"{apex}={keys / stem}.pem"]
    return [*command, source, target]


def run(command):
    print("+", *command, flush=True)
    subprocess.run([str(part) for part in command], check=True)


def release_name(package, system):
    """The system image is generic, so the name of the device is in the product image."""
    product = dict(line.split("=", 1) for line in package.read("PRODUCT/etc/build.prop").decode().splitlines()
                   if "=" in line and line[0] != "#")
    return "-".join((product["ro.product.product.name"], system["ro.system.build.id"].lower(),
                     system["ro.system.build.version.incremental"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target_files", type=pathlib.Path)
    parser.add_argument("--keys", type=pathlib.Path, required=True)
    parser.add_argument("--otatools", type=pathlib.Path, required=True, help="the unpacked otatools.zip")
    parser.add_argument("--out", type=pathlib.Path, required=True)
    parser.add_argument("--previous", type=pathlib.Path, help="make an incremental OTA from this package too")
    args = parser.parse_args()

    with zipfile.ZipFile(args.target_files) as package:
        found = problems(package, args.keys)
        if found:
            sys.exit("cannot make a release:\n  " + "\n  ".join(found))
        modules = apexes(package)
        prop = properties(package)
        keep = sorted(unlisted(package))
        name = release_name(package, prop)
    print("these files keep their signature:", ", ".join(keep) or "none")
    args.out.mkdir(parents=True, exist_ok=True)
    signed = args.out / f"{name}-target_files.zip"
    tools, key = args.otatools, args.keys / "releasekey"
    ota = [tools / "bin/ota_from_target_files", "-p", tools, "-k", key]
    run(sign_command(tools, args.keys, modules, args.target_files, signed, keep))
    run([*ota, signed, args.out / f"{name}-ota.zip"])
    run([tools / "bin/img_from_target_files", signed, args.out / f"{name}-img.zip"])
    if args.previous:
        run([*ota, "-i", args.previous, signed, args.out / f"{name}-incremental.zip"])


if __name__ == "__main__":
    main()
