#!/usr/bin/env bash
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

INTEGRATION_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.bash
source "${INTEGRATION_DIR}/lib.bash"

require_command docker
require_command kind
require_command kubectl

docker ps >/dev/null
: "${KUBECONFIG:?Set a separate KUBECONFIG path for the dedicated Kind cluster.}"

prepare_namespace() {
  kube apply -f "${MANIFEST_DIR}/namespaces.yaml"
}

cni_mtu_matches() {
  docker exec "$1" cat /etc/cni/net.d/10-kindnet.conflist |
    "${PROVIDER_STORAGE_PYTHON:-python3}" -c '
import json
import sys
plugins = json.load(sys.stdin)["plugins"]
expected = int(sys.argv[1])
raise SystemExit(not any(p.get("type") == "ptp" and p.get("mtu") == expected for p in plugins))
' "$2"
}

configure_network() {
  local node current target restart=0 deadline
  while IFS= read -r node; do
    current="$(docker exec "${node}" cat /sys/class/net/eth0/mtu)"
    target=1400
    ((current >= target)) || target="${current}"
    # Smaller packets prevent TLS handshake stalls on some host networks.
    docker exec "${node}" ip link set dev eth0 mtu "${target}"
    if ! cni_mtu_matches "${node}" "${target}"; then
      restart=1
    fi
  done < <(kind get nodes --name "${KIND_CLUSTER_NAME}")
  if ((restart)); then
    kube rollout restart daemonset/kindnet --namespace kube-system
    kube rollout status daemonset/kindnet --namespace kube-system --timeout=2m
  fi
  deadline=$((SECONDS + 60))
  while IFS= read -r node; do
    target="$(docker exec "${node}" cat /sys/class/net/eth0/mtu)"
    until cni_mtu_matches "${node}" "${target}"; do
      if ((SECONDS >= deadline)); then
        printf 'Kind CNI did not adopt the node MTU.\n' >&2
        exit 1
      fi
      sleep 2
    done
  done < <(kind get nodes --name "${KIND_CLUSTER_NAME}")
}

if kind_cluster_exists; then
  while IFS= read -r node; do
    state="$(docker inspect --format '{{.State.Status}}' "${node}")"
    case "${state}" in
      paused) docker unpause "${node}" ;;
      exited|created) docker start "${node}" ;;
      running) ;;
      *) printf 'Kind node %s has state %s.\n' "${node}" "${state}" >&2; exit 1 ;;
    esac
  done < <(docker ps -a --filter "label=io.x-k8s.kind.cluster=${KIND_CLUSTER_NAME}" --format '{{.Names}}')
  kind export kubeconfig --name "${KIND_CLUSTER_NAME}" --kubeconfig "${KUBECONFIG}"
  deadline=$((SECONDS + 300))
  until kube get --raw=/readyz --request-timeout=10s >/dev/null 2>&1; do
    if ((SECONDS >= deadline)); then
      printf 'The Kind API did not become ready.\n' >&2
      kube get nodes -o wide || true
      exit 1
    fi
    sleep 3
  done
  printf 'Reusing kind cluster %s with context %s.\n' \
    "${KIND_CLUSTER_NAME}" "${KUBECTL_CONTEXT}"
  kube cluster-info
  configure_network
  prepare_namespace
  exit 0
fi

log "Creating ephemeral kind cluster ${KIND_CLUSTER_NAME}"
kind create cluster \
  --name "${KIND_CLUSTER_NAME}" \
  --config "${MANIFEST_DIR}/kind.yaml" \
  --wait 5m
kube cluster-info
configure_network
prepare_namespace

printf 'Remove this test cluster only when its operator directs you:\n'
printf 'kind delete cluster --name %s\n' "${KIND_CLUSTER_NAME}"
