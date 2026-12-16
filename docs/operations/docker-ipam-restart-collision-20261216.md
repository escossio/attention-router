# Incidente operacional — colisão IPAM após reinicialização (2026-12-16)

**Escopo:** recuperação pontual do runtime operacional da Andy/Attention Router.
**Resultado:** colisão corrigida; núcleo recuperado. Não é certificação de reboot, release ou entrega de mensagens.

## Evidência e impacto

- Às 16h20 (America/Fortaleza), o host reinicializou. A causa da reinicialização não foi determinada.
- Docker e containerd voltaram ativos. O PostgreSQL do fluxo live permaneceu parado com erro do daemon `Address already in use`; a API e o Worker entraram em tentativas repetidas de inicialização por falha de conexão ao banco.
- A inspeção dos endpoints Docker demonstrou que o PostgreSQL requeria um endereço estático na rede macvlan da zona de banco, porém o Vector havia recebido dinamicamente exatamente esse endereço. A configuração IPAM do Docker não segregava o endereço fixo do conjunto alocável dinamicamente.
- A consulta somente leitura à tabela ARP do roteador MikroTik mostrou o endereço em conflito associado ao MAC do endpoint em uso. Não havia servidor DHCP naquela VLAN. A alocação automática era local ao Docker, não ao MikroTik.
- O snapshot histórico de inspeção do Vector demonstrou seu endereço de operação anterior, distinto do banco; também demonstrou que o Vector não havia declarado explicitamente um endereço fixo. A falha de restauração do endpoint do banco está registrada no journal do daemon. A sequência exata das operações internas do IPAM não foi capturada; a colisão observada e a causa de indisponibilidade do banco foram confirmadas.

A segmentação por VLAN/macvlan preserva um limite de rede, mas não torna o endereçamento estático por si só. Para a zona em questão, as identidades previstas devem ser explícitas. O incidente demonstra a necessidade de validar unicidade, exclusão ou reserva das alocações estáticas e a configuração efetiva antes de considerar a rede restaurada.

## Intervenção autorizada

1. Preservados o endereço estático, o contêiner e o armazenamento existentes do PostgreSQL. Nenhuma recriação, migração ou restauração de banco foi executada.
2. Conferidos o endereço histórico do Vector, o inventário da rede e a tabela ARP. Verificados a imagem local, a configuração efetiva e a ausência de volumes e alterações na camada gravável do Vector.
3. Criado override Compose persistente no host para fixar o Vector no seu endereço histórico. A definição de manutenção anterior foi preservada como evidência. Validação resolvida do Compose confirmou a declaração de endereço estático.
4. Recriado somente o Vector, com a mesma imagem local e parâmetros de execução, sem pull e sem recriar dependências. Inspeção do endpoint confirmou o endereço estático solicitado e atribuído.
5. Iniciado o contêiner de PostgreSQL preexistente. API e Worker foram observados retomando pela política de reinício já configurada.

Não houve alteração no roteador, VLANs, regras de firewall, configuração global do daemon nem reinício geral do Docker.

## Verificação observada após a correção

| Componente | Evidência |
| --- | --- |
| PostgreSQL live | Endpoint estático original, healthcheck saudável; `pg_isready` aceitando conexões; recuperação automática concluída e log `database system is ready to accept connections` |
| Vector | Endereço histórico distinto do banco, solicitado explicitamente em IPAM, healthcheck saudável |
| Worker live | Processo iniciado e healthcheck saudável |
| API live | Inicialização concluída; `GET /health/ready` respondeu HTTP 200 |
| Ingresso interno de entendimento | Healthcheck saudável |
| Ponte de rastreamento | Healthcheck saudável |

A indisponibilidade do Maestro era intencional, conforme esclarecimento do proprietário, e não integra o critério de recuperação deste incidente.

**Limites:** não foi realizado novo reboot controlado, teste ponta a ponta com mensagens reais, auditoria integral de dados, nem certificação de todas as unidades systemd. Algumas reconciliações de runtime/ingresso ainda exibiam falha durante a observação; a correção foi deliberadamente restrita à colisão de endereço. O arquivo Compose histórico de outro checkout não pôde ser validado por ausência do arquivo de ambiente e foi preservado/restaurado sem mudança. O override utilizado pelo contêiner ativo foi aplicado e verificado; qualquer futuro redeploy a partir de uma definição distinta precisa conservar a declaração estática.

## Prevenção e continuidade

- Manter uma fonte declarativa de alocação coerente com o [contrato de posicionamento em rede](../architecture/container-communication-network-placement-v1.md).
- Validar em pré-voo que cada endereço exigido é único, que nenhum endereço fixo é elegível para alocação dinâmica conflitante e que todos os endpoints que exigem identidade estática declaram essa identidade explicitamente.
- Incluir verificação de IPAM efetivo, disponibilidade do PostgreSQL, saúde de API/Worker/Vector e convergência das reconciliações em um futuro teste autorizado de reboot.
- Não inferir recuperação integral da aplicação somente a partir de um processo ativo ou de um HTTP 200 no endpoint de readiness.

Detalhes de IP, MAC, VLAN, caminhos privados, credenciais e inventário de infraestrutura foram omitidos intencionalmente neste registro público.
