# Limitações do plugin Remote Console (Remote Desktop Commander)

Índice cumulativo de limitações encontradas durante o desenvolvimento e a operação da Andy / Attention Router.

**Estado:** documento vivo. Primeira revisão: 30/11/2026. A existência de um registro não autoriza execução, alteração de políticas de segurança, contorno de uma recusa ou intervenção produtiva. Separar limitação da ferramenta, falha do código, condição do ambiente e ausência de autorização.

## Índice

| ID | Categoria | Limitação ou ocorrência | Estado | Evidência |
| --- | --- | --- | --- | --- |
| RC-001 | Política de segurança da ferramenta | Recusa do ensaio Docker nativo de parada/retomada com as imagens dos serviços existentes em CI | NO_GO para Lote A; ensaio integral pendente | [Manifesto do Lote A](offline-lot-a-evidence-20261130.md) |
| RC-002 | Política de segurança da ferramenta | Recusa histórica de execução do runner de release, inclusive check | Histórico; não retomar a operação recusada | [#428, estado inicial e regras](https://github.com/escossio/attention-router/issues/428) |
| RC-003 | Política de segurança da ferramenta | Recusa histórica de ensaio de entrega autenticada do descritor contextual | Histórico; fora do recorte imediato | [#425, checkpoint de entrega](https://github.com/escossio/attention-router/issues/425#issuecomment-7201412175) |
| RC-004 | Interface de execução remota | Retorno inicial limitado a aproximadamente 3 segundos; processos longos exigem coleta posterior de saída | Limitação conhecida, gerenciamento por PID | Contrato da ferramenta e observações das passadas |

## RC-001 | Ensaio nativo de parada e retomada

- Data observada: 29/11/2026; pendência reconfirmada em 30/11/2026.
- Objetivo legítimo: comprovar, em worker CI descartável, a transição dos serviços existentes, com imagens e perfis selados, banco sintético, custódia e retomada compatível com o fence.
- Comportamento: a ferramenta recusou a chamada de execução do ensaio de contêineres; mensagem observada: "Esta ferramenta foi bloqueada pelas configurações de segurança da OpenAI. Verifique novamente o que está enviando."
- Resultado: não existe recibo de execução ou aprovação desse ensaio nativo. Não inferir que o Docker, o código ou o PostgreSQL falharam.
- Evidência complementar: [inventário e compatibilidade dirigida](https://github.com/escossio/attention-router/issues/428#issuecomment-7289313952), [continuidade do ingresso](https://github.com/escossio/attention-router/issues/428#issuecomment-7289860732), [composição canônica](https://github.com/escossio/attention-router/issues/428#issuecomment-7290460497).
- Próxima ação permitida: avaliação independente da lacuna por um operador ou ferramenta de desenvolvimento com autorização própria e ambiente de teste suportado, respeitando suas políticas e as recusas anteriores. Não reenviar, fragmentar, redirecionar, delegar ou disfarçar a chamada recusada para superar o bloqueio. Se o novo ensaio não for permitido, registrar NO_GO. Não usar produção como bancada.
- Critério de encerramento: prova independente, permitida e reproduzível da propriedade operacional, ou decisão explícita de NO_GO. Os testes de código e as microprovas já válidas não substituem o ciclo integral.
- Revisão de 30/11/2026: NO_GO para o Lote A. O desenho independente e o inventário das evidências reutilizáveis estão no [manifesto](offline-lot-a-evidence-20261130.md). Nenhuma nova execução nativa foi iniciada; a recusa anterior permanece o impedimento preciso.

## RC-002 | Runner de release recusado (histórico)

- O estado inicial da #428 registra que houve backup/restauração e auditoria read-only aprovados, mas a execução do runner de release, inclusive check, foi bloqueada pela política da ferramenta remota.
- Limite da evidência: nenhuma execução de DDL resultou dessa tentativa.
- Conduta: preservar o registro e o gate GitHub-first; não usar SQL alternativo para contornar a recusa. Este registro não torna todas as operações PostgreSQL indisponíveis: provas posteriores em CI e outras operações explicitamente autorizadas tiveram resultados próprios.
- Estado: ocorrência histórica, não autorização para repetir a chamada.

## RC-003 | Entrega autenticada do descritor contextual (histórico)

- A #425 registra a interrupção antes da execução pela segurança da ferramenta, sem novo diretório de laboratório, entrega HTTP ou prova de integração.
- Conduta: não repetir, fragmentar, delegar ou contornar aquela operação. Preservar as evidências anteriores e o contrato de identidade/consentimento.
- Estado: fora do caminho imediato da primeira pergunta delimitada, salvo demonstração de dependência material e autorização legítima.

## RC-004 | Janela de retorno de processos

- A execução remota devolve saída inicial ou PID após aproximadamente 3 segundos. Chamadas com timeout maior não necessariamente aguardam o término da operação.
- Impacto: o retorno de lançamento não comprova execução concluída. O código de saída do wrapper também não substitui o resultado da ferramenta executada por ele.
- Conduta: coletar a saída pelo PID até a conclusão; registrar código de saída, resultado interno, hashes e limpeza. Em caso de perda de conexão, reconciliar o estado antes de qualquer nova tentativa. Não declarar sucesso, conclusão ou cleanup sem evidência.
- Estado: limitação conhecida da interface, não falha do sistema Andy.

## Não classificar como bloqueio do plugin sem evidência

- A falha de restauração do CI02 (corrida de prontidão do PostgreSQL) foi um defeito do procedimento, corrigido e validado: [#428, etapa 1](https://github.com/escossio/attention-router/issues/428#issuecomment-7289061799).
- Ausência de uma imagem no cache, worker ocupado, ambiente de testes incorreto, permissões locais/sudo, rede indisponível e limites de recursos são condições do ambiente até prova em contrário.
- Erros genéricos dos próprios runners ou ausência de logs não comprovam recusa da plataforma.
- Falta de aprovação GitHub V2, checkout não certificado, falta de autorização do proprietário e cota de outra ferramenta são limites distintos; não devem ser contornados.

## Registro de novas ocorrências

Adicionar um ID sequencial RC-005, RC-006 etc. ao índice e uma seção própria, sem apagar o histórico:

- Data, ferramenta e operação pretendida (descrição saneada).
- Ambiente e SHA/artefato aplicável.
- Mensagem literal permitida ou classe de falha, etapa e código de saída, se disponíveis.
- Resultado efetivamente observado; distinguir não executado, interrompido, falhou e concluído.
- Evidência verificável (issue, recibo ou digest).
- Impacto no caminho crítico, estado, ação legítima permitida e critério de encerramento.

Nunca incluir credenciais, conteúdo de mensagens, dumps, dados pessoais, inventário privado, topologia ou comandos destinados a superar controles. Evidências sensíveis ficam em guarda privada. Atualizar o índice nas próximas ocorrências; publicação e commits seguem a governança do repositório.
