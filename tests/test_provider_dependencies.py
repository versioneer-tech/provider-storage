# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check the family dependency contract for digest-pinned providers."""

import copy
from pathlib import Path
import runpy
import unittest

S = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/provider-dependencies.py'))


class DependencyTests(unittest.TestCase):
    def setUp(self):
        self.family = 'example.test/provider-family:v2.10.0@sha256:' + 'a' * 64
        self.service = 'example.test/provider-service:v2.10.0@sha256:' + 'b' * 64
        self.documents = [{'spec': {'package': self.family}},
                          {'spec': {'package': self.service, 'skipDependencyResolution': True}}]
        self.metadata = {self.family: {'spec': {}}, self.service: {'spec': {'dependsOn': [
            {'provider': 'example.test/provider-family', 'version': 'v2.10.0'}]}}}

    def test_explicit_matching_family_passes(self):
        S['validate'](self.documents, self.metadata)

    def test_missing_or_wrong_family_fails(self):
        with self.assertRaisesRegex(ValueError, 'Missing explicit'):
            S['validate'](self.documents[1:], self.metadata)
        documents = copy.deepcopy(self.documents)
        documents[0]['spec']['package'] = self.family.replace('v2.10.0', 'v2.9.0')
        metadata = {**self.metadata, documents[0]['spec']['package']: {'spec': {}}}
        with self.assertRaisesRegex(ValueError, 'does not satisfy'):
            S['validate'](documents, metadata)

    def test_automatic_resolution_cannot_replace_the_pinned_graph(self):
        self.documents[1]['spec']['skipDependencyResolution'] = False
        with self.assertRaisesRegex(ValueError, 'installed explicitly'):
            S['validate'](self.documents, self.metadata)

    def test_unknown_constraints_and_mutable_references_fail(self):
        self.metadata[self.service]['spec']['dependsOn'][0]['version'] = '>=2.0.0'
        with self.assertRaisesRegex(ValueError, 'Unsupported'):
            S['validate'](self.documents, self.metadata)
        with self.assertRaisesRegex(ValueError, 'immutable digest'):
            S['reference_parts']('example.test/provider:v2.10.0')


if __name__ == '__main__':
    unittest.main()
