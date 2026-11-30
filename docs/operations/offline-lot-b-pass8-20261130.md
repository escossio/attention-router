# Lote B — oitava passada local de 30/11/2026

**Estado: PARCIAL.** Base e main remota: `fe3d7ea9aaf2f68581745e31d9cca5d82afc216f`.
Branch local `fix/maintenance-transition-evidence`, 40 arquivos previamente
modificados ou não rastreados preservados. Sem commit, push, publicação V2,
deploy, operação produtiva ou APK. Lote A segue NO_GO por RC-001 e Lote C
segue bloqueado.

## Reconciliação

- O código anterior já comprovava, em CI03 descartável, a exclusão PostgreSQL,
  a composição canônica 0067→0072 e propriedades parciais de backup, ACL,
  autoridade e retomada. Os hashes e recibos históricos permanecem nos
  checkpoints dos Lotes A e B, vinculados às suas versões; não são uma prova
  da sequência integrada da candidata atual.
- A candidata local prévia continha `offline_v2_preflight.py` para revisão
  estática GitHub V2, `execute_offline_database.py` para execução CI-only com
  decisões sintéticas e handoff `REVIEW_ONLY`. O coordenador produtivo e os
  entrypoints de runtime ainda exigem o hold cooperativo.
- Main remota e HEAD local coincidem. `git diff --check` passou. O diff
  acumulado foi preservado; nenhum journal anterior foi reaberto.

## Alteração desta passada

`execute_offline_database.py` ganhou `execute_canonical_v2_rehearsal`, entrada
separada para **CI03, APP_ENV=test, PostgreSQL descartável**. Ela não publica
aprovações. O executor persiste o `attempt_id` do plano e o journal antes de
fechar admissão. Para cada fase, após observar a custódia parada e a conexão
exclusiva, deriva a referência V2 da fronteira de backup, da identidade do
banco, do snapshot de fechamento e dos recibos anteriores. Persiste contexto
e referência antes de solicitar um ID à fonte externa. O ID só é aceito depois
da verificação canônica dos registros reais no GitHub, do checkout exato e do
artefato OCI. Reconfere os registros anteriores e o atual antes da transação,
e todos antes da reabertura. A tentativa incerta permanece bloqueada e não
reabre automaticamente. O modo sintético original mantém seu formato e não
entra no domínio V2.

`offline_v2_preflight.py` passou a permitir a reconferência do pacote após a
criação do arquivo de epoch na fase de autoridade. A exigência de diretório
vazio permanece antes dessa mutação. O recibo da fase e a reconciliação ainda
conferem o hash do arquivo de epoch. Nenhum arquivo de configuração foi tocado.

Essa entrada **não é uma janela operacional produtiva**. O núcleo
`offline_window.py` continua recusando banco diferente do descartável no
CI03. A fonte externa de IDs ainda precisa ser ligada ao publicador V2
existente com autorização específica do proprietário. Sem ela, a tentativa
termina incerta após a admissão fechada, exigindo reconciliação. Não executar
essa entrada como substituto do ciclo nativo do Lote A.

## Evidência nova

- Sonda read-only da infraestrutura de CI: SSH e lock de capacidade livres
  em CI01, CI02 e CI03. Publishers PostgreSQL e shadow ativos. Fila PostgreSQL
  sem pendências; fila shadow contém dois registros RUNNING históricos de
  07/10, sem lease, que exigem auditoria própria antes de qualquer limpeza.
  O registro `READY` de 29/11 sozinho não seria prova atual de capacidade.
- Testes locais dirigidos: 146 PASS em 4,32 s, código 0, nos módulos
  `offline_database_executor`, `offline_v2_preflight`,
  `offline_canonical_phases`, `existing_intervention` e
  `existing_runtime_release`. Ruff nos dois módulos alterados e
  `git diff --check`: PASS. Os testes exercitam os caminhos anteriores; o
  novo caminho V2 com registro real não foi executado. Não houve ensaio
  PostgreSQL/Docker nativo novo nesta passada.
- A política do projeto exige SHA publicado para os gates distribuídos
  pesados. Commit/push não estão autorizados; nenhum gate pesado foi
  despachado e nenhum fallback foi feito no AGT01.

Hashes SHA256 da candidata após esta passada:

- `ops/context-canary/execute_offline_database.py`:
  `31a9f84811c2821da772082fc1e781d4e3f36ba70c63aad64abe2138ef353f83`
- `ops/context-canary/offline_v2_preflight.py`:
  `d419953fc89d47bd780bd6b11f439a434232a66e9ede143a6c30dabbdf05e8b4`

Auditoria pré-publicação: 41 blobs textuais/UTF-8, 27 ASTs Python válidas,
Ruff nos 27 arquivos Python PASS, `git diff --cached --check` PASS; varredura
de chaves, URLs autenticadas, e-mail, telefone, JID, MAC, IP privado e home
privado sem achados. Foram saneados no STATUS.md dois caminhos de backup e
endereços internos históricos; no manifesto do Lote A, um CIDR privado.
Os digests de checkpoints anteriores continuam identificando suas versões
anteriores, sem substituí-las. O manifesto do Lote A saneado tem SHA256
`f235433af74d92c61d7f5dbaf2626d233a6c62cf495954be9c3f247818cf49a6`.
Nenhum log, binário, configuração de runtime ou inventário privado foi
incluído entre os 41 arquivos.

## Pendências e fronteira

O fluxo V2 precisa de publicador autorizado no instante da referência viva,
prova PostgreSQL descartável no SHA exato e handoff operacional de
custódia/serviços. A retomada da API OFF, a ativação ON autorizada, a reversão
com schema 0072 e a pergunta real no Android ainda não foram demonstradas.
RC-001, RC-002 e RC-003 permanecem intocados; não houve nova recusa RC.
Nenhum resultado `REVIEW_ONLY`, fixture ou hash declarado foi promovido a
autoridade. Próxima operação independente é certificar a candidata exata nos
workers depois da autorização de commit/publicação; a janela produtiva e a
publicação V2 exigem autorizações próprias e posteriores.
