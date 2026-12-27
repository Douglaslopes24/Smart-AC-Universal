# Smart AC Universal

Controle universal de ar-condicionado para Android e navegador: infravermelho, Wi-Fi local, Bluetooth e Home Assistant, com os controles desenhados na disposição dos originais e o estado do aparelho sempre visível.

![Escolha da marca, controle resfriando, controle aquecendo e lista de aparelhos no tema claro](docs/telas.webp)

## Baixar para Android

**[smart-ac-universal.apk](https://github.com/Douglaslopes24/Smart-AC-Universal/releases/latest/download/smart-ac-universal.apk)**, sempre na versão mais nova. Toque no arquivo baixado, permita a instalação e escolha a marca do ar. [Passo a passo](docs/INSTALACAO.md).

## O que ele faz

- **1001 modelos de 171 marcas**, em 65 protocolos e 232 conjuntos de sinais gravados.
- **Diz o que sabe e o que não sabe.** Todo estado aparece como *Confirmado* (o aparelho respondeu), *Estimado* (o sinal saiu, sem resposta) ou *Desconhecido*.
- **Sem conta, sem servidor, sem coleta de dados.** Tudo roda no celular. Por conta própria, ele só consulta a internet para saber se há versão nova, no GitHub, e dá para desligar.
- **Casa virtual** para experimentar e testar sem equipamento.

| | Android | Navegador |
|---|---|---|
| Infravermelho do celular (se ele tiver) | sim | não |
| Broadlink RM, ponte ESP32, Tasmota IR | sim | não |
| Daikin e Gree por Wi-Fi local | sim | não |
| Home Assistant | sim | sim, se o servidor aceitar a origem da página |
| Automações com o aplicativo fechado | sim | não |
| Casa virtual | sim | sim |

## Documentos

- [Instalação, atualização e geração do APK](docs/INSTALACAO.md)
- [Novidades desta versão](docs/NOVIDADES.md)
- [Manual do usuário](docs/MANUAL.md)
- [Adicionar marcas, modelos, protocolos e emissores](docs/MODELOS.md)
- [Plano técnico e arquitetura](docs/PLANO_TECNICO.md)
- [Ponte infravermelha ESP32](firmware/esp32-ir-bridge/README.md)

## Rodar o código

```sh
npm ci
npm run dev        # abre a casa virtual no navegador
npm test           # protocolos, rede, sincronização, base de modelos
npm run build && npm run test:e2e   # botões e telas, no navegador
```

## O que ainda não foi verificado

Os protocolos foram conferidos com sinais de referência e contra bibliotecas independentes (python-broadlink, greeclimate e pydaikin). **Nenhum aparelho físico foi usado até agora**, nem um servidor Home Assistant real. Veja a lista completa em [Limites](docs/MANUAL.md#limites).

## Licença

LGPL-2.1 ou posterior. Componentes de terceiros em [NOTICE](NOTICE). As marcas citadas pertencem aos seus donos; o projeto não tem vínculo com nenhuma delas.
