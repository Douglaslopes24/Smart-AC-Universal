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
| GPU | Nenhuma | Aceleração NVIDIA só pode ser validada na máquina final |
| Docker, Compose, FFmpeg | Disponíveis | Pilha real executada nos testes |
| Câmera física | Nenhuma | Testes com vídeo real de vigilância retransmitido por RTSP, sempre identificado como simulação |
| Contas de Telegram e WhatsApp | Nenhuma | Testes contra servidores locais que imitam as APIs oficiais, identificados como simulação |
| Registro `ghcr.io` | Bloqueado | A imagem oficial do Frigate não pôde ser baixada aqui |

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
| `recorder` | Gravar, montar clipes, aplicar retenção, proteger o disco | Não decide o que é suspeito |
| `vision` | Decodificar, detectar objetos e rastrear | Não interpreta comportamento |
| `engine` | Zonas, comportamento, risco e incidentes | Não lê vídeo |
| `notifier` | Entregar alertas e repetir em caso de falha | Não decide o que alertar além das regras salvas |
| `integrations` | MQTT, Home Assistant, sensores e Frigate | Não altera incidentes diretamente |
| `monitor` | Medir servidor, serviços e câmeras | Não reinicia câmeras à força |
| `discovery` | Procurar equipamentos ONVIF na rede | Só roda quando solicitado |
| `api` | Regras de acesso, configuração e consultas | Nunca processa vídeo |
| `web` | HTTPS, painel, entrega de arquivos e proxy do ao vivo | Não contém regra de negócio |

## 5. Fluxos principais

**Do movimento ao alerta**

1. `vision` lê o stream secundário, detecta com YOLO e associa as detecções com ByteTrack.
2. Cada atualização de rastro vai para um Redis Stream. O quadro é descartado depois da análise.
3. `engine` aplica as zonas, mede permanência, passagens, direção e velocidade, e gera **eventos comportamentais**.
4. O motor de risco agrupa eventos relacionados em um **incidente**, calcula a nota de 0 a 100 e guarda a explicação.
5. `recorder` recebe o pedido de evidência: foto imediata e clipe MP4 com pré e pós-gravação.
6. `notifier` grava a notificação em uma fila no PostgreSQL e entrega por Telegram e WhatsApp.
7. `integrations` publica no MQTT e o Home Assistant atualiza as entidades.

**Vídeo ao vivo**

O navegador nunca fala com a câmera nem com a API do go2rtc diretamente. O `web` consulta a `api` (`auth_request`) a cada conexão e só libera as rotas de reprodução. As rotas de configuração do go2rtc não são expostas, porque permitiriam executar comandos no servidor.

## 6. Decisões de arquitetura

### 6.1 go2rtc é o único que conecta nas câmeras
Muitas câmeras e DVRs aceitam poucas conexões simultâneas. Com um hub, a câmera recebe uma conexão por stream e gravação, IA e telas usam a cópia interna.

### 6.2 Motor próprio como padrão e Frigate como motor alternativo
A especificação pede Frigate **e** YOLO + ByteTrack + FFmpeg próprios. Os dois conjuntos fazem o mesmo trabalho, e ligar ambos na mesma câmera duplicaria carga e responsabilidade. A decisão:

- O **motor nativo** é o padrão. A análise de comportamento precisa da trajetória quadro a quadro, e o Frigate publica apenas atualizações significativas de cada objeto. Além disso, incluir câmeras pelo painel exigiria reescrever a configuração do Frigate, com risco de interromper gravações.
- O **Frigate** é um motor opcional para quem já o utiliza: o SmartGuard gera a configuração, consome os eventos por MQTT e aplica o mesmo motor de risco e alertas.
- Cada câmera usa **um** motor, nunca os dois.

### 6.3 Gravação contínua em MPEG-TS e eventos em MP4
O MP4 comum se perde se a energia cair antes do fechamento do arquivo. O MPEG-TS continua legível até o último quadro escrito. Por isso a gravação contínua usa segmentos `.ts` curtos, sem recodificar, e os clipes de evento e exportações saem em MP4, que abre em qualquer celular.

### 6.4 PostgreSQL guarda a verdade e Redis guarda o agora
Configurações, incidentes, índice de gravações e fila de notificações ficam no PostgreSQL. Estado instantâneo, rastros e avisos para a tela ficam no Redis. Se o Redis for apagado, nada importante se perde. Vídeos e fotos ficam no disco, com metadados no banco.

### 6.5 Sessão opaca em cookie, e não JWT no navegador
O cookie é `HttpOnly` e `SameSite=Strict`, então um script malicioso não consegue ler. A sessão fica no banco (somente o hash) e pode ser encerrada na hora. O mesmo cookie autoriza vídeos, imagens e WebSocket, sem expor token em endereço.

### 6.6 Modelos de IA trocáveis em ONNX
O `vision` carrega modelos ONNX descritos por um manifesto (família, tamanho, classes e licença). Isso permite usar CPU, NVIDIA (CUDA) ou Intel (OpenVINO) com o mesmo código e trocar de modelo sem programar.

**Licença:** os modelos da Ultralytics (YOLOv8, YOLO11, YOLO26) são AGPL-3.0. Uso próprio é livre. Distribuir o produto com código fechado exige licença comercial deles ou um modelo de licença permissiva, que o manifesto também aceita.

### 6.7 Reconhecimento de ações tem estado de validação
Escalar um muro ou mexer em uma fechadura não é visível para um detector de objetos. Esses eventos vêm de um módulo próprio, com estado `experimental` até haver validação com vídeos da instalação. Um evento experimental nunca gera incidente crítico sozinho e aparece identificado na tela.

### 6.8 Descoberta ONVIF na rede do host
A busca ONVIF usa multicast, que não atravessa a rede interna do Docker. Somente o serviço `discovery` usa a rede do host. Há também busca por faixa de IP, que funciona em redes separadas (VLAN).

### 6.9 Máscara de privacidade aplicada na origem
Esconder uma área só no navegador não protege: o vídeo original continuaria acessível. Quando a câmera tem máscara, o vídeo é mascarado antes de chegar ao gravador e às telas.

## 7. Modelo de dados

| Grupo | Tabelas |
|---|---|
| Acesso | `users`, `sessions`, `audit_logs` |
| Configuração | `settings`, `environments`, `devices`, `cameras`, `camera_streams`, `zones`, `privacy_masks` |
| Percepção | `tracks`, `detections` |
| Decisão | `behavior_events`, `incidents`, `risk_history`, `risk_rules` |
| Evidência | `recordings`, `clips`, `snapshots` |
| Comunicação | `notification_rules`, `notifications`, `integrations` |
| Operação | `system_logs`, `camera_status_history` |

Regras gerais: identificadores UUIDv7 (ordenáveis por tempo), horários sempre em UTC com fuso, coordenadas normalizadas de 0 a 1 para que as zonas sobrevivam a uma troca de resolução.

## 8. Contratos internos

| Canal Redis | Tipo | Conteúdo |
|---|---|---|
| `sg:events` | pub/sub | Avisos para o painel: `{type, ts, data}` |
| `sg:tracks` | stream | Rastros produzidos pelo `vision` |
| `sg:evidence` | stream | Pedidos de foto e clipe para o `recorder` |
| `sg:heartbeat:<serviço>` | chave com validade | Sinal de vida de cada processo |
| `sg:logs` | stream | Avisos e erros dos processos, persistidos pelo `monitor` |

Tópicos MQTT publicados: `smartguard/system/status`, `smartguard/cameras/<id>/status`, `smartguard/alerts/{intrusion,suspicious,fire,smoke,water}`, `smartguard/stats/people`, `smartguard/risk/score`.

## 9. Segurança

- Senhas com Argon2id. Senhas de câmeras e tokens de integrações criptografados no banco (AES via Fernet) com chave derivada de `SMARTGUARD_SECRET_KEY`.
- A API nunca devolve senha ou token ao navegador, só informa se está configurado.
- Endereços de câmera aceitam apenas esquemas de rede conhecidos. `exec:` e semelhantes são recusados.
- Somente o serviço `web` publica porta para uso das pessoas. Câmeras, banco, Redis e go2rtc ficam na rede interna.
- Acesso remoto por VPN (WireGuard), sem abrir portas das câmeras.
- Bloqueio progressivo de tentativas de login, proteção CSRF e auditoria de ações administrativas.

## 10. Falhas previstas e reação

| Falha | O que acontece |
|---|---|
| Câmera desconecta | go2rtc e recorder tentam de novo com espera progressiva. O monitor registra e avisa |
| `vision` cai | Gravação contínua segue. O contêiner reinicia sozinho |
| Redis reinicia | Processos reconectam. Avisos em trânsito podem se perder, incidentes gravados não |
| PostgreSQL reinicia | Gravação segue em disco e o índice é reconstruído a partir dos arquivos |
| Internet cai | Notificações ficam na fila e saem quando a conexão volta |
| Disco enche | Aviso em 85%, limpeza das gravações mais antigas não protegidas em 95% |
| Energia cai | Segmentos `.ts` já escritos continuam legíveis. Tudo sobe sozinho com o servidor |

## 11. Privacidade e LGPD

- Rastros usam número temporário, sem vínculo com a identidade da pessoa.
- Não há reconhecimento facial.
- Retenção configurável por câmera, com exclusão automática.
- Máscara de áreas privadas, controle de acesso por perfil e registro de quem viu ou exportou gravações.
- A detecção visual de fogo, fumaça e água **não substitui** detectores certificados.

## 12. Estrutura de pastas

A estrutura segue a especificação, com três pastas a mais em `backend/`:

- `core/`: configuração, logs, criptografia e barramento, usados por todos os módulos.
- `system/`: métricas do servidor e saúde dos serviços.
- `workers/`: ponto de entrada de cada processo.
