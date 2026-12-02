#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check local Markdown links, images, and section anchors."""

from html.parser import HTMLParser
from pathlib import Path
import subprocess
from urllib.parse import unquote, urlsplit

import markdown

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = '/versioneer-tech/provider-storage'


class Links(HTMLParser):
    def __init__(self, content):
        super().__init__()
        self.links, self.anchors = [], set()
        self.feed(markdown.markdown(content, extensions=['toc', 'admonition', 'pymdownx.superfences', 'tables']))

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if 'id' in values:
            self.anchors.add(values['id'])
        if tag in {'a', 'img'}:
            target = values.get('href' if tag == 'a' else 'src')
            if target:
                self.links.append(target)


def local_target(root, path, link):
    target = urlsplit(link)
    name = unquote(target.path)
    fragment = unquote(target.fragment)
    if target.netloc == 'github.com':
        if name.rstrip('/') == REPOSITORY and fragment:
            return root / 'README.md', '' if fragment == 'readme' else fragment
        for kind in ('blob', 'tree'):
            prefix = f'{REPOSITORY}/{kind}/main/'
            if name.startswith(prefix):
                resolved = (root / name.removeprefix(prefix)).resolve()
                if not resolved.is_relative_to(root):
                    raise ValueError(f'path outside repository: {link}')
                return resolved, fragment
    if target.scheme or target.netloc:
        return None
    return (path.parent / name).resolve() if name else path, fragment


def check_links(root, paths):
    documents = {path: Links(path.read_text()) for path in paths if path.is_file()}
    errors = []
    for path, document in documents.items():
        for link in document.links:
            try:
                target = local_target(root, path, link)
            except ValueError as error:
                errors.append(f'{path.relative_to(root)}: {error}')
                continue
            if target is None:
                continue
            resolved, fragment = target
            if not resolved.exists():
                errors.append(f'{path.relative_to(root)}: missing {link}')
            elif fragment and resolved in documents and fragment not in documents[resolved].anchors:
                errors.append(f'{path.relative_to(root)}: missing anchor {link}')
    return errors


def main():
    names = subprocess.check_output(['git', 'ls-files', '--cached', '--others', '--exclude-standard', '-z'], cwd=ROOT).decode().split('\0')
    paths = sorted({ROOT / name for name in names if name.endswith('.md') and not name.startswith(('.codex/', 'build/'))})
    errors = check_links(ROOT, paths)
    if errors:
        raise SystemExit('\n'.join(errors))
    print(f'Local links and anchors pass in {len(paths)} Markdown files.')


if __name__ == '__main__':
    main()
