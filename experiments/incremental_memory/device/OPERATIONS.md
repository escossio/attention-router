# M2 operational material, separate from the certified runtime

Issue #479; dependent on #482. Runtime SHA remains
`75664b583283d4730b78c181506386da8ed989fb`. No rebuild of the engine/image.
The certified archive SHA256 is
`f796b5f5a1f9a711f1ea353f3f96e11f086c61384c103ae4f7167001a75da8b0`.
All existing HBA, socket, schema, identity and authority contracts remain in force.

## Private material

After publishing and reviewing the preparation commit, run `prepare_private.py`
with an unused path under an existing private (0700) directory outside Git and
`--hostname` set to the owner's approved lab FQDN. It
uses local Python/keytool only, generates independent database/runtime secrets and
an RSA-3072 PKCS12 signer, and refuses every existing destination. A partial failure
is preserved and must be inspected; never rerun by removing a successfully created
signer. There is no provider call, image execution, database creation, listener,
network, installation or activation. Files are 0600, directory 0700. No productive
secret or signer is read. Protect/backup this directory before first installation;
loss of the signer prevents updates preserving the device Keystore.

Only `receipt.json` and the public certificate may be used as sanitized evidence.
Do not upload `provisioning.json`, `config.json`, password files or PKCS12 to Git,
CI artifacts, comments or build contexts. Runtime config starts with empty Google
audience/subjects and cannot start the certified app. Provisioning remains explicit
and separately authorized. At activation stage, install config as UID/GID 10001
mode 0600; grant only the existing M1/M2 runtime roles, never database ownership.

## Administrative account handoff

Use a new Google project named **Andy Memory M2 Lab**, external audience in Testing,
only the explicitly approved test account, and only existing identity scopes
(`openid`, `email`, `profile`). Do not enable Gmail, Contacts, Drive or billing for
this proof. Create a **Web application** client for the server ID-token audience
and an **Android** client for `io.github.escossio.andy.lab` + `signer_sha1` from the
receipt. The Android client and web audience must belong to this same lab project.
The native Android flow uses the web client ID as audience, never its secret. For
the one-time administrative admission of the test account BEFORE server startup,
register `https://developers.google.com/oauthplayground` as the web client's only
redirect URI; leave JavaScript origins empty. In Google's own OAuth Playground use
this client's credentials, Google endpoints, access type **Online**, and only
`openid email profile`. Sign in with the expressly approved test account. Store the
short-lived ID token in a protected local file, never chat/Git/logs; no refresh token
is needed. Verify its signature, Google issuer, dedicated audience, expiry and the
approved account before placing only `sub` in `allowed_subjects`. This administrative
approval creates no ClientSession, bootstrap grant or OWNER membership: the native
signed-challenge/bootstrap flow remains mandatory and unchanged. The web secret is
used only in that Google-hosted administrative tool, never in the APK/backend.
See [Google's own-credentials instructions](https://developers.google.com/oauthplayground/).
Keep client IDs in protected lab configuration. The approved Google subject must
come from a cryptographically verified token for this audience; never infer it from
email, decode an unverified token as authority or copy a productive binding.
The backend subject allowlist remains mandatory; Google Testing/branding settings
alone are not treated as an authorization boundary for identity-only scopes.

## Restricted Cloudflare connection

The owner selected a dedicated hostname in their Cloudflare zone. Keep that actual
hostname and the physical device's source address in protected configuration only.
Use a NEW named tunnel **andy-memory-m2-lab**, managed remotely, with its own token.
The already installed cloudflared binary supports token files and Unix origins.
Do not use a Quick Tunnel, an existing connector/token, `service install`, or a
Cloudflare Access login screen that the native client cannot complete.

Administrative sequence, before starting any connector:

1. Append the ONE `cloudflare-block-rule.json` rule to the zone's custom WAF rules,
   first in evaluation order. Never replace the zone's ruleset. It initially blocks
   ALL requests to this hostname. Review preceding IP Access allow/Skip rules for
   unintended bypass; if effective blocking cannot be established, keep connector
   stopped. Existing zone policies must not be changed by this package.
2. Create the dedicated tunnel without installing/running its connector. Set its
   configuration to `tunnel-routing.json`, with only the exact hostname and API
   path, followed by 404. Store the new connector token in a protected local file,
   never argv/chat/Git. Bind only this hostname by proxied CNAME to the new tunnel.
3. Confirm Cloudflare's edge certificate covers the hostname. Android-to-edge uses
   trusted public TLS, edge-to-connector uses the encrypted tunnel, and the last
   hop is a permission-protected local Unix socket. No origin TCP listener or local
   certificate/private CA is necessary; `noTLSVerify` is never enabled. This
   replaces only the unused TLS-front template for this tunnel composition.
4. Only in the separately authorized physical test window, replace this rule's
   expression with `(http.host eq "<lab-host>" and (not ssl or not ip.src in
   {<approved-public-source>/32}))`. IPv6, if needed, must be an explicitly approved
   /128. Do not allow a provider ASN, country or the whole Internet. Use a stable
   test Wi-Fi/VPN egress; check the actual phone's egress. Keep mobile-data fallback
   off for the test. Prove the allowed and denied source paths before enrollment.

`compose.tunnel.yaml` reuses the certified DB/core/socket services and changes only
the HTTP directory to a dedicated bind mount reachable by the host connector. It
has no TLS container, published port, restart policy, Docker socket or production
mount. It is an independent Compose entrypoint, NOT an overlay to activate alongside
`compose.yaml`. The bind directory must be created explicitly and exclusively before
socket-init. The three selected service declarations are explicit here: Compose
`extends` also evaluates unused TLS variables, so it cannot remove those obsolete
prerequisites. Images, limits, HBA and service commands remain the certified ones.
The base declaration is preserved, and no TLS image/path placeholder is required by
the tunnel entrypoint. The bind directory must be created explicitly before
socket-init; missing paths fail instead of being auto-created. The certificate proxy
is pinned to Canonical's Squid 7.2 image and admits only CONNECT to
`www.googleapis.com:443`, rejecting direct IPs, private destinations and plain HTTP.
TLS is verified by the existing client, never intercepted. The proxy has two
exclusive bridges because it alone must reach both core and public certificates;
IP forwarding is disabled and it has no NET_ADMIN capability. `isolation.nft` is a
NEW scoped table: it drops traffic from both new bridges to host services, confines
the core to proxy port3128, and confines proxy egress to public HTTPS and the
dedicated public DNS resolver. It does not flush or replace existing rules. The
proxy ACL further restricts the HTTPS destination; CONNECT does not filter encrypted
URL paths. Fixed bridge names are interface identifiers, not static IP assignments,
and must pass collision checks before creation.
Core DNS resolves only Docker's internal proxy alias; other names are sent to its
own unused loopback resolver, preventing fallback to the host's production DNS.

An internal bridge alone is not isolation evidence. Apply the prepared nft table
BEFORE starting any M2 container and prove packet enforcement in the authorized
window. `cloudflared.service.example` separately constrains the new host process
with DynamicUser, credential-file loading, read-only socket access and cgroup IP
allowlists for Cloudflare edges/DNS. Actual kernel BPF enforcement and socket
permissions must be proven; unsupported controls block activation. Copy only the
dedicated `resolv.conf.example` into its private mount namespace, never over the
host resolver. No network policy or unit is applied by preparation.
Import the certified archive only after checking its checksum
and image config/source labels; core uses `pull_policy: never` to prevent substitution.

Communication matrix (all mandatory except the deliberately unused local TLS front):

| Initiator | Destination | Protocol | Authority / boundary |
|---|---|---|---|
| Android lab | dedicated Cloudflare hostname | HTTPS 443 | source WAF + existing Google/session/OWNER checks |
| dedicated cloudflared | Cloudflare edge | TLS tunnel TCP 7844 | unique tunnel token; no inbound host port |
| cloudflared | M2 core | Unix HTTP socket | dedicated directory/group; API routes only |
| core | M2 database | Unix PostgreSQL socket | existing SCRAM/runtime roles |
| core | approved certificate proxy | HTTP CONNECT | only www.googleapis.com:443; deny host/private destinations |

No L2 identity, dedicated/static IP or VLAN is needed. Core/proxy share the internal
lab bridge; only the proxy joins the separate egress bridge. Existing host cloudflared
is reused as a binary in a NEW process; productive connectors are untouched. No
additional credential is required on Android for Cloudflare. A signed native
ClientSession remains necessary regardless of successful network reachability.

Official references: [Unix origin support](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/routing-to-tunnel/protocols/),
[tunnel egress](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/configure-tunnels/tunnel-with-firewall/),
[source restriction](https://developers.cloudflare.com/waf/custom-rules/use-cases/site-admin-only-known-ips/).

## Physical APK sequence

Keep #104's certified source and existing coordinator/clients. Compile on an
authorized worker with `:app:testLabUnitTest :app:assembleLab`, supplying only
`labAttentionRouterBaseUrl` and `labGoogleWebClientId` for onboarding. Explicitly
empty `attentionRouterBaseUrl`, `googleWebClientId`, `labMemoryScopeRef`. The current
Governance CI artifact intentionally has *all* these fields empty: it is a source
certificate, not an operational onboarding APK. Never use the productive
`signed-debug-apk.yml`, its signer/secrets or Firebase publication to fill this gap.

Sign the configured APK with the dedicated lab key using `apksigner` and a password
file reference; verify signature, SHA256, `.lab` package, version and configuration
receipt. Keep private key custody separate from untrusted build code. After legitimate
Google/bootstrap/session enrollment, use existing `register_scope` administratively
for the actual OWNER/tenant, then build the scoped APK with the same key/package and
a greater versionCode. No fabricated token/session/scope, no authentication bypass,
no installation or endpoint activation is performed by preparation.

Live continuity: unchanged, contextual read requests only. Historical acceleration:
synthetic fixtures only; real history intentionally excluded from this experiment.
No network placement is activated. Reversal of preparation means retaining
private material safely and not activating it; no existing service is affected.
