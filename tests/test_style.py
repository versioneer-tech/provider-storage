# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check immutable Action pins in all supported YAML locations."""

from pathlib import Path
import runpy
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
STYLE = runpy.run_path(str(ROOT / 'scripts/check-style.py'))


class ActionPinTests(unittest.TestCase):
    def test_both_yaml_suffixes_and_nested_actions_are_checked(self):
        with tempfile.TemporaryDirectory(prefix='test-action-pins-') as temporary:
            root = Path(temporary)
            paths = ['.github/workflows/nested/test.yml', '.github/workflows/test.yaml',
                     '.github/actions/nested/check/action.yml', '.github/actions/check/action.yaml']
            for name in paths:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('steps:\n  - uses: actions/checkout@v7\n')
            errors = STYLE['check_action_pins'](root)
            self.assertEqual(len(errors), len(paths))
            for name in paths:
                self.assertTrue(any(name in error for error in errors))

    def test_local_and_immutable_actions_pass_without_parsing_run_text(self):
        with tempfile.TemporaryDirectory(prefix='test-action-pins-') as temporary:
            root = Path(temporary)
            path = root / '.github/workflows/test.yml'
            path.parent.mkdir(parents=True)
            path.write_text('steps:\n  - uses: ./local/action\n'
                            '  - uses: actions/checkout@' + 'a' * 40 + '\n'
                            '  - uses: docker://alpine:3@sha256:' + 'b' * 64 + '\n'
                            '  - run: |\n      # uses: an/example@tag\n')
            self.assertEqual(STYLE['check_action_pins'](root), [])
            path.write_text('steps:\n  - uses: docker://alpine:3\n')
            self.assertEqual(len(STYLE['check_action_pins'](root)), 1)


if __name__ == '__main__':
    unittest.main()
