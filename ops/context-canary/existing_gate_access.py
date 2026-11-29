"""Explicit, sealed DAC policy for the existing maintenance gate only.

No host group is created and no productive identity/capability is changed.
Operators join the sealed supplemental group in their own CLI process only.
"""

import grp
import json
import os
from pathlib import Path
import pwd
import re
import stat

GID_ENV = "ANDY_MAINTENANCE_GATE_GID"
UIDS_ENV = "ANDY_MAINTENANCE_GATE_ALLOWED_UIDS"
OWNER_ENV = "ANDY_MAINTENANCE_GATE_UID"
DIR_ENV = "ANDY_MAINTENANCE_GATE_DIR"


def require(value, reason):
    if not value:
        raise ValueError("EXISTING_GATE_" + reason)


def number(value, *, group=False):
    require(type(value) is int and (0 < value if group else 0 <= value)
            and value <= 2 ** 31 - 1, "NUMERIC_ID_REQUIRED")
    return value


def policy(package):
    owner = number(package["gate_uid"])
    group, allowed = package.get("gate_gid"), package.get("gate_allowed_uids")
    require((group is None) == (allowed is None), "INCOMPLETE_GROUP_POLICY")
    if group is None:
        return {"owner_uid": owner}
    number(group, group=True)
    require(isinstance(allowed, list) and 0 < len(allowed) <= 32
            and all(type(uid) is int and 0 <= uid <= 2 ** 31 - 1 for uid in allowed)
            and allowed == sorted(set(allowed)) and owner in allowed and 0 in allowed,
            "UID_ROSTER_INVALID")
    return {"owner_uid": owner, "group_gid": group, "allowed_uids": allowed}


def environment(package, *, directory=None):
    values = policy(package)
    result = {DIR_ENV: directory or package["gate_directory"], OWNER_ENV: str(values["owner_uid"])}
    if "group_gid" in values:
        result.update({GID_ENV: str(values["group_gid"]),
                       UIDS_ENV: ",".join(map(str, values["allowed_uids"]))})
    return result


def from_environment(env):
    require(OWNER_ENV in env and re.fullmatch(r"0|[1-9][0-9]*", env[OWNER_ENV]), "OWNER_INVALID")
    package = {"gate_uid": int(env[OWNER_ENV])}
    require((GID_ENV in env) == (UIDS_ENV in env), "INCOMPLETE_GROUP_POLICY")
    if GID_ENV in env:
        require(re.fullmatch(r"[1-9][0-9]*", env[GID_ENV])
                and re.fullmatch(r"(?:0|[1-9][0-9]*)(?:,(?:0|[1-9][0-9]*))*", env[UIDS_ENV]),
                "GROUP_POLICY_INVALID")
        package.update(gate_gid=int(env[GID_ENV]),
                       gate_allowed_uids=[int(uid) for uid in env[UIDS_ENV].split(",")])
    policy(package)
    return package


def groups(values):
    require(isinstance(values, (list, tuple)) and all(
        isinstance(v, (str, int)) and not isinstance(v, bool)
        and re.fullmatch(r"0|[1-9][0-9]*", str(v)) for v in values), "NUMERIC_GROUPS_REQUIRED")
    result = [int(value) for value in values]
    require(len(result) == len(set(result)) and all(v <= 2 ** 31 - 1 for v in result), "GROUPS_INVALID")
    return sorted(result)


def join_operator_group(package):
    """Join only in this root CLI process, after the caller validates its seal.

    Preserve effective/primary IDs, capabilities and all supplemental groups.
    Children inherit this group; no registry or productive process is changed.
    """
    settings = policy(package)
    if "group_gid" not in settings:
        return
    require(os.geteuid() == 0 and 0 in settings["allowed_uids"], "ROOT_OPERATOR_REQUIRED")
    current = os.getgroups()
    gid = settings["group_gid"]
    if gid not in current and gid != os.getegid():
        os.setgroups([*current, gid])
    require(gid in os.getgroups() or gid == os.getegid(), "OPERATOR_MEMBERSHIP_FAILED")


def validate_directory(path, settings):
    """Dedicated target validation; unrelated private mounts stay 0700/0600."""
    path = Path(path)
    info = path.lstat()
    require(path.is_absolute() and path == path.resolve() and stat.S_ISDIR(info.st_mode), "DIRECTORY_INVALID")
    group = settings.get("group_gid")
    require(info.st_uid == settings["owner_uid"]
            and stat.S_IMODE(info.st_mode) == (0o2770 if group is not None else 0o700)
            and (group is None or info.st_gid == group), "DIRECTORY_POLICY_CHANGED")
    return path


def validate_allocation(gid, command, *, proc=Path("/proc")):
    """Read-only pre-install proof: no preexisting registry/process/container use.

    Called before preparation and again before freezing any existing writer.
    Never allocate a GID from a guess or silently reuse an existing group.
    """
    number(gid, group=True)
    require(all(item.gr_gid != gid for item in grp.getgrall()), "GID_REGISTERED")
    require(all(item.pw_gid != gid for item in pwd.getpwall()), "GID_PRIMARY_USER")
    for path in proc.glob("[0-9]*/status"):
        try:
            lines = path.read_text().splitlines()
        except FileNotFoundError:
            continue  # A vanished process cannot retain a membership.
        for line in lines:
            if line.startswith(("Gid:", "Groups:")):
                require(gid not in {int(v) for v in line.split()[1:]}, "GID_PROCESS_IN_USE")
    ids = command(["docker", "ps", "-aq", "--no-trunc"]).decode().split()
    require(all(re.fullmatch(r"[0-9a-f]{64}", cid) for cid in ids), "CONTAINER_INVENTORY_INVALID")
    if ids:
        rows = json.loads(command(["docker", "inspect", *ids]))
        require(sorted(row["Id"] for row in rows) == sorted(ids), "CONTAINER_INVENTORY_CHANGED")
        for row in rows:
            require(gid not in groups(row["HostConfig"].get("GroupAdd") or []), "GID_CONTAINER_IN_USE")
            user = row["Config"].get("User") or "0"
            # Running named/image-default identities are covered by the host
            # process scan. Only an explicit numeric primary GID is metadata.
            if re.fullmatch(r"[^:]+:[0-9]+", user):
                require(int(user.split(":")[1]) != gid, "GID_CONTAINER_PRIMARY")
    return {"group_gid": gid, "status": "UNALLOCATED", "container_count": len(ids)}
