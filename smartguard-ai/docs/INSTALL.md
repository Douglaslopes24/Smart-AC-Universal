# Instalação do SmartGuard AI

> Documento atualizado a cada fase. O instalador automático faz parte da fase 11. Até lá, use a instalação manual abaixo.

## Requisitos

| | Mínimo | Recomendado |
|---|---|---|
| Sistema | Ubuntu Server 22.04 LTS | Ubuntu Server 24.04 LTS |
| Processador | 4 núcleos com AVX2 | 8 núcleos ou mais |
| Memória | 8 GB | 16 GB ou mais |
| Placa de vídeo | Não obrigatória | NVIDIA com 6 GB ou mais |
| Disco do sistema | 40 GB SSD | 120 GB SSD |
| Disco de gravações | HD próprio para vigilância | Um disco separado do sistema |

**Quanto disco é preciso?** Multiplique a taxa da câmera em Mbps por 10,8 para obter GB por dia. Uma câmera de 4 Mbps ocupa cerca de 43 GB por dia. Oito câmeras iguais por 15 dias ocupam cerca de 5,2 TB.

## Instalação manual

1. Instale o Docker seguindo [docs.docker.com/engine/install/ubuntu](https://docs.docker.com/engine/install/ubuntu/).
2. Baixe o projeto e entre na pasta `smartguard-ai`.
3. Copie o arquivo de exemplo e preencha as quatro chaves obrigatórias. Gere cada uma com `openssl rand -hex 32`:

   ```bash
   cp .env.example .env
   nano .env
   ```

4. Suba o sistema. A primeira vez leva alguns minutos:

   ```bash
   docker compose up -d --build
   ```

5. Veja o código do primeiro acesso:

   ```bash
   docker compose exec api python -m backend.cli setup-code
   ```

6. Abra `https://IP-DO-SERVIDOR` no navegador e siga o assistente. Ele cria o administrador. Não existe usuário nem senha de fábrica.

O navegador avisa que o certificado é desconhecido. Ele foi criado por este servidor, e a conexão é criptografada mesmo assim. Para incluir o endereço usado no certificado, preencha `SMARTGUARD_HOSTNAMES` antes de subir.

## Cadastrar câmeras

Em **Configurações, Câmeras, Adicionar câmera** há três caminhos:

| Caminho | Quando usar |
|---|---|
| Procurar na rede | O servidor está na mesma rede das câmeras. Para outra rede, informe a faixa, como `192.168.10.0/24` |
| Pela marca | Você sabe o IP, o usuário e a senha. O sistema monta o endereço e mostra uma foto de cada canal |
| Pelo endereço RTSP | Você já tem o endereço do vídeo |

Dicas que evitam problemas:

- Dê um **IP fixo** a cada câmera no roteador. Se o IP mudar, a câmera sai do ar.
- Crie no equipamento um **usuário só para o SmartGuard**, com permissão apenas de visualização.
- Use **H.264** no stream secundário, com resolução próxima de 640 × 360 e 10 a 15 quadros por segundo. Ele é usado na grade e na análise.
- Se a câmera parar depois de várias tentativas com senha errada, ela bloqueou o acesso por alguns minutos. Espere e corrija a senha.

### Experimentar sem câmera

O sistema traz um simulador. Tudo o que vem dele leva o selo **Simulação** no painel.

```bash
docker compose --profile simulacao up -d
```

Cadastre com o usuário `simulador` e sem senha, por um destes endereços:

| Endereço | O que mostra |
|---|---|
| `rtsp://simulador:8554/teste` | Padrão de teste com relógio |
| `rtsp://simulador:8554/fogo` | A foto de um incêndio com a chama animada. Serve para conferir o alerta de fogo, do painel ao celular |
| `rtsp://simulador:8554/video/NOME.mp4` | Um vídeo seu, em H.264, copiado para `config/simulador/videos` |

Para desligar: `docker compose stop simulador`.

## Gravações

Toda câmera grava o tempo todo assim que é cadastrada, por 15 dias. O que pode ser mudado:

| Onde | O que |
|---|---|
| Configurações, Armazenamento | Prazo de guarda, segundos antes e depois de cada evento, limites do disco e uso por câmera |
| Configurações, Câmeras, a câmera | Gravar o tempo todo, só eventos ou nada, stream, áudio, prazo e margens só dela |
| Gravações | Assistir por dia e horário, baixar foto, proteger um trecho e salvar em MP4 |

- **Trecho protegido** não vence e não é apagado quando o disco enche. Enquanto existir, a câmera não pode ser excluída.
- **Vídeos salvos** ficam por 90 dias. As exportações que você cria em Gravações ficam por 7 dias, tempo para baixar. Proteger o vídeo tira o prazo.
- **Áudio** vem desligado. Gravar conversas exige aviso às pessoas e tem regras próprias na lei.
- **Só eventos** guarda os últimos 10 minutos e os vídeos dos eventos. O resto não fica no disco.

Se você reinstalar o sistema usando o mesmo disco, as gravações antigas aparecem em Configurações, Armazenamento, como **gravações sem câmera**. Elas só são apagadas se você pedir.

## Inteligência artificial

Toda câmera é analisada assim que entra no ar. O sistema reconhece pessoas, veículos, motos, bicicletas e animais, acompanha o caminho de cada um e guarda uma foto de quem passou. Nada é enviado para fora do servidor.

| Onde | O que |
|---|---|
| Câmeras, a câmera | Ver quem está em cena sobre o vídeo, com a situação da análise |
| Análise | Quantas pessoas e veículos passaram por hora e por dia, com foto, trajeto e o vídeo de cada passagem |
| Configurações, Câmeras, a câmera | Ligar ou desligar, o que procurar, sensibilidade, detalhe e imagens por segundo |
| Configurações, Inteligência artificial | Ligar ou desligar tudo, modelo, equipamento, prazo das fotos e desempenho de cada câmera |

**Posição da câmera.** Onde a detecção importa, a pessoa deve ocupar pelo menos 1/4 da altura da imagem, ou 1/6 no ajuste *Detalhada*. Menor do que isso, ela pode passar sem ser vista. O teste das 1.000 fotos, com os números por tamanho, está no [ROADMAP](ROADMAP.md).

**O que esperar de cada número**

- **Passagens** contam quantas vezes alguém passou, e não quantas pessoas diferentes. Quem sai e volta é contado de novo. Não há reconhecimento facial.
- **Velocidade e distância** são aproximadas. O sistema aprende sozinho o tamanho das pessoas em cada ponto da imagem, e a medida melhora com o movimento.
- **Animais** só são contados depois que saem do lugar, porque sacos e pedras são confundidos com eles.

**Quantas câmeras o computador aguenta?** Veja em Configurações, Inteligência artificial, a *capacidade em uso*. Perto de 100%, as câmeras passam a analisar menos imagens e o painel avisa. A gravação não é afetada: ela tem prioridade sobre a análise. Para aliviar, use *Detalhe: Leve* nas câmeras de corredor e porta, ou desligue a análise onde ela não faz falta. No servidor de desenvolvimento, com 4 núcleos Xeon de 2,3 GHz, 11 câmeras com movimento constante usaram de 50% a 75% da capacidade.

### Placa de vídeo

Sem placa, a análise usa o processador. Com uma placa, use o arquivo correspondente. No `.env`:

| Placa | Linha no `.env` | Antes |
|---|---|---|
| NVIDIA | `COMPOSE_FILE=docker-compose.yml:docker-compose.nvidia.yml` | Instale o driver, [versão 580 ou mais nova](https://docs.nvidia.com/deploy/cuda-compatibility/latest/minor-version-compatibility.html), e o [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html) |
| Intel integrada, 6ª geração ou mais nova | `COMPOSE_FILE=docker-compose.yml:docker-compose.intel.yml` | Preencha `SMARTGUARD_RENDER_GROUP` com o resultado de `getent group render \| cut -d: -f3` |

Depois, `docker compose up -d --build`. O equipamento em uso aparece em Configurações, Inteligência artificial. Se a placa não responder, a análise continua no processador e o painel avisa.

> **Falta validar em placas de verdade.** O ambiente de desenvolvimento não tem placa de vídeo.

### Frigate

O [Frigate](https://docs.frigate.video/) pode fazer a análise no lugar do motor próprio. Use-o se você tem um acelerador que só ele aproveita, como o Google Coral ou o Hailo. Para os outros casos, o motor próprio acompanha o movimento com mais detalhe.

1. No `.env`, escreva `COMPOSE_PROFILES=frigate`.
2. Se usar um acelerador, ajuste `config/frigate/base.yml` seguindo os comentários do arquivo.
3. Rode `docker compose up -d`.
4. Em Configurações, Câmeras, a câmera, escolha **Quem analisa: Frigate**.

O SmartGuard escreve a configuração das câmeras, reinicia o Frigate quando o cadastro muda e guarda o que ele encontra no mesmo histórico. Cada câmera usa um motor de cada vez. A gravação continua sendo do SmartGuard, e as que usam o motor próprio não são interrompidas.

**Não abra as portas do Frigate na rede.** A tela dele não é necessária, e o SmartGuard não a expõe.

> **O que foi testado:** a ponte funcionou com o Frigate 0.11.1 de verdade. A versão instalada aqui, 0.18.4, não pôde ser baixada no ambiente de desenvolvimento: a configuração gerada foi aceita pelo validador dela, e o formato das mensagens veio do código-fonte. **Falta rodar essa versão.**

## Zonas e comportamento

Uma zona diz ao sistema o que importa em cada pedaço da imagem. Sem nenhuma zona, a câmera já percebe quem fica parado por muito tempo, quem anda de um lado para o outro e quem aparece em um horário fora do comum.

1. Abra a câmera e escolha **Zonas**, ou vá em Configurações, Zonas.
2. Escolha o tipo e toque nos cantos da área, sobre a imagem. Para fechar a área, toque no primeiro ponto. Em uma linha, toque duas vezes no último.
3. Dê um nome, que aparece nos avisos, e salve. Vale em segundos, sem reiniciar.

| Para | Use |
|---|---|
| Saber que alguém entrou no quintal ou no jardim | Zona protegida |
| Saber que alguém passou por um muro, cerca ou divisa | Linha virtual, desenhada no chão, junto ao muro |
| Vigiar quem fica diante de uma porta, portão ou janela | Zona de acesso, no chão em frente |
| Contar quem passa na calçada e notar quem volta várias vezes | Zona de observação |
| Limitar o tempo em uma recepção, corredor ou vaga | Zona de permanência |
| Diferenciar quem chega pelo caminho normal | Zona de entrada. Quem vem por ela preocupa menos |
| Notar quem entra por onde só se sai | Zona de saída |
| Não analisar a rua, uma árvore ou a casa vizinha | Zona ignorada |

**O que conta é onde estão os pés.** Desenhe a zona no chão, e não sobre a parede ou a porta.

| Onde | O que |
|---|---|
| Na zona | Horários, tempo máximo, direção permitida, sensibilidade, o que observar, nível e aviso |
| Configurações, Câmeras, a câmera | O que observar fora das zonas e em que horário |
| Configurações, Comportamento | Os limites gerais: segundos parado, voltas, passagens, câmeras percorridas, velocidade e prazo do histórico |
| Análise, Acontecimentos | Tudo o que foi percebido, com foto, vídeo e a explicação |

Dicas que evitam avisos demais:

- Em um lugar movimentado, defina **horários**. Uma calçada interessa à noite, e não às 10 da manhã.
- Comece com poucas zonas e desligue **Avisar** nas que só servem para contar.
- **Possível escalada** é experimental e nunca foi testada com uma escalada de verdade. Desligue na câmera que vê uma escada ou rampa.

## Fogo, fumaça e água

> **Isto não substitui detectores certificados.** A câmera ajuda a perceber mais cedo e mostra o que está acontecendo. Mantenha os detectores de fumaça, de gás e de incêndio, e ligue 193 em uma emergência.

Toda câmera procura fogo e fumaça assim que entra no ar. Água no chão vem desligada, porque ao ar livre cada chuva viraria um aviso.

| Onde | O que |
|---|---|
| Configurações, Câmeras, a câmera | O que procurar, com que sensibilidade e se avisa. Mostra a semelhança de cada perigo na imagem de agora |
| Configurações, Fogo, fumaça e água | Ligar ou desligar tudo, sensores físicos e em quanto tempo câmera e sensor contam como a mesma coisa |
| Câmeras, a câmera | O lugar do fogo ou da fumaça marcado sobre o vídeo ao vivo |
| Análise, Acontecimentos | Histórico com foto, vídeo e quem mais percebeu |

O que só a câmera viu aparece como **Não confirmado**. Quando um sensor físico do mesmo lugar aciona, passa a **Confirmado**.

- **Fogão, lareira e churrasqueira:** desenhe uma **zona ignorada** sobre o lugar e marque só *Fogo* e *Fumaça*. Pessoas continuam sendo vistas ali.
- **Piscina, lago e tanque:** o sistema aprende a água que já existe nos primeiros 10 minutos e só avisa de água nova. Se a câmera foi ligada com o chão molhado, desligue e ligue a busca por água depois que secar.
- **Neblina, vapor e poeira** parecem fumaça. Em lugares assim, use a sensibilidade baixa.
- O que continua igual por muito tempo no mesmo lugar passa a fazer parte da cena e para de avisar. Isso fica escrito no acontecimento.

## Sensores físicos pelo Home Assistant

O SmartGuard lê os sensores que já estão no seu [Home Assistant](https://www.home-assistant.io/), sem instalar nada nele: detectores de fumaça, calor, gás, monóxido de carbono, vazamento, inundação e temperatura. Ele só lê. Nenhum equipamento da casa é comandado.

1. No Home Assistant, crie uma conta só para o SmartGuard em **Configurações, Pessoas**, sem marcar *Administrador*. Uma conta comum basta.
2. Entre com essa conta, toque no nome dela, no canto de baixo do menu, e abra a aba **Segurança**.
3. No fim da página, em **Tokens de acesso de longa duração**, crie um token e copie o texto. Ele só aparece uma vez.
4. No SmartGuard, abra **Configurações, Home Assistant**, informe o endereço, como `http://192.168.1.10:8123`, cole o token e toque em **Conectar**.
5. Em **Configurações, Fogo, fumaça e água**, toque em **Adicionar sensor** e escolha um da lista. Diga em que ambiente ele está e qual câmera mostra o lugar.

- O token fica cifrado no servidor e não volta para o navegador. Ele vale por 10 anos. Para cancelar antes disso, apague-o na mesma página do Home Assistant.
- Com a câmera escolhida, o alerta do sensor traz a foto e o vídeo dela.
- Um sensor de **temperatura** precisa de um limite. Detectores de incêndio por calor costumam usar perto de 60 °C.
- Um sensor **sem pilha ou fora do ar** aparece como *Não responde*, no Painel e nas configurações. Ele nunca aparece como normal.
- Se o endereço do Home Assistant começa com `https://` e o certificado é seu, ligue *Aceitar certificado próprio*.

O envio dos alertas para o Home Assistant, para usar em automações, faz parte da fase 10.

### Conferir com um Home Assistant de testes

Para experimentar sem sensor nenhum, suba um Home Assistant à parte, com sensores virtuais, na mesma rede do SmartGuard:

```bash
mkdir -p /tmp/casa-de-testes && cp tests/home-assistant/configuration.yaml /tmp/casa-de-testes/
docker run -d --name casa-de-testes --network smartguard_core --network-alias casa.local \
  -p 127.0.0.1:8123:8123 -v /tmp/casa-de-testes:/config homeassistant/home-assistant:stable
```

1. Abra `http://localhost:8123` no próprio servidor, crie a conta e o token como acima.
2. No SmartGuard, use o endereço `http://casa.local:8123`.
3. Cadastre um sensor e, no Home Assistant, ligue o interruptor dele, como *Simular fumaça na cozinha*.

Para apagar tudo: `docker rm -f casa-de-testes && sudo rm -r /tmp/casa-de-testes`.

## Incidentes e nota de risco

Um **incidente** junta o que aconteceu no mesmo lugar e na mesma hora. Quem cruzou o muro, correu pelo quintal e parou diante da porta aparece uma vez só, com tudo em ordem, e gera um aviso só. Cada incidente tem uma nota de 0 a 100.

| Nota | Nível | O que fazer |
|---|---|---|
| 0 a 24 | Informativo | Só para saber |
| 25 a 49 | Atenção | Dê uma olhada quando puder |
| 50 a 74 | Suspeito | Confira logo |
| 75 a 100 | Crítico | Confira agora |

A página do incidente mostra a conta, linha por linha:

- Cada tipo de acontecimento soma os pontos dele uma vez, por mais que se repita.
- **O nível escolhido para a zona é o mínimo.** Quem entra em uma zona crítica já começa em 75.
- Somam pontos a madrugada, mais de uma câmera e mais de uma pessoa ao mesmo tempo.
- Pessoas diferentes não somam entre si. Vale a conta de quem mais preocupa.
- A possível escalada, que é experimental, não torna um incidente crítico sozinha.

| Onde | O que |
|---|---|
| Incidentes | Lista com filtros e, em cada um, o vídeo, a conta da nota e o que aconteceu, em ordem |
| Painel | O risco de agora, quantos esperam por alguém e os últimos incidentes |
| Configurações, Nota de risco | Pontos de cada acontecimento, horários, em quanto tempo juntar e por quanto tempo guardar |
| Configurações, Câmeras, a câmera | Pontos a mais ou a menos nos incidentes daquela câmera |

**Confira e responda.** O número ao lado de *Incidentes* mostra quantos ninguém olhou ainda. Na página, toque em uma das respostas:

- **Aconteceu de verdade:** os vídeos ficam guardados por um ano.
- **Era algo normal** ou **O sistema se enganou:** o aviso sai da tela e os vídeos voltam ao prazo comum. Se a mesma pessoa fizer algo mais grave depois, o incidente volta para a lista. Outra pessoa abre um incidente novo.

Dicas:

- **Loja ou portaria com movimento de dia:** crie um horário com pontos negativos.
- **Um acontecimento que só serve para contar:** deixe o peso dele em zero. Ele continua em Análise, mas não abre incidente.
- **Um cofre ou uma entrada dos fundos:** some pontos naquela câmera.

## Alertas no celular

Cada incidente suspeito ou crítico vira uma mensagem, com a foto marcada, a câmera, o horário e a nota. O vídeo chega logo depois, em resposta a ela. O sistema também avisa quando uma câmera fica sem imagem, o disco enche ou o servidor volta de uma queda.

O Telegram é gratuito e leva cinco minutos. O WhatsApp exige uma conta de empresa na Meta e é pago. Dá para usar os dois.

### Telegram

1. No Telegram, procure por **@BotFather**, o que tem o selo azul de verificado, e toque em **Iniciar**.
2. Envie `/newbot`. Dê um nome, como *Alarme de casa*, e depois um endereço, que precisa terminar em `bot`.
3. Ele responde com o **token**: um número, dois-pontos e uma sequência de letras. Copie inteiro.
4. No SmartGuard, abra **Configurações, Telegram**, cole o token e toque em **Conectar**.
5. Em **Configurações, Alertas**, toque em **Acrescentar**. No celular de quem vai receber, aponte a câmera para o código da tela e toque em **Iniciar**.
6. Cadastre e toque em **Testar**.

- Quem tem o token controla o robô. Aqui ele fica cifrado e não volta para o navegador. Se alguém mais o viu, envie `/revoke` ao @BotFather.
- Use um robô só para o SmartGuard. Dois programas no mesmo robô disputam as respostas.
- O robô só conversa com quem está no cadastro. Um desconhecido que o encontrar não fica sabendo de nada.
- **Grupo da família:** no cadastro, use *Pôr o robô em um grupo*. Os botões de resposta vêm desligados, porque valeriam para qualquer pessoa do grupo.

Cada alerta traz botões: **Aconteceu de verdade**, **Era algo normal**, **Foi engano** e **Silenciar por 1 hora**. A resposta vale como a conferência feita no painel e fica registrada com o nome de quem tocou. Fogo, fumaça e gás avisam mesmo com a conversa silenciada.

### WhatsApp

Usa a API oficial da Meta, com um número só para os alertas. Não é o aplicativo do seu celular: use de preferência um número que não esteja em uso nele.

1. Em [developers.facebook.com](https://developers.facebook.com/), crie um aplicativo para empresas e acrescente o **WhatsApp** a ele.
2. No aplicativo, abra **WhatsApp, Configuração da API**. Anote a **identificação do número de telefone** e a **identificação da conta do WhatsApp Business**. São números compridos, e nenhum deles é o telefone.
3. Em [business.facebook.com](https://business.facebook.com/), nas configurações da empresa, abra **Usuários do sistema** e crie um. Dê a ele acesso ao aplicativo e à conta do WhatsApp.
4. Gere um token para esse usuário, sem data de vencimento, com as permissões `whatsapp_business_messaging` e `whatsapp_business_management`. O token da página do passo 2 vence em um dia.
5. No SmartGuard, abra **Configurações, WhatsApp**, cole os três valores e toque em **Conectar**.
6. Toque em **Pedir a aprovação** dos modelos de mensagem. A resposta costuma vir em minutos.
7. Em **Configurações, Alertas**, acrescente quem recebe, com o código do país no número, e toque em **Testar**.

- **Sem os modelos aprovados, o alerta só chega a quem escreveu para o número nas últimas 24 horas.** É uma regra do WhatsApp, e a API aceita a mensagem mesmo assim. Por isso o painel diz *Aceita pelo WhatsApp*, e nunca *entregue*.
- A Meta cobra pelas mensagens, e o preço depende do país. Confira no painel dela antes de começar.
- O número de testes da Meta é gratuito e envia para até cinco telefones, cadastrados lá.
- Os textos dos botões da Meta mudam com frequência. Se algum não estiver onde o guia diz, procure pelo nome em inglês: *API Setup*, *Phone number ID*, *WhatsApp Business Account ID*, *System users*.

### Quem recebe o quê

Cada pessoa tem as próprias escolhas: a partir de que nível, de quais câmeras, que tipos de acontecimento, em que horários, com foto e com vídeo.

- **Só de noite:** escolha os horários. Os críticos continuam chegando a qualquer hora, a não ser que você desligue isso. Fogo, fumaça e gás não seguem horário.
- **Mensagens demais:** suba o nível para *Crítico* ou tire câmeras de movimento. Cada pessoa recebe no máximo 30 por hora. Passando disso, só os críticos chegam.
- **Um incidente que continua** avisa de novo depois de 10 minutos, 20, 40 e assim por diante, até alguém conferir.
- **Atalho para o painel:** em *Regras para todos*, preencha o endereço do painel. Ele precisa abrir no celular de quem recebe: em casa, o do servidor na rede. De fora, só com VPN.

**Sem internet, nada se perde.** As mensagens esperam e saem quando ela volta. Depois de horas fora do ar, chega um resumo no lugar de dezenas de alertas velhos. O registro do que foi enviado, e do que não foi, fica em **Configurações, Alertas**.

> **As fotos e os vídeos dos alertas saem da sua rede** e passam pelos servidores do Telegram ou da Meta. Para mandar só texto, desligue *Mandar a foto* e *Mandar o vídeo* no cadastro da pessoa.

### Experimentar sem conta

O simulador traz um Telegram e um WhatsApp de mentira, com uma página que mostra os celulares.

1. No arquivo `.env`, tire o `#` de `SMARTGUARD_TELEGRAM_URL` e `SMARTGUARD_WHATSAPP_URL`.
2. Suba de novo: `docker compose --profile simulacao up -d`
3. Abra `http://localhost:8090` no próprio servidor. De outro computador, antes disso: `ssh -L 8090:localhost:8090 USUARIO@IP-DO-SERVIDOR`
4. Conecte no painel com os dados que aparecem em `docker compose logs celulares`. A página dos celulares explica como começar uma conversa e deixa tocar nos botões.

Enquanto os endereços forem esses, o painel diz *Ambiente de testes* e cada mensagem leva o selo **Simulação**. Para voltar ao normal, ponha o `#` de volta e suba de novo.

## Configurações do arquivo `.env`

| Variável | Para que serve | Padrão |
|---|---|---|
| `SMARTGUARD_SECRET_KEY` | Protege senhas de câmeras e tokens guardados. **Guarde uma cópia:** sem ela um backup não abre essas senhas | obrigatória |
| `POSTGRES_PASSWORD` | Senha interna do banco | obrigatória |
| `MQTT_PASSWORD` | Senha interna da mensageria | obrigatória |
| `MQTT_HA_PASSWORD` | Senha que você digita no Home Assistant, com o usuário `homeassistant` | obrigatória |
| `SMARTGUARD_SETUP_CODE` | Código do primeiro acesso, se quiser escolher | gerado |
| `SMARTGUARD_TIMEZONE` | Fuso inicial. Depois se muda pelo painel | `America/Sao_Paulo` |
| `SMARTGUARD_HOSTNAMES` | Endereços do painel incluídos no certificado, separados por vírgula | vazio |
| `SMARTGUARD_DATA_PATH` | Pasta das gravações, de preferência em outro disco | volume do Docker |
| `SMARTGUARD_HTTP_PORT`, `SMARTGUARD_HTTPS_PORT` | Portas do painel | `80`, `443` |
| `SMARTGUARD_MQTT_PORT` | Porta usada pelo Home Assistant | `1883` |
| `SMARTGUARD_MODELS` | Modelos de IA preparados na instalação. Ver [models/README.md](../models/README.md) | `yolo26n` |
| `COMPOSE_FILE`, `SMARTGUARD_RENDER_GROUP` | Placa de vídeo na análise | só o processador |
| `COMPOSE_PROFILES`, `SMARTGUARD_FRIGATE_SHM` | Frigate como motor alternativo e a memória compartilhada dele | desligado, `512mb` |
| `SMARTGUARD_SIMULATOR_PASSWORD`, `SMARTGUARD_SIMULATOR_VIDEOS` | Senha e pasta de vídeos do simulador, que só sobe quando pedido | sem senha, `config/simulador/videos` |
| `SMARTGUARD_TELEGRAM_URL`, `SMARTGUARD_WHATSAPP_URL` | Para onde vão os alertas. Só mudam para experimentar sem conta | os endereços oficiais |
| `SMARTGUARD_PHONES_PORT` | Página dos celulares de mentira do simulador | `127.0.0.1:8090` |
| `SMARTGUARD_LOG_LEVEL` | `DEBUG`, `INFO`, `WARNING` ou `ERROR` | `INFO` |

Ao usar uma pasta própria em `SMARTGUARD_DATA_PATH`, entregue-a ao usuário do sistema: `sudo chown -R 10001:10001 /caminho/da/pasta`. Monte o disco de gravações antes de subir o sistema.

## Acesso ao painel

| Situação | O que fazer |
|---|---|
| Esqueci a senha e há outro administrador | Ele cria uma senha provisória em Configurações, aba Usuários |
| Ninguém consegue entrar | `docker compose exec api python -m backend.cli reset-password USUARIO` |
| Muitas tentativas erradas | A espera aparece na tela e termina sozinha em até 15 minutos |

## Problemas comuns

| Sintoma | Causa provável | Solução |
|---|---|---|
| `Preencha POSTGRES_PASSWORD no arquivo .env` | O `.env` não foi preenchido | Refaça o passo 3 |
| `port is already allocated` | Outro programa usa a porta 80 ou 443 | Mude `SMARTGUARD_HTTP_PORT` e `SMARTGUARD_HTTPS_PORT` |
| `Sem permissão para gravar em /data` | A pasta de gravações é de outro usuário | Rode o `chown` indicado acima |
| "O disco está cheio e a gravação parou" | Outro programa ocupou o disco, ou há muitos vídeos protegidos | Libere espaço. A gravação volta sozinha |
| "O disco chegou ao limite" | O prazo de guarda não cabe no disco | Diminua o prazo ou a taxa da câmera, ou use um disco maior |
| "O sistema está iniciando" | A API ainda está subindo ou parou | Aguarde 20 s e veja `docker compose ps` e `docker compose logs api` |

### Câmeras

| O painel mostra | O que verificar |
|---|---|
| Usuário ou senha incorretos | Teste a mesma conta no aplicativo do fabricante. Em Hikvision e Intelbras, o usuário ONVIF pode ser separado |
| O equipamento recusou a conexão | O RTSP está desligado ou em outra porta |
| Este endereço de vídeo não existe nele | Marca, canal ou caminho errado |
| Nenhum equipamento neste endereço | IP mudou, câmera sem energia ou cabo solto |
| Limite de acessos | O equipamento já tem conexões demais. Feche outros programas que usam a câmera |
| "Este navegador não abre H.265" | Troque o stream secundário para H.264 na câmera. A gravação funciona do mesmo jeito e pode ser baixada em MP4 |
| Sem gravar | O motivo aparece ao lado. Uma câmera sem conexão volta a gravar sozinha |

### Análise

| O painel mostra | O que verificar |
|---|---|
| Analisando menos imagens | O computador não dá conta. Use *Detalhe: Leve*, menos imagens por segundo ou desligue a análise em algumas câmeras |
| Esperando a imagem | A câmera está fora do ar. A análise volta sozinha |
| Sem analisar | O motivo aparece ao lado. Modelo ausente ou com defeito: refaça `docker compose up -d --build` |
| O Frigate não está respondendo | Ele leva cerca de um minuto para ligar. Depois disso, veja `docker compose logs frigate` |
| "Esta câmera envia imagens fora de ordem" | Desligue os quadros B na câmera. Com eles, o vídeo ao vivo fica alguns segundos atrasado |
| Pessoas longe não são vistas | Use *Detalhe: Detalhada* ou *Sensibilidade: Alta*, ou aproxime a câmera |
| Avisos demais de uma zona | Diminua a sensibilidade dela, defina horários ou aumente o tempo máximo |
| Uma zona que nunca avisa | Veja se ela está ligada e dentro do horário, e se foi desenhada no chão |
| Um incidente com nota alta demais, ou baixa demais | A página dele mostra de onde vieram os pontos. Mude o nível da zona, o peso do acontecimento ou o ajuste da câmera |

### Ambiente e sensores

| O painel mostra | O que verificar |
|---|---|
| O modelo que reconhece fogo, fumaça e água não está instalado | Refaça `docker compose up -d --build` |
| Um fogão, uma lareira ou uma luz gera avisos | Desenhe uma zona ignorada sobre o lugar, com *Fogo* marcado |
| O Home Assistant recusou o token | Ele foi apagado ou copiado pela metade. Crie outro. O SmartGuard não insiste, para a conta não ser bloqueada |
| O computador respondeu, mas não há Home Assistant nesta porta | A porta mais comum é a 8123. Ele também pode estar reiniciando |
| Não responde, em um sensor | Pilha, alcance do rádio ou equipamento fora do ar. Veja o mesmo sensor no Home Assistant |
| Não existe mais no Home Assistant | O item foi renomeado ou excluído lá. Exclua o sensor aqui e cadastre o novo |
| Um sensor não aparece na lista | No Home Assistant, ele precisa ter a classe de dispositivo certa: fumaça, calor, gás, monóxido de carbono, umidade ou temperatura |

### Alertas

| O painel mostra | O que verificar |
|---|---|
| O Telegram recusou o token | Ele foi copiado pela metade ou trocado no @BotFather. Copie de novo |
| Outro programa está usando este robô | Os alertas continuam saindo, mas os botões não respondem. Crie um robô só para o SmartGuard |
| Esta pessoa bloqueou o robô | Ela precisa desbloquear a conversa e tocar em *Iniciar* |
| O WhatsApp recusou o token | O token de um dia venceu, ou falta permissão. Crie o de usuário do sistema |
| Aceita pelo WhatsApp, mas não chegou | Falta aprovar os modelos, ou o telefone não está na lista do número de testes |
| Um modelo recusado | O motivo aparece embaixo dele. Os textos estão em *Ver o texto*, para criar à mão no painel da Meta |
| Sem contato com o Telegram ou com o WhatsApp | A internet do servidor caiu. As mensagens esperam na fila |
| Ninguém recebe, e tudo parece certo | Veja em *Mensagens* se algo saiu, e no cadastro o nível, as câmeras e os horários |

**Não abra as portas das câmeras nem do painel no roteador.** Para acesso de fora de casa use uma VPN. O guia faz parte da fase 11.
