# OTC dependencies

## IAM bootstrap

Review the [OTC domain permissions](../../docs/how-to-guides/cloud-iam-bootstrap.md#otc)
before signing in as the bootstrap administrator. Set the domain ID,
regional project ID, region, and OBS endpoint. With `backend=otc`,
[configure, apply, and verify](../../docs/how-to-guides/cloud-iam-bootstrap.md#configure-and-apply) the controller.

## Deployment

Set `CROSSPLANE_OTC_NAMESPACE` to the namespace for `otc-provider-creds`
and [deploy the controller Secret](../../docs/how-to-guides/cloud-iam-bootstrap.md#deploy-controller-secrets).
Replace `<storage-namespace>` in [`03-providerConfigs.yaml`](03-providerConfigs.yaml)
with that namespace. Set the same OBS endpoint and region in
[`04-environmentConfigs.yaml`](04-environmentConfigs.yaml) as in bootstrap.

Follow the [installation order](../../docs/how-to-guides/installation.md#1-install-backend-dependencies).
Apply the ProviderConfigs in every namespace that contains an OTC Storage.
See [controller rotation](../../docs/how-to-guides/cloud-iam-bootstrap.md#rotate-controller-credentials)
to replace the access key.
