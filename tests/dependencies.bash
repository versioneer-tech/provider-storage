#!/usr/bin/env bash
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
report_root="build/test-dependencies/$(date -u +%Y%m%dT%H%M%SZ)-$$"
mkdir -p build/security-registry
export DOCKER_CONFIG="$PWD/build/security-registry"
python="${PROVIDER_STORAGE_PYTHON:-python3}"
"${python}" scripts/security.py prepare --scope test --version 0.0.0-rc.1 \
  --commit "$(git rev-parse HEAD)" --candidate "${report_root}/candidate" --allow-dirty
status=0
"${python}" scripts/security.py scan --scope test --candidate "${report_root}/candidate" \
  --reports "${report_root}/reports" --allow-dirty || status=$?
# Vulnerabilities in test-only components are advisory; incomplete checks fail.
"${python}" - "${report_root}/reports/scan-summary.json" "${status}" <<'PY'
import json
from pathlib import Path
import sys
summary = json.loads(Path(sys.argv[1]).read_text())
if summary['errors']:
    raise SystemExit('Test dependency checks failed: ' + '; '.join(summary['errors']))
if int(sys.argv[2]) and summary['passed']:
    raise SystemExit('The test dependency scanner exited unexpectedly')
print('Test dependency reports: ' + str(Path(sys.argv[1]).parent))
if not summary['passed']:
    print('Review the advisory findings before use of test components.')
PY
