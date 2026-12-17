# Integration tests

Use the dedicated Kind cluster `provider-storage-it` and the explicit
`kind-provider-storage-it` context. The tests do not use another cluster or
create a missing cluster.

Each backend uses two main Storage resources in the `provider-storage-it` namespace.

| Role | Storage | Principal | Owned buckets |
| --- | --- | --- | --- |
| Owner | `storage-<backend>-it` | `provider-storage-<backend>-it` | `<prefix>-it-a` through `<prefix>-it-d` |
| Requester | `storage-<backend>-it2` | `provider-storage-<backend>-it2` | `<second-prefix>-it2-a` |

The runner derives bucket names from the backend and account or project.

| Backend | Prefix | Second prefix |
| --- | --- | --- |
| MinIO | `minio-default` | Same |
| AWS | `aws-<account-id>` | Same |
| OTC | `otc-<domain-id>` | Same |
| OVHcloud | `ovh-<project-prefix>` | Same |
| CloudFerro | `cloudferro-<project-one-prefix>` | `cloudferro-<project-two-prefix>` |

Project prefixes are the first 12 characters of the project ID. AWS and OTC
can use their configured resource prefix instead of the default. Choose that
prefix before IAM bootstrap and use the same value for the tests.

## Access checks

The requester records requests for the owner's buckets `b`, `c`, and `d`.
The owner grants `ReadOnly` for `b`, sets `None` for `c`, and makes no decision
for `d`.

| Target | Owner | Requester |
| --- | --- | --- |
| Owner bucket `a` | Read, write, delete | No access |
| Owner bucket `b` | Read, write, delete | Read only |
| Owner bucket `c` | Read, write, delete | No access (denied) |
| Owner bucket `d` | Read, write, delete | No access (pending) |
| Requester's own bucket | No grant tested | Read, write, delete |

`verify.bash` waits for both Storage resources, their native managed resources,
and their consumer Secrets. Native resources must report `Ready=True` and
`Synced=True`. When a condition reports an observed generation, it must match
the current resource generation. Older providers can omit that field.
It checks Secret keys, object round trips in each owned bucket, and the access
matrix. Read-only access must reject write and delete. No access must reject
list, read, write, and delete.

Probes use Boto3 in a pinned Python image. A negative probe requires
`AccessDenied`, HTTP 403, and the requested operation. It ignores the optional
error message, which CloudFerro can leave empty. Network errors, invalid
credentials, missing objects, and failures from another operation fail the test.

The owner's grant sets the permission. The local manifest test checks that
the requests and grants match the operations in the verifier.

MinIO and CloudFerro test lifecycle deletion in bucket `a`. MinIO also
checks the following behavior.

- Grant revocation: change bucket `b` from `ReadOnly` to `None`, wait for policy
  deletion, check all four denials, then restore and check read-only access.
  The test attempts restoration even if a revocation check fails.
- Credential rollover: start without rollover, change the requester's generation,
  and check both new keys and the stable Secret UID. Restore the setting and
  repeat the owned-bucket round trip.
- Storage ownership and credential copies in Objects and current provider logs.
  Retained logs from older provider Pods are outside this check.
- Secret and User deletion for a separate Storage with no buckets.

## Prepare the cluster

Complete the [host setup](../../CONTRIBUTING.md#setup) and
[Docker unit checks](../../CONTRIBUTING.md#docker-unit-checks) before cluster tests.
Use the [Kind integration workflow](../../CONTRIBUTING.md#kind-integration-checks)
to install tools, prepare the cluster, and run MinIO.

The setup script starts stopped nodes or creates the cluster and its namespaces.
Get the operator's approval before creating a cluster. The script requires
a separate `KUBECONFIG` file.
Reuse this cluster during a validation cycle. Remove it only when the
operator directs you to do so.

Setup limits the node and new Pod network MTU to 1400 bytes to prevent TLS
handshake stalls on host networks with a smaller packet limit. Existing Pods
keep their MTU.

The provider runner installs Crossplane 2.4.4 with
[`deploy/crossplane-values.yaml`](../../deploy/crossplane-values.yaml).
It uses the backend dependency manifests for provider and function versions,
runtime security settings, watches, and Secret sanitization. This matches the
[installation baseline](../../docs/how-to-guides/installation.md#dependency-baseline).
Update the chart checksum, image pin, and runtime version together when
testing another Crossplane release.

## Run a backend

`run.bash` deploys providers, the Composition, and both Storages, then calls
`verify.bash`. Cloud backends need controller credentials before this step.
See [Cloud IAM bootstrap](../../docs/how-to-guides/cloud-iam-bootstrap.md)
for controller permissions and the backend dependency guides for setup.

For each cloud backend, [deploy the controller Secrets](../../docs/how-to-guides/cloud-iam-bootstrap.md#deploy-controller-secrets)
with `CROSSPLANE_<BACKEND>_NAMESPACE=provider-storage-it` and
`--context kind-provider-storage-it`. For example, use
`CROSSPLANE_AWS_NAMESPACE=provider-storage-it` for AWS. Check the context
and namespace before sending any credentials.

### MinIO

MinIO needs no cloud bootstrap.

```bash
uv run --locked bash tests/integration/run.bash minio
```

### AWS

Follow the [AWS dependency guide](../../aws/dependencies/README.md).
Use `static-user` mode for Kind. The controller user's key permits only
`sts:AssumeRole`. The runtime role manages storage resources. Replace
`<account-id>` with the 12-digit bootstrap account ID. The runner reads
`CROSSPLANE_AWS_REGION`. Set it to the region used for `AWS_REGION` at bootstrap.

```bash
export CROSSPLANE_AWS_ACCOUNT_ID='<account-id>'
export CROSSPLANE_AWS_REGION=eu-central-1
uv run --locked bash tests/integration/run.bash aws
```

The runner uses the account ID to construct the runtime role ARN
`arn:aws:iam::<account-id>:role/provider-storage/crossplane`.
For a custom role name or path, set `CROSSPLANE_AWS_RUNTIME_ROLE_ARN` to the
ARN from bootstrap.
Consumer users are `it` and `it2` under `/provider-storage/managed/`.

### OTC

Follow the [OTC dependency guide](../../otc/dependencies/README.md) with an
administrator login in a dedicated domain. Set the domain, regional project,
region, and target namespace before bootstrap.

After deploying the Secret, set the same domain ID and region used during
bootstrap. The runner reads `CROSSPLANE_OTC_ENDPOINT` for the OBS endpoint.
Use the value of `CROSSPLANE_OTC_OBS_ENDPOINT` from bootstrap, without a
trailing slash. The example uses the default region.

```bash
export CROSSPLANE_OTC_DOMAIN_ID='<domain-id>'
export CROSSPLANE_OTC_REGION=eu-nl
export CROSSPLANE_OTC_ENDPOINT=https://obs.eu-nl.otc.t-systems.com
uv run --locked bash tests/integration/run.bash otc
```

Consumer user names start with `provider-storage-managed-`.

### OVHcloud

Follow the [OVHcloud dependency guide](../../ovh/dependencies/README.md).
Set the exact project ID, API region, and target namespace before bootstrap.
The API region is separate from the Object Storage region.

Bootstrap expects an uppercase Object Storage region such as `DE` or `GRA`.
After deploying the Secret, use the corresponding lowercase value (`de` or
`gra`) for the runner. The region selects the endpoint. Bucket names use
the project ID prefix.

```bash
export CROSSPLANE_OVH_PROJECT_ID='<project-id>'
export CROSSPLANE_OVH_STORAGE_REGION=de
uv run --locked bash tests/integration/run.bash ovh
```

The Composition creates stable bucket-owner users and separate credential
users for `it` and `it2`.

### CloudFerro

Follow the [CloudFerro dependency guide](../../cloudferro/dependencies/README.md).
Create and activate the projects first. Limit the project-name pattern to
the projects under test. The bootstrap login needs permission to create the
controller user and assign its project role.

Review the project pattern with `bootstrap-iam.sh cloudferro show`, then run
`apply` and `verify`. Apply the rendered project Secrets. Select two different
bootstrapped projects. Replace both IDs with 32 lowercase hexadecimal digits.

```bash
export CROSSPLANE_CLOUDFERRO_PROJECT_ID='<project-one-id>'
export CROSSPLANE_CLOUDFERRO_IT2_PROJECT_ID='<project-two-id>'
uv run --locked bash tests/integration/run.bash cloudferro
```

`deploy-providers.bash cloudferro` creates an OpenStack ProviderConfig and
EnvironmentConfig for each project. Each Storage selects
`storage-cloudferro-<project-id>` through its `spec.environmentName` field.
This manual setup does not need Kyverno. The test checks owned-bucket access,
cross-project grants, lifecycle cleanup, EC2 credential creation, and
bucket-policy management through the AWS S3 provider.

## Run all backends

Prepare and verify all four cloud controller identities first. Use
`provider-storage-it` as the bootstrap target namespace and pipe
`render-secrets` into kubectl with `--context kind-provider-storage-it`.
Keep the account, project, region, prefix, and role settings in the shell that
starts the tests. The CloudFerro fixture uses WAW3-2 and the RegionOne S3
signing region.

After the full unit suite passes, run the backends in order.

```bash
uv run --locked bash -euo pipefail <<'BASH'
for backend in minio aws otc ovh cloudferro; do
  tests/integration/run.bash "$backend"
done
BASH
```

The loop stops at the first failure. Inspect that failure before restarting.

## Saved package consumer

CI installs the six saved packages before creating the MinIO test Storages.
For either local check below, use a dedicated Kind cluster with no existing
Storage XRD or backend Compositions. Follow the
[Kind setup](../../CONTRIBUTING.md#kind-integration-checks) through
`create-cluster.bash`. Keep the dedicated `KUBECONFIG` in the same shell.

### Run MinIO against a clean candidate

The runner pins both MinIO Storages to the CompositionRevision installed from
the candidate for the S3 and credential checks.

Start from a clean checkout. If you already have the checked candidate for
this commit in `build/candidate`, skip the preparation command. Otherwise
prepare it in a checkout where that directory does not yet exist.

```bash
uv run --locked python scripts/security.py prepare --version 0.0.0-rc.1 \
  --commit "$(git rev-parse HEAD)"
uv run --locked bash tests/integration/run.bash minio --candidate
```

The runner uses Crossplane's offline cache to install the packages. It checks
the API dependency declarations, active revisions, resource specifications,
and ownership before the MinIO [access checks](#access-checks). Registry
version resolution is disabled for unpublished digests.

### Check installation with local changes

Use the `run_dir` from [local candidate checks](../../CONTRIBUTING.md#local-candidate-checks).
Install Crossplane and the MinIO dependencies, then run the package installer
directly. The installer accepts a diagnostic candidate with `--allow-dirty`.

```bash
uv run --locked bash tests/integration/deploy-providers.bash minio --candidate
uv run --locked python tests/integration/install-candidate.py \
  --candidate "$run_dir/candidate" --allow-dirty \
  --kubeconfig "$KUBECONFIG" --context kind-provider-storage-it
```

This stops after package verification. Add `--backends minio` to the installer
command to check only the API and MinIO packages.
