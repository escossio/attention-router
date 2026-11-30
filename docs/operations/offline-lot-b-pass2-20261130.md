# Lote B — segunda passada local de 30/11/2026

**Estado: PARCIAL.** Continuação direta de offline-lot-b-progress-20261130.md.
HEAD fe3d7ea9aaf2f68581745e31d9cca5d82afc216f; branch
fix/maintenance-transition-evidence. Lote A NO_GO (RC-001) preservado; Lote C
bloqueado. Não há aceite operacional, commit, publicação ou intervenção.

## Desenvolvimento e validação

- execute_offline_database.py: cada fase canônica CI tem um vínculo
  explicitamente sintético, derivado do attempt_id, evidência, insumos,
  fronteira de backup observada e recibos anteriores. O journal armazena
  recibos completos e verifica seus bytes persistidos antes de avançar.
  Conflito no journal não é sobrescrito nem autoriza repetição/reabertura.
  A inspeção de handoff confere hash externo do journal, evidência, insumos,
  sequência, aprovação de fixture, recibos, schema 0072, ACL e digest da
  autoridade. Resultado FIXTURE_HANDOFF_REVIEW_ONLY, sem autorização ou
  observação viva da admissão.
- offline_v2_preflight.py: extração da verificação e rechecagem compartilhadas
  por operação; conserva o pré-voo anterior e usa o verificador canônico V2.
  Testes de runtime_apply, canary_enable, canary_disable, authority_disable
  e runtime_rollback com GitHub/OCI simulados e referência individual;
  referência divergente é recusada. Não houve emissão de comentários V2,
  e a função ainda não compõe um executor real com custódia live.
- existing_runtime_release.py: revisão estática do handoff CI contra pacote
  preparado e insumos canônicos. Não inicia serviços nem escreve marcador
  de autoridade. Estados PREPARED/OFF/ROLLED_BACK exigem gateway baseline,
  ON exige gateway candidato; FAILED continua ambíguo. No entrypoint
  legado, após a verificação V2 e aquisição do hold, reconferir igualdade
  de pacote, estado, autoridade e vínculo antes da mutação; guarda
  cooperativa preservada. Não foi criado entrypoint offline de execução.

## Evidência de testes

584 PASS, 19 warnings (depreciações), código 0, PID 1721846.
22 novos casos nesta passada, 24 módulos na bateria ampliada:
offline_v2_preflight, offline_database_executor, offline_backup_evidence,
offline_canonical_phases, existing_runtime_release, existing_context_authority,
existing_gateway, existing_intervention, existing_operation_records,
existing_failure_receipt, existing_gate_access, existing_command_refusal,
github_promotion, existing_window, existing_worker_stop, existing_writer_custody,
existing_writer_release, existing_writers, restore_worker_readiness,
context_schema_release, maintenance_gate, maintenance_gate_group,
worker_shutdown, owner_direct_text_memory.
Primeira bateria ampla PID 1712017 teve dois ModuleNotFoundError
(jsonschema e cryptography) no venv attention-router. Reexecutada no venv
existente attention-router-public, que já continha as dependências, sem
instalar pacotes. PUBLIC_POSTGRES_TEST_URL removida, sem bytecode/cache pytest.
Nenhum novo teste PostgreSQL real ou Docker nativo. Ruff nos seis arquivos
alterados e git diff --check: PASS. Resultados anteriores continuam válidos
apenas para seus hashes respectivos.

## SHA256 atuais

- ops/context-canary/offline_v2_preflight.py: 07006389bba6c1aabfd77829f18dc6dd921b3ae2093e4920df9b2f2ae6fa8e84
- ops/context-canary/execute_offline_database.py: 56fd90351febb51d981f61348f0149e03a01026ce99ccfa2c2b0d12deb67f15b
- ops/context-canary/existing_runtime_release.py: 73f2ea8afe5467beb5b3a9f7b52b84e88a9f96fc153dc41f21fdb5f047f066f6
- tests/test_offline_v2_preflight.py: aa5b5ec7893fc44514ff8f4aa8b73235014c527dbea35f4d5925ec52e665166b
- tests/test_offline_database_executor.py: 03e159f88f0f8c2926d8a744a0d4230dabf4a6caacca9e0d1c6473f06ca55253
- tests/test_existing_runtime_release.py: 6d380750405efa2b1bd7517bc5c2a480fecb6bde087234a1a40b91eaac45de14

Documentos anteriores conferidos e preservados:
- offline-lot-a-evidence-20261130.md: 64a55f9d35132f8f68a673840bdc46eceff00d6da753c2631cf4770dfd827b93
- remote-console-limitations.md: f5659cb04c79a1546ad11daf57a6a8fe7d651ae1deea33ebeadc688d0c8db691
- offline-lot-b-progress-20261130.md: d30f409152104348923ee86a4225750cc77074bca0b3876e6cd59f69b491055c

## Continuidade e limites

O caminho independente agora dispõe de verificação de registro V2 por fase,
cadeia de recibos CI e revisão estática de handoff. A ligação entre evidência
operacional real, autorização V2 e execução fixa ainda não existe. Próxima
entrega: composição do coordenador existente com evidência real por fase
e verificação de admissão/reconciliação no limite correto, seguida da
retomada API OFF/ON e reversão preservando identidade, ACL e schema.
Não converter fixture em autorização, não fabricar hold ou marcador de
autoridade, não retirar restrição CI-only para contornar RC-001, não repetir
ensaio recusado. Sem novo RC. Não há certificação GitHub do diff local.
MAESTRO e refinamento de permissões fora do escopo. Não houve instalação,
alteração de Android, produção ou aprovação. Checklist histórico não é
percentual de implementação e continua sem encerramento integral.
Decisões locais: domínio de vínculo de fixture separado de V2, inspeção
somente leitura do handoff, conferência de gateway por estado estável e
rechecagem de estado/autoridade/vínculo no entrypoint legado.
