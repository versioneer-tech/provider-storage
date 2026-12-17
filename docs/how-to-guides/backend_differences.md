# Backend differences

On AWS, MinIO, and OVHcloud, inspect the requester's user policies to
troubleshoot a grant. On OTC and CloudFerro, inspect the owner's bucket policy.

## Where access rules live

| Backend | Bucket | Identity and credential | Access rule |
| --- | --- | --- | --- |
| MinIO | `Bucket` | `User` with generated credentials | The `User` lists the names of its `Policy` resources. |
| AWS | S3 `Bucket` | IAM `User` and `AccessKey` | IAM `Policy` resources linked to the user by `UserPolicyAttachment`. |
| OTC | OBS `Bucket` | IAM `UserV3` and `CredentialV3` | One OBS `BucketPolicy` per bucket, with user IDs in `Principal`. |
| OVHcloud | Regional S3 `ProjectStorage` | Project `User` and `S3Credentials` | One consolidated `S3Policy` document per user, linked by its observed numeric user ID. |
| CloudFerro | Project-scoped OpenStack `ContainerV1` | One shared Keystone controller user with one `EC2CredentialV3` per Storage generation | The project owns access. An AWS S3 `BucketPolicy` uses the CloudFerro endpoint to share with another project's `root` ARN. |

## Backend limits

Storage namespaces separate Kubernetes objects. The API does not enforce
which backend, environment, principal, or CloudFerro project a tenant can
select. Deployments need admission and RBAC rules for these choices.

OVHcloud uses a separate, stable project user as the bucket owner. Consumer
credential users can rotate without a change to the bucket owner ID.
Each credential user has one combined S3 policy.

OTC must observe grantee user IDs before it can build bucket policies.
It resolves each grantee through a discoverable peer Storage and observes
each of that peer's retained credential users. Policies include the observed
retained owner and grantee identities and omit expired generations.

CloudFerro grants access at project scope. **Every user with S3 access
in the project can access its containers.** Use separate projects for teams
that need isolation. Operators [configure each project](https://github.com/versioneer-tech/provider-storage/blob/main/cloudferro/dependencies/README.md#deployment)
before creating a Storage. `storage.projectId` identifies the project and
`storage.providerConfigName` selects its OpenStack ProviderConfig.

For a cross-project grant, the owner looks up the grantee's EnvironmentConfig
and uses the project ID in the grantee project's `root` ARN. The Composition
keeps the EC2 credential and AWS ProviderConfig until the bucket policy is
deleted. Restrict who can select each project.

## From request to access

The requester records a bucket in `bucketAccessRequests`. The owner sets
the [permission](permissions.md) in `bucketAccessGrants`. The table shows
which policies Crossplane requests while the request remains in place.

| Backend | Before a grant | With a grant | After `None` or grant removal |
| --- | --- | --- | --- |
| MinIO | The requester's users have no policy for this bucket. | Each retained user lists the owner's grant policy. | The users drop the policy and the owner removes it. |
| AWS | The requester has no policy attachment for this bucket. | Each retained IAM user gets an attachment to the owner's grant policy. | The attachments and grant policy disappear. |
| OTC | A request alone has no effect. | The owner's bucket policy allows the observed grantee IDs, even without a request. | The policy drops the allow statements. No explicit deny is added. |
| OVHcloud | The user's policy explicitly denies access. | The policy replaces the deny with the granted actions. | The explicit deny returns. |
| CloudFerro | A request alone has no effect. | The bucket policy allows the grantee project's `root` ARN. | The cross-project allow disappears. The last removal deletes the policy. Access within the owner's project stays the same. |

See [Discoverable buckets](permissions.md#discoverable-buckets) for the labels
used to find an owner or grantee.

Removing a request also differs by backend. MinIO removes the grant policy
name from the requester's users, and AWS removes the grant attachments. OTC and
CloudFerro use only the owner's grant to determine access. OVHcloud
removes the bucket-specific rule from the requester's user policy. OVHcloud
then falls back to ACLs when no policy rule matches. A user can still
have access after removing a request. See the [OVHcloud policy evaluation
rules](https://docs.ovhcloud.com/en/guides/storage-and-backup/object-storage/s3-identity-and-access-management).

Policy changes take time to reach S3. [Check both allowed and denied
operations](permissions.md#verify-and-withdraw-access) with the grantee's
credentials.

## Deletion behavior

All bucket resources use the default Crossplane management policy. Removing a
bucket from `spec.buckets`, or removing its `Storage` resource, requests bucket
deletion. Deletion behavior is provider-specific. A provider can reject the
request when it cannot empty the bucket or when its cloud identity lacks the
required delete permission.
