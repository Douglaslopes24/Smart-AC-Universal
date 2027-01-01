# Servidor do Word Hunter

O servidor é um projeto [Supabase](https://supabase.com): PostgreSQL, login, avisos em tempo real e
quatro funções. Tudo está em `supabase/`.

| Pasta | Conteúdo |
|---|---|
| `migrations/` | Banco inteiro em SQL: tabelas, regras, funções e permissões |
| `functions/` | Edge Functions em TypeScript, sem dependências externas |
| `functions/_shared/engine/` | O mesmo gerador de tabuleiros do aplicativo, portado do Kotlin |
| `tests/` | Testes que falam com um Supabase local pela rede, como o aplicativo |
| `ferramentas/` | Gera o dicionário das funções a partir do dicionário do motor |

## Como funciona a segurança

1. **O aplicativo só lê, e só o que é do próprio jogador.** Nenhuma tabela aceita escrita direta.
   Toda mudança passa por uma função que valida o pedido.
2. **O servidor não acredita em totais.** O aplicativo manda os lances (`[ms, "s", linha1, coluna1,
   linha2, coluna2]`), e o banco refaz a partida e calcula pontos, estrelas, XP e moedas.
3. **Recompensa não se repete.** Todo XP e toda moeda passam por `reward_ledger`, que só aceita uma
   linha por jogador, origem e código. Pedidos simultâneos ou reenviados contam uma vez.
4. **A chave de administração fica no servidor.** O aplicativo usa só a chave pública
   (`sb_publishable_…`). A chave secreta é entregue pelo Supabase às Edge Functions e não aparece no
   repositório.
5. **O que é secreto fica no schema `private`**, fora da API: tabuleiros do dia, tabuleiros das
   partidas e nomes proibidos.

As permissões estão reunidas em `20261231000900_acesso.sql`, e `tests/security.test.ts` confere a
lista inteira. Uma tabela ou função nova nasce fechada.

### O que o servidor não consegue impedir

- **Programa que joga sozinho.** Com a grade e a lista de palavras, um programa acha tudo. O
  servidor recusa ritmo impossível (menos de 250 ms entre palavras ou mais de duas por segundo), mas
  não distingue um programa que imite uma pessoa.
- **Partida offline forjada com paciência.** Por isso o XP dessas partidas tem teto de 10.000 por
  dia, e as moedas, de 300.

Para tirar uma conta dos rankings, marque `ranking_hidden` em `profiles` pelo painel do Supabase.

## Regras do jogo online

**Dia, semana e mês** seguem o horário de Brasília. A semana começa na segunda.

**Desafio diário.** O primeiro pedido do dia cria o tabuleiro (9x9, todos os temas) com uma seed
sorteada. Cada jogador tem uma tentativa, sem dicas. O relógio é do servidor e não pausa: se o tempo
informado for menor que o real, vale o real menos 15 segundos. Quem começa perto da meia-noite tem
30 minutos para terminar. Desempate por menor tempo.

**Multiplayer.** Os dois jogadores veem o mesmo tabuleiro e disputam as palavras: cada uma vale para
quem achar primeiro. A partida acaba na última palavra ou no fim do tempo (15 s por palavra; 3 minutos
na rápida). Desempate: pontos, palavras, quem achou a última antes, empate.

- Quem fica 45 segundos sem dar sinal perde por abandono. Antes disso, volta de onde parou.
- Partida rápida vale classificação (Elo, começando em 1000) e recompensa. Sala privada não vale.
- No máximo três partidas por dia contra a mesma pessoa valem classificação.

**Recompensas**

| Origem | XP | Moedas |
|---|---|---|
| Campanha (uma vez por nível) e clássico | pontos ÷ 10 | 1 por estrela |
| Sobrevivência | pontos ÷ 10 | 2 por tabuleiro, até 40 |
| Desafio diário | 20 + pontos ÷ 10 | 20 (ou 5, se não completar) + 5 por dia seguido, até 35 |
| Partida rápida: vitória / empate / derrota | 60 / 40 / 20 | 15 / 10 / 5 |
| Medalha de bronze / prata / ouro | – | 20 / 60 / 200 |

Chegar ao nível L custa 50·L·(L−1) XP no total.

## Como o aplicativo usa

Toda chamada exige login. Visitante também é login: o Supabase cria uma conta anônima, que depois
pode receber um e-mail sem perder o progresso.

### Edge Functions: `POST /functions/v1/<nome>`

| Função | Corpo | Resposta |
|---|---|---|
| `daily-start` | vazio | Tabuleiro de hoje, tempo já decorrido e, se já jogou, o resultado |
| `submit-game` | `{games: [...]}`, até 20 | Uma linha por partida: `aceita`, `repetida`, `recusada` ou `adiada` |
| `match-create` | `{kind: "rapida"}` ou `{kind: "privada", difficulty, themes}` | Estado da partida |
| `delete-account` | `{confirm: "apagar"}` | `{deleted: true}` |

Partida em `submit-game`: `{id, generator, mode, level?, difficulty?, rating?, themes?, finished_at,
boards: [{events, elapsed_ms}]}`. O `id` é o da partida no aparelho e serve de seed no clássico e na
sobrevivência. `generator` é `BoardGenerator.VERSION`. Uma dica é `[ms, "h"]`. `recusada` é
definitiva; `adiada` deve ficar na fila.

### Funções do banco: `POST /rest/v1/rpc/<nome>`

| Função | Uso |
|---|---|
| `submit_daily(p_day, p_events, p_elapsed_ms)` | Entrega o desafio diário |
| `leaderboard(p_board, p_day?, p_limit?)` | `geral`, `semanal`, `mensal`, `diario`, `infinito`, `multijogador` |
| `rename_player(p_name)` | Troca o nome |
| `purchase_item(p_item)`, `equip_item(p_item)` | Loja |
| `join_match(p_code)`, `set_match_ready(p_match, p_ready)` | Sala privada |
| `match_state(p_match)` | Estado completo; chame a cada 5 s, é o sinal de presença |
| `current_match()` | Partida em aberto, para voltar depois de fechar o aplicativo |
| `claim_word(p_match, p_r1, p_c1, p_r2, p_c2)` | Traço: `achou`, `errou`, `ja_achada`, `rapido_demais`, `cedo`, `encerrada` |
| `leave_match(p_match)` | Sai da sala ou desiste |
| `match_history(p_limit?, p_before?)` | Histórico |

Erros vêm como código em `message` (banco) ou `error` (Edge Functions): `nome_proibido`,
`moedas_insuficientes`, `sala_cheia`… O aplicativo traduz.

Leitura direta, sempre só das próprias linhas: `profiles`, `player_stats`, `reward_ledger`,
`player_items`, `player_achievements`, `daily_attempts` (calendário), `game_results`, e os catálogos
`shop_items` e `achievements`.

### Tempo real

Assine `matches`, `match_players` e `match_words` filtrando pela partida. Use o aviso para saber que
algo mudou e confie em `match_state` para o estado: um aviso pode chegar atrasado ou trazer uma
mudança feita logo antes da assinatura. Na fila, se a partida aparecer `cancelada`, procure de novo.

## Rodar e testar no computador

Precisa de Docker e Node 20 ou mais novo.

```sh
cd supabase
npm ci
npm run iniciar     # sobe o Supabase local e aplica as migrações
npm run testar      # todos os testes; ou: ./testar.sh match security
npm run recriar     # apaga o banco local e aplica as migrações de novo
npm run parar
```

O Supabase local aceita conexões da rede e usa chaves padrão conhecidas: não o deixe exposto.

## Publicar

1. Crie um projeto em supabase.com, na região São Paulo. Guarde a senha do banco.
2. Na pasta `supabase`:

```sh
npx supabase login
npx supabase link --project-ref <código do projeto> --workdir ..
npx supabase db push --remote --dry-run --workdir ..   # mostra o que vai mudar
npx supabase db push --remote --workdir ..
npx supabase config push --workdir ..                  # login, visitantes e API
npx supabase functions deploy --workdir ..
```

3. Em Authentication, configure um servidor de e-mail próprio: o do Supabase envia poucos por hora.
4. No aplicativo vão só o endereço do projeto e a chave **publicável**.

## Manutenção

**Mudar o banco.** Crie uma migração nova; nunca edite uma já publicada. Tabela ou função nova
precisa de permissão na própria migração e de uma linha em `tests/security.test.ts`.

**Mudar pontuação ou gerador.** O motor em Kotlin é a referência e grava o gabarito em `contract/`.
Depois de mudar o Kotlin:

```sh
WORDHUNTER_CONTRACT=gravar ./gradlew :engine:test    # regrava o gabarito
cd supabase && npm run dicionario && npm run testar  # acusa o que falta ajustar no servidor
```

**Mudar palavras depois do lançamento.** Aumente a versão do gerador no Kotlin e em
`functions/_shared/engine/board.ts`. Enquanto houver gente com o aplicativo antigo, as partidas
offline dela serão recusadas (`versao_incompativel`). Para evitar isso, mantenha o dicionário anterior
nas funções e escolha pela versão informada.

**Acrescentar item à loja ou conquista.** Insira a linha em `shop_items` ou `achievements` por
migração. Nome e desenho ficam no aplicativo, que deve ignorar códigos que não conhece.
