# 04. Configuração futura de Kaggle Secrets (nenhum secret criado)

> **Limite respeitado:** nenhum secret, token ou credencial foi criado, solicitado ou gravado neste pacote.

## Nomes previstos em `config/worker.config.json`

Os nomes abaixo são **referências simbólicas provisórias** (confirmar nomenclatura definitiva nos Testes 17–20 do Notion):

| Nome simbólico do Secret | Finalidade futura | Obrigatório? |
| --- | --- | --- |
| `KW_GATEWAY_WORKER_TOKEN` | Token Bearer de autenticação do worker junto ao gateway HTTPS | Sim (em operação real) |
| `KW_MAIN_MODEL_API_KEY` | Chave do endpoint do modelo principal (se exigir auth) | Condicional ao provedor |
| `KW_GROUNDING_API_KEY` | Chave do endpoint de grounding (se hospedado externamente) | Condicional ao provedor |

## Como configurar futuramente no Kaggle

1. Abra o notebook do worker no Kaggle em modo de edição.
2. No menu superior, acesse **Add-ons → Secrets**.
3. Crie cada chave **somente** com o valor necessário (escopo mínimo, rotacionável e sem reutilizar credenciais administrativas).
4. **Nunca** crie secrets com credenciais de Postgres/DBOS, GitHub admin ou contas pessoais de plataformas de afiliados sem revisão formal.
5. No código, use exclusivamente `secrets_loader.build_secret_handle(nome)` — o objeto mascara o valor em `repr()` e `str()`.

## Garantias de não exposição

- `safety.redact_text`, `redact_url` e `redact_mapping` mascaram tokens `Bearer`, JWTs, `cookie`, `token`, `api_key`, `password` e parâmetros sensíveis de query string antes de gravar checkpoints ou enviar payloads ao gateway.
- O arquivo `worker.config.json` nunca armazena valores secretos; guarda apenas os nomes das chaves esperadas.
