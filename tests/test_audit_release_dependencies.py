"""Regression checks for the narrowly scoped Pillow audit exception."""
from datetime import date
from pathlib import Path
import tempfile
import unittest

from tools.audit_release_dependencies import (
    check_collected_files,
    check_source_exclusion,
    evaluate_report,
    is_imagemath_artifact,
)


class AuditPolicyTests(unittest.TestCase):
    def report(self, *, package: str = "pillow", version: str = "13.0.0",
               finding: str = "CVE-2026-137940") -> dict:
        return {
            "bomFormat": "CycloneDX",
            "components": [{"bom-ref": "component", "name": package, "version": version}],
            "vulnerabilities": [{"id": finding, "affects": [{"ref": "component"}]}],
        }

    def test_only_documented_finding_is_accepted_before_expiry(self) -> None:
        self.assertEqual(evaluate_report(self.report(), date(2026, 12, 28)), ["CVE-2026-137940"])
        for report in (self.report(package="other"), self.report(version="12.3.0"),
                       self.report(finding="CVE-OTHER")):
            with self.assertRaises(ValueError):
                evaluate_report(report, date(2026, 12, 28))
        with self.assertRaises(ValueError):
            evaluate_report(self.report(), date(2027, 1, 28))

    def test_unknown_components_and_invalid_reports_fail_closed(self) -> None:
        report = self.report()
        report["vulnerabilities"][0]["affects"][0]["ref"] = "missing"
        with self.assertRaises(ValueError):
            evaluate_report(report, date(2026, 12, 28))
        with self.assertRaises(ValueError):
            evaluate_report({}, date(2026, 12, 28))

    def test_application_excludes_affected_module(self) -> None:
        check_source_exclusion(Path(__file__).resolve().parents[1])

    def test_imagemath_names_cover_module_and_extension(self) -> None:
        for name in ("PIL.ImageMath", "PIL/ImageMath.py", "ImageMath.py",
                     "PIL._imagingmath", "_imagingmath.cp312-win_amd64.pyd"):
            self.assertTrue(is_imagemath_artifact(name), name)
        for name in ("PIL.Image", "PIL._imaging", "ImageDraw.py"):
            self.assertFalse(is_imagemath_artifact(name), name)

    def test_collected_imagemath_module_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            portable = Path(folder)
            (portable / "PIL").mkdir()
            (portable / "PIL" / "ImageMath.py").write_text("# leftover\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                check_collected_files(portable)
            (portable / "PIL" / "ImageMath.py").unlink()
            (portable / "PIL" / "Image.py").write_text("# kept\n", encoding="utf-8")
            check_collected_files(portable)
