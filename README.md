# <img src="docs/imgs/logo.png" height="48" alt="Versioneer logo" /> Provider Storage

[![Tests](https://github.com/versioneer-tech/provider-storage/actions/workflows/pr.yaml/badge.svg?branch=main&event=push)](https://github.com/versioneer-tech/provider-storage/actions/workflows/pr.yaml)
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

Applications use the S3 credentials in `workspace/alice` and must reload them
during credential rollover. Operators must configure the backend and controller
credentials before users create Storage resources.

<a id="get-started"></a>

## Documentation

[Read the documentation online](https://versioneer-tech.github.io/provider-storage/),
or use the guides in this checkout:

| Task | Guide |
| --- | --- |
| Compare access rules and limits | [Backend differences](docs/how-to-guides/backend_differences.md) |
| Install packages and backend dependencies | [Installation](docs/how-to-guides/installation.md) |
| Prepare cloud controller credentials | [Cloud IAM bootstrap](docs/how-to-guides/cloud-iam-bootstrap.md) |
| Create buckets, rotate credentials, and check provisioning | [Use Storage](docs/how-to-guides/usage_concepts.md) |
| Request and grant bucket access | [Permissions](docs/how-to-guides/permissions.md) |
| Look up resource fields | [API reference](docs/reference-guides/api.md) |

Backend examples are in [`examples/overlays`](examples/overlays).

## Development

Use Linux AMD64, uv, Python 3.13, Docker, Git, and `jq`. Review
`scripts/tools.json` before setup; the installer checks its archive checksums
and does not run upstream install scripts.

### Setup

From the repository root:

```bash
uv sync --locked
uv run --locked python scripts/install-tools.py
export PATH="$PWD/build/tools:$PATH"
export DOCKER_CONFIG="$PWD/build/security-registry"
mkdir -p "$DOCKER_CONFIG"
```

uv manages `.venv` and installs the locked dependencies. `--locked` rejects a
stale lockfile; source builds are disabled. Public image checks use the separate
Docker configuration.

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

### Checks

Select checks with the known PR base commit, or the target branch:

```bash
uv run --locked python scripts/ci-checks.py --base main
uv run --locked bash tests/checks.bash
```

The comparison includes staged, unstaged, and untracked changes. Missing refs,
empty comparisons, dependencies, fixtures, CI, and unknown files select full
checks. For `docs_only=false`, also run:

```bash
docker ps
uv run --locked bash tests/unit.bash
```

Run all five backends; backend filters are for investigating failures. See
[test coverage](tests/README.md) for checks, fixtures, and scan limits.

Run the applicable [integration profiles](tests/integration/README.md) after
units pass. For the dedicated local Kind target, use a separate kubeconfig:

```bash
export KUBECONFIG="$PWD/build/provider-storage-it.kubeconfig"
uv run --locked bash tests/integration/create-cluster.bash
uv run --locked bash tests/integration/run.bash minio
```

The script reuses the dedicated cluster or creates it if absent. Check the
target first. Cloud profiles need controller Secrets and a test account.
Remove test resources or stop the cluster only when its operator directs you.

CI runs file checks on every change. Runtime changes also run full units,
MinIO integration, six-package installation in Kind, and production security
scans. Manual Tests runs select all checks. The final `required_checks` job
rejects failures, cancellations, and unexpected skips. See [SECURITY.md](SECURITY.md).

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
