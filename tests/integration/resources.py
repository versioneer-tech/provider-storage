#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Wait for the native managed resources behind an integration Storage."""

import argparse
import json
import subprocess
import time


def managed_manifest(resource):
    group = resource.get('apiVersion', '').split('/')[0]
    if resource.get('kind') == 'Object' and group in {
            'kubernetes.crossplane.io', 'kubernetes.m.crossplane.io'}:
        resource = resource.get('spec', {}).get('forProvider', {}).get('manifest', {})
    spec = resource.get('spec', {})
    return resource if 'forProvider' in spec or 'providerConfigRef' in spec else None


def converged(resource):
    conditions = {c['type']: c for c in resource.get('status', {}).get('conditions', [])}
    generation = resource['metadata']['generation']
    for kind in ('Ready', 'Synced'):
        condition = conditions.get(kind, {})
        if condition.get('status') != 'True':
            return False
        observed = condition.get('observedGeneration')
        if observed is not None and observed < generation:
            return False
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--context', required=True, choices=['kind-provider-storage-it'])
    parser.add_argument('--namespace', required=True, choices=['provider-storage-it'])
    parser.add_argument('--storage', required=True)
    parser.add_argument('--timeout', type=int, default=300)
    args = parser.parse_args()
    if not 1 <= args.timeout <= 900:
        parser.error('--timeout must be from 1 through 900 seconds')
    command = ['kubectl', '--context', args.context]

    def get(api_version, kind, name, namespace):
        if kind in {'Secret', 'ProviderConfig', 'ClusterProviderConfig'}:
            return None
        group = api_version.split('/')[0] if '/' in api_version else ''
        resource = kind + ('.' + group if group else '')
        call = [*command, 'get', resource, name, '--ignore-not-found', '-o', 'json']
        if namespace:
            call += ['--namespace', namespace]
        result = subprocess.check_output(call, text=True, timeout=30)
        return json.loads(result) if result else None

    deadline = time.monotonic() + args.timeout
    previous_pending = None
    while True:
        storage = get('versioneer.at/v1', 'Storage', args.storage, args.namespace)
        refs = storage.get('spec', {}).get('crossplane', {}).get('resourceRefs', []) if storage else []
        pending, checked = [], set()
        for ref in refs:
            resource = get(ref['apiVersion'], ref['kind'], ref['name'], args.namespace)
            if resource is None:
                if ref['kind'] not in {'Secret', 'ProviderConfig', 'ClusterProviderConfig'}:
                    pending.append(ref['kind'] + '/' + ref['name'])
                continue
            manifest = managed_manifest(resource)
            if manifest is None:
                continue
            meta = manifest['metadata']
            if meta.get('namespace') not in {None, args.namespace}:
                raise RuntimeError('Native resource is outside the integration namespace')
            key = (manifest['apiVersion'], manifest['kind'], meta.get('namespace'), meta['name'])
            if key in checked:
                continue
            checked.add(key)
            native = resource if manifest is resource else get(
                manifest['apiVersion'], manifest['kind'], meta['name'], meta.get('namespace'))
            if native is None or not converged(native):
                pending.append(manifest['kind'] + '/' + meta['name'])
        if checked and not pending:
            print(f'Native resources Ready and Synced: {args.storage} ({len(checked)})', flush=True)
            return
        if pending != previous_pending:
            print('Native resources pending: ' + ', '.join(pending or [args.storage]), flush=True)
            previous_pending = pending
        if time.monotonic() >= deadline:
            raise RuntimeError('Native resources did not converge: ' + ', '.join(pending or [args.storage]))
        time.sleep(3)


if __name__ == '__main__':
    main()
