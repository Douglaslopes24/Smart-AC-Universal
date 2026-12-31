# Word Hunter

Jogo Android de caça-palavras com níveis infinitos, desafio diário, ranking e multiplayer.

## Situação

| Etapa | Conteúdo | Estado |
|---|---|---|
| 1 | Motor do jogo, dicionário, pontuação, dificuldade automática e níveis infinitos | Pronta |
| 2 | Aplicativo Android jogável offline (Compose, Room, DataStore) | A fazer |
| 3 | Backend Supabase: migrações SQL, RLS e Edge Functions | A fazer |
| 4 | Conta, sincronização, desafio diário e ranking | A fazer |
| 5 | XP, moedas, conquistas e loja | A fazer |
| 6 | Multiplayer | A fazer |
| 7 | Revisão final, APK assinado e publicação | A fazer |

## Estrutura

- `engine/`: motor em Kotlin puro, sem Android e sem rede.
  - `board/`: geração e validação da grade.
  - `dictionary/`: temas, idiomas e normalização das palavras.
  - `game/`: estado da partida e pontuação.
  - `progress/`: dificuldade automática e níveis infinitos.
- `tools/board-cli/`: mostra no terminal o tabuleiro de uma seed.

## Comandos

Requer JDK 17 ou mais novo.

```sh
./gradlew :engine:test
./gradlew -q :tools:board-cli:run --args="normal animais minha-seed"
```

## Manutenção

**Acrescentar palavras.** Edite `engine/src/main/resources/dictionary/pt-BR/<tema>.txt`. Os
acentos ficam no arquivo; a grade usa só A a Z. Os testes recusam palavras repetidas e temas
com poucas palavras.

**Acrescentar um idioma.** Crie `dictionary/<idioma>/` com os mesmos nomes de arquivo do
`pt-BR`, incluindo `_letras.txt` (peso de cada letra no preenchimento) e `_bloqueadas.txt`
(sequências ofensivas que o preenchimento não pode formar).

**Cuidado com as seeds.** A mesma seed só gera a mesma grade enquanto o algoritmo e o
dicionário forem os mesmos. `GoldenBoardTest` quebra quando isso muda. Depois do lançamento,
aumente `BoardGenerator.VERSION` e atualize aplicativo e servidor juntos.
