# SPDX-License-Identifier: Apache-2.0
import io
import pathlib
import tempfile
import unittest
import zipfile

import release


def package(variant="user"):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr("SYSTEM/build.prop", f"# comment\nro.system.build.type={variant}\n")
        z.writestr("META/apexkeys.txt",
                   'name="com.android.a.apex" public_key="a.avbpubkey" private_key="a.pem" partition="system"\n'
                   'name="com.vendor.b.apex" public_key="PRESIGNED" private_key="PRESIGNED" partition="vendor"\n')
    return zipfile.ZipFile(data)


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.keys = pathlib.Path(folder.name, "keys")
        self.test_keys = pathlib.Path(folder.name, "security")
        self.keys.mkdir()
        self.test_keys.mkdir()
        (self.test_keys / "testkey.x509.pem").write_text("public")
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
        (self.keys / "releasekey.x509.pem").write_text("public")
        self.assertEqual(self.problems(), ["releasekey is a public test key"])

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
