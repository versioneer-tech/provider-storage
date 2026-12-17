# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check local Markdown links and section anchors."""

from pathlib import Path
import runpy
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DOCS = runpy.run_path(str(ROOT / 'scripts/check-docs.py'))
REPOSITORY = 'https://github.com/versioneer-tech/provider-storage'


class LinkTests(unittest.TestCase):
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


if __name__ == '__main__':
    unittest.main()
