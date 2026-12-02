# Tests

The unit suite checks Composition output and local helpers. It uses Docker
for function calls and renders across all five backends, and needs no Kubernetes
cluster. The CI integration profile tests MinIO in Kind. Cloud S3 access needs
the corresponding backend integration profile.

## Select checks

Run this from the repository root. Use the pull request base commit when it
is known, or the target branch:

```bash
uv run --locked python scripts/ci-checks.py --base main
```

[GitHub Actions](../.github/workflows/pr.yaml) defines the required checks.
Without `--head`, the comparison includes committed, staged, unstaged, and
untracked changes. Staged and unstaged paths are checked separately, including
edits that cancel each other. Use `--head` to compare two commits. Missing refs and empty
comparisons select full checks. Manual and release calls use the full suite.

Use the [local commands](../README.md#checks). For `docs_only=true`, run file
and documentation checks. Otherwise add full units and applicable integration
profiles. CI runs MinIO; cloud profiles need operator bootstrap and credentials.
The [security policy](../SECURITY.md) defines candidate and release gates.

File checks include Markdown lint with `.markdownlint.json`, local links,
strict MkDocs, and dependency pins. Presentation is reviewed manually. The generated API
reference keeps crdoc's heading layout and HTML tables through file-specific
exceptions. Existing line wrapping is preserved.

## Unit suite

Use the [Docker unit checks](../README.md#docker-unit-checks). Renders and schemas
use the locked Crossplane runtime and backend provider/function images. Full units
also check security policy, release reuse and fallback, and scan test dependencies.

The suite checks all five backends. To investigate a failure, pass backend
names: `uv run --locked bash tests/unit.bash minio aws`. Runtime changes need
the full suite. Renders share temporary function containers and a Docker
network, removed on exit.

| Check | Purpose |
| --- | --- |
| [Build and function runtime](function-runtime.py) | Generated files match source; response cache settings reach every pipeline; environment layers merge in order and allow missing configs. |
| [Credential and lifecycle behavior](composition-behavior.py) | Secrets stay available during rollover; policies retain the correct identities; cleanup Jobs have finite limits. |
| [Render and schema checks](unit.bash) | Bucket, access, credential, and lifecycle resources match expected output and provider schemas. |
| [CloudFerro](cloudferro.py) | External project ProviderConfig selection, cross-project grants, AWS profile wiring, and deletion dependencies. |
| [IAM bootstrap](bootstrap-iam.py) | Configuration, provider Secret formats, permission scope, credential reuse, and rotation recovery. |
| [Provider dependencies](../scripts/provider-dependencies.py) | Explicit provider versions satisfy the dependency metadata in their immutable packages. |
| [Access checks](integration/access-checks.py) | Owner and requester inputs match the access matrix; only the requested operation's AccessDenied satisfies a negative probe. |

Function checks use the pinned SDK and function containers. Render and schema
checks do not prove cloud enforcement, credential revocation, or tenant
isolation. Use the integration suite for S3 access checks.
Bootstrap checks copy the script to a temporary directory and use test
credentials with local cloud commands. They need no cloud login or cluster.
Native resources use Kubernetes schemas. Extension resources use the
Crossplane validator with missing schemas treated as errors.

## Fixtures

Shared inputs are in `examples/base/`. CloudFerro has project-specific inputs
in `cloudferro/tests/fixtures/`. Backend `tests/required/` and `tests/observed/`
files supply peer resources and provider state. Use the same scenario filename
in each directory. Expected renders are in `<backend>/tests/expected/`;
`expected/with-dependencies/` contains the render with supplied state.

| Shared scenario | Purpose |
| --- | --- |
| `001-buckets.yaml` | One bucket, a ReadWrite grant, and a request to another owner. |
| `002-buckets.yaml` | Weekly credentials, ReadOnly sharing, and lifecycle rules. |
| `003-buckets.yaml` | Credentials and an access request without an owned bucket. |
| `004-buckets.yaml` | Daily credentials, several requests, and an unresolved owner. |

Review render differences and update only fixtures affected by an intended
behavior change. Credential generation dates are normalized before comparison.
Crossplane packages and schemas use `build/crossplane-cache`;
`PROVIDER_STORAGE_CROSSPLANE_CACHE_DIR` can select another absolute path.
