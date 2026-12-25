# R6: admissão física do notebook (CI03 e CI04)

Escopo: corrigir a recusa `CI_WORKER_BUSY` quando o hospedeiro tem cerca de
4,98 GiB de `MemAvailable`, sem alterar o limite agregado de reservas de
3 GiB nem a concorrência de dois guests. Este candidato sucede #564 e #565;
seu código e a configuração privada devem ser promovidos juntos, depois de
auditoria independente e janela com filas drenadas. Não modifica checks ou
recibos históricos.

## Política e prova prévia

| Controle | Anterior | Candidato |
|---|---:|---:|
| Piso codificado de `MemAvailable` no hospedeiro | 5 GiB | 4 GiB |
| `min_unreserved_memory_kib` privado | 2 GiB | 1 GiB (1048576 KiB) |
| `max_reserved_memory_kib` privado | 3 GiB | 3 GiB (3145728 KiB) |
| Reservas individuais PostgreSQL / Python / Transport | 2 / 1 / 1 GiB | iguais |
| Slots do grupo `notebook` | 2 | 2 |

O teste `test_four_gib_physical_floor_with_full_three_gib_reservation`
simula 4,98 GiB disponíveis e duas reservas concorrentes de 1+2 GiB.
Antes da correção, o comando de admissão exige 5242880 KiB e a regressão
falha. O candidato exige 4194304 KiB e o teste passa. O probe físico
continua serializado com a reserva SQLite, exige também espaço em disco e
mantém identidade de processo, fingerprint de política e exclusão de
worker/tentativa duplicados. Um terceiro slot ou reservas acima de 3 GiB
continuam proibidos.

Nas duas janelas de 60 amostras a cada cinco segundos de 25/12/2026, a
memória disponível física mínima foi 5218588 e 5215392 KiB. O hospedeiro
ficou abaixo de 5 GiB em 53/60 e 50/60 amostras, sem ficar abaixo de
4 GiB. Swap ocupado permaneceu em 932720 KiB, mas houve somente 2 e 4
páginas `pswpin`, zero `pswpout`, e PSI `some/full avg10` máximo 0/0.
Isso indica ausência de paginação ativa relevante nessas janelas; a
ocupação de swap sozinha não prova sobrecarga. CI03/CI04 estavam sem carga
PostgreSQL simultânea. Esta observação justifica uma validação controlada,
não comprova ainda desempenho sob a nova admissão.

## Promoção condicional

1. Conferir decisão independente, SHAs/checks exatos, cadeia #564→#565→este
   candidato, hashes dos artefatos instalados e configuração privada. Se
   qualquer SHA mudou após retarget/merge, exigir certificação de novo SHA.
2. Esperar conclusão natural dos jobs ativos. Drenar os publishers e
   despachos manuais, confirmar `ci_group_admissions` e `ci_main_intents`
   vazios por leitura transacional, verificar checks e locks. Não sinalizar
   testes em andamento. Fazer backup consistente dos SQLite e cópia do
   `host-registry.py` e de `/etc/andy-ci/suites.json`, com modos, donos e
   SHA-256 registrados. Preservar recibos e volumes.
3. Instalar o `host-registry.py` certificado e conferir hash. Em seguida,
   instalar atomicamente o JSON privado revisado, alterando apenas
   `min_unreserved_memory_kib` para 1048576 e confirmando
   `max_reserved_memory_kib=3145728`. O código novo com a configuração
   antiga ainda exige 5 GiB para 3 GiB reservados; a configuração nova
   com o código antigo ainda exige 5 GiB. Não admitir tentativas no
   intervalo entre as duas instalações.
4. Rodar probes de capacidade em leitura, verificar hashes e comportamento
   de 4,98 GiB/1+2 GiB em cópia isolada do registry. Reabrir admissões
   pelo fluxo oficial. Observar CI03 PostgreSQL e CI04 Python/Transport
   simultaneamente, com SHA, suite, check ID, recibo, duração, reservas,
   MemAvailable físico, RSS de cada QEMU, RSS não QEMU, MemAvailable dos
   guests, PSI `some/full` e deltas `pswpin/pswpout` a cada cinco segundos.
   Registrar os picos, comparação de desempenho e resultado terminal de
   ambos. Não usar execução pesada no AGT.
5. Se houver queda sustentada abaixo de 4 GiB, pressão PSI crescente,
   paginação ativa junto de degradação mensurável, falha de worker ou
   recibo incerto, suspender **novas** admissões e investigar. Não remover
   reserva nem encerrar execução ativa apenas por swap já ocupado.

## Reversão

Em janela drenada, restaurar primeiro o JSON anterior (margem 2 GiB) e
depois o código anterior (piso 5 GiB), conferindo hashes e modo. Restaurar
o conjunto coordenado conforme o procedimento de ciclo de vida, se também
houve integração dos publishers. Leases, jobs e checks iniciados após o
backup permanecem no banco vivo; não restaurar SQLite antigo sobre eventos
novos. Se existir admissão ativa ou incerta, manter o estado e reconciliar
antes da troca. A decisão de rollback deve citar telemetria e recibos
concretos, não apenas o volume de swap ocupado.
