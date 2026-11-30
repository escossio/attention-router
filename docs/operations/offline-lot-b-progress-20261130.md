# Lote B — composição offline, passada local de 30/11/2026

**Estado: PARCIAL — desenvolvimento local validado por testes sintéticos.**
Base integrada: fe3d7ea9aaf2f68581745e31d9cca5d82afc216f; branch local
fix/maintenance-transition-evidence. Lote A NO_GO (RC-001) e Lote C bloqueado.
Nenhuma alteração produtiva, autorização V2 emitida, publicação ou commit.

## Entrega

- offline_v2_preflight.py: novo formato do plano (version 2) com inputs_sha256.
  A preparação verifica catálogo, ACL, scope OWNER, pacote do runtime PREPARED,
  configuração OFF/ON, gateway baseline, artefato e archive. O segundo estágio
  confere a identidade declarada do banco e os hashes dos arquivos efetivos
  de custódia, stop-spec, backup/roles, expectativa e restauração. Exige
  PENDING_CLOSURE, não aceita booleano de continuidade. Não substitui
  verify_bundle/verify_boundary nem comprova inventário vivo. A aprovação V2
  continua sendo consultada pelo verificador canônico; o resultado permanece
  VERIFIED_PREFLIGHT_ONLY, production_authorization=false e custody_verified=false.
  O formato anterior continua suportado somente no pré-voo.
- execute_offline_database.py: no caminho canônico CI-only, pins de catálogo/ACL/
  scope são conferidos antes de fechar admissão e em cada fase, persistidos
  no journal como database_inputs_sha256 e vinculados a cada recibo. A função
  de pré-voo deriva o mesmo digest. Divergência recusa ou deixa UNCONFIRMED,
  sem reabrir automaticamente. O executor não aceita aprovação V2 real;
  não há conversão entre a aprovação verificada e uma fixture.
- existing_runtime_release.py: separada check_package (verificação estática
  existente) de check (inclui inspeção e validação da instância/Compose).
  O pré-voo offline reaproveita check_package, sem fabricar hold, sem
  alterar os entrypoints legados de execução. Não é executor offline de API.

## Evidências desta passada

327 testes locais PASS, código de saída 0 (PID 1394262, saída final:
"327 passed in 3.44s"). 18 novos casos de teste; a bateria inclui 13 módulos:
offline_v2_preflight, offline_database_executor, offline_backup_evidence,
offline_canonical_phases, existing_runtime_release, existing_context_authority,
existing_gateway, existing_intervention, existing_operation_records,
existing_failure_receipt, existing_gate_access, existing_command_refusal,
github_promotion. Execução com PUBLIC_POSTGRES_TEST_URL removida,
sem cache/bytecode, fixtures sintéticas, sem banco produtivo.
Ruff nos seis arquivos alterados: PASS; git diff --check: PASS.
Sem prova nativa, novo ensaio PostgreSQL real ou certificação oficial nesta passada.
Os números históricos de CI permanecem evidência dos respectivos hashes.

SHA256 atuais:
- ops/context-canary/offline_v2_preflight.py: d6ce3801188d1d9916586af54ed3a4526add2be1ef70c87c7e3060143d37885a
- ops/context-canary/execute_offline_database.py: dd6bc3e9f09a0cd8af4a7e2ddef06e7635e3233d5f74aa302220d2417b8b4ae8
- ops/context-canary/existing_runtime_release.py: 05febdb4791e6c78c3d5c0687e427707462ce2f826aec5e09dfa6f367331bf22
- tests/test_offline_v2_preflight.py: 85be11ec97a19fbef0b8d406d61b879ec98bed21d50cded3798dc6de7c3b6dfb
- tests/test_offline_database_executor.py: bdbce413fd30eac3cc91366880e554f7d907c7085895f1b8c9fc5131a2f00e28
- tests/test_existing_runtime_release.py: be95f7c25189fb76333c25cdf455711187eda7ce5507a2d518b2f1a44caa62c3

## Gates restantes

1. Compor autoridade V2 real e executor por operação/etapa, com referências
   derivadas das evidências reais no instante correto, identificação da tentativa,
   prazo e journal durável. O pré-voo local sujo não pode ser autorização real.
2. Ligar a coordenação existente à prova de custódia/exclusividade, sem
   retirar a restrição CI-only ou substituir verificações por callbacks/flags.
3. Definir e validar retomada pós-reconciliação e reabertura, API OFF/ON,
   authority_disable/canary_disable/runtime_rollback com aprovações próprias,
   preservando 0072, identidade, redes, volumes, ACL e histórico. O runtime
   continua dependente do hold cooperativo nos entrypoints operacionais.
4. Prova nativa integral Lote A continua NO_GO. CI01/CI02 offline no plugin
   nesta passada; CI03 não listado. Não houve tentativa de repetir operações
   recusadas, nem nova ocorrência RC. A evidência anterior, índice RC e
   configuração PostgreSQL autorizada permanecem intactos.
5. Após conclusão/revisão e autorização específica, certificação GitHub-first
   no SHA exato; só depois intervenção produtiva, publicação Android e consulta.

Não alterar o checklist histórico de 38 atividades como se qualquer etapa
integral tivesse sido encerrada. Etapas 2 e 3 seguem parciais; 4–7 pendentes.
A validação da versão 2 do plano e do journal é local e não prova a cadeia
operacional completa. Nenhum MAESTRO, permissão de escritor ou Android
modificado. A decisão de introduzir version 2 do plano e extrair check_package
foi de implementação local nesta passada, sujeita à revisão antes de promoção.
