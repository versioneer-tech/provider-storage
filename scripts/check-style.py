#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Check the shared OSS structure and fixed tool inputs."""

from pathlib import Path
import json
import re
import runpy
import tomllib

import yaml

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = 'https://github.com/versioneer-tech/provider-storage'


def action_pin_errors(root):
    errors = []

    def check(value, path):
        if isinstance(value, dict):
            reference = value.get('uses')
            if reference is not None and not (
                    isinstance(reference, str) and
                    (reference.startswith('./') or re.fullmatch(r'[^@]+@[0-9a-f]{40}', reference))):
                errors.append(f'{path.relative_to(root)}: Action needs a full commit pin.')
            for child in value.values():
                check(child, path)
        elif isinstance(value, list):
            for child in value:
                check(child, path)

    for path in sorted((root / '.github').rglob('*')):
        if path.is_file() and path.suffix in {'.yml', '.yaml'}:
            for document in yaml.safe_load_all(path.read_text()):
                check(document, path)
    return errors


def main():
    errors = []

    def require(condition, message):
        if not condition:
            errors.append(message)

    readme = (ROOT / 'README.md').read_text()
    require(len(re.findall(r'^# ', readme, re.M)) == 1, 'README needs one Markdown title.')
    require(bool(re.match(r'# <img src="docs/imgs/logo.png" height="48" alt="[^"]+" /> Provider Storage\n', readme)),
            'README title needs the local logo and alt text.')
    sections = re.findall(r'^## (.+)$', readme, re.M)
    require(sections == ['Documentation', 'Development', 'Security', 'License'],
            'README sections must follow the common order.')
    for link in ['https://versioneer-tech.github.io/provider-storage/',
                 'docs/how-to-guides/installation.md', 'docs/reference-guides/api.md',
                 'SECURITY.md', 'LICENSE']:
        require(f']({link})' in readme, f'README is missing {link}.')

    config = yaml.safe_load((ROOT / 'mkdocs.yml').read_text())
    require(config.get('site_url') == 'https://versioneer-tech.github.io/provider-storage/' and
            config.get('repo_url') == REPOSITORY, 'MkDocs URLs must use the canonical destinations.')
    theme = config.get('theme', {})
    require(theme.get('name') == 'material' and theme.get('language') == 'en' and
            theme.get('logo') == 'imgs/logo.png' and theme.get('favicon') == 'imgs/favicon.ico',
            'MkDocs must use the common theme, language, and local artwork.')
    require(any(p.get('primary') == 'white' for p in theme.get('palette', [])),
            'MkDocs needs a white primary color.')
    require({'content.code.copy', 'search.suggest', 'toc.follow'} <= set(theme.get('features', [])),
            'MkDocs is missing common navigation or code features.')
    require({'search', 'mike'} <= set(config.get('plugins', [])), 'MkDocs needs search and mike.')
    extensions = {item: {} for item in config.get('markdown_extensions', []) if isinstance(item, str)}
    for item in config.get('markdown_extensions', []):
        if isinstance(item, dict):
            extensions.update(item)
    require({'admonition', 'pymdownx.superfences'} <= extensions.keys() and
            extensions.get('toc', {}).get('permalink') is True, 'MkDocs needs fences and heading links.')
    require(all(config.get('validation', {}).get('links', {}).get(key) == 'warn'
                for key in ('anchors', 'unrecognized_links')),
            'MkDocs must reject missing anchors and unrecognized links in strict builds.')
    require([next(iter(item)) for item in config.get('nav', [])] ==
            ['Home', 'How-to guides', 'Reference guides', 'Security'], 'MkDocs navigation order differs.')
    require({'Architecture'} <= {next(iter(item)) for item in config['nav'][2]['Reference guides']},
            'Architecture belongs under Reference guides.')
    require(config['nav'][-1].get('Security') == REPOSITORY + '/blob/main/SECURITY.md',
            'MkDocs needs the repository Security link.')
    require({REPOSITORY, 'https://versioneer.at/'} <=
            {item.get('link') for item in config.get('extra', {}).get('social', [])},
            'MkDocs needs repository and Versioneer footer links.')
    require(config.get('extra', {}).get('version', {}).get('provider') == 'mike',
            'MkDocs version selection needs mike.')

    project = tomllib.loads((ROOT / 'pyproject.toml').read_text())
    require(project.get('tool', {}).get('uv', {}).get('package') is False and
            {'docs', 'tools', 'test'} <= set(project['tool']['uv'].get('default-groups', [])),
            'The tooling project needs default docs, tools, and test groups.')
    require((ROOT / 'uv.lock').is_file(), 'The uv lock is missing.')
    hooks = yaml.safe_load((ROOT / '.pre-commit-config.yaml').read_text())
    require(hooks.get('default_install_hook_types') == ['pre-commit'], 'Install only the used hook stage.')
    for repo in hooks['repos']:
        require(repo['repo'] == 'local' or re.fullmatch(r'[0-9a-f]{40}', str(repo.get('rev', ''))),
                'External hooks need full commit pins.')
        for hook in repo['hooks']:
            require(hook.get('language') == 'system' and hook.get('entry', '').startswith('uv run --locked '),
                    'Hooks must use the locked uv project.')
    errors.extend(action_pin_errors(ROOT))
    security = runpy.run_path(str(ROOT / 'scripts/security.py'))
    for reference in security['external_images'](ROOT):
        require(bool(re.search(r'@sha256:[0-9a-f]{64}$', reference)), f'Image needs a digest: {reference}')
    tools = json.loads((ROOT / 'scripts/tools.json').read_text())
    artifacts = json.loads((ROOT / 'scripts/components.json').read_text())['artifacts']
    for name, spec in {**tools, **artifacts}.items():
        require(bool(re.fullmatch(r'[0-9a-f]{64}', spec.get('sha256', ''))),
                f'{name} needs a fixed download checksum.')
    require('commitizen' not in (ROOT / 'pyproject.toml').read_text().lower() and
            'commitizen' not in (ROOT / '.pre-commit-config.yaml').read_text().lower(),
            'Commitizen is outside the common tooling.')
    if errors:
        raise SystemExit('\n'.join(errors))
    print('OSS style checks pass.')


if __name__ == '__main__':
    main()
