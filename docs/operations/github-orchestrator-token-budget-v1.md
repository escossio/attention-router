# Contrato focal de orçamento — #553

Candidato inativo, não é autorização de execução nem mudança de assinatura.
O objetivo é preservar a autoridade do proprietário sobre capacidade e custo
enquanto a Andy coordena solicitações semanticamente. Não muda produto/canais,
continuidade ou histórico, nem instala coletor, serviço, banco ou credencial.

## Evidência e fonte

Baseline a569282faf511aee5e7a16e77b2cf04ff2b98839. Código anterior:
controller.py (Journal, parse_events, sanitize_usage, Projection), native_harness.py
(pin gpt-6.2-sol/low), leitor MGMT v1. O piloto histórico de slot único permanece
inalterado quando não se injeta o novo contrato. A autorização de um piloto
histórico não habilita novos agentes.

Na R4, a CLI do AGT era 0.172.0; na R5, a versão observada é 0.180.0.
`codex app-server generate-json-schema` gerou GetAccountResponse,
GetAccountRateLimitsResponse, NullableGetAccountRateLimitsParams e
ThreadTokenUsageUpdatedNotification. Referência oficial:
https://github.com/openai/codex/blob/main/codex-rs/app-server/README.md
(account usage reads); usar schema da versão instalada como limite de compatibilidade.
Campos oficiais: `account/read` com `workspaceRouting.chatgptAccountId`
experimental e `account/rateLimits/read` com `accountId`. O reader consulta
a conta antes e depois da quota na mesma sessão e exige identidade ChatGPT,
workspace estável e igualdade com a conta esperada aprovada pelo operador.
`userId` pertence a outro espaço de identidade e não substitui o workspace.
Ausência do roteamento experimental, troca de conta ou identidade divergente
gera unknown. A consulta de quota sem `threadId` usa a configuração padrão
não vinculada a projeto; aplicabilidade a um futuro turno de projeto ainda
precisa de prova específica. Nenhuma identidade ou payload bruto é publicado.
Demais campos oficiais: rateLimitsByLimitId, primary/secondary, usedPercent,
resetsAt (epoch), windowDurationMins, ordinaryUsageAllowed, accountId.
Se faltar identidade esperada, bucket, janela, reset, permissão ordinária,
validade ou o método não estiver disponível, admission fail-closed. Não
deduzir capacidade de outras contas, créditos, reset ou custo.
Não se usa suporte a Luna Reserve nem resgate de créditos, API paga, login,
thread/start, turn/start ou fallback. O reader precisa rodar no contexto
autenticado correto, com identidade esperada fornecida privadamente pelo
operador; não copia ou lê material de autenticação. Sondagem real anterior,
registrada no retorno 8001908541 de #553: CLI local root autenticado por
ChatGPT, RPC initialize/initialized/account/rateLimits/read, sem thread/turn,
resgate de créditos, fallback ou inferência. Resultado saneado **unknown**,
sem janela utilizável; não demonstrou identidade da conta do worker.
Nesta revisão, a inspeção da fronteira native_harness.py confirma que o
cliente dedicado recebe a identidade somente dentro do jail com UID,
mount, egress e pin verificados; o caminho existente de run_candidate
também executa o piloto e não é uma API exclusiva de leitura. Não existe
seam operacional homologada para ler exclusivamente a conta nesse contexto.
Executá-lo, iniciar cliente fora dessa fronteira, examinar/copiar auth.json
ou alterar login/configuração não é prova segura autorizada. Mantido unknown,
sem nova sondagem, sem envelope inventado e sem ativação do reader.
O mock JSON-RPC verifica
método, resposta, timeout e ausência de outros RPCs; não representa saldo
real. Os testes sintéticos de identidade também não comprovam que o worker
dedicado usa a conta aprovada. Janelas ausentes ou nulas, inclusive
`spendControlReached` sem valor, continuam unknown salvo contrato positivo e
independente de aplicabilidade; nunca indicam capacidade ilimitada. Os pilotos
#538/#551 (20.577/22.149 tokens brutos) não calibram consumo
de programação nem percentuais. Não atribuir as amostras a custo.

Reuso de escossio/andy-codex-supervisor: inspeção de lab_policy.py
(_objective_budget_within_profile, _exhausted_budget; contexto indisponível
nega), adaptação de separação entre perfil, objetivo e esgotamento; não
importa plataforma/execução. Journal e projeção atômica existentes são
reutilizados para novas tentativas. Sem novo banco.

## Três responsabilidades

- Operador define política privada por conta e época local: slots 1–6,
  teto global e por tarefa em tokens brutos conhecidos, margem em percentual
  para auditoria e envelope por classe em tokens e percentual **independentes**.
  A classe sem envelope explicitamente definido bloqueia. Não há conversão
  percentual/tokens. A escolha inicial recomendada é negar quando desconhecido,
  slot único somente após evidência de conta e envelope aceito; nenhum valor
  arbitrário de margem/teto será instalado. Fixtures são valores inventados.
- Reader obtém snapshot oficial na conta esperada, com TTL curto e limite
  de latência; só publica lista permitida de campos. Sem lançamento.
- Budget.admit reserva via Journal privado separado sob a mesma raiz, reaberto
  sob flock a cada transação. Identifica issue/run/attempt, modelo/effort,
  classe e prazo. Reserva ocorre antes da assunção e antes do lançamento
  há nova validação da cota. O contrato não autoriza nada por si: os gates
  existentes continuam obrigatórios. Budget.record registra contadores
  saneados e resultado; cumulativos não são somados a eventos anteriores.
  A monotonicidade vale também para o recibo terminal não cumulativo:
  mantém o maior valor coerente observado, separa proveniência de evento
  cumulativo, recibo parcial e terminal, preserva evidência saneada de
  conflito e retém reserva em divergência, mesmo com cleanup confirmado.
  Eventos cumulativos antigos sem novos valores são duplicatas, não
  confirmação terminal. Repetir um recibo divergente não o concilia;
  um recibo terminal idêntico já liquidado é idempotente.
  Para futuros app-server threads, o chamador associa uma thread nova ao attempt
  via bind_thread; record_event rejeita identidade divergente e total duplicado.
  Não misturar threads ou retries.
  gross=entrada+saída; cache e raciocínio são subconjuntos. Parcial ou cleanup
  incerto mantém reserva, inclusive após reset ou perda do processo; somente
  recibo completo e cleanup confirmado permite settlement. Não há auto-retry.
  A reconciliação manual deverá comprovar contadores/cleanup ou decidir
  explicitamente a alocação de reservas desconhecidas; não apagar journal.

Estimativa tokens: máximo do envelope aceito e uso medido das tentativas
liquidadas da mesma classe/modelo/effort; não é limite estatístico nem
garantia de que a execução cabe. Percentual é envelope conservador separado
e todas as reservas pendentes e settlements posteriores ao snapshot são
considerados, inclusive ante alteração externa. Não promete teto rígido
durante a inferência; o backend pode consumir mais, e outros chats podem
reduzir cota após o último read. A janela nunca reabilita por conta própria. O watermark de observação reside no mesmo
journal privado sob o mesmo flock que admissão/revalidação, separado da
lista de tentativas. Uma leitura posterior é persistida mesmo se a quota
negar; uma leitura anterior é recusada, inclusive entre reservas e resets.
No mesmo segundo, combina-se o maior percentual e o menor prazo e exige-se
permissão ordinária em ambas. Reset incompatível ou unknown no mesmo
segundo bloqueia até observação posterior; não inferir ordem inexistente.
Falha de aquisição (reader ausente, exceção, None, origem, estrutura, prazo
ou identidade inválidos) persiste uma barreira unknown no mesmo flock,
com instante local da tentativa de admissão/revalidação, nunca timestamp
atribuído ao provedor. Usa-se o máximo entre o relógio local e o watermark
anterior, sem regressão por rollback do relógio. A leitura conhecida anterior
ou igual não reabre nenhum slot nem após reset; somente observação válida
inequivocamente posterior pode fazê-lo. A projeção saneada não apresenta
timestamp fictício do provedor, detalhes de exceções ou saldo; snapshots
anteriores/iguais à barreira não exibem cota conhecida. Reservas e recibos
existentes permanecem intactos. A barreira é registrada quando a operação
adquire o journal; se o lock não está disponível, a própria operação bloqueia
e não afirma persistência. O contrato não abrange coordenação entre hosts.
Orçamento global é medido localmente desde época configurada, não saldo
ChatGPT; não alterar a época para liberar reservas pendentes. Um único
journal por conta, compartilhado por todos os futuros slots; sem garantia
de exclusão entre hosts, contas ou chats externos. Não configurar
políticas concorrentes divergentes. O slot operacional existente continua 1.

## Integração e limites

Seam candidato Controller(budget=..., quota_reader=...): opção de injeção
em testes e futuro escalonador #554, não habilitada pelo CLI/produção.
Bloqueio inicial não causa claim/launch; bloqueio após claim mantém
recibo/reserva para reconciliação sem replay. O controlador guarda o recibo
terminal antes da gravação no orçamento. Só `settled` ou exatamente o
mesmo recibo `already_settled` conclui a contabilização. Falha de lock,
identidade, persistência, parcial ou conflito é registrada separadamente
do resultado da tarefa e no retorno imutável; gera pendência e impede
novo lançamento. Se houver crash após commit do orçamento e antes de
confirmar contabilização no controlador, retomar apenas o mesmo recibo
é idempotente, sem nova ação do agente ou duplicação de devolutiva.
`reconcile_budget_receipt` é seam candidato para retry explícito pela
auditoria em falhas transitórias, sem novo POST/launch; não autoriza a
resolução automática de divergência de contadores nem a mudança de cota. O campo opcional budget
versão 1 estende state-v1.json de modo retrocompatível (leitor antigo ignora).
Observabilidade expõe agregados mínimos, contagem de incertezas e janela
percentual; não expõe identidade de conta, entradas brutas, mensagens,
chaves de journal, pricing ou comandos. Vence separadamente do snapshot.
A UI mostra uso medido conhecido, não saldo. Integração do leitor na
identidade confinada, política privada calibrada, resolução de reservas
incertas e integração de eventos app-server multithread ainda exigem revisão
prévia ao #554. Nenhum lançamento real, configuração, processo de
supervisor ou deploy modificado.
Composição: #552 mantém a saúde/validade independente e seus campos no
Controller/projeção/leitor MGMT; #553 mantém o orçamento como extensão
opcional e os recibos anti-replay; #557 mantém o inventário de checks
nativos completo, sem tolerar duplicatas ou escolher o último check.
O delta corretivo de aquisição não modifica native_checks nem MGMT.
Certificação da composição requer SHA novo após base #552 aceita.

Testes focais offline: test_orchestrator_token_budget.py, test_github_orchestrator.py,
test_orchestrator_mgmt.py e test_orchestrator_mgmt_ui.cjs. Gates pesados
distribuídos por SHA. Auditoria deve avaliar estas limitações antes da
habilitação; o próximo incremento não pode presumir aprovação ou seis vagas
reais. Rollback: descartar PR não integrado, não apagar receipts.
