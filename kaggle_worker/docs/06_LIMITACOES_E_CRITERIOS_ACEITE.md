# 06. Limitações conhecidas, incompatibilidades e critérios de aceite

## Limitações conhecidas e pendências abertas

1. **Acesso ao Notion indisponível:** a página `https://app.notion.com/p/442e4cae41fb81bd8e5cd919f77536d5` não pôde ser lida diretamente; as correções desta rodada refletem exatamente os contratos informados pelo fundador (Teste 18: 6 rotas oficiais, contrato de retomada de 6 campos, allowlist de 7 ações e política Python 3.11/3.12).
2. **`requirements.lock` não gerado:** ambiente sem `pip3` e sem autorização de acesso ao PyPI. Nenhum hash foi inventado. A compatibilidade entre `gui-agents==0.3.2` e `playwright==1.66.1` precisa ser verificada durante o `pip-compile` em ambiente Linux com Python 3.11 (preferencial) ou 3.12.
3. **`UI-TARS-1.5-7B` na GPU Kaggle ainda não comprovado:** VRAM, quantização, latência e estabilidade em sessão episódica permanecem pendentes de teste dedicado.
4. **Integração concreta com `AgentS3` + `OSWorldACI` (`gui-agents==0.3.2`)**: o código-fonte público de `simular-ai/Agent-S` confirmou as classes (`gui_agents.s3.agents.agent_s.AgentS3`, `gui_agents.s3.agents.grounding.OSWorldACI`), os dicionários separados `engine_params` e `engine_params_for_grounding`, `env=None` e o contrato `predict(instruction, observation={"screenshot": <bytes PNG>}) -> (info, [action_str])`. O adaptador agora exige bytes PNG válidos (`IHDR` + `IEND` + limite de bytes, sem fallback para `screenshot_ref`), está ligado à fábrica `build_agent_s3_adapter_from_config` -> `from_installed_sdk` -> `create_agent_s3_sdk_client` no notebook-base e endurece o tradutor AST (sem `exec`/`eval`). A validação com o pacote **efetivamente instalado** ainda depende da sessão Linux/Kaggle.
5. **Classificação explícita dos níveis e resultados da validação interna (sandbox Linux gVisor `4.19.0`, `Python 3.11.2`):**

   - **Recursos presentes:** Python `3.11.2` (`python_accepted=True`, `python_preferred=True`), `bash`, `apt-get`, `git`, `venv`, 4 CPUs, 4096 MB RAM, ~289 GB livres.
   - **Ausentes no sandbox:** zero pacotes Python de terceiros (`installed_dists: []`), sem `pip`/`pip3`/`ensurepip`/`pip-compile`; sem binários `Xvfb`, `xvfb-run`, `scrot`, `chromium`, `chromium-browser`, `google-chrome`, `xauth`, `xdotool`, `nvidia-smi`, `tesseract`; sem variáveis `KW_*`/`UI_TARS_*`/`AGENT_S3_*`; sem `/dev/nvidia*`.
   - **Correção aplicada nesta rodada:** `scripts/install_system_deps.sh` passou a usar `DRY_RUN="${DRY_RUN:-1}"` (fail-closed), evitando `apt-get update` acidental (`exit 100` / `Permission denied` em `/var/lib/apt/lists/partial`) em execução direta sem privilégio; o notebook-base continua passando `DRY_RUN='0'` explicitamente quando `RUN_SYSTEM_INSTALL=True` e `SAFE_PREP_MODE=False`.

| Categoria | O que foi verificado | Estado atual |
| --- | --- | --- |
| **APROVADO EM AMBIENTE LOCAL** | 40 testes unitários/contrato/AST/segurança (`46` executados em `0.139s`, `40 ok`, `6 skipped`, `0 falhas`), incluindo integração estrutural simulada (`DONE` apenas) e validações de `PlaywrightActionBackend` (`clicks`, teclas, `DISPLAY`, `scroll`, `screenshot`), sintaxe `bash -n` (3 scripts), `install_system_deps.sh` (`DRY_RUN=1` padrão, exit `0`, 7 pacotes ausentes listados), JSON/compile das 12 células Python do notebook | **Aprovado (simulado / estático — não comprova GUI real nem SDK real)** |
| **APROVADO EM AMBIENTE LINUX** | Execução Linux real apenas de stdlib Python `3.11.2`, `bash` e `dpkg -s` em sandbox gVisor `4.19.0`; testes GUI Linux (Xvfb `1920×1080`, PyAutoGUI, Chromium headed no mesmo `DISPLAY`, orquestração `DONE` em browser real) **não** foram aprovados | **Parcial (apenas stdlib/bash; GUI Linux não executada)** |
| **NÃO EXECUTADO** | `test_xvfb_resolution_and_pyautogui_capture`, `test_chromium_headed_shares_same_display`, `test_real_browser_orchestration_without_mutating_actions` (`KW_RUN_INTEGRATION_TESTS=1`); geração real de `requirements.lock` (`generate_lock.sh` → exit `1` sem `pip`; `verify_lock.sh` → exit `1` sem lockfile) | **Pendente (`skipped` / bloqueado por ausência de `pip` e binários GUI)** |
| **DEPENDENTE DO KAGGLE** | `test_agent_s3_imports_and_version`, validação de `platform` (`linux` vs `ubuntu`), compatibilidade `gui-agents==0.3.2` + `playwright==1.66.1`, pacotes APT reais, execução GPU de `UI-TARS-1.5-7B` e sessão episódica real | **Pendente (`kaggle_gpu_validated=false`)** |
| **DEPENDENTE DE AUTORIZAÇÃO OU RECURSO EXTERNO** | `test_real_agent_s3_sdk_end_to_end_pipeline` (`KW_RUN_REAL_SDK_TEST=1`, zero mocks, endpoints separados), `test_navigate_public_example_page` (`KW_RUN_PUBLIC_SMOKE=1`), Kaggle Secrets reais e acesso ao Notion privado | **Pendente / não autorizado / não declarado operacional** |

6. **Execução exatamente uma vez não garantida em browser:** falhas/timeouts após despacho de ações mutáveis são classificados como `needs_reconciliation`.
7. **Testes reais de ambiente não executados:** Xvfb 1920×1080, captura PyAutoGUI, Chromium headed no mesmo `DISPLAY`, orquestração real `DONE`, smoke em página pública e ciclo real do Agent S3 permanecem `skipped`.

## Incompatibilidades concretas sinalizadas (sem reabrir decisões consolidadas)

- **Saída `exec()` upstream do Agent S3:** `OSWorldACI` gera snippets `pyautogui.*` destinados a `exec()`. Por segurança obrigatória, nosso tradutor `ast.parse` aceita somente chamadas literais das ações permitidas (`click`, `doubleClick`, `scroll`, `write`/`typewrite`, `press`, `time.sleep`) e sentinelas exatos (`DONE`, `FAIL`, `WAIT`), rejeitando o resto.
- **String `platform` em `OSWorldACI`/`AgentS3`:** o repositório mostra exemplos com `"linux"` e `"ubuntu"`. Confirmar na primeira execução real no Kaggle se `"linux"` é aceito ou se é necessário ajustar para `"ubuntu"`.
- **Transitivas pesadas de `gui-agents==0.3.2`:** `setup.py` declara `paddlepaddle`, `paddleocr`, `pandas`, `scikit-learn`, `selenium` e `pytesseract` — monitorar disco/RAM e compatibilidade com `playwright==1.66.1` ao gerar `requirements.lock`.
- **Política Python:** Python 3.10 e >=3.13 são bloqueados no preflight (`gui-agents==0.3.2` declara `>=3.9, <3.13`).
- **`PyAutoGUI` / `scrot` / `python3-tk` no Xvfb:** validar captura na imagem Kaggle atual.
- **Bootstrap do notebook vs. pacote `src/kaggle_worker/`:** apenas o notebook usa `subprocess.run` para scripts fixos de instalação; todos os módulos em `src/kaggle_worker/` não importam `subprocess`, `exec`, `eval` ou `pickle`.

## Critérios de aceite (para etapas futuras autorizadas)

- [ ] `requirements.lock` gerado em Python 3.11 ou 3.12 com hashes SHA-256 e validado em `scripts/verify_lock.sh` + dry-run `pip`.
- [ ] Preflight aprovado na sessão Kaggle (`python_accepted=True`, `ready_for_runtime=True`).
- [ ] Xvfb e PyAutoGUI capturam exatamente `1920×1080`.
- [ ] Chromium headed abre no mesmo `DISPLAY` do Xvfb com contexto efêmero.
- [ ] `gui-agents==0.3.2` importa `AgentS3` e `OSWorldACI` com `env=None` e `platform` validado (`linux` vs `ubuntu`).
- [ ] As 6 rotas `POST /v1/worker/{claim,heartbeat,checkpoint,complete,fail,release}` respondem preservando os 6 campos de contrato.
- [ ] Leases antigas são rejeitadas e efeitos externos incertos são registrados como `needs_reconciliation`.
- [ ] Allowlist aprova somente as 7 ações autorizadas e rejeita `right_click`, `move_to`, `drag_and_drop`, `hotkey`, `navigate` e código arbitrário.
- [ ] Login, MFA, CAPTCHA e sessão expirada param imediatamente como `blocked_authorization`.
- [ ] Smoke test controlado em `https://example.com` concluído com manifesto SHA-256.
- [ ] Checkpoint salvo atomicamente e retomado em nova sessão sem reutilizar estado vivo anterior.
