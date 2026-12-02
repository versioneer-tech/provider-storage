#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check release identity and publish the saved six-package candidate."""

import argparse
import gzip
import importlib.util
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
from urllib.parse import quote

SPEC = importlib.util.spec_from_file_location('release_security', Path(__file__).with_name('security.py'))
SECURITY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SECURITY)


def api(path, *arguments):
    return json.loads(SECURITY.run(['gh', 'api', path, *arguments], capture_output=True, text=True).stdout)


def pages(path):
    return [item for page in api(path, '--paginate', '--slurp') for item in page]


def check_tag(tag, commit):
    if not SECURITY.VERSION.fullmatch(tag):
        raise ValueError('Invalid release tag')
    reference = 'refs/tags/' + tag
    actual = SECURITY.run(['git', 'rev-list', '-n', '1', reference], capture_output=True, text=True).stdout.strip()
    if actual != commit:
        raise ValueError('Release tag does not identify this commit')


def qualify(repository, commit):
    branch = api(f'repos/{repository}')['default_branch']
    info = api(f'repos/{repository}/branches/{quote(branch, safe="")}')
    if info.get('protected') is not True:
        raise ValueError('The default branch is not protected')
    comparison = api(f'repos/{repository}/compare/{commit}...{quote(branch, safe="")}')
    if comparison['merge_base_commit']['sha'] != commit:
        raise ValueError('The release commit is not on the default branch')


def advances_latest(tag, releases):
    if '-' in tag:
        return False
    versions = [tuple(map(int, item['tag_name'].split('.'))) for item in releases
                if not item.get('draft') and not item.get('prerelease') and
                SECURITY.VERSION.fullmatch(item['tag_name']) and '-' not in item['tag_name']]
    return not versions or tuple(map(int, tag.split('.'))) >= max(versions)


def download(repository, tag, destination):
    if not SECURITY.VERSION.fullmatch(tag):
        raise ValueError('Invalid release tag')
    release = api(f'repos/{repository}/releases/tags/{tag}')
    if release['draft']:
        raise ValueError('Draft releases cannot be scanned')
    destination.mkdir(parents=True, exist_ok=False)
    for name in sorted(SECURITY.candidate_files() | {'security-manifest.json'}):
        SECURITY.run(['gh', 'release', 'download', tag, '--repo', repository, '--pattern', name, '--dir', destination])
    manifest = SECURITY.verify(destination, version=tag)
    for item in manifest['packages'].values():
        reference = item['image'] + '@' + item['image_digest']
        actual = SECURITY.run([SECURITY.tool('crane'), 'digest', reference], capture_output=True, text=True).stdout.strip()
        if actual != item['image_digest']:
            raise ValueError('Published package digest does not match')


def bundle_reports(reports, target):
    # Fixed timestamps and ownership permit a byte comparison after a partial upload.
    with target.open('wb') as stream, gzip.GzipFile(fileobj=stream, mode='wb', filename='', mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode='w') as bundle:
            for path in sorted(reports.iterdir()):
                if path.is_file():
                    info = tarfile.TarInfo('scan-records/' + path.name)
                    info.size, info.mode = path.stat().st_size, 0o644
                    with path.open('rb') as source:
                        bundle.addfile(info, source)


def publish(repository, candidate, reports, tag, commit, candidate_id, reports_id, run_id):
    manifest = SECURITY.verify(candidate, reports, version=tag, commit=commit)
    releases = pages(f'repos/{repository}/releases')
    existing_release = next((item for item in releases if item['tag_name'] == tag), None)
    for item in manifest['packages'].values():
        reference = item['image'] + ':' + tag
        existing = subprocess.run([str(SECURITY.tool('crane')), 'digest', reference], capture_output=True, text=True)
        if existing.returncode == 0 and existing.stdout.strip() != item['image_digest']:
            raise ValueError('The published tag already identifies another package')
        if existing.returncode:
            if not any(word in existing.stderr for word in ('MANIFEST_UNKNOWN', 'NAME_UNKNOWN')):
                raise ValueError('Cannot establish whether the publication tag exists')
            SECURITY.run([SECURITY.tool('crane'), 'push', candidate / item['file'], reference])
        actual = SECURITY.run([SECURITY.tool('crane'), 'digest', reference], capture_output=True, text=True).stdout.strip()
        if actual != item['image_digest']:
            raise ValueError('Registry did not preserve the checked package manifest')
    bundle_reports(reports, candidate / 'scan-records.tar.gz')
    SECURITY.write_json(candidate / 'publication.json', {
        'repository': repository, 'commit': commit,
        'package_digests': {name: item['image_digest'] for name, item in manifest['packages'].items()},
        'candidate_artifact_id': candidate_id, 'reports_artifact_id': reports_id, 'workflow_run_id': run_id})
    with tempfile.TemporaryDirectory(prefix='storage-release-source-') as temporary:
        source = Path(temporary)
        SECURITY.unpack_source(candidate / 'source.tar.gz', source)
        (candidate / 'bootstrap-iam.sh').write_bytes((source / 'scripts/bootstrap-iam.sh').read_bytes())
    assets = [candidate / name for name in (*manifest['files'], 'security-manifest.json', 'scan-records.tar.gz', 'publication.json', 'bootstrap-iam.sh')]
    # Source and aggregate SBOMs already belong to the candidate inventory.
    assets.extend(path for path in sorted(reports.glob('*.cdx.json')) if path.name not in {p.name for p in assets})
    checksums = candidate / 'release-checksums.txt'
    checksums.write_text(''.join(f'{SECURITY.checksum(path)}  {path.name}\n' for path in sorted(assets)))
    assets.append(checksums)
    latest = advances_latest(tag, releases)
    if not existing_release:
        SECURITY.run(['gh', 'release', 'create', tag, '--repo', repository, '--verify-tag', '--generate-notes',
                      '--latest=' + str(latest).lower(), *(['--prerelease'] if '-' in tag else []), *assets])
    else:
        remote = {item['name']: item for item in existing_release['assets']}
        for path in assets:
            if path.name in remote:
                if remote[path.name].get('digest') != 'sha256:' + SECURITY.checksum(path):
                    raise ValueError('Existing release asset differs: ' + path.name)
            else:
                SECURITY.run(['gh', 'release', 'upload', tag, '--repo', repository, path])
        SECURITY.run(['gh', 'release', 'edit', tag, '--repo', repository, '--draft=false',
                      '--prerelease=' + str('-' in tag).lower(), '--latest=' + str(latest).lower()])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('qualify', 'download', 'publish'):
        child = sub.add_parser(name)
        child.add_argument('--repository', required=True)
        if name != 'download':
            child.add_argument('--commit', required=True)
        if name != 'qualify':
            child.add_argument('--tag', required=True)
            child.add_argument('--candidate', type=Path, default=Path('build/candidate'))
        if name == 'publish':
            child.add_argument('--reports', type=Path, default=Path('build/security'))
            for field in ('candidate-id', 'reports-id', 'run-id'):
                child.add_argument('--' + field, type=int, required=True)
    sub.choices['qualify'].add_argument('--tag', required=True)
    args = parser.parse_args()
    if args.command == 'qualify':
        check_tag(args.tag, args.commit)
        qualify(args.repository, args.commit)
    elif args.command == 'download':
        try:
            download(args.repository, args.tag, args.candidate.resolve())
        except (ValueError, OSError, subprocess.CalledProcessError) as error:
            SECURITY.write_json(Path('build/security/scan-summary.json'), {'passed': False, 'release_tag': args.tag, 'errors': [str(error)]})
            raise
    else:
        publish(args.repository, args.candidate.resolve(), args.reports.resolve(), args.tag, args.commit,
                args.candidate_id, args.reports_id, args.run_id)


if __name__ == '__main__':
    main()
