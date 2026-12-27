# 06. Limitações conhecidas, incompatibilidades e critérios de aceite

## Limitações conhecidas e pendências abertas

1. **Acesso ao Notion indisponível:** a página `https://app.notion.com/p/442e4cae41fb81bd8e5cd919f77536d5` não pôde ser lida diretamente; as correções desta rodada refletem exatamente os contratos informados pelo fundador (Teste 18: 6 rotas oficiais, contrato de retomada de 6 campos, allowlist de 7 ações e política Python 3.11/3.12).
2. **`requirements.lock` não gerado:** ambiente sem `pip3` e sem autorização de acesso ao PyPI. Nenhum hash foi inventado. A compatibilidade entre `gui-agents==0.3.2` e `playwright==1.66.1` precisa ser verificada durante o `pip-compile` em ambiente Linux com Python 3.11 (preferencial) ou 3.12.
3. **`UI-TARS-1.5-7B` na GPU Kaggle ainda não comprovado:** VRAM, quantização, latência e estabilidade em sessão episódica permanecem pendentes de teste dedicado.
4. **Integração concreta com `AgentS3` + `OSWorldACI` (`gui-agents==0.3.2`)**: o código-fonte público de `simular-ai/Agent-S` confirmou as classes (`gui_agents.s3.agents.agent_s.AgentS3`, `gui_agents.s3.agents.grounding.OSWorldACI`), os dicionários separados `engine_params` e `engine_params_for_grounding`, `env=None` e o contrato `predict(instruction, observation={"screenshot": <bytes PNG>}) -> (info, [action_str])`. O adaptador agora exige bytes PNG válidos (`IHDR` + `IEND` + limite de bytes, sem fallback para `screenshot_ref`), está ligado à fábrica `build_agent_s3_adapter_from_config` -> `from_installed_sdk` -> `create_agent_s3_sdk_client` no notebook-base e endurece o tradutor AST (sem `exec`/`eval`). A validação com o pacote **efetivamente instalado** ainda depende da sessão Linux/Kaggle.
5. **Distinção entre testes simulados e reais**: os testes unitários em `tests/test_allowlist_executor.py`, `tests/test_checkpoint_resume.py`, `tests/test_config_and_contracts.py` e `tests/test_safety_and_auth.py` usam **objetos simulados (fakes em memória)** para provar contratos, allowlist, PNG obrigatório, AST segura e falhas controladas (`dependency_unavailable`, `screenshot_capture_invalid`, `needs_reconciliation`). Eles **não** comprovam funcionamento real do SDK nem disponibilidade de GPU/endpoints. A validação real sem mocks está preparada em `test_real_agent_s3_sdk_end_to_end_pipeline` (`KW_RUN_REAL_SDK_TEST=1`) e permanece `skipped`/pendente.
6. **Execução exatamente uma vez não garantida em browser:** falhas/timeouts após despacho de ações mutáveis são classificados como `needs_reconciliation`.
7. **Testes reais de ambiente não executados:** Xvfb 1920×1080, captura PyAutoGUI, Chromium headed no mesmo `DISPLAY`, smoke em página pública e ciclo real do Agent S3 permanecem `skipped`.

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
