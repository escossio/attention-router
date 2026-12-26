"""Inactive adapter for a segregated native fixture, not an engineering agent.

No Codex CLI, auth, provider, shell from issue text, or operational enablement.
The fixed worker tests only containment, deadline, identity and cleanup.
"""
import os
import re
import time
import hashlib
import json
import stat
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


class EngineeringCodexRunner(EngineeringFixtureRunner):
    """Explicit real Codex worker using the existing native jail and cgroup.

    Construction requires an explicit private prompt and dedicated pinned
    account tree. The supervisor still requires its normal signed approval,
    quota policy and check inventory before it can call this runner.
    """

    def __init__(self, root, checkout, dedicated, prompt_file, *, clock=time.time, backend=n):
        self.root, self.checkout = Path(root).resolve(), Path(checkout).resolve()
        self.dedicated, self.prompt_file = Path(dedicated).resolve(), Path(prompt_file)
        self.clock, self.backend = clock, backend
        if (backend is n and (os.geteuid() != 0 or self.root.stat().st_uid != 0
                or self.root.stat().st_mode & 0o077 or any(c.isspace() for c in str(self.root)))):
            raise n.ContainmentError("engineering_parent_not_private")

    def job(self, spec):
        e = spec["envelope"]
        if (set(e) != {"cpu","memory_bytes","pids","seconds","tools","workspace_only",
                       "network_denied","auth_read_denied","docker_denied","prompt_sha256",
                       "max_gross_tokens"}
                or e["tools"] != ["codex-app-server"]
                or any(e[k] is not True for k in
                       ("workspace_only","network_denied","auth_read_denied","docker_denied"))
                or type(e["seconds"]) is not int or not 6 <= e["seconds"] <= 120
                or type(e["max_gross_tokens"]) is not int or e["max_gross_tokens"] < 1
                or not isinstance(e["prompt_sha256"],str)
                or not re.fullmatch(r"[0-9a-f]{64}",e["prompt_sha256"])):
            raise n.ContainmentError("engineering_codex_envelope_invalid")
        job = {"mode":"native_engineering", **{k:e[k] for k in ("cpu","memory_bytes","pids")},
               "dedicated":str(self.dedicated),"context":{},
               "engineering":{"checkout":str(self.checkout),"sha":spec["sha"],
                              "model":spec["model"],"effort":spec["effort"],
                              "max_gross_tokens":e["max_gross_tokens"],
                              "prompt_sha256":e["prompt_sha256"]}}
        n.engineering_limits(job)
        return job

    def prepare(self, spec, fence):
        self.directory(fence)
        self.job(spec)
        if (not self.checkout.is_dir() or not self.dedicated.is_dir()
                or self.prompt_file.is_symlink() or not self.prompt_file.is_file()
                or (self.backend is n and self.prompt_file.stat().st_uid != 0)
                or self.prompt_file.stat().st_mode & 0o077):
            raise n.ContainmentError("engineering_private_input_invalid")
        if hashlib.sha256(self.prompt_file.read_bytes()).hexdigest() != spec["envelope"]["prompt_sha256"]:
            raise n.ContainmentError("engineering_prompt_drift")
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
        prompt=root/"prompt.txt"
        with prompt.open("xb") as output:
            output.write(self.prompt_file.read_bytes())
        prompt.chmod(0o600)
        bound=self.backend.start(root,spec["envelope"]["seconds"],self.job(spec))
        guard()
        identity=self.backend.observe_binding(root,bound,self.backend.show(root))
        if not identity:
            raise n.ContainmentError("engineering_identity_unbound")
        identity={**identity,"fence":fence}
        self.renew(identity,fence,lease)
        return identity

    def poll(self,identity,fence):
        if identity.get("fence") != fence:
            raise n.ContainmentError("engineering_fence_mismatch")
        root=self.directory(fence)
        if not self.backend.clean(root):
            return None
        if not (root/"unit-result.json").exists():
            raise n.ContainmentError("engineering_result_missing")
        result=self.backend.load(root/"unit-result.json")
        if (result.get("cleanup_confirmed") is not True
                or result.get("outcome") != "ok"
                or not all(isinstance(result.get(k),str) and result[k]
                           for k in ("session","thread","turn"))):
            raise n.ContainmentError("engineering_result_unconfirmed")
        return {"fence":fence,"identity":identity,**{k:result[k] for k in
                ("outcome","usage","session","thread","turn","thread_started",
                 "turn_started","turn_completed")}}

    def progress(self,identity,fence):
        """Read only bounded, durable metadata from the exact private attempt."""
        if identity.get("fence") != fence:
            raise n.ContainmentError("engineering_fence_mismatch")
        path=self.directory(fence)/"engineering-events.jsonl"
        if not path.exists():
            return None
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
        try:
            st=os.fstat(fd)
            if (not stat.S_ISREG(st.st_mode) or (self.backend is n and st.st_uid != 0)
                    or st.st_mode & 0o077
                    or st.st_nlink != 1 or st.st_size > 262144):
                raise n.ContainmentError("engineering_progress_file_invalid")
            data=os.read(fd,262145)
        finally:
            os.close(fd)
        if not data.endswith(b"\n"):
            return None
        session=thread=turn=usage=None
        progress=0
        for line in data.splitlines():
            row=json.loads(line)
            if not isinstance(row,dict) or row.get("kind") not in (
                    "thread_started","turn_bound","turn_started","progress","usage","turn_completed"):
                raise n.ContainmentError("engineering_progress_invalid")
            if session is None:
                session,thread=row.get("session"),row.get("thread")
            if row.get("session") != session or row.get("thread") != thread:
                raise n.ContainmentError("engineering_progress_identity")
            if row.get("kind") == "turn_bound":
                if turn is not None or not isinstance(row.get("turn"),str) or not row["turn"]:
                    raise n.ContainmentError("engineering_turn_conflict")
                turn=row["turn"]
            elif row.get("kind") != "thread_started" and row.get("turn") != turn:
                raise n.ContainmentError("engineering_turn_conflict")
            if row["kind"] == "progress":
                if type(row.get("count")) is not int or row["count"] != progress+1:
                    raise n.ContainmentError("engineering_progress_regression")
                progress=row["count"]
            elif row["kind"] == "usage":
                from engineering_codex import USAGE
                values=row.get("usage")
                if not isinstance(values,dict) or set(values) != set(USAGE.values()):
                    raise n.ContainmentError("engineering_usage_invalid")
                if (any(type(v) is not int or v < 0 for v in values.values())
                        or values["cached_input_tokens"] > values["input_tokens"]
                        or values["reasoning_output_tokens"] > values["output_tokens"]):
                    raise n.ContainmentError("engineering_usage_invalid")
                if usage and any(values[k] < usage[k] for k in values):
                    raise n.ContainmentError("engineering_usage_regression")
                usage=values
        return {"session":session,"thread":thread,"turn":turn,
                "progress_count":progress,"usage":usage} if turn else None
