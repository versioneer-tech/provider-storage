# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Reject stale security inventories and preserve them if export fails."""

from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch

REQUIREMENTS = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/requirements.py"))


class RequirementTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="test-requirements-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.content = REQUIREMENTS["HEADER"] + "pyyaml==6.0.4 \\\n    --hash=sha256:test\n"
        for name in REQUIREMENTS["EXPORTS"]:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(self.content)

    def test_changed_or_missing_inventory_is_rejected(self):
        path = self.root / "docs/requirements.txt"
        exported = self.content.removeprefix(REQUIREMENTS["HEADER"])
        for content in ("pyyaml==6.0.3\n", None):
            with self.subTest(content=content):
                if content is None:
                    path.unlink()
                else:
                    path.write_text(content)
                with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, exported)):
                    with self.assertRaisesRegex(ValueError, "Stale security inventory: docs/requirements.txt"):
                        REQUIREMENTS["check"](self.root)

    def test_failed_export_preserves_existing_inventories(self):
        before = {name: (self.root / name).read_bytes() for name in REQUIREMENTS["EXPORTS"]}
        with patch("subprocess.run", side_effect=[subprocess.CompletedProcess([], 0, "replacement\n"),
                                                   subprocess.CalledProcessError(1, "uv")]):
            with self.assertRaises(subprocess.CalledProcessError):
                REQUIREMENTS["export"](self.root)
        self.assertEqual(before, {name: (self.root / name).read_bytes() for name in before})


if __name__ == "__main__":
    unittest.main()
