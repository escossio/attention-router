# Andy native voice backend candidate

This directory carries the voice transport and exact-route gateway renderer.
It is inactive by default. The API dictation endpoint returns reviewable text
only; command execution stays in the existing Client API.

The installed Android client sends `audio/mp4` to
`POST /api/v1/client/commands/transcribe`. The gateway forwards only that POST
and an authenticated WebSocket upgrade on `GET /api/v1/client/live`. Render
against the configuration actually installed during the authorized intervention;
preserve its before image and existing maintenance, custody and recovery gates.
The renderer creates a new file and refuses to overwrite an existing one.

Live uses the existing ClientSession bearer. The loopback transport calls the
existing Client API over HTTPS for authority and confirmed commands, and OpenAI
over WSS for GPT-Live 1.1 with Marin. Explicit client confirmation is required;
the provider cannot execute a command directly. The service template is disabled
by default and requires the existing secret custody flow. No new database,
tenant, identity, container network or IP is required. Live conversations are
not imported into memory. Historical acceleration is deferred until a separate
ingestion and consent contract exists.

Preparing a Live command is an explicit `prepare_command` action. A bounded,
read-only Responses request selects a contiguous interval of literal input
fragments from the current session. Delegation events and gaps between captions
do not delimit commands. The selector does not normalize actions or resolve
operational ambiguity; the existing Client API owns those decisions and its
clarification flow.

The displayed proposal stays unchanged during subsequent conversation. If later
speech exists when the owner confirms, the transport verifies that the same
literal interval still represents the request before submitting it. Discard and
session closure invalidate pending selections; confirmed requests are submitted
once and are not automatically retried. `GENERAL_TASK_PENDING` is not evidence
of execution, and this transport does not poll for later completion.

Live audio playback and interruption require a native Android consumer of the
WebSocket events. This backend package does not change the installed APK or the
existing Grok synthesis integrations.
