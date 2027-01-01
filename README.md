# Word Hunter

Jogo Android de caça-palavras com níveis infinitos, desafio diário, ranking e multiplayer.

## Situação

| Etapa | Conteúdo | Estado |
|---|---|---|
| 1 | Motor do jogo, dicionário, pontuação, dificuldade automática e níveis infinitos | Pronta |
| 2 | Aplicativo Android jogável offline (Compose, Room, DataStore) | Pronta, falta testar em aparelho real |
| 3 | Servidor Supabase: migrações SQL, RLS e Edge Functions | Pronta, falta publicar |
| 4 | Conta, sincronização, desafio diário e ranking | A fazer |
| 5 | XP, moedas, conquistas e loja | A fazer |
| 6 | Multiplayer | A fazer |
| 7 | Revisão final, APK assinado e publicação | A fazer |

Os modos que dependem de etapas futuras não aparecem no menu até funcionarem.

## Configuração

1. Instale o JDK 21 e o Android SDK (plataforma 36). O Android Studio já traz os dois.
2. Abra a pasta do projeto no Android Studio, ou crie `local.properties` com
   `sdk.dir=/caminho/do/android-sdk` para compilar pelo terminal.

```sh
./gradlew :app:assembleDebug        # APK de teste em app/build/outputs/apk/debug
./gradlew :app:installDebug         # instala no aparelho conectado
./gradlew :engine:test              # testes do motor
./gradlew :app:testDebugUnitTest    # testes do app, sem precisar de aparelho
./gradlew :app:lintDebug
./gradlew :app:testDebugUnitTest -Proborazzi.test.record=true
                                    # grava as telas em app/build/outputs/roborazzi
./gradlew -q :tools:board-cli:run --args="normal animais minha-seed"
                                    # mostra o tabuleiro de uma seed
```

Roda no Android 8.0 (API 26) ou mais novo. O APK de publicação ainda sai sem assinatura.

O servidor tem comandos próprios, de teste e de publicação: veja [docs/servidor.md](docs/servidor.md).

## Estrutura

- `engine/`: motor em Kotlin puro, sem Android e sem rede.
  - `board/`: geração e validação da grade.
  - `dictionary/`: temas, idiomas e normalização das palavras.
  - `game/`: estado da partida e pontuação.
  - `progress/`: dificuldade automática e níveis infinitos.
- `app/`: aplicativo em Jetpack Compose.
  - `session/`: partida do jogador, que pode ter vários tabuleiros, e o formato em que é salva.
  - `data/`: Room (progresso, histórico, partidas salvas) e DataStore (preferências).
  - `ui/`: telas, navegação e tema visual.
  - `schemas/`: esquema do banco em cada versão, usado para testar migrações.
- `tools/board-cli/`: mostra no terminal o tabuleiro de uma seed.
- `supabase/`: servidor. Banco em SQL, funções em TypeScript e testes.
- `contract/`: tabuleiros e partidas gravados pelo motor. O servidor precisa chegar aos mesmos
  resultados.
- `docs/`: documentação do servidor e licença da fonte Lexend.

## Manutenção

**Acrescentar palavras.** Edite `engine/src/main/resources/dictionary/pt-BR/<tema>.txt`. Os
acentos ficam no arquivo; a grade usa só A a Z. Os testes recusam palavras repetidas e temas
com poucas palavras. Depois, regrave o contrato e o dicionário do servidor, como explica
[docs/servidor.md](docs/servidor.md#manutenção).

**Acrescentar um idioma.** Crie `dictionary/<idioma>/` com os mesmos nomes de arquivo do
`pt-BR`, incluindo `_letras.txt` (peso de cada letra no preenchimento) e `_bloqueadas.txt`
(sequências ofensivas que o preenchimento não pode formar).

**Cuidado com as seeds.** A mesma seed só gera a mesma grade enquanto o algoritmo e o
dicionário forem os mesmos. `GoldenBoardTest` quebra quando isso muda. Depois do lançamento,
aumente `BoardGenerator.VERSION` e atualize aplicativo e servidor juntos. As partidas salvas no
aparelho guardam a grade inteira e não são afetadas.

**Mudar o banco do aparelho.** Aumente a versão em `WordHunterDatabase`, escreva a migração e
faça commit do novo arquivo em `app/schemas/`. Sem migração, o app fecha ao abrir depois da
atualização.

**Antes de publicar.** `applicationId` é `com.wordhunter.app`. Ele não pode mudar depois do
primeiro envio à Google Play, então confirme se está livre antes disso.
