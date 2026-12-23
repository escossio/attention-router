# #541 — manifesto de evidências do candidato inativo

- main de partida: b531018767b3284301ec5e556f00de4822767e76.
- PR histórico #537, head preservado efdcb34133627b7810e4ee418297edf64e69165d.
- delta inicial de código/testes/runbook até 64910ab85722c5e0ef275d97110d20cdbd3c94f1; revisão focal sobre 72a6ec239bdd02aad194310b1594cd09eef4b05a.
- Assunção #541 7966674502; decisão auditada #535 7966577681; piloto histórico #538 7966311171.
- Todos os três arquivos foram relidos da branch e comparados byte a byte ao conteúdo testado.

| Arquivo | SHA256 |
|---|---|
| ops/github-orchestrator/controller.py | 428213ab6235ac89e31e22d019064d2558b766ffb6ce585a325d1c62cfc50aac |
| tests/test_github_orchestrator.py | 0034bf5ce53816715e9dca7ab6598b17ac32b82ea3ee1d93f9bbfcd7b97d9f7d |
| docs/operations/github-orchestrator-pilot-v1.md | 505e797a94d75ad7c399ba57e46424f32b3c9839c0f4ea9184e7052156a0c293 |

## Validação histórica do candidato anterior
`python3 -m unittest discover -s tests -p test_github_orchestrator.py -q`: 60 testes passaram; 2.440 s (wall 2.578 s), rc=0. Fixtures de gate histórico migradas para V3 sintético; testes de checks e demais contraprovas mantidos. `python3 -m py_compile` do controlador e testes: rc=0. `test_native_containment.py`: 9 skips intencionais, requer ambiente root/systemd opt-in; backend não alterado. Ruff não instalado na bancada. Teste de preflight simulado abaixo de 4 s, sem inferência/provider.
Proxy de latência GitHub somente leitura, usando os SHAs históricos: oito consultas concorrentes (PR, regras, checks head/main, árvore, comparação, main) em 1.720 s; três documentos de main exata em 0.620 s; todos rc=0, sem efeitos. Não equivale a guarda completa, CI do novo SHA ou medição pós-integração. Orçamento permanece 24/50/16 s e guarda 4 s; gate operacional bloqueado até medição completa em SHA integrado e autorização própria.

## Limitações e retomada
CI oficial deve verificar o head do PR sucessor e, só após integração separadamente aprovada, o SHA resultante. A auditoria deve verificar a restrição de dependências vazias e merge com ancestralidade (squash/rebase não aceitos), a janela real e o slot local durável; nenhuma garantia distribuída universal. Escopo exclusivamente documental. Sem novo piloto, credencial, serviço, deploy, alteração no AGT operacional, produto, projeção v1, #538 ou R30. Nenhuma decisão de integração neste manifesto. A auditoria decide entre os candidatos após checks por SHA; proprietário decide autorização operacional posterior.

## Retomada após CI do SHA e18a14b1bc9f059c4563abb9a4a2f8a8fd4e9d37
Job python-tests 158018338982 falhou no Ruff (7 E701/E702/E731 exclusivamente no novo teste); corrigida apenas formatação, sem alteração de comportamento. Repetição local dos 60 testes: rc=0, 2.475 s; py_compile rc=0. Novo SHA deve receber todos os checks próprios; não reutilizar o anterior. Coordenação #324 atualizada para evitar dispatch do SHA obsoleto.

## Revisão focal autorizada pela auditoria 7967847037
Assunção 7967911603; baseline 72a6ec239bdd02aad194310b1594cd09eef4b05a.
O teste novo foi executado antes da alteração e reproduziu a omissão em
seis contraprovas (rc=1). Alteração exclusivamente em native_return:
contadores válidos saneados, null e nomes desconhecidos, whitelist de avisos
já existente, ressalva explícita de não inferência de cobrança. Não alterados
sanitizadores, journal, projeção V1, isolamento ou gate. Teste de integração
sintética comprova igualdade do corpo persistido e comentado, whitelist,
redação da cobrança e esquema v1. Casos válidos, ausentes, valores inválidos,
mistos/hostis e tipos errados cobertos. 61/61 testes offline verdes, 2.451 s,
rc=0; py_compile rc=0; 9 testes root/systemd opt-in skipped (ambiente atual
não root, PID1 não systemd; nenhum ambiente segregado aprovado demonstrado).
Ruff oficial é gate pendente no novo SHA, sem reaproveitar o anterior.
Runbook detalha CI por App/SHA no head e no integrado, bem como prova de
orçamento completa e limites não alterados. Não houve piloto real, merge,
deploy, alteração no AGT operacional ou nos artefatos #537/#538. A liberação
dos distribuídos depende do CI público verde e autorização serial da auditoria.
