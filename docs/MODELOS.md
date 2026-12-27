# Adicionar marcas, modelos e emissores

## Modelo novo, sem recompilar

A base é JSON. Um pacote de atualização acrescenta modelos, sinais, funções e desenhos a um aplicativo já instalado.

1. Crie `data/updates/pacote-AAAA.MM.DD.json`. A versão precisa ser maior que a instalada.
2. `node tools/check-catalog.ts --publish pacote-AAAA.MM.DD.json` valida e refaz o manifesto com o SHA-256.
3. Envie para a branch principal. No aplicativo: **Ajustes**, **Base de modelos**, **Verificar atualização**. Ou **Instalar de um arquivo**, sem internet.

```json
{
  "schema": 1,
  "version": "2027.01.15",
  "models": [
    {
      "id": "elgin-exemplo-12k",
      "brand": "Elgin",
      "name": "Exemplo 12K",
      "type": "unit",
      "generation": "2024",
      "control": { "kind": "irremote", "protocol": "GREE", "model": 1 },
      "layout": "elgin",
      "evidence": "captured",
      "source": "Captura do controle original, janeiro de 2027",
      "notes": "Características especiais, se houver"
    }
  ]
}
```

| Campo | Conteúdo |
|---|---|
| `control.kind` | `irremote` (protocolo do motor, com variante em `model`) ou `codeset` (sinais gravados) |
| `layout` | família do desenho em `data/layouts.json` |
| `evidence` | `captured` testado com sinal real, `codes` sinais gravados, `documented` só citado |
| `caps` | opcional: restringe as funções do protocolo ao que este modelo tem |

**Qual é o protocolo?** Use **Aprender o controle original** e aponte o controle. Se for conhecido, o aplicativo mostra o nome.

**Sinais gravados** entram em `codesets`, no formato dos arquivos de `data/codes`: `pairs` guarda as durações que se repetem e cada comando vira uma sequência curta de índices.

## Desenho novo

Em `data/layouts.json`, ou em `layouts` dentro do pacote. Cada linha é um texto: `tecla(centro):forma/tom*largura`. Exemplo: `"power:round/accent mode:pill/base*2"`. Teclas que o modelo não aceita somem sozinhas. `core/catalog/layout.ts` tem as teclas e formas válidas, e a validação aponta o erro.

## Emissor novo

Um arquivo, sem tocar no núcleo:

```ts
import { registerEmitter } from './index.ts'

registerEmitter('meu-emissor', (config, platform, password) => ({
  async send(signal) { /* signal.frequency em Hz, signal.pulses em µs */ },
  async test() { return 'Respondeu' },
}))
```

Acrescente o tipo em `core/emitters/types.ts` e, se ele se anunciar na rede, uma sonda na lista `probes` de `core/discovery/index.ts`.

## Protocolo Wi-Fi novo

Um `Driver` em `core/devices/drivers.ts` com `apply`, `read` e, se houver aviso do aparelho, `watch`. Só devolva `confirmed` quando o estado vier do próprio aparelho.

## Testes

`npm test` valida toda a base, gera e decodifica sinais de cada protocolo e roda os cenários de rede contra servidores simulados. Um aparelho virtual novo entra em `core/sim/house.ts`.
