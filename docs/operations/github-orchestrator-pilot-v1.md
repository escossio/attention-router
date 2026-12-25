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

### Fourth focal investigation: native Linux boundary (not activation)

Evidence: [#535](https://github.com/escossio/attention-router/issues/535),
audit decision [7942672221](https://github.com/escossio/attention-router/issues/535#issuecomment-7942672221).
The Debian 13 amd64 Bubblewrap 0.12.0 package was downloaded and matched the
APT metadata SHA-256
`70aca4fa8daeacb677ec00e8063eb586f08ae3d94b1f11e684370b5524c43431`;
only extracted in disposable storage, not installed. The complete Linux
vendor distribution was extracted from the previously verified candidate
image; Codex 0.172.0 executable SHA-256
`ad83b94c093f0cdd8176a6bc8005a461bdf23a759863e157d40f562b8a9d664d`.
Use the extracted Bubblewrap on PATH, an isolated non-root home outside the
system temporary directory used by Codex, an empty environment and a
disposable PID/network namespace. Do not modify host namespace or sandbox
policy. This CLI's help shows `codex sandbox -P documentary -- COMMAND`;
`sandbox linux COMMAND` would incorrectly treat linux as the command.

The named profile gave read access only to the fixture workspace, required
CLI distribution/Bubblewrap and minimal system paths; exact deny for the
synthetic credential tree and /proc, network disabled. Positive controls
read the allowed fixture and executed true. The outside-sandbox controls
could read synthetic credential/lateral files, the synthetic sibling's
environment and connect to private TCP/Unix fixtures. Inside the sandbox:
existing credential and a file created after sandbox entry, lateral reads,
sibling process environment, credential/workspace writes, TCP and Unix
socket calls were denied. /proc/self/environ remained readable, but contained
only the sanitized environment, not the sibling sentinel. This is a process
isolation result, not a claim that /proc is wholly inaccessible. Egress to
the actual provider and absence of host lateral reach for the trusted
client remain unproven.

For runtime tool visibility, a documented custom Responses provider pointed
only to a mock HTTP server on loopback in the disposable network namespace.
The server collected only tool names and returned HTTP 400; it never made
an external request. With shell, MCP, plugins and web disabled, the initial
request still exposed user input, image viewing, multi-agent and goal tools.
Disabling the additional recognized multi-agent, goals, view_image,
image_generation, sleep, code-mode host and permission/elicitation features
reduced the actual schema to `request_user_input`, despite
`default_mode_request_user_input=false`. The app-server via stdio
initialize/thread/start/turn/start against the same mock exposed that
same remaining tool. No real inference, credentials or login were used.
Do not claim an empty tool surface or perform device login while this
criterion and provider-only network placement remain unresolved. Prefer
an officially supported way to disable the remaining tool or an explicitly
reviewed fail-closed noninteractive client contract; no custom broker or
private API is introduced. Changing hosts alone does not remove the
observed tool from this version's request.

Docker recovery now resolves the generated name to a full immutable ID,
checks the inspected name/ID pair, stops with bounded TERM/KILL escalation,
force-removes only that ID and checks both ID and name absence. A stop
failure still attempts exact-ID removal; conflicting/reused names block
rather than targeting the replacement. This improves recovery, not
authentication or launch. Native runner integration and authenticated
turn cancellation remain blocked. #538 is not authorized by this change.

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

## Fifth focal investigation: tool registration and client egress

Audit decision [7943239558](https://github.com/escossio/attention-router/issues/535#issuecomment-7943239558)
revised the criterion from tool count to effective authority. No authenticated
run is enabled by this investigation.

The mock Responses provider on a loopback-only disposable network namespace
returned a fixed documentary answer in a real SSE stream. In both CLI and
app-server, the positive control produced the expected document without a tool
call. With the prior residual tool policy, a synthetically injected single,
repeated or malformed request caused the Codex runtime to return an automatic
error to the mock provider and continue without a tool event on the stable
client stream. The mock then returned the fixed document and the runtime
reported turn completion. The test harness did not propagate a success,
answer any tool request, or notify the owner.

With the Default-mode user-input feature deliberately enabled in the synthetic
lab, app-server emitted a server-initiated user-input request for valid calls
including separate credential and authorization questions. The client sent
no answer and terminated the actual app-server process by pidfd before the
mock stream completed; one request, no tool output, no success and no observed
child process remained. The malformed case still generated an automatic parsing
error and continued, without an observable server request. This is a
counterexample to relying on the stable item stream to enforce single-turn
rejection. An internal-use-only raw-event field in the installed experimental
schema was not used.

**Registration suppression:** the upstream official release tag
[`rust-v0.172.0`](https://github.com/openai/codex/tree/3d86e43b075adeba2193ec5c22ac92f55afd82e6)
defines `tools.experimental_request_user_input.enabled` in config.schema.json
and uses it for tool registration. Setting it to false, together with the
other disabled features, produced an empty tools array in real requests from
both CLI and app-server against the local fixture. The exact versioned
synthetic-only fragment is
`ops/github-orchestrator/fixtures/documentary-tool-policy.toml`. The fragment
does not grant filesystem, network, model-provider or credential access, and
is not a complete deployment configuration. The positive app-server test
with this fragment completed with the fixed document and one mock request.
Adversarial mock responses that deliberately supplied an unadvertised tool
call still received an automatic unsupported-call result and could finish
with a valid-looking document; no tool was registered or invoked, but the
strict criterion of rejecting the entire unexpected turn before any automatic
reply is not proven. Do not infer authenticated-provider behavior from the
fixture; do not promote the runner. The CLI synthetic positive emitted the
expected completed event but required process cleanup in this bounded probe;
the strict existing parser has not been relaxed to accept warning events.

**Client network:** in the same previously approved disposable native
network-namespace mechanism, an inet output policy with default drop was
applied only inside that namespace. Before policy, the same non-root client
identity could connect to the allowed mock and three synthetic lateral,
host and metadata endpoints. After policy, only the exact mock TCP endpoint
was reachable; all three negative controls failed, and the actual app-server
still completed one documentary request with no advertised tools. There was
only loopback, no external route, no global firewall modification and no
real provider or credential. This proves an isolated synthetic client
egress mechanism, not real destination allowlisting, DNS/redirect or refresh
behavior. Official device-code instructions identify auth.openai.com and
the pinned model-provider source identifies chatgpt.com for inference; neither
is evidence that these two names alone cover the authenticated lifecycle.
No approved exclusively scoped real egress attachment was identified; no
operational bridge, host network or new address allocation was used. An
explicitly approved egress placement and actual credential-free connectivity
validation are required before the owner login step. No broad domain
allowlist, TLS interception, API key, token copying or paid fallback.

This increment records the fixture and evidence without changing
`ContainerRunner.preflight`, dispatch, journal, MGMT or any operational
authority. The auditor must disposition the out-of-schema provider
counterexample and the real network boundary before login. No #538 dispatch,
merge, deploy or permanent service is authorized here.

### Sixth focal investigation: temporary native egress and owner handoff

Audit decision [7944072125](https://github.com/escossio/attention-router/issues/535#issuecomment-7944072125)
accepts the automatic internal unsupported-call error with `tools=[]` in the
pinned client. It does not accept a registered or executed tool, propagated
request for authority or credentials, or automatic approval. An out-of-schema
provider response can trigger an internal retry and apparent successful
completion; not all anomalies are observable. The result remains untrusted
and requires the existing strict parser, context validation and manual audit.
No private SSE interception or parser relaxation is introduced.

The same decision explicitly authorizes a disposable native Pasta network
attachment. Evidence [7944563280](https://github.com/escossio/attention-router/issues/535#issuecomment-7944563280)
supersedes the earlier statement that no isolated egress placement was found.
On AGT, the installed Pasta could not attach to a root-owned network namespace
after dropping privileges. Creating a user/network namespace owned by the
unprivileged helper instead, and passing that namespace to Pasta, succeeded.
The non-root client must have a **different host UID from the user-namespace
owner**: the same UID could read nftables despite zero effective capabilities.
The separate UID client (53535 in the laboratory) had zero capabilities, no
supplementary groups, NoNewPrivs=1, and could not list the nft rules.

The disposable namespace had inet default-drop input/output before attachment,
no host gateway mapping, no port forwarding, no IPv6 default route, no DNS
traffic from the client, and only TCP/443 to exact public IPv4 addresses
resolved by the trusted host for auth.openai.com and chatgpt.com. Resolution
files were read-only inside a separate mount namespace. Synthetic lateral,
synthetic gateway, wrong-port and documentation IPv6 attempts failed. The
fixed official HTTPS paths returned 302 and 404 respectively with TLS
verification success and no followed redirects. These are transport positives,
not service authorization or proof of refresh coverage; CDN-shared IPs are
not absolute domain confinement. No real lateral services were probed. The
first successful probe cleaned up all tracked processes and Pasta exited
normally; no host firewall, VLAN, physical route or permanent service was
changed. AGT private evidence manifest SHA-256:
`f488ddd6b774386a1cdcac51415fdf6a925abc0da02a7bedc8c5a0ad8a44fd3f`.

After those controls passed, the same tests were repeated before starting
the pinned official device-auth CLI in a fresh non-root home, without root
credentials, GitHub/SSH credentials, API keys or model turns. The private
verification prompt is owner-only, with a bounded 600-second login window;
no code or token is recorded here. Expiry requires a new isolated login
attempt. An authenticated smoke, verified cancellation by runner identity,
credential-context separation and strict documentary validation remain
pending; this is not authenticated homologation. Never extend egress
silently to resolve an authentication failure. The owner handoff does not
enable ContainerRunner, real issue dispatch, #538, paid fallback,
automatic audit, merge, deploy or permanent operation.

### Seventh focal investigation: owner login accepted, smoke blocked locally

After the owner's private device verification, the official CLI exited 0 and
the dedicated UID 53535 auth file was mode 0600. No auth contents were read
by the test harness or sent to the model. The login network and tracked
processes were cleaned up. The same native Pasta egress controls were
re-established for the smoke with exact pinned executable and profile.

A trusted sandbox control using the named documentary profile could not
open the actual credential file (it attempted open only, never read bytes),
could not open the root SSH/GitHub directories, could read the fixed
workspace sentinel, and could not connect to a documentation-only network
address. The cancellation control used the actual Codex executable identity
and a pidfd, with no prompt delivered. An initial stopped-process control
showed that the nsenter wrapper could remain stopped after the child died;
the corrected control terminated the actual runner by pidfd without
SIGSTOP and confirmed no same process identity remained. All tracked
namespace processes were gone after the final probe. This does not establish
arbitrary production-runner cancellation.

The fixed prompt was derived by the unchanged controller from the three
exact main-SHA documents and synthetic context, not live queue data. The
one authenticated smoke invocation exited with SIGXFSZ after 0.17 s. No
stdout/stderr bytes, no JSONL events, no usage, no documentary output.
The per-file 256 KiB rlimit chosen for the diagnostic harness was also
applied to the trusted CLI's internal SQLite WAL, which reached exactly
262144 bytes. This is direct evidence of a local resource-limit failure,
not proof of a provider error or of successful inference; whether any
provider request occurred is not established. The unchanged parser returned
failed. Do not auto-retry or claim authenticated homologation. A subsequent
audited attempt should distinguish bounded output capture from bounded
trusted internal state (e.g. isolated finite storage and a separately
enforced output-byte budget), retain CPU/time/memory/egress limits,
and rerun the same pinned controls. Evidence manifest SHA-256
`415258cb23931c0a299bdcad94e77a037e3a51be72b6ef9d723b8e0ddf46f4ab`.
The dedicated authentication is retained for authorized continuation;
no runner activation, queue dispatch, paid fallback or production change.

### Eighth focal investigation: bounded state corrected; real inference rejected

Audit decision [7955798188](https://github.com/escossio/attention-router/issues/535#issuecomment-7955798188)
authorized correction of the diagnostic harness, not activation. On AGT the
256 KiB combined stdout/stderr streaming capture is now independent of
the 64 MiB per-file limit. A 256 MiB tmpfs (16384 inodes, approximately 8 GiB
RAM available at preflight) contains the disposable root and all writable
regular-file locations. In a separate private mount namespace the trusted
client pivots into that root, detaches the previous root and drops to UID
53535 with no capabilities. System binaries/configuration and the fixed
workspace are read-only binds. The original dedicated auth and config are
read-only file binds at their existing paths; no credential copy or
manual SQLite edit. The original auth file remains in its private home.
Temporary state, /tmp, /dev/shm and /run/lock share the same finite volume.
An initial chroot-only control blocked nested user-namespace creation;
a private mount namespace with pivot_root resolved that without changing
host sysctls or relaxing the inner documentary sandbox.

Local controls before the actual request: 1 MiB legitimate state write,
file limit EFBIG, aggregate ENOSPC on the fifth 60 MiB allocation, capture
overflow (327680 bytes observed, rejection and exact PID cancellation),
one-second timeout and cancellation, parser valid/mismatched-context
controls, login status exit 0, and sandbox credential-open denial.
Pasta policy and HTTPS positive/negative controls repeated successfully.
Actual pinned Codex cancellation without supplying a prompt also passed.
The profile remains identical to the previously verified tools-empty
fixture-derived configuration; the real request was not intercepted.

One authenticated fixed-document invocation completed in 18.78 s, exit 0,
3756 captured bytes, no stderr and no timeout or overflow. Client-reported
usage: input 18417, output 569, cached input 0, reasoning output 0. Private
state used 9101312 bytes at completion. The actual stream contained
thread.started, turn.started, two item.completed and turn.completed.
One item was an agent_message whose JSON had exactly the required fields
and matching synthetic context; the other was an **error** item with the
local diagnostic that Code Mode is unavailable because its host is
disabled. No operational tool item was observed. The strict parser
correctly returned invalid_output. The document is not accepted even
though its structure matched. Do not enable code-mode host, filter this
error, weaken the parser, or claim a successful authenticated smoke.
No second inference was attempted because useful structured output was
already produced and the audit requires fail-closed treatment of errors.

The final probe cleaned up all tracked identities and Pasta exited 0.
The bounded filesystem was not mounted on the host, and the original auth
retained its 0600/UID 53535 metadata. Private evidence manifest SHA-256
`3a465907e77ca0303f19c8add0f6a2bafad29b9cba400c1bcd847d5cc8528882`.
The raw result remains private for independent audit. The next decision
must distinguish a known disabled-feature diagnostic from an actual tool
surface, without authorizing that feature or relaxing failure handling
silently. Controller preflight, dispatch, journal and all product code
remain unchanged; no #538 dispatch or permanent service.

### Ninth focal investigation: verified fail-closed warning and native candidate

Audit decision [7961181431](https://github.com/escossio/attention-router/issues/535#issuecomment-7961181431)
authorized a narrowly classified local warning, hardened parser, one real
smoke and, only on success, a blocked native candidate integration.

**Provenance.** Official Codex rust-v0.172.0 commit
`3d86e43b075adeba2193ec5c22ac92f55afd82e6`:
[disabled provider](https://github.com/openai/codex/blob/3d86e43b075adeba2193ec5c22ac92f55afd82e6/codex-rs/code-mode/src/disabled.rs)
returns the literal disabled-host error; [requested/effective mode](https://github.com/openai/codex/blob/3d86e43b075adeba2193ec5c22ac92f55afd82e6/codex-rs/core/src/tools/mod.rs)
prioritizes model metadata over feature flags; [warning construction](https://github.com/openai/codex/blob/3d86e43b075adeba2193ec5c22ac92f55afd82e6/codex-rs/core/src/tools/code_mode/mod.rs)
is emitted once and specifically distinguishes fail-closed from direct-tools
fallback. [Turn context](https://github.com/openai/codex/blob/3d86e43b075adeba2193ec5c22ac92f55afd82e6/codex-rs/core/src/session/turn_context.rs)
emits the warning before the turn; [app-server](https://github.com/openai/codex/blob/3d86e43b075adeba2193ec5c22ac92f55afd82e6/codex-rs/app-server/src/bespoke_event_handling.rs)
maps it to WarningNotification and [exec JSONL](https://github.com/openai/codex/blob/3d86e43b075adeba2193ec5c22ac92f55afd82e6/codex-rs/exec/src/event_processor_with_jsonl_output.rs)
maps that to item.completed / error, not a model message. The exact warning
hash is `098e801ebc95c9c7312a945849442846324dcf639365a297313248993822711b`.

A supported startup model catalog override was tested with the **unmodified**
official bundled catalog SHA-256
`d50b6749506d97e5f334dbabcb666eb1689f423cf3e88cfabdcf3c536b873068`.
Both model-selection flags explicitly false and host disabled: the mock for
gpt-5.5 used direct mode with no warning, **but exposed apply_patch**; that
configuration is rejected. The mock for gpt-6.2-sol (catalog code_mode_only)
produced the exact warning and tools=[] in the actual serialized mock
request. Neither mock contacted the provider. No host installation, model
metadata editing or tool restoration. The real smoke explicitly selects
gpt-6.2-sol and pins the unchanged catalog; real request internals are not
intercepted. Model availability and subscription limits can change.

Parser success is limited to a single thread, one turn, completed
reasoning/message items with unique IDs and exact schemas, one terminal usage
record, correct document/context, clean exit and bounded capture. The
exception is the exact item_0 error between thread.started and turn.started,
at most once, with verified binary, Bubblewrap and base profile hashes;
no generic error or model text is exempted. The warning is retained by
code/hash in the sanitized receipt, journal and return comment. Unknown,
duplicate, malformed, out-of-phase, tool, nonzero, timeout, context and
truncated cases fail closed. Offline replay of the preserved v8 raw
succeeds only with the trusted pin; eleven mutated raw counterexamples fail.

The single new real authenticated smoke completed **16.70 s**, rc 0,
3416 captured bytes, zero stderr, input 19957/output 565/cached 0/reasoning 0
reported tokens, state 8486912 bytes in 256 MiB tmpfs. All prior local
controls passed. Parser returned ok and one sanitized warning, no
operational tool items; no claim of semantic/human approval. Cleanup
confirmed; no host mount or remaining UID 53535 process. Evidence
manifest SHA-256
`b457f60932688b09b34fafb8f546fadb41221d780deaeb36e24b527bf2b35c0f`.

**Blocked native candidate.** The controller now selects NativeRunner,
whose preflight unconditionally blocks (regardless of config); dry-run
never loads or invokes the native harness. The private adapter constructs
only exact-SHA documents and the typed context, calls a guard before
preparation/launch/return, and requires confirmed native cleanup. The
derived native_harness library reuses the demonstrated Pasta/nft,
pivot_root/tmpfs, credential read-only bind, pinned profile/catalog, CPU,
memory, file, capture and timeout controls; the real CLI receives a clean
non-root environment, not the controller's GitHub/SSH credentials. No
standalone CLI entrypoint or generic enable flag. Unknown recovery identity
blocks rather than falling back to Docker or killing by name. The existing
Docker candidate remains for historical comparison, not selected by main.
Tests cover public gate, dry-run, synthetic adapter, actual local subprocess
overflow/timeout/revocation, cleanup failure, warning projection and existing
authorization/window/return cases. The integrated port itself has **not**
been run against the real provider; the successful smoke precedes it. A
future audit must assess the integrated environment and crash/recovery
identity contract (including supervisor loss while helpers exist) before
any live gate change. No #538 dispatch, #536 change, merge, deploy or service.

### Limite transitório do candidato nativo (#535)
A porta operacional permanece bloqueada. O backend candidato usa unidade transient
systemd/cgroup v2 exclusiva por tentativa, com intenção durável antes de iniciar,
vínculo a boot, invocation ID e inode do cgroup antes de liberar a execução, lease
curta de autoridade e RuntimeMaxSec independente do supervisor. A limpeza deve
confirmar ausência da unidade e do cgroup; reconciliação não sinaliza identidade
desconhecida ou divergente. Não há fallback Docker, serviço permanente nem ativação
do #538. Os testes de processos reais são sintéticos e opt-in em host root/systemd:
`ANDY535_SYSTEMD_TESTS=1 python3 -m unittest discover -s tests -p test_native_containment.py -v`.
A prova autenticada integrada permanece condicionada ao resultado desses testes,
ao Ruff local e ao CI do SHA exato, sem abrir o gate de produção.

### Gate nativo one-shot (candidato #535; nenhuma liberação vigente)
A operação padrão continua bloqueada. A futura liberação, se aprovada independentemente,
exige comentário oficial JSON imutável versão 2 no #538, com todos os campos documentais
da versão 1, `implementation_sha`, `one_shot: true`, `pr: 537` e
`required_checks` igual à lista ordenada de `NATIVE_CHECKS`. O digest e ID do
comentário, SHA de implementação, objetivo e janela devem estar pinados na configuração
privada; a configuração sozinha não concede autoridade. O executor deverá ser invocado
explicitamente com `--pilot-window-seconds 900 --native-release-id ID`, por root, em checkout limpo
do SHA aprovado; o diretório root privado `/var/lib/andy-orchestrator/one-shot`
deverá ser provisionado somente na futura liberação, separado de journals variáveis.
Não se cria nem se arma o diretório aqui. O gate verifica estado oficial, autor,
comentários posteriores, expiração, main, head do PR, checks atuais por SHA e App,
consome de forma exclusiva e durável antes da primeira mutação, limita uma única
chamada e impede repetição após reinício; revalida durante guarda e antes de retorno.
Falha de guarda/CI/checkout/cleanup bloqueia. Retorno bem-sucedido após reinício
sem contexto ativo exige reconciliação manual. Não executar #538 neste PR de preparação.


#### Procedimento futuro, somente após nova decisão independente
1. Confirmar PR #537 head/checkout e main exatos, CI exigido verde, #538 Planejado
   e nenhum piloto concorrente. O proprietário, somente após liberação da auditoria,
   registra no #538 um comentário JSON v2 com exatamente os campos: version=2,
   decision="authorized", operation="documentary_read", issue=538,
   repo="escossio/attention-router", sha=SHA main, dependencies=[], documents=DOCS,
   expires_at=UTC ISO-8601, max_seconds=120 (mínimo 90), objective="governance_obligations",
   synthetic_id="ANDY-PILOTO-FILA-8B42", implementation_sha=SHA final,
   one_shot=true, pr=537, required_checks=lista ordenada de NATIVE_CHECKS.
   Não editar o comentário; qualquer comentário posterior alheio à assunção/retorno
   revoga o gate. Calcular digest SHA256 do body UTF-8 exato retornado pela API
   (sem adicionar newline), e fixar comment_id, body_sha256, implementation_sha,
   repo, synthetic_id, max_seconds na única entrada pilots["538"] da configuração.
2. Em host aprovado, root provisiona diretórios separados 0700 para estado novo
   e para a raiz fixa de consumo, e config root 0600 fora do checkout limpo.
   Não copiar credenciais de GitHub ao trabalhador. worker.dedicated é a sessão
   dedicada já homologada, não uma senha. Usar intervalo 10–60s (preferência 60).
   A raiz de consumo não deve conter a decisão previamente consumida.
3. Auditor lança, antes de qualquer transição, em terminal control-plane:
   `python3 -B ops/github-orchestrator/controller.py --config CAMINHO_PRIVADO --state ESTADO_NOVO_PRIVADO --pilot-window-seconds 900 --native-release-id ID`.
   Proibido --live-once ou watch com release. A observação inicial precisa ler
   Planejado, ID de item e main fixos, decisão/checks válidos. Só transição posterior
   para Fila de execução no mesmo item pode reservar. Auditor aguarda a linha explícita `native_observer_ready: #538 Planejado`
   e então realiza a mudança autorizada. Não repetir a invocação.
4. Janela observação <=900s, sem extensão. Reservar somente com 90–120s completos
   restantes na janela e decisão; orçamento mínimo 24s claim, >=50s candidato
   (inclui cleanup), 16s retorno, limite combinado <=120s. Falta de prazo bloqueia
   antes de consumo; se ultrapassar após consumo, sem novo efeito, reconciliação
   manual. Leituras independentes concorrentes, sem cache, deadline comum de 4s
   para guarda e lease externo 6s; erro de rede/check/identidade cancela.
   Acompanhamento e aprovação continuam manuais. A mera configuração, mudança de
   status, aprovação focal ou procedimento documentado não constituem liberação.

### #541 — sucessor pós-main (candidato inativo, não autorização)

O procedimento v2 acima é histórico, preservado para interpretar #538 e
o head efdcb34133627b7810e4ee418297edf64e69165d. Não rearmar #538, não
reutilizar autorização, marker, checkout ou evidências. O novo caminho
recusa #538 inclusive com outra decisão. O default permanece sem pilotos.

O caminho nativo v3 aceita uma única issue futura, explicitamente indicada
(em configuração privada e comentário imutável do proprietário), de leitura
documental e dependências **vazias**; trabalhos com dependências não vazias,
escopos não documentais ou PR sem ancestralidade comprovável são bloqueados,
não inferidos. O PR deve estar integrado por merge que preserve ancestralidade
do head revisado; o merge commit deve ser exatamente a main, com árvore
pinada. Squash/rebase e main que avançou exigem nova avaliação, não fallback.
O candidato histórico é preservado; somente um PR será escolhido pela auditoria.

A configuração é pinada em `issue`, `pr`, `implementation_sha` (head
revisado), `integrated_sha` (main/checkout limpo), `integrated_tree`,
`issue_sha256`, `audit_id`, `audit_sha256` (último comentário de auditoria
imutável anterior à autorização), `document_sha256` (mapa dos três DOCS),
`repo`, `comment_id`, `body_sha256`, `synthetic_id` novo e `max_seconds`.
A futura autorização específica v3 conserva campos v1; acrescenta
`implementation_sha`, `one_shot=true`, `pr`, `required_checks` (lista
ordenada NATIVE_CHECKS), `integrated_tree`, `issue_sha256`, `audit_id`,
`audit_sha256`, `document_sha256`, `delegation="owner_documentary_only"`.
O campo `sha` é o SHA integrado. Não se cria autorização v3 neste PR.
Digests são SHA256 UTF-8 do conteúdo exato da API; nenhum NLP concede autoridade.

Antes de consumir, materializar os três documentos de main, comparar hashes,
reler issue/comentários/item/main/PR/checks e confirmar decisão e janela.
Checks requeridos devem corresponder aos Apps fixados, no head e na main
integrada. O recibo de entrada é determinístico e persistido exato para
reconciliação; o retorno inclui resultado por critério, hashes, referencial
de CI, cleanup e revisão humana obrigatória. O parser e rc não são juízo
semântico. Nenhum prompt/log privado é publicado.

O slot de observação usa lock exclusivo no diretório global privado. O
marker de decisão continua O_EXCL e irrecuperável; um marker global
`active-slot.pending` impede outras decisões entre consumo e retorno
confirmado com cleanup. Se houver crash, retorno não confirmado ou cleanup
incerto, não apagar o marker, não reexecutar, não iniciar outra observação:
auditoria deve reconciliar evidências e identidade antes de qualquer decisão
de retomada. O lock é local, não um contrato distribuído ou garantia de
atomicidade com GitHub. Nenhuma mudança na projeção v1.

Janela e reservas anteriores: 900s observação, 90–120s consumo, 24s claim,
50s candidato, 16s retorno, guarda 4s e lease 6s. Leituras independentes são
paralelas, sem cache de autoridade; documentos já verificados são reutilizados
no worker. Não ampliar timeout se latência real exceder orçamento. O teste
offline mede apenas execução sintética; latência oficial pós-main e prova
de contenção no host homologado são gates pendentes, antes de qualquer
liberação. Nenhum segundo piloto, serviço, merge ou deploy é autorizado.

#### #541 — correção focal de observabilidade e porta pós-integração

O recibo V3 volta a incluir os quatro contadores de tokens da projeção
histórica, se válidos, e somente a lista de avisos admitida pelo sanitizador
já existente. Ausência total é `null`; os nomes dos contadores ausentes
ou inválidos são explicitamente desconhecidos, sem preencher com zero.
Zero observado é preservado. Lista de avisos saneados vazia não comprova
a inexistência de avisos brutos. Não há inferência de cobrança, publicação
de texto de modelo ou de mensagens de aviso arbitrárias. A projeção V1,
o journal, o hash do log privado e as garantias de revisão não mudam.

**Sequência de CI verificável (não constitui autorização de integração):**

1. No head final do PR draft #542, após CI público verde, auditoria autoriza
   #324 a coordenar serialmente `andy-ci-distributed HEAD python` e
   `andy-ci-distributed HEAD postgres` (HEAD é o SHA integral de 40
   caracteres congelado). Trabalho pesado somente nos workers segregados,
   sem repetição de #537. Registrar SHA, check-run ID, App 4982054, resultado,
   escopo e digest/referência saneada do recibo distribuído.
2. Somente se proprietário/auditoria decidirem pela integração de um único
   candidato, preservar ancestralidade por merge, identificar o novo
   `integrated_sha` e `integrated_tree`, verificar que PR/head/merge/main
   correspondem. Main avançada, squash/rebase ou inconsistência bloqueiam.
3. No SHA integrado (não no head, PR merge ref ou SHA anterior), consultar
   os checks públicos e solicitar autorização serial específica ao #324
   para `andy-ci-distributed INTEGRATED_SHA python` e
   `andy-ci-distributed INTEGRATED_SHA postgres`. Não relabelar recibos
   anteriores. Reconsultar a API `repos/escossio/attention-router/commits/<SHA>/check-runs`
   de ambos os SHAs: exatamente um check vigente por nome NATIVE_CHECKS,
   head_sha exato, status completed, conclusion success, App esperado.
   Conferir requisitos vigentes e publicar os IDs; qualquer ausência,
   App estranho, check duplicado ou mudança de main bloqueia.

**Orçamento:** antes de autorizar piloto, designar ambiente segregado,
descartável, limpo no SHA integrado, root/systemd+cgroup v2, sem credencial
de inferência, sem dados de produção ou acesso ao AGT operacional. Executar
somente o teste sintético opt-in já existente
`ANDY535_SYSTEMD_TESTS=1 python3 -m unittest discover -s tests -p test_native_containment.py -v`
com autorização/coordenação #324, e prova determinística do controlador.
Em ensaio segregado aprovado, medir com relógio monotônico os limites de
ponta a ponta (pré-reserva com documentos, releitura, check e slot; reserva
até claim/move confirmado; candidato sintético com guard/lease/cleanup;
retorno exato persistido até confirmação de comentário e movimento).
Usar fixture privada e efeitos simulados, sem comentários/transições na fila
real; leituras oficiais somente read-only, no SHA integrado, em amostras
representativas com latência/timeout anotados. Registrar o pior caso
observado por fronteira e o total, não misturar proxy com operação real.
Confirmar janela de observação <=900 s, consumo 90–120 s, reserva 24 s
para claim, mínimo 50 s para candidato, reserva 16 s para retorno, cada
guarda <=4 s e lease 6 s, incluindo contraprovas de timeout, revogação
e cleanup incerto. Verificar que logs/recibos saneados, árvore, checks e
medição pertencem ao mesmo SHA. Se qualquer fronteira não couber ou a
prova de latência completa não for representativa, devolver bloqueio
à auditoria sem reduzir garantias, ampliar janela ou liberar piloto.
Não há ambiente root/systemd segregado aprovado demonstrado nesta
correção; o teste opt-in e a medição integral permanecem pré-condições.

### #549 — exact check identity and phase-specific evidence

The post-integration documentary release requires every strict protected
context in the known App-bound allowlist, including the eight-context floor
(Python, transport, Docker, secret scanning, both CodeQL language analyses,
distributed PostgreSQL and Python). An unknown protected context or an App
conflict blocks. `impact` is additionally mandatory on both revisions.
The PR head also requires the CodeQL App aggregate (57789); the integrated
push requires the two mandatory language analyses, not an aggregate that the
workflow does not emit on that phase. The actual CodeQL workflow matrix is
Python and JavaScript/TypeScript; Actions analysis is not silently substituted
for either. Any optional recognized receipt that exists must still pass; if
it becomes a protected context, it is required on both revisions. Compare
context names case-insensitively but require a single matching receipt across
all runs, exact App, SHA, completion and success, and positive check ID. A
duplicate differing only by case, absent mandatory receipt or failed optional
receipt blocks. This does not change branch protection, approve a pilot or
relax the owner decision/one-shot guard. Unknown future policy needs review.

A planned issue numbered before #539 must not be reused as a new native
release. For #522, a distinct newly created documentary release can evaluate
a narrow governance obligations slice using only the fixed README, AGENTS and
GitHub-first protocol documents; it does not implement or complete #522.
The original issue remains unchanged in authority, and #538 remains
non-replayable. No generic issue-prose execution is admitted.

### #557 — bounded native check-run inventory (candidate, no activation)

For V3 only, enumerate the exact revision with REST `filter=all`,
`per_page=100`, explicit pages and an empty terminal page for exact
multiples. Reject incomplete or inconsistent counts, malformed identities,
repeated run IDs and wrong revisions. Never deduplicate names or select the
latest receipt: the existing policy evaluates every observed run, including
auxiliary repeated names, and still rejects ambiguous required/optional
receipts. The historical read-only path is unchanged.

The conservative cap is 500 runs per revision (at most six pages per
sweep); over-cap is a denial, never a partial result. GitHub documents an
additional ref-endpoint limit of the newest 1000 check suites; independently
check the suite total and refuse >1000 or missing evidence
([REST contract](https://docs.github.com/en/rest/checks/runs#list-check-runs-for-a-git-reference)).
For multiple pages, repeat the complete ordered inventory and suite count
and require exact equality, including receipt identity and state. Re-read
protection, rules, PR and main after the extended read. No cache, retries, or deadline
extension; the existing 4s guard is inherited (standalone read bounded by
30s). This is a conservative consistency observation, not a transactional
GitHub snapshot; transient drift can deny a release and changes between
observations cannot be ruled out. No guarantee of live latency or availability
is made. The candidate does not authorize a pilot, change protection,
relax the App/SHA checks or make prior evidence retroactively valid.

### #553 — quota acquisition contract bootstrap (candidate, no activation)

The pinned CLI 0.172.0 protocol revision is
`3d86e43b075adeba2193ec5c22ac92f55afd82e6`. The legacy row and the
metered codex map must agree; an unknown alias, divergent internal limit ID,
unknown individual spend control or missing/invalid spend state is not
permission. Optional/nullable windows and reset/duration fields are classified
separately. The actual #554 read had a valid primary, explicit null secondary,
ordinary true, spend false, reached null and no supplied independent reference
account; it remains ineligible. Neither account/read userId nor the returned
accountId can auto-enrol the identity. No new read is included here.

A trusted operator can supply a **private** `quota_contract` alongside the
existing private budget policy: exact independently confirmed `account_id`,
`bucket=codex`, pinned `model` and `protocol`, `windows` exactly
`["primary","secondary"]` or `["primary"]`, `reached_null_approved=true`
and `evidence_sha256` for independently accepted evidence covering account
identity, applicable topology and the meaning of null reached in this context.
The boolean and digest are an attestation input from that trusted boundary,
not proof generated by software or the provider response. In particular the
upstream backend can map an unknown reached kind to null; the operator must
not set the attestation from null, ordinary true, spend false or a plan name.
The current evidence does **not** justify any live attestation. The private
reader must use the identical contract and expected account; the Budget
compares its binding before reservation/revalidation. No raw ID, proof digest,
private binding or partial percentages are projected. The reader/snapshot
boundary is trusted, not an untrusted RPC admission API. No policy, credential,
login, dispatcher or runtime configuration is installed by this change.

A different contract or applicable window duration conflicts with the durable
watermark and requires audited reconciliation. The original ledger is not
migrated or cleared automatically: old attempts/known observations without
a binding block, and active reservations/receipts stay intact. Same-second
conflict or partial evidence blocks; older evidence cannot restore eligibility.
Quota reset or card expiry is not settlement. Every applicable window still
includes the same independent percent envelope, margin and unsettled/post-read
reservations. The existing local token envelope and terminal receipt accounting
are unchanged. MGMT displays only typed classifications or the legacy measured
two-window view (no admission assertion) and independently expires the quota.

Before a real engineering proof, the owner/audit must privately verify the
independent account reference (no token, password or new login), official
applicability and reached/spend semantics, and approve an engineering-specific
task/global token ceiling, percent envelope and audit margin with verified
enforcement. One slot and the previously approved <=120s external limit are
not a calibration of these values. The documentary pilot is not an engineering
calibration. No paid fallback, issue dispatch, provider call, deployment or
merge is authorized by this candidate.

#### #553 continuity — reader, envelope and audited reconciliation

Pinned InitializeResponse v1 requires nonempty string codexHome (absolute),
platformFamily, platformOs and userAgent. The reader accepts only a matching
integer request ID (not bool, float or string), an exclusive object result,
no error/method/params on the response, and ignores legitimate notifications
without IDs. Invalid/ambiguous messages, including mixed result/error, are
failed acquisitions. Only initialize/initialized/account/rateLimits/read
are sent; no raw result/error, credentials or home path are projected.

An independently bound coherent response with a valid extra window outside
the approved applicable topology produces private, time-bounded positive
conflict evidence. Under the existing journal lock it stores a sticky veto
and a sanitized first-conflict receipt (reason, detection/observation
timestamps, and classification only); later null, ordinary allowed, time,
reset or even settlement cannot clear it. Partial/malformed/expired/absent
applicable windows, or unverified identity/row, deny but do not by themselves
prove a change of topology. No automatic clearance/recovery is implemented.

The local policy now also requires exact integer envelope_version=1 and
envelope_evidence_sha256 (64 lowercase hex), an independent audited
engineering-envelope attestation. The private canonical digest covers version,
slot limit, global/task token caps, epoch, margin, each class token/percent
estimate, model/effort, quota contract binding and the evidence digest.
Budget copies the policy, computes the digest and tests the source plus
frozen copy on admission/revalidation; it stores the digest on the watermark
and attempt. No projection publishes either digest. A missing attestation
denies admission. A changed source/restarted instance with different digest,
legacy anchor lacking envelope, or existing active attempt lacking/mismatching
envelope requires reconciliation. Restoring old config does not clear a
recorded conflict. #554 must pin the private owner-approved material and use
the same exact version/digest through prepare/reserve/revalidate/launch;
no hot reload, no implicit migration and no dispatch on changed policy.
Reader and Budget must continue to match quota_contract independently.
The attestation itself cannot be manufactured from the quota response.

**Future audited recovery procedure (not authorized or implemented here).**
The operator must freeze admissions for the affected ledger under the
existing lock, preserve the exact journal, watermark/first conflict receipt,
all attempt/terminal receipts and process/thread identity evidence in
private durable storage, and record an integrity digest and reason. Audit
must reconcile each held attempt against authenticated launch/terminal
receipts, known measured usage, cleanup proof and any uncertain effects;
unverified outcomes retain their full holds. A reset/time/config rollback
or deletion of watermark/attempt is not evidence. Audit then needs positive
independent account, topology/reached/spend proof and a versioned, approved
engineering envelope, prior ledger digest + proposed successor mapping
preserving every reservation and consumed receipt/counter, and tests proving
exclusive locking, idempotence and no duplicate launch. Audit/owner must
explicitly approve a separately reviewed migration/reconciliation procedure
before an operator can apply it; preserve old ledger read-only and verify
the successor atomically. No command/API to erase conflict, create a
replacement production ledger, release holds or activate the candidate is
provided. Exact terminal settlement of an individual attempt remains
available under existing receipt rules and does not clear the conflict.
The tests demonstrate sticky protection and independent synthetic first
admission with valid authority, not a live migration or authorization.
