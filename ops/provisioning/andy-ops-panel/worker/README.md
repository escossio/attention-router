# Restricted worker snapshot (COMPUTE #525)

This is the existing CI04 staging forced-command collector, not a second
collector or scheduler. It projects the existing protocol: kernel boot
identity (internal only), CPU counters, memory, optional temperature and
allowlisted CI task fields. It accepts only the exact bytes of
`server.REMOTE_SNAPSHOT`, including whitespace and final newline, via
`SSH_ORIGINAL_COMMAND`; it never evaluates that input. A change in the
literal requires an explicit digest update and revalidation of the worker
artifact. The fixed metrics prefix runs with a restricted environment;
process scanning is limited to the existing `andy-ci` worker account.
No arbitrary argument or process output is emitted. The existing snapshot
parser removes boot identity before publication. Lack of an observed task
is not certification of worker idleness, workload eligibility or provenance;
ps exit 1 may mean no matching processes and does not establish scheduler
state. The wrapper does not grant sudo, execute builds or launch a listener.

## Private preparation and publication gate

Use the approved revision only. On the independently identified worker,
verify the existing CI account and independently pinned host key; create a
dedicated locked-password collector account without supplementary groups
or sudo using the authorized administrative channel. Keep the account's
home, .ssh, authorized_keys and installed wrapper root-owned and not writable
by the collector. Install only the reviewed `restricted_snapshot.py` (0755)
outside any web-served root, with Python 3 available; verify byte equality
and SHA-256 with the reviewed Git blob. The file is deliberately not copied
or installed by MGMT's installer.

Generate a dedicated key for this collector on the control plane; private
key 0600 in private directory 0700. The account's sole authorized key must
have OpenSSH options `restrict,command="<absolute-reviewed-wrapper-path>"`.
No administrative/CI key reuse. Verify the account cannot use sudo and
arbitrary commands, shell, PTY or direct forwarding are denied; no global
SSHD/ACL changes. Use a separate staging SSH config initially, with a single
private alias and independently verified known_hosts. Example (placeholders
only, never paste actual values in Git):

    Host <private-alias>
        HostName <independently-verified-host>
        User <dedicated-collector-account>
        IdentityFile <private-key-path>
        UserKnownHostsFile <private-pin-file>
        GlobalKnownHostsFile /dev/null
        StrictHostKeyChecking yes
        BatchMode yes
        IdentitiesOnly yes
        RequestTTY no
        ForwardAgent no
        ForwardX11 no
        ClearAllForwardings yes

Under the actual MGMT service identity, prove 3/3 valid snapshots using the
exact server request, distinct observed boot identity from other configured
nodes, and negative command/PTY/forwarding tests. Keep the evidence and
private config outside Git and the served directory; record only sanitized
results and hashes. Never start CI workloads merely to force a RUNNING
sample. Set ANDY_OPS_CI04_HOST (or ANDY_OPS_CI01_HOST once its own identity
and access are approved) only in a separately approved MGMT rollout.
Unconfigured nodes remain UNKNOWN; no legacy default for CI01.

Before rollout, record hashes, capture and verify backup/restore of the
specific assets, config and existing account material, if any. Preserve
the protected MGMT origin, control plane, scheduler and other worker
aliases. To reverse staging, disable only its dedicated authorized key;
after confirming identity and no use, remove only the newly created account,
wrapper and staging material, retaining evidence under approved private
custody. For a deployed update, restore exact previous reviewed assets and
private configuration, restart only MGMT in the approved rollback window
and recheck authenticated health and unauthenticated denial. No deployment
or account change is authorized by this guide alone.
