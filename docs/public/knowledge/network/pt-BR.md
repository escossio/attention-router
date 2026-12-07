# Attention Router: infraestrutura e arquitetura de rede

O Attention Router é um runtime de agentes governado por políticas. Sua arquitetura de rede estabelece que a conectividade de um componente deve resultar de suas necessidades de comunicação, e não simplesmente da existência de um container. A apresentação adota uma perspectiva ascendente inspirada no modelo OSI, sem confundir esse modelo de comunicação com uma classificação de todo o software.

## Qual é a arquitetura física de referência?

O desenho de referência informado pelo mantenedor separa três funções: gerência, uplink dos serviços em containers e captura passiva de tráfego por espelhamento (SPAN/port mirror). Os registros públicos documentam a separação entre gerência e trunk L2 e duas fontes de captura, espelhamento e trunk. A instalação física simultânea das três interfaces ainda requer evidência histórica específica. Este desenho não é um inventário atual nem implica redundância física. Uma contingência de hardware deve ser registrada separadamente, sem redefinir o desenho de referência.

Fontes: [captura SPAN/trunk (#325)](https://github.com/escossio/attention-router/issues/325), [contrato e intervenção de rede (#472)](https://github.com/escossio/attention-router/issues/472).

## Como o projeto decide a rede de cada container?

Existe um contrato versionado que exige definir o grafo de comunicação, as fronteiras de confiança e autoridade e a alcançabilidade mínima antes de escolher a rede. Somente depois são decididas as necessidades de identidade L2/L3 e de endereçamento. Bridges, macvlan, VLANs e endereços dedicados precisam de justificativa; DNS interno pode ser suficiente. Multi-homing exige justificativa e não deve criar trânsito não previsto.

A regra consta também das instruções de desenvolvimento. A existência do contrato não comprova, isoladamente, a conformidade de todos os serviços implantados.

Fontes: [contrato de posicionamento de rede V1](https://github.com/escossio/attention-router/blob/cc1f0c357ed7e14f704a5107e5d9e00cbe35bcac/docs/architecture/container-communication-network-placement-v1.md), [AGENTS.md](https://github.com/escossio/attention-router/blob/cc1f0c357ed7e14f704a5107e5d9e00cbe35bcac/AGENTS.md), [issue #266](https://github.com/escossio/attention-router/issues/266).

## A conectividade concede autoridade para agir?

Não. O contrato distingue alcançabilidade de rede de autoridade de aplicação. Um serviço pode alcançar outro sem ter autorização para invocar uma operação. Cada fluxo deve declarar iniciador, direção, protocolo, finalidade, zona de confiança e mecanismo de autenticação ou autoridade. O isolamento de rede não substitui o controle de aplicação.

Fonte: [invariante de comunicação e posicionamento](https://github.com/escossio/attention-router/blob/cc1f0c357ed7e14f704a5107e5d9e00cbe35bcac/docs/architecture/container-communication-network-placement-v1.md).

## Há evidências de engenharia das camadas inferiores?

É necessário distinguir os tipos de evidência. Os registros abaixo são evidências de engenharia produzidas pelo próprio projeto, não certificação independente ou acreditada. Uma entrada ou topologia de teste sintética não torna simulada a execução de código real ou de mecanismos do sistema operacional. Um teste de laboratório bem-sucedido, por si só, não comprova operação de serviços em produção.

O registro de 25/11/2026 relata 33 verificações laboratoriais aprovadas: namespaces, VLANs sintéticas, macvlan, roteamento e firewall (11/11); conector de destino fixo via socket Unix (12/12); ativação, isolamento e recuperação pelo systemd (10/10). A topologia de teste e o corpo HTTP eram sintéticos; o registro relata ativação real pelo systemd e execução de mecanismos de rede Linux em laboratório isolado. Nenhum enlace físico produtivo foi conectado.

**Validação operacional controlada (25/11/2026):** a intervenção separada em produção relata uma primeira tentativa rejeitada com rollback verificado, seguida de 11/11 verificações de posicionamento e 8/8 verificações pós-mudança. O health público passou de HTTP 502 a HTTP 200, a resposta coincidiu por hash com a do conector local e a captura confirmou o percurso no trunk físico. Dezenove outras origens mantiveram seus resultados anteriores, dez das quais já apresentavam erros. Nenhuma operação de negócio ou webhook foi disparado. Isso constitui evidência da recuperação de conectividade ensaiada, não certificação de todos os fluxos, boot, entrega de mensagens ou prontidão de produção. Os scripts completos do laboratório histórico e a evidência operacional bruta permanecem privados conforme o checkpoint; a reprodução independente pública daquele ensaio exato continua pendente.

Fonte: [checkpoint de engenharia #472](https://github.com/escossio/attention-router/issues/472).

**Verificações executáveis reproduzíveis, distintas do ensaio histórico:** o pacote versionado ROC-NETWORK/OSI testa a lógica real de classificação de topologia e descoberta utilizando dados de teste. Em um checkout limpo do commit `52d88a80268fd1bc34ed6c52b234afb994f03ffa`, os comandos abaixo foram verificados em 07/12/2026 com Python 3.11.2 e Node.js 22.23.2. Execute-os a partir da raiz do repositório; não são necessários segredos de produção nem acesso ao roteador.

```sh
cd ops/observability/network-osi
node test_discovery.cjs
PYTHONPATH=../../provisioning/andy-ops-panel python3 -m unittest discover -s . -p 'test_*.py'
python3 -m py_compile *.py
```

Resultado observado: dados de teste de descoberta PASS, 4/4 testes Python PASS, compilação PASS. Os testes abrangem topologia incompleta ou inconsistente, classificação de estados de vizinhança e validação de URLs do painel, não coleta SNMP ao vivo ou encaminhamento físico. O comando unittest sem qualificação do pacote falhou ao importar um módulo do painel em um checkout limpo; o caminho explícito de módulos acima resolve essa falha de reprodução sem modificar código da aplicação.

Fontes: [pacote ROC-NETWORK/OSI](https://github.com/escossio/attention-router/blob/52d88a80268fd1bc34ed6c52b234afb994f03ffa/ops/observability/network-osi/README.md), [testes de topologia](https://github.com/escossio/attention-router/blob/52d88a80268fd1bc34ed6c52b234afb994f03ffa/ops/observability/network-osi/test_topology.py), [testes de descoberta](https://github.com/escossio/attention-router/blob/52d88a80268fd1bc34ed6c52b234afb994f03ffa/ops/observability/network-osi/test_discovery.cjs), [testes do painel](https://github.com/escossio/attention-router/blob/52d88a80268fd1bc34ed6c52b234afb994f03ffa/ops/observability/network-osi/test_panel.py).

## Como são investigadas perdas e desempenho de rede?

Uma revalidação de 25/11/2026 registrou 1.082.147 observações de pacotes acumuladas em duas fontes, sem descartes registrados nas interfaces ou sockets de captura naquela amostra. O mesmo registro aponta falhas acumuladas de entrega aos assinantes internos: 12 no espelhamento e 3 no trunk. Não é prova de ausência integral de perdas.

Um ensaio A/B de fila de hardware versus PFIFO de 100 pacotes avaliou descartes, quadros PAUSE, CPU e saúde. Não demonstrou superioridade da PFIFO; a configuração anterior foi restaurada. As janelas de baixa carga não comprovam comportamento sob saturação.

Fontes: [revalidação de captura](https://github.com/escossio/attention-router/issues/472#issuecomment-7171153660), [resultado A/B](https://github.com/escossio/attention-router/issues/472#issuecomment-7173026074).

## O que permanece em aberto?

A portabilidade integral, a certificação de boot, a reconciliação de alterações operacionais e a migração da captura para OCI possuem gates próprios. A maturidade de cada capacidade deve ser avaliada separadamente como documentação, implementação, teste, integração, demonstração e validação operacional. O projeto permanece public prerelease conforme a documentação de referência. A reprodução independente de alegações operacionais exige protocolo definido, versões identificadas, baseline e resultados esperados, casos positivos e negativos, evidência bruta com divulgação controlada e procedimento de rollback. Resumos públicos não equivalem a atestação de terceiros. Um futuro avaliador pode começar pelas verificações executáveis acima e depois reproduzir ensaios controlados de rede e recuperação em ambiente separado e autorizado.

Fontes: [gate global de portabilidade #320](https://github.com/escossio/attention-router/issues/320), [captura #325](https://github.com/escossio/attention-router/issues/325), [checkpoint #472](https://github.com/escossio/attention-router/issues/472), [README de referência](https://github.com/escossio/attention-router/blob/cc1f0c357ed7e14f704a5107e5d9e00cbe35bcac/README.md).

## Onde continuar a investigação?

[Wiki: Redes e comunicação](https://github.com/escossio/attention-router/wiki/Infraestrutura-Redes-e-comunica%C3%A7%C3%A3o) · [Wiki: Infraestrutura](https://github.com/escossio/attention-router/wiki/Infraestrutura) · [Documentação versionada](https://github.com/escossio/attention-router/tree/cc1f0c357ed7e14f704a5107e5d9e00cbe35bcac/docs) · [Estado do projeto](https://github.com/escossio/attention-router/blob/main/STATUS.md).
