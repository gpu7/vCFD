# Project sync

Copy approved public `cases/projects` and stamped public-demo `cases/workspace` runs to and from the bucket `vcfd-projects` in `us-east-1`. The remote prefixes are `projects/` and `workspace/`. Both upload and download are public-only and fail closed if the allow-list cannot be read. The scripts stay compatible with macOS bash 3.2. Client working files stay outside the repository and are not synced to this shared bucket.

`aws s3 sync` only transfers changes. These scripts do not pass `--delete`, so a second run does not remove files on either side. `.env`, key files, and `*.pem` are excluded. The scripts do not read `deploy/aws/out/latest.env`.

`VCFD_PROJECTS_BUCKET` and `AWS_REGION` override the bucket and region. Pass `--profile NAME` or set `AWS_PROFILE` when the credentials are not the default profile. `--dry-run` prints the commands and does not call AWS.

## Mac

Upload before you want the GPU host to see a project or a workspace:

```bash
./scripts/sync-projects-to-s3.sh --dry-run
./scripts/sync-projects-to-s3.sh
```

Download after the instance has published a workspace:

```bash
./scripts/sync-projects-from-s3.sh --dry-run
./scripts/sync-projects-from-s3.sh
```

## EC2

The long-lived GPU host is `ubuntu@44.206.48.112`. That Elastic IP is free only while the instance is running. Allocation, instance id, and how to re-associate it are in [aws.md](aws.md).

SSH in, then pull both prefixes into `~/vCFD`:

```bash
ssh -i ~/.ssh/openfoam-gpu.pem ubuntu@44.206.48.112
cd ~/vCFD
./scripts/sync-projects-ec2.sh
```

When this host should publish its workspace, run `./scripts/sync-projects-to-s3.sh` on the instance. The Mac then downloads with `./scripts/sync-projects-from-s3.sh`.
