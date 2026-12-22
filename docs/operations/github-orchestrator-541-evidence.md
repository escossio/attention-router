# #541 — manifesto de evidências do candidato inativo

- main de partida: b531018767b3284301ec5e556f00de4822767e76.
- PR histórico #537, head preservado efdcb34133627b7810e4ee418297edf64e69165d.
- delta de código/testes/runbook até 64910ab85722c5e0ef275d97110d20cdbd3c94f1.
- Assunção #541 7966674502; decisão auditada #535 7966577681; piloto histórico #538 7966311171.
- Todos os três arquivos foram relidos da branch e comparados byte a byte ao conteúdo testado.

| Arquivo | SHA256 |
|---|---|
| ops/github-orchestrator/controller.py | db2c08b169f1167c1c87cddfb1dc188dfc838b816dc1b24249f6e4d88284dbac |
| tests/test_github_orchestrator.py | c68c7fc328d41c2930033528bf8bee5f6829bd4e0442b61b9e9bec13d6b8f5bd |
| docs/operations/github-orchestrator-pilot-v1.md | 4eb16dea1fa6c73450711839b5f4a69418b60535459b9b17bcd685f4d601011e |

## Validação
`python3 -m unittest discover -s tests -p test_github_orchestrator.py -q`: 60 testes passaram; 2.440 s (wall 2.578 s), rc=0. Fixtures de gate histórico migradas para V3 sintético; testes de checks e demais contraprovas mantidos. `python3 -m py_compile` do controlador e testes: rc=0. `test_native_containment.py`: 9 skips intencionais, requer ambiente root/systemd opt-in; backend não alterado. Ruff não instalado na bancada. Teste de preflight simulado abaixo de 4 s, sem inferência/provider.
Proxy de latência GitHub somente leitura, usando os SHAs históricos: oito consultas concorrentes (PR, regras, checks head/main, árvore, comparação, main) em 1.720 s; três documentos de main exata em 0.620 s; todos rc=0, sem efeitos. Não equivale a guarda completa, CI do novo SHA ou medição pós-integração. Orçamento permanece 24/50/16 s e guarda 4 s; gate operacional bloqueado até medição completa em SHA integrado e autorização própria.

## Limitações e retomada
CI oficial deve verificar o head do PR sucessor e, só após integração separadamente aprovada, o SHA resultante. A auditoria deve verificar a restrição de dependências vazias e merge com ancestralidade (squash/rebase não aceitos), a janela real e o slot local durável; nenhuma garantia distribuída universal. Escopo exclusivamente documental. Sem novo piloto, credencial, serviço, deploy, alteração no AGT operacional, produto, projeção v1, #538 ou R30. Nenhuma decisão de integração neste manifesto. A auditoria decide entre os candidatos após checks por SHA; proprietário decide autorização operacional posterior.

## Retomada após CI do SHA e18a14b1bc9f059c4563abb9a4a2f8a8fd4e9d37
Job python-tests 158018338982 falhou no Ruff (7 E701/E702/E731 exclusivamente no novo teste); corrigida apenas formatação, sem alteração de comportamento. Repetição local dos 60 testes: rc=0, 2.475 s; py_compile rc=0. Novo SHA deve receber todos os checks próprios; não reutilizar o anterior. Coordenação #324 atualizada para evitar dispatch do SHA obsoleto.
