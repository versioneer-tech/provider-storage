# Provider Storage

A `Storage` describes the S3 buckets an application owns and the buckets
it needs to use. It lives in the application's Kubernetes namespace. The
buckets live on MinIO, AWS, Open Telekom Cloud (OTC), OVHcloud, or CloudFerro.

The platform operator configures each backend and the credentials Crossplane
uses to manage it. The application team chooses an available backend and a
principal. Crossplane creates a Secret named after that principal in the
Storage namespace. An application uses the Secret to connect directly to S3.

For example, `workspace/team-wonderland` can own the bucket `wonderland` and
publish credentials as `workspace/alice`. A second Storage can request access
to `wonderland` without creating any buckets of its own. The owner decides
which operations to allow.

| What you want to do | Start here |
| --- | --- |
| Set up a backend | [Installation](how-to-guides/installation.md) |
| Create or rotate controller credentials | [Cloud IAM bootstrap](how-to-guides/cloud-iam-bootstrap.md) |
| Choose a project, region, or provider configuration | [Environment settings](how-to-guides/installation.md#environment-settings) |
| Create a bucket and check S3 access | [Create your first bucket](how-to-guides/usage_concepts.md#create-your-first-bucket) |
| Connect an application and rotate its keys | [Use the Secret](how-to-guides/usage_concepts.md#connect-an-application) and [rotate credentials](how-to-guides/usage_concepts.md#credentials) |
| Share a bucket with another principal | [Permissions](how-to-guides/permissions.md) |
| List or delete old objects on a schedule | [Lifecycle rules](how-to-guides/usage_concepts.md#lifecycle-rules) |
| Check how a backend handles access and deletion | [Backend differences](how-to-guides/backend_differences.md) |
| Look up a Storage field | [API reference](reference-guides/api.md) |

Before giving teams access to the Storage API, review the
[deployment boundary](https://github.com/versioneer-tech/provider-storage/blob/main/SECURITY.md#deployment-boundary).
For work on Provider Storage itself, see [Local tests](how-to-guides/local_setup.md).
