# Cloud IAM bootstrap

Run `bootstrap-iam.sh` on a trusted host to prepare the controller identity
for [AWS](#aws), [OTC](#otc), [OVHcloud](#ovhcloud), or [CloudFerro](#cloudferro).
For MinIO, follow the [MinIO controller setup](https://github.com/versioneer-tech/provider-storage/blob/main/minio/dependencies/README.md).

The bootstrap administrator creates the controller and assigns permissions.
Crossplane uses that controller through a ProviderConfig to manage buckets
and users. Applications use their own [S3 credentials](usage_concepts.md#credentials).

Review the script and the permissions for your backend before you run
`apply`. Keep the administrator login on the bootstrap host. Deploy only
the controller credentials to the cluster.

## Install

Use Bash, `jq`, `curl`, and GNU utilities including `stat`, `mktemp`,
`realpath`, and `sha256sum`. You also need `kubectl` where you deploy Secrets.

| Backend | Additional tools for cloud operations |
| --- | --- |
| AWS | AWS CLI |
| OTC | OpenStack CLI and curl 7.87 or later for OBS verification |
| OVHcloud | Official `ovhcloud` CLI |
| CloudFerro | OpenStack CLI, `openssl`, `setsid`, and `timeout` |

These commands download the release script, check its checksum, and install
it under `~/.local/bin`. In a source preview, set `release` to the tag you
intend to deploy.

```bash
bash -euo pipefail <<'BASH'
release="<!version!>"
install_dir="$(mktemp -d)"
trap 'rm -rf "$install_dir"' EXIT
curl --fail --silent --show-error --location \
  "https://github.com/versioneer-tech/provider-storage/releases/download/$release/bootstrap-iam.sh" \
  --output "$install_dir/bootstrap-iam.sh"
curl --fail --silent --show-error --location \
  "https://github.com/versioneer-tech/provider-storage/releases/download/$release/release-checksums.txt" \
  --output "$install_dir/release-checksums.txt"
(cd "$install_dir" && sha256sum --check --ignore-missing release-checksums.txt)
mkdir -p "$HOME/.local/bin"
install -m 0755 "$install_dir/bootstrap-iam.sh" "$HOME/.local/bin/bootstrap-iam.sh"
BASH
export PATH="$HOME/.local/bin:$PATH"
bootstrap-iam.sh --help
```

Stop if either download or checksum verification fails. Record the version
with your deployment. The checksum verifies file content only.

## Configure and apply

Read the permissions and account requirements for your backend first. Choose
`aws`, `otc`, `ovh`, or `cloudferro` and keep the same shell for the steps
below. The example uses OVHcloud.

```bash
backend=ovh
bootstrap-iam.sh "$backend" configure
bootstrap-iam.sh "$backend" show
```

`configure` prompts for [settings](#settings) and saves them in a
[local file](#local-files). Neither command needs a cloud login. Check the
account or project, region, and identity names in the output of `show`.
Correct any mistakes with `configure` before you create the identity.

Sign in as the bootstrap administrator for that account. Run each command
only after the preceding one succeeds.

```bash
bootstrap-iam.sh "$backend" apply
bootstrap-iam.sh "$backend" verify
```

`apply` creates or updates the cloud resources and saves the controller
credentials locally. It reuses existing credentials. `verify` authenticates
as the controller and reports the target and each read-only check. AWS
`assume-role` needs its external credential source. The backend sections
below list exactly which operations `verify` exercises.

### Settings

You can supply prompt defaults or overrides before `configure` with these variables.

| Backend | Variables |
| --- | --- |
| AWS | `CROSSPLANE_AWS_ACCOUNT_ID`, `AWS_REGION`, `CROSSPLANE_AWS_AUTH_MODE`, `CROSSPLANE_AWS_TRUST_PRINCIPAL_ARN`, `CROSSPLANE_AWS_RESOURCE_PREFIX` |
| OTC | `CROSSPLANE_OTC_DOMAIN_ID`, `CROSSPLANE_OTC_PROJECT_ID`, `CROSSPLANE_OTC_REGION`, `CROSSPLANE_OTC_OBS_ENDPOINT`, `CROSSPLANE_OTC_RESOURCE_PREFIX` |
| OVHcloud | `CROSSPLANE_OVH_PROJECT_ID`, `CROSSPLANE_OVH_API_REGION`, `CROSSPLANE_OVH_STORAGE_REGION` |
| CloudFerro | `CROSSPLANE_CLOUDFERRO_DOMAIN_ID`, `CROSSPLANE_CLOUDFERRO_AUTH_URL`, `CROSSPLANE_CLOUDFERRO_REGION`, `CROSSPLANE_CLOUDFERRO_ADMIN_CLOUD`, `CROSSPLANE_CLOUDFERRO_PROJECT_PATTERN`, `CROSSPLANE_CLOUDFERRO_PROJECT_ROLE` |

To override AWS IAM names and paths, prefix `ROLE_NAME`, `ROLE_PATH`,
`POLICY_NAME`, `USER_NAME`, `USER_PATH`, `USER_POLICY_NAME`,
`MANAGED_USER_PATH`, or `MANAGED_POLICY_PATH` with `CROSSPLANE_AWS_`.
OTC supports
`CROSSPLANE_OTC_USER_NAME`, `CROSSPLANE_OTC_GROUP_NAME`, and
`CROSSPLANE_OTC_AUTH_URL`. CloudFerro supports
`CROSSPLANE_CLOUDFERRO_CONTROLLER_NAME`.

### Local files

Each backend uses `~/.config/provider-storage/<backend>-creds.json`.
Set `PROVIDER_STORAGE_CONFIG_DIR` to another absolute directory, or set
`CROSSPLANE_<BACKEND>_CREDENTIALS_FILE` for one installation. Keep these files
outside Git repositories. You must own the files and set mode `0600`.
The script creates directories with mode `0700`.

The JSON has a `config` section for installation settings and an `identity`
section for controller credentials. CloudFerro also saves a `projects` list.
Administrator passwords and tokens are not saved. Later cloud commands reuse
saved settings and reject conflicting variables before cloud access.
Namespace and credential-file overrides are not saved.
Identity metadata is not sent to providers. Secret rendering selects only
the fields used by that provider.

Run `configure` before the first `apply`. Once an identity exists, use a
separate file to change its account, project, or region. A CloudFerro pattern
change clears the saved project selection. Run `apply` to select matching
projects again. Earlier role grants and deployed Secrets remain. Remove them
separately when access must be revoked.

### Deploy controller Secrets

Skip this step for AWS `assume-role`. For the other modes, choose the
namespace in the ProviderConfig's Secret reference. The default is
`workspace`. Set the variable for your backend each time you deploy.

| Backend | Namespace variable | Controller Secret | Key |
| --- | --- | --- | --- |
| AWS `static-user` | `CROSSPLANE_AWS_NAMESPACE` | `aws-provider-creds` | `credentials` |
| OTC | `CROSSPLANE_OTC_NAMESPACE` | `otc-provider-creds` | `credentials` |
| OVHcloud | `CROSSPLANE_OVH_NAMESPACE` | `ovh-provider-creds` | `credentials` |
| CloudFerro | `CROSSPLANE_CLOUDFERRO_NAMESPACE` | `cloudferro-project-<project-id>` per project | `config` |

This example continues with `backend=ovh`. Replace `storage-cluster` with
your Kubernetes context and use the matching namespace variable from the
table. Pipe the manifest directly to `kubectl` to keep credentials out of
terminal output and logs.

```bash
set -o pipefail
export CROSSPLANE_OVH_NAMESPACE=workspace
bootstrap-iam.sh "$backend" render-secrets |
  kubectl --context storage-cluster apply --server-side -f -
```

`render-secrets` reads the local file without contacting the cloud or
Kubernetes. With `pipefail`, the pipeline fails if either command fails.
Check that `kubectl` reports the expected Secret names. Repeat for each
namespace that needs the credentials.

Match `spec.credentials.secretRef` in the ProviderConfig to the Secret
name, namespace, and key. For CloudFerro, create an OpenStack ProviderConfig
and Secret per project in each Storage namespace. See the
[project setup](https://github.com/versioneer-tech/provider-storage/blob/main/cloudferro/dependencies/README.md#deployment).
Return to [installation](installation.md#1-install-backend-dependencies)
to deploy the providers.

### Rotate controller credentials

Plan for an interruption. AWS `static-user` and OTC delete the previous
key after verifying the replacement. CloudFerro invalidates the old password
as soon as the password changes. The cluster still holds the old credentials
until you replace the Secrets.

For those three modes, use the same backend and local file as the original
installation. Check the target before you rotate.

```bash
bootstrap-iam.sh "$backend" show
bootstrap-iam.sh "$backend" apply --rotate-credentials
bootstrap-iam.sh "$backend" verify
```

After verification succeeds, [deploy the updated Secrets](#deploy-controller-secrets)
in each required namespace. Check that the providers can reconcile a Storage
with the replacement credentials.

If rotation fails, keep the local file and rerun `apply` to resume it. The
temporary `rotation` section supports recovery and blocks configuration
changes and Secret rendering until rotation succeeds. If Secret publication
fails, repeat the deployment with the saved credentials.

OVHcloud service-account rotation is manual. Rotate
AWS workload credentials through their external identity system.

## AWS

Choose a controller authentication mode during `configure`.

| Mode | Source |
| --- | --- |
| `assume-role` (default) | Existing same-account IAM role or user, such as a workload identity. Set its trusted principal ARN. |
| `static-user` | Dedicated IAM user and one access key saved in the local file. |

Both sources assume the controller runtime role. The bootstrap login must
manage that role, its trust and inline policies, and tags. Static mode also
needs permission to manage the dedicated user and access key.

The embedded runtime policy permits bucket operations under the configured
prefix and identity operations under the managed IAM paths. It includes
wider read and list actions needed by the provider and denies changes to
the controller credential user. Managed users and policies default to
`/provider-storage/managed/`. The controller user is outside that path.

Choose the bucket prefix before `apply`. The default is `aws-<account-id>`.
IAM permits bucket operations only under that prefix followed by a hyphen,
for example `aws-123456789012-wonderland`.

`verify` authenticates the credential source, assumes the configured role,
checks the resulting account and role, and lists S3 buckets. Set that role
in `assumeRoleChain` for both modes. See the
[AWS dependency guide](https://github.com/versioneer-tech/provider-storage/blob/main/aws/dependencies/README.md).

## OTC

Configure the domain ID, regional project ID, region, and OBS endpoint.
Use an OpenStack administrator login with `Security Administrator` in the
target domain. The script verifies domain scope before IAM operations.

`apply` creates one programmatic controller user, one group, and a permanent
AK/SK. The group receives `Security Administrator` at domain scope and
`OBS Administrator` for all existing and future projects. The regional
project ID selects the provider project, not the OBS permission scope.

Use a dedicated domain. OTC cannot restrict these system permissions to a
bucket prefix, and an agency cannot receive `Security Administrator`.
The default bucket prefix, `otc-<domain-id>`, is a naming rule only.
IAM changes can take 10 to 15 minutes to take effect.

`verify` signs an OBS bucket-list request with the saved controller AK/SK.
It needs curl 7.87 or later to sign the payload header. Earlier curl versions
can return HTTP 400 even with valid credentials. No OpenStack administrator
session is needed. The ProviderConfig
reads `otc-provider-creds`. See the
[OTC dependency guide](https://github.com/versioneer-tech/provider-storage/blob/main/otc/dependencies/README.md).

## OVHcloud

Install the official CLI and run `ovhcloud login` outside this repository.

The bootstrap login must read the target project, create an OAuth2 service
account, and create or update its IAM policy. `apply` limits that policy to
the exact project. It permits the Object Storage users, roles, policies,
S3 credentials, and regional storage operations used by the Composition.

The controller file is separate from the CLI login. Never use `~/.ovh.conf`
as its path. `verify` uses the saved service account to read the project and
list its users. The ProviderConfig reads `ovh-provider-creds`. See the
[OVHcloud dependency guide](https://github.com/versioneer-tech/provider-storage/blob/main/ovh/dependencies/README.md).

## CloudFerro

Create and activate billing projects in the
[CREODIAS portal](https://creodias.docs.cloudferro.com/en/latest/accountmanagement/Accounts-and-Projects-Management.html)
first. Bootstrap does not create projects or change wallets and billing.
Assign separate projects to teams that need isolated bucket access.

Configure the domain, Keystone v3 URL, OpenStack region, bootstrap profile,
and project-name pattern. Use `current` as the profile for an active
`v3token` login. Patterns must start with `^` and end with `$`. The default
is `^.+-[0-9]{4}$`. Limit the pattern to projects the controller must manage.

The bootstrap login must list projects, create a user in the target domain,
and grant the configured project role. The script verifies domain scope
before these operations. Re-scoping a token does not add permissions.

`apply` creates or reuses one shared controller user. It assigns the project
role, `member` by default, in each matching enabled project in the domain.
The controller needs no user- or role-administration permission. It manages
containers and its own EC2/S3 credentials within each project.

When another project becomes active, run `bootstrap-iam.sh cloudferro apply`
and `bootstrap-iam.sh cloudferro verify` again. Then
[deploy the project Secrets](#deploy-controller-secrets) with
`backend=cloudferro`. The script reuses the controller and password, adds
grants, and saves the selected project IDs. Earlier grants remain.

Each `cloudferro-project-<project-id>` Secret contains the controller identity
with one project scope. Create its OpenStack ProviderConfig and project
EnvironmentConfig before the Storage. Restrict who can select the environment
and read its controller Secret. A user with S3 access in a project can access
its containers. A bucket policy cannot isolate users within that project.

`verify` reads each saved project's name, domain, and enabled state with the
controller login. It rejects a project outside the configured name pattern
before testing container listing. Each project report shows its name and ID.
The [integration suite](https://github.com/versioneer-tech/provider-storage/blob/main/tests/integration/README.md)
also checks EC2 credential creation and S3 access. See the
[CloudFerro dependency guide](https://github.com/versioneer-tech/provider-storage/blob/main/cloudferro/dependencies/README.md).
