# GitHub-first documentary pilot candidate (#535)

Status: candidate, not approved or enabled. This is operational coordination
infrastructure, not Andy product behavior. It supports semantic work by separating
the decision to admit a task, execution of a bounded documentary request, and manual
audit acceptance. No authority changes to #428 or #522. No change to channel live
continuity or historical acceleration; no channel/personal data is accessed.

## Upstream comparison

Reference: [OpenAI Symphony, pinned revision](https://github.com/openai/symphony/tree/be10a1b79df723d6d7612b5651c8522704dafb2e), Apache-2.0. Architectural inspiration only; no copied source. Not a complete SPEC implementation.

| Upstream | Candidate | Adaptation and evidence |
|---|---|---|
| SPEC §§5–6, workflow.ex | private JSON + fixed scope | no issue-supplied workflow, hooks or templated commands; strict pilot validation |
| SPEC §§7–8, orchestrator.ex | single slot and fsynced receipt journal | no repeat of uncertain agent launch; restart tests; manual resolution of unknown claim |
| GitHub adapter/client | Project cursor pages + REST comments | six status options, issue state and owner decision; cursor tests above 100 |
| SPEC §9, workspace.ex | per-attempt document projection at SHA | bounded fixed paths, no full checkout, write-disabled worker mount |
| agent_runner.ex, app-server | bounded polling + typed documentary context/parser | real credential runner blocked pending a proven tool/auth boundary; synthetic runner tests |
| github/agent_tool.ex | controller-only comment/status methods | no generic agent REST tool; only selected issue and two transitions |
| reconciliation/retries | journal phases plus reread | no automatic agent retry, loss of write response reconciled by exact markers; machine-receipt tests |

Python stdlib, gh and Docker already used in the infrastructure; no new server,
database, background service, dashboard or monitoring collector. Private single-file
receipt journal is not a parallel issue tracker. GitHub remains authoritative; keep
journal permanently for consumed decision IDs, including as backup, never reset it
to retry. A distinct new owner decision is required. Manual sessions remain outside
the local flock; the preflight rereads and rejects assignments or any later
unrecognized comment. No cross-process/global atomic lock or exactly-once guarantee.

## Boundary and activation gate

Controller on AGT uses private existing GitHub CLI access, restricted to the repo,
Project and authorized issue. Future operation requires reviewing least-privilege
credential scopes (read repository contents/issues, read Project; write issue
comment and Project status only), without passing credentials to worker. Worker
image uses non-root UID 10001. The previous same-UID read/write auth home mount
has been removed entirely: a synthetic file was demonstrably readable and writable
by the process UID. Read-only workspace alone does not separate tools from tokens.
The built image ran Codex CLI 0.172.0 under UID 10001, network none, dropped
capabilities and read-only root; clean tmpfs home reported Not logged in (rc 1).
No administrative login copied; no API keys. The real ContainerRunner is
deliberately hard-blocked even if a config flag claims isolation is reviewed.
The documentary context/prompt and JSONL parser are testable independently; no
authenticated model invocation is wired until a safe boundary is demonstrated.

A future trusted local authentication session must use a dedicated non-root login,
with a verified broker or tool-disabled client boundary and no agent access to
auth material or lateral network, including token refresh and home lifecycle.
CLI 0.172.0 exposes feature flags shell_tool/unified_exec/plugins, but their
presence is not a proof that all tools/credential reads are excluded. A successful
authenticated tool-isolation test is required before enabling actual dispatch.
Do not bypass sandbox, institutional approvals or provider restrictions.

| Source | Destination | Initiator / protocol | Authority / zone |
|---|---|---|---|
| Controller | GitHub | controller HTTPS/443 | scoped local gh credential / management |
| Controller | Docker engine | controller local socket | trusted operator, worker has no socket |
| Worker | ChatGPT service | worker HTTPS/443 | locally authenticated subscription / reviewed restricted egress |
| Worker | document projection | controller-provided bounded data | exact approved SHA / isolated (future authenticated runner) |
| Controller | existing monitor | existing local monitoring, future review | sanitized exit/health status only; #530 unchanged |

No incoming worker connection. No L2 identity, dedicated routable L3 identity,
dedicated IP or static IP required. Existing approved isolated bridge egress only;
no host network, production VLAN or new allocation. The network must be reviewed
for provider-only egress and no lateral reach including host; Docker metadata alone
does not prove that. No network changes made by this candidate. The controller's
Docker access is privileged infrastructure access, not a capability given to the
model. Live worker mode is hard-blocked until reviewed code implements a verified
credential/tool boundary. Login under root is not enough.
[Auth](https://learn.chatgpt.com/docs/auth) and
[non-interactive mode](https://learn.chatgpt.com/docs/non-interactive-mode):
trusted local ChatGPT login only; no credential in public CI. No paid fallback.
Pilot observation window is at most 900s, one allowlisted pilot/one dispatch,
with per-task requested maximum 120s; no resume. No hard wall-clock guarantee
including API latency/recovery. In a no-network test a 25s client timeout
left the exact synthetic container alive; reconciled by inspecting identity and
removing that container, no other effects. This is a further live-run blocker,
not proof of safe real timeout. Tokens are not cost or franchise indicators.

## Offline and dry-run

```sh
python -m unittest discover -s tests -p test_github_orchestrator.py -v
python ops/github-orchestrator/controller.py --config ops/github-orchestrator/config.example.json --state /path/to/private-pilot-state
```

Default one poll read-only on GitHub, no model, no remote write. Optional
`--watch-dry-run` polls at 60 s by default; never install or start as daemon here.
No default pilot. For future isolated test only, audit must create a separate new
issue (not #534/#535), explicit owner comment with raw exact JSON:
version=1, decision=authorized, operation=documentary_read, issue number,
repo, SHA of main, dependencies=[], documents matching DOCS, expires_at (UTC),
max_seconds, objective="governance_obligations", synthetic_id matching the
ANDY-PILOTO-* pattern. Store comment ID and SHA256 of exact body in a 0600 private
allowlist under pilots keyed by issue number (repo, comment_id, body_sha256,
max_seconds, synthetic_id). The planned issue #538 is NOT authorized yet; the
new decision must use this exact contract. The typed context is issue, SHA,
authorization ID, fixed objective and synthetic ID; no arbitrary issue text.
Structured answer must echo all five fields and provide the three obligations
and state/authority distinction. Shape and identity are machine checked; semantic
accuracy remains for human audit. Historical #534 documented a successful
turn.completed; actual private stream not recovered here. A fresh no-network
unauthenticated CLI emitted real error events and timed out; parser rejects them.
Synthetic successful JSONL tests are explicitly not a live success.

`--pilot-window-seconds N` (1..900) waits for the allowlisted item to enter
queue and dispatches once at most, then exits. The state machine can be tested
with injected synthetic runner, including automatic detection after observation
begins. `--live-once` remains available but both real modes are hard-blocked
at worker preflight; no login or actual dispatch until the auth boundary is
corrected and the specific pilot separately authorized. A manual claim after
reservation is not an atomic conflict barrier.

Stop the bounded window via SIGINT/SIGTERM (poll sleeps are interruptible, in-flight API calls may take longer); a journal with an uncertain launch
is not retryable. On restart live mode checks for the exact named orphan and
stops it; if claim is proven and status is Em execução, send an explicitly
uncertain receipt for audit. A missing/ambiguous claim, remote drift, or competing
comment requires manual reconciliation. Keep existing logs and backup journal.
Only an exact own result comment can authorize completion of its status transition.
Revalidate after agent termination and before publishing a success and before
its status transition. If revoked or conflicting, retain private receipt and
return control to manual audit rather than asserting success or replaying.
If no result was proven, never claim successful completion. No status change to
Concluído. Disable by not invoking (no systemd entry, no persistent service).
Rollback removes only candidate worker image/work directories after preserving log
hashes and audit retention; never delete consumed receipt history.

Future authenticated worker logs must be private by parent dir 0700 and files
0600, with a hard or monitored size limit; no runtime log collector enabled now. Retention: operator reviews logs after each
run, preserves required evidence and deletes raw documentary session logs after
7 days unless audit hold applies; journal and hash retained. No automatic cleanup
or secret scanner for model output: do not publish raw output; only enumerated
receipt and usage fields leave the controller. Reuse existing #530 monitoring
after review; no parallel polling monitor or notification channel is configured.

## Acceptance evidence and gaps

Offline tests cover deterministic eligibility, pagination, authorization, one
slot, manual assignments, SHA drift, no automatic approval, loss of response at
claim/move/launch/return/move-return, timeout and simulated quota error, log
digest and token receipt, singleton. Mocked integrations do not prove real
GitHub/CLI/container behavior. Actual live login in the worker, provider egress,
revocation latency, limit behavior and a complete authorized pilot remain audit
gates. No production activation, real task dispatch or paid usage.

## Read-only MGMT v1 contract (#535 / #536)

Producer implemented, optional `--projection-dir /private/separate-directory`
in dry-run or candidate modes. Directory must already exist with permissions
0700 or 0750, private and separate from journal; operator provisions trusted
consumer group if needed. Atomic fsync + rename of state-v1.json (0640).
For #536 the shared synthetic fixture is
`ops/github-orchestrator/fixtures/state-v1.json`. Snapshot fields:

- schema_version, observed_at, valid_until UTC; consumer marks stale when wall
  time exceeds valid_until (twice configured poll interval). Unknown is null.
- mode: inactive/dry_run/isolated_pilot; health: idle/running/blocked/unknown;
  slot_limit=1; running_count is local runtime count, not Project status.
- last_poll {at,outcome}; queue {counts by Project status,pilots with issue
  number and status restricted to allowlist}; queue=null on unknown read.
- running {issue,sha,started_at,tokens} or null; pending_reconciliation_count
  excludes the active attempt; last_return {issue,sha,outcome,at,
  duration_seconds,tokens} or null. Live token counts are null until measured.

Consumer must use existing authenticated private MGMT read-only, never read
journal, logs, credentials or acquire dispatch authority. Only sanitized
IDs/SHAs/counts/timing/usage; no raw issues, authorizations, paths, session
identifiers, logs, prompts or model text. No new listener, database, control
endpoint, refresh POST, duplicate monitoring or deploy. Projection failure
does not change correctness of dispatch. No real authenticated runtime
snapshot or MGMT integration proven; #536 consumes fixture and validates
private read-only integration independently. Do not show stale values as live.
