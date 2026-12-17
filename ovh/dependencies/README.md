# OVHcloud dependencies

## IAM bootstrap

Check [OVHcloud permissions](../../docs/how-to-guides/cloud-iam-bootstrap.md#ovhcloud)
and sign in with `ovhcloud login` outside this repository. Set the project
ID, API region, and Object Storage region. With `backend=ovh`,
[configure, apply, and verify](../../docs/how-to-guides/cloud-iam-bootstrap.md#configure-and-apply) the controller.
Keep the controller credential file separate from `~/.ovh.conf`.

## Deployment

Set `CROSSPLANE_OVH_NAMESPACE` to the namespace for `ovh-provider-creds`
and [deploy the controller Secret](../../docs/how-to-guides/cloud-iam-bootstrap.md#deploy-controller-secrets).
Replace `<storage-namespace>` in [`03-providerConfigs.yaml`](03-providerConfigs.yaml)
with that namespace. Set the project ID, Object Storage region, and S3
endpoint in [`04-environmentConfigs.yaml`](04-environmentConfigs.yaml).
Use the same project and region as in bootstrap.

Follow the [installation order](../../docs/how-to-guides/installation.md#1-install-backend-dependencies).
Apply the ProviderConfigs in every namespace that contains an OVHcloud Storage.
