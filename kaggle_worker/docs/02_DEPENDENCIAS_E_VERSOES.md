# 02. Dependências e versões

## Pins diretos selecionados (`requirements.in`)

| Pacote | Versão fixada | Papel | Status |
| --- | --- | --- | --- |
| `gui-agents` | `0.3.2` | Pacote do Agent S3 (executor visual subordinado) | Fixado no `requirements.in`; resolução transitiva pendente |
| `playwright` | `1.66.1` | Controle do Chromium headed e snapshots de segurança | Fixado no `requirements.in`; disponibilidade/resolução pendente |
| `PyVirtualDisplay` | `3.0` | Gerenciamento do display virtual Xvfb (1920×1080) | Fixado no `requirements.in`; resolução transitiva pendente |

## Status de `requirements.lock`

O ambiente isolado local dispõe apenas de `Python 3.11.2`, sem `pip3` e sem autorização para acessar o PyPI. No GitHub Actions (execução manual #3 de `validate_kaggle_worker.yml`), o lockfile foi gerado e validado com hashes SHA-256 reais (`f1d608c3da2257a7cf8649e533ca8a4579aa064fe6d4ed087a8a298eeb2dd153`), mas ainda não está versionado na raiz de `kaggle_worker/`.

- **Nenhum hash SHA-256 foi inventado neste ambiente.**
- **Dependências de sistema (`scripts/install_system_deps.sh`):** incluem `xauth` e `gnome-screenshot` (necessários para autenticação X11 e captura real do PyAutoGUI em Xvfb, identificados nas execuções #3 e #5).
- `requirements.lock.TEMPLATE` permanece como referência de pendência para versionamento futuro autorizado.

## Dependências adicionais confirmadas no `setup.py` de `gui-agents==0.3.2`

1. **Transitivas declaradas em `gui-agents==0.3.2` (`python_requires=">=3.9, <3.13"`)**: `numpy`, `backoff`, `pandas`, `openai`, `anthropic`, `fastapi`, `uvicorn`, `paddleocr`, `paddlepaddle`, `together`, `scikit-learn`, `websockets`, `tiktoken`, `selenium`, `pyautogui`, `toml`, `pytesseract`, `google-genai` (além de `pyobjc` no macOS e `pywinauto`/`pywin32` no Windows). Observe que `paddlepaddle`/`paddleocr` são dependências pesadas — conferir tempo de download, disco e compatibilidade com Python 3.11/3.12 durante o `pip-compile`.
2. **Release `playwright==1.66.1`**: confirmado como release oficial (`microsoft/playwright-python`, driver Node `26.15.1`, Chromium `161.0.8219.4`).
3. **Módulos próprios (`src/kaggle_worker/`)**: usam **somente biblioteca padrão do Python** (`ast`, `urllib`, `json`, `hashlib`, `dataclasses`, `pathlib`, `re`, `ssl`, `time`, `ipaddress`).
4. **Ferramenta de build (não vai para o lockfile de runtime)**: `pip-tools` (`pip-compile`).

## Fluxo de geração e manutenção do lockfile

Em um ambiente Linux x86_64 com **Python 3.11 (preferencial)** ou **3.12 (alternativa aceita)** — **Python 3.10 não é aceito** e `gui-agents==0.3.2` exige **Python < 3.13**:

```bash
bash scripts/generate_lock.sh
RUN_PIP_DRY_RUN=1 bash scripts/verify_lock.sh
```

> Ambos os scripts bloqueiam imediatamente versões fora de Python `3.11`/`3.12` (rejeitando `3.10` e `>=3.13`) e falham de forma explícita quando `pip` ou `pip-compile` não estão disponíveis no ambiente.

A instalação no Kaggle deverá sempre usar:

```bash
python3 -m pip install --require-hashes --no-deps -r requirements.lock
```

## Verificação de compatibilidade obrigatória

Antes de aprovar o lockfile, confira no ambiente real:
- Ausência de conflito de versões transitivas entre `gui-agents==0.3.2` (incluindo `paddlepaddle`/`paddleocr`/`selenium`) e `playwright==1.66.1` em Python 3.11/3.12.
- Disponibilidade de wheels manylinux x86_64 para todas as transitivas (evita compilação demorada no Kaggle).
- Compatibilidade do Chromium `161.0.8219.4` baixado por `python3 -m playwright install chromium` com os pacotes APT de `scripts/install_system_deps.sh`.
