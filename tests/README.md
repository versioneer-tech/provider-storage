# Tests

Start with the [local checks](../CONTRIBUTING.md#checks). The unit suite
checks the resources Crossplane would create. The
[integration profiles](integration/README.md) check what happens when
applications use those resources, including S3 access and revocation.

## Select checks

Use the pull request base commit or target branch for a local comparison.
Omit `--head` to include staged, unstaged, and untracked changes. Use
`--head` to compare two commits. [Selector tests](ci-checks.py) run with
the file checks because the decision affects whether CI can skip units.

File checks also run Markdown lint, local link and anchor checks, strict
MkDocs, and Action pin checks. The generated API reference keeps crdoc's
heading layout and HTML tables through file-specific lint exceptions.

## Unit suite

Use the [Docker unit checks](../CONTRIBUTING.md#docker-unit-checks) for
a complete run. Two shorter runs help isolate failures.

- `fast` checks generated Compositions and runs `test_*.py` on the host.
  It skips Docker, registry lookups, dependency scans, and IAM simulations.
- Backend names such as `minio aws` select the function, access, render,
  and schema checks for those backends. This skips the shared Python suite,
  shell syntax checks, IAM simulations, provider metadata, and scans.
  Select any combination of `minio`, `aws`, `otc`, `ovh`, and `cloudferro`.

### Find a failing check

| Check | What can go wrong |
| --- | --- |
| [Links](test_docs.py) and [Action pins](test_style.py) | A repository link points to a missing file or section, or an Action uses a mutable reference. |
| [Requirements](test_requirements.py) and [provider dependencies](test_provider_dependencies.py) | A failed export overwrites an inventory, or the pinned provider family fails a dependency constraint. |
| [Security](test_security.py) and [release decisions](test_release.py) | A scan misses a blocker, an acceptance matches the wrong input, or incomplete CI qualifies a release. |
| [Resource conditions](test_resources.py) | A stale condition or failed reconciliation looks ready. |
| [Function runtime](function-runtime.py) | Cache settings fail to reach the pipeline, or environment layers merge in the wrong order. |
| [Composition behavior](composition-behavior.py) | Rollover drops a working Secret or policy, or cleanup Jobs run without limits. |
| [Renders](unit.bash) and [schemas](schemas.py) | A generated resource differs from the expected manifest or fails validation. |
| [CloudFerro](cloudferro.py) | A grant uses the wrong project or a policy loses its credentials during deletion. |
| [IAM bootstrap](bootstrap-iam.py) | The script grants excessive permissions, recreates an identity, or loses credentials during rotation. |
| [Access checks](integration/access-checks.py) | The fixtures request the wrong access, or a negative probe accepts an unrelated error. |

The full run compares provider versions with [registry metadata](../scripts/provider-dependencies.py)
and [scans test dependencies](dependencies.bash). The IAM tests run a
temporary copy of the script with synthetic credentials and local substitutes
for the cloud CLIs. The access checks use synthetic probe results. Neither
needs a cluster or a cloud login.

Renders share temporary function containers and a Docker network. The runner
removes them on exit. Native resources use Kubernetes schemas. Crossplane
validates extension resources and fails if a schema is missing.

## Fixtures

Shared inputs are in `examples/base/`. CloudFerro has project-specific inputs
in `cloudferro/tests/fixtures/`. Backend `tests/required/` and `tests/observed/`
files supply peer resources and provider state. Use the same scenario filename
in each directory. Expected renders are in `<backend>/tests/expected/`.
Use `expected/with-dependencies/` for the render with supplied state.

| Shared scenario | Purpose |
| --- | --- |
| `001-buckets.yaml` | One bucket, a ReadWrite grant, and a request to another owner. |
| `002-buckets.yaml` | Weekly credentials, ReadOnly sharing, and lifecycle rules. |
| `003-buckets.yaml` | Credentials and an access request without an owned bucket. |
| `004-buckets.yaml` | Daily credentials, several requests, and an unresolved owner. |

Review render differences and update only fixtures affected by an intended
behavior change. Credential generation dates are normalized before comparison.
Crossplane caches packages and schemas in `build/crossplane-cache`.
Set `PROVIDER_STORAGE_CROSSPLANE_CACHE_DIR` to use another absolute path.
