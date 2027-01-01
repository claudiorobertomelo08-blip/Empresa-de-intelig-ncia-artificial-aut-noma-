# Revisão 27 — Pacote Completo para Instalação e Operação Real no Notebook Kaggle (`notebook47bff6217d`)

## 1. Identificação

- **Data:** `2027-01-01`
- **Repositório oficial:** `claudiorobertomelo08-blip/Empresa-de-intelig-ncia-artificial-aut-noma-`
- **Branch:** `main`
- **Notebook Kaggle alvo (único autorizado):** `claudiorobertomelo/notebook47bff6217d`
- **Base de continuidade:** REV26 (`2027-01-01-rev26-execucao-real-cerebro-kaggle.md`) e aprendizados reais da tentativa REV26.2 no sandbox de 4 GB.
- **Commit / `.git` local:** ausente neste sandbox (nenhum commit/push/merge realizado).

## 2. Diagnóstico real de acesso e ambiente

- **Decisão operacional aplicada:** o sandbox de `4096 MB` do AI Studio foi **apenas limpo e utilizado para desenvolvimento/validação** (não desperdiçamos ciclos tentando rodar Qwen3-1.7B novamente nele após o *timeout* comprovado da REV26.2).
- **Verificação real de acesso ao Kaggle (apenas booleanos, zero valores secretos):**
  - `KAGGLE_API_TOKEN`: `False`
  - `KAGGLE_USERNAME` / `KAGGLE_KEY`: `False` / `False`
  - `~/.kaggle/kaggle.json`: `False`
  - CLI `kaggle`: ausente
  - `.git`: ausente
- **Conclusão honesta sobre execução no Kaggle:** **nenhuma instalação ou bateria foi executada ainda dentro de `claudiorobertomelo/notebook47bff6217d`** porque este ambiente não possui credencial autenticada do Kaggle nem acesso à sessão web do fundador.

### Aprendizados reais da tentativa REV26.2 incorporados agora
Na REV26.2 (antes de o container de 4 GB saturar RAM na primeira inferência), conseguimos baixar e validar de verdade `opencode v2.7.0`, `ollama v0.40.26` e `qwen3:1.7b` (`Q4_K_M`, digest `8f68893c...`), revelando 2 ajustes práticos essenciais já incorporados na REV27:
1. **`PARAMETER num_predict 2048` no Modelfile de fallback (`8K`):** o `qwen3:1.7b` ativa modo de raciocínio (*thinking*) por padrão; com limite baixo (ex.: `256`), o orçamento acaba antes da resposta final.
2. **Controle estrito de memória no `ollama serve`:** adicionados `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_LOADED_MODELS=1` e `OLLAMA_KEEP_ALIVE=15m` para evitar picos de RAM e manter o modelo quente entre turnos no Kaggle.

## 3. O que foi construído e entregue na REV27 (pronto para o Kaggle)

| Arquivo | Função | SHA-256 |
|---|---|---|
| `kaggle_brain/notebooks/eda_kaggle_brain_rev27.ipynb` *(novo)* | Notebook Jupyter oficial `nbformat 4.5` com 6 células em Python puro (validadas por `ast.parse`, zero magics, zero segredos): (1) sync do repositório; (2) restore SHA-256 + auditoria CPU/RAM/GPU; (3) instalação `zstd`+Ollama+OpenCode v2.7.0+Qwen3-1.7B em loopback; (4) bateria de testes reais + `rev26_criteria`; (5) backup SHA-256 + bundle privado `isPrivate: true`; (6) `brain.ask(...)` imediato + processamento da fila privada `inbox.jsonl`. | `d394801710fb031b51fd084c89a39508ac0b597c5fdb9604e7a8b3bee2ca90bb` |
| `kaggle_brain/notebooks/kernel-metadata.rev27.json` *(novo)* | Metadados oficiais Kaggle fixados em `claudiorobertomelo/notebook47bff6217d`, `is_private: true`, `enable_internet: true`, `enable_gpu: true`. | `5ec2c8ce51bc98900182baeb66e26aa723cd572af74fed8c1c4173bcb69ff251` |
| `kaggle_brain/kaggle_remote_driver.py` *(novo)* | Driver remoto oficial sem túneis públicos (`--check`, `--push-and-run [--gpu] [--wait]`, `--pull-evidence`, `--enqueue-mission` validado em `session_state/missions/inbox.jsonl`). | `7f8b879505361d61cecc24c939d7c195248c951b5ad2be51c74aef041a3d2264` |
| `kaggle_brain/kaggle_access.py` | Adicionados `build_kernel_push_payload()`, `push_existing_kernel_notebook()`, `wait_for_existing_kernel()`, `validate_safe_output_filename()` e `download_existing_kernel_output_json()` (`POST /api/v1/kernels/push`, fixado no notebook existente, `isPrivate=True` obrigatório, bloqueio de *path traversal* e redirecionamento). | `b0e691943560c911302454d174379ce03a5627e36bf9f2c7bd73f7acb809d539` |
| `kaggle_brain/bootstrap_kaggle_brain.py` | `PARAMETER num_predict 2048` no Modelfile de fallback + `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_LOADED_MODELS=1` e `OLLAMA_KEEP_ALIVE=15m`. | `51dbf2f1da2ecbe43d81c4b54ec2befcb619a5816e7ed611afde9243901297dd` |
| `kaggle_brain/tests/test_kaggle_brain.py` | Novo teste REV27 validando nbformat/AST das 6 células, metadados privados, contrato `POST /api/v1/kernels/push`, bloqueio de *path traversal*, `num_predict 2048`, honestidade sem credenciais e enfileiramento `inbox.jsonl`. | `4067b0abbf18aec15fb5cae1353ea8b182d465d20450fa43affe195a09d9b018` |
| `kaggle_brain/README.md` | Atualizado com o notebook REV27, metadados e driver remoto privado. | *(atualizado junto com este relatório)* |

### Arquivos protegidos — intactos (SHA-256 conferido)

- `opencode.json`: `ae8ed5ca471d20849d019e69e70ad3fa2908304e18ce0943b0e4ff7bd3d085b9`
- `brain/ollama/Modelfile.qwen3-1.7b-32k`: `5a3355bed7a92b54512c2a4ad4aa11543f6962f35090b1dfae3190650c3fcd81`
- `brain/opencode_bridge.py`: `10fb1fce1ca7ec24d56fd648a030e3849931c4989dcc6015e5b7d66376677d5c`
- `brain/tests/test_brain_and_memory.py`: `04b1fc369492ab9f94c4532183c581be284104393f0ebf4effc8f24ace3a4800`
- `kaggle_worker/config/kaggle_sync_manifest.json`: `9f3c60dcd9c1c51594209cdc6bdd631e6c79d257ac5a181fb29a484605ff2043`
- `kaggle_worker/notebooks/kaggle_worker_live_demo.ipynb`: `e627d364f10746178958b914793a82e46920fb9d94bf2c28ab3181db61e9e4c1`

## 4. Separação honesta: instalado/testado localmente vs. pendente no Kaggle

### Resultados reais de validação local
- **8 suítes Python:** **`234` testes registrados (`226` executados e aprovados, `0` falhas, `8` skips esperados)**:
  - `kaggle_brain`: `13` (`1` skip esperado — binário `opencode` não reinstalado após reset do container em respeito à diretriz REV27 de manter a instalação operacional no Kaggle).
  - `brain/lab`: `6`, `brain`: `37`, `health_monitor`: `13`, `commerce`: `5`, `gateway_bridge`: `27`, `kaggle_worker`: `79` (`7` skips esperados), `scripts/ci`: `54`.
- **`py_compile`:** `rc = 0`.
- **Varredura de segredos em `kaggle_brain/`:** zero credenciais reais (apenas tokens fictícios de teste `sk-fake*` e `sk-superSecret*`).
- **Build & lint (`compile_applet` / `tsc --noEmit`):** executados ao final da entrega.

### Status honesto dos 9 testes reais dentro do Kaggle (`notebook47bff6217d`)

| # | Teste REV27 no Kaggle | Status real |
|---|---|---|
| 1 | Inicialização completa no Kaggle | **NÃO EXECUTADO** |
| 2 | Conversa real com Qwen e resposta | **NÃO EXECUTADO** |
| 3 | Continuidade entre conversas (2 turnos `AZUL-4829`) | **NÃO EXECUTADO** |
| 4 | Memória e recuperação de contexto (`memory_to_chat_check`) | **NÃO EXECUTADO** |
| 5 | Execução de missão controlada (`rev26-controlled-mission-001`) | **NÃO EXECUTADO** |
| 6 | Identificação de falhas e recuperação | **NÃO EXECUTADO** |
| 7 | Persistência após reinicialização real do Kaggle | **NÃO EXECUTADO** *(local SHA-256 aprovado)* |
| 8 | Segurança e proteção de dados | **APROVADO** *(validação local + contrato `POST /api/v1/kernels/push` privado)*; auditoria runtime dentro do Kaggle pendente |
| 9 | Comunicação privada Gemini ↔ Cérebro | **NÃO EXECUTADO** *(no Kaggle; fila privada `inbox.jsonl` e ponte HMAC/Bearer prontas e testadas localmente)* |

## 5. Comunicação segura Gemini ↔ Cérebro (sem portas públicas nem túneis)

Não abrimos portas públicas nem túneis. O caminho seguro pronto e implementado na REV27 é **assíncrono e privado**:
1. A desenvolvedora enfileira missões validadas (sem segredos e sem shell arbitrário) em `session_state/missions/inbox.jsonl` via `kaggle_remote_driver.py --enqueue-mission`.
2. O notebook privado `claudiorobertomelo/notebook47bff6217d` processa `inbox.jsonl` localmente contra `OpenCode v2.7.0` + `Ollama` + `Qwen3-1.7B` (`127.0.0.1`) e grava resultados em `outbox.jsonl` + `kaggle-brain-rev27-001_h1_h9_evidence.json` + backup SHA-256 (`isPrivate: true`).
3. O driver baixa o JSON sanitizado de evidências via API oficial HTTPS do Kaggle (`--pull-evidence`).

## 6. Pendência única de acesso (exclusiva do fundador)

**O que está faltando:** **`KAGGLE_API_TOKEN`** *(ou o par `KAGGLE_USERNAME` + `KAGGLE_KEY`)* no ambiente seguro — **ou** a importação/execução direta do notebook **`kaggle_brain/notebooks/eda_kaggle_brain_rev27.ipynb`** dentro do Kaggle.

- **Para que serve:** autenticar na API oficial do Kaggle para atualizar e executar o notebook existente **`claudiorobertomelo/notebook47bff6217d`** e trazer de volta as evidências sanitizadas.
- **Por que não consigo obter sozinha:** o token pertence exclusivamente à conta Kaggle do fundador e não está presente no AI Studio.
- **Menor intervenção necessária (escolha apenas 1 caminho):**
  - **Opção A (mais rápida pelo celular, zero credenciais no AI Studio):** após enviar o repositório ao GitHub, abra **`claudiorobertomelo/notebook47bff6217d`** no Kaggle, importe **`kaggle_brain/notebooks/eda_kaggle_brain_rev27.ipynb`** (File → Import Notebook), ative **Internet: ON** (e **GPU T4** gratuita se disponível), clique em **Save & Run All** e compartilhe apenas **`kaggle-brain-rev27-001_h1_h9_evidence.json`**.
  - **Opção B (execução remota automática pela API oficial):** configure `KAGGLE_API_TOKEN` (ou `KAGGLE_USERNAME` + `KAGGLE_KEY`) como segredo do ambiente (nunca cole no chat) para rodarmos `python3 kaggle_brain/kaggle_remote_driver.py --push-and-run --gpu --wait` e `--pull-evidence`.

## 7. Melhorias futuras identificadas (sem gasto)

- Avaliar aceleração GPU T4 vs. CPU no primeiro relatório real do Kaggle para decidir se `qwen3-1.7b-32k` roda estável ou se mantemos `qwen3:1.7b` (`8K`, `num_predict 2048`).
- Somente após comprovação da conversa real e recuperação no Kaggle: avançar MemSearch sobre Markdown, contratos MCP somente-leitura e eventual roteador multi-modelo (externos continuam desabilitados e sem gastos).
