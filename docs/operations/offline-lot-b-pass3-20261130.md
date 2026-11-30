# Lote B — terceira passada local de 30/11/2026

**Estado: PARCIAL.** Continuação de offline-lot-b-pass2-20261130.md.
HEAD fe3d7ea9aaf2f68581745e31d9cca5d82afc216f. Lote A NO_GO/RC-001
e Lote C bloqueado permanecem. Sem commit, publicação ou operação produtiva.

## Entrega
- existing_context_authority.py: resolver compartilhado dos insumos da
  autoridade a partir do pacote existente. Escopo OWNER, DSNs dos dois papéis
  restritos (validador existing_reader_url), chave de epoch e montagem do
  anchor.sqlite. Confere hashes, modo privado, montagem e transportes.
  Não imprime credenciais, não conecta nem provisiona na preparação.
  O executor legado reutiliza o resolver depois da aprovação e do hold;
  revalida pacote, estado, marcador e referência antes da mutação.
- offline_v2_preflight.py: valida material da autoridade no pacote PREPARED,
  exige diretório de epoch inicialmente vazio, confere escopo/ambiente/ID.
  A revisão posterior pode ler o anchor já existente sem provisioná-lo.
- execute_offline_database.py: composição canônica continua CI03-only,
  APP_ENV=test, PostgreSQL descartável. Modo opcional runtime_directory
  usa material do pacote de fixture e rejeita DSN divergente, material
  paralelo e referências externas à pasta descartável. Vincula pacote
  e digest do anchor ao journal/recibo; revalida insumos e anchor na
  reconciliação. Mantém formato e caminho de fixture anteriores.
- existing_runtime_release.py: inspeção de handoff de fixture vinculada ao
  mesmo pacote e hash do anchor. Não escreve marcador de autoridade,
  não inicia serviços e não equivale a comprovação de admissão viva.
- Os sete casos novos verificam material, DSN divergente, montagem/segredo/
  anchor incorretos e substituição de anchor após handoff.
  O teste de handoff utiliza bytes sintéticos, não uma autoridade real.

## Evidências
117 testes dirigidos PASS (PID 1931816); bateria ampliada 608 PASS, 19
avisos de depreciação, 25 módulos, código 0 (PID 1943100), Ruff e
git diff --check PASS. Ambiente de desenvolvimento existente,
PUBLIC_POSTGRES_TEST_URL removida, sem cache e bytecode. Sete casos novos;
a diferença restante para os 584 anteriores é a inclusão do módulo
test_context_existing_ingress.py. Nenhum ensaio nativo ou PostgreSQL real
novo foi executado; as provas anteriores continuam vinculadas aos hashes
da época.

SHA256:
- ops/context-canary/offline_v2_preflight.py: 29d1e93b46074518c48429d5ee1e71fe0253fdf3e04136e67ae96f6254bdc3ea
- ops/context-canary/execute_offline_database.py: 74b0b30d6716680b96c65a83fb4a8fdd3e904c0e00f5866b2958084b2741fc34
- ops/context-canary/existing_runtime_release.py: a13e3d14462d27b0e1f01b6901b8dd77b381a1730932c6c390b20da3861f7d11
- ops/context-canary/existing_context_authority.py: efacfb029a2e3de54eb5642c00c0cf240aeb76e177f0fa39e28d6be912b9cc46
- tests/test_offline_v2_preflight.py: 28ccd5aea3778a5b64745941b63201d3191df29c9d9ddd3cf41497956656cf87

Documentos históricos inalterados:
- offline-lot-a-evidence-20261130.md: 64a55f9d35132f8f68a673840bdc46eceff00d6da753c2631cf4770dfd827b93
- remote-console-limitations.md: f5659cb04c79a1546ad11daf57a6a8fe7d651ae1deea33ebeadc688d0c8db691
- offline-lot-b-pass2-20261130.md: 1af8b0583391c2452be1a82b167583a199ae3819850f9ce1cd9b2394c555d743

## Limites e continuidade
A composição canônica vinculada ao pacote é código candidato; o novo
caminho ainda não foi exercitado com PostgreSQL real. Não confundir
revisão de handoff e bytes sintéticos com prova de autoridade funcional.
O coordenador operacional existente ainda não usa o fluxo offline de
autorização/custódia por fase; permanece a dependência do hold cooperativo.
Faltam integração desse caminho legítimo, prova de ciclo e reabertura,
retomada real dos serviços/API e validação OFF/ON/reversão. A prova deve
conferir também o acesso ao anchor e aos insumos pelos UIDs reais do
runtime, sem copiar credenciais de produção para CI. RC-001 não foi
repetida/contornada. Nenhuma aprovação V2 emitida; Lote A NO_GO, Lote C
bloqueado, sem novo RC. Não avançar para intervenção ou Android sem os
gates e autorização específica. MAESTRO e permissões de escritores fora
do escopo. Decisões locais: reutilização do resolver de autoridade e
modo opcional de pacote de fixture, preservando o caminho histórico.
