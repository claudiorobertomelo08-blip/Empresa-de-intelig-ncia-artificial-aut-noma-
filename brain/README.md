# Cérebro Operacional — OpenCode + Ollama (Qwen3-1.7B)

Arquitetura oficial da **Empresa Digital Autônoma**:

- **OpenCode**: único cérebro central e coordenador (`opencode.json`).
- **Ollama + Qwen3-1.7B**: modelo local inicial (`brain/ollama/Modelfile.qwen3-1.7b-32k`, `num_ctx 32768`).
- **Memória episódica provisória**: Markdown local compatível com MemSearch (`brain/memory.py`).
- **MemSearch vetorial / Graphiti**: apenas contratos preparados; **não instalados nem operacionais** neste repositório.
- **Segurança**: HTTP permitido somente em loopback (`127.0.0.1` / `localhost` / `::1`). Conexões remotas exigem **HTTPS**, mesmo com `OPENCODE_ALLOW_REMOTE=1` ou `OLLAMA_ALLOW_REMOTE=1`.

## Requisitos mínimos de hardware

| Perfil | RAM / VRAM | Disco livre | Status / Observação |
|---|---:|---:|---|
| Experimental 8K | 3,5–8 GB | >= 4 GB | **NÃO PRONTO**: `opencode.json` seleciona globalmente `ollama/qwen3-1.7b-32k`; baixar apenas `qwen3:1.7b` não altera essa seleção e não há perfil 8K separado autorizado/comprovado. |
| Recomendado (`num_ctx 32768`) | **>= 8 GB RAM** | >= 4 GB (ideal >= 6 GB) | **RECOMENDADO PARA PREPARAÇÃO (NÃO COMPROVADO)**: compatível com `opencode.json`, mas o `num_ctx` real do Ollama e a conexão ponta a ponta só são comprovados na futura H3 autorizada. |

GPU NVIDIA é opcional para `Qwen3-1.7B`; em CPU moderna o modelo responde com latência maior.

## 1. Diagnóstico somente leitura (não altera a máquina)

Esses scripts **não instalam programas, não baixam modelos, não iniciam serviços e não modificam configurações**.

### Linux / macOS

```bash
# Somente pré-requisitos e saúde dos serviços
bash brain/scripts/check_brain_runtime.sh

# Salvar evidencia sanitizada em .runtime/h3_evidence/ (sem enviar conversa)
bash brain/scripts/check_brain_runtime.sh --save-evidence

# Incluir 1 mensagem real e segura ao OpenCode (somente apos iniciar os servicos e autorizar H3)
bash brain/scripts/check_brain_runtime.sh --live-chat --save-evidence
```

### Windows (PowerShell)

```powershell
# Somente pré-requisitos e saúde dos serviços
powershell -ExecutionPolicy Bypass -File brain\scripts\check_brain_runtime.ps1

# Salvar evidencia sanitizada em .runtime\h3_evidence\ (sem enviar conversa)
powershell -ExecutionPolicy Bypass -File brain\scripts\check_brain_runtime.ps1 -SaveEvidence

# Incluir 1 mensagem real e segura ao OpenCode (somente após iniciar os serviços e autorizar H3)
powershell -ExecutionPolicy Bypass -File brain\scripts\check_brain_runtime.ps1 -LiveChat -SaveEvidence
```

### Assistente guiado multiplataforma (Windows, Linux e macOS — nunca executa H3)

```bash
# Diagnostico guiado com perfil de RAM e passos oficiais para cada pendencia
python3 brain/scripts/prepare_local_brain.py

# Modo interativo para repetir a verificacao apos instalar/iniciar componentes
python3 brain/scripts/prepare_local_brain.py --interactive
```

*(No Windows, troque `python3` por `python` se necessário.)*

Código de saída `0` indica conversa real verificada ponta a ponta confirmando `ollama` + modelo Qwen esperado **e** zero ferramentas acionadas. Código `10` indica serviço offline, modelo ausente, ferramenta acionada ou modelo não verificado. Use `--help` no script Linux para ver o resumo de uso.

## 2. Preparação manual na máquina do fundador (quando autorizado)

Estes comandos **não são executados automaticamente** pelo repositório:

### Linux / macOS

```bash
# 1) Inspecionar sem alterar nada (padrão seguro: DRY_RUN=1)
DRY_RUN=1 bash brain/scripts/setup_local_brain.sh

# 2) Em terminal 1, iniciar Ollama local (após instalação manual oficial)
ollama serve

# 3) Em terminal 2, baixar o modelo base e criar a variante 32k
ollama pull qwen3:1.7b
ollama create qwen3-1.7b-32k -f brain/ollama/Modelfile.qwen3-1.7b-32k

# 4) Em terminal 3, iniciar OpenCode server somente em loopback
opencode serve --hostname 127.0.0.1 --port 4096

# 5) Validar ponta a ponta
bash brain/scripts/check_brain_runtime.sh --live-chat
```

### Windows (PowerShell 5.1 e PowerShell 7 — sem `&&`)

```powershell
# 1) Primeiro verifique se o Ollama já está ativo em 127.0.0.1:11434
#    (no Windows, o instalador oficial costuma abrir o app na bandeja do sistema).
#    Se estiver fechado, abra 'Ollama' pelo Menu Iniciar.
#    Use 'ollama serve' apenas se a porta 11434 continuar sem responder.

# 2) Em outro PowerShell (somente em máquinas com >= 8 GB de RAM), execute um comando por vez:
ollama pull qwen3:1.7b
if ($LASTEXITCODE -ne 0) { throw "Falha ao baixar qwen3:1.7b" }

ollama create qwen3-1.7b-32k -f brain\ollama\Modelfile.qwen3-1.7b-32k
if ($LASTEXITCODE -ne 0) { throw "Falha ao criar qwen3-1.7b-32k" }

# 3) Em outro PowerShell, iniciar OpenCode server somente em loopback
opencode serve --hostname 127.0.0.1 --port 4096

# 4) Validar ponta a ponta (somente após autorização expressa de H3)
powershell -ExecutionPolicy Bypass -File brain\scripts\check_brain_runtime.ps1 -LiveChat -SaveEvidence
```

## 3. Semântica honesta dos estados na interface

- **Serviços indisponíveis**: nem Ollama nem OpenCode responderam.
- **OpenCode disponível**: somente o OpenCode respondeu (Ollama offline ou modelo ausente).
- **Ollama disponível**: somente o Ollama respondeu (OpenCode offline).
- **Qwen confirmado**: Ollama e OpenCode responderam e o modelo Qwen existe no Ollama, mas a conversa ponta a ponta ainda **não** foi comprovada.
- **Modelo não verificado**: o OpenCode respondeu de verdade, mas os metadados não confirmam `ollama` + Qwen esperado (ou reportam outro provedor/modelo).
- **Conversa real concluída**: o OpenCode respondeu de verdade confirmando provedor `ollama` e modelo Qwen esperado.
- **Falha de comunicação**: erro de rede, timeout, erro TLS, `401/403`, redirecionamento bloqueado, HTTP remoto recusado ou resposta inválida.

## 4. Os 5 estados oficiais de prontidão por componente

O diagnóstico (`check_brain_runtime.sh` / `check_brain_runtime.ps1` / `POST /api/brain/diagnose`) classifica cada um dos 10 requisitos do runtime estritamente em:

- **`PRONTO`**: verificado diretamente neste ambiente.
- **`AUSENTE`**: binário, arquivo ou modelo obrigatório não encontrado.
- **`INDISPONÍVEL`**: serviço local ou endpoint não respondeu neste momento.
- **`CONFIGURAÇÃO INVÁLIDA`**: erro de URL/porta/HTTPS, falha TLS/autenticação, `opencode.json` inválido, hardware abaixo do mínimo ou modelo divergente.
- **`NÃO COMPROVADO`**: contrato ou arquivos presentes, porém sem prova real ponta a ponta (por exemplo, `OpenCode → Ollama`, Gateway HTTPS ou memória integrada).

## 5. Desativar memória provisória e encerrar serviços com segurança

- A memória episódica Markdown já é **separada do chat** (manual). Para bloquear também gravações manuais via CLI/API, defina `EDA_MEMORY_DISABLED=1` no ambiente privado.
- Para encerrar os serviços locais após a verificação, pressione `Ctrl+C` no terminal do `opencode serve` e no terminal do `ollama serve`. Nenhum endpoint público ou serviço pago é aberto.
