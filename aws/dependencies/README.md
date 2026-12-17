# AWS dependencies

## IAM bootstrap

Choose the [AWS authentication mode](../../docs/how-to-guides/cloud-iam-bootstrap.md#aws)
and account. For `assume-role`, set `CROSSPLANE_AWS_TRUST_PRINCIPAL_ARN` to
the trusted workload identity. With `backend=aws`,
[configure, apply, and verify](../../docs/how-to-guides/cloud-iam-bootstrap.md#configure-and-apply) the controller.
Record the runtime role ARN and bucket prefix.

## Deployment

Both authentication modes use the runtime role. In
[`03-providerConfigs.yaml`](03-providerConfigs.yaml), uncomment
`assumeRoleChain` and set the role ARN from `bootstrap-iam.sh aws apply`.

- For `assume-role`, replace the Secret credentials block with the source
  for the workload identity, such as `IRSA` or `PodIdentity`.
- For `static-user`, set `CROSSPLANE_AWS_NAMESPACE` to the Storage namespace
  and [deploy the controller Secret](../../docs/how-to-guides/cloud-iam-bootstrap.md#deploy-controller-secrets).
  Keep the Secret credentials block. Replace `<storage-namespace>` with that
  namespace and check the Secret name `aws-provider-creds` and key `credentials`.

Set the same AWS region in
[`04-environmentConfigs.yaml`](04-environmentConfigs.yaml) as in bootstrap.
Follow the [installation order](../../docs/how-to-guides/installation.md#1-install-backend-dependencies).
Apply the ProviderConfigs in every namespace that contains an AWS Storage.
Use the configured prefix for each bucket name.
