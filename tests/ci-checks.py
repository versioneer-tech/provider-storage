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
        self.assertTrue(CHECKS["documentation_only"]([
            "README.md", "docs/index.md", "mkdocs.yml", "docs/imgs/logo.png", "docs/imgs/favicon.ico",
        ]))

    def test_runtime_and_unknown_paths_require_full_checks(self):
        for path in [
            "aws/composition.yaml", "xrd.yaml", "scripts/ci-checks.py", ".github/workflows/pr.yaml",
            "pyproject.toml", "uv.lock", "unknown.txt", "docs/requirements.txt", "docs/check.py",
            "docs/fixtures/input.yaml", "docs/unknown.png", "docs/imgs/script.sh",
        ]:
            with self.subTest(path=path):
                self.assertFalse(CHECKS["documentation_only"](["README.md", path]))

    def test_local_runtime_changes_override_documentation_edits(self):
        with tempfile.TemporaryDirectory(prefix="test-check-selection-") as temporary:
            subprocess.run(["git", "clone", "--quiet", "--shared", str(SCRIPT.parents[1]), temporary],
                           check=True, capture_output=True)
            root = Path(temporary)

            def selected():
                return subprocess.run([sys.executable, str(SCRIPT), "--base", "HEAD"], cwd=root,
                                      check=True, capture_output=True, text=True).stdout.strip()

            (root / "README.md").write_text("# Test documentation\n")
            self.assertEqual(selected(), "docs_only=true")
            new_file = root / "scripts/new.py"
            new_file.touch()
            self.assertEqual(selected(), "docs_only=false", "untracked code")
            new_file.unlink()

            runtime = root / "xrd.yaml"
            original = runtime.read_bytes()
            runtime.write_bytes(original + b"\n# Test runtime change.\n")
            subprocess.run(["git", "add", "xrd.yaml"], cwd=root, check=True)
            runtime.write_bytes(original)
            self.assertEqual(selected(), "docs_only=false", "unstaged reversal of a staged edit")

            subprocess.run(["git", "add", "xrd.yaml"], cwd=root, check=True)
            subprocess.run(["git", "mv", "xrd.yaml", "moved.md"], cwd=root, check=True)
            self.assertEqual(selected(), "docs_only=false", "runtime file renamed to Markdown")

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
