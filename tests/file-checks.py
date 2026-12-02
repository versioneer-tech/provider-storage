# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Reject link and Action pin errors that previously passed file checks."""

from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
DOCS = runpy.run_path(str(ROOT / 'scripts/check-docs.py'))
STYLE = runpy.run_path(str(ROOT / 'scripts/check-style.py'))
REPOSITORY = 'https://github.com/versioneer-tech/provider-storage'


class DocumentationTests(unittest.TestCase):
    def test_own_repository_files_and_anchors_are_checked_locally(self):
        with tempfile.TemporaryDirectory(prefix='test-doc-links-') as temporary:
            root = Path(temporary)
            readme = root / 'README.md'
            guide = root / 'guide.md'
            (root / 'examples').mkdir()
            readme.write_text('# Project\n\n## Development\n')
            guide.write_text(f'# Guide\n\n[Setup]({REPOSITORY}#development)\n\n'
                             f'[Readme]({REPOSITORY}#readme)\n\n'
                             f'[Examples]({REPOSITORY}/tree/main/examples)\n\n'
                             f'[File]({REPOSITORY}/blob/main/README.md#development)\n')
            self.assertEqual(DOCS['check_links'](root, [readme, guide]), [])
            guide.write_text(f'# Guide\n\n[File]({REPOSITORY}/blob/main/missing.md)\n\n'
                             f'[Anchor]({REPOSITORY}/blob/main/README.md#missing)\n')
            errors = DOCS['check_links'](root, [readme, guide])
            self.assertEqual(len(errors), 2)
            self.assertIn('missing.md', errors[0])
            self.assertIn('missing anchor', errors[1])

    def test_local_links_and_assets_remain_checked(self):
        with tempfile.TemporaryDirectory(prefix='test-local-links-') as temporary:
            root = Path(temporary)
            path = root / 'README.md'
            path.write_text('# Project\n\n<a id="old-anchor"></a>\n\n'
                            '[Old](#old-anchor)\n\n![Image](missing.png)\n')
            errors = DOCS['check_links'](root, [path])
            self.assertEqual(errors, ['README.md: missing missing.png'])

    def test_other_repository_versions_are_outside_local_validation(self):
        path = ROOT / 'README.md'
        for link in [f'{REPOSITORY}/blob/v0.5.0/missing.md',
                     'https://github.com/other/project/blob/main/missing.md']:
            with self.subTest(link=link):
                self.assertIsNone(DOCS['local_target'](ROOT, path, link))

    def test_strict_site_build_rejects_anchor_and_unrecognized_link_errors(self):
        validation = yaml.safe_load((ROOT / 'mkdocs.yml').read_text()).get('validation', {})
        with tempfile.TemporaryDirectory(prefix='test-strict-docs-') as temporary:
            root = Path(temporary)
            (root / 'docs').mkdir()
            config = root / 'mkdocs.yml'
            config.write_text(yaml.safe_dump({'site_name': 'Test', 'validation': validation}))
            for link in ['#missing', 'unrecognized/']:
                with self.subTest(link=link):
                    (root / 'docs/index.md').write_text(f'# Test\n\n[Broken]({link})\n')
                    result = subprocess.run([sys.executable, '-m', 'mkdocs', 'build', '--strict',
                                             '--config-file', str(config)], capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(link, result.stderr)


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
            errors = STYLE['action_pin_errors'](root)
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
                            '  - run: |\n      # uses: an/example@tag\n')
            self.assertEqual(STYLE['action_pin_errors'](root), [])


if __name__ == '__main__':
    unittest.main()
