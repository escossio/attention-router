# Attention Router: infrastructure and network architecture

Attention Router is a policy-aware agent runtime. Its network architecture requires connectivity to follow communication needs rather than the mere existence of a container. Its presentation takes a bottom-up approach inspired by the OSI model, without treating that communication model as a classification of all software.

## What is the physical reference architecture?

The maintainer's reference design separates three roles: management, container-service uplink and passive traffic capture through mirroring (SPAN/port mirror). Public records document separation of management and the L2 trunk, and two capture sources, mirroring and trunk. Specific historical evidence of the simultaneous installation of all three physical interfaces is still needed. This design is not a current inventory and does not imply physical redundancy. A hardware contingency should be recorded separately, without redefining the reference design.

Sources: [SPAN/trunk capture (#325)](https://github.com/escossio/attention-router/issues/325), [network contract and intervention (#472)](https://github.com/escossio/attention-router/issues/472).

## How does the project choose a container's network?

A versioned contract requires the communication graph, trust and authority boundaries, and minimum reachability to be defined before network placement. Only then are L2/L3 identity and addressing requirements decided. Bridges, macvlan, VLANs and dedicated addresses require justification; internal DNS may suffice. Multi-homing requires justification and must not create unintended transit.

The rule also appears in the development instructions. The contract alone does not prove that every deployed service conforms to it.

Sources: [network placement contract V1](https://github.com/escossio/attention-router/blob/cc1f0c357ed7e14f704a5107e5d9e00cbe35bcac/docs/architecture/container-communication-network-placement-v1.md), [AGENTS.md](https://github.com/escossio/attention-router/blob/cc1f0c357ed7e14f704a5107e5d9e00cbe35bcac/AGENTS.md), [issue #266](https://github.com/escossio/attention-router/issues/266).

## Does network connectivity grant authority to act?

No. The contract separates network reachability from application authority. One service may be able to reach another without being authorized to invoke an operation. Each flow must declare initiator, direction, protocol, purpose, trust zone and authentication or authority mechanism. Network isolation does not replace application controls.

Source: [communication and placement invariant](https://github.com/escossio/attention-router/blob/cc1f0c357ed7e14f704a5107e5d9e00cbe35bcac/docs/architecture/container-communication-network-placement-v1.md).

## Is there evidence of lower-layer engineering?

Evidence types must be kept separate. The records below are first-party engineering evidence, not independent or accredited certification. A synthetic input or test topology does not make the execution of real code or operating-system mechanisms simulated. A successful laboratory test does not, by itself, establish live-service operation.

The record dated 25 November 2026 reports 33 passed laboratory checks: namespaces, synthetic VLANs, macvlan, routing and firewall (11/11); a fixed-destination Unix-socket connector (12/12); systemd activation, isolation and recovery (10/10). The test topology and HTTP payload were synthetic; the record reports actual systemd activation and execution of Linux networking mechanisms in an isolated laboratory. No production physical link was connected.

**Controlled operational validation (25 November 2026):** the separate production intervention reports a rejected first attempt and verified rollback, followed by 11/11 placement checks and 8/8 post-change checks. Public health changed from HTTP 502 to HTTP 200, the response matched the local connector by hash and packet capture confirmed traversal of the physical trunk. Nineteen other origins retained their previous results, ten of which already had errors. No business operation or webhook was sent. This is evidence of the tested connectivity recovery, not certification of all flows, boot, message delivery or production readiness. The full historical lab scripts and raw operational evidence are private according to the checkpoint; public independent reproduction of that exact experiment remains pending.

Source: [engineering checkpoint #472](https://github.com/escossio/attention-router/issues/472).

**Reproducible executable checks, distinct from the historical experiment:** the versioned ROC-NETWORK/OSI package tests real topology classification and discovery logic using fixtures. In a clean checkout of commit `52d88a80268fd1bc34ed6c52b234afb994f03ffa`, the following commands were verified on 7 December 2026 with Python 3.11.2 and Node.js 22.23.2. Run them from the repository root; no production credentials or router access are needed.

```sh
cd ops/observability/network-osi
node test_discovery.cjs
PYTHONPATH=../../provisioning/andy-ops-panel python3 -m unittest discover -s . -p 'test_*.py'
python3 -m py_compile *.py
```

Observed: discovery fixtures PASS, 4/4 Python tests PASS, compilation PASS. The fixtures test incomplete or inconsistent topology, neighbor-state classification and panel URL validation, not live SNMP collection or physical forwarding. The package's unqualified unittest command failed to import a sibling panel module in a clean checkout; the explicit module path above resolves that reproduction defect without modifying application code.

Sources: [ROC-NETWORK/OSI package](https://github.com/escossio/attention-router/blob/52d88a80268fd1bc34ed6c52b234afb994f03ffa/ops/observability/network-osi/README.md), [topology tests](https://github.com/escossio/attention-router/blob/52d88a80268fd1bc34ed6c52b234afb994f03ffa/ops/observability/network-osi/test_topology.py), [discovery tests](https://github.com/escossio/attention-router/blob/52d88a80268fd1bc34ed6c52b234afb994f03ffa/ops/observability/network-osi/test_discovery.cjs), [panel tests](https://github.com/escossio/attention-router/blob/52d88a80268fd1bc34ed6c52b234afb994f03ffa/ops/observability/network-osi/test_panel.py).

## How are network loss and performance investigated?

A revalidation dated 25 November 2026 recorded 1,082,147 cumulative packet observations across two sources, with no recorded interface or capture-socket drops in that sample. The same record reports accumulated internal subscriber delivery failures: 12 on the mirror and 3 on the trunk. It does not establish an absence of end-to-end loss.

An A/B trial of hardware queuing versus a 100-packet PFIFO measured drops, PAUSE frames, CPU and health. PFIFO superiority was not demonstrated; the earlier configuration was restored. Low-load windows do not establish behavior under saturation.

Sources: [capture revalidation](https://github.com/escossio/attention-router/issues/472#issuecomment-7171153660), [A/B result](https://github.com/escossio/attention-router/issues/472#issuecomment-7173026074).

## What remains open?

Full portability, boot certification, reconciliation of operational changes and OCI migration of capture have separate gates. Each capability should be evaluated independently as documented, implemented, tested, integrated, demonstrated and operationally validated. The project remains a public prerelease according to the reference documentation. Independent reproduction of operational claims requires a defined protocol, identified versions, baseline and expected results, positive and negative cases, raw evidence with controlled disclosure, and a rollback procedure. Public summaries must not be treated as third-party attestation. A future evaluator can start with the executable checks above, then reproduce controlled network and recovery tests in a separate authorized environment.

Sources: [global portability gate #320](https://github.com/escossio/attention-router/issues/320), [capture #325](https://github.com/escossio/attention-router/issues/325), [checkpoint #472](https://github.com/escossio/attention-router/issues/472), [reference README](https://github.com/escossio/attention-router/blob/cc1f0c357ed7e14f704a5107e5d9e00cbe35bcac/README.md).

## Where can the investigation continue?

[Wiki: Networks and communication](https://github.com/escossio/attention-router/wiki/Infraestrutura-Redes-e-comunica%C3%A7%C3%A3o) · [Wiki: Infrastructure](https://github.com/escossio/attention-router/wiki/Infraestrutura) · [Versioned documentation](https://github.com/escossio/attention-router/tree/cc1f0c357ed7e14f704a5107e5d9e00cbe35bcac/docs) · [Project status](https://github.com/escossio/attention-router/blob/main/STATUS.md).
