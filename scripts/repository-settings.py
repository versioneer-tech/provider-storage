#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Apply or check the repository's GitHub security and default-branch rules."""

import argparse
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = 'versioneer-tech/provider-storage'


def api(path, method='GET', body=None):
    return subprocess.run(['gh', 'api', 'repos/' + REPOSITORY + ('/' + path if path else ''),
                           '--method', method, '-H', 'X-GitHub-Api-Version: 2026-03-10', *(['--input', '-'] if body is not None else [])],
                          input=json.dumps(body) if body is not None else None,
                          capture_output=True, text=True, check=True).stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='Change the live GitHub repository.')
    args = parser.parse_args()
    expected = json.loads((ROOT / '.github/repository.json').read_text())
    actions = json.loads((ROOT / '.github/actions-permissions.json').read_text())
    rule = json.loads((ROOT / '.github/rulesets/main.json').read_text())
    rulesets = json.loads(api('rulesets'))
    matches = [item for item in rulesets if item['name'] == rule['name'] and item.get('source') == REPOSITORY]
    if len(matches) > 1:
        raise ValueError('More than one main ruleset exists')
    if args.apply:
        api('', 'PATCH', expected)
        api('actions/permissions', 'PUT', actions)
        api('vulnerability-alerts', 'PUT')
        api('automated-security-fixes', 'PUT')
        api('private-vulnerability-reporting', 'PUT')
        api('actions/permissions/workflow', 'PUT', {'default_workflow_permissions': 'read', 'can_approve_pull_request_reviews': False})
        path = 'rulesets/' + str(matches[0]['id']) if matches else 'rulesets'
        result = json.loads(api(path, 'PUT' if matches else 'POST', rule))
        matches = [result]
    actual = json.loads(api(''))
    for key, value in expected['security_and_analysis'].items():
        if actual['security_and_analysis'].get(key) != value:
            raise ValueError('GitHub setting differs: ' + key)
    api('vulnerability-alerts')
    api('automated-security-fixes')
    if not json.loads(api('private-vulnerability-reporting'))['enabled']:
        raise ValueError('Private vulnerability reporting is disabled')
    actual_actions = json.loads(api('actions/permissions'))
    if any(actual_actions.get(key) != value for key, value in actions.items()):
        raise ValueError('GitHub Actions SHA pinning policy differs')
    permissions = json.loads(api('actions/permissions/workflow'))
    if permissions['default_workflow_permissions'] != 'read' or permissions['can_approve_pull_request_reviews']:
        raise ValueError('Default workflow permissions are too broad')
    if len(matches) != 1:
        raise ValueError('The main ruleset is missing')
    actual_rule = json.loads(api('rulesets/' + str(matches[0]['id'])))
    for key in ('name', 'target', 'enforcement', 'bypass_actors', 'conditions'):
        if actual_rule[key] != rule[key]:
            raise ValueError('GitHub ruleset differs: ' + key)
    if sorted(actual_rule['rules'], key=lambda x: x['type']) != sorted(rule['rules'], key=lambda x: x['type']):
        raise ValueError('Default-branch rules differ')
    branch = actual['default_branch']
    effective = json.loads(api('rules/branches/' + branch))
    if not {item['type'] for item in rule['rules']} <= {item['type'] for item in effective}:
        raise ValueError('Rules do not cover the default branch')
    print('Verified live security settings and main ruleset ' + str(actual_rule['id']))


if __name__ == '__main__':
    main()
