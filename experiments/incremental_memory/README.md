# Independent memory V0 — experimental

Tracking: #479. No production activation; G3 NO_GO, G6 pending.

## Existing Andy: direct owner text preparation

The owner's subsequent decision stops parallel lab provisioning. Existing lab
artifacts below are historical/reproducible evidence, not an active rollout plan.

`owner_direct_text.py` retrieves only the requested latest eligible own direct
text from existing authenticated OWNER self-chat `inbound_events`. It excludes
ordinary outbound observations, groups, media, other senders and scenario data.
It never dispatches the stored text as a command or copies it into the V0 schema.
Interpretation, retrieval, revalidation and presentation remain separate.

`context_owner_text.py` adapts existing source-consent tables under the explicit
purpose `owner_direct_text`. The scope anchor and receipt/message IDs identify
real ingress records. A content-derived 128-bit revision identifier and full
256-bit seal bind consent to the actual record; neither is a fabricated historical
revision. Enrollment grants nothing. Existing authenticated OWNER authorization
is required to grant individual sources with bounded retention. A grant for the
old media purpose cannot authorize text. Revocation and source changes invalidate
the detached response before actual ASGI delivery.

`install_owner_text_query` prepares `/api/v1/client/context/query` in the existing
API, reusing its ClientSessionService. `OWNER_DIRECT_TEXT_QUERY_ENABLED` defaults
OFF. The existing canary, database role/schema, epoch, fence and loopback guards
remain mandatory. Writer configuration is separate and uses the existing source
consent routes, only when explicitly enabled. `OWNER_DIRECT_TEXT_START_AT` fixes
the authorized historical window; it does not grant sources. No configuration,
credential, scope or grant is created by installing this candidate. No new model,
server, network, migration or production resource is introduced.

Contract `2` preserves the V0 answer envelope with opaque source revisions,
actual evidence IDs and excerpts. Timestamp ties produce AMBIGUOUS. A valid
scope without eligible permitted text produces INSUFFICIENT_EVIDENCE. Identity,
scope, infrastructure or stale-evidence failures refuse delivery; they are not
reported as absence of knowledge. Recognizable bare keys and labelled secrets
refuse retrieval without echo or substitution by an older message. Source body and private identifiers must never
appear in public CI or GitHub evidence.

Validation: `tests/test_owner_direct_text_memory.py` covers persisted retrieval
in a new session, exact isolation, provenance, redaction, timestamp ties and edits.
`tests/integration/test_postgres_owner_text_query.py` exercises real disposable
ClientSession, enrollment, grant, HTTP response and last-mile revoke/edit refusal.
The latter must run on distributed PostgreSQL workers. SQLite success alone does
not certify locking, consent or authenticated delivery.

Live continuity: ingress, capture, writers, history and cursors are unchanged.
Historical acceleration: read only existing explicitly permitted receipts; no
import, extraction or backfill. Current application delivery remains blocked by
operational gates; this preparation neither releases G3/G6 nor activates a route.

Python 3.13 and PostgreSQL 16.15 images are digest-pinned in compose.yaml.
Both containers use network_mode none; PostgreSQL listens only on the dedicated
Unix socket. No host ports, Docker socket, existing volumes or production secrets.
The core has a read-only root, no capabilities and offline hash-locked wheels.
The temporary dependency directory permits native library loading. No auto-restart.

## Rebuild from a validated immutable SHA

On an authorized isolated host, inspect resource and name availability first.
Do not run against existing resources bearing these names without reconciling them.
Download this repository at the validated SHA, enter this directory, then:

```sh
python3 prepare.py dependencies
python3 prepare.py credentials
docker compose up -d
# Wait for both services to finish initialization; do not print secret files.
python3 prepare.py initialize
python3 seed.py
python3 validate.py
```

Initialization and fixtures are one-time operations. validate.py is an acceptance
scenario on the initial fixture: it corrects blue to white and restarts/stops only
the two dedicated containers. It is not a production health check or an idempotent
test against an already corrected dataset. Never remove/recreate data implicitly.
The host download is an explicit temporary dependency-fetch step, not container egress.
Keep generated secrets local; never commit vendor wheels, dumps or private inventories.

Operations: register, current, history, correct(expected revision), query.
Original evidence and revisions are append-only for application roles. Revision
insertion and current pointer updates commit atomically with a deferred FK.
The CLI has one synthetic dataset and is NOT a multi-tenant authenticated API.

Vocabulary: vehicle.color (carro/veículo, qual a cor/de que cor), employment.company
(onde X trabalha). Entity names and values come from persisted rows, never fixtures
inside interpretation. Unknown questions abstain; normalized name collisions are
ambiguous; database failures are UNAVAILABLE. No model provider is called.

## Evidence and integration boundary

evidence/M0.json is historical local evidence obtained BEFORE GitHub-first was
reaffirmed. It is not certification or deployment proof of this commit. That run
passed 31 targeted checks including restart, correction/history, alternate entities,
abstention, ambiguity, real DB unavailability, network/mount isolation and SQL ACLs.
Private host inventories are deliberately excluded.

integration/composition.py is preparation only, not an activated authenticated API.
It reuses ClientSessionService/build_client_session_router and requires a real scope
authority and authority-bound memory implementation. No fake ClientSession or
APP_ENV=test bypass. Android follows escossio/andy-android#103. Obtain the first
textual end-to-end response before adding cognitive capabilities.
