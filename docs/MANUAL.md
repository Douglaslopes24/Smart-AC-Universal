# Manual do usuário

## Adicionar um ar-condicionado

**Início**, **Adicionar aparelho**. Escolha o caminho:

| Situação | Caminho |
|---|---|
| Daikin ou Gree com Wi-Fi, Broadlink ou ponte na rede | **Procurar na rede** |
| Você sabe a marca e o código do controle ou do aparelho | **Escolher marca e modelo** |
| Só sabe a marca | **Não sei o modelo**: o aplicativo envia "ligar" com um código por vez e você diz quando o ar responder |
| Tem o controle original e um emissor que capta sinais | **Aprender o controle original** |
| O ar já está no Home Assistant | **Trazer do Home Assistant** |

Para infravermelho é preciso um **emissor**. Se o seu celular tiver infravermelho, ele entra sozinho na lista como **Este celular**: escolha a marca e o modelo, aponte o topo do celular para o ar e use, sem acessório. A maioria dos celulares não tem; o aplicativo pergunta ao Android e avisa. Nesse caso, Broadlink, ponte ESP32 ou Tasmota fazem o mesmo papel, desde que tenham visão direta do ar.

O celular só emite, não capta: para aprender um controle é preciso Broadlink ou ESP32.

## Entender o estado

| | Significa |
|---|---|
| **Confirmado** | O ar ou o Home Assistant respondeu com o estado atual |
| **Estimado** | O comando saiu, mas o canal não tem resposta. Se alguém usar o controle original, o aplicativo não fica sabendo |
| **Desconhecido** | Não há informação, ou a conexão caiu |

Toque na faixa do estado para ver detalhes, **corrigir** o que o aplicativo mostra sem enviar nada ou **reenviar tudo**.

## Usar o controle

- **Controle original** segue a disposição de teclas da marca. **Moderno** usa um seletor circular e botões grandes. Os dois mostram só as funções que o modelo tem.
- Toques rápidos na temperatura viram um único envio com o valor final.
- **Timer** programa ligar ou desligar uma vez.
- **Siga-me** reenvia a temperatura medida por um sensor (Home Assistant ou Broadlink RM4) aos modelos que aceitam.

## Personalizar

No controle, toque no ícone de ajustes: nome, ambiente, desenho, cor, fundo (cor do modo, neutro ou foto), temperatura ao ligar, atalhos, ordem e visibilidade dos botões, emissor e associação ao Home Assistant.

Ao associar um aparelho ao Home Assistant, o canal anterior vira **reserva** e é usado se o principal falhar.

## Automações

Uma vez ou por dias da semana: ligar, desligar ou só ajustar (modo, temperatura, ventilação, eco). No Android rodam com o aplicativo fechado e sem internet. O celular precisa estar ligado e, para Wi-Fi, na rede da casa. Se um horário único passar com o celular desligado por mais de 15 minutos, a ação é marcada como perdida em vez de rodar fora de hora.

Alguns fabricantes encerram aplicativos em segundo plano. Se uma automação falhar, tire o Smart AC da economia de bateria.

## Histórico

Data, aparelho, comando, temperatura antes e depois, resultado, canal e se houve confirmação. Dá para filtrar, exportar em CSV e apagar. Guarda os registros mais recentes.

## Casa virtual

**Ajustes**, **Abrir casa virtual**. Sete aparelhos simulados que falam os protocolos reais. Em **Casa virtual** você vê o que o aparelho "de verdade" está fazendo, usa o controle original dele, tira da tomada e provoca falhas. Nada sai para equipamentos reais, e uma faixa no topo lembra disso.

## Problemas comuns

| Sintoma | O que verificar |
|---|---|
| O ar não reage ao infravermelho | Emissor apontado para o ar, sem obstáculo; teste outro código em **Não sei o modelo** |
| O ar liga quando deveria desligar | Alguns controles usam a mesma tecla para as duas coisas. Toque no estado e corrija |
| Nada aparece na busca | Celular no mesmo Wi-Fi, sem rede de convidados nem isolamento entre aparelhos |
| Broadlink recusa | Desligue *Bloquear dispositivo* no aplicativo da Broadlink |
| Home Assistant recusa o token | Crie outro token; o antigo pode ter sido apagado |

## Privacidade e segurança

- Senhas e tokens são cifrados com AES-GCM. No Android, a chave fica no Android Keystore. No navegador, a chave não pode ser exportada, mas a proteção depende do próprio navegador.
- Senhas não aparecem na tela depois de salvas, nem no histórico, nem na cópia de segurança.
- Fora da rede da casa, o aplicativo só aceita https.
- A busca na rede só começa quando você autoriza, e só pergunta quem está lá: não tenta senhas nem entra em aparelhos.

## Limites

- **Nenhum aparelho físico foi testado até agora.** Modelos marcados *Conferido com sinais reais* foram comparados com capturas de terceiros; *Citado na documentação* ainda depende de teste.
- Samsung, LG, Midea, Electrolux e outros com Wi-Fi que dependem da nuvem do fabricante não têm controle local direto. Use o Home Assistant ou o infravermelho.
- Infravermelho nunca confirma. Nenhum aplicativo consegue saber, só por ele, se o ar obedeceu.
- Bluetooth serve para a ponte ESP32. Não há protocolo público para comandar ares diretamente por Bluetooth.
- O Home Assistant foi testado contra um servidor simulado que segue a API pública.
- Os desenhos dos controles seguem a disposição das teclas dos originais por família, não a foto exata de cada modelo.
