# Security policy

## Supported releases

Security fixes target the latest stable release. Release candidates are for
testing. [Scheduled scans](#daily-scans-and-retention) also cover a newer
release candidate when one is available.

## Report a vulnerability

Send private reports to [oss@versioneer.at](mailto:oss@versioneer.at) or use
[GitHub private reporting](https://github.com/versioneer-tech/provider-storage/security/advisories/new).
Include the affected release or commit, reproduction steps, expected and actual
behavior, and possible impact. Do not send credentials, private data, or
complete cluster logs. Maintainers coordinate a fix and disclosure with the
reporter. Response times depend on availability.

<a id="checks-and-coverage"></a>

## Build and release checks

The [Tests workflow](.github/workflows/pr.yaml) checks files on every run.
Full runs render all five backends and scan a saved candidate containing
six Configuration packages. The runtime job installs the same candidate
in Kind and checks MinIO. Draft pull requests defer the Kind step.

The final `required_checks` job rejects failures, cancellations, and
unexpected skips. Repository settings determine whether this result blocks
a merge. Only publication jobs receive write access. CI does not verify
commit or tag signatures.

| Scan | Coverage |
| --- | --- |
| Files | Generated files, YAML and Markdown lint, local links, strict MkDocs, immutable Action pins, and redacted Gitleaks checks on the current source. |
| Dependencies | Hashed Python exports from the uv lock, Trivy inventories, pip-audit, and provider package metadata against the declared dependency graph. |
| Candidate | Checksums, OCI digests, embedded resources and metadata for six Configuration archives, plus Linux AMD64 provider, function, Crossplane, and lifecycle images. |

<a id="dependency-maintenance"></a>

### Dependency updates and tool installation

[Dependabot](.github/dependabot.yml) checks Actions, hooks, and Python inputs
monthly. It groups minor and patch updates by ecosystem and keeps majors
separate. Supported security updates run independently when enabled.
The [daily image report](.github/workflows/image-updates.yaml) checks runtime
and test tags and digests. The [weekly tool report](.github/workflows/tool-updates.yaml)
checks tools, Python, charts, and hook revisions. Reports do not apply updates.

Actions and hooks use full commit SHAs, images use digests, and downloads use
fixed checksums. Follow [dependency maintenance](CONTRIBUTING.md#maintain-dependencies),
review install behavior, and repeat the selected checks. Do not apply audit
fixes automatically.

<a id="local-candidate-checks"></a>
<a id="release-procedure"></a>
<a id="candidate-and-publication"></a>

For the exact checks and recovery steps, see [continuous integration](CONTRIBUTING.md#continuous-integration),
[local candidate checks](CONTRIBUTING.md#local-candidate-checks), and
[publication](CONTRIBUTING.md#candidate-and-publication).

<a id="vulnerability-policy"></a>
<a id="temporary-upstream-image-exceptions"></a>

## Scan policy

Production findings rated CRITICAL or HIGH block release until fixed or
covered by a matching acceptance. This includes HIGH findings without a fix.
Reports retain all severities and list unfixed HIGH counts separately.

Record accepted findings in the [schema 5 policy](scripts/vulnerability-exceptions.json).
Set `accepted_on` and `accepted_by` to the review date and reviewer email.
Set `accepted_reason` when deferring an available fix. Vulnerability
acceptances apply to the listed advisories at the reviewed severity.

- Use `image` for findings in an exact image digest. An unfixed HIGH finding
  requires a `dependency` entry even when it comes from an image.
- Use `dependency` for an unfixed HIGH finding in an exact source or image
  inventory, package, and installed version.
- Add `end_of_life_os` to an `image` entry to accept end of support for that
  image digest. Set `family` and `version` to the values reported by the
  scanner. The entry's acceptance date and reviewer cover both the OS
  and any listed advisories. For OS-only approval, omit `severity` and
  `advisories`.

Unsupported image operating systems require a matching OS acceptance.
Failed production audits, unresolved secret findings, scanner errors, and
missing reports, inventories, or SBOMs always block release.
[Synthetic secret fixtures](scripts/secret-fixtures.json)
match only the listed rules, file paths, and whole-file checksums.

Review entries against the current candidate and supported releases. Remove
entries that no longer apply. Policy changes require a new scan before publication.

### Daily scans and retention

[Daily scans](.github/workflows/security-daily.yaml) check the latest stable
release and the newest RC for a newer version, or the newest RC if no stable
release exists. [Manual runs](CONTRIBUTING.md#rescan-a-published-release)
can select older published tags. Unknown tags and missing evidence fail.
Maintainers assess failed scans.

The rescan downloads the saved candidate, verifies checksums and package
digests, and applies the current policy and vulnerability data. It resolves
the published Git tag and checks that commit against the manifest and
publication record. Registry-only tags in scheduled coverage fail the release
evidence check while the workflow scans the selected GitHub releases.

CI retains candidates for seven days and reports and SBOMs for 90 days,
including failed scans. Release assets keep the inventories and scan results.

### Coverage and verification limits

Test-only findings are advisory. The unit suite reports them separately
under `build/test-dependencies/`. Scanner errors and missing inventory fail
the checks. Shared runtime images remain in production scope. Trivy checks
detected OS and language packages, including the Go standard library.
Scans exclude full Git history, host software, operator overrides, other
platforms, cloud services, and some native libraries in Python wheels.
Scan your deployed platform. Checksums identify content but cannot prove origin.

The offline Kind consumer checks active revisions, ownership, and resource
specifications with registry dependency resolution disabled. Verify cloud
S3 permissions with the applicable [cloud profile](tests/integration/README.md).

## Deployment boundary

Restrict writes to Storage, EnvironmentConfig, Composition, ProviderConfig,
provider Object, and managed resources. They can change cloud permissions
or select privileged credentials. Restrict Secret reads and Pod creation.
Anyone who can create Pods can usually mount Secrets in that namespace.

Crossplane composes consumer Secrets directly. Provider-kubernetes redacts
Secret status, but Object specifications and annotations can contain private
data. Keep the [runtime and logging settings](docs/how-to-guides/installation.md#resource-scope-and-credentials).

Operators enforce tenant isolation through Kubernetes RBAC, admission, network
policies, and cloud IAM. They also own backups and credential rotation. See
the [backend limits](docs/how-to-guides/backend_differences.md#backend-limits)
and [credential strategy](docs/architecture/credential-strategy.md#storage-and-access).
