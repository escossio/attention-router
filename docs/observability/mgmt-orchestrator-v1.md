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
