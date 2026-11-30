# Existing Andy maintenance: integrated acceptance

This contract follows #428, decision comment7255499137. It does not authorize
another production window. The four previous attempts and their reconciliations
remain immutable evidence. In particular, no exact failure condition was retained
at the fourth refusal: a residual PostgreSQL connection is a hypothesis, not an
established cause.

## Failure evidence

The origin must preserve a private, durable refusal receipt before recovery can
change the observed state. Bind it to the operation, phase, substep, attempt,
manifest/package and authorization. Only explicit guard codes, bounded counters,
timestamps, process results, observed states and hashed identities are allowed.
Never retain arbitrary exception strings, arguments, raw stdout/stderr, database
URLs, source content or credentials in this receipt.

The intervention and window executors verify the receipt's fixed location,
private metadata, bytes/hash and attempt binding before propagating its
reference. Missing, invalid or unwritable evidence is an explicit refusal, not
permission to continue or an invented explanation of the original failure.
`FAILED`, `UNCONFIRMED` and `UNCERTAIN` retain their existing meanings. No failure
receipt can substitute for a success receipt, reopen a journal, repeat a signal,
reset a claim or release maintenance.

## Required composed proof

Use the existing distributed CI workers, corresponding immutable images and
security profiles, and a disposable PostgreSQL database containing only synthetic
fixtures. Run the shared operational transition mechanism, with real Docker
inspection, process signals, connections and generated overlays:

1. Freeze all seven writers and establish initial database/instance custody.
2. Send the bound INT to the legacy worker; verify exit130, identity and the real
   closure of its PostgreSQL connections while the six peers remain frozen.
3. Establish intermediate custody before sending TERM to any peer.
4. Terminate the remaining writers and establish final custody.
5. Install the generated overlays and dedicated group, verify the corresponding
   profiles, register the complete participant roster, drain and acquire the hold.

Inject representative real refusal conditions. The original reason and counters
must reach the final diagnostic journal without secret disclosure, additional
signals after refusal, schema changes or a false success. Persistence and
propagation errors must also fail closed. Snapshot simulations and isolated
component tests remain useful regression evidence but do not replace this proof.

Any CI-only authorization fixture must be explicitly identified as synthetic;
it cannot produce a production authorization or bypass the production CLI's
GitHub verifier. Preserve source/image/profile hashes, the exact commit, stage
results, negative-case receipts and cleanup evidence. Reuse completed evidence
only for its actual source and artifact scope.

## Disposable network boundary

| Initiator | Destination | Required flow | Authority | Boundary |
| --- | --- | --- | --- | --- |
| Seven fixture writers | Disposable PostgreSQL | TCP5432 | Synthetic database identity | Internal CI-only network |
| CI controller | Existing CI Docker daemon | Local Docker API | Existing worker admission/lock | CI host only |

The writers use their real entrypoints and corresponding UID, capability and
isolation profiles. Do not mount production data, configurations or secrets.
No provider, application-client or production database connection is required.
Use dynamic service discovery within the disposable network: no static IP,
dedicated routable address, new VLAN or L2 identity is required. Remove only the
fixture-owned containers/network/volumes and release worker admission afterward.

If a connection-lifetime condition is reproduced, preserve the refused execution
and demonstrate its mechanism before proposing a bounded correction. No blind
retry, tolerance of unknown/busy clients or claims, or reduction of custody is
part of this contract. A positive integrated proof, diagnosable negative paths,
exact-commit certification and a new explicit owner authorization are separate
requirements before another production window.
