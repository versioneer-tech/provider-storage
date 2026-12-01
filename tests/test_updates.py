# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Keep image update reports useful when versions or registry lookups differ."""

from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

UPDATES = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/check-image-updates.py'))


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


if __name__ == '__main__':
    unittest.main()
