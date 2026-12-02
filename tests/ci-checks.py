# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check that documentation selection cannot skip runtime changes."""

import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/ci-checks.py"
CHECKS = runpy.run_path(str(SCRIPT))


class CheckSelectionTests(unittest.TestCase):
    def test_documentation_changes(self):
        self.assertTrue(
            CHECKS["documentation_only"](
                [
                    "README.md",
                    "docs/index.md",
                    "mkdocs.yml",
                    "docs/imgs/logo.png",
                    "docs/imgs/favicon.ico",
                ]
            )
        )

    def test_runtime_and_unknown_paths_require_full_checks(self):
        for path in [
            "aws/composition.yaml",
            "xrd.yaml",
            "composition/settings.yaml",
            "scripts/ci-checks.py",
            "tests/ci-checks.py",
            ".github/workflows/pr.yaml",
            "unknown.txt",
            "docs/requirements.txt",
            "docs/requirements.in",
            "docs/check.py",
            "docs/run.sh",
            "docs/fixtures/input.yaml",
            "docs/fixtures/input.png",
            "docs/unknown.png",
            "docs/package.json",
            "docs/uv.lock",
            "docs/unknown.txt",
            "pyproject.toml",
            "uv.lock",
        ]:
            with self.subTest(path=path):
                self.assertFalse(CHECKS["documentation_only"](["README.md", path]))

    def test_move_from_runtime_to_docs_requires_full_checks(self):
        def git(*arguments):
            if arguments[0] == "rev-parse":
                return b"1234\n"
            if arguments[0] == "diff":
                self.assertIn("--no-renames", arguments)
                return b"scripts/check.py\0docs/check.md\0"
            return b""

        with patch.dict(CHECKS["select_checks"].__globals__, {"git": git}):
            self.assertFalse(CHECKS["select_checks"]("main"))

    def test_untracked_code_requires_full_checks(self):
        def git(*arguments):
            if arguments[0] == "rev-parse":
                return b"1234\n"
            return b"README.md\0" if arguments[0] == "diff" else b"scripts/new.py\0"

        with patch.dict(CHECKS["select_checks"].__globals__, {"git": git}):
            self.assertFalse(CHECKS["select_checks"]("HEAD"))

    def test_unstaged_reversal_cannot_hide_staged_runtime_changes(self):
        with tempfile.TemporaryDirectory(prefix="test-check-selection-") as temporary:
            subprocess.run(["git", "clone", "--quiet", "--shared", str(SCRIPT.parents[1]), temporary],
                           check=True, capture_output=True)
            root = Path(temporary)
            runtime = root / "xrd.yaml"
            original = runtime.read_bytes()
            runtime.write_bytes(original + b"\n# Test runtime change.\n")
            subprocess.run(["git", "add", "xrd.yaml"], cwd=root, check=True)
            runtime.write_bytes(original)
            with (root / "README.md").open("a") as stream:
                stream.write("\nTest documentation change.\n")

            def git(*arguments):
                return subprocess.run(["git", *arguments], cwd=root, check=True,
                                      capture_output=True).stdout

            with patch.dict(CHECKS["select_checks"].__globals__, {"git": git}):
                self.assertFalse(CHECKS["select_checks"]("HEAD"))

    def test_explicit_head_ignores_local_changes(self):
        def git(*arguments):
            if arguments[0] == "rev-parse":
                return b"1234\n"
            self.assertEqual(arguments[0], "diff")
            self.assertNotIn("--cached", arguments)
            self.assertEqual(arguments[-3:], ("1234", "1234", "--"))
            return b"README.md\0"

        with patch.dict(CHECKS["select_checks"].__globals__, {"git": git}):
            self.assertTrue(CHECKS["select_checks"]("main", "HEAD"))

    def test_empty_or_unavailable_comparison_requires_full_checks(self):
        for arguments in [
            [],
            ["--base", "0" * 40, "--head", "HEAD"],
            ["--base", "HEAD", "--head", "HEAD"],
        ]:
            with self.subTest(arguments=arguments):
                result = subprocess.run(
                    [sys.executable, str(SCRIPT), *arguments],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                self.assertEqual(result.stdout, "docs_only=false\n")


if __name__ == "__main__":
    unittest.main()
