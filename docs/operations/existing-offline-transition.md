# Transição offline da Andy existente — contrato candidato (#428)

Decisão do proprietário: indisponibilidade planejada é aceita. MAESTRO pode
constar no inventário de escritores enquanto ativo, mas sua saúde ou retomada
não condiciona a ativação contextual. Sua configuração e reversão permanecem
preservadas. Este documento não autoriza operação produtiva.

## Evidência reutilizável e seu limite

A prova CI03 `proof-v2.log` da candidata privada `offline-candidate-v1`
demonstrou exclusividade de um backend administrativo fixado após
`ALTER DATABASE ... ALLOW_CONNECTIONS false`, migração canônica 0067→0072,
papéis/RLS, autoridade/fence, reabertura, escrita legada e recuperação
explícita após falha. Módulo SHA256
`992e7b097c167af02b8634405948b1ac882d78ddf458c29070d708795d1d7fcc`;
prova v2 SHA256
`affcd07d070f978f5878514538ac3430cb79ded8b9e1c8a667f3d6b9fda7bcd9`.
O código recusa uso fora do CI03 e do banco descartável. A prova não cobre
custódia dos serviços, lacuna de escrita após backup, retomada nem Android.

O primeiro núcleo executável foi copiado para `ops/context-canary/offline_window.py`
com o mesmo SHA256 e composto por `execute_offline_database.py`. Ele mantém
journal privado com fsync, recusa tentativa anterior, confere a forma das
aprovações V2 antes da exclusão, executa as três fases em transações distintas
sob a conexão fixa e só reabre após reconciliação explícita. A interface de
callbacks ainda requer adaptador para verificar a origem GitHub e os digests
de custódia/backup; por isso continua CI03-only. Quatro testes dirigidos
passaram no CI03. Não existe CLI produtiva.

## Sequência exigida para o executor offline

Cada etapa mutável exige a autorização V2 existente, aprovação por operação,
manifesto selado, tentativa STARTED persistida e recibo privado durável. Falha
ou resultado ambíguo deixa a tentativa UNCONFIRMED, impede repetição e exige
reconciliação explícita. O contrato offline precisa de referência verificável
à custódia e à exclusividade, em substituição ao campo `maintenance_gate`;
nenhum hold sintético é aceito. Os executores cooperativos atuais permanecem
inalterados até existir um caminho offline completo.

1. Selar inventário Docker real dos escritores, imagens, fontes, perfis,
   configuração de restart, ingressos e conexões. Fechar ingressos relevantes
   e verificar a recusa de novos trabalhos antes de sinalizar processos.
2. Encerrar o Worker legado com seu perfil SIGINT/exit130 já provado. Exigir
   custódia intermediária antes de TERM nos demais escritores. Para Worker
   corrigido, exigir TERM cooperativo. Nunca usar SIGKILL ou resetar claims.
3. Verificar ausência de transações e clientes desconhecidos, claims, leases,
   entregas/outbox e efeitos incertos. Estado ativo ou não conciliado recusa
   o avanço; MAESTRO ativo é avaliado como possível escritor.
4. Com todos os ingressos fechados e escritores parados, fazer backup real e
   restauração verificada. Repetir custódia imediatamente depois do backup,
   comprovando nenhuma escrita posterior até o fechamento da admissão.
5. Fixar conexões de controle e administrativa no mesmo cluster; recusar
   qualquer outro backend ou transação preparada. Fechar admissão no banco e
   verificar exclusividade antes, durante e após cada transação canônica.
6. Aplicar 0067→0072, permissões/RLS canônicas e autoridade contextual/fence
   pelos mecanismos existentes, preservando ACL legada, tenants, sessões,
   consentimento e histórico. Não substituir o banco pelo backup.
7. Reconciliar revisão, ACL, autoridade e journal antes de reabrir a admissão.
   Resultado incerto não reabre automaticamente; recuperação usa o banco de
   controle e decisão explícita.
8. Retomar só os serviços necessários com imagens e perfis selados, sem
   reconstrução supérflua. Comprovar Worker TERM, Vector sob contenção do
   fence e demais escritores em banco descartável. MAESTRO não integra o
   critério de saúde funcional.
9. Validar API existente inicialmente OFF, depois ativação contextual
   autorizada, sessão/identidade/consentimento e compatibilidade com o APK
   candidato existente. Disponibilização do APK segue aprovação própria.

## Lacunas de implementação e aceitação

`existing_intervention.py` exige `maintenance_gate` no ambiente/manifesto,
`gate_hold` e `gate_release` na sequência. `existing_writer_release.py`
instala overlays e registra participantes. `existing_runtime_release.py`
confere o hold. `release_schema.py` e `release_roles.py` também dependem do
vínculo cooperativo. O novo caminho deve ligar esses guardas à custódia
offline, sem mudar o significado das tentativas antigas ou dos quatro journals.

Falta ensaio integrado de parada/retomada; a chamada anterior do Remote
Desktop Commander foi recusada. Falta verificar o arquivo da imagem
Neutral-ingress no CI02 por digest antes de restaurá-la. As provas de banco
existentes não substituem esses ensaios. Nenhum merge, deploy, migração
produtiva ou intervenção no AGT01 ocorre antes do pacote exato e aprovação.
