# Andy: primeira instalação de um cliente — V1

- **Estado:** proposta documental para revisão; nenhuma implementação, homologação de provedor ou ativação decorre deste documento.
- **Data:** 2026-12-06.
- **Registro central:** [#493](https://github.com/escossio/attention-router/issues/493), [estudo dos candidatos](https://github.com/escossio/attention-router/issues/493#issuecomment-7458015854) e [checkpoint de retomada](https://github.com/escossio/attention-router/issues/493#issuecomment-7459102710).
- **Baselines da investigação reconferidos:** Attention Router `cc1f0c357ed7e14f704a5107e5d9e00cbe35bcac`; Andy Android `56e7b2b220abea9da04dfce4b1d1981f2a5fefd0`.

## 1. Objetivo, escopo e regras

Uma pessoa nova deve conseguir entrar na Andy, estabelecer seu contexto pessoal, confirmar como deseja ser conhecida, vincular seu próprio WhatsApp pela interface do aplicativo e habilitar somente uma função disponível e explicitamente autorizada. O Android é o computador de bordo do proprietário, não um console de infraestrutura. O WhatsApp é opcional e não define o produto.

A jornada serve ao [propósito fundador](../vision/ANDY-PROPOSITO-E-PRINCIPIOS.md): interpretação semântica governada por identidade, evidências, contexto e autoridade. O login não autoriza dados Google; conhecer o proprietário não autoriza divulgá-lo; vincular um canal não autoriza operar. Ausência de evidência, permissão ou capacidade resulta em estado explícito de pendência, não em sucesso aparente.

**Preservar:** identidade humana, tenants, memberships, contexto ativo, dispositivos, ClientSession, consentimentos, interlocutores, isolamento, política, aprovação, execução e comprovação de efeitos existentes. Não reintroduzir desafio por e-mail substituído pela [#64](https://github.com/escossio/attention-router/issues/64). Não reativar o motor cognitivo abandonado, importar histórico, modificar sessões operacionais, abrir noVNC ao cliente nem ampliar o escopo para outros produtos.

As regras abaixo são requisitos propostos, não descrição de enums, tabelas, endpoints ou mecanismos já implementados. Mudanças de contrato exigirão revisão e testes próprios, em etapa posterior.

## 2. Inventário de reuso e lacunas

| Componente | Evidência registrada na investigação | Decisão para a proposta |
| --- | --- | --- |
| Login Google | Credential Manager no Android; verificação backend do token por provedor/subject | Reusar; não vincular por nome/e-mail |
| Identidade, tenant, membership, dispositivo | Bootstrap recupera vínculos ou cria contexto pessoal para humano novo; dispositivo não é silenciosamente reassociado | Reusar e preservar os limites de conflito |
| ClientSession e recuperação | Fluxo existente de sessão, renovação, seleção de contexto e retorno | Reusar; manter snapshot estrito |
| Perfil do proprietário | Main não projeta o nome Google; [#492](https://github.com/escossio/attention-router/issues/492) registra a necessidade | Acrescentar confirmação e projeções autorizadas |
| Candidata de perfil | [PR #218](https://github.com/escossio/attention-router/pull/218), head `aef0e2342af12f5e4f9be924ad71a061b2eaf915`, draft/fora da main, checks com falhas na investigação | Reconciliar somente recorte pertinente; não aplicar pacote inteiro |
| Gmail/Contatos | Consentimentos adicionais separados | Reusar sob escolha da função |
| Transporte WhatsApp | Browser/Transport/Observer, identidade da conta e readiness já existentes | Preservar prova de conta, isolamento e gates; não substituir a sessão atual |
| Onboarding WhatsApp no Android | Fundação descreve instalação de canal; transporte atual exige página autenticada | Acrescentar fase anterior à autenticação e passagem controlada; ainda não demonstrada |
| Multi-instalação | Configuração unitária por processo; automação de provisionamento não demonstrada | Provar isolamento de recursos em segunda instalação antes de escalar |

Na #218, `HumanProfile`, `assistant_reference_name` e GET/PATCH de perfil sob ClientSession/OWNER são material candidato, não contrato ativo. Os checks registrados falhavam em Python e validações distribuídas Python/PostgreSQL. As migrações antigas 0051/0052 colidem com numerações já utilizadas na main. Excluir localização/divulgação sensível alheias ao recorte; reconciliar schema, contratos e testes em proposta própria. Um perfil global por humano não resolve apresentação pública por contexto/canal.

## 3. Jornada de produto

1. **Continuar com Google.** Usar o fluxo existente para verificar o token, resolver o humano, estabelecer dispositivo e ClientSession. Recuperar memberships existentes; para humano novo sem contexto, criar seu contexto pessoal idempotentemente, nunca adotar tenant legado/default. Se houver múltiplos contextos, selecionar um autorizado. Sessão recuperável não exige repetir o login. Conflito de aparelho/conta exige resolução explícita; cancelamento não cria identidade alternativa.
2. **Como devo chamar você?** Confirmar nome de tratamento editável, manual se necessário. Nome Google só é sugestão se obtido por projeção validada; não exigir Gmail/Contatos. Preferência confirmada no servidor prevalece sobre futura alteração no provedor e não é prova de nome civil.
3. **Como posso apresentá-lo?** Escolha opcional e separada, por contexto/canal/audiência; apresentação neutra quando não autorizada. A exposição de um nome não concede identidade, poderes ou acesso a quem o menciona. Ver seção 5.
4. **Conectar WhatsApp / Fazer depois.** Descobrir métodos realmente habilitados, selecionar a instalação do contexto e iniciar ou recuperar tentativa autorizada. Exibir prazo e possibilidade de cancelamento; conduzir o cliente pelo aplicativo oficial do provedor, sem console de suporte.
5. **Conferir a conta.** Exibir apenas a identificação necessária da conta efetivamente observada. O proprietário confere a correspondência; o backend exige prova válida da conta pretendida. Divergência, ausência de prova e conflito de titularidade bloqueiam o vínculo.
6. **Escolher funções.** Mostrar capacidades disponíveis e seus consentimentos específicos. Gmail e Contatos são opcionais e exibem a conta autorizada separadamente da identidade usada para login. WhatsApp conectado não liga automaticamente respostas, divulgação, coleta contextual ou importação histórica.
7. **Concluir ou retomar.** Recuperar estado autoritativo de sessão, perfil, instalação, prova, função e pendências. O cliente pode usar funções já disponíveis sem WhatsApp. Não repetir wizard ou consentimento válido por perda de estado local.

A UI deve ser acessível, com rótulos, leitura por tecnologia assistiva, estados textuais (não somente cor), opção copiável se o método por código for comprovado e recuperação após alternar aplicativos. Não prometer deep link, prazo fixo de desafio ou compatibilidade de método ainda não testado. A conclusão de configuração principal não equivale à conclusão de todos os canais.

## 4. Objetos e fronteiras de identidade

| Objeto lógico | Âmbito e autoridade | Duração |
| --- | --- | --- |
| Identidade humana | Identidade estável autenticada pelo provedor/subject existente | Persistente |
| Tenant/contexto e membership | Relação da pessoa com o contexto e papel autorizado, conforme contratos vigentes | Persistente; revogável |
| Dispositivo Android | Registro e prova do aparelho existente | Independente do canal |
| ClientSession | Pessoa, dispositivo, contexto e sessão conforme contrato vigente | Renovável/revogável |
| Perfil | Preferências confirmadas da pessoa; projeções específicas por contexto/audiência/canal | Persistente; versionável |
| Instalação de canal | Referência estável do canal do tenant/contexto; provedor, intenção de conta e recursos próprios | Persistente; pode estar desconectada/revogada |
| Tentativa de pareamento | Instalação, pessoa autorizadora, contexto, método, geração, prazo e correlação com recursos | Efêmera; terminal não reaberto |
| Prova da conta | Evidência da identidade observada no provedor, vinculada à instalação e à geração/sessão de canal vigente | Invalidável; não é um papel |
| Autorização de função | Concessão explícita no mecanismo vigente de política/autoridade, escopo, alvo, validade e revogação | Independente da conexão; reavaliada no uso |

Esses são objetos semânticos distintos, não uma ordem para criar nove tabelas. Reusar autoridades existentes e registrar somente as extensões necessárias. O servidor é fonte de verdade. Identificador Android, número digitado, nome, identificador opaco ou posse de um código não constituem autoridade.

Para a primeira prova, admite-se como **restrição candidata** no máximo uma instalação WhatsApp ativa por contexto. Isso não implica uma instalação global para todos os clientes; a cardinalidade final e a política de colisão da mesma conta em múltiplos contextos precisam ser revisadas. Até existir contrato explícito de compartilhamento/transferência, impedir adoção automática ou associação concorrente de uma conta já vinculada em outro contexto. Não revelar ao solicitante dados do outro contexto.

## 5. Perfil e projeções

Tratamento interno: registrar preferência explícita, origem, revisão e mecanismo de correção. Apresentação externa: projeção mínima, autorizada e delimitada à audiência/contexto/canal. Não derivar a segunda da primeira sem decisão. Ausência de nome no login não é falha de identidade.

O backend deve selecionar a projeção permitida para cada interlocutor, preservar o guard de visitante e invalidar projeções/caches derivados após correção ou revogação. Uma fala externa contendo nome ou telefone não promove o interlocutor a OWNER. Acesso e edição seguem ClientSession e membership vigentes; alterações do perfil representado exigem autoridade no contexto. Escopo de edição global versus representação em contexto compartilhado deve ser reconciliado com o contrato de perfil, sem presumir que todo OWNER de um tenant pode modificar a identidade de outro humano.

## 6. Estados independentes e condições de avanço

Os estados a seguir são nomes conceituais, deliberadamente não fixam representação de API/DB.

| Eixo | Estados de referência | Regra |
| --- | --- | --- |
| Configuração principal | acesso pendente; sessão estabelecida; perfil pendente/confirmado; utilizável | Canais opcionais não impedem acesso permitido |
| Instalação persistente | não configurada; pendente; vinculada; degradada; requer reconexão; suspensa; revogada | Vínculo e disponibilidade não são sinônimos; não apagar por tentativa expirada |
| Tentativa | iniciada; aguardando desafio/confirmação; verificando conta; aguardando conferência; concluída; cancelada; expirada; falhou | Cada nova tentativa tem geração própria; terminais não retornam a ativos |
| Conexão técnica | desconhecida; desconectada; conectada; degradada | CONNECTED, HTTP 200 ou QR lido não provam identidade/autoridade |
| Prova de conta | ausente; pendente; correspondente; divergente; invalidada | Só vale para a instalação e geração comprovadas |
| Função | não escolhida; pendente; autorizada; suspensa/indisponível; revogada | Autorização vigente não garante prontidão; prontidão não concede autorização |

A instalação pode manter referência de uma conta pretendida/antes comprovada enquanto sua prova atual está invalidada. Uma tentativa de reconexão não troca silenciosamente essa referência. Nova associação ou troca de conta exige fluxo explícito, prova e reconciliação das concessões antigas; não herdar autorização para outro alvo.

### 6.1 Invariantes de ativação

- Para concluir vínculo: instalação no contexto correto, tentativa vigente, autoridade atual, evidência correspondente à conta pretendida, confirmação do proprietário e ausência de conflito de titularidade. A transição é condicional à versão/geração corrente.
- Para declarar disponível: vínculo válido, prova atual e readiness real do adapter/runtime. Se qualquer dado estiver ausente, mostrar a pendência.
- Para cada efeito: adicionalmente exigir função implementada e autorizada, política/consentimento/aprovação aplicáveis, escopo do interlocutor/alvo e gates atuais de execução. Revalidar no ponto de efeito, inclusive trabalhos enfileirados. Não confundir autorização da instalação com autoridade de comando externo.
- Uma concessão persistente pode sobreviver a interrupção técnica somente para o mesmo escopo/conta e conforme contrato vigente; nunca habilita execução enquanto prova ou prontidão estiver invalidada. Reconexão não cria nova concessão.
- Identidade não resolvida ou divergente bloqueia a conclusão mesmo se alguém confirmar visualmente a tela. Número digitado é intenção, e identidade observada no provedor é evidência; não comparar apenas nomes de exibição. Resolver identificadores/aliases do provedor somente pelo mecanismo de identidade pertinente.

A distinção existente entre readiness e `owner_command_authority_ready` deve ser preservada. A prova de controle da sessão de canal não substitui autenticação Google, membership ou política.

## 7. Ciclo de tentativa, idempotência e concorrência

O contrato de instalação deve admitir criar/recuperar uma instalação por escopo autorizado, iniciar tentativa, consultar estado/desafio, confirmar conta, cancelar e recuperar estado. Métodos de provedor ficam atrás do ciclo comum. Um ID opaco nunca funciona como bearer token.

**Requisitos propostos de coordenação:**

- Criação/retry idempotente por operação e escopo, com chave vinculada à pessoa/contexto/instalação e ao conteúdo relevante. Repetição equivalente recupera o resultado; mesma chave com intenção diferente é conflito. Requisições ambíguas consultam estado antes de repetir.
- No máximo uma geração de tentativa em condições de assumir a instalação por vez. Uma nova geração não reaproveita callbacks, desafios, concessões, perfis de navegador ou leases de outra instalação. Se a anterior ainda está em reconciliação, bloquear a substituição de recursos conflitantes.
- Revalidar ClientSession, dispositivo, membership, contexto, papel de configuração e alvo em cada leitura/mutação solicitada. Ao processar callback assíncrono, autenticar a origem de serviço/provedor, correlacionar a tentativa e revalidar a autorização vinculada e vigente no servidor; callback não possui autoridade própria. Uma sessão renovada não perde a tentativa por si; uma autoridade revogada, contexto incompatível ou prova de sessão/escopo insuficiente impede avanço.
- Desafio restrito à tentativa e geração, prazo definido pelo adapter/provedor com relógio autoritativo do servidor; rotação invalida desafio anterior para fins de conclusão. Não armazenar/expor segredo além do indispensável. A expiração é aplicada também no processamento, não somente por timer do app.
- Serializar as transições concorrentes por operação condicional/atômica no estado autoritativo, com geração e versão. O desenho de persistência/locks será escolhido na implementação; o requisito é impedir duas conclusões ou ressurreição de terminal.
- Cancelamento/expiração vence se registrado antes da transição final de vínculo. Sucesso de provedor observado anteriormente, mas não confirmado/registrado, não basta para vencer. Se o vínculo já foi concluído, o cancelamento da tentativa responde com estado concluído/conflito; desconectar exige operação distinta. Nunca exibir cancelamento que o servidor não comprovou.
- Efeitos externos podem ocorrer mesmo após cancelamento local. Registrar a evidência de resultado tardio sem promover a tentativa; reconciliar/limpar somente recursos e vínculo de provedor inequivocamente exclusivos daquela geração, sob autorização aplicável. Se não for possível provar esse escopo, quarentenar e pedir resolução, sem logout global, reset de sessão existente ou efeito em outro cliente. Repetir limpeza de modo idempotente; não prometer atomicidade distribuída.
- Após perda de rede ou reinício, reconstituir estados por persistência e evidência atual, sem confiar no último desenho da tela. A tentativa continua se válida e autorizada; expiração/terminal permanece; a instalação sobrevive. Eventos duplicados, fora de ordem ou de geração antiga não alteram uma conclusão mais recente.

Exemplo sintético: A cancela tentativa G1 enquanto chega um callback de sucesso G1. Se o cancelamento venceu no estado autoritativo, G1 permanece cancelada e qualquer efeito externo é reconciliado isoladamente; nenhum novo vínculo, capacidade ou autoridade é habilitado. G2 de A e instalação de B nunca são alvo dessa reconciliação. Se a conclusão venceu antes, a UI recebe o estado concluído e oferece a operação própria de desconexão.

## 8. Isolamento de runtime e passagem de controle

A base atual usa `whatsapp-web.js` 1.34.8; `startTransport` seleciona página já autenticada antes de criar o Client. O caminho de pareamento, se escolhido, precisa operar antes desse requisito, sem enfraquecê-lo.

- Cada instalação necessita recursos de sessão do provedor próprios (perfil/armazenamento de navegador quando aplicável, credenciais, instância/adapter, configuração de identidade esperada, estado, checkpoints e filas delimitados). Não anexar ao navegador/página/perfil de outro cliente; não clonar sessão autenticada. Provisionamento manual e isolado nos bastidores é aceitável para prova inicial, não prova automação ou escala.
- Proposta de exclusão de controlador: pareamento possui controle exclusivo do recurso; entrega ao transporte só após conclusão válida e identidade comprovada. Usar posse exclusiva com geração/lease e mecanismo de fencing ou equivalente capaz de impedir controlador antigo de produzir efeitos; lease expirado sozinho não prova que o processo antigo parou. Se exclusividade não for comprovável, bloquear handoff, inclusive após reinício.
- O transporte revalida associação, conta observada, geração vigente e readiness ao assumir. Perda de conexão, QR de reautenticação, troca de conta ou perda de exclusividade invalida a prova operacional e bloqueia efeitos. Não ativar consumidores/execução por callback do browser.
- Separar isolamento de dados e de execução: consultas, desafios, logs, ingressos, caches, filas, outbox, cursores e credenciais devem respeitar tenant/instalação/conta. Um contexto não lista, lê, cancela ou confirma tentativa de outro; ID adivinhado não diferencia existência de recurso não autorizado. Testar clientes concorrentes, inclusive corrida e reinício.
- Android acessa somente Client API autenticada. CDP, Docker, navegador bruto, noVNC, credenciais e administração permanecem internos; noVNC não é método oferecido ao cliente. Suporte excepcional exige autorização própria e escopo comprovado, sem acesso cruzado.

Nenhuma decisão de container, VLAN, IP ou migração resulta desta proposta. O [invariante de rede](container-communication-network-placement-v1.md) exige grafo antes de placement. Esboço lógico para avaliação futura:

| Origem / iniciador | Destino | Protocolo/porta proposta ou existente a confirmar | Necessidade e fronteira |
| --- | --- | --- | --- |
| Andy Android | Client API | HTTPS/443 | Necessário para jornada; ClientSession e papel/escopo |
| Backend de instalação | Adapter de instalação | Contrato interno autenticado; transporte/porta a definir | Necessário se separado; operação por instalação e geração, sem credencial global exposta ao app |
| Adapter/browser de canal | Provedor | HTTPS/443 e requisitos do método a validar | Necessário no ensaio; egress e credencial isolada |
| Adapter/transport | Ingresso existente | Contrato interno vigente; protocolo/porta a confirmar | Após vínculo e escopo de ingresso autorizado; serviço autenticado e identidade comprovada |
| Backend autorizado | Persistência/cofre | Contratos internos vigentes; protocolo/porta a confirmar | Estado e segredos escopados; acesso mínimo |
| Operador autorizado | Suporte interno | Acesso de manutenção separado, se necessário | Opcional; não é fluxo do cliente |

Não pressupor reachability reversa ou trânsito. Não demonstrada necessidade de identidade L2 própria, endereço L3 dedicado ou IP estático por cliente; usar identidade de serviço quando suficiente. Placement, attachments, portas efetivas, endereços, justificativa e rollback de recursos são decisões futuras após revisão do grafo, não configuração desta spec. O ensaio deve ser removível sem reiniciar, renumerar ou limpar a instalação operacional existente.

## 9. API, UX e retomada

O bootstrap atual tem [contrato estrito](../../tests/client/test_client_session_contract.py), exclui instalações/integrações e não ganha campos silenciosamente. Evoluir por API própria aditiva ou versão explicitamente acordada; nomes de endpoints, DTOs, persistência, status HTTP e SDK ainda não congelados.

Superfícies semânticas mínimas propostas:

| Operação | Resultado observável e guardas |
| --- | --- |
| Ler/editar perfil | Revisão, origem, preferência, apresentação autorizada; conflito de edição e papel vigente |
| Ler resumo de configuração | Pendências, instalações permitidas, estados independentes e capacidades/versionamento |
| Criar/recuperar instalação e iniciar tentativa | Referência estável, geração, método realmente suportado e progresso; idempotência |
| Consultar progresso/desafio | Escopo, validade, estado autoritativo e identificação minimizada; sem acesso administrativo |
| Confirmar conta | Prova vigente, correspondência, autoridade, confirmação e exclusão de conflitos |
| Cancelar/retomar | Transição condicional, estado terminal ou recuperação; reconciliação de efeitos |
| Desconectar/revogar função | Operações separadas, confirmação e efeito no alvo específico |

Persistir apenas estado local necessário; credenciais persistentes de provedor permanecem na fronteira backend de segredos. Erros distinguem sessão expirada, autorização insuficiente, conflito/concorrência, conta divergente, método indisponível e estado desconhecido sem expor outro tenant. UI de recuperação consulta o backend.

| Situação | Comportamento esperado |
| --- | --- |
| App fechado/troca Andy → WhatsApp → Andy | Consultar mesma tentativa, se válida; preservar perfil e instalação |
| Código expira/é substituído | Invalidar o anterior; oferecer nova tentativa/desafio conforme estado, sem apagar instalação |
| ClientSession renovada | Recuperar sob mesma pessoa/contexto autorizado; não dar poder ao ID de tentativa |
| ClientSession/dispositivo/membership revogado | Bloquear acesso/avanço conforme autoridade atual; não transferir a tentativa |
| Android reinstalado, mesma pessoa | Reusar humano/contexto, recuperar perfil e instalação após prova do novo dispositivo quando exigida |
| Conta Google diferente no aparelho | Resolver conflito/troca explicitamente; não mesclar ou adotar canal de outro cliente |
| Resultado desconhecido | Consultar/reconciliar antes de novo efeito; exibir pendência |
| WhatsApp desconectado/trocado | Invalidar prova anterior e bloquear operação; preservar identidade e perfil |
| Logout da Andy | Encerrar sessão Android conforme contrato; não implica logout do WhatsApp ou apagar instalação; controlar efeitos da tentativa em curso conforme autoridade vigente |
| Desconectar WhatsApp | Suspender/bloquear canal, revogar prova/sessão do alvo conforme contrato; não apagar Google nem outros canais |
| Revogar função | Impedir novos efeitos daquela concessão, inclusive trabalho pendente; não significa logout do canal |
| Recusar Gmail/Contatos ou pular WhatsApp | Manter perfil e funções independentes utilizáveis |

Em toda ação sensível, distinguir comando solicitado, aceitação local, efeito externo comprovado e resultado inconclusivo; aplicar as regras existentes de execução/delivery. Telemetria saneada inclui correlação opaca, transição, revisão, classe de falha e evidência de reconciliação, nunca QR/código bruto, token, telefone real, conversa, segredo ou inventário privado em logs públicos/Git.

## 10. Métodos de provedor e decisões abertas

**A escolha do primeiro tipo de conta continua aberta:** WhatsApp pessoal existente, Business App existente ou número dedicado. Número dedicado é escolha de conta/uso, não por si um provedor ou método. Não migrar conta operacional para decidir.

**Candidata Web/código:** fonte oficial descreve vinculação por código confirmado no aplicativo principal. A biblioteca fixada oferece `requestPairingCode`, cancelamento e eventos de desafio. Isto demonstra disponibilidade upstream, não o pareamento físico, runtime multi-instalação nem UX Andy. Provar obtenção de desafio antes de CONNECTED, fluxo no mesmo Android, retomada, prova da conta e handoff. QR em outro display é alternativa candidata; não presumir que o mesmo aparelho escaneia sua própria tela. Dependência não oficial tem risco de bloqueio e mudanças incompatíveis, conforme mantenedor; prova técnica não equivale a aprovação comercial, conformidade ou garantia operacional.

**Candidata oficial Business:** Embedded Signup/Coexistence para contas empresariais elegíveis, sujeita a habilitação, capacidades/limites funcionais e condições aplicáveis de AI Providers. Não presumir equivalência à conta pessoal, grupos, sincronização ou aparelhos vinculados. Verificar elegibilidade, políticas, região e função ofertada antes de escolher; nenhum rollout autorizado.

**Google:** login básico via fluxo existente é distinto de escopos adicionais. Antes de prova externa, conferir projeto OAuth real, audience, package, assinatura/certificado, client IDs e APK a distribuir, estado de publicação/verificação e escopos opcionais necessários. O console privado não foi consultado. Não presumir expiração de sete dias do login básico; as restrições de Testing têm distinções por consentimento. `gmail.readonly` tem requisitos próprios de escopo restrito.

Decisões ainda não tomadas: tipo de conta, método/provedor inicial, provisionamento final, cardinalidade/compartilhamento da instalação, desenho de persistência/controle concorrente, API/SDK finais e catálogo de funções a oferecer. A arquitetura comum não depende de resolver essas escolhas agora.

## 11. Continuidade ao vivo e histórico

Aplicar o [invariante dual-track](channel-context-dual-track-v1.md).

- **Ao vivo:** nenhum comportamento vigente muda com este documento. Na implementação futura, preservar ingresso incremental de eventos novos autorizados, isolamento, proveniência, idempotência, cursores/progresso durável e consumidores explicitamente permitidos. Desconexão não deve fabricar novo baseline, duplicar mensagens ou resetar cursores. Após revogação, bloquear usos/efeitos que perderam autoridade.
- **Histórico:** intencionalmente diferido neste incremento porque fontes, finalidade, elegibilidade, janela, retenção, autorizações e limites seguros ainda requerem contrato/prova próprios. Avaliar fontes úteis do provedor/exportação separadamente. Eventos recebidos durante sincronização inicial não são automaticamente novos; classificar com evidência e fronteira temporal/cursores do provedor. Se incerto, não responder a mensagem antiga nem promover histórico a memória. Backfill futuro precisa de cursor/checkpoint e idempotência independentes, sem reescrever progresso live.
- Conhecimento contextual deriva de fontes e evidências autorizadas; pareamento, captura e disponibilidade não certificam compreensão geral nem autorizam divulgação. Não desbloquear gates anteriores de memória/contexto.

## 12. Critérios de aceite futuros (não executados)

| Prova | Resultado exigido |
| --- | --- |
| A1. Google externo no APK identificado | Mesma identidade recupera o mesmo humano; retry cria um único contexto pessoal; identidades distintas não se mesclam por nome/e-mail; conflito de dispositivo explícito |
| A2. Contexto e papel | Contexto selecionado válido; membro sem autoridade não configura perfil representado/canal; contexto cruzado bloqueado |
| A3. Perfil | Ausência de nome Google permite preenchimento; nome confirmado sobrevive a login/reinstalação; correção/revogação atualiza projeção; visitante continua visitante |
| A4. Segunda instalação | Conta e recursos próprios, sem tocar perfil/transporte/cursores operacionais existentes; não adotar canal de outro contexto |
| A5. Método real | Pareamento no Android com retorno ao mesmo estado; QR alternativo só se validado; conta efetivamente autenticada corresponde à intenção |
| A6. Prova negativa | CONNECTED com conta divergente/desconhecida não conclui; confirmação visual não contorna; identidade antiga invalidada impede efeitos |
| A7. Concorrência | Cancelamento antes e depois de conclusão, expiração durante confirmação, callback tardio/duplicado/fora de ordem, desafio antigo e nova geração; nenhuma ressurreição; limpeza delimitada |
| A8. Autoridade | Renovação legítima retoma; revogação de sessão/dispositivo/membership bloqueia avanço sem transferência; autenticação de callback não concede papel; função revogada impede efeito pendente |
| A9. Dois clientes concorrentes | A não lê, lista, cancela, confirma ou recebe desafios/eventos/cache/credencial/outbox de B, inclusive por ID copiado e corrida/reinício |
| A10. Handoff e recuperação | Um controlador por recurso; falha/reinício e lease antigo não permitem dois escritores; app fechado/reinstalado recupera instalação válida sem duplicação/reset |
| A11. Autorização e UX | Conexão não habilita resposta, divulgação, histórico ou função indisponível; negar consentimento preserva outras funções; resumo reflete cada eixo; suporte não exposto ao cliente |
| A12. Continuidade/histórico | Eventos novos autorizados preservam progresso; replay/sincronização inicial não dispara resposta antiga nem importação implícita; instalação preexistente continua funcional |

Evidência de aceitação: testes de contrato/autorização/estado com fixtures sintéticas, testes de corrida e isolamento, baseline/artefato identificados, ensaio de provedor e Android físico quando autorizados. Registrar transições, provas negativas e preservação da instalação de controle; nunca registrar segredos ou dados reais em Git. Teste simulado não comprova provedor; CI não comprova Android físico; documentação não comprova implementação.

## 13. Sequência proposta e gates

1. **Documentação (etapa atual):** consolidar e revisar esta proposta ligada à #493, sem implementação. Revisão deve conferir identidade, autoridade, retomada, concorrência, histórico, isolamento e fronteiras.
2. **Perfil inicial (futura):** reusar login/bootstrap/sessão, reconciliar recorte de #218 e #492, validar perfil e projeções sem reabrir outras frentes.
3. **Instalação/ensaio de canal (futura):** após decisão do tipo de conta e autorização própria, provar método em recursos isolados, contrato, cancelamento, prova de conta e handoff; preservar transporte.
4. **Jornada Android (futura):** integrar contratos validados, verificar APK e conta externa de teste, executar matriz de aceitação. Só oferecer capacidades comprovadas.
5. **Promoção (fora desta autorização):** revisão, CI no SHA, evidência de isolamento/ensaios e autorização operacional específica, conforme [governança GitHub-first](../operations/github-first-development-control-loop.md). Merge, implantação, migração, provisionamento real e liberação de efeitos são decisões separadas.

**Estado verdadeiro:** estudo feito e proposta documental em revisão. Não houve implementação deste onboarding, teste de provedor, criação de instalação real, merge ou deploy nesta retomada. A conta de teste, seu controle pelo proprietário, tipo de conta e configuração OAuth real são pendências da prova futura. Nenhuma ação em infraestrutura ou sessão operacional é parte desta entrega.

## 14. Referências rastreáveis

Contratos e código nas revisões investigadas:

- [Fundação Android, seção 10](../superpowers/specs/2026-09-11-andy-android-foundation-design.md); [arquitetura e autoridade](overview.md); [#64](https://github.com/escossio/attention-router/issues/64).
- [Coordenador Android](https://github.com/escossio/andy-android/blob/56e7b2b220abea9da04dfce4b1d1981f2a5fefd0/features/onboarding/src/main/java/io/github/escossio/andy/features/onboarding/OnboardingCoordinator.kt).
- [Verificador Google](../../attention_router/integrations/google_identity.py); [bootstrap](../../attention_router/infrastructure/client_bootstrap_repository.py); [contrato de sessão](../../tests/client/test_client_session_contract.py).
- [Identidade WhatsApp](../../whatsapp-transport-local/src/identity.js); [transporte](../../whatsapp-transport-local/src/transport.js); [status](../../whatsapp-transport-local/src/status.js); [dependência fixada](../../whatsapp-transport-local/package.json).
- [#492](https://github.com/escossio/attention-router/issues/492), [#218](https://github.com/escossio/attention-router/pull/218), [#493 e estudo](https://github.com/escossio/attention-router/issues/493#issuecomment-7458015854).

Fontes externas do estudo de 2026-12-06, não revalidadas nesta consolidação porque não se decidiu provedor nem se executou ensaio:

- [Vinculação WhatsApp por número/código](https://faq.whatsapp.com/1324084875126592/?cms_platform=web&locale=pt_BR); [API da biblioteca](https://docs.wwebjs.dev/Client.html#requestPairingCode); [código upstream fixado](https://github.com/wwebjs/whatsapp-web.js/blob/eb076b0c4075f5c295d5633f4c587d02ef4e5cf1/src/Client.js); [aviso do mantenedor](https://github.com/wwebjs/whatsapp-web.js/blob/eb076b0c4075f5c295d5633f4c587d02ef4e5cf1/README.md).
- [Embedded Signup](https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/overview); [Coexistence](https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/onboarding-business-app-users); [Tech Provider](https://developers.facebook.com/documentation/business-messaging/whatsapp/solution-providers/get-started-for-tech-providers); [versão 5](https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/version-5); [AI Providers](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing/ai-providers/).
- [Google Audience](https://support.google.com/cloud/answer/15549945?hl=en); [Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes); [Android authorization](https://developer.android.com/identity/authorization).

Revalidar versões e políticas quando a próxima decisão depender delas.
