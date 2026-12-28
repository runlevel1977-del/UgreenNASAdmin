"""Run the complete offline suite with isolated test-module imports."""
from __future__ import annotations

import importlib
from pathlib import Path
import re
import subprocess
import sys
import unittest


def main() -> int:
    """Run each test module separately to avoid collisions between private apps."""
    root = Path(__file__).resolve().parents[1]
    tests = root / "tests"
    failures: list[str] = []
    cases = skipped = 0

    for test in sorted(tests.glob("test_*.py")):
        if test.name == "test_fan_curve.py":
            continue
        result = subprocess.run(
            [sys.executable, "-B", "-m", "unittest", "discover", "-s", str(tests), "-p", test.name],
            cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace",
            check=False,
        )
        output = result.stdout + result.stderr
        count = re.search(r"Ran (\d+) tests?", output)
        skip = re.search(r"skipped=(\d+)", output)
        cases += int(count.group(1)) if count else 0
        skipped += int(skip.group(1)) if skip else 0
        if result.returncode:
            failures.append(test.name)
            sys.stderr.write(output)
        else:
            print(f"{test.name}: OK", flush=True)

    sys.path.insert(0, str(root))
    sys.path.insert(0, str(tests))
    fan = importlib.import_module("test_fan_curve")
    suite = unittest.TestSuite(
        unittest.FunctionTestCase(function)
        for name, function in sorted(vars(fan).items())
        if name.startswith("test_") and callable(function)
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    print(f"Offline suite: {cases} cases, {skipped} skipped, "
          f"{result.testsRun} fan tests, {len(failures)} failed modules.")
    return int(bool(failures) or not result.wasSuccessful())


if __name__ == "__main__":
    raise SystemExit(main())
