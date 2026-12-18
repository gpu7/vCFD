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
