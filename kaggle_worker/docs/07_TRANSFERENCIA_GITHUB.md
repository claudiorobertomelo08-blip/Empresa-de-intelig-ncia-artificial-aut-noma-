# 07. Transferência manual para o GitHub e commit

Como a conexão direta ao GitHub não foi habilitada nesta etapa, siga o procedimento abaixo para transferir o pacote preservando caminhos e nomes:

## Opção A — Baixar o arquivo ZIP pelo portal

1. Na interface do portal, clique em **Baixar pacote ZIP**.
2. Descompacte o arquivo na raiz do seu clone local do repositório oficial:
   ```bash
   unzip kaggle_worker_package.zip -d /caminho/para/seu-repositorio/
   ```
3. Confirme que a pasta `kaggle_worker/` manteve a estrutura exata (`config/`, `docs/`, `notebooks/`, `scripts/`, `src/kaggle_worker/`, `tests/`, `README.md`, `requirements.in`, `requirements.lock.TEMPLATE`).

## Opção B — Revisar e fazer commit manual

```bash
cd /caminho/para/seu-repositorio

# 1. Conferir se não há segredos acidentais
git status
git diff --cached

# 2. Rodar testes unitários e auditoria AST estática localmente (Python 3.11 preferencial ou 3.12)
python3 -m unittest discover -s kaggle_worker/tests -v

# 3. Adicionar apenas os arquivos revisados
git add kaggle_worker/

# 4. Criar branch dedicada (recomendado antes de enviar para main)
git checkout -b chore/kaggle-worker-scaffold
git commit -m "feat(kaggle-worker): add scaffold package for tests 17-20"
```

## O que NÃO fazer ainda

- Não commitar `requirements.lock` falso ou copiado de `requirements.lock.TEMPLATE`.
- Não commitar tokens, chaves de API, cookies ou URLs privadas de Postgres.
- Não marcar o Kaggle Worker como operacional antes de concluir os critérios de aceite de `docs/06_LIMITACOES_E_CRITERIOS_ACEITE.md`.
