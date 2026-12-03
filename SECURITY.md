# Security policy

## Supported releases

Security fixes target the latest stable release. Release candidates are for
testing. Daily scans select the latest stable release and the newest RC for a
newer version, or the newest RC when there is no stable release. Manual scans
can select older published tags; unknown tags fail.

## Report a vulnerability

Send private reports to `oss@versioneer.at` or use GitHub's private vulnerability
reporting form. Include the affected release or commit, reproduction steps,
expected and actual behavior, and possible impact. Do not send credentials,
private data, or complete cluster logs. Maintainers coordinate a fix and
public disclosure with the reporter. Response times depend on availability.

## Checks and coverage

The [Tests workflow](.github/workflows/pr.yaml) uses the
[local check commands](README.md#checks). Full runs check all five backends,
MinIO integration, saved-package installation in Kind, and production security.
Documentation-only changes run file and documentation checks. Manual and
release calls run all checks. See the [test guide](tests/README.md).

`required_checks` rejects failures, cancellations, and unexpected skips.
Require it in branch rules to block merges; workflow definitions alone do not
establish hosted enforcement. Check jobs have read access. Only publication
jobs receive release or documentation write access.

| Input | Check |
| --- | --- |
| Current source | Generated files, lint, local links, strict MkDocs, workflow syntax, and redacted Gitleaks scan; no full Git history scan. |
| Python dependencies | Root uv lock, hashed scan exports, Trivy inventories, and native pip-audit checks. Production exports exclude test-only dependencies. |
| Six Configuration archives | Checksums, OCI digests, metadata, embedded resources, API dependencies, and package consumer checks in Kind. |
| Runtime images | Pinned providers, functions, Crossplane, and lifecycle image; OS, language dependencies, and Go standard libraries detected by Trivy on Linux AMD64. |
| Provider dependencies | Immutable package metadata must match the explicit provider graph before units and integration deployment. |
| Test dependencies | Separate scans before full units. Vulnerabilities are advisory; scanner errors and missing inventory fail. Shared runtime images remain in production scope. |

The offline consumer checks saved bytes, active revisions, ownership, and
resource specifications. It disables registry dependency resolution for
unpublished digests. Cloud S3 enforcement needs the applicable cloud profile;
MinIO does not establish cloud isolation or permission enforcement.

Scans exclude host software, operator image overrides, other platforms, cloud
services, and some native libraries in Python build wheels. Operators must
scan their deployed platform. Checksums identify content, not trusted build origin.

## Vulnerability policy

| Result | Effect |
| --- | --- |
| CRITICAL or HIGH, with or without a fix | Block unless an exact active image exception applies |
| MEDIUM, LOW, UNKNOWN | Retain in reports |
| Unsupported image OS | Block unless an exact active OS exception applies |
| Scanner failure, missing report, inventory, or SBOM | Block |

Native production audit failures and unresolved secret findings also block.
Maintainers must assess failed daily scans. Candidates are retained for seven
days; reports and SBOMs for 90 days, including failed scans. Release assets
keep the inventories and scan results.

### Temporary upstream image exceptions

The [exception policy](scripts/vulnerability-exceptions.json) lists immutable
Linux AMD64 images, upstream evidence, owner, reason, mitigation, and dates.
Acceptance covers all blocking findings in those exact images, including new
CRITICAL findings. Unsupported OS exceptions also need an exact family and version.

Exceptions last at most 31 days. The start date is included and expiry is
excluded (UTC). Publication checks the policy checksum and applies the current
date again; policy changes need a new scan. Source findings, native audits,
secrets, scanner errors, and missing evidence cannot use these exceptions.
Review upstream releases before renewal. Acceptance does not fix vulnerable
components; operators must assess the remaining deployment risk.

Synthetic secret fixtures use file-specific rules and whole-file checksums in
[secret-fixtures.json](scripts/secret-fixtures.json). A changed fixture loses
its exclusion. Review the values before changing that list.

## Dependency maintenance

[Dependabot](.github/dependabot.yml) checks Actions, hooks, and Python inputs monthly.
Minor/patch updates are grouped by ecosystem; majors stay separate. The
[daily image report](.github/workflows/image-updates.yaml) checks runtime and
test tags and digests. The [weekly tool report](.github/workflows/tool-updates.yaml)
checks tools, Python, charts, and hook revisions. Reports do not apply updates.

Supported Dependabot security updates run when vulnerabilities are reported,
independent of the monthly schedule. Alerts and automated security fixes must
be enabled in repository settings. Docker and pre-commit have no
[security PR coverage](https://docs.github.com/en/code-security/reference/supply-chain-security/supported-ecosystems-and-repositories);
image reports and release scans remain required. The daily report covers image
pins and digest changes that Dependabot cannot update in the component manifest.

Actions and hooks use full SHAs, images use digests, and downloaded tools use
fixed checksums. Python uses the uv lock and hashed exports. Follow
[dependency maintenance](README.md#maintain-dependencies), review install behavior,
and repeat relevant checks. Do not apply audit fixes automatically.

## Local candidate checks

After [setup](README.md#setup), use a new directory for each run:

```bash
uv run --locked python scripts/install-tools.py crossplane crane trivy
mkdir -p build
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

Read `summary.md` and `scan-summary.json` for findings, errors, and coverage.
`--allow-dirty` permits local checks; these candidates cannot be published.

## Release procedure

1. Prepare release notes with behavior changes, security fixes, and known limits.
   Use signed commits and wait for the selected checks to pass.
2. From a clean checkout, create and push an unsigned tag for a commit on the
   protected default branch: `git -c tag.gpgSign=false tag <version> <commit>`.
   Use `1.2.3` or `1.2.3-rc.1`, without a `v` prefix.
3. Check publication, all six registry packages, release assets, and versioned docs.

The [release workflow](.github/workflows/tag.yaml) reuses full Tests for the
exact commit from a default-branch push, a manual run on that branch, or an
earlier release attempt. It waits up to 90 minutes for active Tests. If no run
exists, or only documentation checks ran, it calls the shared full Tests
workflow at the tagged commit. A successful PR run alone does not qualify.
Failures, cancellations, unexpected skips, API errors, and timeouts block
publication without an automatic retry.

After qualification, the workflow rechecks protection, tag identity, and branch
membership. It builds the versioned candidate, checks its package consumer and
MinIO path, then scans the saved bytes. Publication retrieves the candidate
and reports by artifact ID, verifies them, and pushes the saved archives without
a rebuild. Release assets include the six archives, IAM bootstrap script,
source, CycloneDX SBOMs, security manifest, scan records, and checksums.

Publication is serialized. Documentation follows artifacts. Alpha, beta, and
RC tags are prereleases; only stable releases advance release and documentation
aliases. Version comparisons prevent older stable releases from moving them
backward. There is no registry `latest` tag.

`required_publication` fails unless qualification, the scanned candidate,
publication, and versioned documentation succeed. It permits skipped full
Tests only when selection explicitly reuses qualifying CI.

For partial publication, retain the original candidate, report artifact IDs,
and workflow run. Retry with those inputs. Existing tags and assets must match;
conflicting bytes stop the retry. Missing assets can be added. If an asset has
no GitHub checksum, verify it before manual recovery. Do not rebuild or overwrite
a published release. Documentation can be retried after package publication.

Daily scans use published assets and recorded image digests with current
vulnerability data. They do not rebuild releases. Missing evidence fails the
scan; current source scans do not verify older releases.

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
