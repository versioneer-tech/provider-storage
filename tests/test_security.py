# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check failure boundaries in artifact policy and release selection."""

import hashlib
import io
import json
import runpy
import subprocess
import tarfile
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
SECURITY = runpy.run_path(str(ROOT / "scripts/security.py"))
RELEASE = runpy.run_path(str(ROOT / "scripts/release.py"))
PACKAGES = runpy.run_path(str(ROOT / "tests/integration/packages.py"))
DIGEST = "sha256:" + "a" * 64
TEST_IMAGE = "example.com/test/image@" + DIGEST


def report(*findings, os_info=None):
    return {"Metadata": {"OS": os_info} if os_info is not None else {},
            "Results": [{"Type": "gobinary", "Packages": [{"Name": "stdlib", "Version": "v1.27.1"}],
                         "Vulnerabilities": list(findings)}]}


class ScanPolicyTests(unittest.TestCase):
    def test_critical_and_high_block(self):
        findings = [{"VulnerabilityID": "test-critical", "Severity": "CRITICAL"},
                    {"VulnerabilityID": "test-high", "Severity": "HIGH", "FixedVersion": "2.0"},
                    {"VulnerabilityID": "test-unfixed", "Severity": "HIGH"},
                    {"VulnerabilityID": "test-medium", "Severity": "MEDIUM"}]
        result = SECURITY["assess"](report(*findings))
        self.assertEqual([item["VulnerabilityID"] for item in result["blocking"]], ["test-critical", "test-high", "test-unfixed"])
        self.assertEqual([item["VulnerabilityID"] for item in result["unfixed_high"]], ["test-unfixed"])

    def test_scratch_go_images_have_no_os_inventory(self):
        self.assertEqual(SECURITY["assess"](report(), scope=TEST_IMAGE)["packages"], 1)

    def test_image_inventory_requires_os_packages_and_go_standard_library(self):
        with self.assertRaises(ValueError):
            SECURITY["assess"](report(os_info={"Family": "debian", "Name": "13"}), scope=TEST_IMAGE)
        data = report()
        data["Results"][0]["Packages"] = [{"Name": "example.com/module", "Version": "v1.0.0"}]
        with self.assertRaises(ValueError):
            SECURITY["assess"](data, scope=TEST_IMAGE)

    def test_inventory_mismatch_blocks_scan_and_lists_affected_images(self):
        runtime = 'example.test/runtime:1@sha256:' + 'a' * 64
        other = 'example.test/other:1@sha256:' + 'b' * 64
        cases = (([], 'missing: ' + runtime),
                 ([{'declared': runtime, 'usage': 'runtime'},
                   {'declared': other, 'usage': 'test'}], 'unexpected: ' + other),
                 ([{'declared': runtime, 'usage': 'test'}], 'wrong usage: ' + runtime),
                 ([{'declared': runtime, 'usage': 'runtime', 'immutable': TEST_IMAGE}],
                  'does not match the declared pin: ' + runtime))
        for images, error in cases:
            with self.subTest(error=error), tempfile.TemporaryDirectory() as temporary:
                candidate = Path(temporary) / 'candidate'
                candidate.mkdir()
                (candidate / 'security-manifest.json').write_text('{}')
                (candidate / 'external-components.json').write_text(json.dumps(images))
                reports = Path(temporary) / 'reports'
                manifest = {'scope': 'production', 'version': '1.0.0', 'commit': 'a' * 40, 'packages': {}}
                scanner = unittest.mock.Mock()
                with patch.dict(SECURITY['scan'].__globals__, {
                    'verify': lambda *a, **k: manifest,
                    'unpack_source': lambda *a: None,
                    'external_images': lambda *a: [runtime],
                    'immutable_image': lambda reference: runtime,
                    'scan_command': scanner,
                }), redirect_stdout(io.StringIO()):
                    self.assertEqual(SECURITY['scan'](candidate, reports), 1)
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
            with patch.dict(SECURITY['scan'].__globals__, {
                'verify': lambda *a, **k: manifest,
                'unpack_source': lambda *a: None,
                'external_images': lambda *a: [image['declared']],
                    'immutable_image': lambda reference: image['immutable'],
                'scan_command': scanner,
                'check_secrets': lambda *a: 0,
                'LOCKFILES': (),
                'run': lambda *a, **k: subprocess.CompletedProcess([], 0, '{}'),
            }), redirect_stdout(io.StringIO()):
                self.assertEqual(SECURITY['scan'](candidate, reports), 1)
            summary = json.loads((reports / 'scan-summary.json').read_text())
            self.assertFalse(summary['passed'])
            self.assertEqual(scanner.call_count, 2)
            self.assertEqual(len(summary['errors']), 2)
            self.assertTrue(all('test-scanner' in error for error in summary['errors']))

    def test_native_test_audit_findings_are_advisory_when_trivy_is_clean(self):
        with tempfile.TemporaryDirectory() as temporary:
            candidate = Path(temporary) / 'candidate'
            candidate.mkdir()
            (candidate / 'security-manifest.json').write_text('{}')
            (candidate / 'external-components.json').write_text('[]')
            reports = Path(temporary) / 'reports'
            manifest = {'scope': 'test', 'version': '1.0.0', 'commit': 'a' * 40, 'packages': {}}

            def trivy_scan(arguments, _log):
                result = report()
                result['Results'][0]['Target'] = 'requirements.txt'
                arguments[arguments.index('--output') + 1].write_text(json.dumps(result))

            def trivy_run(arguments, **_kwargs):
                if 'convert' in arguments:
                    destination = arguments[arguments.index('--output') + 1]
                    destination.write_text(json.dumps({'bomFormat': 'CycloneDX', 'components': [{}]}))
                return subprocess.CompletedProcess(arguments, 0, '{}')

            def python_audit(arguments, **_kwargs):
                destination = Path(arguments[arguments.index('--output') + 1])
                destination.write_text(json.dumps({'dependencies': dependencies}))
                return subprocess.CompletedProcess(arguments, status)

            dependencies = [{'vulns': [{'id': 'test-advisory'}]}]
            status = 1
            with patch.dict(SECURITY['scan'].__globals__, {
                'verify': lambda *a, **k: manifest,
                'unpack_source': lambda *a: None,
                'external_images': lambda *a: [],
                'scan_command': trivy_scan,
                'run': trivy_run,
            }), patch('subprocess.run', side_effect=python_audit), redirect_stdout(io.StringIO()):
                self.assertEqual(SECURITY['scan'](candidate, reports, scope='test'), 0)
                dependencies = [{'name': 'incomplete-inventory'}]
                status = 0
                self.assertEqual(SECURITY['scan'](candidate, reports.parent / 'incomplete', scope='test'), 1)
            summary = json.loads((reports / 'scan-summary.json').read_text())
            self.assertFalse(summary['passed'])
            self.assertEqual(summary['errors'], [])
            self.assertEqual(summary['test_audit_findings'], {'tests/requirements.txt': 1})
            self.assertIn('**REVIEW**', (reports / 'summary.md').read_text())
            incomplete = json.loads((reports.parent / 'incomplete/scan-summary.json').read_text())
            self.assertIn('Missing native dependency inventory: tests/requirements.txt', incomplete['errors'])

    def test_image_inventory_discovers_nested_yaml_suffixes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for backend in SECURITY["PACKAGES"][1:]:
                directory = root / backend / "dependencies"
                directory.mkdir(parents=True)
                for name in ("functions.yaml", "02-providers.yaml"):
                    (directory / name).touch()
            for directory in ("minio/dependencies/nested", "examples/nested", "tests/integration/manifests"):
                (root / directory).mkdir(parents=True)
            (root / "tests/integration/manifests/kind.yaml").write_text("nodes: []\n")
            runtime, fixtures = set(), set()
            for suffix in ("yml", "yaml"):
                package = f"xpkg.crossplane.io/test/function-{suffix}:v1.0.0"
                fixture = f"example.com/test/fixture-{suffix}:1.0"
                (root / f"minio/dependencies/nested/function.{suffix}").write_text(f"spec:\n  package: {package}\n")
                (root / f"examples/nested/pod.{suffix}").write_text(f"image: {fixture}\n")
                runtime.add(package)
                fixtures.add(fixture)
            self.assertEqual(set(SECURITY["external_images"](root, "production")), runtime)
            self.assertEqual(set(SECURITY["external_images"](root, "test")), fixtures)
            (root / "minio/dependencies/functions.yaml").unlink()
            with self.assertRaises(FileNotFoundError):
                SECURITY["external_images"](root, "production")


class PackageTests(unittest.TestCase):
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


class VulnerabilityExceptionTests(unittest.TestCase):
    def setUp(self):
        self.advisory = "CVE-2026-1000"
        self.today = date(2026, 12, 16)
        self.finding = {"VulnerabilityID": self.advisory, "Severity": "HIGH",
                        "PkgName": "test-package", "InstalledVersion": "1.0"}
        self.image = {"type": "image", "scope": TEST_IMAGE, "severity": "HIGH",
                      "advisories": [self.advisory], "accepted_on": "2026-12-16",
                      "accepted_by": "maintainer@example.com", "accepted_reason": "Awaiting an upstream rebuild."}
        self.dependency = {**self.image, "type": "dependency", "scope": "source",
                           "package": "test-package", "installed_version": "1.0",
                           "dependencies_sha256": SECURITY["dependency_checksum"]("source", report(self.finding))}
        del self.dependency["accepted_reason"]
        self.os_acceptance = {"family": "alpine", "version": "3.20.3"}
        self.image_with_os = {**self.image, "end_of_life_os": self.os_acceptance}

    def policy(self, *entries):
        return json.dumps({"schema": 5, "exceptions": entries})

    def assess(self, entries, *findings, scope=TEST_IMAGE, today=None):
        exceptions = SECURITY["parse_vulnerability_exceptions"](self.policy(*entries))
        return SECURITY["assess"](report(*findings), scope, exceptions, today or self.today)

    def test_exact_image_and_severity_accept_only_listed_advisories(self):
        alias = "GHSA-6v7p-g79w-8964"
        entry = {**self.image, "advisories": [self.advisory, alias]}
        finding = {**self.finding, "FixedVersion": "2.0"}
        result = self.assess(
            [entry], finding, {**finding, "VulnerabilityID": alias, "PkgName": "another-package"},
            {**finding, "Severity": "CRITICAL"}, {**finding, "VulnerabilityID": "CVE-2026-2000"})
        self.assertEqual([item["VulnerabilityID"] for item in result["accepted"]], [self.advisory, alias])
        self.assertEqual(result["accepted"][0]["exception"], entry)
        self.assertEqual([item["VulnerabilityID"] for item in result["blocking"]], [self.advisory, "CVE-2026-2000"])
        for scope in ("source", "example.com/other/image@" + DIGEST, TEST_IMAGE[:-1] + "b"):
            with self.subTest(scope=scope):
                self.assertEqual(len(self.assess([entry], finding, scope=scope)["blocking"]), 1)

    def test_no_expiry_and_available_fix_requires_a_reason(self):
        entry = {**self.image, "severity": "CRITICAL"}
        del entry["accepted_reason"]
        finding = {**self.finding, "Severity": "CRITICAL"}
        for today, accepted in ((date(2026, 12, 15), False), (self.today, True), (date(2027, 12, 16), True)):
            with self.subTest(today=today):
                self.assertEqual(bool(self.assess([entry], finding, today=today)["accepted"]), accepted)
        fixed = {**finding, "FixedVersion": "2.0"}
        self.assertEqual(len(self.assess([entry], fixed)["blocking"]), 1)
        self.assertEqual(len(self.assess([{**entry, "accepted_reason": "Awaiting rebuild."}], fixed)["accepted"]), 1)
        self.assertEqual(len(self.assess([], finding)["blocking"]), 1)

    def test_unfixed_high_matches_exact_inventory_package_and_version(self):
        entries = [self.dependency]
        result = self.assess(entries, self.finding, scope="source")
        self.assertEqual(result["blocking"], [])
        self.assertEqual(len(result["unfixed_high"]), 1)
        self.assertEqual(result["accepted"][0]["exception"], self.dependency)
        for change in ({"PkgName": "other"}, {"InstalledVersion": "2.0"}, {"Severity": "CRITICAL"},
                       {"FixedVersion": "2.0"}, {"VulnerabilityID": "CVE-2026-2000"}):
            with self.subTest(change=change):
                self.assertEqual(len(self.assess(entries, {**self.finding, **change}, scope="source")["blocking"]), 1)
        data = report(self.finding)
        data["Results"][0]["Packages"][0]["Version"] = "v1.28.0"
        exceptions = SECURITY["parse_vulnerability_exceptions"](self.policy(*entries))
        self.assertEqual(len(SECURITY["assess"](data, "source", exceptions, self.today)["blocking"]), 1)
        self.assertEqual(len(self.assess([self.image], self.finding)["blocking"]), 1)

    def test_invalid_or_overlapping_acceptances_fail_closed(self):
        parse = SECURITY["parse_vulnerability_exceptions"]
        for malformed in (None, {}, {"schema": 5}, {"schema": 4, "exceptions": []},
                          {"schema": 5, "exceptions": {}}, {"schema": 5, "exceptions": [None]}):
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                parse(json.dumps(malformed))
        for change in ({"type": []}, {"scope": "example.com/test/image:latest"}, {"scope": "source"},
                       {"severity": "LOW"}, {"advisories": []}, {"advisories": "*"}, {"advisories": [None]},
                       {"advisories": [self.advisory] * 2}, {"accepted_by": "maintainer"},
                       {"accepted_on": "20261216"}, {"accepted_on": None},
                       {"accepted_reason": ""}, {"expires_on": "2026-12-26"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                parse(self.policy({**self.image, **change}))
        for change in ({"dependencies_sha256": "invalid"}, {"package": ""}, {"severity": "CRITICAL"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                parse(self.policy({**self.dependency, **change}))
        overlap = {"advisories": [self.advisory, "CVE-2026-2000"]}
        for entry in (self.image, self.dependency):
            with self.subTest(scope=entry["scope"]), self.assertRaises(ValueError):
                parse(self.policy(entry, {**entry, **overlap}))
        for change in ({"family": ""}, {"version": None}, {"accepted_on": "2026-12-16"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                parse(self.policy({**self.image, "end_of_life_os": {**self.os_acceptance, **change}}))
        with self.assertRaises(ValueError):
            parse(self.policy({**self.dependency, "end_of_life_os": self.os_acceptance}))
        with self.assertRaisesRegex(ValueError, "Duplicate image OS exception"):
            parse(self.policy(self.image_with_os, {**self.image_with_os, "severity": "CRITICAL"}))

    def test_image_exception_cannot_cover_unsupported_os_or_missing_inventory(self):
        exceptions = SECURITY["parse_vulnerability_exceptions"](self.policy(self.image))
        data = report({**self.finding, "FixedVersion": "2.0"}, {**self.finding, "Severity": "CRITICAL"},
                      os_info={"Family": "alpine", "Name": "3.20.3", "EOSL": True})
        data["Results"].append({"Class": "os-pkgs", "Packages": [{"Name": "musl", "Version": "1"}]})
        with self.assertRaisesRegex(SECURITY["UnsupportedImageOS"], "end of support") as error:
            SECURITY["assess"](data, TEST_IMAGE, exceptions, self.today)
        self.assertEqual(len(error.exception.assessment["accepted"]), 1)
        self.assertEqual(len(error.exception.assessment["blocking"]), 1)
        for data in ({}, {"Results": []}, {"Results": [{"Packages": []}]}):
            with self.subTest(data=data), self.assertRaisesRegex(ValueError, "inventory"):
                SECURITY["assess"](data, TEST_IMAGE, exceptions, self.today)

    def test_os_acceptance_matches_exact_image_and_os_and_preserves_other_checks(self):
        assess = SECURITY["assess"]
        os_only = {key: value for key, value in self.image_with_os.items()
                   if key not in {"advisories", "severity"}}
        exceptions = SECURITY["parse_vulnerability_exceptions"](self.policy(os_only))
        os_info = {"Family": "alpine", "Name": "3.20.3", "EOSL": True}
        finding = {**self.finding, "FixedVersion": "2.0"}
        data = report(finding, os_info=os_info)
        data["Results"].append({"Class": "os-pkgs", "Packages": [{"Name": "musl", "Version": "1"}]})
        for entry in (os_only, {**os_only, "advisories": []}):
            with self.subTest(entry=entry):
                policy = SECURITY["parse_vulnerability_exceptions"](self.policy(entry))
                result = assess(data, TEST_IMAGE, policy, self.today)
                self.assertEqual(result["accepted_os"], {**self.os_acceptance, "scope": TEST_IMAGE,
                                                          "accepted_on": self.image["accepted_on"],
                                                          "accepted_by": self.image["accepted_by"]})
                self.assertEqual([item["VulnerabilityID"] for item in result["blocking"]], [self.advisory])
        for scope, detected_os, today in (
            (TEST_IMAGE[:-1] + "b", os_info, self.today),
            ("example.com/other/image@" + DIGEST, os_info, self.today),
            (TEST_IMAGE, {**os_info, "Family": "other"}, self.today),
            (TEST_IMAGE, {**os_info, "Name": "3.20.4"}, self.today),
            (TEST_IMAGE, os_info, date(2026, 12, 15)),
        ):
            data["Metadata"]["OS"] = detected_os
            with self.subTest(scope=scope, os=detected_os, today=today):
                with self.assertRaisesRegex(SECURITY["UnsupportedImageOS"], "end of support"):
                    assess(data, scope, exceptions, today)
        data["Metadata"]["OS"] = os_info
        data["Results"].pop()
        with self.assertRaisesRegex(ValueError, "Missing image OS package inventory"):
            assess(data, TEST_IMAGE, exceptions, self.today)

    def test_publication_rechecks_mixed_acceptances_and_policy_checksum(self):
        verify = SECURITY["verify_scan_policy"]
        image = {"immutable": TEST_IMAGE, "usage": "runtime"}
        with tempfile.TemporaryDirectory() as temporary:
            reports = Path(temporary)
            path = reports / "vulnerability-exceptions.json"
            path.write_text(self.policy(self.image_with_os, self.dependency))
            summary = {"files": {path.name: SECURITY["checksum"](path)}}
            (reports / "source.json").write_text(json.dumps(report(self.finding)))
            image_report = reports / "external-00.json"
            finding = {**self.finding, "FixedVersion": "2.0"}
            data = report(finding, os_info={"Family": "alpine", "Name": "3.20.3", "EOSL": True})
            data["Results"].append({"Class": "os-pkgs", "Packages": [{"Name": "musl", "Version": "1"}]})
            image_report.write_text(json.dumps(data))
            with patch.dict(verify.__globals__, VULNERABILITY_EXCEPTIONS=path):
                verify(summary, reports, [image], self.today)
                data["Metadata"]["OS"]["Name"] = "3.20.4"
                image_report.write_text(json.dumps(data))
                with self.assertRaisesRegex(SECURITY["UnsupportedImageOS"], "end of support"):
                    verify(summary, reports, [image], self.today)
                with self.assertRaisesRegex(ValueError, "Unaccepted findings remain: source"):
                    verify(summary, reports, [image], date(2026, 12, 15))
                data["Metadata"]["OS"]["Name"] = "3.20.3"
                data["Results"][0]["Vulnerabilities"][0]["VulnerabilityID"] = "CVE-2026-2000"
                image_report.write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, "Unaccepted findings remain: external-00"):
                    verify(summary, reports, [image], self.today)
                image_report.write_text("{}")
                with self.assertRaisesRegex(ValueError, "inventory"):
                    verify(summary, reports, [image], self.today)
                image_report.unlink()
                with self.assertRaises(FileNotFoundError):
                    verify(summary, reports, [image], self.today)
                path.write_text(path.read_text() + "\n")
                with self.assertRaisesRegex(ValueError, "policy changed"):
                    verify(summary, reports, [image], self.today)


class IntegrityTests(unittest.TestCase):
    def test_source_unpack_rejects_traversal_and_links(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name, kind in [('../outside', tarfile.REGTYPE), ('link', tarfile.SYMTYPE)]:
                with tarfile.open(root / 'source.tar.gz', 'w:gz') as archive:
                    member = tarfile.TarInfo(name)
                    member.type = kind
                    archive.addfile(member, io.BytesIO())
                with self.assertRaisesRegex(ValueError, 'Unsafe'):
                    SECURITY['unpack_source'](root / 'source.tar.gz', root / 'out')

    def test_sbom_needs_inventory_and_exact_source_identity(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'sbom.json'
            for value in [{}, {'bomFormat': 'CycloneDX', 'components': [{}]}]:
                path.write_text(json.dumps(value))
                with self.assertRaises(ValueError):
                    SECURITY['check_sbom'](path, 'a' * 40)

    def test_fixture_exclusion_expires_on_any_file_change(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / 'fixture.yaml'
            path.write_text('synthetic fixture\n')
            finding = {'File': str(path), 'RuleID': 'test-rule'}
            exclusions = {'fixture.yaml': {'rules': ['test-rule'], 'sha256': SECURITY['checksum'](path)}}
            self.assertTrue(SECURITY['secret_is_fixture'](finding, root, exclusions))
            path.write_text('different fixture\n')
            self.assertFalse(SECURITY['secret_is_fixture'](finding, root, exclusions))


class ReleaseSelectionTests(unittest.TestCase):
    def test_selects_latest_stable_and_only_newer_rc(self):
        releases = [{'tag_name': value} for value in ['1.2.0', '1.1.9', '1.3.0-rc.2', '1.3.0-rc.10', '1.1.0-rc.9']]
        self.assertEqual(SECURITY['select_releases'](releases)['include'], [{'tag': '1.2.0'}, {'tag': '1.3.0-rc.10'}])
        self.assertEqual(SECURITY['select_releases'](releases, '1.1.9')['include'], [{'tag': '1.1.9'}])
        with self.assertRaises(ValueError):
            SECURITY['select_releases'](releases, '1.9.9')

    def test_missing_release_evidence_and_drafts_do_not_pass(self):
        with self.assertRaises(ValueError):
            SECURITY['select_releases']([])
        with self.assertRaises(ValueError):
            SECURITY['select_releases']([{'tag_name': '1.2.0', 'draft': True}])
        releases = [{'tag_name': '1.2.0-rc.1'}, {'tag_name': '1.2.0-rc.2', 'draft': True}]
        self.assertEqual(SECURITY['select_releases'](releases)['include'], [{'tag': '1.2.0-rc.1'}])
        with self.assertRaises(ValueError):
            SECURITY['select_releases'](releases, '1.2.0-rc.2')

    def test_registry_evidence_gaps_do_not_displace_published_scans(self):
        releases = [{'tag_name': '1.2.0-rc.2'}, {'tag_name': '1.3.0-rc.1', 'draft': True}]
        tags = {'0.5.0', '0.5.1', '1.2.0-rc.1', '1.2.0-rc.2', '1.2.0-rc.10', '1.3.0-rc.1'}
        self.assertEqual(RELEASE['missing_release_evidence'](releases, tags), ['0.5.1', '1.2.0-rc.10'])
        self.assertEqual(SECURITY['select_releases'](releases)['include'], [{'tag': '1.2.0-rc.2'}])


class QualificationTests(unittest.TestCase):
    def test_release_identity_accepts_a_commit_on_the_protected_branch(self):
        commit = 'a' * 40
        responses = {
            'repos/example/repo': {'default_branch': 'main'},
            'repos/example/repo/branches/main': {'protected': True},
            f'repos/example/repo/compare/{commit}...main': {'merge_base_commit': {'sha': commit}},
        }
        with patch.dict(RELEASE['qualify'].__globals__, {'api': responses.__getitem__}):
            RELEASE['qualify']('example/repo', commit)

    def test_release_qualification_rejects_unprotected_or_unrelated_commit(self):
        commit = 'a' * 40
        for protected, ancestor, message in [(False, commit, 'not protected'), (True, 'b' * 40, 'not on the default branch')]:
            with self.subTest(protected=protected, ancestor=ancestor):
                responses = {
                    'repos/example/repo': {'default_branch': 'main'},
                    'repos/example/repo/branches/main': {'protected': protected},
                    f'repos/example/repo/compare/{commit}...main': {'merge_base_commit': {'sha': ancestor}},
                }
                with patch.dict(RELEASE['qualify'].__globals__, {'api': responses.__getitem__}), self.assertRaisesRegex(ValueError, message):
                    RELEASE['qualify']('example/repo', commit)

    def test_older_stable_and_rc_cannot_advance_latest(self):
        releases = [{'tag_name': '2.0.0', 'draft': False},
                    {'tag_name': '3.0.0-rc.1', 'draft': False, 'prerelease': True}]
        self.assertFalse(RELEASE['advances_latest']('1.9.9', releases))
        self.assertFalse(RELEASE['advances_latest']('3.0.0-rc.2', releases))
        self.assertTrue(RELEASE['advances_latest']('2.1.0', releases))
        self.assertFalse(RELEASE['advances_latest']('2.1.0', releases, {'2.10.0', 'latest'}))

    def test_release_tag_must_have_a_valid_version_and_match_the_commit(self):
        security = RELEASE['check_tag'].__globals__['SECURITY']
        commit = 'a' * 40
        with patch.object(security, 'run', return_value=subprocess.CompletedProcess([], 0, stdout=commit + '\n')):
            RELEASE['check_tag']('1.2.3', commit)
            with self.assertRaisesRegex(ValueError, 'does not identify this commit'):
                RELEASE['check_tag']('1.2.3', 'b' * 40)
            with self.assertRaisesRegex(ValueError, 'Invalid release tag'):
                RELEASE['check_tag']('v1.2.3', commit)

    def test_publication_refuses_to_replace_a_registry_tag(self):
        security = RELEASE['publish'].__globals__['SECURITY']
        manifest = {'packages': {'api': {'image': 'example.test/api', 'image_digest': 'sha256:' + 'a' * 64}}}
        with patch.object(security, 'verify', return_value=manifest), patch.object(security, 'run') as run:
            with patch.dict(RELEASE['publish'].__globals__, check_remote_tag=Mock()):
                with patch('subprocess.run', return_value=subprocess.CompletedProcess([], 0, stdout='sha256:' + 'b' * 64)):
                    with self.assertRaisesRegex(ValueError, 'already identifies another package'):
                        RELEASE['publish']('example/repo', Path('candidate'), Path('reports'), '1.2.3', 'a' * 40, 1, 2, 3)
        run.assert_not_called()

    def test_remote_tag_peels_annotated_tags_and_rejects_a_moved_ref(self):
        repository = 'example/repo'
        commit = 'a' * 40
        responses = {
            f'repos/{repository}/git/ref/tags/1.2.3': {'object': {'type': 'tag', 'sha': 'b' * 40}},
            f'repos/{repository}/git/tags/{"b" * 40}': {'object': {'type': 'commit', 'sha': commit}},
        }
        with patch.dict(RELEASE['check_remote_tag'].__globals__, api=responses.__getitem__):
            RELEASE['check_remote_tag'](repository, '1.2.3', commit)
            with self.assertRaisesRegex(ValueError, 'does not match the checked commit'):
                RELEASE['check_remote_tag'](repository, '1.2.3', 'c' * 40)

    def test_retry_checks_original_identity_and_all_existing_assets_before_writes(self):
        upload = RELEASE['upload_assets']
        security = upload.__globals__['SECURITY']
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            assets = [root / name for name in ('publication.json', 'package.xpkg', 'release-checksums.txt')]
            for path in assets:
                path.write_text(path.name)
            identity, package = [{'name': path.name, 'id': index} for index, path in enumerate(assets[:2], 1)]
            for existing, changed, expected in (
                ([], None, ['publication.json', 'package.xpkg', 'release-checksums.txt']),
                ([identity, package], None, ['release-checksums.txt']),
                ([package], None, []),
                ([identity, package], 'publication.json', []),
                ([identity, package], 'package.xpkg', []),
            ):
                with self.subTest(existing=existing, changed=changed):
                    written = []
                    upload_url = 'https://uploads.github.com/repos/example/repo/releases/7/assets'

                    def download_asset(arguments, stdout):
                        asset = assets[int(arguments[2].rsplit('/', 1)[1]) - 1]
                        stdout.write(b'changed' if asset.name == changed else asset.read_bytes())

                    def upload_asset(url, *arguments):
                        path = arguments[-1]
                        self.assertEqual(url, f'{upload_url}?name={path.name}')
                        written.append(path.name)
                        return {}

                    release = {'id': 7, 'tag_name': '1.2.3', 'draft': True, 'assets': existing,
                               'upload_url': upload_url + '{?name,label}'}
                    with patch.dict(upload.__globals__, find_release=Mock(return_value=release), api=upload_asset), \
                            patch.object(security, 'run', side_effect=download_asset):
                        if expected:
                            self.assertEqual(upload('example/repo', '1.2.3', 'a' * 40, assets), release)
                        else:
                            with self.assertRaises(ValueError):
                                upload('example/repo', '1.2.3', 'a' * 40, assets)
                    self.assertEqual(written, expected)

    def test_rescan_refuses_inconsistent_publication_and_downloaded_bytes(self):
        download = RELEASE['download']
        security = download.__globals__['SECURITY']
        repository, tag, commit = 'example/repo', '1.2.3', 'a' * 40
        package = {'image': 'example.test/api', 'image_digest': DIGEST}
        publication = {'repository': repository, 'commit': commit, 'package_digests': {'api': DIGEST},
                       'candidate_artifact_id': 1, 'reports_artifact_id': 2, 'workflow_run_id': 3}
        manifest = {'commit': commit, 'packages': {'api': package}}
        for conflict, expected in ((None, None), ('tag', 'Remote release tag'),
                                   ('publication', 'Publication record'), ('checksum', 'Downloaded release asset')):
            with self.subTest(conflict=conflict), tempfile.TemporaryDirectory() as temporary:
                contents = {'security-manifest.json': json.dumps(manifest), 'publication.json': json.dumps({
                    **publication, 'commit': 'b' * 40 if conflict == 'publication' else commit}),
                    'scan-records.tar.gz': '', 'bootstrap-iam.sh': ''}
                contents['release-checksums.txt'] = ''.join(
                    f'{hashlib.sha256(value.encode()).hexdigest()}  {name}\n' for name, value in contents.items())
                if conflict == 'checksum':
                    contents['publication.json'] = '{}'
                release = {'draft': False, 'assets': [{'name': name} for name in contents]}

                def run(arguments, **kwargs):
                    if arguments[0] == 'gh':
                        target = Path(arguments[arguments.index('--dir') + 1])
                        for index, option in enumerate(arguments):
                            if option == '--pattern':
                                name = arguments[index + 1]
                                (target / name).write_text(contents[name])
                        return None
                    return subprocess.CompletedProcess(arguments, 0, stdout=DIGEST)

                responses = {
                    f'repos/{repository}/releases/tags/{tag}': release,
                    f'repos/{repository}/git/ref/tags/{tag}': {
                        'object': {'type': 'commit', 'sha': 'b' * 40 if conflict == 'tag' else commit}},
                }
                with patch.dict(download.__globals__, api=responses.__getitem__), \
                        patch.object(security, 'verify', return_value=manifest), \
                        patch.object(security, 'candidate_files', return_value=set()), \
                        patch.object(security, 'run', side_effect=run):
                    candidate = Path(temporary) / 'candidate'
                    if expected:
                        with self.assertRaisesRegex(ValueError, expected):
                            download(repository, tag, candidate)
                    else:
                        download(repository, tag, candidate)

    def test_scan_bundle_is_reproducible_after_partial_upload(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            reports = root / 'reports'
            reports.mkdir()
            (reports / 'scan.json').write_text('{}\n')
            RELEASE['bundle_reports'](reports, root / 'a.tar.gz')
            RELEASE['bundle_reports'](reports, root / 'b.tar.gz')
            self.assertEqual((root / 'a.tar.gz').read_bytes(), (root / 'b.tar.gz').read_bytes())


if __name__ == '__main__':
    unittest.main()
