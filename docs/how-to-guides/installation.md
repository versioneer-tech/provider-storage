# Installation

This guide installs the MinIO backend and makes it available in the
`workspace` namespace. You need an existing MinIO server. Provider Storage
creates buckets, users, and policies on that server.

For AWS, OTC, OVHcloud, or CloudFerro, use the [backend guide](#1-install-backend-dependencies)
to prepare the cloud account and substitute the corresponding manifests
and package. If the providers, functions, and credentials are already in
place, start with [the configuration package](#2-install-the-configuration-package).

## Prerequisites

Use `kubectl` and Helm with the context for the platform cluster. You need
permission to install cluster-scoped resources, create namespaces, and
manage controller Secrets. Check the target before applying any manifests.

```bash
kubectl config current-context
```

### Get release files

Use a checkout of the release you intend to install, or download
`source.tar.gz` and `release-checksums.txt` from the
[matching release](https://github.com/versioneer-tech/provider-storage/releases).
In the download directory, verify the archive with GNU `sha256sum`.

```bash
sha256sum --ignore-missing --check release-checksums.txt
```

Continue only if the output includes `source.tar.gz: OK`. Extract the files
into a new directory and run the remaining commands from there.

```bash
mkdir provider-storage
tar -xzf source.tar.gz -C provider-storage
cd provider-storage
```

### Install Crossplane

If Crossplane is already installed, check the [dependency baseline](#dependency-baseline).
For a new installation, use Python 3 to download and verify the pinned chart.
The supplied values configure the Crossplane image and security settings.

```bash
python3 scripts/components.py --artifact crossplane-chart
helm install crossplane build/components/crossplane-chart.tgz \
  --namespace crossplane \
  --create-namespace \
  --values deploy/crossplane-values.yaml \
  --wait --timeout 10m
```

### Namespaces

Create the application namespace if it does not exist.

```bash
kubectl create namespace workspace
```

The Storage and the Secret its application uses both live in `workspace`.
The controller uses a separate credential to administer the backend.
For MinIO, the supplied ProviderConfig reads that credential from
`minio/default-env-configuration`. Keep controller Secrets out of application
containers.

## 1. Install backend dependencies

Prepare the credentials and edit the backend manifests before applying
them. For MinIO, create the [controller Secret](https://github.com/versioneer-tech/provider-storage/blob/main/minio/dependencies/README.md#deployment)
and set the server URL in both configuration files. For cloud backends,
[bootstrap the controller identity](cloud-iam-bootstrap.md) and
[deploy its Secrets](cloud-iam-bootstrap.md#deploy-controller-secrets).
AWS workload identity uses external trust.

| Backend guide | Settings to check |
| --- | --- |
| [MinIO](https://github.com/versioneer-tech/provider-storage/blob/main/minio/dependencies/README.md) | Server URL, Secret reference, and path-style addressing. |
| [AWS](https://github.com/versioneer-tech/provider-storage/blob/main/aws/dependencies/README.md) | Base identity, controller role ARN, and region. |
| [OTC](https://github.com/versioneer-tech/provider-storage/blob/main/otc/dependencies/README.md) | Project, OBS endpoint, and region. |
| [OVHcloud](https://github.com/versioneer-tech/provider-storage/blob/main/ovh/dependencies/README.md) | Project ID, Object Storage region, and S3 endpoint. |
| [CloudFerro](https://github.com/versioneer-tech/provider-storage/blob/main/cloudferro/dependencies/README.md) | ProviderConfig and Secret per project, endpoint, OpenStack region, and S3 signing region. |

Install the managed resource activation policies, runtime settings,
providers, functions, and RBAC. Use one owner for shared packages such as
`provider-kubernetes` and the functions. If you install several backends,
check the [shared dependencies](#dependency-baseline) first.

```bash
kubectl apply -f minio/dependencies/00-mrap.yaml
kubectl apply -f minio/dependencies/01-deploymentRuntimeConfigs.yaml
kubectl apply -f minio/dependencies/02-providers.yaml
kubectl apply -f minio/dependencies/functions.yaml
kubectl apply -f minio/dependencies/rbac.yaml
kubectl wait --for=condition=Healthy --timeout=10m -f minio/dependencies/02-providers.yaml
kubectl wait --for=condition=Healthy --timeout=10m -f minio/dependencies/functions.yaml
```

The providers register their own ProviderConfig types. Once the packages
are healthy, apply the ProviderConfigs and [environment settings](#environment-settings).

```bash
kubectl apply -n workspace -f minio/dependencies/03-providerConfigs.yaml
kubectl apply -f minio/dependencies/04-environmentConfigs.yaml
```

Repeat the ProviderConfig step for every Storage namespace. The file includes
the namespaced `provider-kubernetes` configuration. Cluster-scoped resources
in the same file are shared. EnvironmentConfigs apply across namespaces.
For CloudFerro, use the copies prepared for each project.

## 2. Install the configuration package

Install one Configuration package for each backend you need. Each package
contains its backend Composition and depends on
`ghcr.io/versioneer-tech/provider-storage/api` from the same release.
Crossplane installs that API package once. It owns the shared Storage XRD.
Only the selected backend Compositions are installed. Provider controllers,
functions, and credentials are installed separately in step 1. Use the same
release for all installed backend packages.

Keep the default dependency resolution on the Configuration resources so
Crossplane can install the API package.

For later upgrades of this package layout, update the existing API
Configuration to the target release, then update all backend Configurations.
Crossplane does not upgrade installed dependencies automatically by default.

Older backend packages own the XRD directly. Moving that ownership to the API
package needs a separate migration before upgrade. Do not delete the XRD or
its CRD: this can delete existing Storage resources. The ownership migration
is not provided here.

Choose the package that matches the installed dependencies.

| Backend | Name | Package |
| --- | --- | --- |
| MinIO | `storage-minio` | `ghcr.io/versioneer-tech/provider-storage/minio:<!version!>` |
| AWS | `storage-aws` | `ghcr.io/versioneer-tech/provider-storage/aws:<!version!>` |
| OTC | `storage-otc` | `ghcr.io/versioneer-tech/provider-storage/otc:<!version!>` |
| OVHcloud | `storage-ovh` | `ghcr.io/versioneer-tech/provider-storage/ovh:<!version!>` |
| CloudFerro | `storage-cloudferro` | `ghcr.io/versioneer-tech/provider-storage/cloudferro:<!version!>` |

Save this MinIO example as `configuration.yaml`. For another backend,
replace both the name and package from the table. Published guides include
the release tag. In a source checkout, set the package tag to the release
you selected.

```yaml
apiVersion: pkg.crossplane.io/v1
kind: Configuration
metadata:
  name: storage-minio
spec:
  package: ghcr.io/versioneer-tech/provider-storage/minio:<!version!>
```

Apply the Configuration and wait for Crossplane to register the Storage API.

```bash
kubectl apply -f configuration.yaml
kubectl wait --for=condition=Healthy --timeout=10m -f configuration.yaml
kubectl wait --for=create --timeout=2m crd/storages.versioneer.at
kubectl wait --for=condition=Established --timeout=2m crd/storages.versioneer.at
```

## 3. Verify the installation

Check that the backend and shared API packages show `INSTALLED=True` and
`HEALTHY=True` and that the backend Composition exists.

```bash
kubectl get configurations.pkg.crossplane.io
kubectl get compositions.apiextensions.crossplane.io storage-minio
```

Follow [Create your first bucket](usage_concepts.md#create-your-first-bucket)
to check provisioning, Secret publication, and S3 access. If several backends
are installed, [select the backend](usage_concepts.md#select-a-backend)
explicitly on each Storage.

If a package fails to install, describe the affected Configuration, Provider,
or Function and check its events. If the package is healthy but the bucket
is unavailable, list the resources Crossplane tracks for the Storage.

```bash
kubectl describe storage team-wonderland -n workspace
kubectl get storage team-wonderland -n workspace \
  -o jsonpath='{range .spec.crossplane.resourceRefs[*]}{.kind}{" "}{.name}{"\n"}{end}'
```

Check the provider's managed resources for both `Ready=True` and `Synced=True`.
For an `Object`, follow `spec.forProvider.manifest` to the underlying resource.
A ready Storage can still contain a resource with a reconciliation error.
Check the ProviderConfig's Secret reference and compare the project, region,
and endpoint with the account you configured.

## Platform settings

### Environment settings

The `function-environment-configs` function reads up to four configurations,
starting with the cluster default.

1. `default`.
2. The Composition name, for example `storage-minio` (`spec.crossplane.compositionRef.name`).
3. The optional `spec.environmentName`, for example `team-storage`.
4. The Storage's `metadata.name`, for example `team-wonderland`.

Later values override earlier values. Nested maps retain fields that later
configs do not set. Missing configs are skipped. Local renders without
`compositionRef` use the backend Composition name.

For names taken from a Storage field, the function matches labels. Set
`storages.versioneer.at/name` to the config's own name and keep that label
value unique. The EnvironmentConfig named `default` is read directly by
name and does not need this label.

This optional configuration selects a different MinIO ProviderConfig.

```yaml
apiVersion: apiextensions.crossplane.io/v1beta1
kind: EnvironmentConfig
metadata:
  name: team-storage
  labels:
    storages.versioneer.at/name: team-storage
data:
  storage:
    providerConfigName: team-minio
    responseTTL: 5m
```

Add the following field to the Storage's existing `spec`.

```yaml
spec:
  environmentName: team-storage
```

Apply the updated Storage XRD before setting `spec.environmentName`. Use a
lowercase DNS name with 1 through 63 characters. Config names used in labels
must also be valid label values. EnvironmentConfigs are cluster-scoped, so
Storages with the same name use the same config for the final layer across
namespaces.

`storage.providerConfigName` selects an existing backend ProviderConfig.
When unset or blank, AWS, MinIO, OTC, and OVHcloud use `provider-aws`,
`provider-minio`, `provider-otc`, and `provider-ovh`. CloudFerro requires an
explicit provider name. Its project manifests use
`spec.environmentName: storage-cloudferro-<project-id>`.

The example selects an existing ProviderConfig named `team-minio` and
allows Crossplane to cache Python function responses for five minutes.
`storage.responseTTL` defaults to `1m`. Use a positive whole number of
seconds, minutes, or hours, for example `30s`, `5m`, or `1h`.

### Resource scope and credentials

Crossplane composes consumer Secrets directly. Cluster-scoped cloud resources
need provider-kubernetes Object adapters because the Storage is namespaced.
See [Crossplane resource scope](https://docs.crossplane.io/latest/whats-new/).

The provider-kubernetes runtime redacts Secret data from Object status.
Keep the MinIO runtime's [logging configuration](https://github.com/versioneer-tech/provider-storage/blob/main/minio/dependencies/README.md#deployment)
to prevent credentials from appearing in provider logs. Review the
[deployment boundary](https://github.com/versioneer-tech/provider-storage/blob/main/SECURITY.md#deployment-boundary)
before granting access.

For cleanup scheduling and Job limits, see
[Lifecycle rules](usage_concepts.md#lifecycle-rules).

### Dependency baseline

Use the chart and image pins in
[`scripts/components.json`](https://github.com/versioneer-tech/provider-storage/blob/main/scripts/components.json)
and the versions and image digests in your
[backend dependency manifests](#1-install-backend-dependencies).

All Configuration packages require Crossplane 2.4.4 or later in the v2 series.
For an upgrade, update Crossplane first, then the shared providers, runtimes,
and functions. Check their health before updating the backend Configurations.

The Helm values disable default resource activation and configure Crossplane
and its RBAC manager to run as non-root users with read-only root filesystems.
The MinIO, Kubernetes, and function runtimes use the default seccomp profile,
drop Linux capabilities, and disable privilege escalation.
The Kubernetes provider enables watches, polls every five minutes, limits
reconciliation to 10 per second, sanitizes Secret data, and has a 1 GiB memory
limit. Keep each Provider's and Function's `runtimeConfigRef` when applying
these settings. Manage shared packages and runtime configs under one owner.

Each backend's `ManagedResourceActivationPolicy` lists the managed resource
types it uses. Selective activation requires a provider with `safe-start`
support. Older providers activate all their types.

AWS S3 and IAM use the explicitly installed AWS family provider. Keep all three
versions consistent. CloudFerro also installs the family for its AWS S3 provider.
The S3 and IAM manifests disable automatic dependency resolution because
Crossplane cannot match a digest-pinned family to their version constraints.
Apply the full provider manifest, including the family, and wait for every
provider to become healthy.

Each AWS controller has one replica. Updates use zero surge replicas to limit
extra memory use. Reconciliation can pause until the replacement passes its
HTTP readiness check.

### Replace a Storage

A new Storage can adopt existing composed resources after the old Storage
releases them. Before replacing a Storage, prevent its source manifests from
creating it again. Delete the old Storage with Kubernetes orphan propagation
(`--cascade=orphan`) to keep its composed resources. Wait until the old
Storage is gone and its controller references are removed.

Create the replacement in the same namespace. Keep the backend, provider
configuration, project, region, principal, provider identity, and bucket names
the same. The Composition can then adopt resources with the same kind and
name. Preserve their external-name annotations and provider ownership markers.
Consumer Secrets and credentials can be recreated if needed.

Do not use a failed deletion of a non-empty bucket as a handover method. Its
managed resource can remain in deletion, which prevents reuse. The pinned
MinIO provider also rejects an existing bucket when a new Bucket resource
lacks its ownership marker. Keep the existing Bucket resource and its Object
adapter. Recreating managed resources from cloud resources requires
[provider-specific import](https://docs.crossplane.io/latest/guides/import-existing-resources/).
