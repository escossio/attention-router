# Candidato de recuperação do perfil de boot do AGT — #324

**Inativo: decisão 8049612030.** Não instalar nem ativar este diretório
sem decisão operacional posterior. Não altera kernel, default target,
multi-user.target, unidades de runtimes, orquestrador, credenciais, políticas
de CI, worker ou publisher. O perfil customizado atual continua sendo
autoridade do operador; não foi localizado um arquivo versionado do target
na main de attention-router nem no inventário consultado da infraestrutura.
Não se presume autorização para ligar outros serviços.

## Evidência e correção proposta

O perfil agt-operational.target não puxa as três unidades habilitadas,
cujos arquivos versionados usam WantedBy=multi-user.target. No boot
observado, esse target estava ativo e multi-user.target inativo. A
consequência foi webhook/publishers dead, não causa histórica demonstrada de
CAPACITY_WAIT. O complemento estreito do target nomeia exclusivamente as
três unidades existentes: webhook, shadow e PostgreSQL. A ordem After já
presente nas unidades dos publishers permanece; network-online.target é
dependência existente. Nenhum serviço do orquestrador é incluído.

O receptor pode retomar de forma independente com identidade e DB verificadas,
porta única, assinatura/allowlist e health. O guard ExecCondition dos dois
publishers usa o perfil oficialmente provisionado (caminho e SHA-256 idênticos
nos dois serviços, fornecidos pelo operador fora de Git). Lê os dois SQLite
com mode=ro normal, quick_check e orçamento de leitura; exige política
explicit, nenhum ci_group_admissions/ci_main_intents e nenhum RUNNING/dispatch
não conciliado. Não usa immutable=1 (ignoraria hot journal), não toca arquivo
journal, não remove lock, não cria check nem despacha. Retorno 1 evita
inicialização e deixa diagnóstico saneado. Uma corrida entre a avaliação
dos dois ExecCondition pode impedir o segundo se o primeiro já admitir um
trabalho: isso é recusa conservadora, não nova política de serialização dos
workers. A homologação futura precisa provar prontidão de ambos no mesmo
boot drenado; não rearmar/alterar uma condição diante de efeito incerto.

O guard não prova autenticidade App nem identidade SSH, não fornece
atomicidade com uma nova admissão depois da leitura e não substitui os
fences/locks e políticas nativas. Não usar a condição como autorização de
deploy. A condição deve ser avaliada também em laboratório systemd com a
configuração comum, arquivos e permissões exatos antes de qualquer promoção.
Testes de SQLite e composição são sintéticos, não boot do AGT homologado.

## Recuperação anterior à instalação (sem execução neste candidato)

1. Preservar DBs, journal, locks, recibos do GitHub e versão dos binários.
   Registrar digests e snapshot consistente do registry e journal em área
   privada aprovada; ensaiar rollback nativo SQLite apenas em cópia isolada,
   validar integridade, política, rows e owner PID/start/boot. Não usar
   cópia inconsistente, apagar journal, editar lease, remover reserva órfã
   ou inferir ausência de efeito por timeout. Abrir o original em modo
   writable para executar rollback automaticamente é efeito operacional e
   exige decisão própria após prova de reconstrução/backup.
2. Correlacionar cada RUNNING/dispatch e cada admissão/intent com o worker
   exato, lock, resultado, SHA, check ID/App e recibo oficial. Lease
   expirado não autoriza novo despacho. O runbook integrado exige
   disposição própria por reserva; uma inicialização do publisher pode
   marcar dispatch expirado action_required automaticamente. Não permitir
   que o boot substitua a decisão.
3. Verificar CI01 por console ou inventário independente autorizado
   comparando chave de host; não aceitar chave apresentada pelo próprio
   caminho divergente nem usar StrictHostKeyChecking=no. CI03/CI04 requerem
   capacidade física compartilhada e perfil válido além do piso guest.
4. Quando o operador e a auditoria aprovarem janela, validar preflight
   comum, versões e exclusividade; iniciar somente as unidades nomeadas
   por mecanismo suportado. Observar os checks existentes #562 primeiro,
   #563 depois, sem repetir checks verdes, forçar CI04 ou transpor
   resultado entre SHAs. Manter terminais #561/#553/#557.
5. Após aprovação/CI do candidato, preservar hashes/permissões dos três
   drop-ins e evidência da composição atual, instalar apenas os arquivos
   deste diretório e guard mediante autorização separada. Verificar
   systemd-analyze verify em ambiente isolado, daemon-reload apenas na
   janela e nova leitura de dependências; não exigir reboot imediato.

## Rollback candidato

Se falhar antes de atividade do candidato, remover apenas os três
drop-ins introduzidos, restaurar qualquer arquivo prévio pelo hash e
reler dependências; não remover o target, não alterar default/kernel,
não desligar nem reiniciar host. Não executar stop global. Se houver
jobs admitidos, primeiro drenar/reconciliar por autorização específica;
retorno de configuração não implica retorno de DB ou resultado. O
webhook recuperado e os serviços existentes continuam conforme sua
própria autorização. Nenhum efeito operacional efetuado por este arquivo.
