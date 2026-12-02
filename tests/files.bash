#!/usr/bin/env bash
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
reports="build/file-security/$(date -u +%Y%m%dT%H%M%SZ)-$$"
ruff check --select F scripts tests composition
python3 tests/ci-checks.py
python3 tests/file-checks.py
python3 scripts/requirements.py check
python3 scripts/build-api-docs.py --check
python3 scripts/check-docs.py
python3 scripts/check-style.py
mapfile -d '' -t markdown < <(git ls-files --cached --others --exclude-standard -z -- \
  '*.md' ':(exclude).codex/**' ':(exclude)build/**')
rumdl check --no-cache --flavor mkdocs "${markdown[@]}"
build/tools/actionlint -shellcheck=
python3 scripts/security.py files --reports "${reports}"
mkdocs build --strict --site-dir build/docs-check
