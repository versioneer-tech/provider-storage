# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check failure boundaries in artifact policy and release selection."""

from datetime import date
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import runpy
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import subprocess

ROOT = Path(__file__).resolve().parents[1]
S = runpy.run_path(str(ROOT / 'scripts/security.py'))
R = runpy.run_path(str(ROOT / 'scripts/release.py'))
PACKAGES = runpy.run_path(str(ROOT / 'tests/integration/packages.py'))


def report(severity='HIGH', fixed=''):
    return {'Results': [{'Target': '/provider', 'Type': 'gobinary', 'Packages': [{'Name': 'stdlib', 'Version': 'v1.27.4'}],
        'Vulnerabilities': [{'VulnerabilityID': 'CVE-TEST', 'PkgName': 'stdlib', 'InstalledVersion': 'v1.27.4',
                             'Severity': severity, 'FixedVersion': fixed}]}]}


def exceptions(os_info=None):
    image = 'example.test/image@sha256:' + 'a' * 64
    return {image: {'metadata': {'image': image, 'owner': 'test-owner', 'reason': 'No patched upstream image',
        'mitigation': 'Restrict controller access', 'tracking': 'SECURITY.md#temporary-upstream-image-exceptions',
        'accepted_on': '2026-12-01', 'expires_on': '2026-12-31'},
        'unsupported_os': os_info}}


class PolicyTests(unittest.TestCase):
    def test_inventory_mismatch_blocks_scan_and_lists_affected_images(self):
        runtime = 'example.test/runtime:1@sha256:' + 'a' * 64
        other = 'example.test/other:1@sha256:' + 'b' * 64
        cases = (([], 'missing: ' + runtime),
                 ([{'declared': runtime, 'usage': 'runtime'},
                   {'declared': other, 'usage': 'test'}], 'unexpected: ' + other),
                 ([{'declared': runtime, 'usage': 'test'}], 'wrong usage: ' + runtime))
        for images, error in cases:
            with self.subTest(error=error), tempfile.TemporaryDirectory() as temporary:
                candidate = Path(temporary) / 'candidate'
                candidate.mkdir()
                (candidate / 'security-manifest.json').write_text('{}')
                (candidate / 'external-components.json').write_text(json.dumps(images))
                reports = Path(temporary) / 'reports'
                manifest = {'scope': 'production', 'version': '1.0.0', 'commit': 'a' * 40, 'packages': {}}
                scanner = unittest.mock.Mock()
                with patch.dict(S['scan'].__globals__, {
                    'verify': lambda *a, **k: manifest,
                    'unpack_source': lambda *a: None,
                    'external_images': lambda *a: [runtime],
                    'scan_command': scanner,
                }), redirect_stdout(io.StringIO()):
                    self.assertEqual(S['scan'](candidate, reports), 1)
                summary = json.loads((reports / 'scan-summary.json').read_text())
                self.assertFalse(summary['passed'])
                self.assertEqual(summary['scopes'], {})
                self.assertIn(error, summary['errors'][0])
                scanner.assert_not_called()

    def test_scanner_failure_retains_failed_summary(self):
        with tempfile.TemporaryDirectory() as temporary:
            candidate = Path(temporary) / 'candidate'
            candidate.mkdir()
            (candidate / 'security-manifest.json').write_text('{}')
            image = {'declared': 'example.test/runtime:1@sha256:' + 'a' * 64,
                     'immutable': 'example.test/runtime@sha256:' + 'a' * 64, 'usage': 'runtime'}
            (candidate / 'external-components.json').write_text(json.dumps([image]))
            reports = Path(temporary) / 'reports'
            manifest = {'scope': 'production', 'version': '1.0.0', 'commit': 'a' * 40, 'packages': {}}
            scanner = unittest.mock.Mock(side_effect=subprocess.CalledProcessError(1, 'test-scanner'))
            with patch.dict(S['scan'].__globals__, {
                'verify': lambda *a, **k: manifest,
                'unpack_source': lambda *a: None,
                'external_images': lambda *a: [image['declared']],
                'scan_command': scanner,
                'check_secrets': lambda *a: 0,
                'LOCKFILES': (),
                'run': lambda *a, **k: subprocess.CompletedProcess([], 0, '{}'),
            }), redirect_stdout(io.StringIO()):
                self.assertEqual(S['scan'](candidate, reports), 1)
            summary = json.loads((reports / 'scan-summary.json').read_text())
            self.assertFalse(summary['passed'])
            self.assertEqual(scanner.call_count, 2)
            self.assertEqual(len(summary['errors']), 2)
            self.assertTrue(all('test-scanner' in error for error in summary['errors']))

    def test_nested_images_in_both_yaml_suffixes_are_inventoried(self):
        with tempfile.TemporaryDirectory(prefix='test-image-discovery-') as temporary:
            root = Path(temporary)
            for backend in S['PACKAGES'][1:]:
                directory = root / backend / 'dependencies'
                directory.mkdir(parents=True)
                for name in ('functions.yaml', '02-providers.yaml'):
                    (directory / name).write_text('')
            kind = root / 'tests/integration/manifests/kind.yaml'
            kind.parent.mkdir(parents=True)
            kind.write_text('nodes: []\n')
            directory = root / 'examples/nested'
            directory.mkdir(parents=True)
            expected = []
            for suffix in ('yaml', 'yml'):
                reference = f'example.test/image-{suffix}:1'
                expected.append(reference)
                (directory / f'pod.{suffix}').write_text(f'image: {reference}\n')
            self.assertEqual(S['external_images'](root), sorted(expected))

    def test_old_ready_pod_does_not_complete_a_runtime_rollout(self):
        deployment = {'metadata': {'generation': 2}, 'spec': {'replicas': 1}, 'status': {
            'observedGeneration': 2, 'replicas': 2, 'updatedReplicas': 1,
            'readyReplicas': 1, 'availableReplicas': 1}}
        self.assertFalse(PACKAGES['rolled_out'](deployment))
        deployment['status']['replicas'] = 1
        self.assertTrue(PACKAGES['rolled_out'](deployment))
        deployment['status']['observedGeneration'] = 1
        self.assertFalse(PACKAGES['rolled_out'](deployment))

    def test_stopped_or_unready_runtime_does_not_complete_a_rollout(self):
        deployment = {'metadata': {'generation': 1}, 'spec': {'replicas': 1}, 'status': {
            'observedGeneration': 1, 'replicas': 1, 'updatedReplicas': 1,
            'readyReplicas': 0, 'availableReplicas': 0}}
        self.assertFalse(PACKAGES['rolled_out'](deployment))
        deployment['spec']['replicas'] = 0
        self.assertFalse(PACKAGES['rolled_out'](deployment))

    def test_old_healthy_revision_does_not_satisfy_a_new_pin(self):
        reference = 'example.test/provider@sha256:' + 'a' * 64
        package = {'status': {'currentIdentifier': reference, 'conditions': [
            {'type': key, 'status': 'True'} for key in ['Healthy', 'Installed']]}}
        revision = {'spec': {'image': reference}, 'status': {'conditions': [
            {'type': key, 'status': 'True'} for key in ['RevisionHealthy', 'RuntimeHealthy', 'RuntimeActive']]}}
        self.assertTrue(PACKAGES['ready'](package, revision, reference))
        package['status']['currentIdentifier'] = reference + 'b'
        self.assertFalse(PACKAGES['ready'](package, revision, reference + 'b'))
        package['status']['currentIdentifier'] = reference
        revision['status']['conditions'][1]['status'] = 'False'
        self.assertFalse(PACKAGES['ready'](package, revision, reference))

    def test_critical_and_fixable_high_always_block(self):
        for severity, fixed in [('CRITICAL', ''), ('CRITICAL', '1'), ('HIGH', '1')]:
            self.assertEqual(len(S['assess'](report(severity, fixed), image=True)['blocking']), 1)

    def test_image_findings_require_an_exact_active_image_exception(self):
        reference = 'example.test/image@sha256:' + 'a' * 64
        records = exceptions()
        for severity, fixed in [('HIGH', ''), ('HIGH', '1'), ('CRITICAL', ''), ('CRITICAL', '1')]:
            value = report(severity, fixed)
            for today in (date(2026, 12, 1), date(2026, 12, 30)):
                accepted = S['evaluate'](value, reference, records, today)
                self.assertEqual(len(accepted['accepted']), 1)
                self.assertFalse(accepted['blocking'] or accepted['unreviewed_high'])
                self.assertEqual(accepted['accepted'][0]['exception']['expires_on'], '2026-12-31')
            for image, today in [(reference, date(2026, 11, 30)), (reference, date(2026, 12, 31)),
                                 ('example.test/image@sha256:' + 'b' * 64, date(2026, 12, 1)),
                                 ('example.test/other@sha256:' + 'a' * 64, date(2026, 12, 1)),
                                 ('example.test/image:latest', date(2026, 12, 1)), (None, date(2026, 12, 1))]:
                result = S['evaluate'](value, image, records, today)
                self.assertEqual(len(result['blocking']) + len(result['unreviewed_high']), 1)
                self.assertFalse(result['accepted'])

    def test_active_image_exception_accepts_new_critical_findings(self):
        reference = 'example.test/image@sha256:' + 'a' * 64
        records = exceptions()
        value = report('HIGH', '1')
        value['Results'][0]['Vulnerabilities'].append({
            'VulnerabilityID': 'CVE-NEW', 'PkgName': 'new-package', 'InstalledVersion': '2',
            'Severity': 'CRITICAL', 'FixedVersion': ''})
        result = S['evaluate'](value, reference, records, date(2026, 12, 1))
        self.assertFalse(result['blocking'])
        self.assertEqual(len(result['accepted']), 2)
        self.assertEqual(result['accepted'][1]['VulnerabilityID'], 'CVE-NEW')
        self.assertEqual(len(value['Results'][0]['Vulnerabilities']), 2)

    def test_os_exception_does_not_cover_inventory_errors_or_other_versions(self):
        value = report('HIGH', '1')
        os_info = {'Family': 'alpine', 'Name': '3.20.3'}
        value['Metadata'] = {'OS': {**os_info, 'EOSL': True}}
        value['Results'].append({'Class': 'os-pkgs', 'Packages': [{'Name': 'musl', 'Version': '1'}]})
        records = exceptions(os_info)
        reference = next(iter(records))
        result = S['evaluate'](value, reference, records, date(2026, 12, 1))
        self.assertEqual(len(result['accepted_os']), 1)
        with self.assertRaisesRegex(ValueError, 'end of support'):
            S['evaluate'](value, reference, exceptions(), date(2026, 12, 1))
        for today in (date(2026, 11, 30), date(2026, 12, 31)):
            with self.assertRaisesRegex(ValueError, 'end of support'):
                S['evaluate'](value, reference, records, today)
        for field, changed in [('Family', 'debian'), ('Name', '3.19.0')]:
            value['Metadata']['OS'] = {**os_info, 'EOSL': True, field: changed}
            with self.assertRaisesRegex(ValueError, 'end of support'):
                S['evaluate'](value, reference, records, date(2026, 12, 1))
        value['Metadata']['OS'] = {**os_info, 'EOSL': True}
        value['Results'].pop()
        with self.assertRaisesRegex(ValueError, 'OS package inventory'):
            S['evaluate'](value, reference, records, date(2026, 12, 1))

    def test_active_image_exception_cannot_accept_missing_inventory(self):
        records = exceptions()
        for value in [{}, {'Results': []}, {'Results': [{'Packages': []}]}]:
            with self.assertRaisesRegex(ValueError, 'inventory'):
                S['evaluate'](value, next(iter(records)), records, date(2026, 12, 1))

    def test_exception_policy_requires_owner_evidence_and_short_expiry(self):
        policy = json.loads((ROOT / 'scripts/vulnerability-exceptions.json').read_text())
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'exceptions.json'
            path.write_text(json.dumps({**policy, 'expires_on': '2027-01-01'}))
            records = S['load_exceptions'](path)
            for record in records.values():
                for field in ('owner', 'reason', 'mitigation', 'tracking', 'accepted_on'):
                    self.assertEqual(record['metadata'][field], policy[field])
            for field, invalid in [('owner', ''), ('reason', ''), ('mitigation', ''), ('tracking', ''),
                                   ('accepted_on', ''), ('expires_on', ''), ('expires_on', '2026-12-01'),
                                   ('expires_on', '2027-01-02')]:
                value = {**policy, field: invalid}
                path.write_text(json.dumps(value))
                with self.assertRaises(ValueError):
                    S['load_exceptions'](path)
            value = json.loads(json.dumps(policy))
            value['exceptions'][0]['sources'] = []
            path.write_text(json.dumps(value))
            with self.assertRaisesRegex(ValueError, 'upstream evidence'):
                S['load_exceptions'](path)

    def test_exception_policy_requires_unique_immutable_images_and_exact_os(self):
        policy = json.loads((ROOT / 'scripts/vulnerability-exceptions.json').read_text())
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'exceptions.json'
            for field, invalid in [('image', 'example.test/image:latest'), ('image', None),
                                   ('unsupported_os', {}), ('unsupported_os', {'Family': 'alpine'}),
                                   ('unsupported_os', {'Family': 'alpine', 'Name': ''})]:
                value = json.loads(json.dumps(policy))
                value['exceptions'][0][field] = invalid
                path.write_text(json.dumps(value))
                with self.assertRaises(ValueError):
                    S['load_exceptions'](path)
            policy['exceptions'].append(policy['exceptions'][0])
            path.write_text(json.dumps(policy))
            with self.assertRaisesRegex(ValueError, 'Duplicate'):
                S['load_exceptions'](path)

    def test_changed_policy_requires_a_rescan(self):
        policy_hash = S['checksum'](ROOT / 'scripts/vulnerability-exceptions.json')
        for current, saved in [('changed', policy_hash), (policy_hash, 'changed')]:
            with self.assertRaisesRegex(ValueError, 'rescan'):
                S['verify_scan_policy']({'exceptions_sha256': current,
                    'files': {'vulnerability-exceptions.json': saved}}, Path('reports'), [])

    def test_publication_reapplies_image_exceptions_and_current_date_to_raw_reports(self):
        policy_hash = S['checksum'](ROOT / 'scripts/vulnerability-exceptions.json')
        summary = {'exceptions_sha256': policy_hash, 'files': {'vulnerability-exceptions.json': policy_hash}}
        images = [{'immutable': reference, 'usage': 'runtime'} for reference in S['load_exceptions']()]
        with tempfile.TemporaryDirectory() as temporary:
            reports = Path(temporary)
            source = report()
            source['Results'][0]['Vulnerabilities'] = []
            (reports / 'source.json').write_text(json.dumps(source))
            for index in range(len(images)):
                (reports / f'external-{index:02d}.json').write_text(json.dumps(report('CRITICAL')))
            S['verify_scan_policy'](summary, reports, images, date(2026, 12, 1))
            for today in (date(2026, 11, 30), date(2026, 12, 31)):
                with self.assertRaisesRegex(ValueError, 'expired exceptions'):
                    S['verify_scan_policy'](summary, reports, images, today)
            (reports / 'source.json').write_text(json.dumps(report('CRITICAL')))
            with self.assertRaisesRegex(ValueError, 'source'):
                S['verify_scan_policy'](summary, reports, images, date(2026, 12, 1))
            (reports / 'source.json').write_text(json.dumps(source))
            (reports / 'external-00.json').write_text('{}')
            with self.assertRaisesRegex(ValueError, 'inventory'):
                S['verify_scan_policy'](summary, reports, images, date(2026, 12, 1))
            (reports / 'external-00.json').unlink()
            with self.assertRaises(FileNotFoundError):
                S['verify_scan_policy'](summary, reports, images, date(2026, 12, 1))

    def test_missing_inventory_and_unsupported_os_fail(self):
        for value in [{}, {'Results': []}, {'Results': [{'Packages': []}]}]:
            with self.assertRaisesRegex(ValueError, 'inventory'):
                S['assess'](value, image=True)
        value = report()
        value['Metadata'] = {'OS': {'Family': 'alpine', 'Name': '3.18', 'EOSL': True}}
        with self.assertRaisesRegex(ValueError, 'end of support'):
            S['assess'](value, image=True)

    def test_go_inventory_requires_a_versioned_standard_library(self):
        value = report()
        value['Results'][0]['Packages'] = [{'Name': 'some/module', 'Version': 'v1'}]
        with self.assertRaisesRegex(ValueError, 'standard library'):
            S['assess'](value, image=True)

    def test_source_unpack_rejects_traversal_and_links(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name, kind in [('../outside', tarfile.REGTYPE), ('link', tarfile.SYMTYPE)]:
                with tarfile.open(root / 'source.tar.gz', 'w:gz') as archive:
                    member = tarfile.TarInfo(name)
                    member.type = kind
                    archive.addfile(member, io.BytesIO())
                with self.assertRaisesRegex(ValueError, 'Unsafe'):
                    S['unpack_source'](root / 'source.tar.gz', root / 'out')

    def test_sbom_needs_inventory_and_exact_source_identity(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'sbom.json'
            for value in [{}, {'bomFormat': 'CycloneDX', 'components': [{}]}]:
                path.write_text(json.dumps(value))
                with self.assertRaises(ValueError):
                    S['check_sbom'](path, 'a' * 40)

    def test_fixture_exclusion_expires_on_any_file_change(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / 'fixture.yaml'
            path.write_text('synthetic fixture\n')
            finding = {'File': str(path), 'RuleID': 'test-rule'}
            exclusions = {'fixture.yaml': {'rules': ['test-rule'], 'sha256': S['checksum'](path)}}
            self.assertTrue(S['secret_is_fixture'](finding, root, exclusions))
            path.write_text('different fixture\n')
            self.assertFalse(S['secret_is_fixture'](finding, root, exclusions))


class ReleaseTests(unittest.TestCase):
    def test_selects_latest_stable_and_only_newer_rc(self):
        releases = [{'tag_name': value} for value in ['1.2.0', '1.1.9', '1.3.0-rc.2', '1.3.0-rc.10', '1.1.0-rc.9']]
        self.assertEqual(S['select_releases'](releases)['include'], [{'tag': '1.2.0'}, {'tag': '1.3.0-rc.10'}])
        self.assertEqual(S['select_releases'](releases, '1.1.9')['include'], [{'tag': '1.1.9'}])
        with self.assertRaises(ValueError):
            S['select_releases'](releases, '1.9.9')

    def test_missing_release_evidence_and_drafts_do_not_pass(self):
        with self.assertRaises(ValueError):
            S['select_releases']([])
        with self.assertRaises(ValueError):
            S['select_releases']([{'tag_name': '1.2.0', 'draft': True}], published_tags=['1.2.0'])
        self.assertEqual(S['select_releases']([], published_tags=['1.2.0'])['include'], [{'tag': '1.2.0'}])

    def test_release_identity_accepts_a_commit_on_the_protected_branch(self):
        commit = 'a' * 40
        responses = {
            'repos/example/repo': {'default_branch': 'main'},
            'repos/example/repo/branches/main': {'protected': True},
            f'repos/example/repo/compare/{commit}...main': {'merge_base_commit': {'sha': commit}},
        }
        with patch.dict(R['qualify'].__globals__, {'api': responses.__getitem__}):
            R['qualify']('example/repo', commit)

    def test_release_qualification_rejects_unprotected_or_unrelated_commit(self):
        commit = 'a' * 40
        for protected, ancestor, message in [(False, commit, 'not protected'), (True, 'b' * 40, 'not on the default branch')]:
            with self.subTest(protected=protected, ancestor=ancestor):
                responses = {
                    'repos/example/repo': {'default_branch': 'main'},
                    'repos/example/repo/branches/main': {'protected': protected},
                    f'repos/example/repo/compare/{commit}...main': {'merge_base_commit': {'sha': ancestor}},
                }
                with patch.dict(R['qualify'].__globals__, {'api': responses.__getitem__}), self.assertRaisesRegex(ValueError, message):
                    R['qualify']('example/repo', commit)

    def test_older_stable_and_rc_cannot_advance_latest(self):
        releases = [{'tag_name': '2.0.0'}, {'tag_name': '3.0.0-rc.1', 'prerelease': True}]
        self.assertFalse(R['advances_latest']('1.9.9', releases))
        self.assertFalse(R['advances_latest']('3.0.0-rc.2', releases))
        self.assertTrue(R['advances_latest']('2.1.0', releases))

    def test_release_tag_must_have_a_valid_version_and_match_the_commit(self):
        security = R['check_tag'].__globals__['SECURITY']
        commit = 'a' * 40
        with patch.object(security, 'run', return_value=subprocess.CompletedProcess([], 0, stdout=commit + '\n')):
            R['check_tag']('1.2.3', commit)
            with self.assertRaisesRegex(ValueError, 'does not identify this commit'):
                R['check_tag']('1.2.3', 'b' * 40)
            with self.assertRaisesRegex(ValueError, 'Invalid release tag'):
                R['check_tag']('v1.2.3', commit)

    def test_publication_refuses_to_replace_a_registry_tag(self):
        security = R['publish'].__globals__['SECURITY']
        manifest = {'packages': {'api': {'image': 'example.test/api', 'image_digest': 'sha256:' + 'a' * 64}}}
        with patch.object(security, 'verify', return_value=manifest), patch.object(security, 'run') as run:
            with patch.dict(R['publish'].__globals__, {'pages': lambda path: []}):
                with patch('subprocess.run', return_value=subprocess.CompletedProcess([], 0, stdout='sha256:' + 'b' * 64)):
                    with self.assertRaisesRegex(ValueError, 'already identifies another package'):
                        R['publish']('example/repo', Path('candidate'), Path('reports'), '1.2.3', 'a' * 40, 1, 2, 3)
        run.assert_not_called()

    def test_scan_bundle_is_reproducible_after_partial_upload(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            reports = root / 'reports'
            reports.mkdir()
            (reports / 'scan.json').write_text('{}\n')
            R['bundle_reports'](reports, root / 'a.tar.gz')
            R['bundle_reports'](reports, root / 'b.tar.gz')
            self.assertEqual((root / 'a.tar.gz').read_bytes(), (root / 'b.tar.gz').read_bytes())


if __name__ == '__main__':
    unittest.main()
