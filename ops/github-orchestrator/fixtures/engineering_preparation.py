"""#554 inert integration fixture. Never import from the operational CLI.

Synthetic reader only: no executable, credentials, host or network access.
Use canonical Budget and Controller through their injected test seams.
"""
import copy
import hashlib
import json


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


class FrozenReader:
    """Bind an independently provided synthetic contract to the same ledger policy."""
    def __init__(self, api, policy, read_fixture, clock):
        self.api, self.read_fixture, self.clock = api, read_fixture, clock
        self.policy = policy
        self.frozen = copy.deepcopy(policy)
        self.contract = copy.deepcopy(policy.get("quota_contract"))
        self.binding = api.contract_binding(self.contract)
        self.envelope = api.envelope_binding(self.frozen)
        self.version = fingerprint(self.frozen)

    def __call__(self):
        if (not self.binding or not self.envelope
                or self.api.envelope_binding(self.policy) != self.envelope
                or fingerprint(self.policy) != self.version):
            return None
        if self.api.contract_binding(self.contract) != self.binding:
            return None
        raw = self.read_fixture()
        return self.api.limits(raw, self.contract["account_id"], self.contract["bucket"],
                               self.clock(), 20, contract=self.contract)


def envelope_valid(envelope, effective):
    """Exact simulated execution envelope, not an operational authorization."""
    required = {"version", "attempt", "sha", "model", "effort", "tools", "cpu",
                "memory_bytes", "pids", "seconds", "workspace_only", "network_denied",
                "auth_read_denied", "docker_denied"}
    if not isinstance(envelope, dict) or set(envelope) != required:
        return False
    if not isinstance(effective, dict) or set(effective) != required:
        return False
    if any(type(envelope[k]) is not int or envelope[k] <= 0
           for k in ("version", "cpu", "memory_bytes", "pids", "seconds")):
        return False
    if any(envelope[k] is not True for k in
           ("workspace_only", "network_denied", "auth_read_denied", "docker_denied")):
        return False
    if not isinstance(envelope["tools"], list) or not envelope["tools"]:
        return False
    return fingerprint(envelope) == fingerprint(effective)


def conflicts(candidate, active, completed):
    """Conservative synthetic scheduling predicate; unknown dependencies deny."""
    if not isinstance(candidate.get("dependencies"), list):
        return True
    if not set(candidate["dependencies"]).issubset(completed):
        return True
    if not candidate.get("branch") or not candidate.get("resources"):
        return True
    return any(candidate["issue"] == row["issue"] or candidate["branch"] == row["branch"]
               or set(candidate["resources"]) & set(row["resources"]) for row in active)
