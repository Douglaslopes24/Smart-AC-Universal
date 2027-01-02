# Arquitetura do SmartGuard AI

Este documento descreve a arquitetura final do sistema, as decisões tomadas e o motivo de cada uma.
O andamento de cada fase está em [ROADMAP.md](ROADMAP.md) e a instalação em [INSTALL.md](INSTALL.md).

## 1. Princípios

1. **Gravar vem antes de tudo.** Nenhuma falha de IA, de painel, de internet ou de atualização pode parar a gravação.
2. **Cada processo tem uma função.** Um serviço que cai não derruba os outros.
3. **Nada é apresentado como pronto sem teste.** Cada recurso tem um estado de validação explícito.
4. **Detecção, suspeita e confirmação são coisas diferentes** e ficam separadas no banco, na tela e nos alertas.
5. **Tudo local.** O sistema funciona sem internet. Só os alertas do Telegram e do WhatsApp precisam dela.
6. **Privacidade por padrão.** Não há reconhecimento facial nem identificação permanente de pessoas.

## 2. Ambiente de desenvolvimento analisado

| Recurso | Encontrado | Consequência |
|---|---|---|
| Processador | 4 núcleos Xeon 2,3 GHz | IA validada em CPU |
| Memória | 15 GB | Suficiente para a pilha completa |
| GPU | Nenhuma | Aceleração NVIDIA e Intel só podem ser validadas na máquina final |
| Docker, Compose, FFmpeg | Disponíveis | Pilha real executada nos testes |
| Câmera física | Nenhuma | Testes com vídeo real de vigilância retransmitido por RTSP, sempre identificado como simulação |
| Contas de Telegram e WhatsApp | Nenhuma | Testes contra servidores locais que imitam as APIs oficiais, identificados como simulação |
| Registro `ghcr.io` | Bloqueado | O Frigate 0.18.4 não pôde ser executado aqui. A ponte foi testada com o Frigate 0.11.1, publicado no Docker Hub |

## 3. Visão geral

```mermaid
flowchart LR
  subgraph rede[Rede local]
    CAM[Câmeras IP / DVR / NVR]
    HA[Home Assistant]
  end
  subgraph servidor[Servidor SmartGuard]
    G[go2rtc<br/>hub de vídeo]
    REC[recorder<br/>FFmpeg]
    VIS[vision<br/>YOLO + ByteTrack]
    ENG[engine<br/>comportamento + risco]
    NOT[notifier]
    INT[integrations]
    MON[monitor]
    DIS[discovery<br/>ONVIF]
    API[api<br/>FastAPI]
    WEB[web<br/>nginx + painel]
    PG[(PostgreSQL)]
    RD[(Redis)]
    MQ[mosquitto]
    FS[(Disco de gravações)]
  end
  NAV[Navegador / celular]
  TG[Telegram]
  WA[WhatsApp Cloud API]

  CAM -->|RTSP, uma conexão por stream| G
  DIS -.->|WS-Discovery| CAM
  G -->|stream principal, sem recodificar| REC --> FS
  G -->|stream secundário| VIS
  VIS -->|rastros| RD --> ENG
  ENG -->|incidentes| PG
  ENG --> RD
  RD --> NOT --> TG & WA
  RD --> INT <--> MQ <--> HA
  MON --> RD
  API <--> PG & RD
  NAV <-->|HTTPS| WEB <--> API
  WEB -->|vídeo ao vivo, com autorização| G
  WEB -->|arquivos, com autorização| FS
```

## 4. Serviços e responsabilidades

Todos os serviços Python usam a mesma base de código e a mesma imagem, mas rodam em processos (contêineres) separados.

| Serviço | Única responsabilidade | Não faz |
|---|---|---|
| `go2rtc` | Conectar nas câmeras e redistribuir o vídeo | Não grava nem analisa |
| `cameras` | Manter o go2rtc igual ao cadastro, vigiar a conexão e medir cada câmera | Não abre vídeo para as telas |
| `recorder` | Gravar, montar clipes, aplicar retenção, proteger o disco | Não decide o que é suspeito |
| `vision` | Abrir o vídeo, detectar objetos, rastrear e guardar quem passou. Também recebe as detecções do Frigate | Não interpreta comportamento |
| `frigate` (opcional) | Detectar e rastrear nas câmeras que o escolherem | Não grava, não guarda fotos e não abre portas |
| `engine` | Zonas, comportamento, risco e incidentes | Não lê vídeo |
| `notifier` | Entregar alertas e repetir em caso de falha | Não decide o que alertar além das regras salvas |
| `integrations` | MQTT, Home Assistant e sensores | Não altera incidentes diretamente |
| `monitor` | Medir o servidor e vigiar os serviços | Não reinicia nada à força |
| `discovery` | Procurar equipamentos na rede e consultar por ONVIF | Só procura quando solicitado. Não acessa banco nem Redis |
| `api` | Regras de acesso, configuração e consultas | Nunca processa vídeo |
| `web` | HTTPS, painel, entrega de arquivos e proxy do ao vivo | Não contém regra de negócio |

## 5. Fluxos principais

**Do movimento ao alerta**

1. `vision` lê o stream secundário, detecta com YOLO e associa as detecções com ByteTrack (seção 6.11).
2. Cada atualização de rastro vai para um Redis Stream. A imagem é descartada depois da análise. Ficam uma foto pequena de quem passou e o trajeto.
3. `engine` aplica as zonas, mede permanência, passagens, direção e velocidade, e gera **eventos comportamentais** (seção 6.12).
4. Na mesma transação, o motor de risco coloca cada evento em um **incidente**, refaz a nota de 0 a 100 e guarda a explicação (seção 6.13).
5. `engine` cria o pedido de evidência na tabela `clips` e o `recorder` monta o MP4 com pré e pós-gravação, a foto e a miniatura.
6. `notifier` grava a notificação em uma fila no PostgreSQL e entrega por Telegram e WhatsApp.
7. `integrations` publica no MQTT e o Home Assistant atualiza as entidades.

**Vídeo ao vivo**

O navegador nunca fala com a câmera nem com a API do go2rtc diretamente. Ele abre um WebSocket em `/live/<câmera>/<main|sub>` e o `web` pergunta à `api` (`auth_request`) se aquela sessão pode ver aquela câmera. A resposta traz o nome interno do stream, e só ele é repassado ao go2rtc: o que o navegador tentar acrescentar no endereço é descartado. As rotas de configuração do go2rtc não são expostas, porque permitiriam alcançar outros endereços a partir do servidor.

O vídeo chega em pedaços de MP4, sem recodificar, e é montado pelo próprio navegador (Media Source). Não há WebRTC, portanto nenhuma porta extra fica aberta e o vídeo funciona pela mesma conexão HTTPS, inclusive em VPN. Se o navegador não abre o formato da câmera (H.265 em alguns aparelhos), o painel usa o outro stream e, em último caso, uma foto a cada 10 segundos, sempre avisando.

O go2rtc não informa a duração do vídeo, e o Chrome entende isso como "mostre cada imagem assim que chegar", sem reserva nenhuma: com o computador ocupado, a imagem avançava aos saltos. O painel declara uma duração na abertura (`keepReserve`, em `lib/live-player.ts`) e o navegador volta a manter cerca de 4 imagens de reserva.

**Gravação e reprodução**

1. `recorder` mantém um FFmpeg por câmera, que lê do go2rtc e copia o vídeo em pedaços de cerca de 10 segundos. Cada quadro vai para o arquivo na hora.
2. Ao fechar, o pedaço é garantido em disco, renomeado e anotado no banco em lotes. O nome traz início e duração, então o índice pode ser refeito só com a lista de arquivos.
3. Para assistir, a `api` monta uma lista de reprodução com o horário real de cada pedaço e as falhas entre eles. O `web` entrega os arquivos depois de a `api` autorizar cada um.
4. Um vídeo salvo é uma linha na tabela `clips`. O `recorder` espera o fim do período, junta os pedaços sem recodificar e registra o que faltou. Um pedido interrompido é retomado.

O horário de cada quadro é o da chegada no servidor. Câmeras com relógio errado ou que atrasa não desorganizam a linha do tempo, e várias câmeras ficam no mesmo relógio.

**Caixas sobre o vídeo ao vivo**

O vídeo e as detecções chegam ao navegador por caminhos diferentes, com atrasos diferentes. Cada detecção leva o horário da imagem em que foi feita, o navegador descobre o horário do quadro que está na tela e desenha a posição daquele instante. O erro medido ficou entre 2% e 6% da largura da caixa. As caixas só são enviadas a quem está com a câmera aberta. Com a rede lenta, elas são descartadas antes dos outros avisos.

**Situação das câmeras**

A cada 5 segundos o serviço `cameras` compara o cadastro com o go2rtc e corrige o que estiver diferente. Câmera em uso está no ar se os bytes continuam chegando; câmera ociosa recebe um teste leve a cada 30 segundos. Uma falha isolada pede confirmação antes de virar queda. Com senha errada, a nova tentativa só acontece depois de 5 minutos, porque insistir bloquearia o acesso no equipamento.

## 6. Decisões de arquitetura

### 6.1 go2rtc é o único que conecta nas câmeras
Muitas câmeras e DVRs aceitam poucas conexões simultâneas. Com um hub, a câmera recebe uma conexão por stream e gravação, IA e telas usam a cópia interna.

### 6.2 Motor próprio como padrão e Frigate como motor alternativo
A especificação pede Frigate **e** YOLO + ByteTrack + FFmpeg próprios. Os dois conjuntos fazem o mesmo trabalho, e ligar ambos na mesma câmera duplicaria carga e responsabilidade. A decisão:

- O **motor nativo** é o padrão. A análise de comportamento precisa da trajetória quadro a quadro, e o Frigate publica apenas atualizações significativas de cada objeto. Além disso, incluir câmeras pelo painel exigiria reescrever a configuração do Frigate, com risco de interromper gravações.
- O **Frigate** é um motor opcional, para quem tem um acelerador que só ele usa ou já o prefere. O SmartGuard escreve a configuração das câmeras, recebe os eventos por MQTT e guarda tudo no mesmo histórico, com as mesmas telas.
- Cada câmera usa **um** motor, nunca os dois.

Como a ponte funciona:

1. A parte que depende do equipamento fica em `config/frigate/base.yml`, que a pessoa pode editar. Câmeras, objetos e MQTT são escritos pelo SmartGuard a partir do cadastro.
2. Quando o cadastro muda, o Frigate recebe o pedido de reinício pelo MQTT. Se ele perdeu o pedido, o tempo ligado informado por ele mostra isso, e o pedido é repetido.
3. O número de cada objeto é calculado a partir do identificador do Frigate. Reiniciar qualquer um dos dois não duplica passagens.
4. Entre duas notícias, a posição de quem anda é desconhecida: a caixa aparece tracejada por 3 segundos e some, em vez de ficar em um lugar onde a pessoa não está mais.
5. Gravação, fotos e mosaico do Frigate ficam desligados, e ele não publica portas. Assim só existe um prazo de guarda e uma tela de acesso.

### 6.3 Gravação contínua em MPEG-TS e eventos em MP4
O MP4 comum se perde se a energia cair antes do fechamento do arquivo. O MPEG-TS continua legível até o último quadro escrito. Por isso a gravação contínua usa segmentos `.ts` curtos, sem recodificar, e os clipes de evento e exportações saem em MP4, que abre em qualquer celular.

O gravador aceita dois processos ao mesmo tempo, cada um com a sua pasta de arquivos abertos. Na troca de versão, o novo começa antes de o antigo parar, e as imagens repetidas são descartadas na leitura.

### 6.4 PostgreSQL guarda a verdade e Redis guarda o agora
Configurações, incidentes, índice de gravações e fila de notificações ficam no PostgreSQL. Estado instantâneo, rastros e avisos para a tela ficam no Redis. Se o Redis for apagado, nada importante se perde. Vídeos e fotos ficam no disco, com metadados no banco.

### 6.5 Sessão opaca em cookie, e não JWT no navegador
O cookie é `HttpOnly` e `SameSite=Strict`, então um script malicioso não consegue ler. A sessão fica no banco (somente o hash) e pode ser encerrada na hora. O mesmo cookie autoriza vídeos, imagens e WebSocket, sem expor token em endereço.

### 6.6 Modelos de IA trocáveis em ONNX
O `vision` carrega modelos ONNX descritos por um manifesto (família, tamanho, classes e licença). Isso permite usar CPU, NVIDIA (CUDA) ou Intel (OpenVINO) com o mesmo código e trocar de modelo sem programar.

**Licença:** os modelos da Ultralytics (YOLOv8, YOLO11, YOLO26) são AGPL-3.0. Uso próprio é livre. Distribuir o produto com código fechado exige licença comercial deles ou um modelo de licença permissiva, que o manifesto também aceita.

O modelo não fica no repositório. Ele é convertido e conferido durante a instalação, e a soma do arquivo é verificada a cada início. Detalhes, precisão medida e troca de modelo: [models/README.md](../models/README.md).

### 6.7 Reconhecimento de ações tem estado de validação
Escalar um muro ou mexer em uma fechadura não é visível para um detector de objetos. Esses eventos têm o estado `experimental` até haver validação com vídeos reais. Um evento experimental nunca chega a "confirmado" nem gera incidente crítico sozinho, e aparece identificado na tela.

- **Escalada** (`behavior/climb.py`): usa a medida do chão que a câmera aprendeu. Quem anda para longe sobe na imagem e diminui. Quem escala sobe na imagem e continua do mesmo tamanho, e a diferença diz a quantos metros do chão a pessoa está. Precisa ter visto a pessoa no chão e no alto com poucos segundos entre um e outro.
- **Manipulação de porta ou fechadura**: ainda não existe. Precisa de um modelo que acompanhe as mãos.

### 6.8 Descoberta ONVIF na rede do host
A busca ONVIF usa multicast, que não atravessa a rede interna do Docker. Somente o serviço `discovery` usa a rede do host. Ele não abre porta nenhuma: atende a `api` por um arquivo de socket em um volume compartilhado, e não recebe a senha do banco nem a chave mestra. Há também busca por faixa de IP, que funciona em redes separadas (VLAN).

### 6.9 Máscara de privacidade aplicada na origem
Esconder uma área só no navegador não protege: o vídeo original continuaria acessível. Quando a câmera tem máscara, o vídeo é mascarado antes de chegar ao gravador e às telas.

### 6.10 O disco nunca chega a zero
As regras, em ordem:

1. Cada câmera apaga o que passou do prazo dela. Trecho protegido e trecho usado por um vídeo em preparo ficam.
2. Em 85% de uso o painel avisa. Em 95% as gravações mais antigas saem antes do prazo, entre todas as câmeras.
3. A última hora de cada câmera nunca é apagada para abrir espaço. Se outro programa encher o disco, o aviso vira crítico em vez de destruir a gravação recente.
4. Com menos de 1% livre (no máximo 1 GB) a gravação para, para o banco de dados não ser afetado, e volta sozinha quando houver espaço.

Os percentuais podem ser mudados no painel. Vídeos salvos nunca são apagados para abrir espaço.

### 6.11 Como a análise aguenta muitas câmeras

1. **Um processo de vídeo por câmera**, que abre o stream secundário e entrega só as imagens pedidas (5 por segundo).
2. **A IA olha só o que mudou.** Uma comparação barata diz se algo novo se moveu. Movimento que se repete no mesmo lugar, como folhas e o relógio da câmera, é aprendido e deixa de contar. Mesmo sem mudança, a cena é conferida de tempos em tempos: 1 s com pessoas, 3 s com outros objetos, 5 s vazia.
3. **Uma fila de uma imagem por câmera.** Se o computador não dá conta, a imagem velha é trocada pela nova. O atraso não cresce, e o painel avisa que menos imagens estão sendo analisadas.
4. **Gravar tem prioridade.** O gravador recebe 16 vezes mais preferência de processador do que a análise. Com a IA no limite em 12 câmeras, nenhuma imagem deixou de ser gravada.

**Rastreamento.** ByteTrack associa cada detecção ao objeto da imagem anterior, inclusive as de baixa certeza, o que mantém o número de quem passa atrás de um poste. Velocidade e distância usam a altura das pessoas como régua: o sistema aprende, em cada câmera, o tamanho que uma pessoa tem em cada altura da imagem.

**Animais** só contam depois de sair do lugar mais do que o próprio tamanho, porque sacos e pedras na grama são confundidos com eles.

### 6.12 Como o comportamento é medido
O `engine` não vê imagem. Ele recebe posições e aplica regras geométricas e de tempo, que podem ser conferidas e explicadas.

1. **Os pés mandam.** A posição de alguém é o meio da base da caixa. Com as pernas escondidas, ela é calculada pela altura que a pessoa tinha.
2. **A câmera aprende a medida do chão** com as pessoas que passam, e passa a converter a imagem em metros. Até lá, as distâncias são medidas em alturas de corpo, com limites mais folgados.
3. **Fato, constatação e acontecimento.** Uma regra faz uma constatação a cada mensagem. Ela só vira acontecimento depois de se manter, e termina 3 segundos depois de deixar de valer. Uma nova só começa após 60 segundos, para um caso não virar uma lista.
4. **Três estágios.** *Detecção*: algo foi visto. *Suspeita*: um comportamento foi medido. *Confirmado*: o fato se manteve por tempo suficiente.
5. **A explicação nasce com os números.** O banco guarda as medidas (`details`) e o texto é montado na leitura. Assim o texto pode melhorar sem reescrever o histórico.
6. **Cada acontecimento tem todo o seu antes e depois no vídeo.** Dois seguidos dividem o mesmo vídeo se ele cobre as margens dos dois e não cresce mais do que 60 segundos.
7. **Processar de novo não duplica.** O identificador é calculado a partir da câmera, da regra, da passagem e da ordem. Depois de uma queda, o serviço relê o que faltou e grava por cima.

Passagens repetidas usam as cores da roupa (28 números por pessoa, sem rosto), comparadas com quem passou pela mesma câmera nos últimos minutos. O painel diz que pode não ser a mesma pessoa.

**De uma câmera para outra** (`behavior/journey.py`) ninguém é comparado, nem por rosto nem por roupa. O caminho é seguido por exclusão: alguém some de uma câmera, aparece alguém em outra, e ninguém mais foi visto no último minuto. Com mais gente no local não há como saber, e nada é ligado. Quem percorre 3 câmeras em até 10 minutos e volta a uma delas gera um acontecimento.

### 6.13 Como a nota de risco é calculada
Um incidente é **o que acontece em um lugar, em um período, sobre um assunto**: pessoas, fogo e gás, ou água.

1. **Onde um acontecimento entra.** Primeiro, no incidente da mesma pessoa. Sem ele, no da mesma câmera, do mesmo sensor ou, quando é fogo, água ou um lugar onde ninguém deveria estar, no do mesmo ambiente. Passados 5 minutos sem nada novo, o próximo é outro incidente. Um de pessoas dura no máximo uma hora, para um lugar movimentado não virar um incidente só.
2. **A nota é refeita do zero a cada novidade**, a partir do que está no banco. Não existe um total que vai crescendo. Por isso, reler os últimos segundos depois de uma queda dá a mesma nota, e nada soma duas vezes.
3. **Cada tipo conta uma vez.** Regras que medem o mesmo fato por caminhos diferentes, como *parada longa* e *permanência na zona*, formam um grupo, e dele só a mais pesada conta. Um cruzamento visto só de relance vale metade.
4. **Pessoas diferentes não somam.** Dez clientes parados não são uma pessoa dez vezes mais suspeita. Vale a conta da pessoa de maior nota. Onde ninguém deveria estar, todos entram na mesma conta.
5. **O nível escolhido pela pessoa é o piso.** A linha "completa o mínimo do nível" mostra quantos pontos vieram disso. Fogo, fumaça e água vistos pela câmera não têm nível escolhido, e vale o peso.
6. **Um método experimental não torna nada crítico sozinho.** Sem outro motivo de pelo menos 50 pontos, a nota para em 74.
7. **As linhas somam exatamente a nota.** Os limites de 0 e 100 também são linhas.
8. **Só uma pessoa conclui.** *Aconteceu de verdade*, *era algo normal* e *o sistema se enganou* são respostas de alguém, guardadas com nome e hora. Nada é concluído sozinho.

O prazo de guarda acompanha a conclusão. Crítico ou confirmado: incidente, acontecimentos e vídeos ficam por 365 dias. Descartado: voltam ao prazo comum, a não ser que o vídeo também sirva a outro incidente guardado.

### 6.14 Como um alerta chega ao celular
O `notifier` decide, escreve e envia. Nenhum outro serviço fala com o Telegram ou com o WhatsApp.

1. **A fila fica no banco**, com uma linha por pessoa e por assunto. O par (pessoa, assunto) é único: processar de novo a mesma novidade não cria outra mensagem.
2. **Uma mensagem por incidente.** O aviso espera 6 segundos para juntar o que acontece junto. Um incidente crítico não espera. Há outra mensagem só se o nível subir, ou de tempos em tempos enquanto continuar e ninguém tiver conferido.
3. **A foto vai primeiro** e o vídeo vai depois, como resposta à mesma mensagem. Ninguém espera um vídeo ficar pronto para saber do alerta. Foto ou vídeo com defeito não impede o aviso.
4. **O texto nasce na hora do envio.** Uma mensagem que esperou a internet voltar sai com a situação atual, e não com a de uma hora atrás.
5. **Falta de internet não conta como tentativa.** A fila espera, e um grupo de avisos antigos vira um resumo. Recusa de verdade é repetida com espera de 5 segundos a 30 minutos, por até 24 horas. Depois disso a mensagem aparece no painel como não enviada, com o motivo.
6. **Cada pessoa é um problema à parte.** Quem bloqueou o robô não atrasa os outros.
7. **Nada precisa ser aberto na internet.** O robô do Telegram busca as respostas, em vez de recebê-las. O preço disso é o WhatsApp: a confirmação de entrega dele só vem por um endereço público, que este sistema não tem. Por isso o painel diz "aceita pelo WhatsApp", e nunca "entregue".

Uma queda no instante exato entre o envio e a anotação pode repetir uma mensagem. A escolha foi repetir, e não perder.

**Quem pode responder.** Os botões do Telegram só valem para quem está cadastrado, pode responder e recebeu aquele incidente. A conferência feita pelo celular entra no histórico com o nome da pessoa. Um desconhecido que escreve para o robô não recebe nem o nome do local.

### 6.15 Como fogo, fumaça e água são percebidos
O modelo olha uma imagem por vez e erra de vez em quando. Um alerta exige mais do que uma imagem.

1. **Uma imagem a cada 3 segundos** enquanto não há nada, e uma por segundo assim que algo aparece. O modelo responde, para cada pedaço de 16 pontos, qual a certeza de fogo, de fumaça e de água.
2. **Uma mancha vale mais do que um ponto.** Cada resposta é misturada com a média do que há em volta. Uma chama é uma mancha. Um engano costuma ser um ponto isolado.
3. **Cada pedaço escuta os vizinhos.** Uma chama balança, e o modelo a vê ora em um pedaço, ora no do lado. Sem essa tolerância, a contagem recomeçava a cada balanço e o fogo não virava alerta.
4. **Precisa continuar no lugar.** Por 4 segundos no caso do fogo, 8 no da fumaça e 2 minutos no da água, na sensibilidade normal. Um farol que cruza a imagem também passa de um pedaço para o outro, mas vai embora. A chama volta.
5. **Fogo e fumaça precisam se mexer o tempo todo.** Um cartaz com fogo não se mexe. Alguém que passa na frente de um cone laranja agita a imagem só por um instante. O que já foi visto parado precisa se mexer por tanto tempo quanto ficou assim, até 2 minutos. Um fogo que começa ali e cresce para o lado é avisado na hora.
6. **O que está sempre lá deixa de ser novidade.** Depois de meia hora, uma lareira vira parte da cena, e um fogo fora dela continua sendo avisado. Água que já estava lá quando a câmera foi ligada, como a de uma piscina, não é alagamento.
7. **A câmera suspeita e o sensor confirma.** O que só a câmera viu fica como suspeita, mesmo quando é crítico. Duas câmeras podem se enganar pelo mesmo motivo, como a neblina, e por isso não confirmam uma à outra.

Cada perigo é um módulo independente (`fire`, `smoke`, `water`), com os próprios tempos e limites. O `vision` só conta o que viu. Quem decide é o `engine`, que não abre imagem nenhuma. Os limites foram escolhidos com metade dos vídeos de medida, e as taxas publicadas em `models/README.md` vieram da outra metade.

## 7. Modelo de dados

| Grupo | Tabelas |
|---|---|
| Acesso | `users`, `sessions`, `audit_logs` |
| Configuração | `settings`, `environments`, `devices`, `cameras`, `zones`, `privacy_masks` |
| Percepção | `tracks` (quem passou, com trajeto), `track_hours` (contagem por hora, sem imagens) |
| Decisão | `behavior_events`, `zone_visits` (quem esteve em cada zona), `incidents` (com a explicação e a conferência), `risk_history` (cada mudança da nota). Os pesos ficam em `settings` e o ajuste da câmera em `cameras` |
| Evidência | `recordings`, `recording_locks`, `clips`, `storage_purges` |
| Comunicação | `recipients` (quem recebe, o quê e quando), `notifications` (fila e registro dos envios), `integrations` (contas, com a senha criptografada), `sensors` |
| Operação | `system_logs`, `camera_status_history` |

Regras gerais: identificadores UUIDv7 (ordenáveis por tempo), horários sempre em UTC com fuso, coordenadas normalizadas de 0 a 1 para que as zonas sobrevivam a uma troca de resolução.

## 8. Contratos internos

| Canal Redis | Tipo | Conteúdo |
|---|---|---|
| `sg:events` | pub/sub | Avisos para o painel: `{type, ts, data}` |
| `sg:cameras` | hash | Situação de cada câmera, renovada pelo serviço `cameras`. Sem renovação por 60 s vira "sem informação" |
| `sg:tracks` | stream | Uma mensagem por imagem analisada com alguém em cena: câmera, horário da imagem, medida do chão e, para cada objeto, número, tipo, certeza, posição, velocidade e tempo parado. As cores da roupa vão em um campo à parte. Guarda no máximo duas horas |
| `sg:vision` | hash | Situação da análise de cada câmera, com a mesma regra de validade |
| `sg:vision:engine` | chave com validade | Modelo, equipamento, capacidade em uso e situação do Frigate |
| `sg:vision:ground` | hash | O que cada câmera aprendeu sobre o tamanho das pessoas |
| `sg:engine:state` | hash com validade | Até onde o `engine` leu e o que ele lembra de quem está em cena. Vence em duas horas |
| `sg:environment` | stream | Onde cada câmera vê sinal de fogo, fumaça e água, e o que os sensores físicos dizem |
| `sg:sensors` | hash | Último valor de cada sensor físico |
| `sg:integration:<nome>` | chave com validade | Situação do Home Assistant, do Telegram e do WhatsApp |
| `sg:telegram:chats` | hash com validade | Conversas que escreveram ao robô e ainda não foram cadastradas. Vence em 24 horas |
| `sg:notifier:*` | chaves | O que já foi avisado sobre câmeras, disco e serviços, e a última hora em que o servidor estava de pé |
| `sg:recorder` | hash | Situação da gravação de cada câmera, com a mesma regra de validade |
| `sg:storage` | chave com validade | Ocupação do disco e motivo do aviso |
| `sg:heartbeat:<serviço>` | chave com validade | Sinal de vida de cada processo |
| `sg:logs` | stream | Avisos e erros dos processos, persistidos pelo `monitor` |

Tópicos MQTT publicados: `smartguard/system/status`, `smartguard/cameras/<id>/status`, `smartguard/alerts/{intrusion,suspicious,fire,smoke,water}`, `smartguard/stats/people`, `smartguard/risk/score`.

## 9. Segurança

- Senhas com Argon2id. Senhas de câmeras e tokens de integrações criptografados no banco (AES via Fernet) com chave derivada de `SMARTGUARD_SECRET_KEY`.
- A API nunca devolve senha ou token ao navegador, só informa se está configurado.
- Endereços de câmera aceitam apenas `rtsp`, `rtsps`, `http` e `https`. `exec:` e semelhantes são recusados, assim como endereços do próprio servidor e dos serviços internos.
- O nome do stream no go2rtc muda quando o endereço ou a senha muda. Quem estava usando o antigo é desconectado.
- O serviço `web` roda sem privilégio de administrador e lê somente o que precisa: a chave do certificado e os arquivos que a `api` autorizou.
- Somente o serviço `web` publica porta para uso das pessoas. Câmeras, banco, Redis e go2rtc ficam na rede interna.
- Acesso remoto por VPN (WireGuard), sem abrir portas das câmeras.
- Bloqueio progressivo de tentativas de login, proteção CSRF e auditoria de ações administrativas.

## 10. Falhas previstas e reação

| Falha | O que acontece |
|---|---|
| Câmera desconecta | go2rtc e recorder tentam de novo com espera progressiva. O monitor registra e avisa |
| `recorder` cai | Reinicia sozinho e recupera o arquivo que estava aberto. Perda medida: até 3 s |
| `vision` cai | Gravação contínua segue. O contêiner reinicia sozinho, e quem estava em cena é encerrado no último horário visto |
| `engine` cai | As posições esperam no Redis por até duas horas. Na volta, ele continua de onde parou, sem perder nem repetir |
| Frigate cai | As câmeras dele ficam sem análise, com aviso. As outras não são afetadas |
| Redis reinicia | Processos reconectam. Avisos em trânsito podem se perder, incidentes gravados não |
| PostgreSQL reinicia | Gravação segue em disco, sem perda. O índice é atualizado na volta e conferido com os arquivos uma vez por dia |
| Internet cai | Alertas ficam na fila, sem gastar tentativas, e saem quando a conexão volta. Muitos atrasados viram um resumo |
| `notifier` cai | A fila está no banco. Na volta, ele termina o que estava no meio e avisa o que aconteceu enquanto isso |
| Token recusado ou robô bloqueado | O painel diz o que houve e o que fazer. Os outros canais e as outras pessoas continuam recebendo |
| Home Assistant cai | O painel avisa, a ligação é refeita sozinha e os sensores são relidos na volta. Fogo, fumaça e água pelas câmeras não dependem dele |
| Disco enche | Aviso em 85%, limpeza das gravações mais antigas não protegidas em 95% (seção 6.10) |
| Energia cai | Segmentos `.ts` já escritos continuam legíveis. Tudo sobe sozinho com o servidor |

## 11. Privacidade e LGPD

- Rastros usam número temporário, sem vínculo com a identidade da pessoa. Quem sai e volta recebe outro.
- As fotos e os trajetos de quem passou vencem em 30 dias, ou no prazo escolhido. A contagem por hora não tem imagem nem trajeto e fica por cerca de 2 anos.
- Não há reconhecimento facial.
- As cores da roupa, usadas para notar passagens repetidas, ficam só na memória e no Redis, por no máximo duas horas. Não vão para o banco, para o painel nem para os registros.
- Os acontecimentos vencem em 180 dias, ou no prazo escolhido. Os de um incidente crítico ou confirmado ficam por 365 dias, também ajustáveis. O registro de quem esteve em cada zona vence junto com as passagens.
- Retenção configurável por câmera, com exclusão automática.
- Máscara de áreas privadas, controle de acesso por perfil e registro de quem viu ou exportou gravações.
- **Os alertas levam imagens para fora do local.** Foto e vídeo passam pelos servidores do Telegram ou da Meta, e ficam nos celulares de quem recebe. Cada pessoa pode ser cadastrada para receber só o texto. Apagar a gravação no painel não apaga o que já foi enviado.
- A detecção visual de fogo, fumaça e água **não substitui** detectores certificados.

## 12. Estrutura de pastas

A estrutura segue a especificação, com quatro pastas a mais em `backend/`:

- `core/`: configuração, logs, criptografia e barramento, usados por todos os módulos.
- `system/`: métricas do servidor e saúde dos serviços.
- `workers/`: ponto de entrada de cada processo.
- `zones/`: tipos de zona, geometria e horários, usados pelo `vision` (zona ignorada), pelo `engine` e pela API.
