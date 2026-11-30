# Lote B — sexta passada local de 30/11/2026

**Estado: PARCIAL.** Continuação de offline-lot-b-pass5-20261130.md.
HEAD fe3d7ea9aaf2f68581745e31d9cca5d82afc216f. Lote A NO_GO/RC-001
e Lote C bloqueado. Nenhuma publicação, commit ou operação produtiva.

## Entrega

- offline_v2_preflight.py: database_phase_reference deriva uma referência
  distinta da aprovação histórica baseada só no plano, por operação,
  tentativa, insumos de banco/runtime, fronteira de backup, snapshot
  pós-fechamento, exclusividade observada e sequência de recibos anteriores.
  Recusa fronteira sintética, admissão aberta, identidade divergente,
  ausência de predecessor, reutilização de IDs e recibos divergentes.
  Cada predecessor deve vincular seu próprio prefixo.
- review_database_phase: revisão de um registro V2 existente pelo
  verificador canônico, com plano/contexto privados, checkout limpo,
  runner e arquivo OCI conferidos, rechecagem de registro e prazo.
  Recalcula continuidade a partir dos snapshots registrados. Recusa
  aprovação antiga vinculada apenas ao plano. O retorno é
  VERIFIED_PHASE_RECORD_REVIEW_ONLY, production_authorization=false,
  custody_verified=false e predecessor_provenance_verified=false.
  Não consulta banco/serviços, não publica registros e não declara
  autenticidade operacional de recibos anteriores.
- offline_backup_evidence.py: opção include_witness retorna o snapshot
  efetivamente usado na verificação de continuidade, sem alterar o
  contrato padrão do retorno.
- execute_offline_database.py: caminho canônico CI-only com pacote
  runtime vinculado registra esse snapshot em journal privado, ao
  lado da fronteira de backup. A revisão posterior reconstrói a
  fronteira a partir dos snapshots e confere sua igualdade.
  Nenhuma mudança nas restrições CI03-only, nas autorizações de fixture
  ou nos pontos de entrada produtivos legados.

## Evidência

241 testes dirigidos PASS, código 0, PID 2383031. Seis módulos:
offline_v2_preflight, offline_backup_evidence, offline_database_executor,
offline_canonical_phases, existing_operation_records, github_promotion.
Dois novos casos de teste (um composto por três fases e recusas).
Ruff nos cinco arquivos alterados e git diff --check PASS.
Ambiente de desenvolvimento existente, PUBLIC_POSTGRES_TEST_URL removida,
fixtures sintéticas, GitHub/OCI simulados, sem novo ensaio PostgreSQL
real ou Docker nativo. Não somar com baterias anteriores.

SHA256:
- ops/context-canary/offline_v2_preflight.py: 8d46452df94d894b7fa76e71018349d0f90f6a73560d46d9f3191b2799c580be
- ops/context-canary/offline_backup_evidence.py: 8f2833243c635b1ba967c21997c1a0a79873a761ab02d44b93246c5f7d2a8748
- ops/context-canary/execute_offline_database.py: dd1650623246eaa0662e898e4a196bc38156e0bfcddfa97b1a7a3cab5a53d78e
- tests/test_offline_v2_preflight.py: f1b6804912b4e2245fcea304cb82ba813434191f4e17ba6404e3c2dec29c9981
- tests/test_offline_backup_evidence.py: fcdc45407d9e287f44ffe0140cfaf0c1135e031ce7ec6910cb4548064d3251e9

## Limite concreto e continuidade

A referência por fase e a conferência do registro foram implementadas
para revisão, não para execução real. O coordenador operacional ainda
deve derivar o contexto da custódia efetivamente observada, comprovar a
origem dos predecessores, verificar autorização específica antes da
mutação e persistir tentativa/recibo. O mecanismo de publicação V2
continua ligado ao hold cooperativo. Não usar review-only como prova
de execução, nem transformar dados sintéticos em autorização real.
Faltam a integração operacional, prova nativa do Lote A, retomada da API
OFF/ON/reversão e certificação da candidata. Não repetir operações
recusadas, nem aumentar indefinidamente testes de componentes como
substituto da prova integrada. Não houve nova ocorrência RC. MAESTRO e
permissões dos escritores permanecem fora do escopo.
Decisão local: referência separada por fase e persistência do witness
exato, preservando o contrato e os pontos de entrada antigos.
