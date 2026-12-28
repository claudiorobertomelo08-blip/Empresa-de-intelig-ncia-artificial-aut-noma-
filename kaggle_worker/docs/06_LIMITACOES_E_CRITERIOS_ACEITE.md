# 06. Limitações conhecidas, incompatibilidades e critérios de aceite

## Limitações conhecidas e pendências abertas

1. **Acesso ao Notion indisponível:** a página `https://app.notion.com/p/442e4cae41fb81bd8e5cd919f77536d5` não pôde ser lida diretamente; as correções desta rodada refletem exatamente os contratos informados pelo fundador (Teste 18: 6 rotas oficiais, contrato de retomada de 6 campos, allowlist de 7 ações e política Python 3.11/3.12).
2. **`requirements.lock` fora da raiz do repositório:** o ambiente local não possui `pip3` nem acesso autorizado ao PyPI, então nenhum hash foi inventado localmente. Nas execuções manuais do GitHub Actions (#3–#5), o workflow gerou e validou `requirements.lock` com SHA-256 `f1d608c3da2257a7cf8649e533ca8a4579aa064fe6d4ed087a8a298eeb2dd153`, instalou as dependências com `--require-hashes --no-deps`, instalou o Chromium e importou `gui-agents==0.3.2`. O lockfile ainda não foi versionado em `kaggle_worker/`.
3. **`UI-TARS-1.5-7B` na GPU Kaggle ainda não comprovado:** VRAM, quantização, latência e estabilidade em sessão episódica permanecem pendentes de teste dedicado.
4. **Integração concreta com `AgentS3` + `OSWorldACI` (`gui-agents==0.3.2`)**: o código-fonte público de `simular-ai/Agent-S` confirmou as classes (`gui_agents.s3.agents.agent_s.AgentS3`, `gui_agents.s3.agents.grounding.OSWorldACI`), os dicionários separados `engine_params` e `engine_params_for_grounding`, `env=None` e o contrato `predict(instruction, observation={"screenshot": <bytes PNG>}) -> (info, [action_str])`. O adaptador exige bytes PNG válidos (`IHDR` + `IEND` + limite de bytes, sem fallback para `screenshot_ref`), está ligado à fábrica `build_agent_s3_adapter_from_config` -> `from_installed_sdk` -> `create_agent_s3_sdk_client` no notebook-base e endurece o tradutor AST (sem `exec`/`eval`). A importação do pacote foi validada no GitHub Actions (#3/#5); a execução real ponta a ponta com endpoints HTTPS e GPU permanece pendente.
5. **Classificação explícita dos níveis e resultados reais verificados (até a execução #8, base `1bd25b1861c3a199e37a67d2c47649e5f37bd753` + correção local da sonda):**

   - **Recursos no sandbox local (`Linux` gVisor, `Python 3.11.2`):** stdlib Python `3.11.2` (`python_accepted=True`, `python_preferred=True`), `bash`, `apt-get`, `git`, `venv`; sem pacotes Python de terceiros (`pip`, `PyVirtualDisplay`, `PyAutoGUI`, `playwright`), sem binários GUI (`Xvfb`, `xauth`, `scrot`, `gnome-screenshot`, Chromium), sem GPU e sem `mypy`/`ruff`/`flake8`/`yamllint`/`actionlint`.
   - **Correções já promovidas no GitHub:** `use_xauth=True` em `display.py`, encaminhamento de `XAUTHORITY` em `browser.py`, inclusão de `xauth` e `gnome-screenshot` em `scripts/install_system_deps.sh` e `preflight.py` (`DRY_RUN="${DRY_RUN:-1}"` preservado como padrão).
   - **Diagnóstico e correção da sonda (execução #8):** `GET https://www.kaggle.com/api/v1/kernels/list?group=PROFILE&page=1&pageSize=1` respondeu `HTTP 200` com `[]` (array JSON vazio na raiz, formato REST real do Kaggle para conta sem kernels no perfil). `scripts/ci/kaggle_auth_probe.py` foi atualizado localmente para aceitar `json_array` (`[]` ou lista de kernels válidos) e `kernels_object` (`{"kernels": [...]}` com `nextPageToken` string opcional), mantendo rejeição estrita para `{}`, `nextPageToken` sem `kernels`, itens malformados e envelopes de erro em HTTP 200.

| Categoria | O que foi verificado | Estado atual |
| --- | --- | --- |
| **APROVADO EM AMBIENTE LOCAL** | `kaggle_worker/tests`: **51 testes** executados (`45 ok`, `6 skipped`, `0 falhas`); `scripts/ci`: **25 testes** da sonda executados (`25 ok`, `0 falhas`); `py_compile`, `ast.parse` e `bash -n` (`scripts/*.sh`) | **Aprovado (simulado/estático — não comprova GUI, GPU nem API real após ajuste)** |
| **APROVADO NO GITHUB ACTIONS (Linux x86_64)** | Geração/validação de `requirements.lock` (#3), instalação com hashes, Chromium headed, orquestração real simulada (`DONE`), importação de `gui-agents==0.3.2` (#3/#5), `xauth` funcionando (#5); sonda HTTP 200 retornando `[]` (#8) | **Parcialmente aprovado — aguardando reexecução #9 da sonda ajustada e revalidação de `gnome-screenshot` no runner** |
| **PENDENTE DE REEXECUÇÃO / CONFIRMAÇÃO** | `test_xvfb_resolution_and_pyautogui_capture` com `gnome-screenshot` instalado; reexecução #9 da sonda `kaggle_auth_probe.py` após sincronização oficial | **Pendente** |
| **DEPENDENTE DO KAGGLE / GPU** | Validação de `platform` (`linux` vs `ubuntu`), execução GPU de `UI-TARS-1.5-7B` e sessão episódica real (`kaggle_gpu_validated=false`) | **Pendente** |
| **DEPENDENTE DE AUTORIZAÇÃO OU RECURSO EXTERNO** | `test_real_agent_s3_sdk_end_to_end_pipeline` (`KW_RUN_REAL_SDK_TEST=1`, endpoints HTTPS reais + credenciais), `test_navigate_public_example_page` (`KW_RUN_PUBLIC_SMOKE=1`), gateway HTTPS próprio e acesso ao Notion privado | **Pendente / não autorizado / não declarado operacional** |

6. **Execução exatamente uma vez não garantida em browser:** falhas/timeouts após despacho de ações mutáveis são classificados como `needs_reconciliation`.
7. **Integração real do Agent S3 e gateway:** placeholders permanecem em `config/worker.config.json` (`CONFIGURE_GATEWAY_HTTPS_URL`, `CONFIGURE_MAIN_MODEL_ID`, `CONFIGURE_MAIN_MODEL_HTTPS_ENDPOINT`, `CONFIGURE_GROUNDING_HTTPS_ENDPOINT`); ver planejamento em `docs/08_GATEWAY_HTTPS_E_COMUNICACAO_AGENT_S3.md`.

## Incompatibilidades concretas sinalizadas (sem reabrir decisões consolidadas)

- **Divergência REST vs `kagglesdk` em `GET /api/v1/kernels/list`:** o endpoint REST `www.kaggle.com/api/v1/kernels/list` devolve array JSON na raiz (`[]` quando vazio), enquanto `kagglesdk` modela `ApiListKernelsResponse` (`{"kernels": [...]}`). A sonda passa a distinguir ambos explicitamente sem aceitar `{}` genérico ou envelopes de erro.
- **Saída `exec()` upstream do Agent S3:** `OSWorldACI` gera snippets `pyautogui.*` destinados a `exec()`. Nosso tradutor `ast.parse` aceita somente chamadas literais das ações permitidas e sentinelas exatos (`DONE`, `FAIL`, `WAIT`), rejeitando o resto.
- **String `platform` em `OSWorldACI`/`AgentS3`:** confirmar na primeira execução real se `"linux"` é aceito ou se é necessário ajustar para `"ubuntu"`.
- **Transitivas pesadas de `gui-agents==0.3.2`:** monitorar disco/RAM e tempo de instalação de `paddlepaddle`, `paddleocr`, `pandas`, `scikit-learn`, `selenium` e `pytesseract`.
- **Política Python:** Python 3.10 e >=3.13 são bloqueados no preflight (`gui-agents==0.3.2` declara `>=3.9, <3.13`).
- **Captura PyAutoGUI no Xvfb:** execução #5 identificou necessidade de `gnome-screenshot` (além de `scrot` e `xauth`), já adicionado a `scripts/install_system_deps.sh`.
- **Bootstrap do notebook vs. pacote `src/kaggle_worker/`:** apenas o notebook usa `subprocess.run` para scripts fixos de instalação; todos os módulos em `src/kaggle_worker/` não importam `subprocess`, `exec`, `eval` ou `pickle`.

## Critérios de aceite (para etapas futuras autorizadas)

- [x] `requirements.lock` gerado em Python 3.11 com hashes SHA-256 e validado com `verify_lock.sh` + dry-run `pip` no CI (#3; pendente versionamento opcional).
- [ ] Preflight aprovado na sessão Kaggle (`python_accepted=True`, `ready_for_runtime=True`).
- [ ] Xvfb e PyAutoGUI capturam exatamente `1920×1080` com `xauth` + `gnome-screenshot` (revalidar no runner Linux e no Kaggle).
- [x] Chromium headed abriu no mesmo `DISPLAY` do Xvfb com contexto efêmero no CI (#5; revalidar no Kaggle).
- [x] `gui-agents==0.3.2` importou `AgentS3` e `OSWorldACI` no CI (#3/#5; validação de `platform` e ciclo real pendentes).
- [ ] Sonda somente leitura Kaggle aprovada na execução #9 após sincronização da correção para `[]`.
- [ ] As 6 rotas `POST /v1/worker/{claim,heartbeat,checkpoint,complete,fail,release}` respondem preservando os 6 campos de contrato.
- [ ] Leases antigas são rejeitadas e efeitos externos incertos são registrados como `needs_reconciliation`.
- [ ] Allowlist aprova somente as 7 ações autorizadas e rejeita `right_click`, `move_to`, `drag_and_drop`, `hotkey`, `navigate` e código arbitrário.
- [ ] Login, MFA, CAPTCHA e sessão expirada param imediatamente como `blocked_authorization`.
- [ ] Smoke test controlado em `https://example.com` concluído com manifesto SHA-256.
- [ ] Checkpoint salvo atomicamente e retomado em nova sessão sem reutilizar estado vivo anterior.
