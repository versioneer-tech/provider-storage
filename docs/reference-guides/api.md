<!-- Generated from xrd.yaml with scripts/build-api-docs.py. -->
<!-- markdownlint-disable MD022 MD025 MD033 -->

# API Reference

Packages:

- [versioneer.at/v1](#versioneeratv1)

# versioneer.at/v1

Resource Types:

- [Storage](#storage)

## Storage
<sup><sup>[↩ Parent](#versioneeratv1)</sup></sup>

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
      <td><b>apiVersion</b></td>
      <td>string</td>
      <td>versioneer.at/v1</td>
      <td>true</td>
      </tr>
      <tr>
      <td><b>kind</b></td>
      <td>string</td>
      <td>Storage</td>
      <td>true</td>
      </tr>
      <tr>
      <td><b><a href="https://kubernetes.io/docs/reference/kubernetes-api/definitions/object-meta-v1-meta/">metadata</a></b></td>
      <td>object</td>
      <td>Refer to the Kubernetes API documentation for the fields of the `metadata` field.</td>
      <td>true</td>
      </tr><tr>
        <td><b><a href="#storagespec">spec</a></b></td>
        <td>object</td>
        <td>
          Buckets, access requests, grants, and credential rotation for one storage principal.
<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b><a href="#storagestatus">status</a></b></td>
        <td>object</td>
        <td>
          Reconciliation results and controller conditions.
<br/>
        </td>
        <td>false</td>
      </tr></tbody>
</table>

### Storage.spec
<sup><sup>[↩ Parent](#storage)</sup></sup>

Buckets, access requests, grants, and credential rotation for one storage principal.

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b><a href="#storagespecbucketsindex">buckets</a></b></td>
        <td>[]object</td>
        <td>
          Buckets to create, keyed by bucketName. An empty list allows access requests without owned buckets.
<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>principal</b></td>
        <td>string</td>
        <td>
          Logical user or service principal. Also names the consumer Secret in the Storage namespace.
<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b><a href="#storagespecbucketaccessgrantsindex">bucketAccessGrants</a></b></td>
        <td>[]object</td>
        <td>
          Bucket permissions for other principals, keyed by bucketName and grantee.
<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b><a href="#storagespecbucketaccessrequestsindex">bucketAccessRequests</a></b></td>
        <td>[]object</td>
        <td>
          Requests for other principals' buckets, keyed by bucketName. The bucket owner sets the permission in a matching grant.
<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b><a href="#storagespeccredentialsrollover">credentialsRollover</a></b></td>
        <td>object</td>
        <td>
          Automatic rotation of the principal's access credentials.
<br/>
          <br/>
            <i>Validations</i>:<li>self.interval != 'none' || self.maxToKeep == 1: maxToKeep must be 1 when interval is none</li>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b>environmentName</b></td>
        <td>string</td>
        <td>
          Optional EnvironmentConfig name. Overrides composition settings. A config with this Storage's name takes precedence.
<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b>providerIdentity</b></td>
        <td>string</td>
        <td>
          Optional short name for the provider-native user. Defaults to principal. The backend adds its path or managed-resource prefix.
<br/>
        </td>
        <td>false</td>
      </tr></tbody>
</table>

### Storage.spec.buckets[index]
<sup><sup>[↩ Parent](#storagespec)</sup></sup>

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>bucketName</b></td>
        <td>string</td>
        <td>
          Name of the bucket to create.
<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>discoverable</b></td>
        <td>boolean</td>
        <td>
          Advertise the bucket to other principals. Does not grant access.
<br/>
          <br/>
            <i>Default</i>: false<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b><a href="#storagespecbucketsindexlifecyclerulesindex">lifecycleRules</a></b></td>
        <td>[]object</td>
        <td>
          Object notification or deletion rules, keyed by target. Each rule uses either an object age or a fixed start time.
<br/>
        </td>
        <td>false</td>
      </tr></tbody>
</table>

### Storage.spec.buckets[index].lifecycleRules[index]
<sup><sup>[↩ Parent](#storagespecbucketsindex)</sup></sup>

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>mode</b></td>
        <td>enum</td>
        <td>
          Notify lists matching objects in job logs. Delete removes them. Both use the rule's time condition.
<br/>
          <br/>
            <i>Enum</i>: Notify, Delete<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>target</b></td>
        <td>string</td>
        <td>
          Target path inside the bucket. Use * for the whole bucket, or a prefix ending in * such as tmp/*.
<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>at</b></td>
        <td>string</td>
        <td>
          UTC timestamp after which each job processes all matching objects, regardless of age.
<br/>
          <br/>
            <i>Format</i>: date-time<br/>
        </td>
        <td>false</td>
      </tr><tr>
        <td><b>minAge</b></td>
        <td>string</td>
        <td>
          Minimum object age, such as 30s, 15m, 2h, 1d, or 2w. Units are seconds, minutes, hours, days, and weeks.
<br/>
        </td>
        <td>false</td>
      </tr></tbody>
</table>

### Storage.spec.bucketAccessGrants[index]
<sup><sup>[↩ Parent](#storagespec)</sup></sup>

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>bucketName</b></td>
        <td>string</td>
        <td>
          Name of the bucket to share.
<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>grantedAt</b></td>
        <td>string</td>
        <td>
          Caller-supplied RFC3339 timestamp for the grant or denial.
<br/>
          <br/>
            <i>Format</i>: date-time<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>grantee</b></td>
        <td>string</td>
        <td>
          Principal receiving the grant.
<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>permission</b></td>
        <td>enum</td>
        <td>
          Permission for the grantee. None adds no allow; an explicit deny depends on the backend. Other permissions can still apply.
<br/>
          <br/>
            <i>Enum</i>: ReadWrite, ReadOnly, WriteOnly, None<br/>
        </td>
        <td>true</td>
      </tr></tbody>
</table>

### Storage.spec.bucketAccessRequests[index]
<sup><sup>[↩ Parent](#storagespec)</sup></sup>

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>bucketName</b></td>
        <td>string</td>
        <td>
          Name of the requested bucket.
<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>requestedAt</b></td>
        <td>string</td>
        <td>
          Caller-supplied RFC3339 timestamp for the request.
<br/>
          <br/>
            <i>Format</i>: date-time<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>reason</b></td>
        <td>string</td>
        <td>
          Optional request reason. Does not set the permission.
<br/>
        </td>
        <td>false</td>
      </tr></tbody>
</table>

### Storage.spec.credentialsRollover
<sup><sup>[↩ Parent](#storagespec)</sup></sup>

Automatic rotation of the principal's access credentials.

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody><tr>
        <td><b>interval</b></td>
        <td>enum</td>
        <td>
          Rotation period. The value none disables automatic rotation.
<br/>
          <br/>
            <i>Enum</i>: daily, weekly, monthly, quarterly, yearly, none<br/>
            <i>Default</i>: none<br/>
        </td>
        <td>true</td>
      </tr><tr>
        <td><b>maxToKeep</b></td>
        <td>integer</td>
        <td>
          Maximum number of active credential generations, including the current generation. Must be 1 when interval is none.
<br/>
          <br/>
            <i>Default</i>: 1<br/>
            <i>Minimum</i>: 1<br/>
            <i>Maximum</i>: 10<br/>
        </td>
        <td>true</td>
      </tr></tbody>
</table>

### Storage.status
<sup><sup>[↩ Parent](#storage)</sup></sup>

Reconciliation results and controller conditions.

<table>
    <thead>
        <tr>
            <th>Name</th>
            <th>Type</th>
            <th>Description</th>
            <th>Required</th>
        </tr>
    </thead>
    <tbody></tbody>
</table>
