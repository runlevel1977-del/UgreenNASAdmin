"""Regression checks for the narrowly scoped Pillow audit exception."""
from datetime import date
from pathlib import Path
import unittest

from tools.audit_release_dependencies import check_source_exclusion, evaluate_report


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
