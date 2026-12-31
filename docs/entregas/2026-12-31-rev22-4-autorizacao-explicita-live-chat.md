# REV22.4 — Fechamento da Autorização Explícita de Live-Chat

## 1. Identificação

- **Data:** 2026-12-31
- **Repositório:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch:** `main`
- **Baseline obrigatória (REV22.3):** `3e984fd71396cb8cee9005a6366b6c45d49523bb`
- **Ambiente de verificação:** Linux `4.19.0-gvisor` (`x86_64`), Python `3.11.2`, RAM `4096 MB`, disco livre `~515681 MB` (sem `.git`, sem `ollama`, sem `opencode`, sem PowerShell e sem token GitHub para CI remota).

## 2. Problema identificado na auditoria REV22.3

Na REV22.3, `classify_hardware_profile(8192, 20000)` passou a retornar:

- `safe_for_32k = True`
- `live_chat_authorized = False`
- `profile_status = "RECOMENDADO PARA PREPARAÇÃO (NÃO COMPROVADO)"`

Entretanto, `run_brain_diagnostics(include_live_chat=True)` verificava apenas `hw_profile.get("safe_for_32k")`. Assim, uma chamada direta à função em máquinas com `>= 8192 MB` de RAM ainda podia ultrapassar o gate e iniciar healthchecks, criação de sessão OpenCode ou envio de mensagem mesmo sem autorização explícita (`live_chat_authorized`).

## 3. Correção implementada (fail-closed)

Em `brain/opencode_bridge.py`:

1. **Gate duplo com identidade booleana estrita (`run_brain_diagnostics`):**
   - `hw_ready = hw_profile.get("safe_for_32k") is True`
   - `live_authorized = hw_profile.get("live_chat_authorized") is True`
   - Quando `include_live_chat=True` e não forem verdadeiros **ambos** (`hw_ready and live_authorized`), a execução é bloqueada imediatamente **antes** de `build_brain_status()`, `check_health()`, `check_availability()`, `create_session()`, `send_message()` ou qualquer chamada HTTP/externa.
   - As inspeções anteriores ao gate (`inspect_system_prerequisites()`, `inspect_opencode_config()` e `inspect_gateway_readiness()`) são estritamente locais (leitura de arquivos/binários/memória/disco), sem qualquer chamada de rede ou consulta a serviços.
   - Valores ausentes, `False`, `None` ou valores truthy não booleanos (`"true"`, `1`, `[True]`) são tratados como não autorizados (fail-closed).
2. **Códigos de bloqueio explícitos e consistentes:**
   - Quando `hw_ready` não é `True`: `overall_state = "hardware_not_ready"`, `connection_state = "hardware_not_ready"`, `probe.error_code = "hardware_not_ready"`, `probe.verification_status = "hardware_not_ready"`, `probe.attempted = False`, `probe.ok = False`, `end_to_end_verified = False`, `model_verified = False`.
   - Quando `hw_ready is True` e `live_authorized` não é `True`: `overall_state = "live_chat_not_authorized"`, `connection_state = "live_chat_not_authorized"`, `probe.error_code = "live_chat_not_authorized"`, `probe.verification_status = "live_chat_not_authorized"`, `probe.attempted = False`, `probe.ok = False`, `end_to_end_verified = False`, `model_verified = False`.
3. **Prontidão por componente (`build_component_readiness`):**
   - Tratamento explícito para `probe_err == "live_chat_not_authorized"`, mantendo `opencode_to_ollama_link` em `READINESS_UNPROVEN` com mensagem clara de bloqueio antes de qualquer comunicação.
4. **Invariante mantida em todos os perfis (`classify_hardware_profile`):**
   - Todos os 5 ramos de classificação de hardware permanecem com `live_chat_authorized = False` e `safe_for_8k_experimental = False`.
   - Nenhuma autoautorização ou mecanismo para habilitar live-chat foi adicionado.

## 4. Testes e evidências reais

Em `brain/tests/test_brain_and_memory.py`:

- Os 3 testes loopback HTTP pós-gate (`test_rev15_diagnostics_matrix_all_scenarios`, `test_port_validation_tls_error_and_comm_failure_not_masked`, `test_latency_and_sanitized_h3_evidence_writer`) passaram a simular `live_chat_authorized=True` **exclusivamente no escopo de teste**, preservando o bloqueio estrito em produção enquanto continuam exercitando cenários HTTP/TLS/autenticação/latência.
- Nova suíte `TestRev224ExplicitLiveChatAuthorization` (4 novos testes):
  - Confirma `live_chat_authorized is False` em todos os perfis (`None`, `2048`, `3500`, `4096`, `8191`, `8192`, `16384`, `32768 MB` e disco `500 MB`).
  - Com clientes espiões e `build_brain_status` espiado em `8192 MB` e `16384 MB`, comprova `assert_not_called()` para `build_brain_status`, `check_health`, `check_availability`, `create_session` e `send_message`, retorno `overall_state="live_chat_not_authorized"`, `probe.attempted=False`, `probe.ok=False`, `end_to_end_verified=False`, `model_verified=False`, prontidão `READINESS_UNPROVEN` e evidência sanitizada sem segredos.
  - Comprova bloqueio fail-closed para `live_chat_authorized` como `False`, chave ausente, `None`, `"true"`, `1` e `[True]`, além de `safe_for_32k` não booleano (`"true"`, `1`, `None`, `False`) retornando `hardware_not_ready`.
  - Confirma que `include_live_chat=False` continua operando normalmente em `8192 MB` e `16384 MB` sem criar sessão nem enviar mensagens.

### Resultados da regressão local

- `brain/tests`: **37** testes aprovados, **0** falhas (inclui os 4 novos testes REV22.4 e os testes REV22.3 para `None`, `2048`, `3500`, `4096`, `8191` e disco baixo).
- `health_monitor/tests`: **13** testes aprovados, **0** falhas.
- `commerce/tests`: **5** testes aprovados, **0** falhas.
- `gateway_bridge/tests`: **27** testes aprovados, **0** falhas.
- `kaggle_worker/tests`: **79** testes aprovados, **0** falhas, **7** skips esperados.
- `scripts/ci`: **54** testes aprovados, **0** falhas.
- **Total:** **215 testes aprovados, 0 falhas, 7 skips esperados**.

### Verificações complementares locais

- Chamada direta real no sandbox (`4096 MB`): `overall_state=hardware_not_ready`, `attempted=False`, `ok=False`, `error_code=hardware_not_ready`.
- Chamada direta com RAM simulada `16384 MB` (sem autorização): `overall_state=live_chat_not_authorized`, `attempted=False`, `ok=False`, `error_code=live_chat_not_authorized`.
- `brain/scripts/prepare_local_brain.py --json`: `assistant_mode=read_only_preparation`, `live_chat_executed=False`, `live_chat_authorized=False`, `profile_status=NÃO PRONTO`.
- `brain/scripts/check_brain_runtime.sh`: executado em modo leitura sem `--live-chat`, reportando ausência de `ollama`/`opencode` e RAM `4096 MB` abaixo dos `8192 MB` recomendados.
- `brain/scripts/prepare_homologation_h1_h6.py`: `ok=True`, `live_chat_executed=False`, `remote_kaggle_executed=False`, `network_calls_made=False`, `enable_local_env=False`.
- Sintaxe: `python3 -m py_compile` OK e `bash -n` OK.
- Varredura de segredos em `brain/`: apenas chaves sintéticas de teste/fixture (nenhum segredo real).

## 5. Integridade de arquivos (SHA-256)

Arquivos modificados na REV22.4:

- `brain/opencode_bridge.py`: `10fb1fce1ca7ec24d56fd648a030e3849931c4989dcc6015e5b7d66376677d5c`
- `brain/tests/test_brain_and_memory.py`: `04b1fc369492ab9f94c4532183c581be284104393f0ebf4effc8f24ace3a4800`

Arquivos protegidos **intactos** (hash idêntico à REV22.3):

- `opencode.json`: `ae8ed5ca471d20849d019e69e70ad3fa2908304e18ce0943b0e4ff7bd3d085b9`
- `kaggle_worker/config/kaggle_sync_manifest.json`: `9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043`
- `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb`: `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1`

## 6. Limites respeitados e pendências

- Nenhuma execução de `--live-chat`/`-LiveChat`, nenhuma sessão OpenCode real e nenhuma mensagem enviada ao Qwen.
- **H3 NÃO foi executada nem aprovada** e o cérebro **NÃO** é declarado operacional.
- Nenhuma execução remota no Kaggle (`enable_internet: false`, `enable_gpu: false`, `--no-run`).
- Nenhuma instalação de software, início de serviço, ampliação de permissão, commit, push, PR ou merge foi realizado.
- **Limitação externa deste sandbox:** ausência de `.git` e de token GitHub impede sincronização automática e validação de CI remota aqui.
- **Próximo passo objetivo:** sincronizar manualmente estas alterações na branch `main` do GitHub, confirmar o CI remoto verde e submeter à auditoria antes de qualquer futura missão REV23 (homologação H3 sob autorização expressa do fundador).
