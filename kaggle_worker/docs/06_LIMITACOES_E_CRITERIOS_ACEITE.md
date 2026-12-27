# 06. Limitações conhecidas, incompatibilidades e critérios de aceite

## Limitações conhecidas e pendências abertas

1. **Acesso ao Notion indisponível:** a página `https://app.notion.com/p/442e4cae41fb81bd8e5cd919f77536d5` não pôde ser lida neste ambiente isolado. Qualquer especificação adicional dos Testes 17–20 (rotas exatas do gateway, campos JSON, nomes definitivos de secrets, modelo principal escolhido e timeouts exatos) precisa ser confirmada pelo fundador.
2. **`requirements.lock` não gerado:** ambiente sem `pip3` e sem autorização de acesso ao PyPI. Nenhum hash foi inventado. A compatibilidade entre `gui-agents==0.3.2` e `playwright==1.66.1` precisa ser verificada durante o `pip-compile` em ambiente Linux compatível com o Kaggle.
3. **`UI-TARS-1.5-7B` na GPU Kaggle ainda não comprovado:** VRAM, quantização, latência e estabilidade em sessão episódica permanecem pendentes de teste dedicado.
4. **Integração real do `Agent S3` com o executor:** o `agent_s3_adapter.py` valida versão, imports e flags de segurança (`enable_local_env=False`), mas o parser de saída específico do formato retornado por `gui-agents==0.3.2` só deve ser fechado após inspecionar a assinatura real do pacote instalado em ambiente compatível.
5. **Testes reais de ambiente não executados:** Xvfb 1920×1080, captura PyAutoGUI, Chromium headed no mesmo `DISPLAY` e smoke em página pública estão implementados em `tests/`, mas não foram executados nesta preparação.

## Incompatibilidades concretas sinalizadas (sem reabrir decisões consolidadas)

- **`playwright==1.66.1`:** confirmar se essa versão exata existe no PyPI para o Python da imagem Kaggle e se suas dependências não conflitam com `gui-agents==0.3.2`.
- **`PyAutoGUI` / `scrot` / `python3-tk` no Xvfb:** o Kaggle roda sem desktop gráfico; a instalação declarativa em `scripts/install_system_deps.sh` inclui esses pacotes, mas a captura precisa ser validada na imagem atual do Kaggle.
- **Pacotes do notebook vs. pacote `src/kaggle_worker/`:** `notebooks/kaggle_worker_base.ipynb` usa `subprocess.run` apenas para acionar scripts fixos de bootstrap (`install_system_deps.sh`, `verify_lock.sh`, `pip` e `playwright install`), nunca para saídas do modelo. Já todos os módulos de runtime em `src/kaggle_worker/` não importam `subprocess`, `exec`, `eval` ou `pickle`.

## Critérios de aceite (para etapas futuras autorizadas)

- [ ] Fundador confirma detalhes pendentes dos Testes 17–20 (Notion).
- [ ] `requirements.lock` gerado com hashes SHA-256 e validado em `scripts/verify_lock.sh` + dry-run `pip`.
- [ ] Preflight aprovado na sessão Kaggle (`ready_for_runtime=True`).
- [ ] Xvfb e PyAutoGUI capturam exatamente `1920×1080`.
- [ ] Chromium headed abre no mesmo `DISPLAY` do Xvfb com contexto efêmero.
- [ ] `gui-agents==0.3.2` importa sem `--enable_local_env`.
- [ ] Modelo principal e grounding respondem ou interrompem com `dependency_unavailable`.
- [ ] Allowlist aprova ações válidas e rejeita código arbitrário/hosts privados/domínios fora da lista.
- [ ] Login, MFA, CAPTCHA e sessão expirada param imediatamente como `blocked_authorization`.
- [ ] Smoke test controlado em `https://example.com` concluído com screenshot redigido e manifesto SHA-256.
- [ ] Checkpoint salvo atomicamente e retomado corretamente em nova sessão via gateway HTTPS.
