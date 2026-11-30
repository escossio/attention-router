# Lote B — sétima passada local de 30/11/2026

**Estado: PARCIAL.** Continuação de offline-lot-b-pass6-20261130.md.
HEAD fe3d7ea9aaf2f68581745e31d9cca5d82afc216f. Lote A NO_GO/RC-001
e Lote C bloqueado. Sem commit, publicação ou intervenção produtiva.

## Entrega

- execute_offline_database.py: modo opcional BOUND_CI_FIXTURE, separado
  do formato histórico. Conserva as aprovações iniciais de fixture antes
  da admissão e exige uma decisão adicional sintética por fase, somente
  após observar a exclusividade. A referência vincula tentativa,
  fronteira, insumos, observação e recibos anteriores. Persistência
  durável do contexto e da decisão antes da transação.
- A decisão version 3 de fixture tem validade máxima de 30 minutos,
  referência específica, IDs distintos das decisões iniciais e das demais
  fases e origem SYNTHETIC_CI_ONLY. Recusa GITHUB_V2; não é autorização
  real. Confere validade e backend fixado antes, dentro e após a
  transação. No caminho com bundle v2, reconfere inventário parado nas
  fronteiras de fase e antes de reabrir. Resultado ambíguo fica
  UNCONFIRMED, sem repetir ou reabrir automaticamente.
- O handoff revisa observações, referências, horários históricos,
  recibos e aprovações encadeados; informa BOUND_CI_FIXTURE ou
  LEGACY_CI_FIXTURE, sem autorização ou prova de admissão viva.
- existing_intervention.py: encaminha o provedor opcional de decisões
  sintéticas ao executor canônico e exige o modo correspondente no
  handoff. Mantém CI03-only/APP_ENV=test/DB descartável e o caminho
  histórico. Não é entrada produtiva, não chama o publicador V2.

## Evidência

167 testes dirigidos PASS, código 0, PID 2492691, seis módulos:
offline_database_executor, offline_v2_preflight, offline_backup_evidence,
existing_intervention, offline_canonical_phases, existing_runtime_release.
Seis novos casos parametrizados: sequência válida, referência errada,
ID reutilizado, expiração, origem real indevida e mudança de custódia.
Ruff nos três arquivos alterados e git diff --check PASS. Ambiente de
desenvolvimento existente, PUBLIC_POSTGRES_TEST_URL removida, sem cache
ou bytecode. Observações de banco e transações simuladas; não houve
prova PostgreSQL real, Docker nativo ou emissão de registro GitHub.
Não somar com testes das passadas anteriores.

SHA256:
- ops/context-canary/execute_offline_database.py: 02731eaf6fe27af6ed5969d02db40bf25d7df3017987814a6b7160cc53437f12
- ops/context-canary/existing_intervention.py: 776907190f28e3f647f61042a460acf550094c7cd75c86263ff88de9153ab183
- tests/test_offline_database_executor.py: 87a9b90239a05983b4d33a12f248b5b37e4126cbc8b5a55fefe5e948a24f9987

## Limites e próxima decisão

A opção de decisões por fase demonstra a ordem do executor em fixtures;
não integra o verificador/publicador GitHub V2 real à execução. A opção
é explícita, não substitui as guardas e não muda o formato histórico.
Ainda falta comprovar custódia e autorizações reais, procedência dos
recibos e ciclo de retomada OFF/ON/reversão. O novo modo não foi ensaiado
com PostgreSQL real ou inventário Docker real. Não repetir a operação
recusada RC-001, não usar AGT produtivo como bancada, não inferir
disponibilidade atual do CI de testes passados. A passagem a um ensaio
integrado legítimo exige ambiente suportado e os gates de certificação
e autorização correspondentes. Não tratar novas fixtures como solução
do bloqueio operacional. MAESTRO e permissões individuais fora do escopo.
Nenhum novo RC constatado.
Decisão local: modo opcional sintético version 3 separado dos registros
GitHub V2, preservando compatibilidade e guardas.
