# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Keep image update reports useful when versions or registry lookups differ."""

from pathlib import Path
import json
import runpy
import tempfile
import unittest
from unittest.mock import patch

UPDATES = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/check-image-updates.py'))
TOOLS = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/check-tool-updates.py'))


class ImageUpdateTests(unittest.TestCase):
    def test_majors_are_separate_and_prereleases_are_excluded(self):
        value = UPDATES['newer_tags']('v1.2.3', ['v1.2.4', 'v1.3.0', 'v2.0.0', 'v2.1.0-rc.1', 'v3.0.0-alpine'])
        self.assertEqual(value, {'patch_or_rebuild': 'v1.2.4', 'minor': 'v1.3.0', 'major': 'v2.0.0'})

    def test_digest_change_is_reported_for_a_tag_without_versions(self):
        current = 'sha256:' + 'b' * 64
        with patch.dict(UPDATES['check_reference'].__globals__, {'crane': lambda *args: current}):
            value = UPDATES['check_reference']('example.test/minio:latest@sha256:' + 'a' * 64)
        self.assertTrue(value['digest_changed'])
        self.assertEqual(value['version_check'], 'same_tag_digest_only')

    def test_failed_registry_does_not_hide_other_results(self):
        def check(reference):
            if reference == 'bad':
                raise ValueError('registry unavailable')
            return {'reference': reference}
        self.assertEqual(UPDATES['check_all'](['bad', 'good'], check), [
            {'reference': 'bad', 'error': 'registry unavailable'}, {'reference': 'good'}])


class ToolUpdateTests(unittest.TestCase):
    def test_chart_and_annotated_hook_release_are_reported(self):
        with tempfile.TemporaryDirectory(prefix='test-tool-updates-') as temporary:
            root = Path(temporary)
            (root / 'scripts').mkdir()
            (root / 'scripts/tools.json').write_text('{}')
            (root / 'scripts/components.json').write_text(json.dumps({'artifacts': {
                'crossplane-chart': {'url': 'https://charts.crossplane.io/stable/crossplane-2.4.4.tgz'}}}))
            (root / '.python-version').write_text('3.13')
            (root / '.pre-commit-config.yaml').write_text(
                'repos:\n  - repo: https://github.com/pre-commit/pre-commit-hooks\n    rev: old\n')

            def fetch(url, structured=True):
                if 'python.org' in url:
                    return '<a href="3.13.5/">3.13.5</a>'
                if url.endswith('index.yaml'):
                    return 'entries:\n  crossplane:\n    - version: 2.5.0-rc.1\n    - version: 2.4.5\n'
                if url.endswith('/releases/latest'):
                    return {'tag_name': 'v6.0.0'}
                if '/git/ref/' in url:
                    return {'object': {'type': 'tag', 'url': 'https://api.github.com/tag'}}
                return {'object': {'type': 'commit', 'sha': 'new'}}

            with patch.dict(TOOLS['main'].__globals__, {'ROOT': root, 'fetch': fetch}), patch(
                    'sys.argv', ['check-tool-updates.py', '--reports', str(root / 'reports')]):
                self.assertFalse(TOOLS['main']())
            tools = {item['tool']: item for item in json.loads((root / 'reports/updates.json').read_text())['tools']}
            self.assertEqual(tools['crossplane-chart']['latest'], '2.4.5')
            hook = tools['https://github.com/pre-commit/pre-commit-hooks']
            self.assertEqual(hook['latest_commit'], 'new')
            self.assertTrue(hook['update_available'])


if __name__ == '__main__':
    unittest.main()
