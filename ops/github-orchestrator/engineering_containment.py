"""Inactive adapter for a segregated native fixture, not an engineering agent.

No Codex CLI, auth, provider, shell from issue text, or operational enablement.
The fixed worker tests only containment, deadline, identity and cleanup.
"""
import os
import re
import time
from pathlib import Path

import native_containment as n


class EngineeringFixtureRunner:
    def __init__(self, root, checkout, *, clock=time.time, backend=n):
        if backend is n and os.environ.get("ANDY554_SEGREGATED_FIXTURE") != "1":
            raise n.ContainmentError("segregated_fixture_not_authorized")
        self.root, self.checkout = Path(root).resolve(), Path(checkout).resolve()
        self.clock, self.backend = clock, backend
        if backend is n and (os.geteuid()!=0 or self.root.stat().st_uid!=0
                or self.root.stat().st_mode & 0o077 or any(c.isspace() for c in str(self.root))):
            raise n.ContainmentError("fixture_parent_not_private")

    def directory(self, fence):
        if not isinstance(fence,str) or not re.fullmatch("[0-9a-f]{32}",fence):
            raise n.ContainmentError("invalid_engineering_fence")
        return self.root / ("andy-eng-"+fence)

    def job(self, spec):
        e = spec["envelope"]
        if (set(e) != {"cpu","memory_bytes","pids","seconds","tools","workspace_only",
                       "network_denied","auth_read_denied","docker_denied"}
                or e["tools"] != ["synthetic"]
                or any(e[k] is not True for k in
                       ("workspace_only","network_denied","auth_read_denied","docker_denied"))
                or type(e["seconds"]) is not int or not 6 <= e["seconds"] <= 120):
            raise n.ContainmentError("only_fixed_fixture_allowed")
        job = {"mode":"engineering_fixture",**{k:e[k] for k in ("cpu","memory_bytes","pids")}}
        n.engineering_limits(job)
        return job

    def prepare(self,spec,fence):
        self.job(spec)
        self.directory(fence)
        if not self.checkout.is_dir():
            raise n.ContainmentError("checkout_missing")
        # No execution of repository code; only exact clean HEAD verification.
        prefix=["/usr/bin/git","-C",str(self.checkout)]
        for args,expected in ((["rev-parse","HEAD"],spec["sha"]),
                              (["status","--porcelain","--untracked-files=all"],"")):
            r=self.backend.command(prefix+args)
            if r.returncode or r.stdout.strip()!=expected:
                raise n.ContainmentError("checkout_drift")
        return dict(spec["envelope"])

    def start(self,spec,fence,lease,guard):
        self.prepare(spec,fence)
        guard()
        root=self.directory(fence)
        root.mkdir(mode=0o700,exist_ok=False)
        bound=self.backend.start(root,spec["envelope"]["seconds"],self.job(spec))
        guard()
        identity=self.backend.observe_binding(root,bound,self.backend.show(root))
        if not identity:
            raise n.ContainmentError("fixture_identity_unbound")
        identity={**identity,"fence":fence}
        self.renew(identity,fence,lease)
        return identity

    def inspect(self,identity,fence):
        if identity.get("fence")!=fence:
            return None
        current,presence=self.backend.inspect_observation(self.directory(fence),
                {k:v for k,v in identity.items() if k!="fence"})
        return {**current,"fence":fence} if presence=="present" and current else None

    def poll(self,identity,fence):
        # Fixture never produces a Codex turn or token receipt.
        if self.inspect(identity,fence)!=identity:
            raise n.ContainmentError("fixture_identity_lost")
        return None

    def renew(self,identity,fence,deadline):
        if self.inspect(identity,fence)!=identity:
            return False
        remaining=deadline-self.clock()
        if not 0 < remaining <= n.LEASE_SECONDS:
            return False
        root=self.directory(fence)
        bound=self.backend.load(root/"unit-bound.json")
        self.backend.renew(root,bound,max_seconds=remaining)
        return True

    def cleanup(self,identity,fence):
        if identity.get("fence")!=fence:
            return False
        root=self.directory(fence)
        bound=self.backend.load(root/"unit-bound.json")
        if (bound.get("invocation")!=identity.get("invocation")
                or bound.get("kernel")!=identity.get("kernel")
                or bound.get("intent",{}).get("boot")!=identity.get("boot")
                or bound.get("intent",{}).get("unit")!=identity.get("unit")):
            return False
        self.backend.reconcile(root)
        return self.backend.clean(root) and self.backend.load(root/"unit-clean.json").get("clean") is True

    def recover(self,fence):
        """Positive cleanup of a persisted, exact native start, never by absence."""
        root=self.directory(fence)
        bound=self.backend.load(root/"unit-bound.json")
        rec=self.backend.intent_for(root)
        if (bound.get("intent")!=rec or rec.get("attempt")!=root.name
                or rec.get("unit")!=n.unit_for(root) or rec.get("cgroup")!=n.cg_for(root)
                or not n.HEX.fullmatch(bound.get("invocation",""))
                or not isinstance(bound.get("kernel"),list) or len(bound["kernel"])!=2):
            raise n.ContainmentError("fixture_recovery_identity_unbound")
        self.backend.reconcile(root)
        receipt=self.backend.load(root/"unit-clean.json")
        if (not self.backend.clean(root) or receipt.get("clean") is not True
                or receipt.get("attempt")!=root.name or receipt.get("boot")!=rec["boot"]):
            raise n.ContainmentError("fixture_recovery_cleanup_unconfirmed")
        return {"fence":fence,"cleanup_confirmed":True,"unit":rec["unit"],
                "boot":rec["boot"],"invocation":bound["invocation"],"kernel":bound["kernel"]}
