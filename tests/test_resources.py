# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Reject native reconciliation errors hidden by a ready parent Object."""

from pathlib import Path
import runpy
import unittest

R = runpy.run_path(str(Path(__file__).parent / 'integration/resources.py'))


class ResourceTests(unittest.TestCase):
    def resource(self):
        return {'metadata': {'generation': 2}, 'status': {'conditions': [
            {'type': key, 'status': 'True', 'observedGeneration': 2}
            for key in ('Ready', 'Synced')]}}

    def test_ready_resource_with_a_reconciliation_error_fails(self):
        resource = self.resource()
        self.assertTrue(R['converged'](resource))
        resource['status']['conditions'][1]['status'] = 'False'
        self.assertFalse(R['converged'](resource))

    def test_missing_and_stale_conditions_fail(self):
        resource = self.resource()
        resource['status']['conditions'][1]['observedGeneration'] = 1
        self.assertFalse(R['converged'](resource))
        resource['status']['conditions'].pop()
        self.assertFalse(R['converged'](resource))

    def test_providers_without_condition_generations_use_their_status(self):
        resource = self.resource()
        for condition in resource['status']['conditions']:
            condition.pop('observedGeneration')
        self.assertTrue(R['converged'](resource))

    def test_wrappers_select_managed_targets_and_skip_secrets(self):
        native = {'apiVersion': 'example.test/v1', 'kind': 'Bucket', 'metadata': {'name': 'test'},
                  'spec': {'forProvider': {}}}
        wrapper = {'apiVersion': 'kubernetes.m.crossplane.io/v1alpha1', 'kind': 'Object',
                   'spec': {'forProvider': {'manifest': native}}}
        self.assertIs(R['managed_manifest'](wrapper), native)
        wrapper['spec']['forProvider']['manifest'] = {'kind': 'Secret', 'data': {'key': 'test-value'}}
        self.assertIsNone(R['managed_manifest'](wrapper))

    def test_managed_bucket_without_for_provider_is_checked(self):
        bucket = {'apiVersion': 'minio.crossplane.io/v1', 'kind': 'Bucket',
                  'spec': {'providerConfigRef': {'name': 'provider-minio'}}}
        wrapper = {'apiVersion': 'kubernetes.m.crossplane.io/v1alpha1', 'kind': 'Object',
                   'spec': {'forProvider': {'manifest': bucket}}}
        self.assertIs(R['managed_manifest'](wrapper), bucket)


if __name__ == '__main__':
    unittest.main()
