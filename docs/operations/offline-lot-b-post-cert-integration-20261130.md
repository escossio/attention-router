# Lote B — integração local após a certificação de 30/11/2026

**Estado: PARCIAL, sem nova certificação.** A branch e a main remotas seguem,
respectivamente, em `1d469ef8328976ead77d36f9921ce5ca02a4e0e9` e
`fe3d7ea9aaf2f68581745e31d9cca5d82afc216f`. Este checkpoint e as
alterações abaixo são locais, posteriores ao SHA certificado. O checkpoint
`offline-lot-b-certification-20261130.md` conserva os quatro recibos
distribuídos, seus hashes e limites; nenhum foi substituído ou repetido.

## Integração feita nesta árvore local

- `execute_offline_database.py`: o caminho V2 CI03 persiste a sequência de
  publicação antes/depois de cada POST, a referência e o contexto de cada
  fase, e os recibos anteriores. Reconfere janela, insumos e custódia antes
  de chamar o publicador. Uma resposta ambígua continua `UNCONFIRMED`, sem
  repetição automática.
- `existing_operation_records.py`: ponte explícita para o publicador V2
  existente. O pré-voo exige plano selado, autorização do proprietário ligada
  ao hash do plano, checkout limpo no commit de merge, PR integrado à main,
  digests do runner/OCI e insumos do banco/runtime. Cada chamada reconstrói
  a referência da tentativa/fase e passa pela função `materialize` e pelo
  verificador V2 originais. O modo padrão não publica.
- `existing_intervention.py`: composição CI03/test-only entre pré-voo,
  publicador e executor descartável. Antes de fechar admissão, reconfere a
  API original parada e sua identidade contra o pacote de runtime e o
  inventário de custódia. Recusa publicação não autorizada antes de fechar
  admissão. Não há CLI produtiva para este caminho.
- `tests/test_existing_operation_records.py`: teste curto da vinculação à
  tentativa, referência e pré-voo vivo. É uma fixture de código, não um
  registro V2, aprovação ou prova de custódia.

Hashes SHA256 locais: executor `328895aea1b6bb7a936b97400c57f11d70b86bf961e88c846a01f4404f72dab7`;
publicador `171319d01c67003d3942ed8fd23fc93468bea451232a5c3777255b6a77d6cca1`;
coordenador `31544d6c00307cbdf7e6f5d0aaf4130dbce43fd520455a89401ec7839001dc0c`;
teste `5ebba890e0cfb1359714697922457974d752d6e1730c026ab7d500e141bdeb12`.

## Verificação e limites

110 testes dirigidos PASS em 3,89 s, Ruff dos quatro arquivos tocados PASS,
`python3 -m py_compile` dos três módulos e `git diff --check` PASS. O teste
novo confirma a interface da ponte sem emitir comentários. CI01/CI02/CI03
responderam por SSH nesta passada; cargas de 1 minuto observadas: 0,37,
0,08 e 0,07. Não foi enviado job pesado: o fluxo distribuído requer SHA
publicado e o código novo está local; repetir as quatro suítes sobre
`1d469ef` não exercitaria esta integração. Não houve PostgreSQL/Docker nativo
novo, publicação V2 ou intervenção em serviços.

O verificador V2 exige PR integrado à main, checks oficiais do head e do
merge, checkout limpo no SHA integrado e artefato OCI correspondente. Essa
condição não foi alterada. O SHA `1d469ef` certifica a candidata anterior,
mas não satisfaz a integração à main nem inclui este diff. A sequência válida
é certificar novo SHA, revisar PR, obter autorização específica para merge,
executar checks do merge e só então preparar plano/artefato integrado e
aprovações V2 reais. Não existe registro V2 real nesta passada.

`existing_runtime_release.py` já contém estados PREPARED→OFF→ON,
ON→OFF e OFF/FAILED→ROLLED_BACK, verificação V2 por operação, hold de
manutenção, pacote/identidade/OCI e reversão sem downgrade de schema. A
autoridade contextual exige provisionamento antes de ON e desativação antes
do rollback. Esses componentes passaram nos testes do SHA certificado e nos
testes dirigidos atuais, mas ainda não foram compostos a uma custódia offline
real nem exercidos após um journal V2 real. O handoff de fixture permanece
`REVIEW_ONLY`; não foi promovido a permissão de runtime. A prova nativa do
Lote A segue NO_GO por RC-001. Sem resolvê-la por um caminho expressamente
permitido, a retomada operacional da API e a reversão não estão certificadas.

## Sequência restante e fronteiras de autorização

1. Autorizar separadamente commit/push deste diff após auditoria, certificar
   o novo SHA em CI01/CI02/CI03, incluindo PostgreSQL descartável, ACL,
   composição canônica, V2 e regressões. Preservar os quatro recibos de
   `1d469ef` como evidência daquela versão.
2. Revisar PR #428 e autorizar merge na main; obter checks oficiais do head
   e do SHA integrado e OCI exato. Sem merge, o verificador V2 recusa a
   publicação. Nenhuma flexibilização do verificador é admissível.
3. Obter prova independente de custódia/parada/retomada do Lote A por
   procedimento permitido, sem repetir nem contornar RC-001. Permanecer
   NO_GO enquanto essa prova faltar.
4. Com plano, banco e runtime selados, autorizar especificamente cada
   publicação V2 da tentativa; pré-voo, custódia, backup/restauração,
   fechamento da admissão, publicação/verificação e transações 0067→0072
   ocorrem nessa ordem. Ambiguidade exige reconciliação manual, nunca replay.
5. Autorizar separadamente a janela produtiva e cada mutação: parada dos
   escritores/ingressos, backup, migração, provisionamento da autoridade,
   reabertura, API OFF, ON e eventual OFF/desativação da autoridade/rollback.
   Conferir ACL, identidade, sessões, consentimento, epoch e histórico após
   cada fronteira. O rollback conserva schema 0072 e dados; restauração de
   backup só caberia em procedimento próprio, não como rollback automático.
6. Validar a pergunta no Android existente após captura autorizada de uma
   mensagem real posterior ao marco temporal, com identidade do proprietário
   e consentimento válidos. Publicação de APK, se necessária, exige outra
   autorização.

Nenhuma autorização dos passos 1–6 foi inferida. Lote A: NO_GO/RC-001;
Lote B: integração local parcial; Lote C: bloqueado. A primeira recuperação
contextual real não foi realizada. RC-001, RC-002 e RC-003 permanecem
preservados e nenhuma operação recusada foi repetida.
