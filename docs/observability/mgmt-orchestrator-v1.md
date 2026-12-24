# ORCHESTRATOR — candidato #536

A aba consome exclusivamente o snapshot v1 de #535 (PR #537, contrato
focalmente aceito no SHA 14656b1cbc4fbb5bb9069e1c5bb977f2c1136876).
Configure `ANDY_OPS_ORCHESTRATOR_PROJECTION_DIR` somente na configuração
privada do MGMT. Diretório local, absoluto, fora da raiz estática, modo
0700 ou 0750; arquivo regular state-v1.json, modo 0600 ou 0640, publicado
atomicamente pelo produtor. O grupo deve permitir somente a leitura a
MGMT; não conceder acesso ao journal, logs ou material de autenticação.
Sem configuração, a aba mostra fonte não configurada.

GET same-origin /api/orchestrator/state, somente leitura; não há refresh
POST, endpoint de comando, novo listener, banco ou serviço. O MGMT
permanece atrás da autenticação existente e seu listener loopback.
O leitor limita a entrada a 128 KiB, rejeita symlinks finais/FIFO, valida
versão, UTC, slots, enumerações e números; serializa apenas campos
permitidos e não retorna erros brutos. O navegador usa textContent,
links GitHub construídos a partir de issue numérica e AbortController
de 4 s; a leitura local de arquivo regular não tem deadline rígido para
falhas de kernel/filesystem, portanto não usar filesystem remoto.
A validade vencida remove o runtime, sem fallback para zeros.

A fila é o estado observado do Project, não autoridade vigente; os
pilotos allowlisted também não comprovam autorização atual. Duração da
sessão é calculada no instante observado, não previsão nem heartbeat.
Cache é subconjunto da entrada, raciocínio da saída; não somar. Agregados,
saldo, custo, limites, heartbeat individual e motivos detalhados não
são publicados no v1: desconhecidos. Não extrapolar para métricas reais.

Reutilização concreta: composição hero / metric-grid / metric-card /
section-card / table-wrap / data-table do DashboardLive e dashboard.css
do Symphony upstream be10a1b79df723d6d7612b5651c8522704dafb2e, adaptadas
para DOM nativo, escopo CSS e tema escuro MGMT. Layouts Phoenix/LiveView
não importados; Presenter e ObservabilityApiController fundamentam a
separação de projeção/visualização, sem importar refresh ou backend.
Licença/NOTICE upstream preservados em SYMPHONY-LICENSE/SYMPHONY-NOTICE.
Não é uma interface oficial do OpenAI.

Validação isolada: `python3 -B -m unittest discover -s tests -p test_orchestrator_mgmt.py -v`.
A fixture em tests/fixtures/orchestrator-mgmt-state-v1.json reproduz a
fixture aprovada de #535 por SHA; timestamps fixos permitem testar o
relógio injetado. Evidência gráfica sintética em
docs/observability/evidence-536, não representa execução real.

Integração com produtor real e verificação da autenticação de ponta a ponta
do novo endpoint só em janela isolada após autorização/validação #538.
Sem merge ou publicação autorizados. Rollback antes de publicação:
descartar a branch candidata. Em eventual janela aprovada: backup e
reversão dos arquivos compartilhados e ambiente aprovados, remover só
os novos ativos e restaurar o serviço existente; não tocar produtor.

## Revisão de fronteira após aceite focal

Contrato e fixture reconferidos no produtor candidato #537 head
389bf6cbdf86705f3e5e8a5942f84f58460a56fe. O blob da fixture permanece
bf598d1f39d910db48f58f1c761230f488428f66. A implementação atual valida
poll_seconds entre 10 e 3600 e publica valid_until = observed_at + 2 *
poll_seconds; o consumidor rejeita validade maior que 7200 s, inclusive
quando as datas estão no futuro. Não conhece o intervalo individual,
portanto não presume que todos os snapshots tenham TTL de 120 s.

Ao habilitar a fonte, o operador deve provisionar explicitamente
ANDY_OPS_ORCHESTRATOR_PRODUCER_UID, ANDY_OPS_ORCHESTRATOR_PROJECTION_GID
e ANDY_OPS_ORCHESTRATOR_READER_UID (IDs numéricos reais, não defaults).
O processo confere EUID, grupo do diretório e arquivo e UID do produtor.
Com identidades diferentes exige associação ao grupo, 0750 no diretório
e 0640 no arquivo; a projeção é o único objeto autorizado. A configuração
é privada e nunca publicada no browser. Nenhuma conta ou permissão do
runtime foi alterada. O serviço MGMT atual roda como root; a checagem
explícita de EUID não é isolamento DAC se produtor/leitor usam root.
Uma futura janela deve aprovar os UIDs/GID reais e avaliar separação
efetiva antes de afirmar isolamento de credenciais ou journal no nível
do processo; o leitor não recebe acesso a esses objetos por design.

Cada componente absoluto é aberto por dirfd com O_NOFOLLOW (sem resolve
da origem), rejeitando ancestrais de dono não confiável ou escrita
grupo/outros; exceção somente para diretório sticky do root, cujos
filhos selecionados também são verificados. O arquivo deve ser regular,
sem hardlink, dono/grupo esperados. A origem não pode situar-se na raiz
estática. Permissões e identidade não dão ao leitor poderes de ação.

## Evidência combinada (continuidade da auditoria de #536)

Checkout descartável local, sem merge remoto: código #539
c8e470bf3e04df2dad02d7afe91eed676519f8e6, delta #527 desde
8405d43f2eb3d1590f33e0a17723a983e40a40c7 até
6e88e96fcdb086c51b9edd7ed6543decf555f87b (primeiro ensaio no head
c300b46cb5f15cd6a1593b37478bee33032e0504, atualizado após mudança).
Aplicação three-way sem conflitos; árvore combinada local
da38b8d641361a33866b35a9a03c520e9ee9b053. Não é commit homologado.
Testes focais nessa árvore: 8 ORCHESTRATOR, 15 COMPUTE/wrapper,
3 COMPUTE UI Node, 24 TCPBrain, total 50. Nenhuma suite pesada.
Para reproduzir, aplicar o delta de #527 por git apply --3way --index
em worktree descartável do SHA de código #539; executar:
- python3 -B -m unittest discover -s tests -p test_orchestrator_mgmt.py
- python3 -B -m unittest discover -s tests -p 'test_andy_ops_panel_compute*.py'
- node --test tests/test_andy_ops_panel_compute_ui.cjs
- python3 -B -m unittest discover -s tests -p 'test_tcpbrain_mgmt*.py'

Staging local: OpsHandler real, sampler não iniciado, fixture sintética
com horário atualizado, demais projeções sintéticas e configuração
observability vazia. Apache descartável loopback com AuthType Basic,
Require valid-user e ProxyPass same-origin, equivalentes à configuração
MGMT existente; arquivo de senha exclusivamente sintético, sem copiar
credenciais nem tocar proxy existente. Sem auth, raiz e GET do snapshot
(inclusive query path hostil) 401; senha incorreta 401, auth correto GET
200 fresh issue 900001; POST 501. Chromium por staging autenticado:
5 cards do COMPUTE, CI04 desconhecido, 12 abas, navegação das 11
anteriores, estado sintético ORCHESTRATOR, link fixo, sem overflow
1440 e 390 px. Um primeiro ensaio da revisão atualizada aguardou
tempo fixo insuficiente; repetição espera DOM pronto e passou, sem
alterar app. Capturas marcadas DADOS SINTÉTICOS; o status global pode
atualizar para AO VIVO ao renderizar os dados de staging, não é runtime
real. SHA256 combined-desktop.png
c714397f8b7bb88303a5b22c631fcd3a512a6c995e4fff2bbdb3a8d953a301e8;
combined-mobile.png 4333f6fac6bfceae4c5c89e0ef07e7a95b5437d56029b2b28b3fccb39ede0ec0.
Fixture do head #537 byte a byte idêntica SHA256
87562d6fea265457c44607c990a63af47a278b1e9d77389c385e0667faafb36e.
Capturas anteriores: SHA256 desktop
522e183275e074201ab6e132597b73a2515211f153a9059604f685929bc54321;
mobile f75401446e5fd3466e9692b7d3aaf7d649473643c9ff019e7b7e597b33a62e49.

Prova Unix adicional em diretórios sintéticos: root produtor, grupo do
leitor não-root real, leitura fresh com 0750/0640, access_denied quando
arquivo 0600 ou diretório 0700; journal sintético 0700/0600 negado nos
três casos. Não prova separação no serviço MGMT root existente.

Ordem sugerida à auditoria: integrar #527 primeiro (COMPUTE/wrapper e
testes próprios), depois atualizar/revalidar #539 na main resultante;
a composição testada é compatível, não autoriza integração nem publicação.
Se qualquer head mudar, revalidar o delta. A autenticação de staging não
é prova de TLS, proxy/ACL de produção, identidade live ou #538.

## Preparação de ACL/configuração futura (sem publicação)

A origem fica desabilitada por padrão. Na janela autorizada, o operador
deve identificar os UIDs efetivos e o GID do grupo exclusivo de leitura
antes de configurar os quatro parâmetros privados:

- ANDY_OPS_ORCHESTRATOR_PROJECTION_DIR: diretório absoluto dedicado, fora
  de raiz estática, journal, logs e material de autenticação;
- ANDY_OPS_ORCHESTRATOR_PRODUCER_UID: UID efetivo do produtor;
- ANDY_OPS_ORCHESTRATOR_PROJECTION_GID: GID efetivo usado na publicação;
- ANDY_OPS_ORCHESTRATOR_READER_UID: UID efetivo do leitor.

Guardar o ambiente com modo 0600, fora da raiz estática; não incluir
valores reais em Git. Provisionar diretório 0750 sob dono produtor/grupo
exclusivo; leitor não-root distinto, membro desse grupo, sem permissão
de escrita. A publicação atômica deve ocorrer com grupo efetivo
configurado desde a criação do temporário, modo 0640, e preservar UID/GID
em cada rename: mudar o grupo apenas do arquivo anterior não basta.
Não adicionar bit setgid implicitamente (o leitor exige modos exatos).
Validar ancestrais, UID/GID, modos e ausência de ACL que conceda acesso
indevido. Journal/credenciais em guarda distinta, sem conceder leitura
por esse grupo. Não alterar contas, grupos ou serviço MGMT nesta etapa.

Ensaio de preparação em scratch isolado: configuração privada 0600
com identidades sintéticas, escritor sintético root com EGID do grupo
de leitura e leitor não-root existente distinto, sem alterar contas.
Duas publicações sucessivas (temporário, chmod 0640, fsync, rename,
fsync do diretório), inode mudou, ambas fresh; leitor não pôde abrir
snapshot para append, criar substituto no diretório, ler journal
sintético ou ler arquivo de ambiente privado. Não foi invocado
o produtor #535, não houve credenciais reais nem mudança no proxy ou
MGMT. A configuração e ACL reais, segregação do MGMT root e integração
com produtor vivo continuam pendentes de gate e janela próprios.

## #541 — integração pontual de fonte real, candidata (sem ativação)

O produtor canônico continua sendo controller.py; o consumidor continua sendo
orchestrator_observability.py e a rota GET existente. Não há segundo backend,
publicador de checks, loop, serviço, novo listener, acesso do painel ao journal
ou autoridade derivada da observação.

Novo modo mutuamente exclusivo `--observe-queue-once`: uma consulta paginada
Project V2 via o leitor existente, com deadline absoluto de 30 s; nenhuma
instância de Journal, Runner, NativeRelease, claim, tick ou retorno. O arquivo
config deve delimitar o repositório/Project já existentes e pilots vazio. O
argumento --state só delimita uma origem proibida para a saída; não abre nem
cria estado. Salva exclusivamente state-v1.json atomicamente no diretório
pré-provisionado, separado do journal e da projeção histórica. O UID e GID
efetivos do produtor devem coincidir com os do diretório. Não dá ao MGMT
credenciais GitHub. Preferir credencial dedicada somente leitura em futura
janela; nunca exportar token para MGMT. O ensaio usou a leitura GitHub
institucional já autorizada, não prova privilégios mínimos desse token.

Extensão v1: observation_scope ausente equivale a runtime (sem alteração do
contrato do piloto histórico). queue_only exige mode=inactive, health=unknown,
running_count e pending_reconciliation_count nulos, running e last_return
nulos, slot_limit=1 (capacidade prevista, não ocupação observada). A idade
e última coleta referem-se à fila. Sucesso ou falha não inferem sessões,
PIDs, saúde, reconciliação ou recibos. Consumidor anterior rejeita a extensão
em vez de mostrar zeros; atualizar ambos apenas em janela aprovada. Falha
na coleta publica queue=null e outcome=error; a validade permanece limitada,
sem reutilizar cache. Ausência, falha de ACL, inválido e stale continuam
distintos. A atualização é pontual, não promete telemetria contínua.

Opcional --historical-projection-dir lê SOMENTE state-v1.json de uma
projeção anterior inativa, expirada, UID produtor, arquivo regular e
permissões limitadas; tamanho máximo 128 KiB, sem symlink/hardlink final.
Origem explicitamente indicada pelo operador, não descoberta pelo browser.
Valida timestamps UTC, schema, SHA, issue, resultado e contadores. Publica
apenas historical_return com timestamp original e source_observed_at;
não atualiza a idade do recibo nem o converte em last_return atual. Não
publica paths, journal, logs, comandos, identidade de processo ou tokens
de autenticação. Falha da origem histórica aborta essa coleta; omitir a
opção permite coleta de fila sem recibo histórico. Snapshot stale não
exibe dados runtime, inclusive recibos; não refrescar artificialmente.

### Runbook para janela futura (não executar em produção nesta etapa)

1. Conferir decisão e SHA integrado/checks, estado inativo e marker #538
   preservado. Definir diretório local de projeção dedicado e separado do
   journal, histórico e raiz pública; produtor e leitor com identidades
   distintas, grupo de leitura exclusivo. Preparar diretório 0750, dono
   produtor/grupo leitor; escritor executa com EGID leitor, arquivo 0640
   por rename. Verificar ACL efetiva e ancestrais. Não criar/alterar contas
   ou grupos sem autorização operacional. MGMT atual root não fornece
   isolamento DAC: não alegar isolamento real até revisar o serviço.
2. Com checkout verificado e configuração privada de leitura (pilots={}),
   executar manualmente uma única coleta, usando os placeholders privados:

   ```sh
   python3 -B ops/github-orchestrator/controller.py \
     --config "$READ_CONFIG" --state "$JOURNAL_EXCLUSION" \
     --observe-queue-once --projection-dir "$PROJECTION_DIR" \
     --historical-projection-dir "$HISTORICAL_PROJECTION_DIR"
   ```

   Omitir a última opção se não houver origem histórica verificável.
   Comprovar grupo efetivo, modos, digest, data e leitura autorizada.
   Não usar watch/live/window, cron, timer nem invocar Codex.
3. Somente em decisão de publicação própria: backup da configuração MGMT
   e artefatos existentes; publicar delta consumidor pelo procedimento
   vigente do painel e configurar privadamente os quatro parâmetros já
   documentados com os UIDs/GID e diretório verificados. Manter auth
   existente; testar 401 sem credencial, GET autenticado, POST negado,
   dados fresh, expiração, ausência, ACL, COMPUTE íntegro e sem processo
   novo. Nenhum acesso anônimo ou credencial do produtor no painel.
4. Rollback: repor backup exato do consumidor e ambiente (ou remover só
   os quatro parâmetros previamente ausentes), revalidar disabled e
   COMPUTE; não tocar journal, histórico, marker, credenciais, slots,
   serviços alheios ou tarefas GitHub. Recolhimento de staging separado.

Esta preparação atende ao propósito fundador: tornar a fonte real
compreensível sem transformar observação em autorização. Não é prova
de automação contínua, orçamento global, isolamento de produção ou
homologação de supervisor. Ciclo de vida, limites de consumo, escolha de
modelo/esforço e auditoria manual permanecem sob os gates do #541.

## #552 — identidade e saúde de execução (candidato, não ativado)

A extensão opcional `execution_health` do snapshot v1 é uma lista de
issue, run ID e attempt ID opacos, estado, motivo fixo, idade do heartbeat e validade
individual em segundos (até 8). O leitor calcula a expiração e o navegador
invalida a linha independentemente do TTL global. Origem ausente, lista
vazia ou overflow superior a 256 não provam zero processos. A projeção
queue_only não pode afirmar saúde. O controlador continua single-slot;
o correlacionador aceita múltiplos attempts/owners para o futuro #554
sem alterar admissão, tokens, orçamento, autoridade ou capacidade declarada.

A fonte Linux compartilhada `linux_processes.py` conserva a leitura ps
e o filtro visual do CHAT/CONSOLE. A prova de identidade utiliza os campos
kernel de /proc (PID, início em ticks, sessão, host e boot) e a unidade,
invocation ID e inode/device do cgroup já verificados pela contenção
nativa. Nenhum destes identificadores privados, argumentos ou conteúdo é
publicado. O vínculo issue/run/attempt nasce no journal antes do lançamento;
o binding verificado é registrado ao iniciar a unidade e checkpoints de
lease atualizam a observação (coalescimento de 2s, checkpoints privados até 128; divergências não são
coalescidas). Uma falha de aquisição ou persistência não concede evidência.
Amostras antigas após reinício/boot diferente não demonstram presença.
Para registros pendentes fora do slot ativo, a projeção pode inspecionar
a identidade local verificada sem sinalizar ou alterar unidade. O mesmo
run/attempt não é relançado por essa observação.

Estados:
- active: presença exata recente e heartbeat explícito de checkpoint;
  **não prova progresso de inferência ou resultado**.
- waiting: fase explicitamente registrada waiting_ci/waiting_dependency,
  presença e heartbeat válidos. O piloto documental atual não produz
  essas fases; o escalonador futuro deverá registrar sua evidência.
- unknown: amostra ausente/inválida/expirada, boot ou identidade divergente,
  heartbeat indisponível ou recibo já registrado sem prova conclusiva.
- suspect_inactive: presença verificada recentemente, heartbeat >12s.
- terminated_without_return: ausência confirmada de unidade/cgroup com
  vínculo exato e devolutiva ainda não confirmada.
- orphan: presença exata com controlador inativo ou projeção recente
  incompatível com Em execução. Status GitHub isolado não prova órfão.

O journal conserva a última assinatura estado/motivo por tentativa e
conserva recibos privados dos alertas de transição suspeita/órfão/término ainda pendentes (até 32, overflow explícito, sem descartar os anteriores); nenhuma
transmissão automática ou ACK Zabbix foi adicionada. A falta de evidência
isolada não gera alerta de paralisação. #530 continua canal de transição
de Project; eventual entrega destes alertas pelo canal existente exige
contrato de leitura/ACK/TTL homologado, sem novo coletor, banco ou decisão
de despacho. A reconciliação de retorno existente continua autoridade
procedimental: nenhuma ausência, silêncio, CPU baixa ou heartbeat autoriza
sucesso, cleanup, repetição ou fechamento. Contenção e auditoria manual
permanecem inalteradas. O estado de alerta não é prova de entrega.

Provas offline: `python3 -B -m unittest discover -s tests -p
test_execution_health_552.py -v` e suites focais controlador, leitor,
COMPUTE e UI. Identidades e timestamps são sintéticos; não há execução
real de agentes nem publicação. O custo de leituras e fsync nos deadlines
da contenção, a presença de múltiplos agentes reais, recuperação de host,
entrega de alertas e ACL real não foram homologados; são gates posteriores.
O propósito fundador é tornar evidências de atividade inteligíveis ao
proprietário sem transformar observação em autoridade. O contrato não
certifica inteligência contextual, execução multiagente ou produção.

### Complemento obrigatório #552 — silêncio não é paralisação

A projeção distingue heartbeat de contenção, evento recente de sessão/turno
Codex, terminal e checkpoint de workspace. A fonte nativa observa o prefixo
completo do JSONL privado já coletado pelo harness, limitado a 256 KiB,
sem copiar texto ou thread ID; eventos fora da sequência suportada, arquivo
antigo, parcial ou inacessível produzem ausência de evidência. A idade usa
mtime como limite conservador de observação recente, convertido para o
relógio monotônico; novo contador é registrado apenas para o mesmo binding
e tentativa. Turno aberto é evento testemunhado, não diagnóstico de
raciocínio interno; turno encerrado não é sucesso de operação. Buffering
do stdout pode ocultar eventos até flush: nesse intervalo o progresso é
desconhecido. A classificação de atividade por lease não é progresso.
O próprio CHAT/CONSOLE publica terminal observado ou desconhecido e estado
do agente desconhecido; sessões vazias, chamadas recentes e mtime não
provam o estado de agente. Sem vínculo autorizado entre worktree/issue/attempt
um mtime de chat remoto não é atribuído a um chamado. O contrato aceita um
checkpoint de workspace identificado como indício recente, não heartbeat;
a efetiva aquisição desses checkpoints de chats remotos fica desconhecida
até uma fonte correlacionada ser disponibilizada. A coleta queue_only pode
enumerar números dos chamados Em execução com run/attempt nulos e saúde
unknown, sem afirmar runtime, sem Project item IDs. A UI apresenta progresso
separado da saúde e o expira em 30s; não altera timeout operacional.

## #559 — evidência de atividade manual (candidato offline, não ativado)

Extensão opcional v1 `manual_presence` (status ok, overflow ou unavailable;
rows saneadas). Não reutiliza estados de saúde #552. A origem é comentário
GitHub, não processo ou sessão ChatGPT. O Project fornece exclusivamente
estado administrativo e, quando disponível, estado observado da dependência
declarada; não comprova causalidade. A saúde do chat permanece desconhecida.
Tentativa opaca é correlação procedimental, não identidade, autenticação,
lock ou autorização; a mesma conta pode registrar vários executores.

A integração usa exclusivamente o observador existente `--observe-queue-once`
com configuração opt-in `manual_presence: true`, desabilitada por padrão no
exemplo. Nenhum novo daemon, credencial, endpoint ou controle. Não executar
essa opção operacionalmente sem decisão posterior. O controlador de despacho,
journal, gates nativos, capacidade, orçamento, TTLs de saúde 8/12/30 s e
publicação MGMT permanecem inalterados. Se uma projeção antiga não publicar
essa extensão, a aba continua funcionando. Admissão da extensão inválida
retorna unavailable sem invalidar a projeção v1 restante.

Registro mínimo: o comentário de assunção/retomada deve preservar o texto
canônico GitHub-first (e prefixo EXECUÇÃO), seguido de um bloco de código
com linguagem `andy-manual-presence-v1` e uma única linha JSON. O comentário
de decisão precedente precisa ter prefixo AUDITORIA, autoria da conta
configurada e timestamps de fonte imutáveis. Exemplo **sintético**:

```andy-manual-presence-v1
{"repo":"escossio/attention-router","issue":900001,"attempt":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decision":123,"kind":"claim","previous":null,"phase":"progress","dependency":null,"pr":null,"sha":null,"observed_at":"2030-01-01T12:00:00Z","evidence_ref":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}
```

Campos exatos. kind claim/checkpoint/resume, phase progress/waiting_ci/
waiting_dependency. Checkpoint mantém tentativa e decisão; resume identifica
previous da tentativa anterior e gera tentativa nova. Uma nova decisão de
auditoria invalida a vinculação; nova claim após decisão inicia novo contexto,
com ID nunca iniciado no histórico completo, inclusive decisões anteriores.
Um registro de execução legado não vinculável mantém unknown; conflito
não pode ser resolvido por novo checkpoint. evidence_ref é nonce opaco único
por evento (32 hex, sem conteúdo privado), não prova criptográfica de trabalho.
Horário observado UTC não posterior à criação GitHub, atraso máximo 60 s;
não recicle identificador nem horário. Criar registro na assunção, retomada,
mudança significativa de fase/progresso, nunca por polling. Edições,
duplicatas, timestamps futuros, autoria divergente, evento fora da tentativa,
histórico incompleto e conflitos ficam unknown. Não editar históricos. O
modelo é conservador: qualquer evento estruturado inválido na janela lida
pode tornar a tentativa inteira desconhecida; exigirá reconciliação posterior.
Não interpreta prosa livre como evidência, nem usa identidade GitHub como
autenticação independente de chat.

O único vínculo de CI nesta etapa é PR+SHA explicitamente declarados;
confere PR aberto/head/repo antes e depois dos checks do SHA exato, com
filter=all (inclui runs anteriores com mesmo nome). "Checks observados encerrados"
não é êxito, certificação, histórico integral de suites nem atomicidade REST. Sem vínculo ou resposta completa fica unknown.
Não inferir atividade de commits/PRs não vinculados, nem coletar logs,
prompts, conversas, comandos, tokens, identificadores privados ou detalhes
brutos. Uma dependência ausente do inventário é declarada, não verificada.

Limites: intervalo operacional futuro 30–60 s, no máximo 8 issues/observação
(overflow explicito sem fanout, até 256 linhas administrativas). Usa a
leitura existente issue + páginas por total + revalidação, teto de 100
comentários (3–4 chamadas/issue); CI opcional mais 3 chamadas/issue, apenas
em checkpoint recente. Teto adicional teórico 56 chamadas, janela global
12 s para as consultas adicionais, sem retry e sem fallback pesado;
timeout/overflow retornam unknown. Não há paginação ilimitada dos checks:
mais de 100, IDs duplicados, status desconhecido, discrepância no total ou drift do PR retornam unknown; não altera
`native_checks` nem os gates do #557. Contagem e latência reais deverão ser
medidas numa janela autorizada, não implicitamente certificadas por fixtures.
Latência ideal de detecção: intervalo 30–60 s mais tempo de coleta (até 12 s
adicionais) e polling UI até 5 s; não é SLA. TTL da evidência checkpoint
120 s desde horário declarado, nunca desde polling; CI 60 s desde consulta.
Snapshot geral conserva sua validade de fila; navegador invalida separadamente
a cada segundo, mostra fase e checkpoint expirados como históricos. Uma
ausência de checkpoint não autoriza reiniciar, despachar, alertar ou executar.
Nenhuma nova integração Zabbix, AGT/workspace ou acesso a sessões privadas.

Validação offline: `python3 -B -m unittest discover -s tests -p test_manual_presence_559.py -v`,
`test_orchestrator_mgmt.py`, `test_execution_health_552.py`,
`test_orchestrator_token_budget.py`, `test_github_orchestrator.py` e
`node --test tests/test_orchestrator_mgmt_ui.cjs`. Na fixture integrada de oito issues com 100 comentários e CI vinculado,
56 chamadas a custo simulado de 100 ms totalizaram 5,6 s; custo de 3 s
por chamada consumiu a janela de 12 s após quatro chamadas, sem CI confirmado.
Falha global não gerou fanout; desligado, nenhuma consulta adicional.
Preview Chromium sintético com CSS real da aba em 1440/390 px confirmou
as colunas separadas e o wrapper restrito à largura disponível. Não constitui
homologação do runtime, latência real de API ou layout da implantação live.
