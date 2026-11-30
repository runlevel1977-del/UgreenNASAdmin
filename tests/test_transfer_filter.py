# -*- coding: utf-8 -*-
"""Tests for the folder-transfer extension filter."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from ugreen_app.transfer_filter import (
    ExtensionFilterError,
    count_local_files,
    file_extension,
    name_matches,
    parse_extensions,
    parse_remote_count,
    remote_count_script,
    rsync_filtered_dir_command,
    rsync_glob,
)


class TestTransferFilter(unittest.TestCase):
    def test_parse_accepts_common_spellings(self) -> None:
        self.assertEqual(parse_extensions("  "), ())
        self.assertEqual(parse_extensions("fits, fit *.FIT .jpg"), ("fits", "fit", "jpg"))

    def test_parse_rejects_shell_and_paths(self) -> None:
        self.assertEqual(parse_extensions("fits;rm"), ("fits", "rm"))
        for raw in ("../jpg", "b/c", "fits.gz", "*", "$(reboot)"):
            with self.assertRaises(ExtensionFilterError):
                parse_extensions(raw)

    def test_last_suffix_is_case_insensitive(self) -> None:
        self.assertEqual(file_extension("/volume1/astro/M42.FITS"), "fits")
        self.assertEqual(file_extension("preview.jpg"), "jpg")
        self.assertEqual(file_extension("README"), "")
        self.assertEqual(file_extension(".fits"), "fits")
        self.assertTrue(name_matches("M42.FIT", ("fit", "fits")))
        self.assertFalse(name_matches("M42.jpg", ("fit", "fits")))
        self.assertFalse(name_matches("notes", ("fit",)))
        self.assertTrue(name_matches("M42.jpg", ()))

    def test_rsync_keeps_matches_and_does_not_delete(self) -> None:
        self.assertEqual(rsync_glob("fits"), "*.[fF][iI][tT][sS]")
        self.assertEqual(rsync_glob("mp4"), "*.[mM][pP]4")
        cmd = rsync_filtered_dir_command(
            "/volume1/astro",
            "/volume2/Papa Sicherung",
            ("fits", "fit"),
        )
        self.assertIn("'--include=*.[fF][iI][tT][sS]'", cmd)
        self.assertIn("'--include=*.[fF][iI][tT]'", cmd)
        self.assertIn("'--include=*/'", cmd)
        self.assertIn("'--exclude=*'", cmd)
        self.assertNotIn("--delete", cmd)
        self.assertIn("-m", cmd)
        self.assertIn(" /volume1/astro/ ", cmd)
        self.assertIn("'/volume2/Papa Sicherung/astro'", cmd)

    def test_local_count(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.fits").write_text("x", encoding="utf-8")
            (root / "b.JPG").write_text("y", encoding="utf-8")
            sub = root / "night"
            sub.mkdir()
            (sub / "c.FIT").write_text("z", encoding="utf-8")
            self.assertEqual(count_local_files(tmp, ("fits", "fit")), (2, 1))

    def test_remote_count_roundtrip(self) -> None:
        script = remote_count_script(["/volume1/astro"], ("fits", "fit"))
        self.assertNotIn(";", script.split("awk", 1)[0])
        self.assertIn("UG_FILTER", script)
        self.assertEqual(parse_remote_count("noise\nUG_FILTER 12 40\n"), (12, 40))
        self.assertIsNone(parse_remote_count("no marker"))


if __name__ == "__main__":
    unittest.main()
