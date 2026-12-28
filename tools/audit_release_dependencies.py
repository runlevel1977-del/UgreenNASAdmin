"""Audit dependencies with one time-limited, bundle-checked Pillow exception."""
from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
EXPIRES = date(2027, 1, 28)
EXCLUDED = frozenset({"PIL.ImageMath", "PIL._imagingmath", "_imagingmath"})
APPLICATION_SOURCES = ("ugreen_nas_admin.py", "nas_ssh.py", "nas_utils.py")


def is_imagemath_artifact(name: str) -> bool:
    """Return True when a module, archive entry or file name belongs to ImageMath.

    Args:
        name: Module path, archive table of contents entry or file name.

    Returns:
        Whether the name identifies Pillow ImageMath or its C extension.
    """
    lowered = name.replace("\\", "/").lower()
    return "imagemath" in lowered or "imagingmath" in lowered


def check_source_exclusion(root: Path) -> None:
    """Require the packaging exclusion and reject direct application references."""
    spec = (root / "packaging/UgreenNASAdmin.spec").read_text(encoding="utf-8")
    if not all(f'"{name}"' in spec for name in EXCLUDED) or "excludes=EXCLUDED_PIL_MODULES" not in spec:
        raise ValueError("Pillow ImageMath packaging exclusion is missing")
    sources = [root / relative for relative in APPLICATION_SOURCES]
    sources.extend((root / "ugreen_app").rglob("*.py"))
    for path in sources:
        if not path.is_file():
            continue
        source = path.read_text(encoding="utf-8-sig")
        if "ImageMath" in source or "_imagingmath" in source:
            raise ValueError(f"ImageMath reference requires review: {path.relative_to(root)}")


def evaluate_report(report: dict, today: date) -> list[str]:
    """Return documented exceptions, rejecting every other reported vulnerability."""
    if report.get("bomFormat") != "CycloneDX" or not isinstance(report.get("components"), list):
        raise ValueError("Invalid dependency audit report")
    components = {item["bom-ref"]: item for item in report["components"] if "bom-ref" in item}
    accepted = []
    for vulnerability in report.get("vulnerabilities", []):
        affected = vulnerability.get("affects", [])
        if not affected:
            raise ValueError("Audit vulnerability has no affected component")
        for item in affected:
            component = components.get(item.get("ref"), {})
            if not (today < EXPIRES and vulnerability.get("id") == "CVE-2026-137940"
                    and component.get("name", "").lower() == "pillow"
                    and component.get("version") == "13.0.0"):
                raise ValueError(f"Unapproved audit finding: {vulnerability.get('id')} "
                                 f"{component.get('name')} {component.get('version')}")
        accepted.append(vulnerability["id"])
    return accepted


def check_collected_files(portable: Path) -> None:
    """Reject ImageMath files that PyInstaller collected next to the executable.

    Args:
        portable: Directory that contains ``UgreenNASAdmin.exe``.
    """
    if any(is_imagemath_artifact(path.name) for path in portable.rglob("*")):
        raise ValueError("ImageMath found in collected files")


def check_bundle(portable: Path) -> None:
    """Reject ImageMath in both the executable archive and collected files."""
    from PyInstaller.archive.readers import CArchiveReader

    archive = CArchiveReader(str(portable / "UgreenNASAdmin.exe"))
    pyz = archive.open_embedded_archive("PYZ.pyz")
    if any(is_imagemath_artifact(str(name)) for name in (*archive.toc, *pyz.toc)):
        raise ValueError("ImageMath found in executable archive")
    check_collected_files(portable)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--requirements", type=Path)
    args = parser.parse_args()
    check_source_exclusion(ROOT)
    args.output.unlink(missing_ok=True)
    command = [sys.executable, "-m", "pip_audit", "--format", "cyclonedx-json",
               "--output", str(args.output)]
    if args.requirements:
        command.extend(["--no-deps", "--disable-pip", "-r", str(args.requirements)])
    result = subprocess.run(command, check=False)
    if result.returncode not in (0, 1) or not args.output.is_file():
        return 1
    report = json.loads(args.output.read_text(encoding="utf-8"))
    accepted = evaluate_report(report, date.today())
    if result.returncode != 0 and not accepted:
        return 1
    for finding in accepted:
        print(f"Documented bundle exclusion: {finding}; expires {EXPIRES}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
