import hashlib
import tempfile
import unittest
import zipfile
from pathlib import Path

from verify_artifacts import extract_archive, verified_archives


class ArtifactTests(unittest.TestCase):
    @staticmethod
    def folder(archive):
        variant = "Desktop" if "-desktop-" in archive.name else "WebServer"
        return f"Fulminate-{variant}-Setup-Lite-Portable-win-x64-v0.63.0-alpha.0"

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.expected = {}
        for variant in ("Desktop", "WebServer"):
            archive = self.root / f"fulminate-{variant.lower()}-setup-lite-portable-win-x64-v0.63.0a0-prealpha.zip"
            with zipfile.ZipFile(archive, "w") as package:
                package.writestr(f"{self.folder(archive)}/README-Setup-Lite-Portable.md", "Test archive")
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            self.expected[variant] = digest
            archive.with_suffix(".zip.sha256").write_text(f"{digest}  {archive.name}\n")

    def test_both_archives_are_selected(self):
        self.assertEqual(set(verified_archives(self.root, self.expected)), set(self.expected))

    def test_checksum_record_is_optional_for_unwrapped_ci_artifacts(self):
        for record in self.root.glob("*.zip.sha256"):
            record.unlink()
        self.assertEqual(set(verified_archives(self.root, self.expected)), set(self.expected))

    def test_single_variant_rejects_extra_archive_then_accepts_only_selected(self):
        expected = {"Desktop": self.expected["Desktop"]}
        with self.assertRaisesRegex(ValueError, "Expected SHA-256"):
            verified_archives(self.root, expected)
        next(self.root.glob("*webserver*.zip")).unlink()
        next(self.root.glob("*webserver*.zip.sha256")).unlink()
        self.assertEqual(set(verified_archives(self.root, expected)), {"Desktop"})

    def test_zip_bytes_must_match_separately_supplied_hash(self):
        archive = next(self.root.glob("*desktop*.zip"))
        archive.write_bytes(b"replacement")
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        archive.with_suffix(".zip.sha256").write_text(f"{digest}  {archive.name}\n")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            verified_archives(self.root, self.expected)

    def test_mismatched_checksum_record_is_rejected(self):
        archive = next(self.root.glob("*webserver*.zip"))
        archive.with_suffix(".zip.sha256").write_text(f"{self.expected['Desktop']}  {archive.name}\n")
        with self.assertRaisesRegex(ValueError, "checksum record"):
            verified_archives(self.root, self.expected)

    def test_extra_artifact_is_rejected(self):
        (self.root / "unexpected.zip").touch()
        with self.assertRaisesRegex(ValueError, "Unexpected artifact"):
            verified_archives(self.root, self.expected)

    def test_valid_desktop_archive_extracts_the_setup_and_original_app(self):
        archive = next(self.root.glob("*desktop*.zip"))
        with zipfile.ZipFile(archive, "a") as package:
            for entry in (
                "Application/sidecar/runner.py", "Application/downloads/__init__.py",
                "fulminate.cmd", "module-manifest.json",
                "LICENSE", "THIRD_PARTY_LICENSES.md", "PRIVACY.md", "DISCLAIMER.md",
                "runtime-setup/bootstrap.txt", "runtime-setup/check_python_trust.py",
                "runtime-setup/check_runtime.py", "runtime-setup/manifest.json",
                "runtime-setup/runtime-setup.ps1", "runtime-setup/requirements.lock",
                "ui/dist-remote/index.html", "ui/dist-remote/.vite/manifest.json",
                "Fulminate.exe", "First_time_setup.exe",
            ):
                package.writestr(f"{self.folder(archive)}/{entry}", "fixture")
        target = self.root / "destination"
        extract_archive(archive, target)
        self.assertTrue((target / self.folder(archive) / "First_time_setup.exe").is_file())
        self.assertTrue((target / self.folder(archive) / "Fulminate.exe").is_file())

    def test_python_payload_is_rejected_before_extraction(self):
        archive = next(self.root.glob("*desktop*.zip"))
        with zipfile.ZipFile(archive, "a") as package:
            package.writestr(f"{self.folder(archive)}/python/python.exe", "installed runtime")
        target = self.root / "destination"
        with self.assertRaisesRegex(ValueError, "Unexpected runtime"):
            extract_archive(archive, target)
        self.assertFalse(target.exists())

    def test_archive_traversal_is_rejected_before_extraction(self):
        archive = next(self.root.glob("*webserver*.zip"))
        with zipfile.ZipFile(archive, "a") as package:
            package.writestr(f"{self.folder(archive)}/../outside", "unexpected content")
        target = self.root / "destination"
        with self.assertRaisesRegex(ValueError, "Invalid ZIP entry"):
            extract_archive(archive, target)
        self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
