# Lote B — quarta passada local de 30/11/2026

**Estado: PARCIAL.** Continuação de offline-lot-b-pass3-20261130.md.
HEAD fe3d7ea9aaf2f68581745e31d9cca5d82afc216f. Lote A NO_GO/RC-001
e Lote C bloqueado preservados. Sem commit, publicação ou operação produtiva.

## Entrega
- offline_backup_evidence.py: extração de verify_artifacts para revisão
  estática sem inspeção Docker; valida semântica do recibo de restauração,
  snapshot inicial, revisão 0067, claims, hashes e janela temporal.
  Metadados JSON são vinculados aos bytes analisados. verify_bundle
  preserva a inspeção real do inventário parado e confere os pins.
- offline_v2_preflight.py: plano version 2 reutiliza verify_artifacts,
  recusando recibos incoerentes mesmo quando os hashes são recalculados.
  Pré-voo permanece sem autorização operacional.
- offline_window.py: observação contém digest da identidade do banco;
  reabertura retorna observação confirmada e pode ser reconferida nas
  mesmas conexões fixadas. Restrição CI03-only intacta.
- execute_offline_database.py: no caminho canônico com runtime vinculado,
  exige confirmação e reconfirmação da reabertura, identidade compatível
  com a fronteira de backup, zero backends adicionais e transações
  preparadas. Persiste observação/hash no journal. Handoff confere e
  retorna os vínculos, sem afirmar observação viva posterior.
- existing_runtime_release.py: review_offline_stopped_baseline observa
  o inventário selado e a instância original da API, com recibo de parada,
  identidade Compose, imagem e configuração compatíveis. Não inicia
  serviços; não autoriza runtime nem substitui a guarda cooperativa.
- existing_intervention.py: execute_offline_database_fixture integra o
  executor canônico fixo CI-only ao handoff e, quando existe fronteira
  verificada, revisa a API parada e compara identidade do banco/custódia.
  Não é CLI ou entrada produtiva. Retorna próxima operação runtime_apply
  explicitamente não autorizada; fixture sintética não afirma custódia real.

## Evidência
154 testes dirigidos PASS (PID 2196895). Bateria ampla de 25 módulos:
628 PASS, 19 avisos de depreciação, código 0 (PID 2204927); Ruff nos 11
arquivos alterados e git diff --check PASS. 20 novos casos em relação aos
608 da passada anterior. Testes com fixtures/inspeções simuladas, ambiente
de desenvolvimento existente, PUBLIC_POSTGRES_TEST_URL removida, sem
bytecode/cache. Nenhuma execução real nova de PostgreSQL ou Docker nativo.
A primeira tentativa de anexar testes parou em uma assertiva do script
de edição (decorador genérico já existente), depois de escrever dois
arquivos; o restante foi reconciliado e a bateria final passou.
Não é falha do produto nem nova ocorrência RC.

SHA256:
- ops/context-canary/offline_window.py: 959a233979db786b2b52049f97997370f06defc7c104fd01f763546e75d54e22
- ops/context-canary/offline_backup_evidence.py: c0ca2938717268d91a16e01cc101ca46e989ca9c7b252479fc343c619bff7ed0
- ops/context-canary/offline_v2_preflight.py: 79c0c6b9ea83de5c07cd8b4bc71445a9a43717ee59c24bfdc25b2eb0c7530344
- ops/context-canary/execute_offline_database.py: 883017993fc8d1fa11721384c51bc8887cd5a6f3079b5297ab6f499469b6a148
- ops/context-canary/existing_runtime_release.py: 8ec930b7dd874f5b21ebc4825f0beb88662e526e789f532bd53393c97d820d9d
- ops/context-canary/existing_intervention.py: db50cb1f4ed4506d5ff4403bb87bd9df7346b27b7b2f2a6413d93f4ca5917633
- tests/test_offline_backup_evidence.py: 7bc7545964b1104e0f737107913a4cb7db433e06b9f838801ae5590dd4fb6288
- tests/test_offline_v2_preflight.py: 7bac7581486e047ddf98f75c2d039ec6643e85b7aad440149577f9f99fda1076
- tests/test_offline_database_executor.py: e350d84e11f23043e1c4070281c955c7c36b7914678986bae86438ac176cf7b0
- tests/test_existing_intervention.py: 4c734506b8cb6d4007ce86610f5d71529d15a38ca2576ce0662642d482b459cf
- tests/test_existing_runtime_release.py: bc002e935036f1c25f9e2fbb199236d98aea19f83d1e241072eb16c949c1ebef

Preservados:
- offline-lot-a-evidence-20261130.md: 64a55f9d35132f8f68a673840bdc46eceff00d6da753c2631cf4770dfd827b93
- remote-console-limitations.md: f5659cb04c79a1546ad11daf57a6a8fe7d651ae1deea33ebeadc688d0c8db691
- offline-lot-b-pass3-20261130.md: 9e0f1e3d29a7b0e61f1d82a21d9b42c0ddf497925b21a00b46f1e6515ab679a3

## Limites e continuidade
O coordenador agora integra a composição de banco e o handoff em CI,
mas não executa um runtime offline nem consome registros V2 reais.
A ligação real entre autorização específica por fase e execução sob
custódia continua aberta. O checkout sujo não é certificável para uso
produtivo. O caminho integrado novo não foi exercitado com PostgreSQL
real; CI01/CI02 offline, CI03 não listado diretamente no plugin.
RC-001 não repetida nem contornada. Nenhum novo RC. Não aumentar a
quantidade de testes sintéticos como substituto da prova nativa.
Restam a integração operacional V2/custódia, confirmação de reabertura
e retomada real OFF/ON/reversão em ambiente suportado e autorizado,
certificação GitHub-first, autorização de intervenção e Android.
MAESTRO e permissões individuais fora do escopo. Decisões locais:
reaproveitar validação semântica dos artefatos, registrar observação de
reabertura vinculada e criar função CI-only no coordenador existente,
sem abrir entrada operacional nova.
