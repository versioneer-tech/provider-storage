#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Lint maintained Markdown without changing its format."""

from pathlib import Path
import runpy
import subprocess


ROOT = Path(__file__).resolve().parents[1]


def main():
    security = runpy.run_path(str(ROOT / 'scripts/security.py'))
    paths = security['source_paths'](ROOT)
    markdown = [str(path) for path in paths if path.suffix == '.md']
    if markdown:
        subprocess.run(['rumdl', 'check', '--no-cache', '--flavor', 'mkdocs', *markdown], cwd=ROOT, check=True)


if __name__ == '__main__':
    main()
