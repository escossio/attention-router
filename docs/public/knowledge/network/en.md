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

The record dated 25 November 2026 reports 33 passed laboratory checks: namespaces, synthetic VLANs, macvlan, routing and firewall (11/11); a fixed-destination Unix-socket connector (12/12); systemd activation, isolation and recovery (10/10). During a later controlled intervention, public health changed from HTTP 502 to HTTP 200 and packet capture confirmed traversal of the trunk. An earlier attempt was rolled back. The record does not certify all flows, boot, or message delivery.

Source: [engineering checkpoint #472](https://github.com/escossio/attention-router/issues/472).

## How are network loss and performance investigated?

A revalidation dated 25 November 2026 recorded 1,082,147 cumulative packet observations across two sources, with no recorded interface or capture-socket drops in that sample. The same record reports accumulated internal subscriber delivery failures: 12 on the mirror and 3 on the trunk. It does not establish an absence of end-to-end loss.

An A/B trial of hardware queuing versus a 100-packet PFIFO measured drops, PAUSE frames, CPU and health. PFIFO superiority was not demonstrated; the earlier configuration was restored. Low-load windows do not establish behavior under saturation.

Sources: [capture revalidation](https://github.com/escossio/attention-router/issues/472#issuecomment-7171153660), [A/B result](https://github.com/escossio/attention-router/issues/472#issuecomment-7173026074).

## What remains open?

Full portability, boot certification, reconciliation of operational changes and OCI migration of capture have separate gates. Each capability should be evaluated independently as documented, implemented, tested, integrated, demonstrated and operationally validated. The project remains a public prerelease according to the reference documentation.

Sources: [global portability gate #320](https://github.com/escossio/attention-router/issues/320), [capture #325](https://github.com/escossio/attention-router/issues/325), [checkpoint #472](https://github.com/escossio/attention-router/issues/472), [reference README](https://github.com/escossio/attention-router/blob/cc1f0c357ed7e14f704a5107e5d9e00cbe35bcac/README.md).

## Where can the investigation continue?

[Wiki: Networks and communication](https://github.com/escossio/attention-router/wiki/Infraestrutura-Redes-e-comunica%C3%A7%C3%A3o) · [Wiki: Infrastructure](https://github.com/escossio/attention-router/wiki/Infraestrutura) · [Versioned documentation](https://github.com/escossio/attention-router/tree/cc1f0c357ed7e14f704a5107e5d9e00cbe35bcac/docs) · [Project status](https://github.com/escossio/attention-router/blob/main/STATUS.md).
