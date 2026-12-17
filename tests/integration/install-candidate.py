#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Install saved packages through the dedicated Kind consumer's offline cache."""

import argparse
import base64
import gzip
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tarfile
import tempfile
import time


ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', type=Path, default=ROOT / 'build/candidate')
    parser.add_argument('--kubeconfig', required=True)
    parser.add_argument('--context', required=True)
    parser.add_argument('--backends', nargs='+', default=['minio', 'aws', 'otc', 'ovh', 'cloudferro'])
    parser.add_argument('--allow-dirty', action='store_true')
    parser.add_argument('--print-minio-selection', action='store_true',
                        help='Print the installed MinIO Composition and revision names as JSON')
    args = parser.parse_args()
    if args.context not in {'kind-provider-storage-it', 'kind-provider-storage-candidate-it'}:
        parser.error('Use a dedicated Storage Kind cluster')
    security = runpy.run_path(str(ROOT / 'scripts/security.py'))
    manifest = security['verify'](args.candidate, allow_dirty=args.allow_dirty)
    selected = ['api', *args.backends]
    if len(set(selected)) != len(selected) or not set(selected) <= set(security['PACKAGES']):
        parser.error('Select distinct backend package names')
    if args.print_minio_selection and 'minio' not in selected:
        parser.error('Include the MinIO package to select its revision')
    command = [str(ROOT / 'build/tools/kubectl'), '--kubeconfig', args.kubeconfig, '--context', args.context]
    minio_selection = None

    def kube(*values, body=None, timeout=180):
        return subprocess.run([*command, *values], input=json.dumps(body) if body else None,
                              capture_output=True, text=True, timeout=timeout, check=True).stdout

    cluster = args.context.removeprefix('kind-')
    clusters = subprocess.check_output([ROOT / 'build/tools/kind', 'get', 'clusters'], text=True).splitlines()
    if cluster not in clusters:
        raise ValueError('The selected dedicated Kind cluster does not exist')
    nodes = json.loads(kube('get', 'nodes', '-o', 'json'))['items']
    if not nodes or any(not node['metadata']['name'].startswith(cluster + '-') for node in nodes):
        raise ValueError('The context does not select the dedicated Kind nodes')

    with tempfile.TemporaryDirectory(prefix='storage-consumer-') as temporary:
        source = Path(temporary)
        security['unpack_source'](args.candidate / 'source.tar.gz', source)
        payloads, expected, references = {}, {}, {}
        for backend in selected:
            item = manifest['packages'][backend]
            security['check_package'](args.candidate / item['file'], source, backend, manifest['version'])
            documents = security['package_manifests'](source, backend, manifest['version'])
            if backend != 'api' and documents[0]['spec']['dependsOn'] != [{
                    'configuration': manifest['packages']['api']['image'], 'version': manifest['version']}]:
                raise ValueError('Backend dependency does not identify this API candidate')
            reference = item['image'] + '@' + item['image_digest']
            references[backend] = reference
            # Crossplane truncates the repository before it converts the key to a DNS label.
            key = re.sub(r'[^a-z0-9-]', '-', item['image'][:50].lower() + '-' + item['image_digest'][:12]) + '.gz'
            with tarfile.open(args.candidate / item['file']) as bundle:
                image, = json.load(bundle.extractfile('manifest.json'))
                for layer in image['Layers']:
                    with tarfile.open(fileobj=bundle.extractfile(layer)) as contents:
                        for member in contents:
                            if member.name == 'package.yaml':
                                payloads[key] = base64.b64encode(gzip.compress(contents.extractfile(member).read(), mtime=0)).decode()
            expected[backend] = documents[1]
        namespace = 'crossplane'
        value = kube('get', 'configmap/test-storage-candidate', '-n', namespace,
                     '--ignore-not-found', '-o', 'json')
        previous = json.loads(value).get('binaryData', {}) if value else {}
        if any(key in previous and previous[key] != value for key, value in payloads.items()):
            raise ValueError('Offline package cache key collision')
        # Active revisions still need their cache entries while packages change.
        payloads = {**previous, **payloads}
        kube('apply', '--server-side', '-f', '-', body={'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {
            'name': 'test-storage-candidate', 'namespace': namespace}, 'binaryData': payloads})
        deployment = json.loads(kube('get', 'deployment/crossplane', '-n', namespace, '-o', 'json'))
        pod = deployment['spec']['template']['spec']
        container = next(c for c in pod['containers'] if c['name'] == 'crossplane')
        container['volumeMounts'] = [m for m in container.get('volumeMounts', []) if m['name'] != 'test-candidate'] + [
            {'name': 'test-candidate', 'mountPath': '/cache/xpkg/' + key, 'subPath': key, 'readOnly': True} for key in sorted(payloads)]
        pod['volumes'] = [v for v in pod['volumes'] if v['name'] != 'test-candidate'] + [
            {'name': 'test-candidate', 'configMap': {'name': 'test-storage-candidate'}}]
        kube('patch', 'deployment/crossplane', '-n', namespace, '--type=merge', '--patch', json.dumps({
            'spec': {'template': {'spec': {'containers': pod['containers'], 'volumes': pod['volumes']}}}}))
        kube('rollout', 'status', 'deployment/crossplane', '-n', namespace, '--timeout=5m', timeout=330)
        for backend in selected:
            name = 'test-storage-' + backend + '-candidate'
            # Unpublished digests cannot satisfy a registry's semantic version lookup.
            # The exact API dependency is checked above; this check tests the package consumer.
            kube('apply', '-f', '-', body={'apiVersion': 'pkg.crossplane.io/v1', 'kind': 'Configuration',
                'metadata': {'name': name}, 'spec': {'package': references[backend], 'packagePullPolicy': 'Never',
                    'skipDependencyResolution': True, 'revisionHistoryLimit': 0}})
            document = expected[backend]
            if backend == 'api':
                # The API server adds these defaults to a Crossplane 2.4 XRD.
                document['spec'].setdefault('defaultCompositionUpdatePolicy', 'Automatic')
                document['spec'].setdefault('defaultCompositeDeletePolicy', 'Background')
            kind = 'compositeresourcedefinition' if backend == 'api' else 'composition'
            deadline = time.monotonic() + 300
            while True:
                installed = json.loads(kube('get', 'configuration.pkg.crossplane.io/' + name, '-o', 'json'))
                current = installed.get('status', {}).get('currentRevision')
                if current:
                    value = kube('get', 'configurationrevision.pkg.crossplane.io/' + current, '--ignore-not-found', '-o', 'json')
                    revision = json.loads(value) if value else {}
                    value = kube('get', kind + '/' + document['metadata']['name'], '--ignore-not-found', '-o', 'json')
                    actual = json.loads(value) if value else {}
                    healthy = any(c['type'] == 'Healthy' and c['status'] == 'True' for c in installed.get('status', {}).get('conditions', []))
                    owned = any(o.get('kind') == 'ConfigurationRevision' and o.get('name') == current and o.get('controller')
                                for o in actual.get('metadata', {}).get('ownerReferences', []))
                    if healthy and revision.get('spec', {}).get('image') == references[backend] and owned and actual.get('spec') == document['spec']:
                        if backend != 'minio' or not args.print_minio_selection:
                            break
                        snapshots = json.loads(kube('get', 'compositionrevisions', '-o', 'json', '-l',
                                                    'crossplane.io/composition-name=' + document['metadata']['name']))
                        matching = [
                            snapshot for snapshot in snapshots['items']
                            if any(owner['uid'] == actual['metadata']['uid'] and owner.get('controller') is True
                                   for owner in snapshot['metadata'].get('ownerReferences', []))
                            and {key: value for key, value in snapshot['spec'].items()
                                 if key != 'revision'} == actual['spec']
                        ]
                        if matching:
                            latest = max(matching, key=lambda snapshot: snapshot['spec']['revision'])
                            minio_selection = {'composition': actual['metadata']['name'],
                                               'revision': latest['metadata']['name']}
                            break
                if time.monotonic() >= deadline:
                    raise RuntimeError(f'{backend} candidate did not install: ' + json.dumps(installed.get('status', {})))
                time.sleep(2)
            print('PASS saved ' + backend + ' package installs at ' + references[backend], file=sys.stderr, flush=True)
    if args.print_minio_selection:
        print(json.dumps(minio_selection))


if __name__ == '__main__':
    main()
