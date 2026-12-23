# Staged read: boundary characterization (#532)

Baseline: `b531018767b3284301ec5e556f00de4822767e76`.
Scope: synthetic characterization only. The owner remains the authority; the
model or callback cannot grant permission. This does not change API, policy,
timeouts, production behavior, retention, or the promotion gate #428. It is
not a confinement certification or a claim about a deployed runtime.

## Evidence matrix

| Boundary | Existing evidence retained | Focal addition / limitation |
| --- | --- | --- |
| Admission | `tests/test_staged_read.py::test_scope_mismatch_fails_before_compute`; real foreign scope in `test_postgres_staged_context.py` | Negative question digest, absent consent revision and absent epoch: no compute or delivery. |
| Capture / compute / fresh gate | `test_abort_after_compute_on_any_changed_support` (epoch, owner, consent, source, receipt, expiry and version); real committed PostgreSQL/consent withdrawal and retention expiry in `test_staged_client_session` | Advance real ClientSession auth clock to its issued expiry after capture/at compute; reject protected body at fresh gate and on subsequent request. |
| Deadline | Existing sleep-based refusal and request isolation | Deterministic monotonic clock shows synchronous callback reaches its end after deadline, then refusal; next request freshly captures and only its new body is delivered. Not a preemption or upper bound on cleanup. |
| Headers / body | Existing ASGI real SQLite writer contention, callback held in gate, disconnect/cancel/transport failure and loopback test | Advance ClientSession clock after successful ASGI headers, before body; check next request refuses. If exact prior protected body still arrives, explicitly mark that observed counterexample XFAIL, not security PASS. The check uses a real synthetic ClientSession/PostgreSQL fixture and controlled time, not a simulated permission decision. |
| Transport / locks | `test_transport_error_propagates_and_releases_authority`, `test_asgi_fails_closed`, `test_asgi_revocation_order`, `test_staged_client_session[consent_during]`, `test_postgres_consent_batch_concurrency.py` | Preserve existing coverage rather than duplicate; lock ordering not a proof of time validity or physical receipt. |

Reproduction in a disposable test environment, with repository dependencies
and PostgreSQL fixture provisioned by the existing runner:

- `python -m pytest tests/test_staged_read.py tests/test_conversation_evidence_staged.py tests/test_staged_socket_canary.py`
- `python -m pytest -m postgres tests/integration/test_postgres_staged_context.py tests/integration/test_postgres_consent_batch_concurrency.py`

Run broader official and distributed gates on the exact PR head, coordinated
through #324. Do not run PostgreSQL regressions on the control plane. An
unexpected error is not an expected failure; only observation of the exact
header/body counterexample calls pytest.xfail. A future remediation must
be separately authorized and should cause that case to stop reporting XFAIL.

## Reconciliation with drafts

At the baseline, exact tree/blob comparisons of StagedRead, endpoint and
the three direct staged test files plus conversation evidence staged tests:
#435 (`def6becf85f26c471d7c5f12466e101810111e55`) and stacked #439
(`2a4181a2fec04463954ae222f30fa076b301e437`) retain identical direct
StagedRead/socket/PostgreSQL staged tests but diverge in implementation and
conversation evidence staged tests. #412
(`8f2489d31ac33b0fac21380df2c705c4d05a73df`) lacks those six paths;
#489 (`74f70e6ea5e9e95840b48925d9c7d44d565c1b3b`) has the same six blobs.
No draft is merged or imported by this work. The evidence matrix covers
the current integrated contract, not every alternative branch.

Private laboratory wheels remain historical references only. No change to
live continuity or historical acceleration: both remain outside this test
increment. No new authority, external effect, schema/role change, or R30.
