# Attention Router: arquitetura lógica e ambientes de execução

O Attention Router coordena as fronteiras que permitem à Andy interpretar contexto, avaliar autoridade e realizar trabalho permitido. Sua arquitetura lógica é descrita independentemente de uma máquina física específica. Este artigo agrupa responsabilidades existentes para fins de explicação; os grupos não são serviços novos nem uma topologia de implantação certificada. Inventário físico, capacidade e cabeamento de referência ficam para revisão separada após a recuperação da infraestrutura.

## Quais são as responsabilidades lógicas?

O ingresso recebe e admite eventos; o núcleo reúne contexto escopado, interpreta solicitações e avalia políticas e autoridade; a execução trata intents, trabalho em outbox e adaptadores externos; a observabilidade correlaciona estado técnico, auditoria e evidências de entrega; engenharia e CI validam artefatos versionados. A persistência sustenta essas responsabilidades de forma transversal. O plano de controle do proprietário é uma fronteira restrita de autoridade, não parte do ingresso público. São agrupamentos editoriais dos contratos, não alegação de que cada grupo seja implementado como um único processo.

Fontes: [visão arquitetural](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/architecture/overview.md), [fronteiras de confiança](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/architecture/trust-boundaries.md), [separação administrativa/ingresso](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/adr/0007-control-plane-and-ingress.md), [propósito fundador](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/vision/ANDY-PROPOSITO-E-PRINCIPIOS.md).

## Quais ambientes de execução estão documentados?

O Compose público básico declara PostgreSQL, API e worker, com perfis opcionais de ingresso de canais. É um ponto de partida, não um inventário completo de produção. Os registros existentes distinguem também serviços operacionais, laboratórios isolados com dados sintéticos, candidatas à espera de ativação ou cutover e validação CI por SHA exato. Essas categorias podem se sobrepor no ciclo de vida, mas não devem compartilhar autoridade ou estado produtivo apenas por utilizar o mesmo host ou imagem. Um piloto isolado não comprova um ambiente permanente de homologação separado. Uma infraestrutura completa e permanentemente segregada de desenvolvimento, homologação e produção não foi demonstrada por essas fontes.

Fontes: [Compose público](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/compose.yaml), [contrato de execução CI](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/ops/provisioning/distributed-ci-lab/README.md), [testes com banco descartável](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/adr/0009-postgresql-integration-tests.md).

## Como execução e autoridade são isoladas?

Um container é uma fronteira de execução, não uma concessão automática de confiança ou identidade de rede. O contrato de posicionamento deriva conectividade do grafo de comunicação e da alcançabilidade mínima. O contrato de ingresso neutro vincula eventos admitidos a identidades autenticadas de tenant/integração; seu receptor limitado documentado fica desabilitado por padrão e não despacha trabalho admitido. A preparação de ingresso independente separa responsabilidades de ciclo de vida, preservando admissão e autoridade; permanece apenas preparação, não cutover aprovado. Um pacote de contexto privado distingue um perfil desabilitado de um perfil restrito ao proprietário, com acesso escopado a dados e ativação explícita. São exemplos de fronteiras diferentes; nenhum comprova isoladamente a segregação integral de tenants ou ambientes.

Fontes: [contrato de posicionamento](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/architecture/container-communication-network-placement-v1.md), [vínculo autenticado de tenant](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/adr/0020-neutral-ingress-and-authenticated-tenant-binding.md), [preparação de ingresso independente](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/ops/context-canary/ingress-split/README.md), [contrato de runtime privado](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/ops/context-canary/private-runtime.md).

## Que evidências de isolamento já existem?

O piloto OCI do webhook GitHub relata execução real de container com credencial HMAC sintética e SQLite isolado, incluindo admissão válida, deduplicação de replay, recusa de solicitações sem assinatura ou não autorizadas e integridade do banco. O tráfego produtivo do GitHub não foi direcionado ao piloto. A candidata OCI de publicadores restringe a inicialização a um perfil explícito pós-drain e documenta a transferência coordenada da titularidade do SQLite compartilhado; seus testes offline de importação/sintaxe não comprovaram cutover em produção. O pacote de inventário Docker separa o agente de um proxy dedicado com API allowlisted e documenta respostas laboratoriais para operações permitidas e negadas. Montar um socket como somente leitura não equivale a conceder apenas autoridade de leitura no Docker.

Um registro separado de 13/11/2026 relata reboot controlado e recuperação autônoma de sete containers do núcleo, com convergência de boot e reconciliação de ciclo de vida aprovadas. É evidência operacional datada de boot, não prova de entrega real de mensagens nem de disponibilidade atual. O registro posterior de incidente de 25/11 e o gate global de portabilidade conservam pendências próprias. Descrições históricas de candidatas não devem ser lidas como inventário atual.

Fontes: [piloto webhook #328](https://github.com/escossio/attention-router/issues/328), [candidata de publicadores #329](https://github.com/escossio/attention-router/issues/329), [gate de cutover CI #324](https://github.com/escossio/attention-router/issues/324), [fronteiras do inventário Docker](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/ops/observability/docker-inventory/containers/README.md), [evidência de boot e modalidade](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/operations/whatsapp-voice-modality-20261113.md), [checkpoint de recuperação de rede #472](https://github.com/escossio/attention-router/issues/472).

## Quais contratos um terceiro pode reproduzir?

Em 07/12/2026, um checkout limpo na revisão exata abaixo foi testado em ambiente virtual isolado com Python 3.11.2. As versões das dependências diretas estão fixadas no comando; este procedimento focalizado não é um build da aplicação integralmente travado por hashes. As versões transitivas observadas foram iniconfig 2.3.1, packaging 26.4, pluggy 1.7.0, Pygments 2.21.0, typing-extensions 4.16.0 e greenlet 3.5.6. Use checkout descartável sem configuração privada. Esses seis arquivos exercitam contratos de manifestos, verificações de fonte, registro temporário de entrega em SQLite e guardrails de arquitetura, não implantação Docker ao vivo. Não são necessários segredos de provedores, banco produtivo, daemon Docker ou worker.

```sh
# Em checkout limpo de 0531898d006b61d82db1f9db24fd2ad97609202a
lab=$(mktemp -d)
python3 -m venv "$lab/venv"
"$lab/venv/bin/python" -m pip install --only-binary=:all: \
  pytest==9.1.1 PyYAML==6.0.2 sqlalchemy==2.0.32
env -i PATH=/usr/bin:/bin HOME="$lab" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
  "$lab/venv/bin/python" -m pytest -q \
  tests/test_github_ci_publisher_oci_contract.py \
  tests/test_github_webhook_oci_contract.py \
  tests/test_roc_docker_inventory_container_contract.py \
  tests/test_context_ingress_split_package.py \
  tests/test_whatsapp_runtime_architecture.py \
  tests/test_runtime_network_provisioning.py
```

Resultado observado: 28/28 aprovados em 0,20 segundo de execução do pytest (excluídos checkout e instalação de dependências). É evidência executável de primeira parte com entradas de teste e estado local. Não comprova o isolamento de uma stack produtiva em execução.

Fontes: [testes OCI de publicadores](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/tests/test_github_ci_publisher_oci_contract.py), [testes OCI do webhook](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/tests/test_github_webhook_oci_contract.py), [testes de inventário](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/tests/test_roc_docker_inventory_container_contract.py), [testes de separação de ingresso](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/tests/test_context_ingress_split_package.py), [testes de arquitetura WhatsApp](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/tests/test_whatsapp_runtime_architecture.py), [testes de rede do runtime](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/tests/test_runtime_network_provisioning.py).

## O que ainda é necessário para portabilidade e validação operacional?

A decisão global container-first exige portabilidade dos componentes próprios do projeto por stacks versionadas, com exceções documentadas da plataforma hospedeira, restauração autorizada de estado persistente e segredos e ensaio de recuperação de desastre em host limpo. Continua aberta. A separação entre coordenador e workers de CI e o banco de testes dedicado estão documentados; disponibilidade atual dos workers, capacidade e desempenho ficam pendentes e não são inferidos de benchmarks históricos. O registro da transição offline de 30/11 relata explicitamente NO_GO para validação operacional integrada, preservando evidências parciais anteriores. Este artigo não autoriza nova ativação do runtime nem ensaio operacional.

Uma futura avaliação independente deve reproduzir os testes focalizados e depois verificar fronteiras reais de processos, rede e dados, casos negativos de autorização, titularidade dos escritores, backup/restauração e rollback em ambiente autorizado separadamente. Evidência operacional de primeira parte não é certificação independente ou acreditada.

Fontes: [gate global de portabilidade #320](https://github.com/escossio/attention-router/issues/320), [evidências e limites da transição offline](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/operations/offline-lot-a-evidence-20261130.md), [ciclo de controle GitHub-first](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/operations/github-first-development-control-loop.md).

## Onde continuar a investigação?

[Network architecture (EN)](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/public/knowledge/network/en.md) · [Arquitetura de rede (PT-BR)](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/public/knowledge/network/pt-BR.md) · [Wiki: Infraestrutura](https://github.com/escossio/attention-router/wiki/Infraestrutura) · [metodologia de evidências e reprodução](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/docs/public/knowledge/README.md) · [estado do projeto na revisão de referência](https://github.com/escossio/attention-router/blob/0531898d006b61d82db1f9db24fd2ad97609202a/STATUS.md).
