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
| 2 | Câmeras, RTSP, ONVIF e visualização | Pendente |
| 3 | Gravação contínua e de eventos | Pendente |
| 4 | Detecção e rastreamento | Pendente |
| 5 | Zonas inteligentes e comportamento | Pendente |
| 6 | Fogo, fumaça e água | Pendente |
| 7 | Motor de risco e incidentes | Pendente |
| 8 | Telegram e WhatsApp | Pendente |
| 9 | Dashboard e interface completa | Pendente |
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
