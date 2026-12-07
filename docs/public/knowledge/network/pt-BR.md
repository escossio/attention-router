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

O registro de 25/11/2026 relata 33 verificações laboratoriais aprovadas: namespaces, VLANs sintéticas, macvlan, roteamento e firewall (11/11); conector de destino fixo via socket Unix (12/12); ativação, isolamento e recuperação pelo systemd (10/10). Em uma intervenção controlada posterior, o health público passou de HTTP 502 a HTTP 200 e a captura confirmou o percurso no trunk. Houve rollback de uma tentativa anterior. O registro não certifica todos os fluxos, o boot ou a entrega de mensagens.

Fonte: [checkpoint de engenharia #472](https://github.com/escossio/attention-router/issues/472).

## Como são investigadas perdas e desempenho de rede?

Uma revalidação de 25/11/2026 registrou 1.082.147 observações de pacotes acumuladas em duas fontes, sem descartes registrados nas interfaces ou sockets de captura naquela amostra. O mesmo registro aponta falhas acumuladas de entrega aos assinantes internos: 12 no espelhamento e 3 no trunk. Não é prova de ausência integral de perdas.

Um ensaio A/B de fila de hardware versus PFIFO de 100 pacotes avaliou descartes, quadros PAUSE, CPU e saúde. Não demonstrou superioridade da PFIFO; a configuração anterior foi restaurada. As janelas de baixa carga não comprovam comportamento sob saturação.

Fontes: [revalidação de captura](https://github.com/escossio/attention-router/issues/472#issuecomment-7171153660), [resultado A/B](https://github.com/escossio/attention-router/issues/472#issuecomment-7173026074).

## O que permanece em aberto?

A portabilidade integral, a certificação de boot, a reconciliação de alterações operacionais e a migração da captura para OCI possuem gates próprios. A maturidade de cada capacidade deve ser avaliada separadamente como documentação, implementação, teste, integração, demonstração e validação operacional. O projeto permanece public prerelease conforme a documentação de referência.

Fontes: [gate global de portabilidade #320](https://github.com/escossio/attention-router/issues/320), [captura #325](https://github.com/escossio/attention-router/issues/325), [checkpoint #472](https://github.com/escossio/attention-router/issues/472), [README de referência](https://github.com/escossio/attention-router/blob/cc1f0c357ed7e14f704a5107e5d9e00cbe35bcac/README.md).

## Onde continuar a investigação?

[Wiki: Redes e comunicação](https://github.com/escossio/attention-router/wiki/Infraestrutura-Redes-e-comunica%C3%A7%C3%A3o) · [Wiki: Infraestrutura](https://github.com/escossio/attention-router/wiki/Infraestrutura) · [Documentação versionada](https://github.com/escossio/attention-router/tree/cc1f0c357ed7e14f704a5107e5d9e00cbe35bcac/docs) · [Estado do projeto](https://github.com/escossio/attention-router/blob/main/STATUS.md).
