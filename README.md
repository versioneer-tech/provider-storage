# <img src="docs/imgs/logo.png" height="48" alt="Versioneer logo" /> Provider Storage

[![Tests](https://github.com/versioneer-tech/provider-storage/actions/workflows/pr.yaml/badge.svg?branch=main&event=push)](https://github.com/versioneer-tech/provider-storage/actions/workflows/pr.yaml)
[![Package version](https://img.shields.io/github/v/tag/versioneer-tech/provider-storage?include_prereleases&sort=semver&label=package)](https://github.com/versioneer-tech/provider-storage/pkgs/container/provider-storage%2Fapi)
[![License](https://img.shields.io/github/license/versioneer-tech/provider-storage)](LICENSE)

Provider Storage provisions S3 buckets and credentials on MinIO, AWS,
Open Telekom Cloud (OTC), OVHcloud, and CloudFerro. Platform operators install
and configure the backends. Application teams use a namespaced `Storage`
resource to request buckets, grant access, and set lifecycle rules. Crossplane
provisions the resources and publishes a Secret for the application.

> [!NOTE]
> The `main` branch uses `versioneer.at/v1`.
> The `legacy` branch maintains the latest `0.5.x` releases, the last series
> limited to `pkg.internal/v1beta1`.

## Documentation

Select your installed version on the [documentation site](https://provider-storage.versioneer.at/).
Platform operators start with [Installation](docs/how-to-guides/installation.md)
and, for cloud backends, [Cloud IAM bootstrap](docs/how-to-guides/cloud-iam-bootstrap.md).

<a id="get-started"></a>

### Create a bucket

On a platform with MinIO configured for the `workspace` namespace, this
Storage requests the bucket `wonderland`. Crossplane writes its S3 credentials
to the Secret `alice` in `workspace`. Choose an unused bucket name and principal.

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

Follow [Create your first bucket](docs/how-to-guides/usage_concepts.md#create-your-first-bucket)
to apply the manifest, connect an application, and check S3 access.
See [Permissions](docs/how-to-guides/permissions.md) to share a bucket and
[Backend differences](docs/how-to-guides/backend_differences.md) for access
and deletion limits.

The [backend examples](examples/overlays) include credential rotation and
lifecycle rules. See the [API reference](docs/reference-guides/api.md) for
all fields and [CHANGELOG.md](CHANGELOG.md) for release changes.

## Development

Edit the [Composition sources](composition/README.md) and regenerate all five
backend manifests.

<a id="setup"></a>
<a id="build"></a>
<a id="build-and-run"></a>
<a id="checks"></a>
<a id="host-checks"></a>
<a id="docker-unit-checks"></a>
<a id="kind-integration-checks"></a>
<a id="maintain-dependencies"></a>
<a id="release-and-contribution"></a>

See [CONTRIBUTING.md](CONTRIBUTING.md#development) for setup, checks, and releases.

## Security

See [SECURITY.md](SECURITY.md) for private reporting, supported releases,
[scan policy](SECURITY.md#scan-policy), and deployment limits.

## License

Apache License 2.0. See [LICENSE](LICENSE).
