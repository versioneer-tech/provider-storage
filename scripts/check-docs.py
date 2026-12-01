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


class Links(HTMLParser):
    def __init__(self, content):
        super().__init__()
        self.links, self.anchors = [], set()
        self.feed(markdown.markdown(content, extensions=['toc', 'fenced_code', 'tables']))

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if 'id' in values:
            self.anchors.add(values['id'])
        if tag in {'a', 'img'}:
            target = values.get('href' if tag == 'a' else 'src')
            if target:
                self.links.append(target)


def main():
    names = subprocess.check_output(['git', 'ls-files', '--cached', '--others', '--exclude-standard', '-z'], cwd=ROOT).decode().split('\0')
    paths = sorted({ROOT / name for name in names if name.endswith('.md') and not name.startswith(('.codex/', 'build/'))})
    documents = {path: Links(path.read_text()) for path in paths if path.is_file()}
    errors = []
    for path, document in documents.items():
        for link in document.links:
            target = urlsplit(link)
            if target.scheme or target.netloc:
                continue
            resolved = (path.parent / unquote(target.path)).resolve() if target.path else path
            if not resolved.exists():
                errors.append(f'{path.relative_to(ROOT)}: missing {link}')
            elif target.fragment and resolved in documents and unquote(target.fragment) not in documents[resolved].anchors:
                errors.append(f'{path.relative_to(ROOT)}: missing anchor {link}')
    if errors:
        raise SystemExit('\n'.join(errors))
    print(f'Local links and anchors pass in {len(documents)} Markdown files.')


if __name__ == '__main__':
    main()
