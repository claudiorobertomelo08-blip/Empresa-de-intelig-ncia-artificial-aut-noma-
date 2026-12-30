"""Base operacional comercial autonoma (afiliacao, scoring, rascunhos, campanhas e tracking).

Principios:
- Zero contas, APIs, cliques ou vendas inventadas.
- Conectores modulares para Awin, Hotmart, Admitad e Lomadee.
- Gates W05 (publicacao), W06 (mensagens) e W07 (gastos/anuncios) fail-closed.
- Persistencia SQLite explicitamente provisoria (nao substitui DBOS + PostgreSQL).
"""
