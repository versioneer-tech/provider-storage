# MinIO dependencies

Start with a running MinIO server that the provider and your applications
can reach. These manifests only configure the Crossplane providers.

## Controller credential

MinIO does not use a cloud IAM bootstrap script. Create a dedicated controller
credential in MinIO and give it only the permissions needed to manage buckets,
users, and policies. Store the access key and secret key in separate local
files. Each file must contain only its credential value, without a trailing newline.

## Deployment

Create the namespace and the controller Secret referenced by
[`03-providerConfigs.yaml`](03-providerConfigs.yaml). Replace both paths with
your local file paths. Skip the first command if the namespace exists.

```bash
kubectl create namespace minio
kubectl create secret generic default-env-configuration \
  --namespace minio \
  --from-file=accesskey=/path/to/accesskey \
  --from-file=secretkey=/path/to/secretkey
```

The supplied endpoint is `http://default-hl.minio:9000`. Set `spec.minioURL`
in [`03-providerConfigs.yaml`](03-providerConfigs.yaml) for the controller
and `data.storage.endpoint` in [`04-environmentConfigs.yaml`](04-environmentConfigs.yaml)
for applications and lifecycle Jobs. Check the region and path-style setting.
If the Secret name or namespace changes, update `apiSecretRef` to match.

Apply [`03-providerConfigs.yaml`](03-providerConfigs.yaml) in every namespace
that contains a MinIO `Storage` resource. The MinIO controller Secret can stay
in the `minio` namespace because the ProviderConfig refers to it explicitly.
Apply the remaining manifests in the order given in the
[installation guide](../../docs/how-to-guides/installation.md#1-install-backend-dependencies).

Keep the `provider-minio` runtime configuration attached to the Provider.
The pinned provider logs credentials at Info level. The runtime uses
`--log-level=-1` to keep warnings and errors while it suppresses Info output.
Keep this setting until a provider without that defect is verified. Rotate
any credentials that appear in logs and review log retention.
