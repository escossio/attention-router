# #554 — primeiro piloto Codex: gate de autorização e aceitação

Este procedimento prepara um único turno real de engenharia. Ele não autoriza
seu início. O controlador, runner e política permanecem inativos até decisão
específica do proprietário após auditoria independente.

## Preflight obrigatório

1. Integrar #562 pelo fluxo formal, certificar #563 sobre a base elegível com
   oito checks obrigatórios no SHA exato e revisar o diff independente.
2. Aprovar privadamente a referência da conta ChatGPT no namespace de
   `workspaceRouting.chatgptAccountId`, a associação ao UID confinado 53535,
   o modelo/effort, a aplicabilidade das janelas ao turno do projeto e a
   semântica de `rateLimitReachedType=null`. `secondary=null` não concede
   capacidade; uma janela única exige atestado positivo de inaplicabilidade.
3. Aprovar e fixar a política privada do Budget: época, envelope global e por
   tarefa, margem, classe, modelo/effort, teto de slots e digest das evidências.
   Falta ou drift de qualquer campo bloqueia admissão. Um slot no primeiro
   piloto; não inferir seis vagas de testes sintéticos.
4. Aprovar na issue uma única tarefa, branch/recurso exclusivos, SHA da main,
   prompt privado com SHA-256, prazo e escopo de ferramentas. Conferir checks
   por App/SHA e dependências. Preservar o fluxo reserva → claim/readback →
   revalidação → launch → recibo → auditoria já codificado no supervisor;
   sem autoaprovação.
5. Confirmar a árvore dedicada de Codex e seus pins, checkout limpo, CPU 1,
   memória no máximo 2 GiB, até 96 PIDs, duração no máximo 120 s, 256 MiB de
   tmpfs da tentativa e lease de 6 s. Esses são máximos do código candidato,
   não um orçamento de tokens aprovado. Validar rede allowlist e sandbox de
   ferramentas no host escolhido, sem usar produção ou workers de CI como
   executor de inferência.

## Observação e critérios de aceite

- Um fence, unit, boot, invocation, inode de cgroup e processo vinculados à
  tentativa; limite efetivo de CPU/memória/PIDs conferido no kernel.
- Uma sessão, thread e turno vinculados ao mesmo fence. Eventos de progresso
  e consumo cumulativo persistidos com identidade igual e sem regressão;
  conteúdo do prompt, auth e saída do agente não entram na telemetria.
- Sem segundo lançamento após timeout, perda de ACK, queda do controlador ou
  restart. Uma falha individual não renova lease nem impede trabalho
  independente que ainda tenha orçamento e recursos próprios verificados.
- Cancelamento por identidade exata; nenhuma árvore de processos residual;
  recibo de cleanup positivo. Uso ausente, incompleto ou contraditório retém
  reserva. A tentativa e eventual artefato ficam preservados para auditoria.
- Resultado e contabilização persistidos antes do comentário de devolução;
  comentário e Status relidos antes de repetir escrita. O destino é Fila de
  auditoria, sem merge, implantação, aprovação ou novo turno automáticos.

## Interrupção e reversão

Falha de identidade/conta/cota, capacidade, autoridade GitHub, rede,
progresso, lease ou cleanup fecha admissão. Parar somente a unidade e o
cgroup vinculados, preservar Journal, Budget, logs privados e artefatos,
verificar ausência física e devolver incerteza à auditoria. Não zerar uso,
soltar reserva ou repetir inferência por ausência de processo. O timer e o
serviço automáticos permanecem inativos durante e após o piloto.

O adaptador `engineering_codex.py` e o modo `native_engineering` implementam
o caminho RPC e a contenção candidata. Os ensaios sem inferência da R6 cobrem
o mesmo UID/jail em modo de leitura de conta, e a fixture física cobre lease
e limpeza. O turno real e os artefatos ainda exigem o piloto autorizado acima.
