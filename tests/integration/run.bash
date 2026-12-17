#!/usr/bin/env bash
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

INTEGRATION_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.bash
source "${INTEGRATION_DIR}/lib.bash"

backend="$(selected_backend "${1:-}" "$0")"
mode="${2:-}"
if [[ -n "${mode}" && ( "${backend}" != minio || "${mode}" != --candidate ) ]] || (($# > 2)); then
  printf 'Use --candidate only with the MinIO profile.\n' >&2
  exit 1
fi

storage_args=("${backend}")
if [[ "${mode}" == --candidate ]]; then
  : "${KUBECONFIG:?Set the dedicated Kind kubeconfig for candidate checks.}"
  "${INTEGRATION_DIR}/deploy-providers.bash" minio --candidate
  minio_selection="$("${PROVIDER_STORAGE_PYTHON:-python3}" "${INTEGRATION_DIR}/install-candidate.py" \
    --kubeconfig "${KUBECONFIG}" --context "${KUBECTL_CONTEXT}" --print-minio-selection)"
  : "${minio_selection:?The candidate must supply a MinIO CompositionRevision.}"
  storage_args+=("${minio_selection}")
  kube wait crd/storages.versioneer.at --for=create --timeout=2m
  kube wait crd/storages.versioneer.at --for=condition=Established --timeout=2m
else
  "${INTEGRATION_DIR}/deploy-providers.bash" "${backend}"
fi
"${INTEGRATION_DIR}/deploy-storages.bash" "${storage_args[@]}"
"${INTEGRATION_DIR}/verify.bash" "${backend}"

if [[ "${backend}" == minio ]]; then
  "${PROVIDER_STORAGE_PYTHON:-python3}" "${INTEGRATION_DIR}/credentials.py" verify
fi
