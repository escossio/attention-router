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
| agent_runner.ex, app-server | fresh ephemeral codex exec | read-only, no resume, no agent-issued write operation; document-only pilot |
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
container has a dedicated non-root UID 10001, no Docker socket, no SSH/GitHub
credential, no API key, read-only docs, dropped capabilities, one CPU, 768 MiB,
128 PIDs. Only a separately authenticated, private Codex home is mounted; never
mount root home or copy existing root tokens. Use an image ID (sha256) verified
after building the candidate in an isolated environment. The Dockerfile is not
deployed by #535. Codex sandbox failure is a blocker, never use danger-full-access.

| Source | Destination | Initiator / protocol | Authority / zone |
|---|---|---|---|
| Controller | GitHub | controller HTTPS/443 | scoped local gh credential / management |
| Controller | Docker engine | controller local socket | trusted operator, worker has no socket |
| Worker | ChatGPT service | worker HTTPS/443 | locally authenticated subscription / reviewed restricted egress |
| Worker | document projection | worker read-only bind | exact approved SHA / isolated |
| Controller | existing monitor | existing local monitoring, future review | sanitized exit/health status only; #530 unchanged |

No incoming worker connection. No L2 identity, dedicated routable L3 identity,
dedicated IP or static IP required. Existing approved isolated bridge egress only;
no host network, production VLAN or new allocation. The network must be reviewed
for provider-only egress and no lateral reach including host; Docker metadata alone
does not prove that. No network changes made by this candidate. The controller's
Docker access is privileged infrastructure access, not a capability given to the
model. Live mode is blocked by default and requires private configuration and
separate manual acceptance of isolation. Login under root is not enough.
[Auth](https://learn.chatgpt.com/docs/auth) and
[non-interactive mode](https://learn.chatgpt.com/docs/non-interactive-mode):
trusted local ChatGPT login only; no credential in public CI. No paid fallback.
Time bounded to a configured maximum 120 s plus GitHub/cleanup latency; only one
fresh invocation, no resume; CLI turn count observed, no claimed hard token or
turn cap beyond available CLI support. Tokens are not cost or franchise indicators.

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
max_seconds. Store comment ID and SHA256 of exact body in a 0600 private allowlist
under pilots keyed by issue number (repo, comment_id, body_sha256, max_seconds).
Only `--live-once` permits one dispatch, subject to worker preflight, reviewed
network and actual authentication. Never use public CI for authentication. No
issue body/comment content is passed to the model. No issue is created by this
candidate. A manual claim after reservation is not an atomic conflict barrier.

Stop by interrupting the one-shot controller; a journal with an uncertain launch
is not retryable. On restart live mode checks for the exact named orphan and
stops it; if claim is proven and status is Em execução, send an explicitly
uncertain receipt for audit. A missing/ambiguous claim, remote drift, or competing
comment requires manual reconciliation. Keep existing logs and backup journal.
Only an exact own result comment can authorize completion of its status transition.
If no result was proven, never claim successful completion. No status change to
Concluído. Disable by not invoking (no systemd entry, no persistent service).
Rollback removes only candidate worker image/work directories after preserving log
hashes and audit retention; never delete consumed receipt history.

Logs private by parent dir 0700 and files 0600, bounded by monitoring an 8 MiB
limit (not a hard filesystem quota). Retention: operator reviews logs after each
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

## Proposed read-only MGMT integration (audit comment on #535)

Symphony SPEC §13.7 treats observability as optional and independent of dispatch.
For #536 propose a versioned read-only sanitized state projection, consumed by
the existing private MGMT backend (no public endpoint). Proposed fields:
schema_version=1, observed_at UTC, mode (inactive/dry_run/isolated_pilot),
health (idle/running/blocked/unknown), running_count (0 or 1), pending
reconciliation count, last poll outcome/time, last receipt outcome/time,
duration_seconds and observed token counts when available. Issue identifiers
and direct links only under existing authenticated owner access; otherwise
omit. Unknown/missing metrics are null, stale snapshot explicitly marked.
No raw messages, credential paths, logs, session IDs, auth evidence or Project
inventory. No refresh POST, control operation or dispatch from MGMT; the
consumer cannot write journal or induce polling. Projection not implemented
in this increment, and no new service is created: audit must agree format,
producer location, access boundary and stale/error semantics with #536 before
implementation. Monitoring failure does not affect the controller's decisions.
