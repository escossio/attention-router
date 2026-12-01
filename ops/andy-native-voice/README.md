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

Live audio playback and interruption require a native Android consumer of the
WebSocket events. This backend package does not change the installed APK or the
existing Grok synthesis integrations.
