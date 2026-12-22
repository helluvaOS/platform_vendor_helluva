# SPDX-License-Identifier: Apache-2.0
import base64
import io
import pathlib
import tempfile
import unittest
import zipfile

import release
from test_check_build import signed_apk


PUBLIC = f"-----BEGIN CERTIFICATE-----\n{base64.b64encode(b'public').decode()}\n-----END CERTIFICATE-----\n"


def package(variant="user", files=()):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr("SYSTEM/build.prop", f"# comment\nro.system.build.type={variant}\n")
        z.writestr("META/apexkeys.txt",
                   'name="com.android.a.apex" public_key="a.avbpubkey" private_key="a.pem" partition="system"\n'
                   'name="com.vendor.b.apex" public_key="PRESIGNED" private_key="PRESIGNED" partition="vendor"\n')
        z.writestr("META/apkcerts.txt", 'name="Known.apk" certificate="PRESIGNED" private_key=""\n')
        z.writestr("PRODUCT/app/Known/Known.apk", "")
        for path, content in files:
            z.writestr(path, content)
    return zipfile.ZipFile(data)


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.keys = pathlib.Path(folder.name, "keys")
        self.test_keys = pathlib.Path(folder.name, "security")
        self.keys.mkdir()
        self.test_keys.mkdir()
        (self.test_keys / "testkey.x509.pem").write_text(PUBLIC)
        for name in (*release.APK_KEYS, "com.android.a"):
            (self.keys / f"{name}.x509.pem").write_text(name)
            (self.keys / f"{name}.pk8").write_text(name)
        (self.keys / "com.android.a.pem").write_text("a")

    def problems(self, variant="user"):
        return release.problems(package(variant), self.keys, self.test_keys)

    def test_complete_release(self):
        self.assertEqual(self.problems(), [])

    def test_userdebug_is_refused(self):
        self.assertIn("userdebug", self.problems("userdebug")[0])

    def test_public_test_key_is_refused(self):
        (self.keys / "releasekey.x509.pem").write_text(PUBLIC)
        self.assertEqual(self.problems(), ["releasekey is a public test key"])

    def overlay(self, certificate):
        path = self.keys.parent / "Overlay.apk"
        path.unlink(missing_ok=True)
        signed_apk(path, certificate) if certificate else path.write_bytes(b"no signature")
        return package(files=[("PRODUCT/overlay/Overlay.apk", path.read_bytes())])

    def test_a_prebuilt_overlay_keeps_a_good_signature(self):
        files = self.overlay(b"google")
        self.assertEqual(list(release.unlisted(files)), ["Overlay.apk"])
        self.assertEqual(release.problems(files, self.keys, self.test_keys), [])
        command = release.sign_command(pathlib.Path("t"), self.keys, [], "in", "out", ["Overlay.apk"])
        self.assertIn("Overlay.apk=", command)

    def test_a_prebuilt_overlay_with_a_bad_signature_is_refused(self):
        self.assertIn("no signature", release.problems(self.overlay(None), self.keys, self.test_keys)[0])
        self.assertIn("a public test key", release.problems(self.overlay(b"public"), self.keys, self.test_keys)[0])

    def test_the_name_has_the_product_and_not_the_generic_system(self):
        files = package(files=[("PRODUCT/etc/build.prop", "# c\nro.product.product.name=helluva_pad\n")])
        system = {"ro.product.system.device": "generic", "ro.system.build.id": "ID1", "ro.system.build.version.incremental": "7"}
        self.assertEqual(release.release_name(files, system), "helluva_pad-id1-7")

    def test_missing_module_key_is_refused(self):
        (self.keys / "com.android.a.pem").unlink()
        self.assertEqual(self.problems(), ["the module key com.android.a.pem is missing"])

    def test_bluetooth_and_nfc_are_mapped(self):
        command = release.sign_command(pathlib.Path("t"), self.keys, [], "in", "out")
        for name in ("bluetooth", "nfc"):
            self.assertIn(f"{release.TEST_KEYS / name}={self.keys / name}", command)

    def test_avb_keys_stay(self):
        command = release.sign_command(pathlib.Path("t"), self.keys, ["com.android.a.apex"], "in", "out")
        self.assertFalse([part for part in command if str(part).startswith("--avb")])


if __name__ == "__main__":
    unittest.main()
