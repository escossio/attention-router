# Lote A — evidência da transição offline (30/11/2026)

**Resultado: NO_GO para validação operacional integrada.** Base integrada
`fe3d7ea9aaf2f68581745e31d9cca5d82afc216f`; checkout
`fix/maintenance-transition-evidence` com alterações concorrentes preservadas.
Nenhuma operação produtiva, commit, publicação ou mutação de CI foi realizada nesta passagem.

## Ensaio independente necessário

Um operador em ambiente de desenvolvimento com autorização própria deve usar
somente CI descartável, dados sintéticos, as sete imagens originais por digest
e os perfis/overlays selados. Antes do ciclo, conferir identidade das imagens,
fontes e configuração, inclusive o arquivo Neutral-ingress recuperado no CI02.
Registrar recibos imutáveis de cada transição e limpar todas as fixtures ao final.

1. Iniciar PostgreSQL descartável em 0067 e os serviços existentes pelos perfis
   selados. Fechar todos os ingressos relevantes e demonstrar recusa de novas
   admissões, preservação do spool e ausência de claims novos.
2. Congelar escritores, encerrar o Worker legado por INT/exit130 e colher
   custódia intermediária. Encerrar ordenadamente os demais, sem SIGKILL;
   comprovar ausência de clientes desconhecidos, transações, claims, leases
   pendentes e efeitos incertos.
3. Fazer backup e restauração independente, renovar custódia imediatamente,
   fechar admissão PostgreSQL e executar a composição canônica 0067→0072 sob
   conexão exclusiva. Reconciliar ACL, papéis, RLS, fence e journal antes de
   reabrir o banco.
4. Retomar serviços necessários com os mesmos digests/perfis. Verificar Worker
   TERM cooperativo e Vector sob fence, sem perda ou duplicação indevida de
   claims, leases e gerações; testar funções legadas e escrita permitida em
   0072. MAESTRO permanece no inventário de possíveis escritores enquanto
   ativo, mas sua saúde não condiciona o aceite funcional.
5. Verificar API existente OFF, ativação contextual autorizada e reversão da
   API com 0072 preservado. Registrar identidade/sessão/consentimento,
   isolamento, recusa e funcionalidades legadas. Não usar dados produtivos.

O ensaio nativo correspondente foi recusado pelo Remote Desktop Commander
(RC-001). A recusa proíbe reproduzir, fragmentar ou redirecionar aquela chamada
por este canal. Não foi encontrada nesta passagem uma execução independente
com autorização própria; portanto **nenhuma das etapas 1–5 foi executada aqui**.

## Manifesto de evidência reutilizada

| Propriedade | Resultado já certificado | Referência |
| --- | --- | --- |
| Backup/restauração CI02/CI03 | PASS; prova composta SHA256 `8f0fe377a5d8028cf0234b49bf5cd34836b54d491e147413521d0201d19ae30b` | [#428, 7289061799](https://github.com/escossio/attention-router/issues/428#issuecomment-7289061799) |
| Worker/Vector | 7 shutdown PASS; 9 PostgreSQL PASS; log Vector SHA256 `78016e521ab252f6e0847a54e5f87237091a45fbfbf1f6cc8040d34c2bc9e0e5` | [#428, 7289313952](https://github.com/escossio/attention-router/issues/428#issuecomment-7289313952) |
| Sete imagens originais | Cache CI02 confirmado; Neutral-ingress: manifesto `3c10d23c14afd92b843b1641803199a3cf1fda2b50fa1b857828819d77d6644f`, config `13c02bffe68611cccd32542a904b578ffea69d11fcca8967586259e20a17dd92` | [#428, 7289313952](https://github.com/escossio/attention-router/issues/428#issuecomment-7289313952) |
| Ingresso WhatsApp | 4/4 PASS; log SHA256 `f5707fcdfefaaff9a8cee1e1bd8ac399cb663b74af4cf7299b857f980b47f1c5` | [#428, 7289860732](https://github.com/escossio/attention-router/issues/428#issuecomment-7289860732) |
| Composição de banco | 213 PASS, 3 SKIP; prova PostgreSQL PASS e cleanup COMPLETE; log SHA256 `6f025792c26206c4379208b60301d98c833857a08853c78b6793a370ce106499` | [#428, 7290460497](https://github.com/escossio/attention-router/issues/428#issuecomment-7290460497) |
| Núcleo offline atual | `offline_window.py` SHA256 `992e7b097c167af02b8634405948b1ac882d78ddf458c29070d708795d1d7fcc`; `execute_offline_database.py` SHA256 `0e1a59e517d17beaa1896581c1762cc69f7f7a8913a2bfd3a84f23fcda07c3ab` | Hash local e [contrato](existing-offline-transition.md) |

Esses recibos demonstram propriedades parciais, não a sequência operacional
integrada. Nesta passagem, `git diff --check` retornou 0. Não foram feitos
novos testes funcionais nem criados recursos descartáveis; limpeza nova: não
aplicável. Falha observada: bloqueio de política RC-001, sem falha de Docker,
PostgreSQL ou aplicação demonstrada. Ainda faltam adaptador de custódia e
backup, verificação GitHub V2, executor offline integrado, prova da retomada
Worker/Vector e API OFF/ON/reversão; depois, certificação GitHub-first do SHA
exato. [#476](https://github.com/escossio/attention-router/issues/476),
[#425](https://github.com/escossio/attention-router/issues/425) e
[Android #104](https://github.com/escossio/andy-android/pull/104) mantêm seus
gates próprios. A configuração PostgreSQL autorizada para o escopo privado
permaneceu intocada.
