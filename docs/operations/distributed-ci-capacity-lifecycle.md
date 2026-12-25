# Capacidade e ciclo de vida do CI distribuído

A fila existente de cada publisher continua no mesmo SQLite. O Host Registry fornece elegibilidade e saúde observada. O `flock` no executor do worker concede admissão atômica. O probe de capacidade libera o lock antes do SSH de execução e serve como observação. Outro executor pode ocupar o worker nesse intervalo. Os checks 138486466330, 138477070347 e 138477069968 registraram `WORKER_BUSY`, rc 75, nenhuma execução e `NO_CAPACITY` após cerca de 324 s. O publisher antigo consumia um slot durante a espera e concluía o check como falha.

## Contrato do candidato

| Estado persistido | Interpretação e transição |
|---|---|
| `PENDING` | Aguardando `not_before`. `retry_count` e `detail` permitem distinguir debounce, capacidade e espera de publicação/criação quando aplicável. |
| `RUNNING` | O publisher reclamou a linha por transação imediata. `phase` distingue claim, criação, check admitido e despacho. A execução do worker só é comprovada pelo recibo do executor. |
| `FINALIZING` | Resultado e payload persistidos antes do PATCH. A tentativa seguinte reconcilia o mesmo SHA, App, nome, ID e `external_id`. |
| `PASS`, `FAIL`, `NOT_APPLICABLE` | Evidência de sucesso, falha efetiva do runner e dispensa pela política de impacto, respectivamente. A emissão da main continua exigindo execução real. |
| `STALE` | PR fechado ou SHA alterado. Um check próprio já criado recebe `cancelled`. A evidência do job anterior continua no histórico. |
| `INFRA_EXHAUSTED` | Infraestrutura ou prazo de admissão esgotados. O check próprio recebe `action_required`. |
| `UNRECONCILED` | A autoridade, o recibo ou a publicação não puderam ser conciliados. A linha exige ação de operador e preserva as evidências. Despacho interrompido não publica conclusão somente pelo vencimento de lease ou perda de SSH. |

Quando o scheduler confirma que nenhum teste foi admitido por capacidade, o modo persistente usa rc 75 e `CI_DISTRIBUTED_ADMISSION=WAITING_CAPACITY`. O publisher mantém o mesmo check e retorna a linha para elegibilidade posterior. O backoff vai de 5 a 60 s e o prazo de admissão é de 60 min a partir do enfileiramento. A publicação tem orçamento separado de 5 min. O scheduler continua usando suas regras de elegibilidade, o worker continua rejeitando o segundo proprietário do lock e o recibo PostgreSQL passa pelo mesmo validador v5. A descoberta descartável pode ser repetida. Uma perda de conexão durante um despacho de testes exige conciliação de resultado e evita novo despacho automático nessa linha.

### Contagem do prazo de admissão após indisponibilidade do controlador

O daemon singleton de cada fila persiste heartbeat a cada cinco segundos em
`ci_controller_heartbeat`. Na retomada, uma transação registra a janela entre
o último heartbeat mais cinco segundos de tolerância e o retorno em
`ci_controller_outages`, junto de boot IDs, base de relógio e crédito. A
primeira inicialização estabelece apenas a linha de base: ela não inventa
indisponibilidade anterior. Dentro do mesmo boot, o tempo de boot deve
concordar com o relógio UTC em até 30 segundos. Entre boots distintos, ambos
os lados devem ter relógio sincronizado por NTP. Lacuna maior que 12 horas,
relógio retrocedido ou evidência de relógio insuficiente recebe disposição
`CLOCK_UNVERIFIED`/`OUTAGE_EXCEEDS_BOUND`; o job afetado vai a
`UNRECONCILED`, com o check preservado, para decisão auditada.
O crédito exige a chamada de retomada depois de adquirir novamente o lock
singleton do daemon. Uma chamada normal de heartbeat durante o loop apenas
atualiza o sinal, ainda que tenha atrasado por capacidade, backoff ou carga;
ela não registra crédito. Lacuna com relógios contraditórios permanece
incerta. A guarda de retomada não atesta o instante exato de uma queda;
por isso o crédito conserva a tolerância de cinco segundos e o teto absoluto.

`Lifecycle.expired` desconta apenas a interseção comprovada dessas janelas
com a idade do job. O crédito acumulado é limitado a 12 horas e nenhum job
ultrapassa 24 horas cronológicas sem disposição. O limite de 60 minutos
continua correndo durante espera por worker, dependência, backoff e
capacidade; apenas a indisponibilidade do próprio daemon é descontada. A
janela não altera leases de despacho, timeout real do worker, credenciais,
autorizações, cotas, prazo de publicação ou a validade do SHA/check. Um job
já vencido antes da queda continua vencido. Cada publisher mantém seu próprio
registro de disponibilidade, sem confundir falha de worker com queda do
controlador. Reinícios sucessivos criam janelas distintas e não contam a
mesma janela duas vezes. O registro é aditivo no SQLite existente e deve ser
preservado com o banco na instalação limpa.

Cada batch atende no máximo uma suíte por PR no publisher shadow. Há até três slots para PRs diferentes, preenchidos conforme ficam livres. O PostgreSQL continua serial em CI03. Linhas de publicação têm preferência. O serviço pode receber `ANDY_CI_PRIORITY_PRS` em configuração operacional aprovada. Ela ordena candidatas recentes da attention-router, com promoção dos jobs que esperaram 15 min. Aplicar a lista ao mesmo tempo nos publishers e removê-la à medida que as integrações fecharem. As execuções explícitas `run --merged-main` anunciam prioridade para as duas filas por locks do coordenador. As duas certificações da main podem ocorrer juntas. Os despachos já admitidos continuam. Os fluxos manuais preservam o modo síncrono, a validação de App/SHA, os recibos e o contrato de `--preflight`.

O `external_id` combina PR, SHA e suíte no repositório. Em resposta de criação perdida, procurar pelo vínculo exato em todas as páginas e evitar outro POST enquanto faltar prova da primeira publicação. O resultado completo é durável antes de publicar. Uma resposta de PATCH perdida é reconciliada por leitura. Não reexecutar testes para repetir publicação. Tratar uma conclusão remota contraditória como pendência.

O lock singleton do publisher é mantido pelo processo, em inode estável no diretório SQLite. Reinício libera claims e resultados que têm transição segura. Um despacho sem resposta permanece isolado até o vencimento do lease de 35 min, superior ao limite do subprocesso. O reconciliador reconhece claims ativos do próprio processo. Lease expirado gera investigação de resultado, sem interromper o worker. O operador pode encontrar a prova nativa depois do vencimento. Um check desconhecido, fora da App autorizada ou inacessível exige investigação humana. O auditador lista `PENDING`, `RUNNING`, `FINALIZING` e `UNRECONCILED`, inclusive o estado legado.

### Recuperação de despacho interrompido

Em uma janela excepcional com os dois publishers drenados, o operador pode
usar `ci_dispatch_reconcile.py --database <snapshot> --manifest <manifesto>`
para conferir todas as identidades sem escrita. O manifesto privado contém
fila, job, repositório, PR, SHA, suíte, check-run, classificação limitada e
digest da evidência; a forma `--apply` requer `mode=authorized-live`.
Repetir primeiro sobre cópia transacional atualizada e verificar
`integrity_check`, estados pendentes e idempotência. No banco vivo, confirmar
backup e ausência de controladores, aplicar o mesmo manifesto e conferir cada
registro em `ci_dispatch_dispositions`. O método toma o lock singleton da fila;
um publisher ativo bloqueia a disposição. Essa operação não executa testes,
não conclui checks e não libera reservas do Host Registry. Caso um item
divirja, parar e investigar; itens já aplicados permanecem auditáveis.
O helper adquire os locks de todas as filas do manifesto antes de instalar
qualquer schema aditivo. O manifesto inteiro passa por preflight sem escrita;
se houver interrupção durante a aplicação, disposições anteriores continuam
registradas e a repetição do mesmo manifesto as reconhece por identidade.
O lote não é uma transação única: conferir cada recibo antes da retomada.

Uma queda do controlador, lease vencido, resposta SSH parcial ou exceção durante
`dispatch` deixa a linha em `UNRECONCILED`, preservando `check_run_id`, SHA e
suíte, sem PATCH de conclusão. Reinícios subsequentes não reencaminham o teste
nem concluem o check. `Lifecycle.hold_unreconciled` registra uma disposição
operacional de incerteza por identidade exata e SHA-256 de evidência na tabela
`ci_dispatch_dispositions`; a mesma decisão é idempotente e evidência
contraditória bloqueia. Esse registro não certifica PASS/FAIL e não libera a
admissão física. Certificação posterior exige recibo terminal, log, código de
retorno e resumo do scheduler vinculados à tentativa, além de identidade do
job/check/App/SHA/worker. Sem essa cadeia, o check permanece sem conclusão
até decisão específica.

O harness PostgreSQL descartável remove seu container com `docker rm -v` e
identifica a tentativa por label. Volumes antigos sem vínculo de propriedade
comprovado não são coletados por esse mecanismo. A coleta de recursos de CI
deve simular a seleção, preservar execuções ativas e emitir manifesto por
recurso, origem e motivo; idade e anonimato isolados não autorizam remoção.
O runner trata INT e TERM como rc 130/143 antes do trap EXIT. Seu recibo deve
registrar FAIL nessas interrupções, mesmo quando o último comando anterior
retornou zero. A limpeza de seu container PostgreSQL é limitada ao nome da
própria tentativa; indisponibilidade do Docker ou falha de remoção gera rc 70
e não pode ser relatada como PASS.
Falha de `docker inspect` não comprova ausência: a limpeza confere listagem
exata e bem-sucedida antes de aceitar ausência. Objetos presentes exigem
label da tentativa e são removidos por ID; erro de inspeção/listagem,
identidade divergente ou remoção falha produzem cleanup não verificado.

## Saneamento com autorização própria

- Jobs 554 e 555 do shadow pertencem ao PR #303, SHA `5df275591d709dfaace27d4bb85249187f5c47e0`, em `RUNNING` desde 7 de outubro, com `check_run_id` vazio. O PR permanece aberto e o SHA diverge da main por um commit. Exportar snapshot, conferir novamente GitHub, logs, processos e locks e pedir autorização antes de registrar disposição de órfão. Manter os IDs e os timestamps originais em evidência. Uma nova certificação do PR deve ter decisão explícita.
- Runs CI Agent 37655508501 e 37655529843 estão `queued`, com zero jobs pela API. O SHA `3fb44182f9e7602c5344b3115d3991d800b95595` faz parte da ancestralidade da main. Não há vínculo observado com o executor distribuído. Revalidar a fila Actions e pedir autorização separada de cancelamento via GitHub. Preservar o estado anterior, IDs e conclusão observada. A regra do workflow e os rulesets ficam fora dessa decisão.
- Checks auxiliares em `NO_CAPACITY` conservam suas conclusões históricas. Uma nova certificação exige motivo, SHA e fluxo apropriados. Levantar as referências dos relatos históricos que não aparecem na leitura atual antes de tomar qualquer ação.

## Instalação e reversão propostas

1. Fixar SHA certificado, hash de cada arquivo, escopo, usuários efetivos, permissões dos diretórios de estado e janela. Conferir schedulers, publishers, helper e `queue_audit.py`. O executor remoto e o Host Registry mantêm seu contrato. Verificar o pacote também no build OCI dos publishers quando esse perfil for usado.
2. Reproduzir o preflight instalado e candidato num espelho de AGT. Executar `--preflight` para garantir zero escritas, testar a atualização de schema SQLite aditiva e verificar o retorno do código anterior com as colunas presentes. Reservar backup SQLite consistente, cursor, integridade, hashes e inventário de locks. Simular interrupção e recuperação da cópia antes da instalação.
3. Drenar os despachos dos publishers, conferindo GitHub, fila, cgroups e locks. Na pausa controlada seguir o procedimento já aprovado para a janela, com thaw explícito antes de stop. Abortar se o SHA, arquivos, fila ou condição de drenagem divergirem. Instalar primeiro o helper e depois o conjunto coordenado dos dois publishers e três schedulers, com smoke em staging antes de inicializar. Verificar owners, modos, imports, recibo e fila no AGT. Um job que espera recursos deve manter o mesmo check.
4. Em erro no smoke anterior à retomada, restaurar o conjunto anterior e hashes, conferir SQLite e reiniciar os publishers autorizados. Se já houver atividade no candidato, preservar os eventos e resultados posteriores ao backup. Antes de voltar, drenar ou reconciliar as linhas novas ainda em `PENDING` com check, `RUNNING` ou `FINALIZING`. O código antigo não sabe reutilizar sua identidade. As colunas aditivas podem permanecer durante rollback de código. Restaurar arquivo de banco é decisão própria e requer prova de que nenhum evento posterior será perdido. Manter os locks enquanto qualquer processo os usa e preservar o histórico no GitHub.

Esta janela de CI é independente da implantação contextual. [Governança do CI](https://github.com/escossio/attention-router/issues/430#issuecomment-7133404133) · [E5 e sequência contextual](https://github.com/escossio/attention-router/issues/428#issuecomment-7132989322)

## Candidate: explicit suite authorization and physical admission (#519)

This proposal does **not** activate a worker, migrate the live registry or
certify arbitrary concurrent load. The persisted registry selection policy defaults
to `legacy` for old installations. All three updated entrypoints (generic,
exclusive PostgreSQL and reprofile) read the same policy. `shadow` compares
eligible pools without dispatch or health changes; use an isolated registry
copy. `explicit` cannot fall back to the generic or PostgreSQL capability
for a generic suite. An environment override cannot switch an explicit
registry back to legacy. The PostgreSQL capability remains exclusively
assigned to the configured PostgreSQL worker.

The explicit mapping uses repo/suite-specific capabilities:
`ci-attention-router-python`, `ci-attention-router-transport`,
`ci-attention-router-docker`, and `ci-andy-android-android`. Eligibility
requires an enabled registry host with the precise capability, not a
benchmark, probe or previously reported direct receipt. Keep CI01/CI04
unregistered/disabled until their independent configuration and certification
gates; CI01's Python validation and MGMT collection are independent. Do not
grant Docker/Android/PostgreSQL to them by inference.

A private JSON configuration, supplied to every scheduler using
`ANDY_CI_SUITE_CONFIG`, contains `notebook_capacity_host` (registry identity
of the independently reachable physical host) and `workers` keyed by
registry ID, each with `runner_sha256` and for Transport `node_bin_dir`
(absolute service toolchain directory). No actual addresses, keys, paths or
digests belong in Git. SSH explicitly requires strict host-key checking and
expected hostname; the candidate verifies runner digest and suite
prerequisites, including Python 3.12/venv/FFmpeg and Node >=22.12/npm using
the same isolated PATH for preflight and execution. Missing configuration
or identity blocks. Health/benchmark observations remain advisory; live
checks do not replace certification.

The registry table `ci_group_admissions` reserves one worker atomically
before a runner invocation. CI03/CI04 share the notebook capacity group
with at most two distinct active workers; CI01/CI02 are individual groups.
Unknown groups fail closed. The private `notebook_budget` configuration
requires positive integer KiB values `max_reserved_memory_kib` and
`max_reserved_disk_kib`, plus `suites` keyed by `repository:suite`, each
with `memory_kib` and `disk_kib`, and a configured
`min_unreserved_memory_kib` (at least 1 GiB). Missing or invalid suite reservations
fail closed. Only configured, independently certified suites are eligible.
The combined active reservations must fit both caps and the independently
observed resource budget. Physical MemAvailable must be at least
the greater of the unchanged 5 GiB admission floor and the configured
unreserved memory plus all reservations; disk must exceed 25 GiB plus
all disk reservations. The floor already contains safety margin and
must not be added a second time to a separate memory reserve. The guest floor remains 3 GiB RAM/5 GiB disk. The observation and
reservation are serialized in the same SQLite transaction. A 10 s bound
applies to the physical probe; a timeout or contention means no dispatch.
No fixed numeric budget is embedded: operator configuration must be based
on observed overlap, with margin and fresh preflight. No same-worker,
same repository/SHA/suite duplicate, third notebook reservation or
over-budget admission is permitted. The remainder of the workflow
does not infer authorization from a resource pass.
The existing worker flock remains authoritative for the individual worker.
The common dispatch helper is used for generic, manual PG, publisher PG,
discovery and reprofile execution. It accepts only the exact runner
command/repo/suite/SHA and bounded PG flags; no arbitrary remote commands.

On proven pre-admission contention or matching terminal runner receipt
markers after SSH returns, the owner releases only its own worker row.
Ambiguous loss or partial receipt marks the durable row quarantined,
including across restart; the scheduler must not retry that ambiguous
dispatch. A sibling may be admitted only while every existing reservation
is active and its owning coordinator PID/start token/boot ID still matches.
A stale or quarantined owner blocks the group's new admissions. The row is not an
expiring lease; absence of a process or elapsed time is not proof of safe
release. Reconcile privately against worker lock, identity, job/receipt,
publisher lifecycle and check ID, then obtain a separate disposition for
the exact row before any manual recovery. No automatic force-release is
provided. This does not itself validate the bytes of the remote receipt or
replace existing PostgreSQL manifest / publisher check verification.

**Migration/rollback, not executed:** back up registry and verify restore
in isolation. Reconstruct explicit legacy certifications without promoting
partial workers. Validate configuration and capacity (including host swap
trends), compare shadow pools, drain every legacy publisher/manual scheduler
and direct runner ingress; prove all entrypoints use the same registry and
install the coordinated set including containers. Only after review,
official checks and explicit operational approval, set the registry policy
with `set-selection-policy --mode explicit`. Do not mix versions or use
alternate registry paths; direct SSH to the runner or a stale binary can
bypass the coordinator and is outside this candidate's enforcement boundary.
A completely drained window and restriction of direct access are required
before enabling CI04. The serial candidate's empty admission table may
be migrated transactionally; a nonempty table must be reconciled first.
Observe receipts and group state; CI03/CI04 may overlap only with
independently certified suite reservations within the aggregate budget
and fresh physical/guest probes. Active reservations bind the canonical
private budget policy fingerprint; a mismatched scheduler configuration
blocks new sibling admission. The group gate covers runner invocations,
not the lightweight SSH observations and PG shard-file preparation.
To rollback, stop admissions, drain/reconcile every group and publisher
lease, restore the previous coordinated binaries and policy only when the
registry contains no admission row; retain the admitted history and backup. The prior serial candidate
cannot write the expanded worker-row schema; if reverting to that
unactivated candidate is ever required, restore its empty table schema
only in a drained window after checking the rows and backing up the registry.
No automatic deletion of ambiguous rows. Record operational proof and
separate approval; do not replay old check results. #324 coordinates checks;
#519 supplies candidate only.

### Successor: resource-scoped main priority and exact publisher identity

In **legacy** mode the existing cross-queue main priority remains unchanged.
In **explicit** mode each active main publisher declares its repository, SHA,
suite and process identity in `ci_main_intents` in the existing host registry.
The declaration is not an authorization or a worker lease. The registry
continues to authorize each worker dynamically by the exact capability,
physical budget, identity, worker lock and verified receipt. A pending main
suite has priority over a candidate competing for its eligible worker or
remaining notebook RAM/disk. Once main has an admission, its existing
reservation accounts for that capacity and other workers remain available.
Different main suites arbitrate through the same atomic group budget. A
stale intent is retained for reconciliation rather than silently expiring;
only affected resources are reserved, and a stale declaration cannot grant
priority for the same identity. The publishing process and the registry
coordinator must share the host PID namespace for process identity checks.
Drain all intents and admissions before
changing policy or rolling back code. No second registry is introduced.

Publishers in explicit mode share a stable lock keyed by repository, exact
SHA and suite, including across different PR numbers and queue tables.
The shadow queue can fill otherwise idle slots with distinct suites of one
PR after considering distinct ready PRs. Only the exact suite identity is
excluded when already active; legacy mode retains one active row per PR.
Before
creating a new manual check, the publisher rejects an existing official check,
an unresolved queue claim, or a durable manual claim. Manual claims in the
existing events SQLite are retained even after terminal completion or an
uncertain POST: a retry requires explicit reconciliation, not deletion of
markers or reuse of another check. Queued retries retain their established
external check identity and fail closed on a conflicting official check.
Resource admission still protects the actual runner and is not a substitute
for check identity. Manual and queued publishers must be upgraded together
in a drained window alongside registry code; legacy ingress cannot coexist
with explicit mode. This candidate does not authorize live cutover or worker
capabilities; retain previous artifacts and prove restoration before rollout.
