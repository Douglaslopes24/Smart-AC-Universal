# Modelos de inteligência artificial

O SmartGuard usa modelos no formato ONNX. Cada um é um par de arquivos: o modelo (`.onnx`) e uma ficha (`.json`) com a origem, a licença e a lista de objetos que ele conhece. Trocar de modelo é trocar os arquivos. Nenhum código muda.

O modelo de pessoas e veículos **não fica neste repositório**: é preparado durante a instalação, a partir da imagem oficial do fabricante. O de fogo, fumaça e água foi treinado para este projeto e fica aqui, em `ambiente-v1.onnx`.

## O que vem instalado

| Modelo | Para que serve | Tamanho | Licença |
|---|---|---|---|
| YOLO26 nano (`yolo26n`) | Pessoas, veículos, motos, bicicletas, animais, bolsas e malas | 9,8 MB | AGPL-3.0 |
| Ambiente v1 (`ambiente-v1`) | Fogo, fumaça e água | 11,4 MB | Apache-2.0 |

### Pessoas e veículos

Precisão medida com 1.000 fotos do conjunto público COCO val2017, nos 15 objetos que o sistema usa (mAP 50-95):

| | Modelo original | No SmartGuard |
|---|---|---|
| Todos os objetos | 44,1 | 42,8 |
| Só pessoas | 52,2 | 52,0 |

Com a imagem menor (ajuste "Leve", 416 pontos) o resultado cai para 36,6. Com a maior ("Detalhada", 960 pontos) sobe para 43,3, e para 55,2 em pessoas.

### Fogo, fumaça e água

O modelo olha uma imagem por vez e diz, para cada pedaço dela, qual a certeza de haver fogo, fumaça ou água. Quem decide avisar é o motor do ambiente, que exige a mesma coisa por alguns segundos e no mesmo lugar ([como funciona](../docs/ARCHITECTURE.md)).

> **Não substitui detectores certificados de fumaça, gás ou temperatura.** A câmera é um aviso a mais. Nas medidas abaixo, ela deixou passar boa parte dos fogos.

**Quanto acerta.** Cada vídeo passou pelo mesmo caminho do sistema ligado, do modelo ao alerta. Os limites foram escolhidos com metade dos vídeos, e os números são da outra metade. As colunas são a sensibilidade escolhida no painel.

| Vídeos medidos | Pouca | Normal | Muita |
|---|---|---|---|
| Fogo avisado, em 19 vídeos amadores variados | 5 (26%) | 11 (58%) | 15 (79%) |
| Fogo avisado, em 122 vídeos de 10 segundos | 0 | 30 (25%) | 63 (52%) |
| Fumaça avisada, em 13 vídeos | 1 (8%) | 7 (54%) | 12 (92%) |
| Água avisada, em 49 vídeos | 6 (12%) | 20 (41%) | 33 (67%) |
| Alarme falso de fogo, em 726 vídeos sem fogo | 0 | 4 (0,6%) | 13 (1,8%) |
| Alarme falso de fumaça, em 87 vídeos sem fumaça | 0 | 3 (3,4%) | 15 (17%) |
| Alarme falso de água, em 679 vídeos sem água | 2 (0,3%) | 3 (0,4%) | 8 (1,2%) |
| **Alarmes em 4 horas de 24 câmeras de vigilância** | 0 | 1, de água | 5: 3 de fumaça e 2 de água |

Como ler:

- **Fogo que continua é visto muito mais do que labareda.** Na sensibilidade normal, 15 de 23 fogueiras viraram alerta. De 47 pessoas cuspindo fogo ou fazendo malabarismo com ele, só 3: a chama some antes dos 4 segundos exigidos.
- **Quase todos os vídeos com fogo foram gravados com a câmera na mão**, e o alerta exige que a chama fique no mesmo lugar. Nos 21 em que a câmera quase não se mexe, 9 viraram alerta (43%).
- **Com poucos vídeos, a margem é grande.** Os 58% de fogo podem ser de 36% a 77%, e os 54% de fumaça, de 29% a 77%.
- **Quatro horas sem alarme de fogo são pouco para prometer um número por mês.** Acompanhe as primeiras semanas e ajuste a sensibilidade por câmera.
- A água foi medida com uma regra mais rápida do que a do sistema, porque a de verdade observa o lugar por 10 minutos antes de avisar, e os vídeos são mais curtos do que isso.

**O que confunde.** Luminária de teto, cigarro aceso, pôr do sol e luzes da cidade à noite podem parecer fogo. Nuvem, neblina e vapor de chaminé, fumaça. Neve, terra clara e metal polido, água. O que está sempre no mesmo lugar deixa de avisar sozinho. Para não esperar, desenhe uma zona ignorada.

**Quanto pesa.** 24 ms por imagem em um núcleo de processador, com imagem de 640 por 384 pontos. Em repouso, cada câmera pede uma imagem a cada 3 segundos.

**Como foi treinado.** Com 36 mil fotos públicas de licença CC BY, do Open Images e do YFCC100M: 4.689 com fogo, 4.680 com fumaça, 7.296 com água e 16.702 sem nada disso, das quais 7.339 escolhidas por enganar, como pôr do sol, farol, neblina e piso brilhante. Um modelo maior (SigLIP 2, do Google, Apache-2.0) ajudou a marcar em que parte da foto cada coisa aparece. A rede parte do EfficientNetV2-B0 (Google, Apache-2.0). As fotos não ficam aqui: o endereço de cada uma, com autor e licença, está em `ambiente-v1-fotos.txt.gz`. Os vídeos de medida (Kinetics-600, YFCC100M e MEVA) não entraram no treino.

## Licença: leia antes de vender

O modelo de fogo, fumaça e água pode ser usado e distribuído livremente (Apache-2.0). O de pessoas e veículos, não: os modelos da Ultralytics (YOLOv8, YOLO11, YOLO26) usam a licença **AGPL-3.0**.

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
| `family` | Como ler a saída. `yolo` aceita os dois formatos usuais: completo (`4 + objetos` valores por candidato: centro, largura, altura e certezas) ou pronto (6 valores por objeto: cantos, certeza e número do objeto). `environment` é a certeza de 0 a 1 de fogo, fumaça e água, nessa ordem, para cada pedaço de 16 por 16 pontos |
| `sha256` | Soma do arquivo. Se não conferir, o modelo é recusado em vez de errar em silêncio |
| `labels` | Objetos na ordem da saída, com os nomes em inglês do conjunto COCO. Os que o sistema não usa são ignorados |
| `stride` | A imagem de entrada tem lados múltiplos deste número. O modelo precisa aceitar tamanho livre |
| `size` | Ordem de peso. No modo automático, o menor número é o escolhido |

Um modelo com defeito não derruba o sistema: o motivo aparece no painel, e a gravação continua.
