# Per-client AWS isolation (draft)

This repository is public. Client data stays in AWS, not in git. Each future client gets a separate private bucket, KMS key, IAM role, SSH security group, and GPU launch template.

The CloudFormation template is a **draft** until the first client signs. Do not deploy it, create or change AWS resources, or launch instances from this document unless the owner explicitly approves that later step.

Template: [`deploy/aws/client/isolation.yaml`](../deploy/aws/client/isolation.yaml)

Dummy parameters: [`deploy/aws/client/example-params.json`](../deploy/aws/client/example-params.json)

Default region: `us-east-1`.

## What one stack defines

One stack is one client, identified by a neutral `ClientId` such as `example-client`. Real client names, bucket names, hosts, and key paths stay out of this repository.

| Resource | What the draft does |
| --- | --- |
| S3 bucket | Neutral name `vcfd-<ClientId>-<AccountId>` unless `BucketName` is set. All public access blocked. ACLs disabled (`BucketOwnerEnforced`). Versioning on. Default encryption with the client KMS key. TLS-only bucket policy. No lifecycle rule and no Deep Archive transition. Retained if the stack is deleted. |
| KMS key | Dedicated customer-managed key with rotation. Retained if the stack is deleted. Alias `alias/vcfd-client-<ClientId>`. |
| IAM role and instance profile | EC2 role limited to that bucket and key. It can list, read, and write objects. It cannot delete objects, delete the bucket, or schedule key deletion. |
| Security group | SSH (TCP 22) only, from required `SshCidr`. `0.0.0.0/0` is rejected. No HTTP, HTTPS, or MCP ports. |
| Launch template | `g4dn.xlarge`, parameterized clean AMI, per-client key pair, encrypted gp3 disk, IMDSv2 required, termination protection on. |
| Not created | No EC2 instance, no Elastic IP, no key pair, no CloudTrail change. |

The operator still uses the Mac AWS credentials for `upload_client_inputs` and the other client S3 tools. The instance role is for a later GPU host.

Outputs include `BucketName`, `ClientsConfigHint`, `SuggestedSshKey`, and `LaunchTemplateId` so `~/.vcfd/clients.json` can be filled after a later approved launch. `gpu_host` stays empty until that launch.

## IMDSv2 hop limit

IMDSv2 is required (`HttpTokens=required`). The hop limit is the tradeoff:

| Hop limit | Effect |
| --- | --- |
| 1 | Safer. A process on the host can reach instance metadata. A Docker container usually cannot, because the bridge adds a hop. The ephemeral `launch-gpu.sh` worker uses 1. |
| 2 | Workable for Docker. Containers can request the instance role. The long-lived `openfoam-gpu` host uses 2 for that reason. A compromised container could also request those credentials. |

The draft default is **2** (`MetadataHopLimit`). A client GPU host is expected to run Docker OpenFOAM the same way `openfoam-gpu` does, and those containers need the instance role to read and write the client bucket. IMDSv2 still requires a session token. Set `MetadataHopLimit=1` if the later host design keeps AWS credentials on the host only.

The launch template associates a public IP so the operator can SSH from `SshCidr`. That is reachability, not public exposure: the security group still admits only that CIDR on port 22. This stack does not allocate an Elastic IP.

## Offline validation

These commands read the template. They do not call AWS.

```bash
uv run python scripts/validate_client_isolation.py
uv run pytest -q tests/test_client_isolation.py
uv run pytest -q
uv run ruff check src tests
```

Optional, still offline, if `cfn-lint` is installed:

```bash
cfn-lint deploy/aws/client/isolation.yaml
```

`aws cloudformation validate-template` is **not** part of this draft workflow. It talks to AWS.

## Later deploy, only with owner approval

Do not run the commands in this section until the first client has signed and the owner has approved a deploy. Replace every dummy value. Keep the real parameter file outside the repository.

1. Create a per-client EC2 key pair. Store the `.pem` outside git, for example `~/.ssh/example-client-gpu.pem`.
2. Choose a clean x86_64 AMI. Do not use the voice AMI `ami-0e0b252141e2c2dbf`. Do not reuse the shared `openfoam-gpu` host or `vcfd-projects` bucket.
3. Set `SshCidr` to the operator address, typically a `/32`.
4. Create the stack in `us-east-1`:

```bash
aws cloudformation create-stack \
  --region us-east-1 \
  --stack-name vcfd-client-example-client \
  --template-body file://deploy/aws/client/isolation.yaml \
  --parameters file:///path/outside/the/repo/example-client.params.json \
  --capabilities CAPABILITY_NAMED_IAM
```

5. After `CREATE_COMPLETE`, copy the outputs into `~/.vcfd/clients.json`. Leave `gpu_host` unset until a later approved launch from the launch template.
6. Launching the `g4dn.xlarge`, attaching an Elastic IP, and opening SSH are separate owner-approved steps. This template does not do them.

Stack deletion retains the bucket and KMS key. Emptying or deleting those retained resources is a separate, confirmed action.

## CloudTrail S3 data events, later

The account already has:

- Multi-region trail `vcfd-management-trail`, management events only, logs in `vcfd-cloudtrail-102052607156`
- GuardDuty in `us-east-1`
- IAM Access Analyzer in `us-east-1`

This draft does not change the trail. After a client bucket exists, and only with owner approval, add S3 data events for **that** bucket. Keep the existing management-event selector. `put-event-selectors` replaces the whole selector list.

```bash
aws cloudtrail get-event-selectors \
  --region us-east-1 \
  --trail-name vcfd-management-trail
```

If the trail still uses basic event selectors, convert it to advanced selectors that keep management events, then add the client bucket. Example shape after the conversion, with a dummy bucket name:

```bash
aws cloudtrail put-event-selectors \
  --region us-east-1 \
  --trail-name vcfd-management-trail \
  --advanced-event-selectors '[
    {
      "Name": "Management events",
      "FieldSelectors": [
        { "Field": "eventCategory", "Equals": ["Management"] }
      ]
    },
    {
      "Name": "Client bucket data events",
      "FieldSelectors": [
        { "Field": "eventCategory", "Equals": ["Data"] },
        { "Field": "resources.type", "Equals": ["AWS::S3::Object"] },
        { "Field": "resources.ARN", "StartsWith": ["arn:aws:s3:::vcfd-example-client-ACCOUNTID/"] }
      ]
    }
  ]'
```

Use the real bucket name from the stack output, not the dummy value above. The trailing slash on the object ARN prefix is required. Do not log every bucket in the account. Data events incur CloudTrail charges.

GuardDuty and IAM Access Analyzer stay account-level. They do not replace the per-client bucket, key, role, and security group.
