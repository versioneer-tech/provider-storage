#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Report weekly tool and Python updates from upstream release metadata."""

import argparse
from datetime import UTC, datetime
from functools import partial
from html import escape
import json
from pathlib import Path
import re
import subprocess
import sys
import urllib.request

import yaml

ROOT = Path(__file__).resolve().parents[1]
GITHUB_API = 'https://api.github.com/'


def fetch(url, structured=True, github_cli=False):
    if github_cli and url.startswith(GITHUB_API):
        try:
            result = subprocess.run(['gh', 'api', '--hostname', 'github.com', url.removeprefix(GITHUB_API)],
                                    capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired as error:
            raise ValueError('GitHub API lookup timed out') from error
        if result.returncode:
            raise ValueError(result.stderr.strip() or 'GitHub API lookup failed')
        return json.loads(result.stdout) if structured else result.stdout
    request = urllib.request.Request(url, headers={'User-Agent': 'provider-storage-update-check'})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response) if structured else response.read().decode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reports', type=Path, default=ROOT / 'build/tool-updates')
    parser.add_argument('--github-cli', action='store_true', help='Use GitHub CLI for GitHub API requests')
    args = parser.parse_args()
    fetch_upstream = partial(fetch, github_cli=args.github_cli)
    results = []
    for name, spec in json.loads((ROOT / 'scripts/tools.json').read_text()).items():
        item = {'tool': name, 'current': spec['version']}
        try:
            match = re.match(r'https://github.com/([^/]+/[^/]+)/releases/', spec['url'])
            if match:
                item['latest'] = fetch_upstream(GITHUB_API + 'repos/' + match[1] + '/releases/latest')['tag_name'].lstrip('v')
            elif name == 'kubectl':
                item['latest'] = fetch_upstream('https://dl.k8s.io/release/stable.txt', False).strip().lstrip('v')
            elif name == 'crossplane':
                item['latest'] = fetch_upstream(GITHUB_API + 'repos/crossplane/cli/releases/latest')['tag_name'].lstrip('v')
            elif name == 'helm':
                item['latest'] = fetch_upstream(GITHUB_API + 'repos/helm/helm/releases/latest')['tag_name'].lstrip('v')
            else:
                raise ValueError('No upstream version source')
        except (OSError, ValueError, KeyError) as error:
            item['error'] = str(error)
        results.append(item)
    item = {'tool': 'Python', 'current': '.'.join(map(str, sys.version_info[:3]))}
    try:
        series = (ROOT / '.python-version').read_text().strip()
        releases = fetch_upstream('https://www.python.org/ftp/python/', False)
        versions = set(re.findall(r'href="(' + re.escape(series) + r'\.[0-9]+)/"', releases))
        item['latest'] = max(versions, key=lambda version: tuple(map(int, version.split('.'))))
    except (OSError, ValueError) as error:
        item['error'] = str(error)
    results.append(item)
    for name, spec in json.loads((ROOT / 'scripts/components.json').read_text())['artifacts'].items():
        item = {'tool': name, 'current': spec['url'].rsplit('/', 1)[-1]}
        try:
            if name != 'crossplane-chart':
                raise ValueError('No upstream artifact version source')
            index = yaml.safe_load(fetch_upstream('https://charts.crossplane.io/stable/index.yaml', False))
            item['latest'] = next(chart['version'] for chart in index['entries']['crossplane']
                                  if re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', chart['version']))
        except (OSError, ValueError, KeyError, StopIteration, yaml.YAMLError) as error:
            item['error'] = str(error)
        results.append(item)
    hooks = yaml.safe_load((ROOT / '.pre-commit-config.yaml').read_text())
    for spec in hooks['repos']:
        if spec['repo'] == 'local':
            continue
        item = {'tool': spec['repo'], 'current': spec['rev']}
        try:
            repository = spec['repo'].removeprefix('https://github.com/')
            release = fetch_upstream(GITHUB_API + 'repos/' + repository + '/releases/latest')
            ref = fetch_upstream(GITHUB_API + 'repos/' + repository + '/git/ref/tags/' + release['tag_name'])['object']
            if ref['type'] == 'tag':
                ref = fetch_upstream(ref['url'])['object']
            if ref['type'] != 'commit':
                raise ValueError('Hook release does not resolve to a commit')
            item.update(latest=release['tag_name'], latest_commit=ref['sha'],
                        update_available=ref['sha'] != spec['rev'])
        except (OSError, ValueError, KeyError) as error:
            item['error'] = str(error)
        results.append(item)
    args.reports.mkdir(parents=True, exist_ok=False)
    (args.reports / 'updates.json').write_text(json.dumps({'checked_at': datetime.now(UTC).isoformat(), 'tools': results}, indent=2) + '\n')
    lines = ['# Tool updates', '', 'Review versions and upstream checksums before changing the tool manifest.', '',
             '| Tool | Current | Upstream |', '| --- | --- | --- |']
    for item in results:
        upstream = item.get('latest')
        if 'error' in item:
            detail = escape(item['error']).replace('|', '&#124;').replace('\n', ' ')
            upstream = 'Lookup failed (' + detail + ')'
        lines.append(f"| {item['tool']} | {item['current']} | {upstream} |")
    (args.reports / 'summary.md').write_text('\n'.join(lines) + '\n')
    return any('error' in item for item in results)


if __name__ == '__main__':
    raise SystemExit(main())
