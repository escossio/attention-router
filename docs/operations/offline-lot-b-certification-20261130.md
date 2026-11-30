# Lote B — certificação distribuída da candidata (30/11/2026)

**Resultado: SHA aprovado nos quatro gates distribuídos; Lote B operacional
PARCIAL.** Branch `fix/maintenance-transition-evidence`, commit
`1d469ef8328976ead77d36f9921ce5ca02a4e0e9`. Main preservada em
`fe3d7ea9aaf2f68581745e31d9cca5d82afc216f`. Este checkpoint e a
entrada correspondente no STATUS.md foram escritos **após** a publicação e
permanecem locais, fora do SHA certificado.

## Publicação e auditoria

- Os 41 arquivos da candidata foram auditados como blobs staged antes do
  commit: todos textuais/UTF-8; 27 ASTs Python válidas; Ruff nos 27 PASS;
  `git diff --cached --check` PASS. Manifesto SHA256 dos pares caminho/hash:
  `0e5c79be7609eca0c2ce837e30b9df6ab32c7271ec40f036bb142688eff6a76b`.
- Varredura integral dos blobs não encontrou chaves ou tokens conhecidos,
  URLs com senha, e-mail, telefone, JID WhatsApp, MAC, IP privado ou caminho
  de home privado. Ocorrências numéricas restantes foram conferidas como IDs
  públicos de evidência ou constante de lock. Nenhum log, binário,
  configuração produtiva ou inventário privado entrou no commit. Caminhos de
  backup e endereços internos históricos foram saneados na árvore candidata;
  os registros anteriores mantêm seus hashes das versões anteriores.
- Workflows que publicam Pages, contêiner ou OCI exigem `main` ou despacho
  manual. O push da branch não alterou a main. Consulta ao GitHub após o push:
  `total_count=0` workflow runs para esta branch. Nenhum PR, merge, deploy,
  registro V2, intervenção produtiva, migração do banco existente ou APK.

## Recibos do SHA exato

| Suíte | Worker | Resultado | Evidência |
| --- | --- | --- | --- |
| PostgreSQL | CI03 | PASS, 843/843 em 92 arquivos, 578 s | Run `20261130T221556-1d469ef83289-postgres-distributed`, summary SHA256 `492b13f407a087cbdc379308a5503d0880f52da07bc7f18a9a0688c7dfa25ac8` |
| Python | CI01 | PASS, 4195 aprovados, 64 skips, 843 deselected, 534 s | Run `20261130T221602-1d469ef83289-python-distributed`, summary SHA256 `a6fdd8f928b0eef23d7e658957836e48052f4a7da643a7d0fcac5c006906d096` |
| Docker | CI02 | PASS, 161 s | Run `20261130T221602-1d469ef83289-docker-distributed`, summary SHA256 `e996806474682d131ecc1baf6ffd0340ee9516e4a350ae3f50f9066bc6ef91b3` |
| Transporte | CI03 | PASS, 92 s | Run `20261130T221602-1d469ef83289-transport-distributed`, summary SHA256 `20de5e383fa1e06faf900455351cb934ae7859a654173549711acca79bd6eaa4` |

PostgreSQL marcou `degraded=true` porque a primeira onda encontrou o CI03
ocupado pelo gate Transporte. A segunda onda executou 843/843 com código 0;
isso é contenção de capacidade, não regressão de teste. Os três workers
responderam por SSH, terminaram READY e liberaram seus locks. A fila
PostgreSQL continua sem pendências; a fila shadow mantém dois registros
RUNNING históricos sem lease, anteriores a esta passada, ainda sujeitos a
auditoria própria.

## Limites materiais

Os 843 testes PostgreSQL são a suíte marcada do projeto. Ela não inclui os
novos módulos `offline_*` nem demonstra uma janela de admissão fechada,
backup/restauração, V2 real e retomada de serviços como sequência integrada.
Os testes Python cobrem regressões e fixtures, mas o novo caminho
`execute_canonical_v2_rehearsal` não recebeu registros GitHub V2 reais nem
foi executado. Não houve prova nativa do Lote A: RC-001 permanece NO_GO e
nenhuma operação recusada foi repetida ou contornada. Lote C permanece
bloqueado. Nenhuma regressão apareceu nas suítes executadas.

Próximo avanço de desenvolvimento: ligar a fonte de IDs da fase ao publicador
V2 existente sob autorização própria do proprietário; completar o coordenador
offline de custódia, retomada da API OFF/ON e reversão preservando 0072,
identidade, ACL, epoch e dados; obter prova integrada permitida em ambiente
descartável. A janela produtiva, a publicação V2 e o APK continuam sujeitos
a autorizações específicas e independentes. A primeira recuperação contextual
real no aplicativo ainda não ocorreu.
