# 06. Limitações conhecidas, incompatibilidades e critérios de aceite

## Limitações conhecidas e pendências abertas

1. **Acesso ao Notion indisponível:** a página `https://app.notion.com/p/442e4cae41fb81bd8e5cd919f77536d5` não pôde ser lida diretamente; as correções desta rodada refletem exatamente os contratos informados pelo fundador (Teste 18: 6 rotas oficiais, contrato de retomada de 6 campos, allowlist de 7 ações e política Python 3.11/3.12).
2. **`requirements.lock` não gerado:** ambiente sem `pip3` e sem autorização de acesso ao PyPI. Nenhum hash foi inventado. A compatibilidade entre `gui-agents==0.3.2` e `playwright==1.66.1` precisa ser verificada durante o `pip-compile` em ambiente Linux com Python 3.11 (preferencial) ou 3.12.
3. **`UI-TARS-1.5-7B` na GPU Kaggle ainda não comprovado:** VRAM, quantização, latência e estabilidade em sessão episódica permanecem pendentes de teste dedicado.
4. **Assinatura exata do SDK `gui-agents==0.3.2` pendente de confirmação real:** `AgentS3SessionAdapter` implementa o ciclo tipado completo (`initialize` → `request_next_decision` → `AllowlistExecutor` → `record_execution_feedback`), mas a validação da assinatura exata de `AgentS3.predict` e do grounding agent instalado depende da instalação real do pacote no Kaggle (`sdk_signature_verified=False`).
5. **Execução exatamente uma vez não garantida em browser:** falhas/timeouts após despacho de ações mutáveis são classificados como `needs_reconciliation`.
6. **Testes reais de ambiente não executados:** Xvfb 1920×1080, captura PyAutoGUI, Chromium headed no mesmo `DISPLAY` e smoke em página pública permanecem `skipped`.

## Incompatibilidades concretas sinalizadas (sem reabrir decisões consolidadas)

- **`playwright==1.66.1`:** confirmar se essa versão exata existe no PyPI para Python 3.11/3.12 e se não conflita com `gui-agents==0.3.2`.
- **Política Python:** Python 3.10 e >=3.13 são bloqueados no preflight (`gui-agents==0.3.2` exige `<3.13`).
- **`PyAutoGUI` / `scrot` / `python3-tk` no Xvfb:** validar captura na imagem Kaggle atual.
- **Bootstrap do notebook vs. pacote `src/kaggle_worker/`:** apenas o notebook usa `subprocess.run` para scripts fixos de instalação; todos os módulos em `src/kaggle_worker/` não importam `subprocess`, `exec`, `eval` ou `pickle`.

## Critérios de aceite (para etapas futuras autorizadas)

- [ ] `requirements.lock` gerado em Python 3.11 ou 3.12 com hashes SHA-256 e validado em `scripts/verify_lock.sh` + dry-run `pip`.
- [ ] Preflight aprovado na sessão Kaggle (`python_accepted=True`, `ready_for_runtime=True`).
- [ ] Xvfb e PyAutoGUI capturam exatamente `1920×1080`.
- [ ] Chromium headed abre no mesmo `DISPLAY` do Xvfb com contexto efêmero.
- [ ] `gui-agents==0.3.2` importa sem `--enable_local_env` e assinatura de `predict` é confirmada.
- [ ] As 6 rotas `POST /v1/worker/{claim,heartbeat,checkpoint,complete,fail,release}` respondem preservando os 6 campos de contrato.
- [ ] Leases antigas são rejeitadas e efeitos externos incertos são registrados como `needs_reconciliation`.
- [ ] Allowlist aprova somente as 7 ações autorizadas e rejeita `right_click`, `move_to`, `drag_and_drop`, `hotkey`, `navigate` e código arbitrário.
- [ ] Login, MFA, CAPTCHA e sessão expirada param imediatamente como `blocked_authorization`.
- [ ] Smoke test controlado em `https://example.com` concluído com manifesto SHA-256.
- [ ] Checkpoint salvo atomicamente e retomado em nova sessão sem reutilizar estado vivo anterior.
