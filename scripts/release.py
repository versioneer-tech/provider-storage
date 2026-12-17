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


def check_remote_tag(repository, tag, commit):
    if not SECURITY.VERSION.fullmatch(tag):
        raise ValueError('Invalid release tag')
    target = api(f'repos/{repository}/git/ref/tags/{tag}')['object']
    while target['type'] == 'tag':
        target = api(f"repos/{repository}/git/tags/{target['sha']}")['object']
    if target['type'] != 'commit' or target['sha'] != commit:
        raise ValueError('Remote release tag does not match the checked commit')


def qualify(repository, commit):
    branch = api(f'repos/{repository}')['default_branch']
    info = api(f'repos/{repository}/branches/{quote(branch, safe="")}')
    if info.get('protected') is not True:
        raise ValueError('The default branch is not protected')
    comparison = api(f'repos/{repository}/compare/{commit}...{quote(branch, safe="")}')
    if comparison['merge_base_commit']['sha'] != commit:
        raise ValueError('The release commit is not on the default branch')


def registry_tags():
    tags = set()
    for package in SECURITY.PACKAGES:
        image = f'{SECURITY.REPOSITORY}/{package}'
        tags.update(SECURITY.registry_query('ls', image).splitlines())
    return tags


def missing_release_evidence(releases, package_tags):
    known = {item['tag_name'] for item in releases}
    missing = {tag for tag in package_tags - known
               if SECURITY.VERSION.fullmatch(tag) and ('-' not in tag or '-rc.' in tag)}
    if not missing:
        return []
    # Apply the scheduled coverage rules to the registry history as well.
    combined = releases + [{'tag_name': tag, 'prerelease': '-' in tag} for tag in missing]
    return [item['tag'] for item in SECURITY.select_releases(combined)['include'] if item['tag'] in missing]


def advances_latest(tag, releases, package_tags=()):
    if '-' in tag:
        return False
    stable = {item['tag_name'] for item in releases if not item['draft'] and not item.get('prerelease')}
    versions = [tuple(map(int, value.split('.'))) for value in stable.union(package_tags)
                if SECURITY.VERSION.fullmatch(value) and '-' not in value]
    return not versions or tuple(map(int, tag.split('.'))) >= max(versions)


def find_release(repository, tag, marker):
    matches = []
    prefix = f'<!-- publication {tag} '
    for item in pages(f'repos/{repository}/releases'):
        markers = [line for line in (item.get('body') or '').splitlines() if line.startswith(prefix)]
        if item['tag_name'] != tag and not (item['draft'] and markers):
            continue
        if markers and markers != [marker]:
            raise ValueError(f"Release {item['id']} was created for different publication inputs")
        matches.append(item)
    if len(matches) > 1:
        raise ValueError('Multiple releases match the publication tag: ' + ', '.join(str(item['id']) for item in matches))
    return matches[0] if matches else None


def release_assets(release):
    assets = {item['name']: item for item in release['assets']}
    if len(assets) != len(release['assets']):
        raise ValueError('Release has duplicate assets')
    return assets


def verify_release_checksums(destination, assets, inputs):
    checksums = {}
    for line in (destination / 'release-checksums.txt').read_text().splitlines():
        digest, separator, name = line.partition('  ')
        digest = 'sha256:' + digest
        if not separator or not SECURITY.DIGEST.fullmatch(digest) or name in checksums:
            raise ValueError('Invalid release checksum list')
        checksums[name] = digest
    if set(checksums) != assets.keys() - {'release-checksums.txt'} or not inputs <= checksums.keys():
        raise ValueError('Incomplete release checksum inventory')
    for name, digest in checksums.items():
        if assets[name].get('digest') and assets[name]['digest'] != digest:
            raise ValueError('Release asset metadata differs: ' + name)
        if name in inputs and 'sha256:' + SECURITY.checksum(destination / name) != digest:
            raise ValueError('Downloaded release asset differs: ' + name)
    checksum_asset = assets['release-checksums.txt'].get('digest')
    if checksum_asset and checksum_asset != 'sha256:' + SECURITY.checksum(destination / 'release-checksums.txt'):
        raise ValueError('Release checksum asset differs')


def download(repository, tag, destination):
    if not SECURITY.VERSION.fullmatch(tag):
        raise ValueError('Invalid release tag')
    release = api(f'repos/{repository}/releases/tags/{tag}')
    if release['draft']:
        raise ValueError('Draft releases cannot be scanned')
    assets = release_assets(release)
    inputs = SECURITY.candidate_files() | {'security-manifest.json', 'publication.json'}
    required = inputs | {'release-checksums.txt', 'scan-records.tar.gz', 'bootstrap-iam.sh'}
    if not required <= assets.keys():
        raise ValueError('Missing published release assets: ' + ', '.join(sorted(required - assets.keys())))
    destination.mkdir(parents=True, exist_ok=False)
    patterns = [value for name in sorted(inputs | {'release-checksums.txt'}) for value in ('--pattern', name)]
    SECURITY.run(['gh', 'release', 'download', tag, '--repo', repository, '--dir', destination, *patterns])
    verify_release_checksums(destination, assets, inputs)
    manifest = SECURITY.verify(destination, version=tag)
    check_remote_tag(repository, tag, manifest['commit'])
    publication = json.loads((destination / 'publication.json').read_text())
    digests = {name: item['image_digest'] for name, item in manifest['packages'].items()}
    if (publication.get('repository') != repository or publication.get('commit') != manifest['commit']
            or publication.get('package_digests') != digests
            or any(type(publication.get(field)) is not int or publication[field] <= 0
                   for field in ('candidate_artifact_id', 'reports_artifact_id', 'workflow_run_id'))):
        raise ValueError('Publication record does not match this release')
    manifest_hash = publication.get('candidate_manifest_sha256')
    if manifest_hash is not None and manifest_hash != SECURITY.checksum(destination / 'security-manifest.json'):
        raise ValueError('Publication record does not match the saved manifest')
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


def upload_assets(repository, tag, commit, assets):
    # Bind an untagged draft to the original artifacts before the first upload.
    publication = next(path for path in assets if path.name == 'publication.json')
    marker = f'<!-- publication {tag} {SECURITY.checksum(publication)} -->'
    release = find_release(repository, tag, marker)
    if release is None:
        release = api(f'repos/{repository}/releases', '--method', 'POST',
                      '-f', 'tag_name=' + tag, '-f', 'target_commitish=' + commit, '-f', 'body=' + marker,
                      '-F', 'draft=true', '-F', 'generate_release_notes=true',
                      '-F', 'prerelease=' + str('-' in tag).lower())
        if not release.get('draft') or marker not in (release.get('body') or '').splitlines():
            raise ValueError(f"Created release {release.get('id')} lacks the expected draft identity")
    release_id = release.get('id')
    if type(release_id) is not int or release_id <= 0:
        raise ValueError('Invalid release ID')
    actual_tag = release.get('tag_name') or ''
    if actual_tag != tag and not (release['draft'] and (not actual_tag or actual_tag.startswith('untagged-'))):
        raise ValueError(f'Release {release_id} has an unexpected tag: {actual_tag}')
    existing = release_assets(release)
    expected = {path.name for path in assets}
    if existing.keys() - expected:
        raise ValueError('Release has unexpected assets')
    if existing and 'publication.json' not in existing:
        raise ValueError('Existing assets have no saved candidate and report identity')
    if not release['draft'] and existing.keys() != expected:
        raise ValueError('Published release is missing a checked asset')
    # Check all existing bytes before uploading any missing asset.
    with tempfile.TemporaryDirectory(prefix='storage-release-assets-') as temporary:
        for path in assets:
            if path.name in existing:
                # The asset ID also identifies assets on an unpublished draft.
                asset = existing[path.name]
                downloaded = Path(temporary) / path.name
                with downloaded.open('wb') as output:
                    SECURITY.run(['gh', 'api', f"repos/{repository}/releases/assets/{asset['id']}",
                                  '-H', 'Accept: application/octet-stream'], stdout=output)
                if SECURITY.checksum(downloaded) != SECURITY.checksum(path):
                    raise ValueError('Existing release asset differs: ' + path.name)
    missing = [path for path in assets if path.name not in existing]
    if missing:
        upload_url = f'https://uploads.github.com/repos/{repository}/releases/{release_id}/assets'
        if release.get('upload_url', '').casefold() != (upload_url + '{?name,label}').casefold():
            raise ValueError(f'Release {release_id} has an unexpected asset upload URL')
        for path in missing:
            api(f'{upload_url}?name={quote(path.name, safe="")}', '--method', 'POST',
                '-H', 'Content-Type: application/octet-stream',
                '-H', f'Content-Length: {path.stat().st_size}', '--input', path)
    return release


def publish(repository, candidate, reports, tag, commit, candidate_id, reports_id, run_id):
    manifest = SECURITY.verify(candidate, reports, version=tag, commit=commit)
    check_remote_tag(repository, tag, commit)
    missing = set()
    for item in manifest['packages'].values():
        reference = item['image'] + ':' + tag
        existing = subprocess.run([str(SECURITY.tool('crane')), 'digest', reference], capture_output=True, text=True)
        if existing.returncode == 0 and existing.stdout.strip() != item['image_digest']:
            raise ValueError('The published tag already identifies another package')
        if existing.returncode:
            if not any(word in existing.stderr for word in ('MANIFEST_UNKNOWN', 'NAME_UNKNOWN')):
                raise ValueError('Cannot establish whether the publication tag exists')
            missing.add(reference)
    bundle_reports(reports, candidate / 'scan-records.tar.gz')
    SECURITY.write_json(candidate / 'publication.json', {
        'repository': repository, 'commit': commit,
        'package_digests': {name: item['image_digest'] for name, item in manifest['packages'].items()},
        'candidate_artifact_id': candidate_id, 'reports_artifact_id': reports_id, 'workflow_run_id': run_id,
        'candidate_manifest_sha256': SECURITY.checksum(candidate / 'security-manifest.json'),
        'scan_summary_sha256': SECURITY.checksum(reports / 'scan-summary.json')})
    with tempfile.TemporaryDirectory(prefix='storage-release-source-') as temporary:
        source = Path(temporary)
        SECURITY.unpack_source(candidate / 'source.tar.gz', source)
        (candidate / 'bootstrap-iam.sh').write_bytes((source / 'scripts/bootstrap-iam.sh').read_bytes())
    # Bind the draft to the original inputs before any other upload.
    assets = [candidate / name for name in ('publication.json', *manifest['files'], 'security-manifest.json',
                                            'scan-records.tar.gz', 'bootstrap-iam.sh')]
    # Source and aggregate SBOMs already belong to the candidate inventory.
    assets.extend(path for path in sorted(reports.glob('*.cdx.json')) if path.name not in {p.name for p in assets})
    checksums = candidate / 'release-checksums.txt'
    checksums.write_text(''.join(f'{SECURITY.checksum(path)}  {path.name}\n' for path in sorted(assets)))
    assets.append(checksums)
    release = upload_assets(repository, tag, commit, assets)
    if missing and not release['draft']:
        raise ValueError('Published release is missing a registry tag')
    for item in manifest['packages'].values():
        reference = item['image'] + ':' + tag
        if reference in missing:
            SECURITY.run([SECURITY.tool('crane'), 'push', candidate / item['file'], reference])
        actual = SECURITY.run([SECURITY.tool('crane'), 'digest', reference], capture_output=True, text=True).stdout.strip()
        if actual != item['image_digest']:
            raise ValueError('Registry did not preserve the checked package manifest')
    if release['draft']:
        latest = '-' not in tag and advances_latest(tag, pages(f'repos/{repository}/releases'), registry_tags())
        check_remote_tag(repository, tag, commit)
        release_id = release['id']
        published = api(f'repos/{repository}/releases/{release_id}', '--method', 'PATCH',
                        '-f', 'tag_name=' + tag, '-f', 'target_commitish=' + commit, '-F', 'draft=false',
                        '-F', 'prerelease=' + str('-' in tag).lower(), '-f', 'make_latest=' + str(latest).lower())
        if published['id'] != release_id or published['tag_name'] != tag or published['draft']:
            raise ValueError(f'GitHub did not finalize release {release_id} for {tag}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('qualify', 'download', 'publish', 'latest', 'registry-evidence'):
        child = sub.add_parser(name)
        child.add_argument('--repository', required=True)
        if name in {'qualify', 'publish', 'latest'}:
            child.add_argument('--commit', required=True)
        if name != 'registry-evidence':
            child.add_argument('--tag', required=True)
        if name in {'download', 'publish'}:
            child.add_argument('--candidate', type=Path, default=Path('build/candidate'))
        if name == 'publish':
            child.add_argument('--reports', type=Path, default=Path('build/security'))
            for field in ('candidate-id', 'reports-id', 'run-id'):
                child.add_argument('--' + field, type=int, required=True)
    args = parser.parse_args()
    if args.command == 'qualify':
        check_tag(args.tag, args.commit)
        check_remote_tag(args.repository, args.tag, args.commit)
        qualify(args.repository, args.commit)
    elif args.command == 'download':
        try:
            download(args.repository, args.tag, args.candidate.resolve())
        except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as error:
            reports = Path('build/security')
            summary = {'passed': False, 'release_tag': args.tag, 'errors': [str(error)], 'scopes': {}}
            SECURITY.write_json(reports / 'scan-summary.json', summary)
            SECURITY.write_scan_summary(reports, summary)
            raise
    elif args.command == 'publish':
        publish(args.repository, args.candidate.resolve(), args.reports.resolve(), args.tag, args.commit,
                args.candidate_id, args.reports_id, args.run_id)
    elif args.command == 'latest':
        check_remote_tag(args.repository, args.tag, args.commit)
        releases = pages(f'repos/{args.repository}/releases')
        if not any(item['tag_name'] == args.tag and not item['draft'] for item in releases):
            parser.error('The release must be published before updating documentation')
        latest = '-' not in args.tag and advances_latest(args.tag, releases, registry_tags())
        print(str(latest).lower())
    else:
        releases = pages(f'repos/{args.repository}/releases')
        missing = missing_release_evidence(releases, registry_tags())
        if missing:
            parser.exit(1, 'Registry tags without visible release evidence: ' + ', '.join(missing) + '\n')


if __name__ == '__main__':
    main()
