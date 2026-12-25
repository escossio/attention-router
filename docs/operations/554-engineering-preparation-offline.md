# #554 — preparação offline, não operacional

Decisão 8047580414; base main 17d33a18c506906f17ea91b959606a5df4e07c01;
dependência experimental PR #562 head 7026e45b99745b08dbc2954aecdd089e5fcc2a28,
árvore 0815eb602da3db3be600d1b2ca272ccedbd0aff9. Exceção manual de bootstrap.
Snapshot inicial 98d1e0fef719239af5b59512597e8f549905ea46, candidato inicial
2e9b5cacc90a90b2ba673f77e1f17b97904f3027; preservado como histórico.
Não é reativação, aprovação, nova rota operacional nem prova de conta real.

## Integração e riscos

| Fronteira | Prova / limite |
|---|---|
| Reader confinado -> limits -> Budget | Fixture congelada com o mesmo contrato privado, envelope_binding canônico e referência sintética, chamada canônica limits, execução de read_limits somente contra stub local. O binário real não é invocado. |
| Uma/duas janelas | Caminho positivo exclusivamente sintético; ausência de identidade/contrato, janela secundária null sem atestado e drift negam. Divergência positiva persistente e RPC estrito corrigidos pelo #553, integração revalidada neste novo head: veto sobrevive a leitura posterior válida e restart; ID booleano negado. |
| Admissão -> reserva -> claim -> readback -> runner -> retorno | Controller e Journal canônicos com GitHub/runner fake; flock do Budget; reserva anterior a claim; revalidação anterior a launch; readback e retorno idempotentes. |
| Queda/restart | Queda após lançamento simulado, recuperação sem replay, cancelamento fake e reserva incerta; perda GitHub e timeout. O abort fake não certifica isolamento físico. |
| Isolamento e envelope | Predicado de comparação exata da superfície efetiva com envelope congelado sintético; não integra ainda o preflight nativo de engenharia. A preparação não altera o perfil documental ou o marker consumido. |
| 1, 2, 6 slots | Reservas concorrentes sintéticas no ledger com teto e orçamento global; não são 6 workers nem scheduler multi-slot certificado. Predicado de dependência/branch/recurso é isolado, não conectado ao tick. |
| Supervisão persistente | Reutilizar Journal/execution_health/native_containment; nenhuma nova fonte MGMT. Testes existentes não demonstram nova lease de engenharia. |
| Segurança | Sem mudança de CLI, config, services, timer, publisher, MGMT, rede, checks, workers; novas peças ficam sob fixtures/testes. |

O próximo candidato de engenharia precisa acoplar a admissão tipada (decisão do
proprietário/auditoria, SHA, App/check inventory íntegro do #557, branch e
recursos, dependências concluídas) ao mesmo controlador, não a um daemon
paralelo. Em particular, o controlador atual é documental e single-slot.
A reserva Budget e a intenção no Journal são persistências separadas: a
lacuna entre elas precisa de reconciliação de reserva órfã antes de admitir
nova tentativa, nunca reexecutar uma claim incerta. O controlador não deverá
transformar reserva, status ou ausência de atividade em autorização. O
envelope de engenharia requer versão/digest privado e imutável e vinculação
à decisão, tentativa, modelo/effort, ferramentas, checkout/recurso, limites de
CPU/memória/PIDs/tempo e orçamento. Comparar na admissão e antes do lançamento,
guardar recibos/fencing e guarda periódica; não dar acesso a auth, rede lateral,
Docker ou ambiente do produto. Usar identidade de cgroup/host/boot/attempt
e cleanup do native_containment, não kill por nome/PID isolado. Registrar
thread/turn e contadores cumulativos via Budget, rejeitar regressão e duplicidade.
Ausência de confirmação de cleanup ou consumo mantém reserva. Estado de
supervisão é evidência de saúde (não autorização), TTL e heartbeat existentes;
ao perder lease/host/GitHub, fechar admissão, interromper por identidade
comprovada ou manter incerteza, recuperar recibo e devolver para auditoria
somente após confirmação da própria claim/resultado/status. Sem autoaprovação.

## Handoff privado e condição material de admissão

O protocolo pinado 3d86e43b075adeba2193ec5c22ac92f55afd82e6 fornece
accountId no resultado de rate limits (nullable), bucket/limitId,
janelas nullable, ordinaryUsageAllowed, spendControlReached e
rateLimitReachedType nullable. Não prova, por si, identidade pretendida
pelo proprietário, aplicabilidade de janela ausente, ou interpretação
positiva de null. A amostra conjunta anterior tinha secundária null,
identidade esperada não estabelecida e reached null. Não utilizar ordinary
isoladamente, nem derivar referência esperada do próprio resultado.

Antes de qualquer prova operacional, propriedade/auditoria devem estabelecer
privadamente via fonte oficial independente a referência da conta que usa o
mesmo namespace documentado de accountId; não ler/copiar auth nem comparar
ID de usuário/organização de outro namespace. Se fonte independente não
oferecer o ID no mesmo namespace, identidade não comprovada: manter deny e
pedir ao provedor documentação/atestado do vínculo, sem solicitar senha/token.
A aplicabilidade por bucket e a semântica de reached/spend precisam de prova
oficial independente; schema nullable não comprova que janela inexiste.
Se provedor não informar uma janela aplicável, manter bloqueio; alternativa
para decisão futura é contrato de uma janela apenas se inaplicabilidade
for positivamente comprovada, com margem conservadora, orçamento global e
teto da tarefa verificáveis; não inventar percentual, duração ou consumo.
Sem atestado, não instalar política, não auto-enrolar, não repetir RPC neste
ciclo. Nenhum valor real é proposto.

## Ensaio sentinela futuro e rollback

1. Auditoria certifica SHA exato do #553 e candidato #554, inventário de checks
   por SHA/App, confirmação privada e envelope específico, autorizando
   explicitamente 1 tarefa em ambiente de engenharia isolado. Preservar último
   ensaio não consumido; não reutilizar piloto documental.
2. Validar identidade, cotas aplicáveis, reserva, exclusividade de branch e
   recursos, estado GitHub, autorização e contenção efetiva; readback após
   claim, revalidar antes de launch; registrar prova privada de thread.started,
   turn.started, turn.completed, consumo cumulativo e cleanup; nenhuma
   aprovação/merge/deploy automática. Se falta evidência, abortar por identidade
   e conservar reserva/recibo.
3. Persistir resultado e contabilização antes da devolução; confirmar
   Fila de auditoria sem replay. Separar saúde/heartbeat de progresso.
4. Só depois de auditoria específica ampliar a 2 e eventualmente 6 slots,
   com prova de conflitos, consumo e interrupção por identidade. Não usar
   workers de CI para ensaio de inferência.
5. Rollback: desligar admissões e lançamentos via controle existente,
   revogar envelope/lease, preservar journals, recibos e reservas,
   reconciliar processos e retorno com evidência independente. Não apagar
   estado, rearmar marker, reexecutar tarefa ou liberar reserva incerta.
   Nenhum destes passos está autorizado operacionalmente neste ciclo.

A contribuição serve à finalidade fundadora: execução por consequência
autorizada, com autoridade do proprietário e evidência, não por status ou
inferência. A arquitetura futura não está certificada por esta preparação.

## Evidência de execução focal deste snapshot

Comandos: PYTHONPATH=tests python -m unittest discover -s tests -p
test_orchestrator_engineering_preparation.py (15 PASS no novo head; 14 PASS
no anterior, primeiro replay 13 PASS/1 FAIL por formato initialize mais estrito,
fixture ajustada; nenhuma mudança ao #553). No head anterior, mesmo runner para
test_github_orchestrator.py (65 PASS); test_execution_health_552.py
(13 PASS, 1 skip); test_native_containment.py (9 skips de ambiente).
A prova de contenção real anterior não foi repetida; os 9 skips não são
aprovações. Nenhum check oficial de novo SHA é reivindicado.

## Segunda rodada: integração nativa inativa (8048168263)

Controller.engineering_supervisor é uma entrada explícita de código, não uma
opção da CLI. Exige modo engineering_offline, Budget e adapters injetados;
rejeita o cliente GitHub real. O Journal exclusivo existente grava intenção
antes da reserva Budget, slot, fence e SHA/decisão, claim e readback, launch
intent, identidade, heartbeat/lease/hard deadline, terminal, contabilização e
devolução. O tick documental recusa journal de engenharia. Sem segundo
daemon, serviço, timer ou banco. O candidato valida aprovação estruturada
pinada, dependências, colisões de branch/recursos, inventário sintético
SHA/App, envelope efetivo, e o contrato congelado do Budget. A reserva sem
WAL ou a intenção interrompida bloqueiam nova admissão; nunca apagar ou
repetir. Retenção de reservas incertas é deliberada. Após restart não se
retoma lançamento; apenas identidade vinculada pode ser limpa. O retorno
faz readback do comentário exato e Status, sem repost após POST incerto.
Conflito/revogação bloqueia efeito e exige reconciliação pela auditoria.

Runner injetado: prepare (comparação do envelope efetivo), start com guard e
deadline, inspect (identidade host/boot/unit/invocation/kernel e fence),
poll, renew com confirmação e cleanup por identidade. O resultado exige
fence/identidade, thread/turn correlacionados, cleanup e contadores completos;
eventos sintéticos não são prova de Codex. A interface não conecta o runner
documental ao modo de engenharia, deliberadamente: o confinamento real
de engenharia com watchdog independente, enforcement físico do lease,
validação de tool-surface, checkout/PR e recibo confiável ainda precisam de
adapter homologado ancorado em native_containment. Não considerar a
comparação de identidade do fake como atestado de cgroup real. Não
publicar estes sinais no MGMT como atividade real. A integração futura deve
reutilizar a fonte execution_health existente; a projeção produtiva permanece
intocada. A inspeção de checks injetada exercita SHA/App, não a paginação e
inventário nativo do #557; essa junção permanece obrigatória. Não há
reconciliação automática que apague a incerteza quando falta identidade ou
readback de claim; retorna bloqueio para prova externa, não reinicia.
Um erro de controle interrompe novas admissões; leases dos demais slots
precisam expirar independentemente da saúde do controlador (não provado
com hardware). Nenhum uso operacional ou rollout está autorizado.

Validação focal: 17 testes do supervisor, 15 do candidato anterior,
65 controlador documental. Testes sobre fixtures locais, sem provider,
credencial, Codex CLI, GitHub real ou serviço AGT. Os skips prévios de
contenção continuam skips. Plano sentinela/rollback acima permanece
condicional: antes de ensaio único de engenharia, certificar #553 e este
candidato, identidade/topologia/reached/spend, contrato privado, checks
exatos, adapter de confinamento e autorização específica. Não ampliar
concorrência real. Live continuity da execução governada tem prioridade;
aceleração histórica de conversas não é escopo e não deve alterar cursores.

## Terceira rodada (decisão 8049625271; parecer 8048498825)

Candidato #563, pai ad6ec29f66d26f53d1108c96fbcb041de6040fd8; base
experimental #562 7026e45b99745b08dbc2954aecdd089e5fcc2a28. Sem
alteração em arquivos próprios do #553.

- A seleção de checks recebe inventário completo #557, formato REST;
  GitHub.engineering_inventory reutiliza _native_check_inventory.
  Comparação casefold dos nomes reconhecidos, SHA/App/id exatos, rejeita
  duplicatas mesmo por case, ausência dos oito gates e impact, falhas de
  contextos reconhecidos e inconsistência do total. Auxiliares desconhecidos
  não conferem autorização. Teste com duas páginas e varredura repetida.
  Ainda é necessário vincular a política de proteção/rules efetivamente
  vigente e certificação PR/main à futura via operacional; não há chamada
  do GitHub real pelo supervisor offline.
- Tick supervisiona todos os slots apesar de falha individual ou ledger
  órfão, acumula falhas e fecha novas admissões; cada slot só renova se
  sua guarda, identidade e orçamento continuam válidos. WAL anterior ao
  launch permite recuperar move confirmado sem lançar; reserva anterior
  à claim fica explicitamente unclaimed_hold com prova de fronteira,
  preservada para reconciliação auditada. Um launch incerto só pode
  devolver se adapter apresentar cleanup com identidade persistida e fence,
  nunca por mera ausência. Nenhum contador zero inferido; hold permanece.
  Estado Fila de execução sem claim não é devolvido por autoridade inventada.
- engineering_containment.EngineeringFixtureRunner usa o confinamento
  existente em namespace andy-eng distinto; limitado a job FIXO sintético,
  checkout SHA limpo verificado, nenhuma execução de ferramenta de
  engenharia, auth, shell de chamado ou Codex. CPU/mem/PIDs configurados
  e comparados com cpu.max/memory.max/pids.max; systemd RuntimeMax e
  loop de lease no worker independente do supervisor; fence/boot/unit/
  invocation/kernel e cleanup via recibo nativo. Sem CLI operacional:
  opt-in de fixture segregada root/systemd exclusivamente, jamais AGT
  produtivo. As flags de isolamento são intenção do envelope, não prova de
  que credenciais e rede estariam protegidas para uma ferramenta arbitrária.
  A rota de checkout e ferramentas de engenharia REAL (namespace estéril,
  credencial confinada, montagem de workspace e prova de utilização)
  ainda não está implementada. Não utilizar o fixture como agent runner.
- Testes locais: 23 supervisor (6 novos), 6 adapter (novos), 15 preparação,
  65 documental = 109 PASS. 9 testes systemd históricos skip; novo teste
  físico opt-in skip, ambiente UID não root, PID 1 não systemd e cgroup
  não gravável. Nenhuma evidência de contenção física produzida. Sem
  novo ensaio de inferência. A prova física é impedimento material.

### Recuperação do observador após boot (plano, não execução)

Auditoria constatou boot em agt-operational.target, timer
andy-orchestrator-queue.timer enabled mas inactive/dead; serviço configurado
com --observe-queue-once. Em decisão separada verificar dependência de
target/ordering, timer NextElapse e unit status, confirmar versão/árvore
certificada e preservar serviço MGMT. Se autorizado, restaurar SOMENTE
observação de fila e reler journal/Status (não lançar agente). Não ativar
daemon de engenharia nem rearmar piloto; rollback para estado anterior se
observação falhar, sem modificar serviços de CI ou outros monitores.
O observador de fila não prova despacho. Sentinela real requer decisão
distinta, certificar oito checks por SHA/App, conta/topologia/reached/spend,
envelope, identidade/cleanup físico e adapter de engenharia completo.

### R4: continuidade de capacidade após retorno incerto

Uma tentativa que chegou à Fila de auditoria com limpeza verificada, mas
contadores incompletos, continua com a reserva do Budget em `held` e não
pode ser lançada novamente. Ela não bloqueia, por si, as demandas
independentes cuja admissão ainda cabe no limite de slots, orçamento local
e janelas verificadas. `Budget.admit` continua contabilizando a reserva
retida; um ledger órfão, processo sem cleanup, fronteira de lançamento
incerta ou conflito de identidade continuam fechando novas admissões.
O teste sintético R4 confirma uma devolução com consumo desconhecido,
reinício do controlador, segunda demanda independente iniciada uma única
vez e as duas reservas visíveis. Isso não homologa conta real nem autoriza
o piloto Codex.

Uma demanda elegível na fila, mas bloqueada antes de qualquer reserva,
recebe uma observação privada no Journal com motivo verificável, responsável,
próxima ação, primeiro registro, próxima observação (5 minutos) e expiração
da autorização. Observações repetidas dentro da janela não ampliam o
histórico. A observação não ocupa slot, não reserva orçamento, não move a fila
e não autoriza execução; a aquisição posterior preserva o registro e marca
`acquired`. O controlador documental recusa um Journal que contenha essas
observações. Testes isolados cobrem dependência ausente, reinício, demanda
independente e aquisição posterior sem repetição do lançamento. A detecção
produtiva de ausência de progresso após o lançamento continua condicionada
ao adapter real e à prova de sessão/turno, ainda não implementados.

### R6 — adaptador Codex candidato e prova parcial de confinamento

O módulo `engineering_codex.py` implementa RPC real do app-server:
`initialize`, `thread/start`, `turn/start`, notificações de progresso e
consumo, IDs de sessão/thread/turno e rejeição de resposta ambígua ou
contadores ausentes. `EngineeringCodexRunner` acopla o supervisor ao modo
`native_engineering` da unidade transitória; o harness prepara checkout
limpo em tmpfs privado, aplica UID 53535, pins e controles de rede/sandbox,
e preserva artefato e eventos privados. O Journal vincula progresso e o
Budget recebe contadores cumulativos antes do terminal. Nenhuma CLI, timer
ou serviço produtivo passou a construir esse runner automaticamente.
O seam de GitHub real exige `engineering_pilot`, runner nativo, Budget privado
atual, leitor de cota e opt-in explícito; força o inventário real de checks.
A aprovação estruturada ainda precisa existir na issue e ser revalidada antes
de qualquer lançamento. Esse seam não foi chamado com GitHub real na R6.

Uma regressão física nova exigiu `fixture-ready.json` e detectou que
`PrivateTmp=yes` ocultava o caminho da tentativa em `/var/tmp`, fazendo a
unidade terminar sem executar o worker. `PrivateTmp=no` no modo de engenharia
e `ReadWritePaths` restrito à tentativa permitiram a fixture física, com
limites do cgroup, lease expirado, ausência e cleanup exatos. No modo de
sondagem sem inferência, o mesmo UID/jail observou workspace ChatGPT estável,
quota padrão e negação de auth/rede lateral às ferramentas. Isso não prova
que a janela padrão se aplica ao futuro turno de projeto, nem que o
adaptador completará um turno real: ver [gate do primeiro piloto](554-codex-first-pilot-gate.md).
