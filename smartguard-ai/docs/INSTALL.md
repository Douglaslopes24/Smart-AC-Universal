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

Cadastre pelo endereço `rtsp://simulador:8554/teste`, com o usuário `simulador` e sem senha. Para usar um vídeo seu, copie um arquivo MP4 em H.264 para `config/simulador/videos` e use `rtsp://simulador:8554/video/NOME.mp4`. Para desligar: `docker compose stop simulador`.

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
| `SMARTGUARD_SIMULATOR_PASSWORD`, `SMARTGUARD_SIMULATOR_VIDEOS` | Senha e pasta de vídeos do simulador, que só sobe quando pedido | sem senha, `config/simulador/videos` |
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

**Não abra as portas das câmeras nem do painel no roteador.** Para acesso de fora de casa use uma VPN. O guia faz parte da fase 11.
