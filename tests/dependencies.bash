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
printf 'Test dependency reports: %s\n' "${report_root}/reports"
# The scanner reports test findings as advisories and fails on incomplete checks.
"${python}" scripts/security.py scan --scope test --candidate "${report_root}/candidate" \
  --reports "${report_root}/reports" --allow-dirty
