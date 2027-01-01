# Modelos de inteligência artificial

O SmartGuard usa modelos no formato ONNX. Cada um é um par de arquivos: o modelo (`.onnx`) e uma ficha (`.json`) com a origem, a licença e a lista de objetos que ele conhece. Trocar de modelo é trocar os arquivos. Nenhum código muda.

Os arquivos dos modelos **não ficam neste repositório**. Eles são preparados durante a instalação, a partir da imagem oficial do fabricante.

## O que vem instalado

| Modelo | Para que serve | Tamanho | Licença |
|---|---|---|---|
| YOLO26 nano (`yolo26n`) | Pessoas, veículos, motos, bicicletas, animais, bolsas e malas | 9,8 MB | AGPL-3.0 |

Precisão medida com 1.000 fotos do conjunto público COCO val2017, nos 15 objetos que o sistema usa (mAP 50-95):

| | Modelo original | No SmartGuard |
|---|---|---|
| Todos os objetos | 44,1 | 42,8 |
| Só pessoas | 52,2 | 52,0 |

Com a imagem menor (ajuste "Leve", 416 pontos) o resultado cai para 36,6. Com a maior ("Detalhada", 960 pontos) sobe para 43,3, e para 55,2 em pessoas.

## Licença: leia antes de vender

Os modelos da Ultralytics (YOLOv8, YOLO11, YOLO26) usam a licença **AGPL-3.0**.

- **Uso próprio**, em casa ou na empresa, é livre.
- **Distribuir ou oferecer como serviço** um produto com este modelo exige abrir o código do produto inteiro, ou comprar a [licença comercial da Ultralytics](https://ultralytics.com/licenses).
- Outra saída é usar um modelo de licença permissiva. O sistema aceita a troca, desde que ele tenha a saída no formato YOLO descrito abaixo.

Este texto não substitui orientação jurídica.

## Modelos maiores

Acertam mais e pedem um computador mais forte. No arquivo `.env`:

```bash
SMARTGUARD_MODELS=yolo26n yolo26s
```

Depois, `docker compose up -d --build`. Os nomes aceitos são `yolo26n`, `yolo26s` e `yolo26m`. A escolha aparece em Configurações, Inteligência artificial.

> **Falta validar:** os modelos maiores são baixados do GitHub da Ultralytics, que não estava acessível no ambiente de desenvolvimento. O modelo nano foi testado por completo.

## Usar um modelo seu

Coloque os dois arquivos na pasta `models` dentro da pasta de dados (`SMARTGUARD_DATA_PATH/models`) e reinicie a análise com `docker compose restart vision`.

Exemplo de ficha:

```json
{
  "name": "meu-modelo",
  "title": "Meu modelo",
  "family": "yolo",
  "file": "meu-modelo.onnx",
  "sha256": "resultado de: sha256sum meu-modelo.onnx",
  "license": "Apache-2.0",
  "source": "De onde veio",
  "labels": ["person", "car"],
  "stride": 32,
  "size": 2
}
```

| Campo | O que é |
|---|---|
| `family` | Como ler a saída. Hoje existe `yolo`, nos dois formatos usuais: completo (`4 + objetos` valores por candidato: centro, largura, altura e certezas) ou pronto (6 valores por objeto: cantos, certeza e número do objeto) |
| `sha256` | Soma do arquivo. Se não conferir, o modelo é recusado em vez de errar em silêncio |
| `labels` | Objetos na ordem da saída, com os nomes em inglês do conjunto COCO. Os que o sistema não usa são ignorados |
| `stride` | A imagem de entrada tem lados múltiplos deste número. O modelo precisa aceitar tamanho livre |
| `size` | Ordem de peso. No modo automático, o menor número é o escolhido |

Um modelo com defeito não derruba o sistema: o motivo aparece no painel, e a gravação continua.
