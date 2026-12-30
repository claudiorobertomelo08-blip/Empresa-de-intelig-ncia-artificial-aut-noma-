# Security Summary

Resumo em linguagem simples das proteções implementadas e verificadas nesta rodada em todo o sistema (servidor Node/Express, ponte HTTPS Python, núcleo OpenCode/Ollama, camada comercial e console web).

- **Isolamento de ambiente para processos filhos:** Processos iniciados pelo servidor (`gateway_bridge`, `run-worker-once`, `brain.cli`, `commerce.cli` e suítes de testes) passam a receber apenas variáveis essenciais permitidas, evitando que senhas administrativas ou chaves de outros serviços sejam herdadas acidentalmente. A inspeção de conectores comerciais recebe apenas um marcador indicando se a variável existe, nunca o valor real da credencial.
- **Redação automática de segredos em erros e registros:** Qualquer token administrativo, de Worker, OpenCode, Gemini ou afiliados (além de padrões `Bearer`, `Basic` e `sk-`) é substituído por `[REDACTED]` antes de aparecer em logs, mensagens de falha, respostas de API ou episódios Markdown salvos.
- **Validação rigorosa de entradas e URLs:** O servidor retorna erro JSON estruturado (`400`) em vez de páginas HTML/stack traces quando recebe JSON malformado; cabeçalhos `X-Worker-Id` e `task_id` são validados por padrão seguro; requisições com `Transfer-Encoding` são recusadas com `400` no gateway Python; e URLs para OpenCode/Ollama bloqueiam redirecionamentos HTTP, credenciais embutidas, endereços de metadata e hosts não-loopback por padrão.
- **Controles comerciais fechados por padrão (fail-closed):** Publicação externa (`W05`), envio de mensagens (`W06`) e anúncios/gastos (`W07`) retornam `HTTP 403` e não podem ser contornados por parâmetros ou instruções de texto.
- **Sessão administrativa apenas em memória:** O token de sessão da interface web fica exclusivamente na memória da aba do navegador (nunca em `localStorage` ou `sessionStorage`) e não dá acesso a segredos de Worker, OpenCode ou redes de afiliação.
- **Dependências e código limpos:** Auditoria de dependências retornou `0` vulnerabilidades em `261` pacotes verificados. Nenhuma função dinâmica perigosa (`exec`, `eval`, `shell=True`, `subprocess` em adaptadores ou injeção de HTML bruto) foi encontrada nos módulos inspecionados.

## PoC Verification

| Verificação | Como foi validado | Resultado |
|---|---|---|
| Bloqueio de SSRF, redirect, credenciais em URL e modo inválido no cérebro OpenCode | `brain/tests/test_brain_and_memory.py` com servidores HTTP loopback simulando `302`, `401`, JSON inválido e modo `shell_exec` | Passou — `302` bloqueado (`redirect_blocked`), `401` preservado (`unauthorized`), `shell_exec` recusado (`invalid_mode`) e URLs inseguras rejeitadas |
| Redação de tokens em respostas OpenCode e episódios Markdown | Envio de texto contendo `Bearer sk-...` nos testes de `brain/` | Passou — segredo ausente tanto na resposta exibida quanto no arquivo Markdown gravado |
| Bloqueio fail-closed dos gates `W05`, `W06`, `W07` e gate desconhecido | `commerce/tests/test_commerce.py` via função e via `commerce.cli attempt-gate` | Passou — todos recusados com `status_code: 403` e `blocked: true` |
| Isolamento de `kaggle_worker` e `gateway_bridge` | Suítes completas `kaggle_worker/tests`, `gateway_bridge/tests` e `kaggle_worker.homologation` | Passou — `68` testes (`7` skipped por binários ausentes), `27` testes do gateway, `0` falhas e `NO_SECRETS` |
| Checagem de tipos, build e varredura de segredos | `tsc --noEmit`, `vite build`, `bash -n`, `grep` de padrões de segredos | Passou — zero erros de compilação, zero erros de tipo, zero segredos hardcoded |
| Bloqueio de HTTP remoto mesmo com autorização e verificação estrita do modelo | `brain/tests/test_brain_and_memory.py` (`insecure_remote_scheme` e match/mismatch de metadados Ollama/Qwen) | Passou — HTTP remoto bloqueado (`insecure_remote_scheme`), HTTPS remoto autorizado aceito e modelo só é marcado verificado quando a resposta confirma `ollama` + Qwen esperado |
| Allowlist fixa de comandos e fail-closed em gates no servidor | Auditoria de `runModuleCliJson`, `asPlainObject`, `safeHttpErrorStatus` e `/api/commerce/gates/:gateId/attempt` em `server.ts` | Passou — comandos fixos fora do controle do usuário, `shell: false`, payloads somente por `stdin` e gate sempre retorna `HTTP 403` |
