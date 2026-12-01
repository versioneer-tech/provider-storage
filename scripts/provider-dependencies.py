#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check explicit provider dependencies against immutable package metadata."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tarfile

import yaml

ROOT = Path(__file__).resolve().parents[1]
BACKENDS = ('minio', 'aws', 'otc', 'ovh', 'cloudferro')
REFERENCE = re.compile(r'(.+):(v?\d+\.\d+\.\d+(?:-[a-zA-Z0-9.-]+)?)@(sha256:[0-9a-f]{64})')


def reference_parts(reference):
    match = REFERENCE.fullmatch(reference)
    if not match:
        raise ValueError('Provider references require a version and immutable digest')
    return match.groups()


def crane(*arguments):
    return subprocess.check_output([ROOT / 'build/tools/crane', *arguments], timeout=90)


def package_metadata(reference):
    repository, _, _ = reference_parts(reference)
    manifest = json.loads(crane('manifest', '--platform', 'linux/amd64', reference))
    layers = [layer for layer in manifest.get('layers', [])
              if layer.get('annotations', {}).get('io.crossplane.xpkg') == 'base']
    if len(layers) != 1:
        raise ValueError('Expected one provider package metadata layer: ' + reference)
    digest = layers[0]['digest']
    if not re.fullmatch(r'sha256:[0-9a-f]{64}', digest):
        raise ValueError('Invalid package metadata digest')
    cache = ROOT / 'build/package-metadata'
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / (digest.removeprefix('sha256:') + '.tar.gz')
    if not archive.exists():
        content = crane('blob', repository + '@' + digest)
        if 'sha256:' + hashlib.sha256(content).hexdigest() != digest:
            raise ValueError('Downloaded provider metadata checksum differs')
        archive.write_bytes(content)
    if 'sha256:' + hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
        raise ValueError('Provider metadata checksum differs')
    with tarfile.open(archive) as bundle:
        member = bundle.getmember('package.yaml')
        if not member.isfile() or member.size > 32 * 1024 * 1024:
            raise ValueError('Invalid provider metadata member')
        for document in yaml.safe_load_all(bundle.extractfile(member)):
            if document and document.get('apiVersion', '').startswith('meta.pkg.crossplane.io/'):
                if document.get('kind') != 'Provider':
                    raise ValueError('Expected Provider package metadata')
                return document
    raise ValueError('Missing Provider package metadata')


def validate(documents, metadata):
    providers = {reference_parts(item['spec']['package'])[0]: item for item in documents}
    if len(providers) != len(documents):
        raise ValueError('More than one version of a provider is declared')
    for item in documents:
        reference = item['spec']['package']
        dependencies = metadata[reference].get('spec', {}).get('dependsOn') or []
        if dependencies and item['spec'].get('skipDependencyResolution') is not True:
            raise ValueError('Digest-pinned provider dependencies must be installed explicitly: ' + reference)
        for dependency in dependencies:
            peer = providers.get(dependency.get('provider'))
            if peer is None:
                raise ValueError('Missing explicit provider dependency: ' + str(dependency))
            _, version, digest = reference_parts(peer['spec']['package'])
            constraint = dependency.get('version', '')
            if constraint.startswith('sha256:'):
                matches = constraint == digest
            elif re.fullmatch(r'v?\d+\.\d+\.\d+(?:-[a-zA-Z0-9.-]+)?', constraint):
                matches = constraint.removeprefix('v') == version.removeprefix('v')
            else:
                raise ValueError('Unsupported provider dependency constraint: ' + constraint)
            if not matches:
                raise ValueError('Pinned provider does not satisfy its package dependency: ' + reference)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backends', nargs='+', choices=BACKENDS, default=list(BACKENDS))
    args = parser.parse_args()
    groups = {backend: [item for item in yaml.safe_load_all(
        (ROOT / backend / 'dependencies/02-providers.yaml').read_text())
        if item and item.get('kind') == 'Provider'] for backend in args.backends}
    references = sorted({item['spec']['package'] for group in groups.values() for item in group})
    with ThreadPoolExecutor(max_workers=2) as executor:
        metadata = dict(zip(references, executor.map(package_metadata, references)))
    for backend, documents in groups.items():
        validate(documents, metadata)
        print('Pinned provider dependencies match package metadata: ' + backend, flush=True)


if __name__ == '__main__':
    main()
