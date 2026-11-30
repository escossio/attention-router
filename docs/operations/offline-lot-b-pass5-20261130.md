# Lote B — quinta passada local de 30/11/2026

**Estado: PARCIAL / NO_GO operacional.** Continuação de offline-lot-b-pass4-20261130.md.
Main remota consultada pelo plugin GitHub: protegida em
fe3d7ea9aaf2f68581745e31d9cca5d82afc216f, igual ao HEAD local.
Lote A NO_GO (RC-001) e Lote C bloqueado. Não houve operação produtiva,
commit, publicação, nem nova execução nativa.

## Correção concreta

Em existing_runtime_release.py, single_service conferia a presença de um
volume nomeado em qualquer montagem do contêiner; verify_service conferia
tipo e modo de escrita, mas não o nome do volume em seu destino.
Agora ambos recusam volume nomeado diferente no destino esperado, usando
o nome externo selado. A regressão reproduz dois volumes trocados entre
si; nenhum volume foi criado, removido ou montado na produção. A decisão
local foi fortalecer essa invariante sem alterar a política de rede,
as identidades ou os mecanismos de autorização existentes.
67 testes dirigidos PASS (runtime_release, writer_release, intervention),
Ruff e git diff --check PASS, PID 2287016. Sem banco real ou Docker nativo.
Não somar com a bateria anterior de 628: são conjuntos sobrepostos.

## Dependências operacionais concretas (revisão de código)

1. A geração/publicação V2 existente (existing_operation_records.run)
   usa existing_intervention.load e publication_phase, que exigem
   manifesto e hold cooperativos. Não há caminho offline de publicação.
2. offline_v2_preflight.verify_plan valida registros ligados ao plano
   pré-closure, incluindo artefatos estáticos; não os vincula à
   observação pós-closure e aos recibos canônicos de cada fase.
   verify_operation_record é uma primitiva, não um executor autorizado.
3. OfflineWindow e execute_canonical_fixture permanecem explicitamente
   CI03-only/APP_ENV=test/banco descartável; não converter fixture,
   digest ou booleano em autoridade produtiva. O coordenador CI-only
   chega ao handoff de revisão, sem iniciar serviços.
4. existing_runtime_release.execute exige hold cooperativo e o marcador
   de autoridade. O handoff CI não substitui ambos. Ainda falta a
   composição legítima que verifica custódia e autorização por fase,
   reabertura observada, retomada ordenada e ativação/reversão da API.
5. O harness de PostgreSQL do repositório recusa carga pesada no AGT
   control plane e orienta certificação distribuída do SHA publicado;
   não usar override, AGT produtivo nem outro caminho para contornar.
   CI01/CI02 offline no plugin; CI03 não listado diretamente. Não foi
   tentado executar o ensaio RC-001 ou outros runners recusados.
6. Antes da primeira consulta: a composição nova em PostgreSQL
   descartável e a prova nativa integral ainda precisam de evidência
   legítima. Certificação/publicação e janela produtiva exigem gates
   próprios. O APK existente fica preservado, sem recompilação.

**Ponto de decisão:** a candidata local tem evidência de componentes,
não certificação nem aceite operacional. Não iniciar Lote C. Não
fabricar autorização, retirar guardas ou aumentar testes sintéticos como
substituto das provas faltantes. O próximo avanço material é concluir a
composição operacional sob contrato e validar em ambiente autorizado e
suportado; indisponibilidade dos workers e RC-001 são limites distintos.
MAESTRO e refinamento individual de permissões continuam fora do escopo.
Nenhum novo RC constatado.

## Inventário da candidata

A relação abaixo sela os bytes dos caminhos alterados ou não rastreados
antes de acrescentar este checkpoint e sua entrada em STATUS.md. Não
equivale a um commit, revisão integral de segurança, autorização ou
certificação. Não inclui arquivos ignorados, credenciais ou dados
produtivos. A referência de STATUS.md corresponde ao estado anterior à
entrada desta passada.

- Rastreado modificado: 16; não rastreado: 21.
- SHA256 inventário canônico: 8e53681cb5fc9b3af715b5c81916f1022cc1f7124859b716c74b616f5cd66570
- Digest local do conjunto de fontes do runner: d2de74a45781666ee31191be52b71804b634ac256ff39cb2d15c8d0780bb6989
- AST dos arquivos Python no inventário: PASS.

| Caminho | Estado | SHA256 |
|---|---|---|
| STATUS.md | modified | b6ebfe47adecbf8e4645b2bf9260f49aaede89647c2ef7762124d759a0c7d3ca |
| docs/operations/context-maintenance-drain.md | modified | 7cd8418eecff605c425a015ed4dfd684c5fee946f90489d58c92238d8f2edb71 |
| docs/operations/existing-maintenance-transition-proof.md | untracked | ca6388c5d7ffc0f541a08c8de104f025ac7d0f7a33379d985475b8c300836bfa |
| docs/operations/existing-offline-transition.md | untracked | 515ec9093328ed7e2e17eed03a2e4f06c5b5733cda743f31b28d67be4e4029bf |
| docs/operations/offline-lot-a-evidence-20261130.md | untracked | 64a55f9d35132f8f68a673840bdc46eceff00d6da753c2631cf4770dfd827b93 |
| docs/operations/offline-lot-b-pass2-20261130.md | untracked | 1af8b0583391c2452be1a82b167583a199ae3819850f9ce1cd9b2394c555d743 |
| docs/operations/offline-lot-b-pass3-20261130.md | untracked | 9e0f1e3d29a7b0e61f1d82a21d9b42c0ddf497925b21a00b46f1e6515ab679a3 |
| docs/operations/offline-lot-b-pass4-20261130.md | untracked | bdc4186a22e818601e9576d35293d5b55af25c1f9e324b32a0aaa42efb72f8f1 |
| docs/operations/offline-lot-b-progress-20261130.md | untracked | d30f409152104348923ee86a4225750cc77074bca0b3876e6cd59f69b491055c |
| docs/operations/remote-console-limitations.md | untracked | f5659cb04c79a1546ad11daf57a6a8fe7d651ae1deea33ebeadc688d0c8db691 |
| ops/context-canary/execute_existing_window.py | modified | 0aee796e7e500c3b4b730321841d26291bf62e2dd4f17a323c5d582e9b9b6c07 |
| ops/context-canary/execute_offline_database.py | untracked | 883017993fc8d1fa11721384c51bc8887cd5a6f3079b5297ab6f499469b6a148 |
| ops/context-canary/existing_context_authority.py | modified | efacfb029a2e3de54eb5642c00c0cf240aeb76e177f0fa39e28d6be912b9cc46 |
| ops/context-canary/existing_failure_receipt.py | untracked | 8a3199dfcef9cc0be6c1bd1921f594303d2f1f40b77c1e89585271c2a5ed932d |
| ops/context-canary/existing_intervention.py | modified | db50cb1f4ed4506d5ff4403bb87bd9df7346b27b7b2f2a6413d93f4ca5917633 |
| ops/context-canary/existing_runtime_release.py | modified | f3750d9049b9896022062ae83b3ecaa52cbf64db6ee5236ccba3ca5b1b3e1f5e |
| ops/context-canary/existing_worker_stop.py | modified | 9017320ceeb21118456dcba545169b2310e6afe7aeaf510fd3fb1f719c1f5c05 |
| ops/context-canary/existing_writer_custody.py | modified | 07380452c5d45b245d3d6a8270fb422647aa5b190e5e6b96311d3d5df695b135 |
| ops/context-canary/existing_writer_release.py | modified | 1e2a4f61a7218236a72b70e96803d39c441136800ddeb1df0b589fcab28ec8bc |
| ops/context-canary/offline_backup_evidence.py | untracked | c0ca2938717268d91a16e01cc101ca46e989ca9c7b252479fc343c619bff7ed0 |
| ops/context-canary/offline_v2_preflight.py | untracked | 79c0c6b9ea83de5c07cd8b4bc71445a9a43717ee59c24bfdc25b2eb0c7530344 |
| ops/context-canary/offline_window.py | untracked | 959a233979db786b2b52049f97997370f06defc7c104fd01f763546e75d54e22 |
| ops/context-canary/prove_existing_maintenance_transition.py | untracked | 6785aea71dc85ace343928dbab044ea0d36185e26da98a388a6ecec4e370840b |
| ops/context-canary/release_roles.py | modified | d0ebcdea775d6db21ba2567d6726cb5cd60951818c1678945b629ddddcbcfbec |
| ops/context-canary/release_schema.py | modified | ff6407e6c2f1f0402b11582166adee242e533408a73d26e4a2a8eea7e70fcb5a |
| ops/context-canary/restore_existing_backup_worker.py | modified | 1542a89efa17f57972860b075f8ab42406d215daa4b6d0bace8cffada0821191 |
| tests/test_existing_command_refusal.py | untracked | db4051a416d85fce23d2b02f239ebd138817f175c6b8767e8de3f1cde145c352 |
| tests/test_existing_failure_receipt.py | untracked | c28c418a0cc4dc76e94fa55026ee24517fc2fcedf17546622f291ec316f69cbb |
| tests/test_existing_gate_access.py | modified | 49b0c172ee3c1cb3938e827bddcf50a4026e95abfdbba64a5979db60d8e8932e |
| tests/test_existing_intervention.py | modified | 4c734506b8cb6d4007ce86610f5d71529d15a38ca2576ce0662642d482b459cf |
| tests/test_existing_runtime_release.py | modified | f24be5d1ba9006109c4a3d687fe3fc4f39c0f9fcc01567f2315e8e569a8c16e6 |
| tests/test_existing_window.py | modified | 2c3c069964d88d79ec70978a0e9ae38afb4e1cfe9586d21fa1fa036f73496586 |
| tests/test_offline_backup_evidence.py | untracked | 7bc7545964b1104e0f737107913a4cb7db433e06b9f838801ae5590dd4fb6288 |
| tests/test_offline_canonical_phases.py | untracked | 280cff63cd2f2f419ed2fb2b3ee75a340694eb994eac5b31bd63686974714276 |
| tests/test_offline_database_executor.py | untracked | e350d84e11f23043e1c4070281c955c7c36b7914678986bae86438ac176cf7b0 |
| tests/test_offline_v2_preflight.py | untracked | 7bac7581486e047ddf98f75c2d039ec6643e85b7aad440149577f9f99fda1076 |
| tests/test_restore_worker_readiness.py | untracked | 2c28f47862d199c291c75f0424ed4bce1d265fd11c051c49d0600eefaaa4ee14 |
