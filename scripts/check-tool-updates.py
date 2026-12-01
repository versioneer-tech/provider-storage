#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Report weekly tool and Python updates from upstream release metadata."""

import argparse
from datetime import UTC, datetime
import json
from pathlib import Path
import re
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]


def fetch(url, structured=True):
    request = urllib.request.Request(url, headers={'User-Agent': 'provider-storage-update-check'})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response) if structured else response.read().decode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reports', type=Path, default=ROOT / 'build/tool-updates')
    args = parser.parse_args()
    results = []
    for name, spec in json.loads((ROOT / 'scripts/tools.json').read_text()).items():
        item = {'tool': name, 'current': spec['version']}
        try:
            match = re.match(r'https://github.com/([^/]+/[^/]+)/releases/', spec['url'])
            if match:
                item['latest'] = fetch('https://api.github.com/repos/' + match[1] + '/releases/latest')['tag_name'].lstrip('v')
            elif name == 'kubectl':
                item['latest'] = fetch('https://dl.k8s.io/release/stable.txt', False).strip().lstrip('v')
            elif name == 'crossplane':
                item['latest'] = fetch('https://api.github.com/repos/crossplane/cli/releases/latest')['tag_name'].lstrip('v')
            elif name == 'helm':
                item['latest'] = fetch('https://api.github.com/repos/helm/helm/releases/latest')['tag_name'].lstrip('v')
            else:
                raise ValueError('No upstream version source')
        except (OSError, ValueError, KeyError) as error:
            item['error'] = str(error)
        results.append(item)
    item = {'tool': 'Python', 'current': '.'.join(map(str, sys.version_info[:3]))}
    try:
        series = (ROOT / '.python-version').read_text().strip()
        versions = set(re.findall(r'href="(' + re.escape(series) + r'\.[0-9]+)/"', fetch('https://www.python.org/ftp/python/', False)))
        item['latest'] = max(versions, key=lambda version: tuple(map(int, version.split('.'))))
    except (OSError, ValueError) as error:
        item['error'] = str(error)
    results.append(item)
    args.reports.mkdir(parents=True, exist_ok=False)
    (args.reports / 'updates.json').write_text(json.dumps({'checked_at': datetime.now(UTC).isoformat(), 'tools': results}, indent=2) + '\n')
    lines = ['# Tool updates', '', 'Review versions and upstream checksums before changing the tool manifest.', '',
             '| Tool | Current | Upstream |', '| --- | --- | --- |']
    for item in results:
        lines.append(f"| {item['tool']} | {item['current']} | {item.get('latest', 'Lookup failed; see updates.json')} |")
    (args.reports / 'summary.md').write_text('\n'.join(lines) + '\n')
    return any('error' in item for item in results)


if __name__ == '__main__':
    raise SystemExit(main())
