# Permissions

The bucket owner sets access in `spec.bucketAccessGrants`. Each grant names
a bucket, a grantee principal, a permission, and a `grantedAt` timestamp.

| Permission | Allowed S3 operations |
| --- | --- |
| `ReadWrite` | List, read, write, and delete objects. |
| `ReadOnly` | List and read objects. |
| `WriteOnly` | List, write, and delete objects. |
| `None` | No access granted by this resource. |

`None` can remove an allow or create a deny, depending on the backend.
See [Backend differences](backend_differences.md#from-request-to-access).
Other cloud permissions can still provide access.

## Discoverable buckets

`spec.buckets[].discoverable` lets clients show a bucket to potential
requesters. It does not grant access or restrict grants. Peer lookup uses
the following label on the Storage resource.

```yaml
metadata:
  labels:
    storages.versioneer.at/discoverable: "true"
```

Label both Storages and put them in the same namespace. AWS, MinIO, and
OVHcloud look up the owner to check the bucket and its grant. OTC and
CloudFerro look up the grantee to find the user or project behind the
principal.

## Request and grant access

The MinIO example has two Storages in `workspace`. The `analyst` principal
requests access to `reports`. The owner, `reporter`, grants `ReadOnly`.
Use the requester's **principal** in `grantee`. The name `reports-reader`
identifies the Kubernetes resource.

Save both manifests in `reports.yaml`. Choose an unused bucket name, change
it in all three places, and set the request and grant timestamps.

```yaml
apiVersion: versioneer.at/v1
kind: Storage
metadata:
  name: reports-owner
  namespace: workspace
  labels:
    storages.versioneer.at/discoverable: "true"
spec:
  crossplane:
    compositionSelector:
      matchLabels:
        provider: minio
  principal: reporter
  buckets:
    - bucketName: reports
      discoverable: true
  bucketAccessGrants:
    - bucketName: reports
      grantee: analyst
      permission: ReadOnly
      grantedAt: "2026-01-01T12:05:00Z"
---
apiVersion: versioneer.at/v1
kind: Storage
metadata:
  name: reports-reader
  namespace: workspace
  labels:
    storages.versioneer.at/discoverable: "true"
spec:
  crossplane:
    compositionSelector:
      matchLabels:
        provider: minio
  principal: analyst
  buckets: []
  bucketAccessRequests:
    - bucketName: reports
      reason: Read reports for analysis
      requestedAt: "2026-01-01T12:00:00Z"
```

Apply both resources after [installation](installation.md).

```bash
kubectl apply -f reports.yaml
kubectl wait -n workspace --for=condition=Ready --timeout=10m -f reports.yaml
kubectl get secret reporter analyst -n workspace -o name
```

### Verify and withdraw access

Use two clients [configured with the application Secrets](usage_concepts.md#connect-an-application).
Upload a small test file with `reporter`. With `analyst`, list the bucket
and read that file. Try uploading a second file under an unused name.
MinIO should return `AccessDenied` for the upload. A connection error or
invalid access key leaves the permission check inconclusive.

To withdraw access, set the owner's `permission` to `None` and reapply
`reports.yaml`. Allow time for MinIO to update its policies. Repeat the
list and read operations with `analyst`. Both should now return `AccessDenied`.
Use `reporter` to remove the test files.

Other backends handle pending requests and revocation differently. Check
[how each backend applies grants](backend_differences.md#from-request-to-access)
before you rely on removing a request or a grant.
