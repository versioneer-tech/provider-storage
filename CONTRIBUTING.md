# Contribute

Open an issue before a large change. For a defect, include the affected version,
steps to reproduce it, and the expected result. Use synthetic data. Remove
credentials and private data from logs and examples.

Keep pull requests focused. Explain the behavior change and list the completed
checks, failures, and checks that could not run. Add tests for required behavior,
a known defect, or a material risk. Sign commits.

Contributions use the [Apache-2.0 license](LICENSE). Keep copyright and upstream
notices. No contributor license agreement is required.

Send private vulnerability reports through the [security policy](SECURITY.md#report-a-vulnerability).

## Development

### Setup

Use Linux AMD64 with Git, Bash, and Python 3 to run the installer. The
project uses [Python 3.13](.python-version) through uv.
Review the pinned downloads in [scripts/tools.json](scripts/tools.json).
From the repository root, install uv, sync the locked project, and set up
the file checks.

```bash
python3 scripts/install-tools.py uv
export PATH="$PWD/build/tools:$PATH"
uv sync --locked
uv run --locked python scripts/install-tools.py gitleaks crdoc
uv run --locked pre-commit install
```

The installer verifies archive checksums. File checks use `gitleaks` for
secret detection and `crdoc` for the API reference. Keep `build/tools` first
on `PATH` when you open a new shell.

<a id="build"></a>

### Build and run

After editing `composition/`, generate all five backend Compositions.
Regenerate the API reference when `xrd.yaml` changes.

```bash
uv run --locked python scripts/build-composition.py
uv run --locked python scripts/build-api-docs.py
```

Include the generated files in the same change.
See [Composition sources](composition/README.md) for the pipeline.
Preview the documentation with `uv run --locked mkdocs serve`.

To run the provider locally, use the
[MinIO integration workflow](#kind-integration-checks). It installs Crossplane,
the backend providers, and MinIO in Kind, then tests bucket access.

### Checks

#### Host checks

Run the selector with the pull request base commit when known, or the
target branch. Run file checks for every change.

```bash
uv run --locked python scripts/ci-checks.py --base origin/main
uv run --locked bash tests/checks.bash
```

The selector compares committed, staged, unstaged, and untracked changes
separately. For `docs_only=true`, the file checks are sufficient. Otherwise
run the full units, applicable integration profiles, and
[candidate checks](#local-candidate-checks). Empty comparisons, missing
refs, and unknown files select full checks.

| Command | What it checks |
| --- | --- |
| `uv run --locked bash tests/checks.bash` | Lint, generated files, local links, strict MkDocs, Action pins, secret detection, and whitespace. |
| `uv run --locked bash tests/unit.bash fast` | Generated Compositions and Python helper tests, including scan and release decisions. No Docker or cluster needed. |
| `uv run --locked bash tests/unit.bash minio aws` | Function behavior, access scenarios, renders, and schemas for the selected backends. Needs Docker. |
| `uv run --locked bash tests/unit.bash` | All five backends, helper tests, simulated IAM operations, shell syntax, provider metadata, and test dependency scans. |
| `uv run --locked bash tests/integration/run.bash minio` | Bucket operations, sharing, rotation, and cleanup in the dedicated Kind cluster. |

Use `fast` or a [backend selection](tests/README.md#unit-suite) while working
on a failure. Run the full suite before submitting a runtime change.
File checks write the site to `build/docs-check/` and secret scan reports
to a new directory under `build/file-security/`.

#### Docker unit checks

Install Docker on the host. The IAM tests use `/usr/bin/python3`, `jq`,
OpenSSL, `setsid`, and GNU core utilities to simulate cloud operations.
You need registry access to fetch the pinned images and package metadata.
The tests need no cloud login or Kubernetes cluster.

```bash
uv run --locked python scripts/install-tools.py crossplane dyff yq crane trivy
export DOCKER_CONFIG="$PWD/build/security-registry"
mkdir -p "$DOCKER_CONFIG"
docker ps
uv run --locked bash tests/unit.bash
```

`PATH` selects the pinned test tools. The separate Docker configuration keeps
public image checks independent of your registry login.

Crossplane renders resources. `dyff` and `yq` compare output. `crane` reads
package metadata, and `trivy` scans dependencies. A successful run ends with
`All Composition unit tests passed.`

The suite removes its temporary containers and Docker network on exit.
It prints the path to `build/test-dependencies/<run>/reports/`. Check
`summary.md` for [advisory findings](SECURITY.md#coverage-and-verification-limits).
A scanner error or missing inventory fails the run.

#### Kind integration checks

After the Docker unit checks pass, run the MinIO profile in the same shell.

```bash
uv run --locked python scripts/install-tools.py kind kubectl helm
export KUBECONFIG="$PWD/build/provider-storage-it.kubeconfig"
uv run --locked bash tests/integration/create-cluster.bash
uv run --locked bash tests/integration/run.bash minio
```

All [integration profiles](tests/integration/README.md) use the dedicated
Kind cluster and context `kind-provider-storage-it`. Setup writes the separate
kubeconfig, starts stopped nodes, or creates the cluster if absent.
Get operator approval before creating or stopping the cluster or removing
test resources. The runner leaves them available for inspection.

MinIO needs no cloud account. Cloud profiles also need controller Secrets,
operator bootstrap, and a test account.

#### Continuous integration

The [Tests workflow](.github/workflows/pr.yaml) runs file checks on every
change. A full run builds one candidate containing the API package and all
five backends. The security job scans that candidate. After units pass,
the runtime job installs the same packages by artifact ID and checks MinIO
in Kind. Draft pull requests defer the Kind step. Manual runs and calls
from the release workflow always select full checks.

Review the failing job when `required_checks` fails. That final job also
rejects cancellations and skips outside the selected checks. For differences
between checking the source and installing the saved packages, see the
[saved package consumer](tests/integration/README.md#saved-package-consumer).

### Maintain dependencies

After editing `pyproject.toml`, update the lock and security inventories.

```bash
uv lock
uv run --locked python scripts/requirements.py export
uv run --locked python scripts/requirements.py check
```

`uv.lock` pins Python dependencies and their hashes. The four `requirements.txt`
files are generated scan inventories. CI rejects stale exports. Regenerate them
after dependency update PRs. To update a package within its declared range,
use `uv lock --upgrade-package <name>`, then regenerate the exports.

Review update diffs, scans, and tests. Keep [image pins](scripts/components.json),
deployment sources, and generated manifests consistent. See the
[update schedules](SECURITY.md#dependency-updates-and-tool-installation).
Review fixture values before changing [secret exclusions](scripts/secret-fixtures.json).

## Local candidate checks

After [setup](#setup), use a new directory for each candidate and its reports.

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

Read `summary.md` for counts and errors. Use `scan-summary.json` for the
image digests, dependency checksums, and [risk acceptances](SECURITY.md#scan-policy).
To test the saved packages in Kind, use the
[saved package consumer](tests/integration/README.md#saved-package-consumer).
Candidates built with local changes cannot be published.

## Candidate and publication

1. Update [CHANGELOG.md](CHANGELOG.md) and prepare release notes with behavior
   changes, security fixes, and known limits. Sign the release commit and
   verify full Tests for that commit on the protected default branch. Start
   a manual run after a docs-only change.
2. From a clean checkout, create and push an unsigned tag with Git.
   Use `git -c tag.gpgSign=false tag <version> <commit>` and a version such
   as `1.2.3` or `1.2.3-rc.1`, without a `v` prefix.
3. Check `required_publication`, the six registry packages, release assets,
   and versioned documentation. Compare package digests and the commit in
   `publication.json` with `security-manifest.json`. Assess failed scans
   before retrying.

The [release workflow](.github/workflows/tag.yaml) reuses full Tests for the
exact commit from a default-branch push, a manual run on that branch, or an
earlier release attempt. It waits up to 90 minutes for active Tests. If no run
exists, or only documentation checks ran, it calls the shared full Tests
workflow at the tagged commit. A successful PR run alone does not qualify.
Failures, cancellations, unexpected skips, API errors, and timeouts block
publication without an automatic retry.

After qualification, the workflow rechecks protection, tag identity, and branch
membership. It builds the versioned candidate, installs all six saved packages
in Kind, runs the MinIO integration suite against the installed CompositionRevision,
and scans the candidate.
The publication job retrieves the candidate and reports by artifact ID.
It verifies them against the current [scan policy](SECURITY.md#scan-policy)
and pushes those same archives. Release assets include the six archives,
IAM bootstrap script, source, CycloneDX SBOMs, security manifest, scan records,
and checksums.

The tag workflow uses one publication queue with up to 100 pending runs.
Documentation follows artifact publication and uses the release tag
for package and source links. Alpha, beta, and RC tags are prereleases.
Only the newest stable release advances the GitHub release and documentation
aliases. Both checks use stable versions in GitHub Releases and the registry.
The documentation check also uses the deployed documentation versions.
There is no registry `latest` tag.

`required_publication` fails unless qualification, the scanned candidate,
publication, and versioned documentation succeed. It permits skipped full
Tests only when selection explicitly reuses qualifying CI.

### Recover a partial publication

Keep the original workflow run, candidate, and scan reports. Before retrying
a failed publication job, check the tag commit and both artifact IDs against
the run and any existing `publication.json`. Compare existing registry digests
and release asset checksums with those inputs. Stop if evidence is missing
or differs. Rebuilding the candidate produces a different artifact.

Retry the failed job with the original inputs. The publisher checks existing
registry tags and existing asset bytes before adding missing assets. It uploads
`publication.json` first and checks the remote tag again before publishing the
draft. A draft with other assets and no publication record requires maintainer
review. If publication succeeded and only documentation failed, retry the
documentation job.

### Rescan a published release

Open [Rescan published releases](https://github.com/versioneer-tech/provider-storage/actions/workflows/security-daily.yaml)
and select **Run workflow** on the default branch. Leave `release-tags` empty
for the [scheduled selection](SECURITY.md#daily-scans-and-retention), or
enter published tags separated by commas.

Review the summary for each tag. The `security-<tag>-<run>-<attempt>`
artifact contains the reports and SBOMs. The selection job also reports registry
tags in scheduled coverage that have no GitHub release. Check that summary
even when all selected scans pass.
Assign a maintainer to investigate missing evidence, scanner errors, or
unaccepted findings. Keep the published artifacts unchanged.
