# Plano de fases do SmartGuard AI

Cada fase é tratada como um projeto separado. Uma fase só termina quando os testes passam, os defeitos encontrados foram corrigidos e este documento foi atualizado.

## Como ler o estado de cada item

| Estado | Significado |
|---|---|
| **Testado** | Executado de verdade, com o serviço real e prova registrada |
| **Simulado** | Executado contra um substituto identificado (vídeo no lugar de câmera, servidor local no lugar do Telegram) |
| **Pronto, falta validar** | Código completo, sem como testar neste ambiente |
| **Experimental** | Funciona, mas a precisão ainda não foi medida o suficiente para confiar sozinho |
| **Pendente** | Ainda não feito |

## Situação das fases

| Fase | Assunto | Situação |
|---|---|---|
| 1 | Infraestrutura, Docker, banco e backend | **Concluída** |
| 2 | Câmeras, RTSP, ONVIF e visualização | **Concluída com vídeo simulado** |
| 3 | Gravação contínua e de eventos | **Concluída com vídeo simulado** |
| 4 | Detecção e rastreamento | **Concluída com vídeo real de vigilância, sem placa de vídeo** |
| 5 | Zonas inteligentes e comportamento | **Concluída, menos a manipulação de portas e fechaduras** |
| 6 | Fogo, fumaça e água | **Concluída com vídeo real e sensores simulados** |
| 7 | Motor de risco e incidentes | **Concluída com vídeo simulado, menos o peso da manipulação de portas** |
| 8 | Telegram e WhatsApp | **Concluída com servidores de teste, falta uma conta real** |
| 9 | Dashboard e interface completa | **Concluída no Chrome, falta validar no iPhone e no Firefox** |
| 10 | Home Assistant | Pendente |
| 11 | Segurança, otimização e instalador | Pendente |

## O que cada fase precisa provar para terminar

1. **Infraestrutura:** a pilha sobe com um comando, o administrador é criado pelo navegador, o painel mostra métricas reais e tudo volta sozinho após reinício.
2. **Câmeras:** cadastrar, testar, ver ao vivo, detectar queda e reconectar sem intervenção.
3. **Gravação:** achar e reproduzir um horário, gerar clipe com 15 s antes e 45 s depois, apagar o que venceu e nunca apagar o que está protegido.
4. **Detecção:** detectar e rastrear pessoas em vídeo real de vigilância, com medição de desempenho por câmera.
5. **Comportamento:** cada comportamento tem teste automático de caso positivo e de caso negativo.
6. **Ambiental:** taxa de acerto e de falso alarme medidas e publicadas.
7. **Risco:** cada nota tem explicação completa e o mesmo evento não soma duas vezes.
8. **Notificações:** nenhuma mensagem perdida com a internet fora e nenhuma duplicada.
9. **Interface:** todas as telas funcionam em celular, tablet e computador, sem botão sem função.
10. **Home Assistant:** entidades aparecem sozinhas em um Home Assistant real.
11. **Entrega:** instalação em máquina limpa, backup restaurado com sucesso e queda de energia simulada.

## Fase 1: infraestrutura, Docker, banco e backend

| Item | Estado | Prova |
|---|---|---|
| Docker Compose com todos os serviços | Testado | Oito serviços no ar em 8 s, do zero |
| API com verificação de saúde | Testado | `/api/health/live` e `/api/health/ready` |
| Banco com migrations | Testado | Subida, descida e comparação com os modelos em PostgreSQL real |
| Eventos em tempo real | Testado | WebSocket com permissão por perfil, reconexão após queda do Redis |
| Assistente de primeiro acesso | Testado | Navegador real, com código errado e código certo |
| Login, sessões e permissões | Testado | Bloqueio por tentativas, CSRF, último administrador protegido |
| Logs e auditoria | Testado | Senhas removidas dos logs, auditoria visível no painel |
| Métricas reais do servidor | Testado | CPU, memória, disco e rede. GPU: leitura pronta, **falta validar** em máquina com NVIDIA |
| Primeira tela do painel | Testado | Computador, tablet e celular, sem erro no navegador |
| HTTPS | Testado | Autoridade e certificado criados na instalação, TLS 1.2 e 1.3 |
| Recuperação após falhas | Testado | Cada serviço morto com `kill -9`: volta em 1 a 16 s. Queda de tudo ao mesmo tempo: 17 s |

Testes: 49 no backend, 12 no painel, 6 de ponta a ponta no navegador e 8 cenários de queda.

## Fase 2: câmeras, RTSP, ONVIF e visualização

Não havia câmera nem gravador reais neste ambiente. Os testes usaram um vídeo real de vigilância retransmitido por RTSP com usuário e senha, e um gravador ONVIF simulado. **Falta validar com equipamentos físicos**, principalmente os endereços de cada marca.

| Item | Estado | Prova |
|---|---|---|
| Cadastro por endereço RTSP | Simulado | Navegador real: senha errada, senha certa, foto do teste, câmera salva e vídeo andando |
| Cadastro pela marca (DVR, NVR e câmera IP) | Simulado | Seis marcas. Foto de cada canal antes de salvar. Troca de IP e senha em um lugar só |
| Busca na rede com ONVIF | Simulado | Multicast e varredura por faixa. Funciona com relógio e IP errados no equipamento |
| Teste de conexão | Simulado | Resolução, quadros por segundo e taxa medidos, com o motivo da falha em palavras |
| Vídeo ao vivo | Simulado | Quadros contados no navegador em computador, tablet e celular |
| Principal e secundário | Simulado | Grade usa o secundário, a tela da câmera usa o principal, com troca manual |
| Câmera fora do ar e volta | Simulado | Equipamento desligado e religado: aviso na tela, histórico e vídeo voltam sozinhos |
| Ambientes, ordem, renomear, excluir, desativar | Testado | API e navegador |
| Senhas de câmera criptografadas | Testado | Nenhuma resposta, auditoria ou log contém a senha |
| Acesso ao vídeo protegido | Testado | Sem sessão, sem permissão ou vindo de outro site: recusado |
| Simulador incluído | Testado | `docker compose --profile simulacao up -d`, com selo "Simulação" no painel |
| Vídeo H.265 no navegador | Pronto, falta validar | Depende do aparelho. Sem suporte, o painel troca de stream ou mostra fotos |
| Configuração de IA por câmera | Testado | Feita na fase 4 |

Testes: 104 no backend, 17 no painel, 11 de ponta a ponta no navegador e 10 cenários de queda.

## Fase 3: gravação contínua e de eventos

Provas feitas com 11 câmeras simuladas gravando ao mesmo tempo. **Falta validar com câmeras físicas** e em operação por vários dias.

| Item | Estado | Prova |
|---|---|---|
| Gravação contínua sem recodificar | Simulado | 11 câmeras, cerca de 0,5% de um núcleo e 52 MB de memória por câmera |
| Organização por câmera, dia e hora | Testado | Índice refeito só com a lista de arquivos, depois de apagado |
| Reprodução e busca por horário | Testado | Navegador real: horário digitado, linha do tempo, teclado, quadro a quadro, 0,25x a 8x. A imagem abre em 0,3 s |
| Falhas na gravação visíveis | Testado | O trecho sem imagem aparece na linha do tempo e o relógio continua certo depois dele |
| Prazo de guarda e exclusão automática | Testado | Prazo geral e por câmera. O que está protegido fica |
| Proteção de evidências | Testado | Trecho protegido não vence, não é reciclado e impede excluir a câmera |
| Vídeo com 15 s antes e 45 s depois | Testado | Margens conferidas quadro a quadro pelo brilho da imagem. Ajuste geral e por câmera |
| Foto, miniatura e metadados | Testado | Resolução, duração, trechos faltantes e soma SHA-256 em cada vídeo |
| Exportação em MP4 | Testado | Até 6 horas por arquivo. H.264 e H.265 |
| Disco cheio | Testado | Disco real de 40 MB enchido até zero: recicla o mais antigo, para antes de afetar o banco, avisa e volta sozinho |
| Gravações sem câmera no cadastro | Testado | Sobram ao reinstalar no mesmo disco. O painel mostra o tamanho e oferece excluir |
| Continuar gravando sem banco e sem Redis | Testado | Os dois reiniciados juntos: nenhuma imagem perdida |
| Reinício do gravador | Testado | 55 partidas seguidas: no máximo 3,4 s sem imagem |
| Troca de versão sem parar de gravar | Testado | Dois gravadores ao mesmo tempo durante a troca: nenhum buraco. O comando de atualização entra na fase 11 |
| Uso real por vários dias | Pronto, falta validar | Depende de instalação com câmeras físicas |

Testes: 180 no backend, 35 no painel, 19 de ponta a ponta no navegador e 11 cenários de queda. Queda de tudo ao mesmo tempo: 18 s.

### Limites conhecidos

- O horário de cada quadro é o da chegada no servidor, porque o relógio das câmeras costuma errar. Em câmeras que usam quadros B, o movimento pode ficar menos suave na reprodução. Desligue essa opção na câmera (em geral, perfil *Baseline* ou *Main* sem quadros B).
- Um vídeo salvo começa no quadro-chave anterior ao horário pedido. A margem antes do evento pode ficar maior, no máximo pelo intervalo entre quadros-chave da câmera.
- MJPEG é convertido para H.264, o que gasta processador. Prefira H.264 ou H.265 na câmera.
- Nem todo navegador abre H.265. A gravação é feita do mesmo jeito e pode ser baixada em MP4.

## Fase 4: detecção e rastreamento

Provas feitas com vídeos reais de vigilância de acervos públicos (PETS 2009 e MEVA), com fotos do conjunto COCO e com 11 câmeras simuladas ao mesmo tempo. **Falta validar com câmeras físicas**, à noite, com chuva e em placas de vídeo.

| Item | Estado | Prova |
|---|---|---|
| Detecção de pessoas com YOLO | Testado | 1.000 fotos públicas: precisão 52,0 no sistema e 52,2 no modelo original (mAP 50-95) |
| Veículos, motos, bicicletas, animais, bolsas e malas | Testado | As mesmas fotos, 15 tipos de objeto: 42,8 no sistema e 44,1 no modelo original |
| Rastreamento com ByteTrack | Testado | Cruzamento movimentado do PETS 2009, com 80 segundos: 25 trajetos. Quem fica muito tempo escondido recebe outro número |
| Trajeto, direção e velocidade aproximada | Testado | Pessoas andando: mediana de 1,0 m/s no MEVA e 1,4 m/s no PETS. 2% das medidas acima de 3 m/s |
| Tempo em cena e tempo parado | Testado | Teste automático com objetos parados, andando e escondidos |
| Histórico no banco, com foto e trajeto | Testado | Reinício no meio da cena: nada duplicado e ninguém preso como "em cena" |
| Caixas sobre o vídeo ao vivo | Testado | Posição comparada com a imagem do navegador: erro de 2% a 6% da largura da caixa |
| Página Análise: por hora, por dia e por câmera | Testado | Navegador real, com foto, trajeto e o vídeo de cada passagem |
| Pessoas na linha do tempo das gravações | Testado | Marcas e salto de pessoa em pessoa |
| Ajustes por câmera e gerais | Testado | Valem em segundos, sem reiniciar. O painel mostra o desempenho de cada câmera |
| IA separada da API e da gravação | Testado | 12 câmeras com a IA em 100%: nenhuma imagem deixou de ser gravada |
| Desempenho medido por câmera | Testado | 11 câmeras movimentadas em 4 núcleos: 4,9 de 5 imagens por segundo, 40 a 60 ms cada |
| Processador antigo, sem AVX2 | Simulado | Mesmos resultados em um processador emulado sem AVX |
| Placa NVIDIA e placa Intel | Pronto, falta validar | Sem placa neste ambiente. Sem ela, o sistema volta ao processador e avisa |
| Modelos maiores (`yolo26s`, `yolo26m`) | Pronto, falta validar | O endereço de download estava bloqueado |
| Frigate como motor alternativo | Parcial | Ponte testada com o Frigate 0.11.1 de verdade. Configuração aceita pelo validador do 0.18.4, que **falta executar** |

Testes: 351 no backend (9 deles com o modelo real), 63 no painel, 24 de ponta a ponta no navegador e 12 cenários de queda. Queda de tudo ao mesmo tempo: 20 s.

### Limites conhecidos

- **Quem está longe pode não ser visto.** Em fotos isoladas do COCO, onde muita gente está atrás de outras, o ajuste normal achou 84% das pessoas com mais de 1/4 da altura da imagem, 49% das que tinham de 1/6 a 1/4 e cerca de 20% das que tinham de 1/18 a 1/9. Em vídeo há várias chances por segundo e o acerto é maior: no MEVA, com pessoas muito longe, o sistema achou 70% do tempo anotado à mão, e 91% no ajuste *Detalhada*.
- **Passagens não são pessoas.** Quem sai e volta, ou fica muito tempo escondido, é contado de novo.
- **Velocidade e distância são estimativas.** Dependem de a câmera ver pessoas inteiras por algum tempo.
- **Animais** só aparecem depois que se movem. Um animal que nunca sai do lugar não é contado.
- O desempenho foi medido em um servidor Xeon. Em um mini PC comum o número será outro: o painel mostra o real.

## Fase 5: zonas inteligentes e comportamento

Provas feitas de três jeitos: trajetos calculados para uma câmera imaginária de altura e inclinação conhecidas, 41 minutos de vídeo real de vigilância (MEVA e PETS 2009, com 220 pessoas rastreadas) e câmeras simuladas com o sistema inteiro ligado. **Falta validar com câmeras físicas** e com situações encenadas no local.

| Item | Estado | Prova |
|---|---|---|
| Editor visual de zonas e linhas | Testado | Navegador real: mouse, toque e teclado, em computador, tablet e celular |
| Oito tipos de zona | Testado | Cada tipo com casos em que avisa e casos em que não pode avisar |
| Horário, direção, sensibilidade, tempo, objetos, nível e aviso por zona | Testado | Inclui horário que passa da meia-noite |
| Zonas guardadas no banco | Testado | Todos os serviços derrubados ao mesmo tempo: zonas e acontecimentos continuam |
| Entrada em área restrita | Testado | Aviso em cerca de 2 s. Quem só pisa na borda não conta |
| Cruzamento de perímetro | Testado | Vídeo real: 19 de 22 cruzamentos marcados à mão foram vistos |
| Corrida em área restrita | Testado | Vídeo real: achou as 2 corridas que existem e nenhuma em quem andava. Acelerado 3 vezes: 16 de 20 pessoas |
| Permanência em zona, diante de um acesso e parada longa | Testado | Vídeo real: paradas de 5 a 15 s, 8 de 8 vistas. De 1 a 7 minutos, 3 de 3 |
| Vai e vem e aproximações repetidas | Testado | Trajetos calculados e vídeo real |
| Passagens repetidas, com contagem e intervalo | Testado, com limite | Compara a roupa, sem reconhecer rosto. Números abaixo |
| Circulação por várias áreas | Testado | Dentro da mesma câmera. Entre câmeras, na fase 7 |
| Aproximação de veículo | Testado | Veículo que chega e para. Quem só passa não conta |
| Movimento fora do comum | Testado | Compara com o histórico de pelo menos 14 dias. Testado com histórico criado para o teste |
| Detecção, suspeita e confirmação separadas | Testado | O estágio aparece em cada acontecimento, com a medida que levou a ele |
| Foto, vídeo e explicação em cada acontecimento | Testado | Câmera simulada: vídeo com 15 s antes e 45 s depois, aberto no instante certo |
| Aviso na hora, em qualquer página do painel | Testado | Navegador real. Avisos iguais se juntam e não cobrem botões |
| Quedas do serviço e do banco | Testado | Morto em 6 pontos diferentes do trabalho: nada perdido e nada repetido |
| Possível escalada | Experimental | Percebe quem sobe ou desce no mesmo lugar. Nenhum alarme falso nos vídeos reais em que pôde medir (3 de 9). **Nunca foi testada com uma escalada de verdade** |
| Manipulação de porta, portão ou fechadura | **Pendente** | Exige um modelo que acompanhe as mãos e vídeo para medir o acerto |

Testes: 756 no backend (9 deles com o modelo real), 113 no painel, 30 de ponta a ponta no navegador e 13 cenários de queda. Queda de tudo ao mesmo tempo: 21 s.

### Limites conhecidos

- **O que conta é onde estão os pés.** Desenhe a zona no chão, e não sobre a parede ou a porta. Com as pernas escondidas, o sistema calcula onde os pés estariam.
- **Ninguém sabe para onde a pessoa olha.** "Pessoa observando portão, janela ou porta" é medida como alguém parado diante dele.
- **Passagens repetidas podem juntar pessoas diferentes.** Roupas parecidas confundem, e o painel avisa que pode não ser a mesma pessoa. Em simulações com pessoas reais, a terceira passagem foi notada em 61% dos casos em uma rua vazia e em 36% com oito estranhos passando junto. Em 40 minutos de vídeo movimentado, com 18 zonas, houve 2 avisos errados.
- **Duas pessoas coladas podem ser vistas como uma.** Em um banco cheio, uma espera longa apareceu dividida em pedaços.
- **Velocidade e distância são estimativas** e só ficam boas depois que a câmera viu algumas pessoas de corpo inteiro.
- **Escalada** só é procurada em câmeras baixas ou pouco inclinadas, até cerca de 5 metros de altura, depois que elas aprendem o tamanho das pessoas. Desligue onde houver escada ou rampa que sobe em direção à câmera.
- Objetos confundidos com pessoas pelo detector, como uma placa na calçada, também geram acontecimentos. Use uma zona ignorada.

## Fase 6: fogo, fumaça e água

O modelo foi treinado para este projeto com 36 mil fotos públicas e medido com vídeos que ele nunca viu: pessoas acendendo e apagando fogo, incêndios, enchentes e 4 horas de 24 câmeras de vigilância. Os sensores foram lidos de um Home Assistant de verdade, com sensores virtuais. **Falta validar com as câmeras do local e com um detector físico.** Este módulo não substitui detectores certificados.

| Item | Estado | Prova |
|---|---|---|
| Detecção visual de fogo | Testado, com limite | Sensibilidade normal: avisou em 58% dos vídeos amadores e em 25% dos de 10 segundos. Alarme falso em 4 de 726 vídeos e em nenhuma das 4 horas de vigilância |
| Detecção visual de fumaça | Testado, com limite | Avisou em 7 de 13 vídeos. Alarme falso em 3 de 87 e em nenhuma das 4 horas de vigilância |
| Acúmulo de água | Testado, com limite | Avisou em 20 de 49 vídeos. Alarme falso em 3 de 679. Vem desligado |
| Persistência e redução de falsos positivos | Testado | Cartaz com fogo, farol que cruza a imagem, lareira acesa há tempo, pessoa na frente de algo laranja e piscina: nenhum vira alerta |
| Lugar do fogo, da fumaça ou da água na imagem | Testado | Marcado sobre o vídeo ao vivo e sobre a foto |
| Sensores físicos pelo Home Assistant | Simulado | Home Assistant 2026.12 de verdade com sensores virtuais: fumaça, calor, gás, monóxido, temperatura, vazamento e inundação |
| Sensor sem pilha ou sem notícia | Testado | Aparece como "Não responde". Nunca como normal |
| Confirmação cruzada entre câmera e sensor | Testado | Só um sensor confirma. Duas câmeras não confirmam uma à outra |
| Alerta prioritário com foto e vídeo | Testado | Do fogo na imagem ao aviso na tela, com o modelo de verdade e uma câmera simulada |
| Quedas do serviço, do Home Assistant e do banco | Testado | O que estava acontecendo continua, sem repetir o aviso |

Os números completos, com a margem de cada um e o que confunde o modelo, estão em [models/README.md](../models/README.md).

### Limites conhecidos

- **A câmera deixa passar parte dos fogos.** A sensibilidade "muita" acha mais (79% e 52%) e também se engana mais. Ajuste por câmera.
- **O que só a câmera viu fica como "não confirmado"**, mesmo quando o nível é crítico.
- **Fogo que já estava aceso quando a câmera foi ligada avisa uma vez** e, depois de meia hora no mesmo lugar, vira parte da cena.
- **Água ao ar livre avisa em dia de chuva.** Ligue só onde o chão deve estar sempre seco.
- Luminária, pôr do sol, luzes ao longe, neblina, vapor, neve e piso polido podem enganar. Uma zona ignorada resolve.
- Cada sensor novo do Home Assistant precisa ser cadastrado uma vez, com o lugar onde está.

## Fase 7: motor de risco e incidentes

Provas feitas com acontecimentos criados para os testes, com a fila real do motor e com câmeras simuladas. **Falta validar com câmeras físicas** se os pesos iniciais combinam com a rotina do local. Por isso todos podem ser mudados no painel.

| Item | Estado | Prova |
|---|---|---|
| Nota de 0 a 100 e os quatro níveis | Testado | Cada tipo de acontecimento tem peso, e os limites 25, 50 e 75 são conferidos um a um |
| Explicação de cada nota | Testado | As linhas somam exatamente a nota, inclusive nos limites de 0 e 100 |
| O mesmo evento nunca soma duas vezes | Testado | Serviço morto em 3 pontos do trabalho e mensagens relidas: a nota não muda |
| Correlação por pessoa, câmera, ambiente e horário | Testado | Casos que se juntam e casos que não podem se juntar |
| Câmera e sensor no mesmo incidente | Testado | Fumaça na câmera e detector do mesmo ambiente viram um incidente só |
| Pesos, horários e ajuste por câmera pelo painel | Testado | Valem para o próximo acontecimento, sem reiniciar |
| Histórico da nota | Testado | Cada mudança com o horário e o motivo |
| Conferência por uma pessoa | Testado | Aconteceu, era normal ou engano, com nome e hora. 24 conferências ao mesmo tempo que o motor, sem travar |
| Guarda mais longa do que é importante | Testado | Crítico ou confirmado: 365 dias para o incidente e os vídeos. Um vídeo dividido com outro incidente importante fica |
| Um aviso por incidente no painel | Testado | Toca de novo só se o nível subir |
| Circulação por várias câmeras | Simulado | Segue por exclusão quem está sozinho, sem comparar rosto nem roupa. **Só foi testada com trajetos calculados** |
| Peso da manipulação de porta ou fechadura | **Pendente** | Depende do reconhecimento desse gesto, que ainda não existe (fase 5) |

### Limites conhecidos

- **Os pesos iniciais são um ponto de partida**, e não uma medida de perigo. Confira os incidentes da primeira semana e ajuste o que avisa demais.
- **Com mais de uma pessoa por perto, o caminho entre câmeras não é ligado.** O sistema prefere não dizer nada a confundir duas pessoas.
- Um incidente com muitas pessoas mostra a conta da pessoa de maior nota, e não a soma de todas.

## Fase 8: Telegram e WhatsApp

Os dois canais falam com as contas oficiais. **Não havia conta nem acesso ao Telegram e à Meta neste ambiente**, então todas as provas usam dois servidores locais que imitam os oficiais, com as mesmas recusas e os mesmos limites. O painel e as próprias mensagens dizem "ambiente de testes" sempre que isso acontece.

| Item | Estado | Prova |
|---|---|---|
| Robô do Telegram configurado pelo painel | Simulado | Token guardado com criptografia e nunca devolvido ao navegador |
| Cadastro lendo um código no celular | Simulado | A pessoa ou o grupo aparece no painel assim que toca em Iniciar |
| Mensagem com foto e depois o vídeo | Simulado | A pessoa aparece contornada na foto. Vídeo convertido para abrir em qualquer celular |
| Botões: aconteceu, era normal, foi engano e silenciar | Simulado | A resposta entra no histórico com o nome, e todas as conversas mostram a conclusão. Botão falsificado é recusado |
| WhatsApp Business Cloud API | Simulado | Número, conta, foto, vídeo, modelos criados e usados depois de aprovados |
| Escolha por pessoa | Testado | Nível, tipos, câmeras, horários, avisos do sistema, foto e vídeo |
| Fila, novas tentativas e nenhuma duplicada | Simulado | Internet cortada, serviço morto no meio do envio, limite do Telegram, pessoa que bloqueou o robô |
| Resumo depois de horas sem internet | Simulado | Mais de 3 alertas com mais de 30 minutos viram uma mensagem |
| Avisos de câmera sem imagem, disco, serviços e queda de energia | Testado | Câmeras que caem juntas geram uma mensagem só |
| Registro dos envios, com o motivo das falhas | Testado | Página Alertas, com filtro e "tentar de novo" |
| Confirmação de entrega no WhatsApp | **Não existe** | Só chega por um endereço público na internet, que este sistema não abre. O painel diz "aceita pelo WhatsApp" |

### Limites conhecidos

- **Uma queda no instante exato entre enviar e anotar pode repetir uma mensagem.** Nunca perde.
- **No WhatsApp, quem nunca escreveu para o número só recebe modelos aprovados pela Meta.** O painel cria os modelos e acompanha a aprovação. A Meta cobra pelas mensagens.
- **Os alertas dependem da internet.** Sem ela, o painel na rede local continua avisando.
- A foto e o vídeo saem do local e passam pelos servidores do Telegram ou da Meta.

## Fase 9: painel inicial e interface completa

As telas nasceram junto com cada fase. Esta juntou o que faltava, o painel inicial completo e a análise de padrões, e conferiu tudo de uma vez: cada página aberta em três tamanhos de tela e nos dois temas, e cada botão clicado em um navegador de verdade.

| Item | Estado | Prova |
|---|---|---|
| Painel inicial | Testado | Câmeras no ar e fora, pessoas, acontecimentos do dia, risco, processador, memória, placa de vídeo, disco e gravação. Os números vêm do servidor |
| "Precisa de você" | Testado | Câmera fora do ar, disco, serviço parado, alerta que não saiu e incidente para conferir, do mais grave ao menos grave, cada um com o caminho para resolver |
| Câmeras | Testado | Grade por ambiente, tela cheia, seleção, acontecimentos, histórico e ajustes de cada uma. Na grade, a câmera com algo acontecendo fica contornada |
| Avisos na tela cheia | Testado | Quem deixa as câmeras em um monitor de parede também é avisado |
| Movimento | Testado | Por hora, dia e tipo, com tabela e comparação entre câmeras |
| Padrões | Testado | Horários de maior movimento por dia da semana, tempo de permanência e quem foi e voltou |
| Incidentes, gravações e configurações | Testado | Feitos nas fases 3 a 8 e conferidos de novo aqui |
| Celular, tablet e computador | Testado | 29 páginas em 3 tamanhos e 2 temas: nada cortado e nenhum erro no navegador |
| Acessibilidade | Testado | As mesmas 174 telas e as janelas que elas abrem, sem falha na verificação automática da WCAG 2.2 nível AA |
| Nenhum botão sem função | Testado | 394 botões clicados, 10 janelas e 64 ligações. Uma página nova sem teste faz a conferência falhar |
| Segurança e Backup nas configurações | **Pendente** | Fazem parte da fase 11 |

### Limites conhecidos

- **Só o Chrome foi testado.** O vídeo ao vivo no iPhone e no Firefox usa caminhos próprios, que estão prontos e ainda não foram validados.
- **A verificação automática de acessibilidade acha só parte dos problemas.** Falta o teste de uma pessoa que use leitor de tela.
- As horas de maior movimento ficam mais confiáveis com algumas semanas de uso. Com poucos dias, a tela diz quantos contou.
