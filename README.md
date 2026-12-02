# <img src="docs/imgs/logo.png" height="48" alt="Versioneer logo" /> Provider Storage

[![Tests](https://github.com/versioneer-tech/provider-storage/actions/workflows/pr.yaml/badge.svg?branch=main&event=push)](https://github.com/versioneer-tech/provider-storage/actions/workflows/pr.yaml)
[![Package version](https://img.shields.io/github/v/tag/versioneer-tech/provider-storage?include_prereleases&sort=semver&label=package)](https://github.com/versioneer-tech/provider-datalab/pkgs/container/provider-storage%2Fapi)
[![License](https://img.shields.io/github/license/versioneer-tech/provider-storage)](LICENSE)

Provider Storage provisions S3 buckets and consumer credentials on MinIO,
AWS, Open Telekom Cloud (OTC), OVHcloud, and CloudFerro. Install the backends
you need in the same cluster. Declare buckets, access grants, and lifecycle
rules in a namespaced `Storage`.
Crossplane creates the provider resources from the platform's
[backend settings](docs/how-to-guides/installation.md#environment-settings).

> [!NOTE]
> The `main` branch uses `versioneer.at/v1`.
> The `legacy` branch maintains the latest `0.5.x` releases, the last series
> limited to `pkg.internal/v1beta1`.

Use Crossplane 2.4.4 or later in the v2 series. The
[installation guide](docs/how-to-guides/installation.md#dependency-baseline)
lists the provider and function versions and the shared runtime settings.

<a id="get-started"></a>

## Documentation

[Read the documentation online](https://provider-storage.versioneer.at/),
or use the guides in this checkout:

| Task | Guide |
| --- | --- |
| Compare access rules and limits | [Backend differences](docs/how-to-guides/backend_differences.md#backend-limits) |
| Install packages and backend dependencies | [Installation](docs/how-to-guides/installation.md) |
| Prepare cloud controller credentials | [Cloud IAM bootstrap](docs/how-to-guides/cloud-iam-bootstrap.md) |
| Create buckets and reload consumer credentials | [Use Storage](docs/how-to-guides/usage_concepts.md#credentials) |
| Check readiness and S3 access | [Verify provisioning](docs/how-to-guides/usage_concepts.md#verify-provisioning) |
| Remove buckets or a Storage | [Deletion behavior](docs/how-to-guides/backend_differences.md#deletion-behavior) |
| Request and grant bucket access | [Permissions](docs/how-to-guides/permissions.md) |
| Look up resource fields | [API reference](docs/reference-guides/api.md) |

After [installation](docs/how-to-guides/installation.md), save this example
as `storage.yaml`. It creates one MinIO bucket in the `workspace` namespace:

```yaml
apiVersion: versioneer.at/v1
kind: Storage
metadata:
  name: team-wonderland
  namespace: workspace
spec:
  crossplane:
    compositionSelector:
      matchLabels:
        provider: minio
  principal: alice
  buckets:
    - bucketName: wonderland
```

Apply it and check the result:

```bash
kubectl apply -f storage.yaml
kubectl get storage team-wonderland -n workspace
kubectl describe secret alice -n workspace
```

Applications use the S3 credentials in `workspace/alice` and must
[reload them during credential rollover](docs/how-to-guides/usage_concepts.md#credentials).
Operators must configure the backend and controller credentials before users
create Storage resources. Check [readiness and S3 access](docs/how-to-guides/usage_concepts.md#verify-provisioning)
before use; resource readiness alone does not prove access.

Backend examples are in [`examples/overlays`](examples/overlays).

## Development

Use this local workflow:

| Work | Environment |
| --- | --- |
| Generate files, preview documentation, and run file checks | Host tools |
| Run the full unit suite | Host tools and temporary Docker containers; no Kubernetes cluster |
| Run the provider and test reconciliation and S3 access | Dedicated Kind cluster (Kubernetes in Docker) |

Use Linux AMD64, uv, Python 3.13, and Git. Unit and integration checks also
need Docker and `jq`. Review the pinned downloads in
[`scripts/tools.json`](scripts/tools.json) before installation.

### Setup

Install the host tools from the repository root:

```bash
uv sync --locked
uv run --locked python scripts/install-tools.py actionlint gitleaks crdoc
```

uv installs the locked Python dependencies in `.venv`; `--locked` rejects a
stale lockfile. The installer puts `actionlint` (workflow checks), `gitleaks`
(secret checks), and `crdoc` (API generation) in `build/tools`. It verifies
archive checksums and does not run upstream install scripts.

Install the file checks as a pre-commit hook with
`uv run --locked pre-commit install`. Hooks use the locked project environment.

<a id="build"></a>

### Build and run

Edit `composition/`, then generate all five backend Compositions:

```bash
uv run --locked python scripts/build-composition.py
uv run --locked python scripts/build-api-docs.py
```

Include the generated files in the same change. The API reference comes from
`xrd.yaml`. See [Composition sources](composition/README.md) for the pipeline.
Preview the documentation with `uv run --locked mkdocs serve`.

To run the provider locally, use the
[MinIO integration workflow](#kind-integration-checks). It installs Crossplane,
the backend providers, and MinIO in Kind, then tests bucket access.

### Checks

#### Host checks

Select checks with the known PR base commit, or the target branch:

```bash
uv run --locked python scripts/ci-checks.py --base main
uv run --locked bash tests/checks.bash
```

The comparison includes staged, unstaged, and untracked changes. Missing refs,
empty comparisons, dependencies, fixtures, CI, and unknown files select full
checks.

#### Docker unit checks

For `docs_only=false`, install the additional test tools and run the full suite:

```bash
uv run --locked python scripts/install-tools.py crossplane dyff yq crane trivy
export PATH="$PWD/build/tools:$PATH"
export DOCKER_CONFIG="$PWD/build/security-registry"
mkdir -p "$DOCKER_CONFIG"
docker ps
uv run --locked bash tests/unit.bash
```

`PATH` selects the pinned test tools. The separate Docker configuration keeps
public image checks independent of your registry login.

Crossplane renders resources; `dyff` and `yq` compare output. `crane` reads
package metadata, and `trivy` scans dependencies. A successful run ends with
`All Composition unit tests passed.`

Run all five backends; backend filters are for investigating failures. See
[test coverage](tests/README.md) for checks, fixtures, and scan limits.
The suite removes its temporary containers and Docker network on exit.

#### Kind integration checks

After the Docker unit checks pass, run the MinIO profile in the same shell:

```bash
uv run --locked python scripts/install-tools.py kind kubectl helm
export KUBECONFIG="$PWD/build/provider-storage-it.kubeconfig"
uv run --locked bash tests/integration/create-cluster.bash
uv run --locked bash tests/integration/run.bash minio
```

The setup script starts stopped nodes, reuses the dedicated cluster, or creates
it if absent. It writes the separate kubeconfig above and uses context
`kind-provider-storage-it`. Check the target and get the operator's approval
before creating a cluster.

MinIO runs in Kind and needs no cloud account. All
[integration profiles](tests/integration/README.md) use this Kind cluster.
Cloud profiles also use cloud services and need controller Secrets and a test
account. The runner leaves the cluster and main
test resources available for inspection and another run.
Remove test resources or stop the cluster only when its operator directs you.

The [Tests workflow](.github/workflows/pr.yaml) defines file checks for every
change. Runtime changes select units for all five backends, MinIO integration,
six-package installation in Kind, and production security scans. Cloud access
needs separate backend integration runs. Manual and release calls select all checks.
The final `required_checks` job rejects failures, cancellations, and unexpected
skips. These definitions do not verify hosted branch-rule enforcement. See
[SECURITY.md](SECURITY.md).

### Maintain dependencies

Edit `pyproject.toml`, then update the lock and security inventories:

```bash
uv lock
uv run --locked python scripts/requirements.py export
uv run --locked python scripts/requirements.py check
```

`uv.lock` pins Python dependencies and their hashes. The four `requirements.txt`
files are generated scan inventories; CI rejects stale exports. Regenerate them
after dependency update PRs. To update a package within its declared range,
use `uv lock --upgrade-package <name>`, then regenerate the exports.

Review update diffs, scans, and tests. Keep image pins in
`scripts/components.json`, deployment sources, and generated manifests
consistent. See [dependency maintenance](SECURITY.md#dependency-maintenance)
for update schedules. Review fixture values before changing secret exclusions.

### Release and contribution

See [CONTRIBUTING.md](CONTRIBUTING.md) and the
[release procedure](SECURITY.md#release-procedure).

## Security

See [SECURITY.md](SECURITY.md) for supported releases, private reports, and
the scope of security checks.

## License

Apache License 2.0. See [LICENSE](LICENSE).
