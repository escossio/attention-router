# Lifecycle V3: explicit Compose input formats

Status: published extension under review in PR #491, stacked on PR #399.
A bounded operational recovery was applied on 6 December 2026 as recorded below;
integration into main remains pending. This document does not authorize another
deployment, certify a subsequent reboot, or amend historical certification.

## Why an explicit format is needed

A guarded recovery can legitimately leave a Worker described by one complete
Compose snapshot instead of the original ordered overlays. The controller must
describe that exact existing composition without guessing a format from input
count, replacing the running container, or accepting configuration drift.
The format is selected by the root-private, SHA-256-pinned manifest.

## Compatible manifest contract

An absent compose_input_format retains ordered-overlays-v1. An explicit
ordered-overlays-v1 has the same meaning: exactly six inputs with the roles
base, otel, otel_e2e, execution, groups and visitor_recovery, in that order.
Existing V2 and V3 manifests retain this behavior without edits.

V3 manifests may explicitly select single-snapshot-v1. This format requires
exactly one input with the role snapshot. V2 manifests cannot select it.
Unknown, null and non-string formats fail closed before Docker is invoked.
A one-file manifest without the explicit selector remains invalid.

Illustrative fields only; private values and complete mandatory pins are omitted:

    {
      "schema_version": "andy-live-worker-lifecycle-v3",
      "compose_input_format": "single-snapshot-v1",
      "compose_files": [{
        "role": "snapshot",
        "path": "<absolute-private-compose-path>",
        "sha256": "<sha256-of-the-exact-file>"
      }]
    }

The snapshot is the complete input to the existing Compose renderer, not a
license to copy observed state into a manifest and accept it without review.
Its path and bytes must be reconciled with the already authorized runtime and
recorded recovery evidence before a separate installation is considered.

## Controls retained for both formats

Every existing path, ownership, permission, input hash, boot file list and
canonical render check applies. Image IDs and each component's OCI revision,
critical environment hashes, tenant/account scope, First Contact eligibility
and peer restrictions, visitor and execution guards, runtime identity, mounts,
network placement, command, entrypoint, healthcheck, restart policy, user and
working directory retain their existing checks.

Running Compose provenance must still match the exact manifest file list.
There is no format fallback, automatic repinning, overlay omission, role
coercion, relaxed health gate or bypass of a blocked preflight.

The source and target of an explicit transition may declare different formats;
each is validated independently with its own pins. A different format does not
itself authorize that transition or a container recreate. An old controller
will reject the new one-input manifest; format rollback requires a compatible
package and a manifest that actually describes the intended runtime.

## Execution and verification boundary

The read-only check path retains all runtime guards. Default reconciliation
retains the existing healthy-runtime fast path and revalidates pins before
returning without Docker writes. Unhealthy or stopped runtime behavior remains
the guarded existing lifecycle; this extension adds no stop/restart command.
Drift still fails before any Docker update, start or Compose up.

Existing synthetic tests remain unchanged. Additional provider-free tests
cover explicit and implicit legacy input formats; accepted snapshot shape;
unknown format, schema, count, role, file hash, render, image, revision and
authority faults; private input permissions; runtime parity; independently
pinned source/target formats; and healthy reconciliation without Docker writes.
These tests do not establish production boot or message delivery success.

## Provenance and publication dependency

This candidate is based on commit 38ded247a575c93416fc7e794c32b69c8ffd5bff,
the head of PR #399 when inspected. That PR was open and not integrated into
main. Its independent Worker/Transport image pins and idempotent healthy boot
are prerequisites, not changes introduced by this extension.

PR #491 publishes this increment on top of PR #399. Integration must preserve
that dependency or explicitly reconcile both changes with a verified main and
rerun the affected checks. A published, tested branch is not an integrated
release. Historical boot-certification documents remain unmodified.

## Bounded operational recovery: 6 December 2026

The control package from commit 1256bec66f9838d68b11fb89aea5b62e07ed8b48 was
installed separately with its private manifest after 69 directed synthetic tests,
lint, an independent review and byte-for-byte verification of the published
files. The prior package and boot defaults were preserved. All original tests
remained unchanged.

The read-only preflight returned status=ok, then the systemd reconciler completed
with mode=reconcile and status=ok. The six examined core containers retained
their IDs, images, start times and restart counts. The input-format change did
not require replacing the active runtime. No reboot or real message/audio
delivery was part of this verification; future boot certification remains open.

This operational application is separate from integration of PRs #399 and #491.
The new branch's GitHub workflow certification was not claimed: no workflow run
was reported for this stacked draft at the time of the recovery record.

## Andy purpose, context and authority

This extension only describes and checks an existing authorized runtime so
governed contextual operations can recover predictably. It neither defines
Andy as an auto-reply system nor enables a product capability, channel, canary,
automatic response or external effect. The founding purpose does not grant
operational authority.

Live continuity retains the existing admitted-event path and controls.
Historical acceleration is unchanged: no import, backfill, cursor reset,
replay or new context inference is added.

No service, container, network, address or public endpoint is added or moved.
The controller continues to use the local Docker control path; network
reachability remains independent of application authority.
