# Project status

## CI recovery R3 candidate · 2026-12-25

R2 candidate `f2697d8` is extended with a bounded operator disposition helper,
publisher singleton exclusion, and PostgreSQL cleanup failure signaling.
An isolated signal probe also found that TERM could produce a PASS receipt;
the runner now exits with rc 130/143 before EXIT cleanup, preserving FAIL.
The helper is dry-run by default and cannot publish or dispatch. Live rollout
requires a drained window, consistent backups, isolated replay, exact hashes,
and verification of the current GitHub checks. Interrupted attempts without
complete proof remain `UNRECONCILED`; no historical PASS is inferred.

## Lote A offline #428 · 2026-11-30

NO_GO para validação operacional integrada: RC-001 continua impedindo o ensaio
nativo integral de parada e retomada neste canal; não houve tentativa de
reproduzir ou redirecionar a chamada recusada. Checkpoints CI02/CI03 de backup,
Worker, Vector, ingresso e composição de banco preservados sem repetição.
Checkout/base, hashes, desenho do ensaio independente, resultados, limpeza e
pendências no [manifesto](docs/operations/offline-lot-a-evidence-20261130.md).
Nenhuma mutação produtiva, de CI ou configuração PostgreSQL; alterações
concorrentes e checkpoints anteriores preservados. Certificação GitHub-first
depende de prova integral permitida e executor offline completo.

## Retomada offline #428 · 2026-11-29

A decisão 7257812771 aceita indisponibilidade planejada e retira MAESTRO do
critério funcional. A prova CI03 7257918331 confirmou exclusividade do banco,
0067→0072, papéis/RLS, autoridade e recuperação explícita apenas em fixture.
O contrato e a sequência pendente estão em
`docs/operations/existing-offline-transition.md`. Primeira versão do núcleo
executável CI03 em `ops/context-canary/execute_offline_database.py` reutiliza a
primitiva comprovada, journal fsync, preflight V2 e fases ordenadas; quatro
testes dirigidos PASS no CI03. O adaptador de custódia/backup e o verificador
GitHub V2 ainda precisam vincular evidência real ao núcleo; a interface de
callbacks sintéticos não constitui autorização produtiva. Executor offline integrado,
custódia dos escritores, retomada dos contêineres/API e compatibilidade real
com APK permanecem sem prova. As 17 alterações anteriores, quatro journals,
quarentena e APKs foram preservados; nenhuma operação produtiva ocorreu.

## Directed worker shutdown correction · #428 · 2026-11-29

Based on main9547d89 and the completed legacy SIGINT proof (comment7248664912).
An explicit, sealed legacy instance profile binds INT/exit130 to source, image,
configuration, process lifetime, sent signal and authorized attempt. All writers
freeze before custody; the worker stops first and peers remain frozen until a
fresh custody proof. Future worker and generated overlays drain cooperatively
on TERM, close new admission and join the optional backfill thread. Timeout,
restart, identity drift, new claims and incomplete shutdown refuse promotion.

114 directed regressions pass (including existing closed-admission and disabled
backfill fixtures adapted to the explicit shutdown controller), including a red/green signal-during-wait-lock
regression: the shutdown condition uses an RLock to prevent handler reentry deadlock. CI01 Docker PID1 proofs for current source and
actual sealed legacy overlay pass: TERM exit0, joined backfill, zero admissions
with the gate closed, no restart or forced kill. Final SHA governance remains
pending until the new PR checks finish. The previous FAILED/UNCERTAIN journal,
completed quarantine and APK263322337 remain unchanged. No new operational
intervention, database change, merge or APK publication is authorized here.

## Owner direct text candidate · #479 · 2026-11-28

The active OWNER self-chat binding is resolved. Its existing authenticated ingress
receipts are the source; ordinary from_me observations and third-party chats are
excluded. Typed `owner_direct_text` consent reuses existing scope/decision tables,
ClientSession authority and the StagedDelivery final fence. No media artifacts,
conversation segments or revisions are invented; source versions are content seals.

The existing API has a default-OFF composition hook using its ClientSessionService.
It preserves canary/schema/role/loopback guards and uses no embedding provider.
Twenty-three short synthetic retrieval tests pass locally. Recognizable key
material is refused without echo or substitution by older text. The disposable
PostgreSQL round at bee8aa3 passed all 831 tests, including authenticated
scope enrollment/grant/query and last-mile revocation/edit refusal. Its Python
round exposed one missing-scope regression (3798 passed); the minimal fix restores
the existing unavailable-scope guard before purpose validation. Certification of
each subsequent exact SHA is tracked in draft PR #484 and issue #479; these
historical results do not certify a newer commit or production operation.

Production data, grants, services, M0 and history remain unchanged. G3 stays
NO_GO; G6 pending. Operational consent/schema/fence prerequisites are unmet;
no route was activated and no app was installed. The Android #104 candidate
already reuses the existing app session/origin and accepts response contract 2.

## Pré-voo CI pós-merge · #428

Validação autenticada do App e do vínculo PR/commit nos dois publishers, com pré-voo somente leitura. Uma integração futura preserva a árvore do head certificado. Ativação requer novo pacote autorizado.

## WhatsApp inbound media and visitor PTT modality, PR #398 (13/11/2026)

- Commit d5c414b pins whatsapp-web.js 1.34.8, verifies inbound media-cache resolution and outbound media-ID compatibility and repairs non-root transport image file permissions.
- Commit 2ced65c permits explicitly gated visitor voice mirroring: an eligible voice inbound can use STT, TTS and one PTT outbox; ordinary text inbound stays text. The visitor-only guard, TTS and auto-send are prerequisites, and the rollout flag defaults to disabled.
- The exact patch head passed twelve GitHub checks (including CodeQL and distributed PostgreSQL), plus directed local tests. The operational Worker, Transport and API revisions are independently pinned and checked; they are not necessarily identical.
- A controlled AGT reboot on 13/11 demonstrated autonomous recovery of Browser, Transport, Observer, Worker, API, PostgreSQL and MAESTRO, with BOOT_CONVERGENCE=PASS and reconciliation status=ok. This is boot certification, **not** proof of real text/voice delivery.
- Owner automatic responses stayed paused (automatic_responses_enabled=false, observed revision 65). No live text/PTT canary, pairing, logout, tenant-policy change, replay or outbound send was authorized by this certification.
- See [voice modality acceptance and provenance](docs/operations/whatsapp-voice-modality-20261113.md). Historical import remains outside this change; ingress cursor and delivery/outbox semantics stay unchanged.


## WhatsApp direct identity and PTT media candidate (20/10/2026 UTC)

- Branch `fix/whatsapp-direct-identity-ptt-media-pass22` adds one server-owned `[Andy • IA]` label to eligible direct replies, including bound actors and continuations; TTS strips that leading label from speech input while retaining the labelled snapshot and its hash for delivery integrity.
- The pinned `whatsapp-web.js` 1.34.7 build removes media model `__x_id` from the composed outgoing message. The build patch checks the exact dependency version and source anchor, and fails closed on drift. No production deployment, replay, reconciliation or live send is part of this candidate.
- Synthetic targeted tests and Transport package checks passed locally/on CI01. The first CI03 sweep passed 642 PostgreSQL cases and found five stale assertions expecting an unlabeled direct response; those assertions now reflect the new contract and the final SHA requires a fresh distributed gate. The failed production PTT stays AMBIGUOUS.

## PASSADA 21A — correção local de constraint TTS (20/10/2026 UTC)

- Branch isolada sobre `a7db17e5dd791e27b232ec0f4f0ed5d8a9dbda20`, sem commit, push, PR, deploy ou acesso produtivo. Migration 0061 e modelo alinham unicidade do efeito principal e no máximo um áudio complementar vinculado ao mesmo intent; nenhum dado histórico é alterado.
- Derivação TTS e Worker passam a conter exceções de banco sem repetir texto; First Contact mantém ACK autenticado >= 2 antes de áudio. Flags automáticas permanecem desligadas por padrão.
- Testes locais direcionados: 4 PASS (SQLite); Ruff, compileall e diff-check PASS. Gate PostgreSQL real foi criado para CI descartável, mas está pendente porque esta passada proíbe publicar um SHA. Ver [reparo da constraint](docs/architecture/first-contact-tts-constraint-repair.md).

## PASSADA 19 — implementação local em validação (19/10/2026 UTC)

- Worktree isolada `feat/andy-first-contact-dual-tts-pass19`: áudio complementar opt-in ligado apenas a novos efeitos de texto, com chave `execution:<id>:audio`, derivação do snapshot aprovado e dependência do texto `DONE`; INTRODUCE também exige confirmação autenticada ACK >= 2 do texto. Voz inbound legada preservada; repetição textual consulta o efeito de texto. Nenhum envio, provider live, deploy, push ou banco produtivo.
- Intents sintéticas de plataforma excluídas porque seu orçamento de efeito atual é único. `compileall` e `git diff --check` passaram; pytest/ruff disponíveis via venv existente; 123 testes direcionados e Ruff PASS em 19/10/2026, portanto os testes sintéticos novos ainda não foram executados. Gate PostgreSQL fica para CI distribuído do orquestrador após publicação autorizada.

## Andy — homologação pré-promoção #380 (18/10/2026 UTC)

- Operador aprovou homologação completa e artefatos de promoção; publicação, autonomia, policy, default e recriação produtivos continuam proibidos até aprovação final. Nenhuma mutação produtiva nesta etapa.
- Pacote v2 implementa guard opt-in/marcador persistido: visitante externo direto, unknown, sem binding ativo; candidato general/publicado e íntegro, policy somente textual, sem capacidades/disclosures/contexto privado. Histórico exige prova do contrato público; startup recusa flag sem default e last mile relê autoridade alterada por outra sessão. Imagem viva ainda não contém esses controles.
- Caminho administrativo local revisado com snapshot/CAS/aprovação e rollback: ensaio completo reservado ao PostgreSQL descartável nos workers. CLI prepare real comprovada no host em RR/READ ONLY/timeout, independente do Worker, sem criar registros. Snapshot atualizado confirmou cinco overlays Compose + um env preservados; nenhum compose up/build/load de imagem no AGT.
- Baseline vivo4d06e4d integrado por merge exato7c3ead4, preservando grupos/0058 ainda fora da main; não incorporado HEAD posterior da PR333. Diff de runtime contra4d limita-se a config.py, decision_pipeline.py, execution.py, voice_tts.py e auditoria de tenant em repository.py. Único conflito foi parser de teste SDK, preservando fix já validado da #380.
- Certificação anterior 478f644 permanece apenas evidência histórica. SHA final desta fase requer todos os checks novos, incluindo PostgreSQL e composição/rollback; GO/NO-GO ainda em preparação.
- Validação efetiva READ ONLY confirmou tenant ativo e igualdade Transport/entrada/policy, versão/checksum da policy íntegros e capacidades/disclosures vazios. DB vivo está em0059 MAESTRO: nenhuma migração faz parte deste rollout. Manifesto v2 inclui marcador persistido text-only-v1; targeted local do harness/matriz/preflight41 PASS em5,06s. Revisão administrativa fecha recuperação de recibo após commit antes da certificação distribuída.
- Fechamento pré-CI:154 testes direcionados PASS17,97s (SQLite/fakes), Ruff/diff/node syntax PASS;77 casos PostgreSQL coletados no discovery oficial, sem executá-los no AGT. CLI local ensaia createOBSERVE/activateAUTO/policy/default/rollback, journal durable+reconcileRR READONLY, CAS e concorrência. Helper composição27PASS; preserva cinco overlays+env e limita delta a imagem, default/guard e dois metadados de SHA, com rollback exato. Procedimento exige parar somente Worker antes de publicar e reverter publicação/policy antes de subir imagem antiga. Aprovação final ainda necessária; ledger na PR/issue vinculará todos os checks ao HEAD certificado.
- Perfil PostgreSQL do SHA intermediário3db277f:534 PASS/6 FAIL por fixtures que tentavam UPDATE imutável ou omitiam FK. Corrigidas por INSERT de novas versões/ponteiros e prova da rejeição pelo trigger em savepoint; triggers ativos, nenhum skip. Nova certificação integral obrigatória no HEAD, sem herdar os dez checks verdes desse SHA.
- Revisão final adicionou restrição de saída textual: voz transcrita de visitante produz text outbox, sem TTS; marcador da versão registrada protege mesmo após perda da flag/troca de ponteiro. Voz legada preservada. Imagem do novo gate deve passar smoke/export/import classic em CI e receber pin do config digest: Docker29/OCI e Docker26/classic usam IDs diferentes. Laboratório descartável26.1.4 comprova formato, sem alegar daemon binariamente igual ao AGT26.1.5. Procedimento renova leases/outboxes antes da parada; artefato/ledger final e GO ficam na PR/issue e checkpoint privado.
- Fechamento das correções:156 targeted PASS21,42s; Ruff/diff PASS;79 casos PostgreSQL específicos coletados em0,63s. Nenhuma suíte pesada/PG executada no AGT. Esses resultados não substituem os checks integrais distribuídos do HEAD definitivo.

## Andy sem resposta — investigação forense #376 (18/10/2026 UTC)

- Branch isolada sobre `main` `078dd742`; produção preservada. PRs #375/#377/#378/#379 continuam OPEN/DRAFT, sem merge. Worker vivo é `4d06e4d`, API é `d5a36d5`; versões foram verificadas separadamente.
- Consultas read-only confirmaram 50 respostas automáticas DONE para sete identificadores WhatsApp sem binding individual (06–20/set), todas via Agent SDK e blueprint padrão de domínio food_service. Confirma atendimento além do único contato de outubro; não prova universalidade nem adequação do blueprint histórico.
- Os oito DONE de 03–05/out também usaram Agent SDK e o blueprint food_service, com binding explícito. Último DONE: 05/out 15:03:01 UTC. O primeiro CONVERSATION_BLUEPRINT_UNCONFIGURED retido é 25/set 11:39:19 UTC; alarme de 15/out não data a regressão. Inspects originais confirmaram perda do default na reconstrução de 24/set, conforme AFO-004. Óbito do Worker anterior: 22/set 00:45 UTC (21/set 21:45 Fortaleza).
- Contrafactual com fonte real: 14 casos × 5 revisões, 70 PASS; quatro testes do harness e quatro contratos integrados existentes, 8 PASS. Settings e hashes do Worker vivo confirmados; prefixo de seleção não mudou entre baseline/setembro e runtime atual. SQL agregado versionado foi executado em READ ONLY/timeout3s, sem dados pessoais.
- Relatório causal e plano de recuperação em docs/operations/andy-resurrection-*, [PR draft #380](https://github.com/escossio/attention-router/pull/380). Pacote general/text-only preparado, criação OBSERVE e ativação AUTO_ALLOWED explicitamente sujeita a aprovação; preflight não aplica mudanças. Rodada consolidada curta:41 PASS. A descoberta distribuída só inclui tests/integration/test_postgres*.py: wrapper específico reutiliza17 casos com DB nesse gate, após detectar a lacuna do primeiro SHA81f4231. Certificação exigida no SHA novo; não herdar PASS anterior. Snapshot privado do Worker/composição/env com integridade preparado, nenhuma configuração produtiva alterada.
- A proposta explicita alcance do default/policy em grupos, non-direct e bindings sem ID; não remove gates, não promove visitante a owner nem certifica provedor real. Não há recuperação operacional certificada; publicação/autonomia/default/policy permanecem decisões explícitas do operador.
- Fechamento do diagnóstico: duas respostas vinculadas adicionais em26/set confirmam recuperação parcial anterior ao Android; readiness local READY em18/out09:52Z sem provider chamado. Relatório A–J e pacote revisados independentemente. Os checks e o SHA certificado são mantidos no ledger da PR #380/issue #376; não confundir aprovação do pacote offline com promoção operacional.
- Gate Transport encontrou falha independente no parser npm pack do teste SDK TypeScript. Reaproveitado o commit7d412ff da PR #360 (ainda draft), somente installed-package.mjs; suporta array/keyed-object preservando validações. Syntax/diff PASS, certificação distribuída exigida no novo SHA. Nenhuma mudança funcional da Andy nem SDK runtime.

- 2026-10-07: Andy Ops container observability corrigida em PR #308 (`fix/andy-ops-container-whatsapp-observability-v1`). Runtime live mudou somente em `transport_observability.py`, `app.js`, `index.html`, com backup privado fora do Git; reiniciado somente `andy-ops-panel.service`. API live: Browser container healthy/página 1, Transport READY/CONNECTED/página 1, Observer READY/página 1, `severity=OK`, divergências vazias; UI estática servida atualizada, HTTPS gestão exige autenticação (401 sem credenciais). Containers WhatsApp mantiveram IDs e health. 11 checks verdes no commit de código `95a1c96`; registro documental aguarda checks próprios. Boot/AppArmor permanece follow-up separado.

## WhatsApp container runtime — second cutover PASS, reboot pending

- PR #306 merged as `5e97b6b49d352ac74b2e0434fc06b1fca7ce452f` after all 11 checks passed. The cutover checkout and local Browser/Transport images used that exact merge SHA.
- On 2026-10-07 UTC, the authorized second cutover stopped the eight host-native units, proved exclusive release of their addresses, and verified a fresh stopped-writer backup of profile, spool, media, observer state, unit files and metadata. The old host Chrome Singleton links were removed only after proving their PID and socket listener dead; the four root-owned profile files were adapted after backup.
- Browser started authenticated with QR absent, then passed one real Compose force-recreate on the same persistent profile. The new container logged `SINGLETON_STATE=STALE_REMOVED`, kept one profile writer, CDP, session, VLAN 210 address and IPv4 forwarding off, with zero crash loops. Transport reached healthy/ready/CONNECTED on VLAN 211 with QR absent and zero disconnects; API and Worker reached its status endpoint. Observer reached READY with one connected page and body capture off. TCP Brain captured both VLANs without kernel drops.
- The complete 15-minute soak passed: all three containers remained healthy with zero restarts; seven natural inbound events reached the backend once each with no duplicate IDs, the physical spool and outbox counts stayed at baseline, and ROC Zabbix discovered all three containers with numeric CPU, memory, RX and TX metrics.
- The eight replaced host-native units are inactive, disabled and masked. Their original unit files remain in the private cutover checkpoint for rollback; `andy-transport-compat18103.service` was audited separately and left inactive/disabled. No pairing, logout, outbound test, MikroTik change, new production VLAN/IP or reboot occurred. Reboot certification and definitive historical-file removal require later authorization.

## WhatsApp Browser persistent-profile lifecycle — certified clone, PR candidate

- PR #305 merged as `3cb4aa685e49a0e77cfe66ac5989a5657dadced4` after all 11 checks passed. The first cutover remains rolled back; host-native Browser and Transport are still active.
- Root cause: Chrome's persistent `SingletonLock` stores hostname/PID. The first container start used a clean profile; recreate inherited links naming the old container and Chrome rejected the new hostname. Docker restart may also retain an unbound Singleton socket inode in the container's `/tmp`.
- A separate candidate branch adds stable Browser hostname, a persistent operational `flock`, and a fail-closed guard that classifies clean, active, proven stale and ambiguous Singleton state before Chrome starts. It removes only three validated symlinks after ownership checks; foreign host, live PID/listener, unknown artifacts and concurrent candidate block startup.
- Private stopped-writer profile clone: first start, Docker restart, Compose stop/start, force-recreate, down/up and three additional recreates all passed with CDP, one writer, zero crash loops and IPv4 forwarding off. Second candidate against the same clone failed before Chrome on the operational lock. Transport synthetic start/restart/recreate kept cache and spool writable, rootfs read-only and CDP proxy reachable. Observer synthetic READY survived restart/recreate with body capture off and failed closed when the synthetic page disappeared. No provider, pairing, logout or outbound test was used.
- The single new quarantine file from rollback was inspected read-only: ingress returned HTTP 422 at its timestamp; no matching backend inbound event or interaction was found. Classified `INVALID_PAYLOAD`; file retained without replay/deletion.
- The candidate is awaiting a separate PR and CI; no second live cutover occurred or is authorized in this phase.


## WhatsApp container cutover — rolled back after controlled attempt

- PR #304 merged as `0d141e48f66b33ed03286684cf4bb2985205d788`. The clean candidate checkout was updated to that main SHA; the original legacy workspace was preserved.
- The authorized cutover stopped the host units, verified release of the existing addresses, and took a stopped-writer private profile/spool/media/observer backup with file and metadata checks. Browser and Transport containers reached authenticated/CONNECTED, with QR absent and physical VLAN witnesses. API and Worker reached the Transport.
- The observer exposed a real Puppeteer connection API mismatch; focused fix and test are in open PR #305. After a local observer image update it became healthy with body capture off. Namespace forwarding was disabled live and declared off in Compose on #305.
- Recreating Browser to persist the network setting hit stale Chrome Singleton links and entered a crash loop. The immediate rollback stopped/removed all candidate containers and networks, restored the consistent profile, and restarted all eight host units. Host Browser/Transport are again healthy, CONNECTED, ready and QR absent; no pairing, logout, outbound test, MikroTik change, new production VLAN or new production IP occurred. The 15-minute soak did not complete.
- Outbox counts and duplicate-inbound query match baseline. One new inbound file appeared in spool quarantine during recovery and was preserved for private triage. Candidate fix remains unmerged; no second cutover attempt was made in this window.


## WhatsApp container runtime migration — forensic audit and candidate, no live cutover

- User confirmed there is no formal IPAM or reserved test IP for VLANs 210/211. Physical macvlan test status is `BLOCKED_BY_NO_RESERVED_TEST_IP`; no inferred address will be used. Read-only reconciliation found the production `.2` and `.10` only in their live host namespaces, no matching attachment in 25 Docker networks, and their existing gateways reachable by neighbor state. This does not prove Docker macvlan egress/ingress or exclude an unknown external claimant. Both candidate images are locally available from distributed-worker builds at the certified #302 source SHA. Production remains untouched.
- The corrective PR #304 passed an isolated AGT Browser test against an online profile clone: pinned Chrome 155 started with the opt-in AppArmor policy and versioned seccomp, CDP answered, and profile storage was readable. This proves container/profile format startup, not authenticated session reuse. No provider call was made. The test container/network/policy were removed. Private root-only cutover env files now resolve the real Compose configuration, and rollback dry-run passes; physical macvlan acceptance and IPAM remain unproven. No live unit was stopped.
- PR #302 merged into main as `4bcb03734cc201c803b08f459fe3a25e14b31203` after 11 green checks. AGT live units remain active and Transport remains CONNECTED. Read-only host audit found no installed IPAM or reserved test addresses. A 1.2 GB root-only online profile clone was made solely for compatibility testing; it is not a consistent backup. The isolated clone Browser failed before profile load because AGT AppArmor `docker-default` denied `userns_create`. This corrective branch stages a browser-only Docker-default-derived AppArmor profile permitting that namespace and restores Transport's persistent working directory for `.wwebjs_cache`; no live profile, unit, provider or MikroTik change has occurred. IPAM proof, physical macvlan test and authenticated session reuse remain open gates.
- An isolated August 8 Chromium/LocalAuth pairing lab had a Compose image and QR, but no authenticated production Transport, ingress or outbound; its `--no-sandbox` flag was documented as unsuitable for production. Stage 3.5 proved post-auth attach to official Chrome; Stage 3.8 deliberately promoted host systemd supervision and retired the earlier HA transport. The sanitized public baseline retained the three functional host units. No complete prior Browser + Transport Compose stack has been identified.
- Current AGT Browser, Transport, Xvfb, observer, CDP proxies and network namespace units remain active. The authenticated profile and transport spool are live; the profile must have a single writer. A root-only configuration and metadata checkpoint exists outside Git. No live unit, network, profile, spool, session or provider path has been changed.
- [PR #302](https://github.com/escossio/attention-router/pull/302) stages Browser + Xvfb, Transport and observer containers with private runtime addresses supplied outside Git. The old unit/namespace definitions moved under `RETIRED_HISTORICAL`; a CI guardrail rejects renewed operational references. Static Compose, shell/Python syntax and 14 synthetic observer tests pass locally. A versioned rollback dry-run passed against the private backup and installed units; no rollback action ran. GitHub image builds pass. Offline Chrome startup initially exposed blocked namespace creation under default Docker seccomp, then blocked `chroot`; the candidate uses the Docker 26.1.5 default profile plus allowances for `clone`, `setns`, `unshare` and `chroot`, with no `--no-sandbox`, `SYS_ADMIN` or `seccomp=unconfined`. A disposable CI comparison without seccomp and Chrome sandbox still lacked CDP, so neither restriction alone explained the later startup stall. Adding the standard first-run suppression flags opened CDP and advanced the smoke to Transport. The old offline `/live` assertion was invalid for `about:blank`, which intentionally has no WhatsApp page; it now checks Transport liveness and local CDP proxy without weakening production `/ready`. The distributed Python gate found five old tests pointing at the moved historical package; those contracts now target the historical location and assert the new Compose placement (seven focused tests pass locally). The synthetic offline Browser/CDP, Transport proxy and observer fail-closed smoke passes on the current PR head. IPAM reconciliation, four root-owned profile files, authenticated-profile compatibility and controlled cutover remain pending. This section describes the target, not current production.
- Read-only network audit confirmed Browser and Transport use distinct private VLAN addresses, namespace links and resolver files. The candidate Compose requires separate private DNS addresses and documents the Docker MAC/link change as a physical acceptance gate. No Docker network, interface or route was created.

Updated: 2026-10-07

## ROC Docker inventory consolidation — live rollout, review pending

- Canonical containerized ROC Zabbix now has a dedicated logical Docker Engine host and the versioned control-plane template. Host Agent2 polls through the existing local read-only Docker Unix view; no Docker container IP reachability or LAN route is required.
- The ROC runtime discovered 31 containers (28 running, 3 stopped), 25 networks, 35 attachments and 29 port entries. CPU, memory, RX and TX items have history. Four containers have two network attachments. No real inventory snapshot is committed.
- Grafana datasource `roc-zabbix` returned numeric metrics and the plugin's Zabbix API resource returned text item/history for state, attachment/IP and ports. Explore Text rendering reported `Unknown error`; dashboard display for text remains an explicit follow-up.
- Native Zabbix Docker template polling was disabled after private backup while native Zabbix, its template and history remain intact as legacy/auxiliary. This package records the reproducible ROC path and rollback. No Andy runtime, MikroTik, Docker network or OpenTelemetry component was changed.

Updated: 2026-10-07

## Bootstrap selection standalone model registration — fix candidate

- The standalone stage failure is an import-order defect: its selection model did not register all three foreign-key target tables in `Base.metadata`. The model now imports the tenant, human identity and BootstrapRun model modules explicitly, following the repository's provider authorization precedent. The stage script, migration, API contract and ticket semantics are unchanged.
- A fresh-process regression imports the stage entrypoint without `web.app`, resolves every selection foreign key, flushes one synthetic selection and rolls back while proving zero BootstrapRuns. It reproduced the live `NoReferencedTableError` before the fix and passes afterward. Focused bootstrap/API/schema tests, Ruff and compilation pass locally; distributed PostgreSQL and repository gates remain pending.
- No live code, schema, ticket, history, Android artifact or provider state was changed by this candidate.

Updated: 2026-10-07

## Owner-authenticated WhatsApp bootstrap selection — backend candidate

- A temporary, canary-tenant and owner-bound selection can be staged from private operator files. The staging command validates the five approved indices against the private chat map, stores an expiring opaque ticket, and creates no BootstrapRun.
- The Android-facing read returns only the ticket ID, expiry and bounded display labels. Confirmation requires the existing Client Session, revalidates owner and tenant, then calls the existing Product Bootstrap service. A consumed ticket replays the same run for an identical request.
- No private chat key, personal label, bearer or tenant identifier is committed. No live selection, BootstrapRun, message fetch, deployment or merge has been performed by this candidate. Live continuity is unaffected; historical acceleration remains owner initiated.
- Local compile, Ruff and diff checks passed. The explicit Alembic chain test expects head `0057_bootstrap_selection` and proves its parent is `0056_attention_salience_v0`; the focused schema/API/bootstrap selection passed 29 tests. A fixture truncate omission and 25 old-head assertions were corrected without removing downgrade checks. On the resulting code SHA, all required GitHub checks passed, including distributed Python and 463 distributed PostgreSQL tests without degradation. No production operation was performed.

Updated: 2026-10-07

## WhatsApp history live rollout — rolled back after read-only probe

- The first-owner canary was resolved from the latest valid Client Session and its verified tenant-request challenge, active OWNER membership and active device. The session switches across two tenants were owner-initiated.
- The `#294` merge release `4371ccf59eb2a89ff944be8253c4635d3dd27cb7` was staged and briefly promoted to transport, API and worker with dedicated history HMAC and bounded read-only settings. Transport stayed CONNECTED with its browser PID preserved; API and worker were healthy.
- A signed `GET /internal/history/chats` returned `503 history_read_failed` twice. Missing, invalid and query-tampered HMAC requests were rejected. No chat list, message body, BootstrapRun or archive ingestion was produced. The rollout was stopped and all live configurations, transport release and API/worker images were restored from the timestamped private backup; baseline health passed. The failure needs a separate diagnosis before retrying.
- Read-only diagnosis isolated the failure to `whatsapp-web.js` chat serialization: the current page exposes a serialized last-message key as `$1`, while `getChats()` reads `_serialized` and passes `undefined` to IndexedDB. A transport-only candidate reads minimal chat metadata from the same cached collection without accessing last messages, and fails closed on missing or duplicate IDs. Focused synthetic history tests pass; full certification and any new live rollout remain pending.

Updated: 2026-10-07

## WhatsApp deep historical bootstrap — branch candidate (#255)

- `feat/whatsapp-deep-history-bootstrap-255` starts at `7ec01f3e151e08ca966a97412f449c630763f2e6` and adds bounded, HMAC-authenticated opaque cursor pagination to the read-only local history surface.
- The first page freezes an upper source message ID and a snapshot fingerprint. Restarted reads exclude later appends and fail closed if the anchor or frozen content changes. The Python adapter passes the provider cursor through to the existing durable BootstrapBatch checkpoint. Product creation and worker processing now require an exact canary tenant; the Python history clients require the dedicated history HMAC secret.
- Defaults remain bounded: 100 messages per response, 1,000 per scan, 2 MiB response, 15-second transport timeout. The product budget can span multiple pages and batches. No live configuration, service, database, or real WhatsApp history was changed or read.
- Focused Python/affected API, worker, memory and archive regressions: 59 passed. The full Node transport suite passed 255 tests. The exact-SHA distributed PostgreSQL run passed 463 tests without degradation. Ruff, compileall, generated SDK check, synthetic identity contract and diff check passed. A standalone API/memory test selection exposed an existing model-import-order fixture dependency; the affected selection passed when bootstrap models were collected with it. All required GitHub checks passed on [PR #294](https://github.com/escossio/attention-router/pull/294). Live first-owner proof remains pending separate authorization.

Updated: 2026-10-06

## Channel Sync Deployment V1 — candidate (#265)

- Isolated branch starts at `428f9bd29ba283ac5eb6102d0fcc097fb60ac979`, after #268 IPAM authority passed all checks and merged.
- Dedicated provider-neutral process, static `google.gmail` registry, independent adapter schedule/quarantine and offline CLI config check are implemented. Legacy Gmail scheduler remains unchanged.
- Public provisioning package and YAML contract tests are complete. Compose uses one external dedicated trust zone, no inbound application port, no embedded allocation and default-off Gmail flags. Attachments and historical backfill remain excluded.
- IPAM installation/allocation and physical networking are future operational prerequisites; no live deployment or infrastructure mutation is part of this candidate. The precursor ingress failure remains a frozen follow-up.
- Focused runtime, legacy scheduler, service and provisioning tests: 45 passed. Ruff, focused compilation and diff-check passed; fresh-process config validation performs no network/DB I/O. Review: [PR #269](https://github.com/escossio/attention-router/pull/269). Its current-head GitHub and distributed checks are the authoritative certification record; no heavy suite runs on the control plane.

Updated: 2026-09-30

## Android Client Command Clarification + User Idiolect — physical E2E complete

- PR #176 connected the native Android Client Command channel to the existing Intent Clarification / PendingIntent / User Idiolect pipeline and generalized PendingIntent provenance for Client Command sources.
- PR #181 closed the remaining semantic gap: when semantic owner-control is enabled, `NOT_CONTROL_COMMAND` receives one candidate-builder pass before falling through to `GENERAL_TASK_PENDING`.
- Live backend proof ran at `6b2aa7325ef57e3e876b62705f5bff725eafbba0` with schema `0050_client_pending_source`.
- Physical Android proof: `pare -> voltar a trabalhar -> clarification -> sim -> canonical resume -> pare -> voltar a trabalhar -> direct canonical resume`.
- The first confirmation projected `USER_CONFIRMED_LANGUAGE / idiolect.pragmatic_mapping`; the repeated expression was reused without a second clarification.
- No new hardcoded alias or executor was added for `voltar a trabalhar`; the existing closed semantic registry remained authoritative.
- This checkpoint does not claim support for `voltar à vida`, executable one-shot reply delay, or closure of Android session/dual-stack resilience.
- Canonical resume state: [Android Client Command Clarification + User Idiolect physical proof](docs/checkpoints/ANDROID_CLIENT_COMMAND_CLARIFICATION_IDIOLECT_E2E_20260923.md).

## Grafana native OTel E2E flow

- Dashboard `roc-e2e-operational` now has a versioned definition, native Tempo canonical/inbound trace views, causal stage status/latency, recent traces, gaps and explicit Span Links. Existing Zabbix panels are preserved.
- A bounded read-only Tempo projection supplies native Grafana tables and automatic latest-trace selection. Physical reference validated: 19 canonical spans + 3 linked inbound spans; browser refresh PASS, WebSocket 101, zero console/DOM errors. No functional OTel component or authority gate changed.

## NETWORK / OSI — finalized with degraded runtime evidence

- Read-only resumption confirmed existing evidence, unchanged ROC container identities/start times, template/host/dashboard and the available NETWORK / OSI tab. Current health and enabled trigger dependencies match the final checkpoint; diff check passes. No repeated discovery, tests, provisioning, runtime changes, commit or push.

- Clean worktree `feat/network-osi-roc` derives from current origin/main `ec215e07ee3f07c26eed0ad4ce4eb5259df92f00`; no commit or push.
- Existing ROC Zabbix 7.4.14 / Grafana 13.2.2 and its Zabbix datasource reused. Native SNMPv3 authPriv, dependent interface/neighbor items and native ICMP checks discover all eight runtime domains. The host's legacy Zabbix was ignored.
- The separately authorized edge attachment preserves the ROC Zabbix server's monitoring network/IP, container identity and start time. No ROC container was recreated or restarted.
- The separate dashboard and authenticated, lazy NETWORK / OSI iframe show L1 UNKNOWN, L2 DEGRADED and L3 FAIL: eight incomplete neighbors, no resolved MAC and no reachable endpoint (100% loss). The declared trunk has carrier, but its association with the real VLAN parent is unverified; individual physical states remain visible.
- Superseded partial definitions and a duplicate ROC network host were disabled with private backups/history preserved. Hierarchical dependencies and parent/topology guards leave one current L2_TOPOLOGY_MISMATCH problem while all downstream failing measurements remain visible.
- Read-only topology snapshots refresh through a separate five-minute timer. No direct Zabbix calls are added to Andy Ops. Only Apache framing headers changed; authentication and existing cookies are preserved. The existing datasource metadata cache is one minute.
- Two SNMP master walks poll counters/neighbors every 30s, plus discovery every 5m; the final capture measured approximately 14 outbound SNMP requests per counter cycle, including engine probes. ICMP and dashboard refresh are 10s; dependent items/browser refresh cause no extra SNMP polling.
- Existing focused parser tests, four topology/panel URL tests, Ruff, compilation and diff checks pass. Final authenticated headless acceptance passes for lazy loading, iframe, both real eight-row tables, degraded state and absence of credential exposure. All dashboard queries returned HTTP 200. Existing E2E dashboard content/hash remains intact.
- No application repair, recreation or manual restart was performed. External physical/bridge state changes and the pre-existing API automatic restart loop are distinguished from this implementation.
- Private checkpoint, inventory, screenshots, credentials and raw evidence remain outside Git. New NETWORK / OSI artifacts contain configurable/synthetic data only.
- Follow-ups only: investigate and recover the actual physical association/runtime in a separately authorized pass; optional cleanup of unused earlier panel files and pre-existing browser warnings/history. No further implementation or tests are planned in this pass.

## Native OpenTelemetry outbound — PR #197

- Python sends only the active `traceparent` outside the unchanged signed body; Node continues it around the real send with the shared configured tracer.
- Offline validation: 156 focused Python tests, 17 Node observability/server tests, compile and Ruff PASS. Integrated coverage proves remote parent, privacy, durable replay and no send span for rejected media. Physical outbound certification remains pending deployment of this candidate.

## Native OpenTelemetry Transport → Ingress — runtime certified

- PR #191 serialized recovery after existing-page attach; PR #192 fixed compatibility with Puppeteer's immutable ESM namespace while preserving canonical-page revalidation and fail-closed authority. Both merged through protected main with all required checks green; #192 passed 444 distributed PostgreSQL tests.
- Runtime source `fedd841bb660f0ff820ae0ff218d55b18e7a3ec8` is READY with native OTel enabled. Internal Ingress remains READY with native OTel on its separately deployed release.
- The initial attach failure was rolled back safely. The corrected rollout preserved the browser PID/session across both attempts and restored connected client and owner authority READY.
- A real inbound canary was delivered and forwarded. Both components exported after the canary through the source-restricted host OTLP edge, and Tempo returned the native traces.
- Direct span-ID checks proved the Transport receive → attempt → remote Ingress chain and the separate canonical message root with its exact Span Link. Andy correlation identity and OTel trace identity remain distinct.
- Native attributes and the complete trace privacy audit PASS. The independent ROC reconstruction bridge remained healthy without restart and produced a recent trace.
- Sampling remains `parentbased_traceidratio` at `1.0`; steady-state policy remains a separate operational decision. Raw evidence is retained privately; the public record is sanitized.
- See [runtime certification, 2026-09-25](docs/observability/NATIVE_OTEL_RUNTIME_CERTIFICATION_20260925.md).

## ClientSession idempotent challenge retry — branch candidate

- A repeated challenge start for the same server-resolved device and exact
  `requested_tenant_id` now returns the same unexpired `PENDING` challenge,
  including its original expiry, instead of failing or invalidating it.
- New `csc_r1_` challenge ids carry 256 bits of random entropy. Challenge bytes
  are reconstructed with domain-separated SHA-256; persistence still keeps the
  challenge digest, and completion still requires the enrolled P-256 signature
  plus current device, Human Identity, membership and tenant authority.
- Different tenant contexts, legacy unrederivable pending rows, digest tampering
  and multiple unexpired rows fail closed. A legacy row becomes replaceable only
  through the existing expiry cleanup.
- Focused evidence: Ruff passed; 42 ClientSession service/core/contract/API tests
  passed; six PostgreSQL tests collect successfully. PostgreSQL concurrency
  execution remains delegated to the exact-SHA distributed gate after publication.
- No API shape, migration, runtime flag, database, deployment or live service
  was changed.

## Andy Ops Live Supervisor V1

- Added a sanitized, reproducible LAN-only operational panel package under `ops/provisioning/andy-ops-panel/`.
- Compute view shows AGT/CI01/CI02/CI03 CPU total + per-core btop-like meters, CPU temperature when exposed, current CI task, elapsed time and recent distributed dispatches.
- Chat/Console view observes the concrete Chat -> Remote Desktop Commander -> AGT channel using the plugin's persistent JSONL tool history and active console descendants; it does not claim to observe ChatGPT UI internals.
- V1 is read-only, has no production database access, and public files contain no private LAN address or credentials.
- Runtime proof completed on the control plane: systemd active, health PASS, live four-node CPU sampling, real hwmon data where available and headless browser render PASS.
- Combined resume state is recorded in `docs/checkpoints/ANDY_OPS_GMAIL_CHECKPOINT_20260921.md`.
- PR #150 (`ops: add Andy Ops live supervisor V1`) is merged into main.

## Artifact Store V1 — merged

- PR #154 / issue #153 fill the byte-storage boundary intentionally left open by Artifact Plane V0.
- Added a provider-neutral ArtifactObjectStore protocol and a local immutable content-addressed backend.
- Physical object paths are tenant scoped through a hashed tenant namespace; source filenames and provider metadata never control paths.
- Writes are atomic/fsync-backed and existing objects are revalidated before reuse. Reads fail closed on wrong reference, size/hash mismatch, symlink/non-regular object or tenant mismatch.
- Added stage_artifact_receipt() to persist bytes first and then register the existing canonical Artifact/Receipt identity. PostgreSQL still stores metadata only.
- Added internal tenant-scoped read by artifact_id; no public download/share route, parsing, OCR, archive extraction or content execution is introduced.
- Configuration is default-off with a 32 MiB per-object default and a bounded 1 GiB hard configuration ceiling.
- Local focused validation: Ruff PASS and 74 Artifact Plane/store/integration/config tests PASS.
- PR #154 merged Artifact Store V1 with all repository gates green; no runtime flag enablement, deployment or live filesystem migration occurred.
- Issue #155 is the current consumer: Gmail attachment download -> Artifact Store staging -> canonical artifact_ids.

## Gmail attachment ingestion V1 — merged

- Issue #155 adds explicit attachment-capable read authority without widening mutation rights: exact `gmail.metadata` remains the legacy minimum profile and exact `gmail.readonly` enables governed attachment ingestion.
- Gmail MIME discovery uses a bounded fields projection and never requests snippet or MIME `body.data`. Unexpected body data, excessive depth/count or inline attachment data without a provider attachment id fail closed.
- Attachment downloads are base64url-validated and bounded per attachment and per message before Artifact Plane staging.
- Artifact bytes and receipts commit in an independent transaction before Neutral Ingress. Cursor rollback therefore cannot erase already-admitted artifact identity; retries resolve to the same canonical `artifact_id`.
- Canonical e-mail events carry deduplicated `artifact_ids` only. Provider attachment ids, storage providers/references, filenames and bytes do not enter the event payload.
- All new runtime controls remain default-off. No live OAuth re-consent, Gmail call, Artifact Store enablement or deployment is part of this candidate.
- Synthetic validation includes metadata-regression coverage, exact readonly authority, bounded provider parsing/download, ambiguous externalized-body rejection, stable replay, runner E2E, and incremental cursor rollback with durable artifact proof.
- Pre-hardening focused gate: Ruff PASS, compileall PASS and 333 Gmail/Artifact/Integration/config tests PASS.
- Post-hardening gate after ambiguous externalized-body rejection: Ruff PASS, compileall PASS and 289 affected-surface tests PASS.
- PR #156 merged the Gmail attachment pipeline and PR #158 merged the ambiguous MIME-body hardening; both completed CodeQL, distributed PostgreSQL, secret scan, Docker, Python, transport and analysis gates successfully.

## WhatsApp inbound media Artifact V1 — merged and live-proven

- Issue #159 / PR #160 route signed, explicit-tenant WhatsApp media into canonical Artifact/Receipt evidence while preserving the legacy voice-transcription path.
- PR #163 fixed the PostgreSQL Resource-before-Artifact FK ordering exposed by the first real media proof and added a PostgreSQL-marked regression.
- Exact-SHA distributed certification after the fix passed 439 PostgreSQL tests (CI01 115 / CI02 136 / CI03 188) plus the repository-native checks.
- Live proof on 2026-09-22 used a real inbound WhatsApp PDF: the pending notification retried after the fix and converged to exactly one Resource, one Artifact, one channel.whatsapp Receipt and one immutable SSD object with matching size.
- The live Artifact Store is tenant-scoped and remains the source-of-truth byte layer; filename remains metadata only.
- Artifact Understanding is intentionally a separate derived layer rather than changing Artifact identity or executing received content.

## Artifact Understanding V1 — candidate

- Issue #166 adds governed derived understanding for inbound WhatsApp images and PDF documents without changing the immutable Artifact Store contract.
- Supported V1 inputs are JPEG, PNG, WebP, GIF and PDF. Bytes are read through the tenant-scoped Artifact Store and passed to a multimodal provider; PostgreSQL never stores the raw file.
- The OpenAI Responses provider sends images as bounded input_image data URLs and PDFs as bounded input_file data URLs with high page-image detail. Artifact content is explicitly untrusted data and cannot grant authority or supply system instructions.
- Derived state persists summary, extracted/visible text, visual description, key facts, detected language, truncation state and provider/model/prompt provenance.
- Decision queues fail closed: image/document decisions wait in WAITING_ARTIFACT_UNDERSTANDING until a READY derivation exists; FAILED understanding cancels the media-dependent decision rather than guessing around the file.
- Effective conversation text includes the persisted derivation behind an explicit untrusted-attachment boundary, so later turns retain what Andy read without mutating the original inbound event.
- Same tenant/artifact/provider/model/prompt READY results are reused across repeated deliveries; the provider is not called twice for identical canonical content under the same analysis profile.
- Runtime controls are default-off and require Artifact Store plus OPENAI_API_KEY.
- Current evidence: Ruff/compileall PASS, 77 affected unit/integration tests PASS, and a disposable PostgreSQL 16 migration + queue/worker proof PASS. Full exact-SHA distributed certification follows publication.

## Distributed validation control-plane rule

- Heavy validation is explicitly assigned to the distributed CI worker pool when the orchestrator is present.
- Repository agent instructions prohibit silent local fallback for full PostgreSQL, migration-heavy and full-suite validation on the control plane.
- `scripts/postgres_test_harness.sh` fails closed on a control-plane host unless an operator explicitly sets the break-glass override.
- Quick targeted diagnostics, lint and diff checks remain appropriate locally.

## Gmail automatic polling scheduler V1 — merged

- PR #152 / issue #151 implement automatic invocation of the durable Gmail history primitive
  without adding provider I/O to the core worker loop.
- A dedicated scheduler discovers active GOOGLE/GMAIL installations in fair,
  bounded rotating batches, then gives each installation its own clean session
  and transaction.
- Successful incremental runs commit; BUSY, STALE, authorization races and other
  failures roll back independently. STALE installations are quarantined for the
  scheduler process lifetime and are never silently reseeded.
- Scheduler, runner and connect boundaries remain separately gated. New scheduler
  settings default disabled; this candidate does not enable flags, deploy runtime
  or call real Gmail.
- Local targeted validation on the AGT used the existing Gmail review test image:
  62 Gmail scheduler/history/runner tests passed, then 172 scheduler/config/runner
  contract tests passed. Ruff passed. PostgreSQL-heavy certification remains
  delegated to CI01/CI02/CI03 after publication.
- See issue #151 and [Gmail Product Runner](docs/architecture/gmail-product-runner-v1.md).

## Gmail History Cursor — merged with concurrency hardening

- PR #149 is merged. It adds an installation-owned nullable Gmail history cursor
  and bounded incremental metadata ingestion. First execution seeds the current
  mailbox baseline without backfill; stale history fails closed.
- Account replacement clears the cursor; same-account reconnect preserves it.
- A concurrency review confirmed a real application-level reconnect deadlock in
  the first candidate: runner held ProviderAuthorization while ingress waited for
  Tenant, while reconnect held Tenant waiting for ProviderAuthorization.
- The candidate now uses one transaction-scoped, immutable Gmail slot advisory
  gate before authority row locks. Runner acquisition remains fail-fast BUSY;
  connect/reconnect/replacement/disconnect use the same ordering. Neutral ingress
  still independently revalidates tenant/binding/credential authority.
- Pre-hardening regression evidence: 2139 default tests passed with 434 PostgreSQL
  deselected, and the existing 432-test PostgreSQL suite passed.
- Concurrency hardening review evidence: 72 targeted Gmail tests passed; four real
  PostgreSQL contention tests passed (reconnect, account replacement, disconnect,
  first-connect/rollback), plus two history PostgreSQL tests and one schema test.
- Final post-hardening distributed PostgreSQL certification passed on the worker
  pool: 438 tests total in 113 s wall time (CI01 102, CI02 145, CI03 191). The
  first shard run exposed a pre-existing timing flake in platform findings; the
  exact test passed three consecutive CI02 retries and the complete distributed
  rerun then passed. No heavy fallback was executed on the AGT control plane.
- Ruff/diff checks passed in the concurrency review. No provider/live runtime was
  touched. Migration `0046_gmail_history_cursor` adds one nullable installation
  column and refuses downgrade when populated cursor data would be discarded.
- See [Gmail Product Runner](docs/architecture/gmail-product-runner-v1.md) for
  transaction ownership, advisory serialization, replay timestamps and manual/
  incremental overlap limits.


## Gmail Product Runner — governed execution hardening

- Main already includes the runner from PR #146; this increment completes its
  fail-closed validation and synthetic contract coverage without a second runner.
- Subscriber-created ProviderAuthorization remains the only source of the refresh
  token, integration bearer and channel.email binding. Canonical installation
  identity, credential lifetime/scopes and envelope AAD are validated before I/O.
- Each run reloads persisted authorization, binding and credential state, so
  committed revocation cannot be bypassed by an older ORM identity-map entry.
- Stable runner errors discard external exception chains; token-bearing value
  objects hide secrets from repr. Authenticated HTTP refuses redirects and the
  connector enforces the actual polling bound even on oversized ID lists.
- Targeted validation: 147 runner/transport tests and 73 Gmail/OAuth/provider-secret
  regressions passed; Ruff, compileall, generated SDK checks and diff-check passed.
  The full default suite passed: 2099 tests, with 432 PostgreSQL tests excluded
  for the separate distributed gate. Tests used a disposable Python 3.12 image
  with matching dependency pins, network disabled and a read-only source mount.
- Repository secret scan passed. Published review:
  [PR #147](https://github.com/escossio/attention-router/pull/147); its current-head
  checks track Public CI, distributed PostgreSQL and CodeQL certification.
- No schema, runtime flags, live Gmail, deployment or merge is part of this work.
- See [Gmail Product Runner](docs/architecture/gmail-product-runner-v1.md).

## Gmail Product Connection — physical E2E complete

- The real Android subscriber flow is proven through Google consent, server
  authorization-code exchange, Gmail profile lookup, encrypted provider
  authorization persistence and canonical `channel.email` binding creation.
- Safe diagnostics proved the prior provider failure as HTTP 403
  `PERMISSION_DENIED` with reasons `SERVICE_DISABLED,accessNotConfigured`: the
  Gmail API provider service was not enabled/configured for the Google Cloud
  project. After provider configuration was corrected, connect returned HTTP
  200 and the Android UI reached `Gmail connected.`.
- Cold reopen passed: authenticated bootstrap returned HTTP 200 and Gmail status
  returned HTTP 200 `CONNECTED` without a new Google authorization ceremony.
- Database proof found one active ProviderAuthorization, one active
  `channel.email` binding, one active digest-only IntegrationCredential and one
  encrypted provider-secret envelope row.
- Profile HTTP failures expose only bounded allowlisted provider reason/status
  enums; OAuth material and application data are not logged.
- All required PR #142 checks passed, including distributed PostgreSQL (432
  tests across CI01/CI02/CI03), Python/transport tests, Docker build, secret
  scan and CodeQL.
- No OAuth scope, Android contract or database schema change was required.
- See [`docs/checkpoints/GMAIL_PRODUCT_CONNECTION_E2E_20260921.md`](docs/checkpoints/GMAIL_PRODUCT_CONNECTION_E2E_20260921.md).

## Human Auth Continuation Grant V0.3A — live proof complete

- Backend implementation is merged and available from `05d5f7d462bf6d09eb5c765177f96329ac863480`.
- Android V0.3A implementation is merged in `escossio/andy-android` at `a0f4ce7196b7f9fd40bbbb66ce9fcbc3c9f9b8d4`.
- The public Client API surface at `https://api.escossio.com` exposes the Human Identity challenge, legacy `/verify`, and V0.3A `/verify-and-continue` routes over valid TLS.
- A physical Android live proof completed successfully: challenge returned HTTP 201 and `/verify-and-continue` returned HTTP 200 after real Google account selection.
- The Android UI reached `Human identity validated.`; the backend Human Auth transaction finished `VERIFIED`.
- Exactly one `DEVICE_BOOTSTRAP` continuation grant was created for the proof. The backend persisted only the token digest; the grant remained `ACTIVE`, with `consumed_at` and `revoked_at` unset.
- No continuation token matching the `hcg_` credential format was found in the app's private persisted files.
- The proof stopped at the V0.3A boundary: no device bootstrap, tenant, membership, enrollment, or session was created.
- See [`docs/checkpoints/V03A_LIVE_PROOF_20260917.md`](docs/checkpoints/V03A_LIVE_PROOF_20260917.md).

## Human Identity V1 HTTP frontier — complete

- Human Identity challenge issuance, real Google verification, legacy `/verify`, and V0.3A `/verify-and-continue` are implemented and validated.
- The real Google sign-in path was proven before V0.3A, and the continuation-grant path is now proven end to end.
- The next product frontier must begin from the existing `ACTIVE` `DEVICE_BOOTSTRAP` grant rather than re-running or redesigning Human Identity.

## Freeze checkpoint — Phase 4F deferred

The project is intentionally frozen at the Phase 4E public implementation baseline while development proceeds in other layers. Phase 4F (public API contract / developer experience) has partial local work but is **not complete**, has no remote PR/branch, and must not be resumed automatically.

The exact freeze boundary, completed local Phase 4F work, remaining gates, and resume rules are recorded in [`docs/checkpoints/PHASE4F_FREEZE_20260909.md`](docs/checkpoints/PHASE4F_FREEZE_20260909.md).

Canonical implementation baseline at freeze: `4283a9db879510038f60f12e025f87fcd277e731`.

No core product logic, database schema, migrations, live runtime, database, or immutable `v0.1.0` tag was changed by this checkpoint.

## Architecture governance

- Phase 4E merged in `e643f634247f5e918d1b519607e6333f5ca13480`.
- Public ADR index and supplementary decisions cover authority, approval,
  outbox, delivery evidence, memory, providers and browser-origin trust.
- Public threat model, trust-boundary diagram and directional roadmap are
  available; implemented, planned and conceptual scope remains separated.
- No core product logic, database schema, migrations, runtime or immutable
  `v0.1.0` tag was changed.

## Public prerelease baseline

- Main: current protected branch; Phase 4B merge SHA is recorded in the final scorecard.
- Security fix remains traceable as `31d3f8b5cab44928ded455d80a72ba3b57e49431`.
- Main is protected with seven required checks and conversation resolution.
- Dependabot is active for pip, npm, and GitHub Actions, targeting `main` weekly.
- CodeQL High open: `0`; alert #3 is dismissed with technical justification.
- Verification: Python `986`, Transport `228`, PostgreSQL `325`.
- Public CI, Docker build, Secret Scan, and CodeQL passed after merge.
- Runtime and database were not mutated by this professionalization work.

## Release state

The immutable `v0.1.0` public prerelease targets
`7e6faa89b21e1c0f21d80c34fb3e1cf02f26c805`. Its public GHCR image is amd64
only and has an immutable digest recorded in the release assets. The release
contains an SPDX JSON SBOM, checksums, and artifact/build provenance plus SBOM
attestations. The deterministic offline architecture demo and social preview
assets are available in the repository.

No live runtime, real provider credential, real WhatsApp account, real
conversation, or real database was used or mutated.

## Portfolio demo

The public portfolio demo is available as a reproducible, silent 72-second
H.264 video at `docs/assets/demo/attention-router-demo.mp4`, with a 1920x1080
poster beside it. It is synthetic-only and offline: no real names, phone
numbers, messages, hostnames, private paths, secrets, or provider calls are
used. The renderer is `scripts/render_public_demo.py` and the README links to
the assets and `docs/demo.md`.

## Native OpenTelemetry audit — 2026-09-24

- Read-only native OpenTelemetry audit completed against the current runtime evidence and preserved in [docs/observability/AUDITORIA_OTEL_NATIVO_20260924.md](docs/observability/AUDITORIA_OTEL_NATIVO_20260924.md).
- No native tracing implementation, runtime change, restart, migration, database mutation, push or PR was performed by the audit.
- The audit found an existing partial native OpenTelemetry foundation and recommends hardening that foundation before enabling the Transport → Ingress boundary.
- First hardening gate: attribute/resource allowlist, removal of full exception capture and duplicate capture, no-op fallback preserving functional exceptions, invalid-context isolation, and separate exporter/flush timeouts.
- Native OpenTelemetry implementation must proceed from a clean GitHub-based worktree and be certified by pull request checks before runtime rollout.

## Native OpenTelemetry first hardening gate — 2026-09-24

- Gate 1 locally certified: explicit key/value allowlists for spans and Resources, sanitized/idempotent error metadata, fail-open no-op fallback, isolated context extraction/restoration and separate exporter/flush timeouts. No new functional instrumentation.
- Working on `feat/native-opentelemetry-v1`; the pre-existing audit and status changes are preserved. Local ignored backups were made before editing.
- Expanded `tests/test_tracing.py` with synthetic privacy checks across exported surfaces, original exception identity/chain preservation, failure injection, valid/invalid context, disabled/global-provider isolation, configuration parsing, bounded batch/flush and concurrent initialization cases.
- Validation: targeted `compileall`, `git diff --check` and Ruff 0.6.3 PASS; offline `tests/test_tracing.py` 132/132 PASS after the known SQLite metadata preload. PR #185 was merged into `main` as `296eb86647578f7eef08973de569743654becfbd` after all required GitHub checks passed, including the repository Python suite and the distributed PostgreSQL gate (444 tests).
- Residuals: allowlists intentionally drop unapproved values; SDK shutdown/retry total duration is not certified by the independent flush budget. No Collector/Tempo or E2E certification.
- No dependency pins, runtime, containers, Generic Worker, database or Transport changes were part of Gate 1.

## Native OpenTelemetry Internal Ingress admission — Etapa 1A — 2026-09-24

- Candidate branch: `feat/native-otel-ingress-admission-v1`, based on merged Gate 1 at `296eb86647578f7eef08973de569743654becfbd`.
- Internal Ingress now accepts optional W3C `traceparent` only after HMAC, payload and tenant validation, passes it explicitly across the dedicated executor, and creates `ingress.accept` as a child of a valid remote attempt.
- Canonical `attention.message` starts from explicit empty context, receives a Link to the remote attempt, and records the Andy `roc.correlation_id` only after the functional receive path creates or recovers it. Replay keeps the same Andy correlation while distinct HTTP attempts may have distinct trace identities.
- Invalid/absent carriers fail open to clean local traces; unauthenticated requests cannot create spans from a supplied trace header. Body, HMAC, payload, idempotency, database schema and functional correlation semantics are unchanged.
- Local targeted validation: `tests/test_internal_ingress.py` + `tests/test_tracing.py` = 156 PASS with the known SQLite model preload; Ruff on the changed Python files = PASS. The normal targeted run still exposes the pre-existing `human_identities` fixture-registration defect before affected tests execute.
- PR #186 was merged into `main` as `9d53b755be36986d9f46857bd1d7bd90368c4492` after all eight checks passed, including the full Python suite and distributed PostgreSQL gate (444 tests). No runtime rollout was performed by the merge.

## Native OpenTelemetry Transport attempt — Etapa 1B — 2026-09-24

- Candidate branch: `feat/native-otel-transport-attempt-v1`, based on merged Etapa 1A at `9d53b755be36986d9f46857bd1d7bd90368c4492`.
- Transport uses manual OpenTelemetry only: `@opentelemetry/api` 1.9.1, core/resources/sdk-trace 2.11.0 and OTLP HTTP/protobuf exporter 0.222.0. No automatic instrumentation, global context manager, Puppeteer hook or whatsapp-web.js hook is added.
- `transport.receive` wraps the bridge operation once. Immediate `transport.ingress_attempt` is an explicit child; background spool retries without transient context start a clean local attempt trace. Durable context across restart remains a later stage.
- The persisted spool JSON and HMAC contract are unchanged. The exact body Buffer is signed and sent; W3C `traceparent` is injected only as a lateral HTTP header, with no `tracestate` or `baggage`.
- Resource identity is fixed to `service.name=attention-router-transport`; span attributes are closed to finite operational values. Exception messages, payload, phone identifiers and secrets are not exported.
- Tracing disabled, missing endpoint or invalid telemetry configuration degrades to no-op. Exporter failures are sanitized and cannot re-run or replace the functional operation. Batch export remains off the per-message functional path.
- Local validation on the AGT: focused tracing/bridge/spool suite 17/17 PASS, including bounded flush and explicit Resource privacy checks; full local Transport suite 243/243 PASS; `node --check` on changed JavaScript and `git diff --check` PASS. The AGT shell is Node 20 while the package requires Node >=22.12, so GitHub Actions remains the authoritative runtime certification.
- No production restart, Collector/Tempo rollout, database/migration, Generic Worker or frozen release change is part of this candidate.

## GitHub/CI OCI recovery — 2026-10-14 (candidate, NO-GO)

- Issue #324 remains open. PR #329 is merged at `e55b25968d9af93d12a5d0dafd982b9782da7b78`; OCI publishers have not been activated. The isolated recovery branch `feat/github-ci-cutover-recovery-20261014` started clean at that SHA.
- Current AGT01 observation: native webhook, PostgreSQL and shadow publisher units active; pilot OCI webhook healthy on loopback; public Cloudflare hook still points to native 18104. WhatsApp Browser, Transport and Observer healthy.
- Read-only SQLite audit: 28691 deliveries, both publisher cursors 28691, no PENDING; historical RUNNING jobs 261 (PR #206, PostgreSQL) and 554/555 (PR #303, transport/docker) predate the current daemons. PR #206 is merged; its remote `distributed-postgres` check ID 111063041596 remains in progress. PR #303 is open on the same SHA, but its transport/docker check names are absent from that SHA. No production row or check was changed.
- Added a read-only queue metadata diagnostic, three synthetic tests, and a coordinated cutover/rollback runbook. Targeted tests 3/3 and Ruff passed in the existing virtualenv; direct read-only production audit returned `needs_review=true`. First test attempt under system Python could not run because `pytest` was absent.
- Cutover gate remains NO-GO: job dispositions need idempotent review; durable ingress buffering/replay, complete publisher cycle and rollback have not been certified. No native unit, Cloudflare route, live SQLite, credentials or worker was changed. Backup of this STATUS before the update was retained privately outside Git.

## WhatsApp group contextual presence — isolated candidate (2026-10-15)

- Clean branch `feat/whatsapp-group-contextual-presence-20261015` starts at main `078dd742`; original dirty checkout and live Browser/Transport/Observer remain untouched.
- Runtime read-only evidence: one exact group-title match, confirmed group chat with send capability, 537 inbound receipts and 432 prior decisions for that group. Existing decisions end in `DIRECT_PEER_INVALID`; this is not evidence of a contextual group reply. The exact group ID is held only in a root-private file outside Git.
- Candidate code adds group message metadata, a transport-side exact-ID guard, persistent OFF/OBSERVE/MENTION_ONLY/CONTEXTUAL state, bounded 30-minute context, an agent proposal path without tools or private facts, deterministic authorization and a separate outbox action. Existing direct-conversation and manual group blocks remain in place. The Transport records `message_ack`; promotion after notice requires authenticated ACK >= 2.
- PR #333 is open. Focused synthetic Python tests and existing outbound/schema selections pass (44); focused inbound/server/provenance Node tests pass (23). Ruff and diff-check pass. Distributed PostgreSQL and required GitHub checks on the final SHA are pending. Runtime rollout, OBSERVE certification, notice and external send remain pending. No automatic group message has been sent.
- CI on `0838272`: distributed PostgreSQL/Python/Docker and standard checks passed; distributed Transport failed in the unrelated installed TypeScript SDK package test because npm 12 emits a keyed JSON object instead of the previously assumed array. The test now accepts both npm JSON shapes. The corrected SHA must pass distributed CI before rollout.

## Andy First Contact V1 individual canary gate — candidate (2026-10-19)

- Isolated branch `feat/andy-first-contact-individual-canary-pass12` starts at main `3462fda0ddefbf365cb7ba1d2a233401c417061d`; production remains First Contact OFF.
- Worker requires a private SHA-256 of one verified canonical provider LID before building the First Contact Agent directive or reserving an introduction. Transport send/proof and Lifecycle V3 ON preflight require the same individual pin; OFF and ordinary visitor routing remain compatible.
- The prior ordinary reply to the owner's consented test number does not establish a First Contact V1 presentation; only durable presentation state and correlated delivery proof do. No historical data is erased or backfilled.
- Focused synthetic Agent and Lifecycle tests: 61 PASS; focused Transport tests: 8 PASS. Distributed PostgreSQL and GitHub checks are pending on the eventual commit SHA. No production configuration, container, database, session or message was changed.

## Andy First Contact V1 — OPEN_INBOUND candidate (2026-10-19)

- Branch `feat/andy-first-contact-open-inbound-pass14` e PR #387 contra main `1580c7a56f58302eb667193a87b91e6e6772b75f`; implementation commit `b93017a5317107ae4a592abe4db3ceea56c18684`.
- Adds explicit `INDIVIDUAL` and `OPEN_INBOUND` modes, retaining the OFF default, authenticated canonical identity, tenant/account scope, visitor guard, owner/group/binding exclusions and HMAC/ACK proof. Lifecycle V3 enforces Worker/Transport mode and pinned image parity.
- Targeted synthetic checks: 181 Python and 9 Transport PASS; Ruff, compile/syntax and diff-check PASS. All 11 official checks passed on the exact implementation SHA, including distributed PostgreSQL, Python, Transport, Docker, CodeQL and secret-scan. PR remains open; no merge or production change was performed. First Contact remains OFF.

## Andy First Contact V1 — pending presentation recovery candidate (2026-10-19)

- Isolated branch `fix/andy-first-contact-pending-reservation-pass16` starts at main `b8de47deab846bdb884440e98cb2f35a52b98f42`. AGT01 Worker/Transport remain OPEN_INBOUND ON on that baseline; this branch does not deploy or change production state.
- Read-only correlation of two organic inbound events showed a generated introductory response held in RESERVED after `OWNER_AUTOMATION_PAUSED`, without intent, outbox, review or ACK. The following generic inbound received a normal labeled response because the pending reservation returned BUSY. No delivery of the inaugural text was proven.
- Recovery is limited to a newer eligible event after a committed AUTO_ALLOWED evaluation denies automatic execution and no review, intent or effect marker exists. The prior attempt remains FAILED with its decision/text evidence; row/advisory locks, generation and CAS still serialize ownership. In-flight, approval, queued and ambiguous outcomes remain protected.
- Local synthetic First Contact state/Agent/delivery suite: 161 PASS; targeted new cases: 11 PASS; Ruff, compile and diff-check PASS. PostgreSQL variants and concurrency are delegated to the official distributed gate for the final published SHA. Public certification and PR are pending; no live replay, backfill, restart, migration or send was performed.

## Passada 19 — regressão de repetição corrigida no SHA de revisão (19/10/2026 UTC)

- Gate `distributed-python` do SHA inicial apontou falha real em `tests/test_repetition.py` (legado sem campo texto). Corrigido filtro para ignorar somente `agent_execution_voice`; novo teste de texto+áudio e 133 testes direcionados PASS. Nova certificação oficial necessária no SHA atualizado. Não houve alteração produtiva.

## Andy First Contact V1 — WhatsApp Web `$1` e reconciliação de entrega (20/10/2026)

- Investigação da apresentação real identificou `FIRST_CONTACT_MESSAGE_REFERENCE_UNKNOWN`: WhatsApp entregou o texto mas retornou ID pelo formato `$1`, ignorado na correlação anterior. O ledger e a outbox ficaram `FAILED`/`AMBIGUOUS`; TTS não foi acionado pois não havia prova HMAC/ACK correlacionada. Perícia read-only confirmou observação única com hash do texto e peer, referência canônica e ACK 3.
- Branch de correção isolada `fix/andy-first-contact-reference-pass21` parte da main `a7db17e5dd791e27b232ec0f4f0ed5d8a9dbda20`. Extração `$1`, fallback limitado a observação única, ACK monotônico no ledger e recuperação de texto ambíguo exclusivamente após prova HMAC autenticada. Sem replay/alteração de autoridade. Apresentação PT-BR com linguagem mais natural.
- A execução de reconciliação histórica é operacional e separada da implantação: requer evidência estrita e não pode reenviar o texto original. Consulte `docs/architecture/first-contact-wa-reference-reconciliation.md`.

## Passada 21A — contenção de crash-loop TTS e reparo de cardinalidade (20/10/2026)

- Causa produtiva: `uq_outbox_messages_execution_intent` impedia segundo efeito de voz sob o mesmo intent; o Worker entrou em restart loop. Contenção operacional concluída mantendo First Contact ON, TTS Switcher ON e áudio complementar OFF.
- Correção candidata: nova migration 0061 com índice parcial para um efeito principal e outro para um único áudio complementar autenticado pelo pai, FK composta, CHECK de tipo/chave e tratamento de erro TTS sem derrubar Worker. Sem backfill nem replay.
- Testes locais: 187 PASS + Ruff/compileall/diff-check PASS; suíte PostgreSQL descartável e checks oficiais pendentes de PR. Nenhuma migration ou código deste reparo aplicada na produção.

## Andy — áudio complementar somente na apresentação inaugural (20/10/2026)

- Candidato `fix/first-contact-intro-audio-only-pass24` parte da main `aebeccfd7f9180bca1137629ada254ba1519c44b`. Somente `INTRODUCE` recebe marcador de áudio no texto; o seletor e a validação de saída exigem apresentação `CONFIRMED`, prova ACK >= 2, intent e hash vinculados. `CONTINUE`, conversas comuns e atores vinculados não geram complemento; recebimento/transcrição de áudio e resposta histórica somente em voz seguem independentes.
- Testes locais sintéticos de First Contact e voz: 83 PASS, Ruff, compileall e diff-check PASS. PostgreSQL descartável e checks oficiais serão executados no SHA publicado; não houve migração 0061, reenfileiramento de históricos, mudança produtiva ou envio real.

## M2-LAB candidate

Experimental device onboarding composition prepared under #479, on the dedicated
experiment/incremental-memory-v0-device branch. No listeners/deployment/real identity
used. M0 and prior PR heads preserved. See experiments/incremental_memory/device/README.md.
Exact-SHA test receipts and current certification state are recorded in #482/#479.
Android remains blocked until legitimate #106 incorporation. No operational activation.

Dedicated M2 image certification added to CI, with offline fail-closed smoke and
discardable PostgreSQL onboarding/session/query checks. Inert HBA/socket preparation
and protected OAuth/TLS/isolation preflight are versioned; no credentials/resources
provisioned. Exact-SHA artifact receipts remain in #482/#479.
First dedicated Python 3.13 build exposed the general package's psycopg-binary
3.2.1 wheel incompatibility. M2 uses its own bounded dependency list (V0 psycopg
3.2.13); productive dependency pins and services are unchanged.
The image smoke then exposed inherited global Settings initialization. Runtime now
reads protected experimental bootstrap secrets before those imports, retaining the
existing guards; disposable certification generates test-only values without
APP_ENV=test. No new authority token or productive route is introduced.
Dedicated image d736a6b passed Python 3.13 smoke plus 23 M1/M2 cases in disposable
PostgreSQL. Final certification locks all resolved wheel hashes and exercises
load_app with protected configuration; see #482/#479 for the final immutable receipt.

## Substituição operacional da Andy existente — implementação 2026-11-28

Implementação no checkout andy-memory-owner-direct-text: manutenção dos sete escritores existentes, ingresso contextual autenticado pela API atual, transporte PostgreSQL restrito ao banco existente, promoção/reversão preservando o esquema 0072 e consentimento explícito no Android existente. Seleção limitada à nova mensagem direta não sensível enviada após o marco desta execução; credenciais continuam bloqueadas, sem fallback histórico. Migrações 0068–0072 e reversão operacional validadas no CI03 (2 casos); imagens antigas API/worker compatíveis com 139/136 mapeamentos e escritas sintéticas em 0072. Quatro fluxos OWNER e um caso de autoridade/fence aprovados. Android: 24 testes direcionados e assembleDebug aprovados. Integração do pacote e revisão final em andamento; nenhum merge, migração produtiva, deploy ou instalação executado. Evidências privadas preservadas fora do Git.

Pacote integrado: executor de janela, manutenção, evidências reais G3/G4, registros V2 autorizados, substituição da API atual e reversão mantendo 0072. Fonte OWNER também aceita a identidade autenticada já persistida pelo transporte legado, somente com prova completa de self-chat; nenhum rótulo default concede acesso. Migrações e imagens antigas comprovadas em CI03; oito fluxos OWNER, SCRAM real, quatro disputas de fence/lease e restauração sintética integral passaram nos workers. Integração local: 169 testes direcionados PASS; nenhum teste pesado no control plane. APK Android e1a623a gerado pelo workflow existente com certificado estável; publicação Firebase desabilitada. Configuração candidata promove explicitamente APP_ENV private→production e preserva before.json para reversão. Nenhuma execução operacional realizada.

## Existing intervention integrity fix · 2026-11-28

Final preflight reproduced a self-inflicted promotion refusal: Python phase children created ignored bytecode in the strictly verified checkout. The coordinator now suppresses bytecode in itself and its explicitly constructed child environments. The new regression failed before the fix; all 13 coordinator tests now pass. No checkout-integrity guard was weakened. The completed af26dd3 certification remains evidence for that SHA; the follow-up exact SHA awaits its own normal checks. Production, consent and distribution remain unchanged.


## Worker stop identity ordering · 2026-11-29

The authorized PR485 window passed frozen-writer custody but refused before any signal because Docker inspect reordered otherwise identical Mounts. All original instances were resumed with their identities/configurations preserved; schema remains0067, APKs unchanged, and both attempts retain their original journals. Identity hashing now sorts complete mount objects while retaining every field and duplicate. The ordering regression failed before the fix; 42 directed stop/release tests pass, including rejection of real mount changes, timeout, restart, new claims and incomplete shutdown. Final-SHA governance and a newly sealed review packet remain pending. No new operational execution is authorized by the prior manifest; evidence is recorded in #428.


## Shared maintenance gate group · 2026-11-29

Starting from main0d8083 and issue428/comment7250978491, the gate now supports an explicit dedicated GID and UID roster while retaining private0700/0600 compatibility. Shared2770/0660 storage preserves fixed lock ownership/inodes and permits atomic state replacement by authorized UIDs without foreign chown. All seven writer profiles, operational executors, replacement API and rollback receive the sealed group policy; original UIDs, capabilities, isolation and unrelated private mounts remain unchanged. GID exclusivity and operator membership are checked before any writer freeze. Integrated short validation:177 tests plus6 schema-runner tests PASS; independent review corrected pre-freeze group entry and negative hold assertions. Full real-profile CI lifecycle and exact-head governance remain required before sealing the next review packet. Three historical journals, quarantine and candidate APK are preserved; no new operational intervention or authorization is implied.


## Integrated maintenance transition evidence · #428 · 2026-11-29

The new acceptance boundary starts at mainfe3d7ea and issue428/comment7255499137. Four prior attempts remain sealed and reconciled; the fourth refusal has no persisted exact cause, so residual PostgreSQL connections remain a hypothesis only. Implementation now preserves private, allowlisted failure evidence at its origin and propagates verified references through the intervention/window executors without changing FAILED/UNCERTAIN semantics. Acceptance requires one real CI transition from frozen writers through initial/intermediate/final custody, legacy INT, remaining TERM, real connection closure, generated overlays, participant registration, drain and hold, plus diagnosed negative paths. Component proofs alone do not certify this transition. No new productive window is authorized; exact-SHA certification and integrated execution evidence remain required.


## Lote B offline #428 · 2026-11-30 · PARCIAL

Pré-voo V2 com pins de catálogo/ACL/OWNER e pacote runtime, vinculação
de evidências pós-parada, journal canônico CI-only com digest dos insumos e
reuso de check_package estático. 327 testes locais PASS (18 novos casos),
Ruff e diff-check PASS. Sem aprovação V2 real aceita pelo executor,
sem prova nativa, sem publicação ou intervenção. Lote A NO_GO, Lote C
bloqueado. Detalhes, hashes e gates: docs/operations/offline-lot-b-progress-20261130.md.


## Lote B offline #428 · 2026-11-30 · segunda passada PARCIAL

Cadeia de recibos canônicos CI, preservação de conflito de journal,
verificação V2 individual, revisão estática do handoff e rechecagem
do runtime/gateway. 584 testes locais PASS, 22 novos casos, Ruff/diff-check
PASS. Sem executor offline operacional, sem prova nativa, sem promoção.
Lote A NO_GO, Lote C bloqueado. Evidência, hashes e continuidade:
docs/operations/offline-lot-b-pass2-20261130.md.


## Lote B offline #428 · 2026-11-30 · terceira passada PARCIAL

Resolver comum dos insumos da autoridade, vinculação do pacote de fixture
ao executor canônico CI-only e revisão do handoff pelo hash do anchor.
608 testes locais PASS, 7 novos casos, Ruff/diff-check PASS. Novo caminho
sem ensaio PostgreSQL real/nativo; coordenador operacional ainda parcial.
Lote A NO_GO, Lote C bloqueado. Sem publicação ou intervenção.
Evidência: docs/operations/offline-lot-b-pass3-20261130.md.


## Lote B offline #428 · 2026-11-30 · quarta passada PARCIAL

Validação semântica dos artefatos no pré-voo, observação de reabertura
vinculada ao banco, revisão de custódia/API parada e composição CI-only
do coordenador com handoff. 628 testes locais PASS, 20 novos casos;
Ruff/diff-check PASS. Sem executor offline operacional/V2 real, sem
nova prova PostgreSQL/nativa, sem promoção. Lote A NO_GO, Lote C
bloqueado. Evidência: docs/operations/offline-lot-b-pass4-20261130.md.


## Lote B offline #428 · 2026-11-30 · quinta passada PARCIAL

Correção da identidade de volumes nomeados por destino, 67 testes dirigidos
PASS, Ruff/diff-check PASS; main remota preservada. Inventário do diff e
lacunas concretas em docs/operations/offline-lot-b-pass5-20261130.md.
Sem nova prova nativa/PostgreSQL real, sem promoção. Lote A NO_GO,
Lote C bloqueado.


## Lote B offline #428 · 2026-11-30 · sexta passada PARCIAL

Referência V2 por fase, revisão estática do registro e vínculo do snapshot
pós-fechamento no journal CI-only. 241 testes dirigidos PASS, Ruff/diff-check
PASS. Não autoriza operação nem comprova custódia/proveniência viva. Lote A
NO_GO, Lote C bloqueado. Evidência: docs/operations/offline-lot-b-pass6-20261130.md.


## Lote B offline #428 · 2026-11-30 · sétima passada PARCIAL

Modo opcional de decisões sintéticas por fase no executor CI-only, com
observação, validade, journal e reconferência de custódia. 167 testes
dirigidos PASS, Ruff/diff-check PASS. Sem integração V2 operacional real,
sem ensaio PostgreSQL/Docker nativo ou promoção. Lote A NO_GO e Lote C
bloqueado. Evidência: docs/operations/offline-lot-b-pass7-20261130.md.

## Lote B offline #428 · 2026-11-30 · oitava passada PARCIAL

CI01, CI02 e CI03 responderam por SSH com capacidade livre; publishers ativos,
fila PostgreSQL vazia e dois registros shadow históricos sem lease a auditar.
O executor descartável CI03 ganhou caminho V2 separado: deriva contexto após
fechamento da admissão, persiste tentativa/referência e verifica registros
GitHub por fase antes da transação, com reconferência antes da reabertura.
146 testes locais dirigidos PASS; Ruff/diff-check PASS. O caminho V2 real,
PostgreSQL nativo e retomada da API não foram exercitados. Sem commit/push,
publicação V2 ou operação produtiva. Lote A NO_GO/RC-001; Lote C bloqueado.
Evidência e limites: docs/operations/offline-lot-b-pass8-20261130.md.

## Lote B offline #428 · 2026-11-30 · certificação distribuída do SHA candidato

Branch fix/maintenance-transition-evidence publicada em
`1d469ef8328976ead77d36f9921ce5ca02a4e0e9`; main preservada em
`fe3d7ea9aaf2f68581745e31d9cca5d82afc216f`. Auditoria pré-publicação
dos 41 arquivos PASS, sem segredos/dados privados detectados; nenhum workflow
de deploy acionado pelo push. PostgreSQL CI03 843/843 PASS, Python CI01
4195 PASS/64 SKIP, Docker CI02 PASS e Transporte CI03 PASS. Os três workers
terminaram READY com locks livres. Resultado PostgreSQL marcado degraded por
espera inicial de capacidade, seguida de execução completa PASS. Sem prova
V2 real, ciclo nativo do Lote A, API OFF/ON/reversão ou recuperação no app.
Lote A NO_GO/RC-001, Lote B operacional PARCIAL, Lote C bloqueado. Este
registro é local pós-commit e não integra o SHA certificado. Evidência:
docs/operations/offline-lot-b-certification-20261130.md.

## Lote B offline #428 · integração local posterior ao SHA certificado

O SHA `1d469ef8328976ead77d36f9921ce5ca02a4e0e9` e seus quatro recibos
distribuídos permanecem preservados. Diff local sem commit/push: ponte entre
publicador V2, coordenador e executor descartável CI03, com pré-voo de
integração à main, autorização específica, journal durável da publicação e
referências por tentativa/fase. 110 testes curtos PASS, Ruff, compilação e
diff-check PASS. CI01/CI02/CI03 responderam; nenhum job pesado foi repetido
no SHA antigo porque não exercitaria o diff local. Sem V2 real, integração
PostgreSQL nova, custódia nativa do Lote A ou API OFF/ON/rollback integrados.
Lote A NO_GO/RC-001; Lote B operacional PARCIAL; Lote C bloqueado. Nenhuma
autorização produtiva foi inferida. Evidência e sequência:
docs/operations/offline-lot-b-post-cert-integration-20261130.md.

## Recuperação CI R2 · 2026-12-25 · candidato local sem implantação

Checkout isolado da main `17d33a18c506906f17ea91b959606a5df4e07c01`:
o lifecycle passou a manter despachos interrompidos ou com SSH incerto em
`UNRECONCILED`, sem conclusão automática do check; a disposição manual de
incerteza ganhou registro exato e idempotente. O harness PostgreSQL passou
a remover volumes anônimos do container descartável, e o runner preserva
containers residuais para reconciliação. Testes focais: 114 PASS antes da
disposição formal, 33 PASS após sua inclusão; lint, sintaxe shell e diff-check
PASS. Requer revisão, checks oficiais e janela de implantação antes de uso
produtivo. Nenhum publicador foi iniciado nem resultado externo publicado.

## Recuperação CI R4 · 2026-12-25 · contagem de indisponibilidade

O candidato sobre o PR #564 registra heartbeat e janelas auditáveis de
indisponibilidade por fila no SQLite de eventos. O prazo de admissão de
60 minutos desconta somente lacunas verificadas do controlador, até 12 horas
de crédito e 24 horas de idade cronológica; relógio inconclusivo coloca a
tentativa em UNRECONCILED sem concluir o check. Leases, execução, credenciais,
autorização, cotas e publicação mantêm seus limites. A falha observada nos
jobs 2071/2072 da R3 é reproduzida em teste sintético; os terminais históricos
não são reescritos. O candidato ainda exige checks oficiais no SHA próprio,
revisão e janela de implantação segura antes de efeito operacional.

## Recuperação CI R5 · 2026-12-25 · heartbeat do controlador (#324)

A auditoria reproduziu crédito indevido quando um heartbeat comum atrasava
com o daemon saudável. O candidato do PR #565 agora concede crédito apenas
na retomada sob o lock singleton; sinais normais atrasados por capacidade,
backoff ou carga atualizam o marcador sem contabilizar indisponibilidade.
Contraprovas de 5,01/6/10/60 segundos e prazo de 60 minutos falharam no
baseline e passaram após a correção. 136 testes dirigidos passaram, Ruff e
diff-check passaram. O limite de 12 horas de crédito, a idade absoluta de
24 horas e os terminais históricos permanecem preservados. Código ainda não
instalado; revisão e gates oficiais do SHA final seguem pendentes.

## Recuperação CI R5 · 2026-12-25 · revisão de cleanup e lock (#324)

O candidato do PR #564 distingue falha de `docker inspect` de ausência
comprovada por listagem exata; valida o label da tentativa e remove por ID.
O reconciliador adquire os locks de todas as filas antes de instalar schema,
com retomada idempotente de lote parcial. Contraprovas reproduziram os defeitos
anteriores; 133 testes dirigidos passaram, Ruff, bash -n e diff-check passaram.
Código candidato ainda não instalado; seis holds, recibos e checks históricos
não foram alterados. Revisão independente e gates oficiais por SHA continuam
necessários antes de integração ou promoção.

## Recuperação CI R6 · 2026-12-25 · capacidade física do notebook (#324)

O proprietário autorizou piso físico de 4 GiB e margem privada de 1 GiB,
com reserva agregada de 3 GiB e concorrência CI03/CI04 preservadas. Teste
sintético reproduziu a recusa antiga a 4,98 GiB com reservas 1+2 GiB e
passou com piso de 4 GiB; 28 testes de admissão passaram. Duas janelas
sustentadas de 60 amostras no notebook mostraram MemAvailable mínimo de
5218588 e 5215392 KiB, PSI avg10 máximo zero e pswpout zero, porém sem
PostgreSQL concorrente em carga. A configuração ativa segue com margem de
2 GiB; um JSON privado candidato e runbook de promoção/reversão foram
preparados. Código e configuração requerem revisão independente e janela
com filas drenadas antes da validação física oficial de CI03+CI04.

## Supervisor #554 · recuperação R4 · 2026-12-25

No candidato stacked do PR #563, os três arquivos de fixtures Python foram
formatados para corrigir E701/E702 sem alterar sua lógica; 146 testes
dirigidos passaram e um teste físico opt-in permaneceu skip. O supervisor
também deixa uma tentativa já devolvida à auditoria, com cleanup comprovado
e consumo incerto, reter sua reserva no Budget sem congelar capacidade
independente ainda disponível. A prova sintética cobre restart, devolução,
segunda demanda e ausência de replay. Nenhum runner Codex real, cota real,
serviço ou política de produção foi ativado.

Observações duráveis para demandas ainda não adquiridas: razão, responsável,
próxima ação e janela de reavaliação de 5 minutos em Journal privado. Elas
não ocupam slots nem geram claim. Teste sintético cobre reinício, espera por
dependência, demanda independente e aquisição posterior. Continua pendente
adapter real e homologação física antes de qualquer piloto Codex.

# R5 — cotas #553 / PR #562 (2026-12-25)

O leitor candidato verifica `account/read` antes e depois de
`account/rateLimits/read` na mesma sessão Codex e exige workspace ChatGPT
estável igual ao `accountId` da quota e à identidade aprovada. Falta do campo
experimental, troca de conta e divergência ficam unknown. Teste de regressão
reproduziu antes da correção a aceitação de quota sem prova independente.
116 testes dirigidos PASS, 100 subtestes; Ruff PASS. A conta do worker dedicado,
a aplicabilidade das janelas a turnos de projeto e o envelope privado seguem
sem prova; nenhum leitor ou supervisor foi ativado. Certificação distribuída
do novo SHA e auditoria independente ainda pendentes. Histórico e job 950
foram preservados.

## Supervisor #554 · integração R5 · 2026-12-25

O candidato empilhado incorporou o novo leitor de cotas #553 e atualizou
o fixture RPC de integração para verificar a identidade antes e depois da
leitura. O fixture antigo falhou de forma segura após o novo contrato; 80
testes dirigidos e 57 subtestes passaram após a adaptação, com Ruff e diff
check aprovados. A execução segue restrita a fakes/fixture local. Adaptador
Codex real, isolamento físico por tentativa, IDs reais de sessão/thread/turno,
progresso, leases em execução real e conta do worker continuam sem prova.
Supervisor automático e pilotos reais não foram iniciados.

## Supervisor #554 · candidato R6 · 2026-12-25

O candidato adiciona o adaptador RPC real do Codex app-server e o runner
inativo `native_engineering`: checkout aprovado copiado para tmpfs privado,
UID 53535, limites de cgroup, rede allowlist, sandbox de ferramentas,
lease, IDs de sessão/thread/turno, progresso e consumo cumulativo no Budget.
A regressão física da fixture passou a exigir prontidão do worker; revelou
conflito de `PrivateTmp` com o caminho da tentativa em `/var/tmp`, corrigido
no candidato. Sondagens reais somente de metadados, sem thread ou inferência,
comprovaram execução do UID no jail, bloqueio de leitura de auth e rede
lateral para ferramentas, limites e limpeza. A janela secundária observada
foi nula e `reached` nulo; nenhuma delas concede cota. A referência
independente da conta, a aplicabilidade ao futuro turno, o envelope privado,
a certificação do SHA e o piloto real seguem pendentes. Nenhum serviço,
timer, piloto ou política operacional foi ativado.

## Supervisor #554 · fechamento do adaptador R6 · 2026-12-25

O Controller passou a expor um seam explícito de piloto para GitHub real,
condicionado a modo `engineering_pilot`, autorização explícita, runner
`EngineeringCodexRunner`, Budget privado vigente, leitor de cota e inventário
real dos checks por SHA. CLI, timer e serviços não o constroem. O protocolo
rejeita progresso/uso antes de `turn/started` e RPC de identidade errada.
O primeiro SHA R6 teve falha real no Python distribuído: dois testes de fake
criavam prompt com proprietário não root no worker CI01; a validação de
proprietário continua estrita no backend físico e foi dispensada somente
para backend falso. 120 testes dirigidos passaram (10 skips históricos),
compilação e diff-check passaram. Nova certificação oficial por SHA é
necessária; nenhum turno Codex real foi iniciado.

## Supervisor #554 · vínculo terminal R6 · 2026-12-25

Revisão do caminho de retorno achou que o Controller aceitava recibo terminal
com sessão ou turno divergente do progresso já persistido. Uma regressão
mostrou resultado indevidamente `ok` antes da correção. O runner agora
propaga a sessão durável; o Controller exige sessão, thread e turno iguais
à observação anterior, ou devolve falha com orçamento retido. 121 testes
dirigidos passaram (10 skips históricos), compilação e diff-check passaram.
O SHA final ainda requer certificação oficial; não houve turno Codex real.

O Python distribuído do SHA `f5e3adf73d90b0dce85b692530b35c3da0aacbae`
falhou em CI04 por outro acesso de teste fake a arquivo criado por usuário
não root, desta vez no leitor de progresso. A condição de dono root foi
mantida no backend físico e dispensada somente no fake; o teste local agora
altera explicitamente o dono do arquivo quando executado como root. 121
regressões dirigidas passaram após a correção. O check histórico falho será
preservado e o próximo SHA exigirá nova certificação oficial.
