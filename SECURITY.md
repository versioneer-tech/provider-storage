# Security policy

## Supported releases

Security fixes target the latest stable release. Release candidates are for
testing. The default daily scan selects the latest stable release and the newest
RC for a newer version, or the newest RC when there is no stable release.
Manual scans can select older published tags. Unknown tags fail selection.

## Report a vulnerability

Send private reports to `oss@versioneer.at` or use GitHub's private vulnerability
reporting form. Include the affected release or commit, reproduction steps,
expected and actual behavior, and possible impact. Do not send credentials,
private data, or complete cluster logs. Maintainers coordinate a fix and
public disclosure with the reporter. Response times depend on availability.

## Checks and coverage

The [Tests workflow](.github/workflows/pr.yaml) defines the
[local check commands](README.md#checks). Code changes select units for all five
backends, MinIO integration, installation of a saved six-package candidate in Kind, and
production security checks. Documentation changes require file and documentation
checks. Manual runs select all checks. The final `required_checks` job rejects
failures, cancellations, and skips outside the selected documentation path.

| Input | Check |
| --- | --- |
| Current source | Generated Compositions and API reference, Markdown lint and local links, strict MkDocs, Python lint, workflow syntax, copyright, and redacted Gitleaks scan. Git history is outside this scan. |
| Build, documentation, and scan dependencies | Locked uv dependencies, hashed scan exports, Trivy inventory, and native pip-audit checks. |
| Six Configuration archives | Checksums, OCI manifest digests, exact metadata and embedded resources, and package consumer checks in Kind. |
| Runtime images | Pinned providers, functions, Crossplane, and lifecycle image; OS, language dependencies, and Go standard libraries detected by Trivy on Linux AMD64. |
| Provider dependencies | Immutable package metadata checked against the explicit provider pins before full units and integration deployment. Missing providers, version mismatches, and unsupported constraints fail. |
| Test dependencies | Separate scans before full units. Vulnerabilities are advisory; scanner errors and missing inventory fail. Shared runtime images remain in production scope. |

Local and CI dependencies come from `uv.lock`. Checked `requirements.txt`
exports supply separate production and test inventories to Trivy and pip-audit.
The production source scan excludes the shared uv lock because it also contains
test-only dependencies.

Integration checks require the current provider Deployment rollout and native
resources with `Ready=True` and `Synced=True`. Reported condition generations
must cover the current resource generation. AWS providers use HTTP readiness checks.

The offline consumer check installs the saved API and backend packages, checks
revision ownership and resource specifications, and verifies that each backend
names the same API release. It disables registry dependency resolution because
the candidate digests have not been published. It does not test registry version
selection. Cloud S3 enforcement needs the applicable cloud integration profile;
MinIO does not establish cloud isolation or permission enforcement.

There is no Go source module or executable application in this repository.
Go race tests and source govulncheck do not apply. External Go runtime components
are inventoried from their images. Inventories do not cover host software,
operator image overrides, other platforms, cloud services, or all native
libraries in Python build wheels. Operators must scan their deployed platform.

## Vulnerability policy

| Result | Effect |
| --- | --- |
| CRITICAL, with or without a fix | Block unless an exact active image exception applies |
| HIGH with a fix | Block unless an exact active image exception applies |
| HIGH without a fix | Block until an exact active image exception applies |
| MEDIUM, LOW, UNKNOWN | Retain in reports |
| Unsupported image OS | Block unless an exact active OS exception applies |
| Scanner failure, missing report, inventory, or SBOM | Block |

Native production audit failures and unresolved secret findings also block.
Maintainers must assess failed daily scans.

### Temporary upstream image exceptions

The [exception policy](scripts/vulnerability-exceptions.json) covers the listed
upstream images, including the pinned rclone runtime image. It records one
owner, reason, mitigation, tracking link, and acceptance period, with exact
immutable Linux AMD64 image references and upstream evidence. Current exceptions
run from 2026-12-01 until 2026-12-31. Dates use `YYYY-MM-DD`; the start date is included
and the expiry date is excluded (UTC).

Active image exceptions accept all blocking vulnerability findings, including
new CRITICAL findings, for the listed immutable references until expiry.
The OpenStack and OTC images retain separate exceptions for their exact
unsupported OS family and version. Other images and OS versions keep their
gates. Source dependency and native audit findings, secrets, scanner errors,
and missing reports, inventories, or SBOMs cannot use these exceptions.

Exceptions can last at most 31 days. Findings stay in full reports; the summary's
`accepted` list records accepted findings, their assessment, and expiry.
Publication checks the policy checksum and applies the current
date and policy again. A policy change requires another scan; expiry blocks
approval when an exception is still needed. Review upstream releases before
renewal. Acceptance does not repair vulnerable components or establish that
vulnerable code is unreachable. Platform operators must assess this remaining
risk before deployment.

Synthetic secret fixtures have file-specific scanner rules and whole-file
checksums in [secret-fixtures.json](scripts/secret-fixtures.json). Review the
values before changing that list. A changed fixture loses its exclusion.

The repository settings check on 2026-12-01 found GitHub secret scanning,
push protection, Dependabot alerts and security updates, and private vulnerability
reporting enabled.
Non-provider patterns and validity checks are not enabled. Gitleaks checks
current source files in CI.
Workflow definitions alone do not verify current hosted settings, branch-rule
scope, bypasses, or successful runs.

## Dependency maintenance

Actions and Python manifests receive weekly Dependabot checks. Minor and patch
updates are grouped by ecosystem; majors stay separate. The
[daily image report](.github/workflows/image-updates.yaml) checks runtime and test
tags and current-image digests. It does not apply updates. Review current-image
digest changes together and handle majors separately. Tags without a known
version pattern receive a digest check only.

The [weekly tool report](.github/workflows/tool-updates.yaml) checks tool releases
and the selected Python series, chart versions, and external hook revisions.
Hooks use the locked uv project; their repository definitions are pinned to full SHAs.
Tool versions and checksums are in [tools.json](scripts/tools.json); verify
upstream checksums before updates. Image and chart pins are in
[components.json](scripts/components.json) and the deployment manifests. Run
relevant tests and scans after an update; do not apply audit fixes automatically.
GitHub requires full SHA pins for Actions. Workflow definitions also pin
Actions to SHAs, images use digests, and Python installs use fixed hashes.

## Local candidate checks

After [setup](README.md#setup), use a new directory for each run:

```bash
uv run --locked python scripts/install-tools.py crossplane crane trivy
run_dir="$(mktemp -d "$PWD/build/candidate-check.XXXXXX")"
export DOCKER_CONFIG="$run_dir/registry"
mkdir -p "$DOCKER_CONFIG"
uv run --locked python scripts/security.py prepare --version 0.0.0-rc.1 \
  --commit "$(git rev-parse HEAD)" --candidate "$run_dir/candidate" --allow-dirty
uv run --locked python scripts/security.py scan --candidate "$run_dir/candidate" \
  --reports "$run_dir/reports" --allow-dirty
uv run --locked python scripts/security.py verify --candidate "$run_dir/candidate" \
  --reports "$run_dir/reports" --allow-dirty
```

Read `summary.md` and `scan-summary.json`. Reports retain all severities, scanner
and database versions, coverage limits, immutable image digests, and checksums.
`--allow-dirty` permits local diagnostics. A dirty candidate cannot be published.

## Release procedure

1. Prepare release notes with behavior changes, security fixes, and known limits.
   Use signed commits. On the computer with your signing key, configure commit
   signing and register its public key with GitHub. See
   [GitHub commit signing](https://docs.github.com/en/authentication/managing-commit-signature-verification/signing-commits).
2. Select a verified signed commit on the protected default branch. Wait for a
   full successful Tests run for that exact commit. PR runs and documentation
   paths do not qualify. Run Tests manually for a documentation-only commit.
3. Create an unsigned annotated tag with Git:
   `git -c tag.gpgSign=false tag -a <version> <commit> -m <version>`.
   Use `1.2.3` or `1.2.3-rc.1`, without a `v` prefix. Push the tag after the checks.
4. Check the publication workflow, all six registry packages, release assets,
   and versioned documentation.

Release qualification checks the unsigned annotated tag, effective default-branch
rules, commit signature, branch membership, and successful full CI jobs.
Required statuses must come from GitHub Actions. Rulesets must have no bypass
actors. The [stored settings](.github/rulesets/main.json) describe the intended rules.
Verify live settings with repository administration access:
`uv run --locked python scripts/repository-settings.py`. Use `--apply` to update them.

The release workflow builds versioned archives, tests their package consumer
and MinIO path, then uploads the candidate for seven days. It scans those saved
bytes and retains reports for 90 days, including failures. Publication downloads
by artifact ID, checks source commit, checksums, scan evidence, and OCI digests,
and pushes the saved archives without a rebuild. Only publication and docs jobs
receive write permissions. Untrusted PR code receives no publication credential.

Release assets contain six archives, the standalone IAM bootstrap script,
source inputs, per-package and external CycloneDX JSON SBOMs, the security
manifest, scan records, and checksums. Release notes are generated from merged
changes. Alpha, beta, and RC tags are
prereleases. Only stable versions can advance GitHub's latest release and the
documentation alias. Publication is serialized; an older stable version cannot
move those aliases backwards. There is no registry `latest` tag.

For partial publication, retain the original candidate, report artifact IDs,
and workflow run. Retry publication with those same inputs. Existing registry
tags and assets must match; conflicting bytes stop the retry. Missing assets
can be uploaded without replacing existing assets. If an asset has no GitHub
checksum, verify it before manual recovery. Do not rebuild or overwrite a
published release to repair its evidence. Documentation can be retried after
package publication succeeds.

Daily scans download published assets and scan the recorded immutable images
with current vulnerability data, without rebuilding or replacing releases.
Missing assets in an older release fail the scan; a default-branch source scan
does not verify that release. Matrices run at most two scans at once and retain
other results after a failure. Versioneer maintainers (`oss@versioneer.at`)
assess failed scheduled scans and arrange follow-up. Checksums identify content;
build attestations and consumer verification of build origin are not provided.

## Deployment boundary

Restrict write access to Storage, EnvironmentConfig, Composition, ProviderConfig,
provider Object, and managed resource objects. These resources can change cloud
permissions or select privileged controller credentials. Restrict Secret reads.
A user who can create Pods can usually mount Secrets in that namespace.

Consumer Secrets are native composed resources. Crossplane reads native source
Secrets through required resources. Provider-kubernetes uses Secret status
redaction, but Object specifications and annotations can still contain private
data. Retain the supplied MinIO log settings to prevent credential logging.

The supplied runtime settings use non-root users, read-only root filesystems,
capability drops, seccomp, and no privilege escalation where declared. They do
not establish tenant isolation. The platform operator must enforce Kubernetes
RBAC, admission, network policies, cloud IAM boundaries, backups, and credential
rotation. Check the [backend limits](docs/how-to-guides/backend_differences.md)
and [credential strategy](docs/architecture/credential-strategy.md).
