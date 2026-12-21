"""Decide the TCP 22 change for the Mac's current public address.

The security-group updater calls this. It does not talk to AWS.
"""

from __future__ import annotations

SSH_PORT = 22
SSH_DESCRIPTION = "operator SSH"


def plan_ssh_update(permissions: list[dict], my_cidr: str) -> dict:
    """Return whether to authorize ``my_cidr`` and which older operator SSH rules to revoke.

    Only TCP 22 ``/32`` rules whose description is ``operator SSH`` are changed.
    Any other description, port, or prefix is left untouched. ``0.0.0.0/0`` is
    never an address this function will authorize.
    """
    if not _single_host(my_cidr):
        raise ValueError(f"Refuse SSH CIDR {my_cidr}. Use one public host as a /32.")

    others: list[str] = []
    present = False
    for cidr in _operator_ssh_cidrs(permissions):
        if cidr == my_cidr:
            present = True
        elif cidr not in others:
            others.append(cidr)

    return {
        "add": not present,
        "revoke": [{"port": SSH_PORT, "cidr": cidr} for cidr in others],
        "port": SSH_PORT,
        "description": SSH_DESCRIPTION,
    }


def _single_host(cidr: str) -> bool:
    if not isinstance(cidr, str) or not cidr.endswith("/32"):
        return False
    host = cidr[: -len("/32")]
    if host == "0.0.0.0":
        return False
    parts = host.split(".")
    if len(parts) != 4:
        return False
    for part in parts:
        if not part.isdigit() or part != str(int(part)):
            return False
        if int(part) > 255:
            return False
    return True


def _operator_ssh_cidrs(permissions: list[dict]) -> list[str]:
    found: list[str] = []
    for perm in permissions:
        if perm.get("IpProtocol") not in ("tcp", "6"):
            continue
        if perm.get("FromPort") != SSH_PORT or perm.get("ToPort") != SSH_PORT:
            continue
        for rng in perm.get("IpRanges") or []:
            cidr = rng.get("CidrIp")
            if not isinstance(cidr, str) or not cidr.endswith("/32"):
                continue
            if rng.get("Description") != SSH_DESCRIPTION:
                continue
            if cidr not in found:
                found.append(cidr)
    return found
