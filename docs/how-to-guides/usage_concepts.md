# Use Storage

## Create your first bucket

This example uses MinIO. Ask the platform operator to
[configure the backend](installation.md) for the `workspace` namespace.
You need permission to create a Storage and run an application that uses
its Secret. Check that `kubectl` points to that cluster.

| Name in the example | Where you use it |
| --- | --- |
| `team-wonderland` | The Kubernetes Storage you apply and inspect. |
| `alice` | The principal and the name of the Secret your application uses. |
| `wonderland` | The bucket name you pass to the S3 client. |

Choose a principal and bucket name that are free on your backend. Check that
the Secret name is also free in `workspace`. Save the manifest as `storage.yaml`
and use the same names in the commands below.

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

```bash
kubectl apply -f storage.yaml
```

### Verify provisioning

```bash
kubectl wait -n workspace storage/team-wonderland --for=condition=Ready --timeout=10m
kubectl wait -n workspace storage/team-wonderland --for=condition=Synced --timeout=2m
kubectl get secret alice -n workspace -o name
```

`Synced=True` means the last reconciliation succeeded. `Ready=True` means
the composed resources report ready. The last command should print
`secret/alice`. If a wait times out or the Secret is missing, check the
conditions and events before changing the manifest.

```bash
kubectl describe storage team-wonderland -n workspace
```

Crossplane waits for both access keys before it creates the Secret.
An operator can [check the underlying resources](installation.md#3-verify-the-installation)
to find a provider error.

### Connect an application

Add this fragment to the application container in your Pod or Deployment
in `workspace`. For a Deployment, the container is under
`spec.template.spec.containers`.

```yaml
envFrom:
  - secretRef:
      name: alice
```

When the Pod starts, the container gets `AWS_ACCESS_KEY_ID` and
`AWS_SECRET_ACCESS_KEY`.
Depending on the backend, it also gets `AWS_ENDPOINT_URL`, `AWS_REGION`,
and `AWS_S3_FORCE_PATH_STYLE`. Check how your S3 client reads these settings.
Some clients require you to enable path-style addressing in their own
configuration.

The supplied MinIO settings use `http://default-hl.minio:9000`, region
`us-east-1`, and path-style addressing. The host name uses cluster DNS.
Run this check inside a container with the Secret above and the AWS CLI
installed. Use the same endpoint, region, and addressing mode as your application.

```bash
aws --endpoint-url "$AWS_ENDPOINT_URL" --region "$AWS_REGION" \
  s3api list-objects-v2 --bucket wonderland --max-keys 1 --query KeyCount
```

An empty bucket returns `0`. If the client cannot reach MinIO, check whether
it can resolve the endpoint and reach its port. For `AccessDenied`, check
the bucket name, the principal your application uses, and any
[grant from the owner](permissions.md#request-and-grant-access).

## Select a backend

Set `spec.crossplane.compositionSelector.matchLabels.provider` to `minio`,
`aws`, `otc`, `ovh`, or `cloudferro`. The example uses `minio`. Set this
field whenever the cluster has more than one compatible Composition.

For AWS, include the [configured bucket prefix](cloud-iam-bootstrap.md#aws)
in every bucket name. The controller's IAM policy limits which buckets it
can manage.

Your operator can supply an [EnvironmentConfig](installation.md#environment-settings)
for a particular account or project. Set `spec.environmentName` to its name.
For CloudFerro, use the [project configuration](https://github.com/versioneer-tech/provider-storage/blob/main/cloudferro/dependencies/README.md)
for the project that should own the containers.

## Credentials

Always refer to the Secret named by `spec.principal`. Its name stays the same
when the keys change. If the backend needs a shorter user name, set
`spec.providerIdentity`. The application still uses `alice` in this example.

Keys do not rotate by default. To rotate weekly, add the following fields
to `spec` in `storage.yaml` and reapply the file. Keep the existing selector,
principal, and buckets.

```yaml
spec:
  credentialsRollover:
    interval: weekly
    maxToKeep: 2
```

This keeps keys for the current and preceding ISO week, measured in UTC.
Crossplane updates `alice` on reconciliation after the week changes.
The original static key falls outside that overlap. When you first enable
rotation, reload the application as soon as the new keys arrive.

A running container keeps the environment it received at startup. Restart
Pods that use `envFrom` before the previous keys expire. For clients that
read a mounted Secret, check that they reopen the files when the keys change.
Repeat the S3 check with the new keys. See the [available intervals](../reference-guides/api.md#storagespeccredentialsrollover)
and [how Crossplane publishes credentials](../architecture/credential-strategy.md).

## Lifecycle rules

To see which temporary files are at least 12 hours old, add `lifecycleRules`
to the existing `wonderland` entry in `storage.yaml` and reapply it. Keep
any other buckets in the list. Removing an entry requests bucket deletion.

```yaml
spec:
  buckets:
    - bucketName: wonderland
      lifecycleRules:
        - target: tmp/*
          mode: Notify
          minAge: 12h
```

`Notify` lists matching objects in the Job logs. Check the schedule and,
after the first run, find the Job whose name starts with `alice-lifecycle-`.
Replace the example Job name with the one from your cluster.

```bash
kubectl get cronjob alice-lifecycle -n workspace
kubectl get jobs -n workspace
kubectl logs -n workspace job/alice-lifecycle-29000000 --all-containers=true
```

Change `mode` to `Delete` only after checking the list. Each run then deletes
matching objects. A target of `"*"` covers the whole bucket. Rules in one
Job run concurrently, so avoid overlapping targets.

Choose one time condition per rule.

- `minAge` selects objects by age. Use seconds (`30s`), minutes (`15m`),
  hours (`2h`), days (`1d`), or weeks (`2w`).
- `at` sets a start time, such as `"2027-01-01T00:00:00Z"`. **Every run
  after that time processes all objects under the target**, including
  objects uploaded after the start time.

The operator controls the CronJob through `storage.lifecycle` in the
[EnvironmentConfig](installation.md#environment-settings).

| Setting | Default | Effect |
| --- | --- | --- |
| `schedule` | `17 2 * * *` | Start a Job daily at 02:17 in the CronJob controller's time zone. |
| `activeDeadlineSeconds` | `3600` | Stop a Job after this many seconds (1 through 86400). |
| `backoffLimit` | `2` | Limit retries after a failure (0 through 10). |

## Access requests and grants

Use `buckets: []` if you only need access to someone else's buckets. List
those buckets in `bucketAccessRequests`. The owner chooses the permission
in `bucketAccessGrants`. See [Permissions](permissions.md) for a complete
example with two principals.

## Examples

| Manifest | Behavior |
| --- | --- |
| [Joe](https://github.com/versioneer-tech/provider-storage/blob/main/examples/base/001-buckets.yaml) | One bucket, static credentials, and a ReadWrite grant to Jeff. |
| [Jeff](https://github.com/versioneer-tech/provider-storage/blob/main/examples/base/002-buckets.yaml) | Two buckets, a ReadOnly grant to Joe, weekly rotation, and lifecycle rules. |
| [Jane](https://github.com/versioneer-tech/provider-storage/blob/main/examples/base/003-buckets.yaml) | Access requests without owned buckets and five retained quarterly credential generations. |
| [John](https://github.com/versioneer-tech/provider-storage/blob/main/examples/base/004-buckets.yaml) | Daily rotation and a grant that differs from the access described in Jane's request. |

Use the matching backend overlay in
[`examples/overlays/`](https://github.com/versioneer-tech/provider-storage/tree/main/examples/overlays).
Use a different namespace for each backend when deploying several overlays.
The examples reuse Storage and principal names.
The CloudFerro overlay needs your project EnvironmentConfig names and omits
cross-project grants.

## Remove buckets or a Storage

Removing a bucket from `spec.buckets` requests deletion of that bucket.
Deleting the Storage requests deletion of **all buckets it owns**. Check
[deletion behavior](backend_differences.md#deletion-behavior) and copy out
any data you need before either change.

If you used a disposable bucket and no application needs `alice`, remove the
walkthrough resources with `kubectl delete -f storage.yaml`.
