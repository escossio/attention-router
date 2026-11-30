# Lote B — certificação do PR #488 (30/11/2026)

**SHA de head nesta certificação:** `32a6ac29e69d2f2d7e856b2f32120c4d133a1ef8`, branch
`fix/maintenance-transition-evidence`. Base main remota:
`fe3d7ea9aaf2f68581745e31d9cca5d82afc216f`. PR #488 draft, sem merge.
Este checkpoint é posterior ao commit e permanece local: não altera o SHA
certificado. O SHA anterior `1d469ef8328976ead77d36f9921ce5ca02a4e0e9`
e seus quatro recibos continuam em `offline-lot-b-certification-20261130.md`.

## Auditoria e publicação

Sete blobs staged auditados antes do commit, todos UTF-8, `git diff --cached
--check` PASS. Varredura integral sem credenciais, conversas reais, contatos,
endereços privados, inventário sensível ou URLs autenticadas. Manifesto
SHA256 dos pares caminho/hash: `a278ae4286745ffdbc793296aa3f3a05e023c832980f8e0b6eba4b7e795c15bb`.
O diff acumulado do PR tem 45 blobs, 700226 bytes, manifesto SHA256
`0e72f627e92987fedb90580783d04d68eaf6e6ccbc09091537bc6d2f2d0ffe1c`.
Um alerta textual foi revisado: referência ao nome da variável
`POSTGRES_PASSWORD` em teste isolado, sem senha persistida.

O push de branch não acionou deploy. O PR aciona CI, CodeQL e o agente de CI;
Pages depende de caminhos de site na main, o publish de contêiner e a OCI
privada exigem despacho manual. Nenhum workflow modificado. Não houve
produção, publicação V2 ou APK.

## Recibos distribuídos manuais do SHA exato

| Suíte | Worker | Resultado | Run e SHA256 do summary |
| --- | --- | --- | --- |
| PostgreSQL | CI03 | PASS 843/843, 92 arquivos, 493 s, uma onda, degraded=false | `20261130T224347-32a6ac29e69d-postgres-distributed` · `3fb9279970d31a3ef6456d2839c8a4248c21b112387b41d2cfd9111c88c3efa0` |
| Python | CI01 | PASS 4196, 64 skips, 843 deselected, 537 s | `20261130T224406-32a6ac29e69d-python-distributed` · `0c1a4c4bd930a2328a183229f7cce3e8101dc34c85b51f34a569dde4c2e40c9b` |
| Docker | CI02 | PASS, 157 s | `20261130T224406-32a6ac29e69d-docker-distributed` · `002555234a93de0b2df22b8b093f98a14f9930fbaacd030a166e2b5da0305627` |
| Transporte | CI02 | PASS, 80 s | `20261130T224709-32a6ac29e69d-transport-distributed` · `e7f94cf1908158217cba6dd49485362dfceb4c1a726bfa370295c91d4e0a3132` |

Os publishers oficiais do GitHub lançaram seus próprios jobs para gerar
identidades de check do PR. Secret-scan, CodeQL, Public CI, distributed
Python, Docker e Transporte passaram. A primeira execução oficial PostgreSQL
falhou em 1/843 por deadlock no teste legado concorrente
`test_potentiometer_18_control_change_concurrent_with_timeout_has_one_result`.
O mesmo teste havia passado na suíte manual completa deste SHA. O arquivo do
teste e o código funcional da concorrência não foram alterados neste commit;
isso não transforma a falha em sucesso. O check oficial terminou
`ACTION_REQUIRED`, com summary SHA256
`9ba25c44e54b02e7168bf4ef09a25a212efa5095a850be1ca998ec0ea913910f`.
Uma nova execução oficial única, justificada pela divergência entre as duas
execuções completas, passou 843/843 nos mesmos 92 arquivos, em 493 s,
`degraded=false`. Run `20261130T230230-32a6ac29e69d-postgres-distributed`,
summary SHA256 `b251f8a9db297b6e6968a4beefc1bf0cff7ef96e49db099ee114397f5e872d38`,
GitHub check run `142251153900` SUCCESS. A falha anterior continua evidência
de intermitência, não foi apagada. O head do PR #488 mostra todos os checks
aplicáveis SUCCESS; `m2-image` SKIPPED conforme sua condição de branch.
CI01/CI02/CI03 terminaram com locks livres. PR permanece draft e main
inalterada. Nenhum merge foi realizado.

## O que foi demonstrado

- PostgreSQL descartável: os 843 testes marcados passaram, incluindo migração,
  ACL e autoridade em casos de integração existentes. A seleção da suíte não
  inclui os módulos `offline_*` novos como ciclo operacional completo.
- Python: regressões e interfaces de preflight, publicador, coordenador e
  runtime passaram em fixtures. O teste novo confere vínculo tentativa/fase e
  recusa de evidência divergente, sem emitir registros GitHub.
- Docker e transporte: build e contratos existentes passaram; não houve
  parada/retomada nativa dos serviços originais, nem RC-001 repetido.
- GitHub: PR no SHA exato, secret-scan, CI e CodeQL. O verificador V2 real
  continua exigindo commit integrado à main, checks do head e do merge e OCI
  correspondente. Nenhum registro V2 foi publicado.

## Bloqueio funcional da retomada

O executor offline já provisiona o tenant/fence e o arquivo de epoch na fase
`authority_apply`. O runtime `canary_enable` requer o marcador
`authority-state.json` em `PROVISIONED`, criado pelo executor cooperativo
`existing_context_authority.execute`. Esse executor recusa tenant já
provisionado e exige hold de manutenção. Não se deve executá-lo novamente,
nem fabricar o marcador a partir de fixture ou hash. Falta um handoff
operacional que reconcilie journal V2, banco 0072, ACL, fence, epoch e
custódia real com o estado exigido pelo runtime. A retomada nativa também
continua NO_GO no Lote A/RC-001. Assim, a certificação de código não prova
API OFF/ON, rollback completo ou a primeira consulta contextual no Android.

## Sequência após eventual merge autorizado

1. Registrar o SHA de merge real e sua árvore, executar os checks oficiais
   sobre esse SHA e construir/verificar a OCI `existing-api` exata por digest.
   Usar checkout dedicado e limpo. Sem checks e artefato do merge, parar.
2. Resolver o NO_GO do Lote A por prova independente permitida em CI
   descartável, sem repetir, fragmentar ou contornar RC-001. Selar imagens,
   perfis, writers, ingressos, volumes, identidade e política de restart.
   Se a prova faltar, manter NO_GO; não usar produção como bancada.
3. Resolver e validar o handoff da autoridade offline ao runtime: recibo V2
   real e journal durável, fence no banco 0072, arquivo de epoch íntegro,
   marcador consistente e hold/custódia aplicáveis. Não repetir `provision`.
   Validar OFF→ON→OFF→rollback em ambiente descartável com dados sintéticos.
4. Só então, sob autorizações específicas, preparar plano privado V2 ligado
   ao SHA integrado, artefato, identidade do banco, escopo do proprietário,
   ACL, pacotes runtime e tentativa nova. Verificar backup e restauração
   independente antes da janela. Nenhum registro `REVIEW_ONLY` autoriza ação.
5. Na janela autorizada: fechar ingressos, drenar filas/claims/leases, parar
   escritores pela ordem contratada, conferir custódia e ausência de efeitos
   incertos; renovar backup e custódia, fixar conexão exclusiva e fechar
   admissão. Persistir a tentativa antes da primeira mutação.
6. Para cada fase `schema_apply`, `roles_apply`, `authority_apply`: derivar a
   referência do contexto observado e recibos anteriores, obter autorização
   específica do proprietário, publicar/verificar os dois registros V2 reais,
   aplicar a transação uma única vez e persistir recibo. Ambiguidade exige
   reconciliação manual, nunca replay automático.
7. Reconciliar schema 0072, ACL legada, papéis restritos, tenant/fence,
   epoch, identidade, sessões, consentimento, histórico e journal; só então
   reabrir admissão e verificar observação do mesmo banco. Retomar serviços
   necessários com os digests selados, preservando filas e leases. MAESTRO
   não é requisito de saúde funcional.
8. Com novas autorizações por operação e hold válido, iniciar API em OFF,
   conferir funções legadas e identidade/sessão/consentimento; conciliar o
   marcador de autoridade offline; ativar ON. Para reverter: desativar
   canary/gateway, desativar autoridade, voltar API ao baseline, mantendo
   schema 0072, ACL, dados, identidades e histórico. Não restaurar backup
   automaticamente em resultado incerto.
9. Após captura autorizada de texto real posterior ao marco temporal,
   consultar no Android existente com identidade do proprietário e autorização
   válidas. APK só com autorização própria, se necessário.

Passos 1–3 são condições de preparação e prova; o despacho da OCI e qualquer
ensaio sujeito a política própria exigem autorização específica. Passos 4–9
também exigem autorizações específicas posteriores. Nenhuma foi inferida
deste PR.
Lote A: NO_GO/RC-001; Lote B: código certificado, operação parcial;
Lote C: bloqueado.

## Integração autorizada na main e handoff local

PR #488 saiu de draft somente após reconfirmar head `32a6ac29e69d2f2d7e856b2f32120c4d133a1ef8`,
ausência de conflitos, checks obrigatórios, proteção da main e workflows sem deploy.
Merge commit `cc1f0c357ed7e14f704a5107e5d9e00cbe35bcac`, árvore
`d2467a7a6bbc2107a422c986f6fc66d9bd8c17a3`, pais `fe3d7ea9aaf2f68581745e31d9cca5d82afc216f`
e `32a6ac29e69d2f2d7e856b2f32120c4d133a1ef8`. A árvore é idêntica à do
head certificado; main remota aponta ao merge. Sem bypass, force push ou
intervenção produtiva. Public CI e CodeQL do merge PASS.

Pré-voos oficiais `--merged-main --preflight` de PostgreSQL e Python PASS.
Recibos do SHA integrado:

| Suíte | Worker | Resultado | Summary SHA256 |
| --- | --- | --- | --- |
| PostgreSQL oficial | CI03 | PASS 843/843, 92 arquivos, 491 s, sem degradação | `260310a2082ac1e3ebc5090b2ed5775082505941244ff26c4e8f33cfc21e7df9` |
| Python oficial | CI01 | PASS 4196, 64 skips, 843 deselected | `75eed9214555ffcacbb1373695c4a1cdca819d31e165b852cdf6fe2148f8a8e2` |
| Docker | CI02 | PASS | `4a7c97bd3b64ea922a297dfb33821de1f03618d5f944bf658221c938046c1d3b` |
| Transporte | CI02 | PASS | `60eb88bfe6e2adc28b0bf176321e73103a1a71ceafdce856cdd55bce9ffdc604` |

OCI `existing-api` do merge: workflow 46537502182, tentativa 2 PASS após
falha da tentativa 1 por HTTP 618 no download do Syft. O build executou
`inspect_image`, gerou SPDX, publicou artifact ID 15433849510 e atestou
manifesto `sha256:06167a0fc2abdc437a68b69bc16712d38e5bc0d5a4e3e8d5d302eb03bf755741`
e archive `sha256:0aabca907f0b09c614f845739d99a45a05256fbfc0f1fa6c79d4a4d343d24acc`.
Não houve push para registry, instalação ou deploy. A falha PostgreSQL por
deadlock no head continua evidência de intermitência não resolvida.

Após o merge, há **diff candidato não certificado no SHA acima**:
`execute_offline_database.py` passa a inspecionar handoff produtivo V2 e a
recusar explicitamente journal CI; `offline_v2_preflight.py` admite a
verificação dos insumos selados com runtime já em OFF; o executor de autoridade
ganhou `authority_adopt_offline`, que revalida os registros V2, journal,
custódia, banco 0072, ACL, papéis, fence, epoch e identidade antes de gravar
um recibo de adoção no marcador existente, sem executar `provision`.
`existing_runtime_release.py` revalida esse recibo sob hold antes de ON.
A conferência do backup usa a hora gravada no início da tentativa para
preservar a validade temporal original do recibo após o fechamento.
Teste dirigido em checkout descartável no CI02: Ruff PASS; 137 testes PASS
em 9,26 s, incluindo recusa do journal de ensaio e regressões de backup;
recompilação e diff-check
locais PASS. Nenhuma adoção foi executada.

**Fronteira efetiva:** o executor offline atual é CI03-only e grava
`production_authorization=false` / `BOUND_GITHUB_V2_CI_REHEARSAL`.
O handoff produtivo exige journal V2 real, `production_authorization=true` e
`BOUND_GITHUB_V2`, além de banco/custódia/hold observados; não existe tal
journal nesta passada. O novo código não converte ensaio em autoridade nem
cria marcador agora. A ativação depende de executor operacional autorizado,
registros V2 específicos e superação legítima do NO_GO do Lote A, sem repetir
RC-001. Lote B: código integrado na main, handoff local implementado e
dirigido, operação ainda parcial; Lote C bloqueado.
