# Roteador de Inteligências — desenho para acoplamento

**Status:** proposta de desenho, aguardando decisão do fundador. Nada aqui está implementado ainda.
**Data:** 2026-12-30 · **Origem:** conversa do fundador (Claudio) com o Mestre; vistoria somente leitura do repositório na mesma data.
**Para quem:** a desenvolvedora do projeto (Google AI Studio) acoplar sobre o que já existe, sem refazer o resto.

## 1. O que é e onde entra

Hoje o robô conhece **um único cérebro**: Qwen3 1.7B via Ollama local, declarado no `opencode.json` (modelo padrão `ollama/qwen3-1.7b-32k`, provedor em `127.0.0.1:11434`, permissões `edit: ask`, `bash: deny`, `webfetch: ask`). A ponte `brain/opencode_bridge.py` já fala com OpenCode e Ollama com verificação estrita de provedor/modelo, e o `gateway_bridge/` já leva tarefas do OpenCode ao trabalhador e traz o resultado, com travas.

O **roteador de inteligências** é o porteiro que entra **entre a missão e os cérebros**: ele recebe a missão, olha o tipo dela e decide qual inteligência chama — o Qwen de casa ou um especialista externo pela ponte. Ele não executa nada sozinho; quem executa continua sendo o OpenCode, com os agentes e as permissões dele. A inteligência externa só recebe o texto da missão e devolve a resposta; ela não usa os agentes dela, não acessa a máquina e não aprova nada.

Posição na arquitetura existente:

```
Fundador → OpenCode (corpo, agentes, permissões)
              │
              ▼
        ROTEADOR (novo) ── escolhe o cérebro pela tabelinha
              │
     ┌────────┼─────────────────┐
     ▼        ▼                 ▼
 Qwen local  Especialista     Ponte web
 (Ollama,    externo via      (inteligência
  de casa)   API oficial      sem API, §5)
              │
              ▼
        gateway_bridge (já existe) → trabalhador / Kaggle (braço)
```

Regras de acoplamento:

- O roteador fica **antes** da chamada ao cérebro e **depois** da governança do OpenCode. Nenhuma inteligência externa recebe permissão nova por causa dele.
- A ponte existente (`gateway_bridge/`) não muda de papel: continua levando tarefa e trazendo resultado. O roteador é um segmento novo, não uma substituição.
- Peça pronta sugerida para a ponte com APIs: **LiteLLM** (gateway aberto que fala com vários provedores e controla gasto por chave). Se outra peça for escolhida, justificar e manter as mesmas regras deste documento.
- Começar simples: tabelinha de regras aprovada pelo fundador (§2). Só depois, com o registro das missões (§7), o roteador pode sugerir escolhas melhores. Regra visível primeiro; esperteza depois.

## 2. Tabelinha inicial de escolha por tipo de missão

Ponto de partida, não verdade final. A verdade final vem da missão de prova (§7).

| Tipo de missão | Primeira escolha | Reserva |
|---|---|---|
| Código e construção | GLM (Z.ai) | Kimi |
| Pesquisa longa e documento gigante | Kimi | Qwen (nuvem) |
| Raciocínio do dia a dia | DeepSeek | Qwen local |
| Imagem, vídeo e documento misturado | Qwen (nuvem) | Kimi |
| Privado, rotina e dado de casa | **Qwen local (nunca sai)** | — sem reserva externa |
| Auditoria e segunda opinião | Inteligência **diferente** da que produziu | Outra diferente |

Regras da tabela:

- **Quem monta não audita o próprio trabalho.** Auditoria sempre chama inteligência diferente da que produziu o material.
- Se a primeira escolha falhar, estiver fora do ar ou estourar o limite de gasto, o roteador chama a reserva **e registra a troca** (§4).
- Missão privada não tem reserva externa: se o Qwen local não der conta, a missão para e avisa o fundador. Não sai de casa por conta própria.

## 3. Cada inteligência com login, chave e limites próprios

Dentro da caixinha do roteador, cada inteligência mantém o que é dela, sem misturar:

- **Login/chave/token próprios** por inteligência. Uma não usa a chave da outra.
- **Limites próprios** de gasto e de uso (por missão, por dia e por mês), definidos pelo fundador. Estourou o limite, o roteador para de chamar aquela inteligência e avisa; não gasta além sem autorização.
- **Segredos fora do Git, sempre:** chaves entram por variável de ambiente ou cofre, nunca em arquivo versionado, nunca no chat, nunca em captura de tela. O `.env.example` só lista nomes vazios, como já é a disciplina do repositório.
- O roteador só decide para quem mandar a missão; ele não guarda senha de ninguém além do necessário para chamar a API, e nunca expõe chave em log (manter a redação automática de segredos que já existe).

## 4. Governança da escolha

- **Dado privado nunca sai de casa.** Dado de cliente, senha, documento sensível e rotina interna ficam só no Qwen local. Para fora só vai dado público, código sem segredo e missão que o fundador liberou.
- **Motor fixo por tarefa.** A inteligência é escolhida no começo da missão e fica fixa até o fim. Se falhar no meio, a missão recomeça do ponto salvo, em **nova tentativa registrada**, com a troca anotada no log: quem era, quem entrou, por quê.
- **Registro de cada escolha:** missão, tipo, inteligência chamada, resultado (acertou/errou), custo e tempo. Esse registro alimenta a tabelinha (§7) e é a prova de que o roteador escolheu bem.
- **Aprovação humana continua onde já está:** editar pede permissão, comando de terminal é negado, publicar/enviar/gastar/apagar para e pergunta. O roteador não afrouxa nenhuma trava existente.
- **Sem autoaprovação:** o roteador não aprova a própria escolha nem a própria mudança. Merge continua decisão exclusiva do fundador.

## 5. Ponte web: inteligências sem API

Depois do roteador, um segundo segmento: a **ponte web**. Ela conecta também inteligências que **não têm API**, abrindo a página oficial do serviço no navegador, com o login do fundador, do mesmo jeito que ele usa hoje: abre o Qwen no chat, fecha, abre o Muse, fecha, abre o Google AI Studio. A ponte digita a missão, espera a resposta e traz o resultado — são as "mãos" do robô (navegar, digitar, esperar, analisar).

Limites honestos, escritos para não enganar ninguém:

- **Termos de uso de cada serviço mandam.** Se o serviço proíbe automação da conta, a ponte não usa aquele serviço daquele jeito. Conta do fundador não se arrisca por atalho.
- **Nunca contornar proteção:** nada de furar captcha, limite de uso, bloqueio ou tela de verificação. Se aparecer captcha ou pedido de login, a ponte **para e chama o fundador** para resolver na mão.
- **Login é do fundador, manual.** A ponte usa a sessão que ele abriu; ela não guarda senha nem faz login sozinha.
- **Tela é frágil:** página muda de layout e a ponte quebra. Por isso ponte web é caminho de teste e de exceção, não o caminho principal.
- **API oficial é sempre a preferida** quando existe: é estável, tem limite claro e não arrisca a conta. Ponte web entra só onde não há API ou onde o plano gratuito do chat é o que está sendo testado.
- Uso inicial: **teste e protótipo** (§6), com missões descartáveis e sem dado privado.

## 6. Fase protótipo: computador emprestado primeiro, VPS depois

Decisão do fundador: **não gastar com VPS nem computador em casa enquanto é protótipo.** Primeiro provar no computador emprestado (notebook do Kaggle e afins); passou nas expectativas mínimas, aí sim a casa definitiva é um VPS ou máquina própria ligada.

Na fase protótipo:

- Testar **raciocínio, operação e entrega** com as inteligências **gratuitas** do roteador (chat gratuito, plano gratuito, Qwen local pequeno). Gastar só depois da prova.
- **Nenhum segredo importante no computador emprestado.** Lá dentro só dado descartável e missão de teste.
- **Resultado sai de lá e fica guardado no repositório.** Sessão emprestada desliga e o que ficou só lá dentro some; o que vale é o registro versionado.
- O Kaggle continua sendo **bancada/oficina**, não casa: sessão termina, cota acaba e os termos tratam uso como servidor permanente como abuso. O robô não mora lá; ele vai lá testar e volta.
- **Expectativas mínimas para sair do protótipo:** receber uma missão, localizar/observar/aprender o necessário, escolher com critério (autonomia de escolha conferível no registro), executar e trazer o resultado esperado — mais de uma vez, sem o fundador empurrar. Passou nisso, o VPS entra na conversa; não passou, continua testando de graça.

## 7. Missão de prova: classificar os especialistas

Ninguém ganha o cargo de especialista por fama ou vídeo. Ganha por prova:

1. A mesma missão é dada a duas ou três inteligências candidatas.
2. Compara-se: resultado certo, erro, tempo e custo.
3. Quem ganha vira a primeira escolha daquele tipo de missão na tabelinha (§2); quem perde vira reserva ou sai.
4. Inteligência nova que aparecer entra na prova antes de ganhar qualquer missão real.
5. O registro de acerto/erro/custo de cada missão real (§4) vai corrigindo a tabela com o tempo: o mapa inicial é hipótese, o registro é a verdade.

## 8. Critérios de aceite

O acoplamento está aceito quando, com evidência registrada:

- [ ] Uma missão de cada tipo da tabelinha é roteada para a inteligência certa, e o log mostra a escolha e o motivo.
- [ ] Missão privada roda só no Qwen local, e o teste prova que nada saiu para fora.
- [ ] Estourar o limite de gasto de uma inteligência faz o roteador parar de chamá-la e avisar, sem gastar além.
- [ ] Falha da primeira escolha chama a reserva em nova tentativa registrada, sem misturar motores na mesma tentativa.
- [ ] Auditoria de um material é feita por inteligência diferente da que produziu, provado no log.
- [ ] Nenhuma chave aparece em arquivo versionado, log ou resposta (busca de segredos limpa).
- [ ] Ponte web, se acoplada, para diante de captcha/login e chama o fundador, sem contornar nada.
- [ ] As travas existentes continuam valendo: `edit: ask`, `bash: deny`, `webfetch: ask`, gates fechados por padrão, homologações verdes.

## 9. O que NÃO fazer

- Não colocar chave, token ou senha em arquivo versionado, documento ou chat.
- Não mandar dado privado para inteligência externa, nem "só dessa vez".
- Não trocar de motor no meio da tarefa sem registrar nova tentativa.
- Não contornar captcha, limite, bloqueio ou termo de uso de nenhum serviço.
- Não fazer login sozinho em conta do fundador nem guardar a senha dele.
- Não transformar o Kaggle em casa permanente do robô.
- Não gastar com VPS, plano pago ou API antes de passar nas expectativas mínimas do protótipo — gasto novo pede autorização do fundador.
- Não afrouxar permissão existente para o roteador "funcionar mais fácil".
- Não declarar "ligado e funcionando" sem conversa/missão real verificada e registrada. Montado não é funcionando.
- Não fazer merge desta proposta sem decisão do fundador. Este documento é desenho; implementação é outra autorização.

---

*Documento de desenho produzido a pedido do fundador em 2026-12-30, para a desenvolvedora (Google AI Studio) achar no repositório e acoplar. Base: vistoria somente leitura da `main` (commit `81eef3e`) na mesma data — `gateway_bridge/` existente, cérebro atual Qwen3 1.7B via Ollama local, permissões `ask`/`deny` no `opencode.json`.*
