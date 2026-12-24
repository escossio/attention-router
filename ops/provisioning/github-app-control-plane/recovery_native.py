"""Inactive wiring of the recovery core to existing publisher receipts.

No command entry point. Explicit owner authorization and the isolated real
App probe remain prerequisites; importing this code does not run anything.
"""
from ci_configuration import effective_preflight
from ci_job_lifecycle import Uncertain
from recovery_evidence import GithubRecovery, LedgerProof
from terminal_recovery import Recovery, digest, require
import distributed_postgres_check as pg
import distributed_shadow_checks as shadow


class NativeRecovery:
    def __init__(self, manager, session, pr_number, clock):
        self.manager = manager
        self.session = session
        github = GithubRecovery(session, pr_number)
        self.core = Recovery(manager, clock, github.authority, github.observe,
                             LedgerProof(manager), self._config)

    def _config(self, a):
        require(a.suite in {"python", "postgres"}, "RECOVERY_SUITE_UNSUPPORTED")
        require(self.manager.explicit_policy(), "RECOVERY_EXPLICIT_POLICY_REQUIRED")
        effective_preflight(self.manager, a.repository, a.suite)
        return True

    def _dispatch(self, a):
        """Exact native scheduler only, no worker override or local fallback."""
        self._config(a)
        require(a.suite in {"python", "postgres"}, "RECOVERY_SUITE_UNSUPPORTED")
        with self.manager.main_intent(a.repository, a.sha, a.suite):
            if a.suite == "postgres":
                response = pg.run_command([pg.CI_RUN, a.sha, "postgres"])
                summary = pg.extract_summary(response.stdout)
                ok = response.returncode == 0 and pg.verified_success(summary, a.sha, response.stdout)
                detail = pg.render_summary(summary, reprofiled=False)
            else:
                response = shadow.run_command([shadow.CI_RUN, "attention-router", a.sha, a.suite])
                summary = shadow.extract_summary(response.stdout)
                ok = response.returncode == 0 and bool(summary) and shadow.verified_shadow(
                    summary, "attention-router", a.sha, a.suite, response.stdout)
                detail = shadow.render_summary(summary, a.suite)
            # No raw stdout or environment in the persisted/public result.
            receipt = {"sha": a.sha, "suite": a.suite, "returncode": response.returncode,
                       "stdout_sha256": digest(response.stdout), "summary": summary,
                       "verified": bool(ok)}
            result = {"conclusion": "success" if ok else "failure",
                      "output": {"title": "Verified native recovery" if ok else "Recovery refused",
                                 "summary": detail}}
            return result, receipt

    def _verify(self, a, result, receipt):
        return (receipt.get("sha") == a.sha and receipt.get("suite") == a.suite
                and receipt.get("returncode") == 0 and receipt.get("verified") is True
                and result.get("conclusion") == "success")

    def _patch(self, a, result):
        """Single PATCH of the original ID, never POST, no implicit retry."""
        status, _ = self.session.transport(
            f"/repos/{a.repository}/check-runs/{a.check_id}", self.session.token,
            method="PATCH", body={"status": "completed", **result})
        if status != 200:
            raise Uncertain("RECOVERY_PATCH_UNRECONCILED")

    def reserve(self, a):
        self.core.reserve(a)

    def execute(self, a):
        self.core.execute(a, self._dispatch, self._verify)

    def publish(self, a):
        self.core.publish(a, self._patch)

    def reconcile(self, a):
        self.core.reconcile(a)
