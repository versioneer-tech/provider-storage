#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Wait for the declared provider and function revisions, including their pins."""

import argparse
import json
from pathlib import Path
import subprocess
import time

import yaml


def ready(package, revision, reference):
    conditions = {item['type']: item['status'] for item in package.get('status', {}).get('conditions', [])}
    health = {item['type']: item['status'] for item in revision.get('status', {}).get('conditions', [])}
    return (package.get('status', {}).get('currentIdentifier') == reference and
            revision.get('spec', {}).get('image') == reference and
            conditions.get('Healthy') == 'True' and conditions.get('Installed') == 'True' and
            health.get('RevisionHealthy') == 'True' and health.get('RuntimeHealthy') == 'True' and
            health.get('RuntimeActive') == 'True')


def rolled_out(deployment):
    desired = deployment.get('spec', {}).get('replicas', 1)
    status = deployment.get('status', {})
    return (desired > 0 and
            status.get('observedGeneration', 0) >= deployment['metadata']['generation'] and
            all(status.get(field, 0) == desired for field in
                ('replicas', 'updatedReplicas', 'readyReplicas', 'availableReplicas')))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--context', required=True)
    parser.add_argument('manifests', type=Path, nargs='+')
    args = parser.parse_args()
    if args.context != 'kind-provider-storage-it':
        parser.error('Use the dedicated integration Kind context')
    command = ['kubectl', '--context', args.context]
    for path in args.manifests:
        for document in yaml.safe_load_all(path.read_text()):
            if not document or document.get('kind') not in {'Provider', 'Function'}:
                continue
            kind, name = document['kind'].lower(), document['metadata']['name']
            reference = document['spec']['package']
            deadline = time.monotonic() + 600
            while True:
                package = json.loads(subprocess.check_output([*command, 'get', kind + '.pkg.crossplane.io/' + name, '-o', 'json'], text=True, timeout=30))
                current = package.get('status', {}).get('currentRevision')
                revision = {}
                if current:
                    value = subprocess.check_output([*command, 'get', kind + 'revision.pkg.crossplane.io/' + current,
                                                     '--ignore-not-found', '-o', 'json'], text=True, timeout=30)
                    revision = json.loads(value) if value else {}
                if ready(package, revision, reference):
                    value = subprocess.check_output([*command, 'get', 'deployment/' + current,
                                                     '--namespace', 'crossplane', '--ignore-not-found',
                                                     '-o', 'json'], text=True, timeout=30)
                    if value and rolled_out(json.loads(value)):
                        break
                if time.monotonic() >= deadline:
                    raise RuntimeError(f'{kind}/{name} did not activate its declared package: ' + json.dumps(package.get('status', {})))
                time.sleep(3)
            print('Healthy declared package: ' + kind + '/' + name, flush=True)


if __name__ == '__main__':
    main()
