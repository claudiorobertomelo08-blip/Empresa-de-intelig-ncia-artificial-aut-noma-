# Índice de Entregas — Empresa Digital Autônoma

Esta pasta armazena registros técnicos permanentes de cada entrega concluída, em ordem cronológica e com evidências verificáveis. Nenhum arquivo de entrega contém tokens, senhas, Secrets ou valores sensíveis.

## Convenção de nomes

- Cada nova entrega deve usar um **arquivo próprio** com nome descritivo em `kebab-case` (por exemplo: `kaggle-sync-automation.md`).
- **Nunca sobrescreva** relatórios de entregas anteriores: atualizações posteriores de uma mesma frente devem criar um novo arquivo com sufixo de revisão ou data (`YYYY-MM-DD-<tema>.md`).

## Estrutura mínima recomendada

1. Identificação (data, repositório, branch, commit de referência).
2. Diagnóstico / objetivo.
3. Solução implementada e arquivos criados/modificados (com SHA-256).
4. Resultados reais de testes locais/simulados (separados de execuções remotas reais).
5. Limitações concretas e próximo passo objetivo.

## Entregas registradas

| Entrega | Arquivo | Status real |
|---|---|---|
| Automação idempotente da sincronização do notebook Kaggle (`--no-run`, sem inputs manuais) | [`kaggle-sync-automation.md`](./kaggle-sync-automation.md) | Código e testes locais concluídos; push real ao Kaggle **ainda não executado** (aguardando disparo automático no GitHub Actions após sincronização na branch `main`). |
