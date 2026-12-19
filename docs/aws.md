# AWS

## openfoam-gpu Elastic IP

The long-lived GPU host (`Name=openfoam-gpu`) uses a permanent Elastic IP. SSH does not follow a public address that changes when the instance stops and starts.

| Item | Value |
| --- | --- |
| Elastic IP | `44.206.48.112` |
| Allocation ID | `eipalloc-09c534153b7700146` |
| Instance | `i-0747d14f4bef95206` (Name `openfoam-gpu`) |

The address is free only while that instance is running. A small hourly charge applies while the instance is stopped.

Connect with the `openfoam-gpu` key:

```bash
ssh -i ~/.ssh/openfoam-gpu.pem ubuntu@44.206.48.112
```

`./ssh-gpu.sh` uses the same address.

If the instance is replaced, associate this allocation with the new instance. Do not allocate another address.

```bash
aws ec2 associate-address --instance-id NEW_ID --allocation-id eipalloc-09c534153b7700146
```

## Mac public IP

Run this from the Mac when the home address changes, before SSH. The Elastic IP above does not change. The script changes who may connect to it.

The default group is `openfoam-gpu` in `us-east-1`: `sg-0941ac19f0a0f1eea` (name `openfoam-gpu-20261218082702`). Those values live in `deploy/aws/openfoam-gpu.env`. `AWS_REGION`, `SG_ID`, and `SG_NAME` override the file. `SG_NAME` is used only when `SG_ID` is empty. The script does not read `deploy/aws/out/latest.env`.

It discovers the current public IPv4 (`MY_IP` overrides that), authorizes that `/32` on TCP 22 with the description `operator SSH`, and then revokes older TCP 22 `/32` rules with that same description. Rules with any other description stay in place. An address that already has an `operator SSH` rule is left as it is. The script does not open port 8000. It records the address in `~/.config/vcfd/last-sg-ip`.

```bash
./scripts/update-aws-sg-my-ip.sh --dry-run
./scripts/update-aws-sg-my-ip.sh
```

`./update-aws-sg-my-ip.sh` runs the same script.

## Project sync

`scripts/sync-projects-to-s3.sh` and `scripts/sync-projects-from-s3.sh` copy `cases/projects` and `cases/workspace` to and from `s3://vcfd-projects`. On the instance, `scripts/sync-projects-ec2.sh` pulls those prefixes. See [aws-sync.md](aws-sync.md).
