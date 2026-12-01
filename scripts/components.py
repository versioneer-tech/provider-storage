#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Fetch platform inputs after checking their fixed checksums."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parents[1]


def load():
    return json.loads((ROOT / 'scripts/components.json').read_text())


def artifact(name):
    entry = load()['artifacts'][name]
    if Path(entry['filename']).name != entry['filename'] or not re.fullmatch(r'[0-9a-f]{64}', entry['sha256']):
        raise ValueError('Invalid platform artifact identity')
    cache = ROOT / 'build/components'
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / entry['filename']
    if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == entry['sha256']:
        return path
    with urllib.request.urlopen(entry['url'], timeout=90) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != entry['sha256']:
        raise ValueError(f'Checksum mismatch for {name}')
    with tempfile.NamedTemporaryFile(dir=cache, delete=False) as temporary:
        temporary.write(data)
        checked = Path(temporary.name)
    checked.replace(path)
    return path


def image(repository):
    matches = {value for value in load()['images'].values()
               if value.split('@')[0].rsplit(':', 1)[0] == repository}
    if len(matches) != 1:
        raise ValueError(f'One image pin is required for {repository}')
    return matches.pop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group(required=True)
    options.add_argument('--artifact')
    options.add_argument('--image')
    args = parser.parse_args()
    print(artifact(args.artifact) if args.artifact else image(args.image))


if __name__ == '__main__':
    main()
