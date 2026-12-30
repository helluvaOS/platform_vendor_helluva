# SPDX-License-Identifier: Apache-2.0
import datetime
import pathlib
import struct
import tempfile
import types
import unittest
import unittest.mock
import zipfile

import check_build
from check_build import Result, Skip


def chunk(data):
    return struct.pack("<I", len(data)) + data


def signed_apk(path, certificate):
    """Write a zip with a v2 signing block that has this certificate."""
    signer = chunk(chunk(chunk(b"")+chunk(chunk(certificate))+chunk(b""))+chunk(b"")+chunk(b""))
    value = chunk(signer)
    pair = struct.pack("<QI", 4 + len(value), 0x7109871A) + value
    size = len(pair) + 24
    block = struct.pack("<Q", size) + pair + struct.pack("<Q", size) + b"APK Sig Block 42"
    path.write_bytes(block + b"PK\5\6" + struct.pack("<HHHHIIH", 0, 0, 0, 0, 0, len(block), 0))


def signed_apex(path, certificate):
    """Write a zip with a payload key, and put a v2 signing block before its directory."""
    signed_apk(path, certificate)
    block = path.read_bytes()[:-22]
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("apex_pubkey", "private payload key")
    data = path.read_bytes()
    start = struct.unpack_from("<I", data, len(data) - 6)[0]
    end = data[start:-6] + struct.pack("<IH", start + len(block), 0)
    path.write_bytes(data[:start] + block + end)


class CheckBuildTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = pathlib.Path(folder.name, "files")
        self.tree = pathlib.Path(folder.name, "tree")
        for part, name in check_build.BUILD_PROPS.items():
            low = part.lower()
            self.write(f"{part}/{name}", f"ro.{low}.build.type=user\nro.{low}.build.id=ID1\n"
                       f"ro.{low}.build.fingerprint=fp\nro.{low}.build.tags=release-keys\n")
        self.append("SYSTEM/build.prop", "ro.debuggable=0\nro.secure=1\nro.adb.secure=1\n"
                    "ro.build.version.security_patch=2026-12-05\nro.build.version.incremental=17\n"
                    "ro.build.version.sdk=37\nro.build.date.utc=9\n")
        self.append("PRODUCT/etc/build.prop", "ro.product.product.device=pad\n")
        self.append("VENDOR/build.prop", "ro.control_privapp_permissions=enforce\n")
        self.write("META/misc_info.txt", "boot_size=4\nsuper_partition_groups=g\nsuper_g_group_size=8\n"
                   "super_g_partition_list=system product\nmkbootimg_version_args=--os_patch_level 2026-12-05\n")
        self.write("META/apexkeys.txt", "")
        for name in ("boot", "system", "product"):
            self.write(f"IMAGES/{name}.img", "1234")
        self.write("build/make/core/build_id.mk", "BUILD_ID=ID1\n", self.tree)
        self.write("frameworks/base/core/res/AndroidManifest.xml",
                   '<manifest xmlns:android="http://schemas.android.com/apk/res/android">'
                   '<permission android:name="a.P" android:protectionLevel="signature|privileged"/>'
                   '<permission android:name="a.N" android:protectionLevel="signature"/></manifest>', self.tree)

    def write(self, name, text, base=None):
        path = (base or self.root) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def append(self, name, text):
        with open(self.root / name, "a") as f:
            f.write(text)

    def build(self, release=True, ota=None, apks=()):
        work = self.root.parent / "work"
        work.mkdir(exist_ok=True)
        build = check_build.Build(self.root, self.tree, self.tree, work, release, ota)
        build.__dict__["apks"] = {self.root / name: text for name, text in dict(apks).items()}
        return build

    def test_good_input(self):
        for check in (check_build.check_variant, check_build.check_sizes, check_build.check_debug):
            self.assertEqual(check(self.build()).problems, [], check.__name__)
        self.assertEqual(check_build.check_version(self.build(), datetime.date(2026, 12, 22)).problems, [])

    def test_userdebug_is_not_a_release(self):
        self.write("SYSTEM/build.prop", "ro.system.build.type=userdebug\n")
        self.assertTrue(check_build.check_variant(self.build()).problems)
        self.assertFalse(check_build.check_variant(self.build(release=False)).problems)
        with self.assertRaises(Skip):
            check_build.check_debug(self.build(release=False))

    def test_sizes(self):
        self.write("IMAGES/boot.img", "12345")
        self.assertEqual(check_build.check_sizes(self.build()).problems, ["boot: 5 of 4 bytes"])

    def test_super_group_and_missing_image(self):
        self.write("IMAGES/system.img", "123456")
        self.assertEqual(check_build.check_sizes(self.build()).problems, ["g: 10 of 8 bytes"])
        (self.root / "IMAGES/product.img").unlink()
        self.assertIn("product.img is missing", check_build.check_sizes(self.build()).problems)

    def test_sparse_image_counts_its_full_size(self):
        path = self.root / "IMAGES/sparse.img"
        path.write_bytes(struct.pack("<IHHHHIIII", 0xED26FF3A, 1, 0, 28, 12, 4096, 1000, 1, 0))
        self.assertEqual(check_build.image_size(path), 4096000)

    def test_version(self):
        self.append("ODM/etc/build.prop", "ro.odm.build.id=OLD\n")
        self.append("SYSTEM/build.prop", "ro.build.version.incremental=eng\n")
        self.append("META/misc_info.txt", "mkbootimg_version_args=--os_patch_level 2026-11-05\n")
        text = "\n".join(check_build.check_version(self.build()).problems)
        for part in ("odm: the build ID is OLD", "'eng'", "boot: the security patch is 2026-11-05"):
            self.assertIn(part, text)

    def test_every_build_needs_a_number(self):
        self.append("SYSTEM/build.prop", "ro.build.version.incremental=eng\n")
        text = "\n".join(check_build.check_version(self.build(release=False)).problems)
        self.assertIn("set BUILD_NUMBER", text)

    def test_the_number_is_the_same_everywhere(self):
        self.append("VENDOR/build.prop", "ro.vendor.build.version.incremental=16\n")
        self.append("META/misc_info.txt", "avb_boot_add_hash_footer_args=--prop com.android.build.boot.fingerprint:a/b/c:17/ID1/16:user/k\n"
                    "avb_dtbo_add_hash_footer_args=--prop com.android.build.dtbo.fingerprint:a/b/c:17/ID1/17:user/k\n")
        text = "\n".join(check_build.check_version(self.build(), datetime.date(2026, 12, 22)).problems)
        self.assertIn("VENDOR/build.prop: ro.vendor.build.version.incremental is 16", text)
        self.assertIn("avb_boot_add_hash_footer_args has the fingerprint", text)
        self.assertNotIn("dtbo", text)

    def test_the_output_folder_is_the_one_of_the_target_files(self):
        files = self.tree / "out-user/target/product/pad/obj/files"
        files.mkdir(parents=True)
        self.assertEqual(check_build.output_folder(files, self.tree), self.tree / "out")
        (self.tree / "out-user/soong").mkdir()
        self.assertEqual(check_build.output_folder(files, self.tree), self.tree / "out-user")

    def test_only_the_recovery_domain_of_this_device_is_permitted(self):
        self.write("SYSTEM/build.prop", "ro.system.build.type=userdebug\n")
        domains = check_build.permitted_domains(self.build(release=False))
        self.assertIn("pad_recovery_setup", domains)
        self.assertNotIn("other_recovery_setup", domains)
        self.assertEqual(check_build.permitted_domains(self.build()), set())

    def test_debug_access(self):
        self.write("SYSTEM/xbin/su", "")
        self.write("VENDOR/etc/init/a.rc", "# setenforce in a comment\non boot\n  setprop service.adb.tcp.port 5555\n"
                   "  setprop ro.boot.verifiedbootstate green\n  setprop ro.boot.product.x y\n")
        self.write("VENDOR_BOOT/vendor_cmdline", "androidboot.selinux=permissive")
        self.append("SYSTEM/build.prop", "ro.debuggable=1\npersist.sys.usb.config=adb\n")
        build = self.build(apks={"SYSTEM/app/A/A.apk": "package: name='a'\napplication-debuggable\n"})
        problems = check_build.check_debug(build).problems
        self.assertEqual(len(problems), 7, problems)

    def test_privapp_needs_the_allowlist_of_the_same_partition(self):
        apk = {"PRODUCT/priv-app/A/A.apk": "package: name='a.b'\nuses-permission: name='a.P'\nuses-permission: name='a.N'\n"}
        allow = '<permissions><privapp-permissions package="a.b"><permission name="a.P"/></privapp-permissions></permissions>'
        self.write("SYSTEM/etc/permissions/p.xml", allow)
        self.assertEqual(check_build.check_privapp(self.build(apks=apk)).problems, ["a.b (product): P"])
        self.write("PRODUCT/etc/permissions/p.xml", allow)
        self.assertEqual(check_build.check_privapp(self.build(apks=apk)).problems, [])

    def test_privapp_needs_enforcement(self):
        self.write("VENDOR/build.prop", "")
        apk = {"PRODUCT/priv-app/A/A.apk": "package: name='a.b'\n"}
        self.assertIn("ignores the allowlist", check_build.check_privapp(self.build(apks=apk)).problems[0])

    def test_privapp_log_mode_is_only_for_debug_builds(self):
        apk = {"PRODUCT/priv-app/A/A.apk": "package: name='a.b'\n"}
        self.write("VENDOR/build.prop", "ro.control_privapp_permissions=log\n")
        self.write("SYSTEM/build.prop", "ro.system.build.type=userdebug\n")
        self.assertEqual(check_build.check_privapp(self.build(release=False, apks=apk)).problems, [])
        self.assertTrue(check_build.check_privapp(self.build(release=True, apks=apk)).problems)
        self.write("SYSTEM/build.prop", "ro.system.build.type=user\n")
        self.assertTrue(check_build.check_privapp(self.build(release=False, apks=apk)).problems)

    def test_updates_need_the_property_and_snapuserd(self):
        with self.assertRaises(Skip):
            check_build.check_updates(self.build())
        self.write("VENDOR/build.prop", "ro.virtual_ab.enabled=true\n")
        self.assertEqual(len(check_build.check_updates(self.build()).problems), 2)
        self.append("VENDOR/build.prop", "ro.virtual_ab.userspace.snapshots.enabled=true\n")
        self.assertEqual(len(check_build.check_updates(self.build()).problems), 1)
        self.write("INIT_BOOT/RAMDISK/system/bin/snapuserd", "")
        self.assertEqual(check_build.check_updates(self.build()).problems, [])

    def test_each_build_needs_the_update_app(self):
        self.assertEqual(len(check_build.check_update_app(self.build()).problems), 1)
        self.write("SYSTEM_EXT/priv-app/helluvaUpdater/helluvaUpdater.apk", "")
        self.assertEqual(check_build.check_update_app(self.build()).problems, [])

    def test_public_key(self):
        public = self.write(f"{check_build.KEYS}/testkey.x509.pem",
                            "-----BEGIN CERTIFICATE-----\ncHVibGlj\n-----END CERTIFICATE-----\n", self.tree)
        self.assertEqual(check_build.pem_to_der(public), b"public")
        for part in ("SYSTEM/etc", "RECOVERY/RAMDISK/system/etc"):
            store = self.root / part / "security/otacerts.zip"
            store.parent.mkdir(parents=True)
            with zipfile.ZipFile(store, "w") as z:
                z.writestr("a.pem", public.read_text().replace("cHVibGlj", "cHJpdmF0ZQ=="))
        apk = self.write("SYSTEM/app/A/A.apk", "")
        apks = {"SYSTEM/app/A/A.apk": "package: name='a'\n"}
        signed_apk(apk, b"private")
        self.assertEqual(check_build.certificates(apk), [b"private"])
        self.assertEqual(check_build.check_keys(self.build(apks=apks)).problems, [])
        signed_apk(apk, b"public")
        self.assertEqual(check_build.check_keys(self.build(apks=apks)).problems, ["SYSTEM/app/A/A.apk: testkey.x509.pem"])
        apk.write_text("no signature")
        self.assertIn("no v2 or v3", check_build.check_keys(self.build(apks=apks)).problems[0])

    def test_only_the_cts_module_may_have_the_public_key(self):
        self.test_public_key()
        for name, problems in (("com.android.apex.cts.shim.apex", 0), ("com.android.other.apex", 1)):
            path = self.write(f"SYSTEM/apex/{name}", "")
            signed_apex(path, b"public")
            found = check_build.check_keys(self.build()).problems
            self.assertEqual([line for line in found if name in line and "testkey" in line], [f"SYSTEM/apex/{name}: testkey.x509.pem"] * problems)

    def module(self, file, name):
        path = self.root / "SYSTEM/apex" / file
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("apex_manifest.pb", b"\x0a" + bytes([len(name)]) + name.encode() + b"\x10\x01")

    def modules(self, apps, known=b"stack"):
        """Run the check with these apps: name, user, certificate."""
        self.write("SYSTEM/etc/selinux/plat_mac_permissions.xml", f'<policy><signer signature="{known.hex()}">'
                   '<seinfo value="network_stack"/></signer></policy>')
        build, users, badging = self.build(), {}, {}
        for name, user, certificate in apps:
            path = self.root / f"SYSTEM/app/{name}/{name}.apk"
            path.parent.mkdir(parents=True, exist_ok=True)
            signed_apk(path, certificate)
            users[path], badging[path] = user, ""
        build.apks = badging
        build.run = lambda *command, **_: types.SimpleNamespace(stdout=f'sharedUserId(0x0101000b)="{users[command[-1]]}"')
        with (unittest.mock.patch.object(check_build, "apex_apks", lambda _: ()),
              unittest.mock.patch.object(check_build, "MODULE_APPS", ())):
            return check_build.check_modules(build).problems

    def test_a_module_must_not_come_from_two_places(self):
        self.module("com.android.wifi.apex", "com.android.wifi")
        self.assertEqual(self.modules([]), [])
        self.module("com.google.android.wifi.apex", "com.android.wifi")
        self.assertIn("com.android.wifi is in", self.modules([])[0])

    def test_the_signers_of_a_shared_user(self):
        user = "android.uid.networkstack"
        self.assertEqual(self.modules([("A", user, b"stack"), ("B", user, b"stack")]), [])
        self.assertTrue(any("different signer" in p for p in
                            self.modules([("A", user, b"stack"), ("B", user, b"other")])))
        problems = self.modules([("A", user, b"other")])
        self.assertEqual(len(problems), 1)
        self.assertIn("SELinux does not know", problems[0])

    def test_the_framework_must_name_the_module_apps_in_the_image(self):
        overlay = "overlay: targetPackage='android' priority='{}' isStatic='true'"
        apks = {"SYSTEM/framework/framework-res.apk": "package: name='android'", "PRODUCT/overlay/A.apk": overlay.format(900),
                "PRODUCT/overlay/B.apk": overlay.format(5), "PRODUCT/app/M.apk": "package: name='com.google.metadata'"}
        build = self.build(apks=apks)
        values = {"framework-res.apk": "com.android.metadata", "A.apk": "com.google.metadata", "B.apk": "com.other"}
        build.run = lambda *command, **_: types.SimpleNamespace(stdout="".join(
            f'    resource 0x01 string/{name}\n      () "{values.get(command[-1].name)}"\n' for name in check_build.MODULE_APPS))
        self.write("SYSTEM/etc/selinux/plat_mac_permissions.xml",
                   '<policy><signer signature="aa"><seinfo value="platform"/></signer></policy>')
        with unittest.mock.patch.object(check_build, "apex_apks", lambda _: ()):
            self.assertEqual(check_build.check_modules(build).problems, [])
            values["A.apk"] = "com.android.metadata"
            self.assertIn("is not in the image", check_build.check_modules(build).problems[0])

    def test_a_service_needs_a_domain_of_the_policy(self):
        policy = self.root / "ODM/etc/selinux/precompiled_sepolicy"
        policy.parent.mkdir(parents=True, exist_ok=True)
        policy.write_bytes(b"xx" + struct.pack("<IIII", 5, 9, 1, 0) + b"known" + struct.pack("<IIII", 7, 8, 1, 0) + b"unknown")
        self.write("VENDOR/etc/init/a.rc", "on boot\n    start a\nservice a /vendor/bin/a\n    seclabel u:r:known:s0\n"
                   "service b /vendor/bin/b\n    class main\nservice c /vendor/bin/c\n    seclabel u:r:know:s0\n")
        problems = check_build.unknown_labels(self.build(), policy)
        self.assertEqual(problems, ["VENDOR/etc/init/a.rc: c has the unknown domain know"])

    def test_ota(self):
        ota = self.root.parent / "ota.zip"

        def package(**change):
            data = {"ota-type": "AB", "pre-device": "pad", "post-build": "fp", "post-build-incremental": "17",
                    "post-sdk-level": "37", "post-security-patch-level": "2026-12-05", "post-timestamp": "9", **change}
            with zipfile.ZipFile(ota, "w") as z:
                z.writestr("META-INF/com/android/metadata", "".join(f"{k}={v}\n" for k, v in data.items()))
                z.writestr("payload.bin", "x")
                z.writestr("payload_properties.txt", "FILE_SIZE=1\n")
            return check_build.check_ota(self.build(ota=ota)).problems
        self.assertEqual(package(), [])
        self.assertEqual(len(package(**{"post-timestamp": "8", "pre-device": "other", "ota-wipe": "yes"})), 3)
        self.assertTrue(check_build.check_ota(self.build()).problems)

    def test_a_check_that_cannot_run_fails(self):
        def broken(build):
            raise FileNotFoundError("aapt2")

        def skipped(build):
            raise Skip("reason")
        rows = check_build.run_checks(None, (("a", broken), ("b", skipped), ("c", lambda b: Result("", []))))
        self.assertEqual([row[1] for row in rows], ["FAIL", "SKIP", "PASS"])


if __name__ == "__main__":
    unittest.main()
