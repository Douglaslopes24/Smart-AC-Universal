# Plano técnico — Smart AC Universal

## 1. Decisões de arquitetura

| Decisão | Escolha | Por quê |
|---|---|---|
| Núcleo | TypeScript puro, sem dependência de tela nem de Android | Os mesmos módulos rodam no APK, no navegador e nos testes. |
| Protocolos IR | A própria **IRremoteESP8266** compilada para WebAssembly | Usa os codificadores e decodificadores originais, já testados pela comunidade, em vez de uma reescrita sujeita a erro. |
| Interface | Preact + CSS, desenhada a partir de *layouts* em JSON | Um controle novo é um arquivo de dados, não código novo. |
| Android | Casca nativa em Kotlin, sem bibliotecas de terceiros | Expõe só o que a web não alcança: emissor IR, UDP, HTTP local, BLE, Keystore e alarmes. |
| Banco de modelos | JSON versionado + pacote de atualização com SHA-256 | Novos modelos chegam sem recompilar o aplicativo. |
| Simulação | "Casa virtual" que fala os protocolos reais | O pulso IR gerado é decodificado de volta; UDP, HTTP e WebSocket passam pelo mesmo código de produção. |
| Distribuição | APK assinado nos lançamentos do GitHub, com link fixo e aviso de versão nova | Instala sem loja nem conta. A chave de assinatura fica fora do repositório. |

## 2. Módulos

```
app/      interface (telas, controles, animações)
core/
  state/          modelo de estado e nível de confiança (confirmado, estimado, desconhecido)
  ir/             motor de protocolos: WASM, códigos aprendidos, conjuntos SmartIR
  emitters/       emissores IR: celular, Broadlink, ESP32, Tasmota
  wifi/           aparelhos com API local: Daikin, Gree
  bluetooth/      ponte BLE
  homeassistant/  cliente WebSocket e associação de entidades
  discovery/      mDNS, SSDP e sondas por fabricante
  devices/        gerenciador de aparelhos (une tudo acima)
  history/        histórico de comandos
  automation/     agenda local
  catalog/        fabricantes, modelos, layouts e atualização
  security/       cofre de credenciais
  storage/        IndexedDB / memória
  platform/       contrato com o hardware: Android, navegador, simulação
  sim/            aparelhos virtuais
data/     banco de fabricantes, modelos e layouts
native/   motor IR em C++ → WebAssembly
android/  aplicativo Android
firmware/ ponte ESP32 (IR + Wi-Fi + Bluetooth)
```

Regra de dependência: `app → devices → (ir | emitters | wifi | bluetooth | homeassistant) → platform`.
Nenhum módulo de comunicação conhece a interface nem outro módulo de comunicação.

## 3. Confiança do estado

| Canal | Resultado do envio | Estado exibido |
|---|---|---|
| IR do celular, Broadlink, ESP32, Tasmota | O emissor aceitou o comando | **Estimado**: ninguém sabe se o aparelho recebeu |
| Daikin e Gree por Wi-Fi | Leitura de volta igual ao pedido | **Confirmado** |
| Home Assistant | Evento `state_changed` da entidade | **Confirmado**, exceto se a entidade tiver `assumed_state` (então **estimado**) |
| Qualquer um | Falha ou tempo esgotado | O estado anterior volta; sem leitura possível, **desconhecido** |

O Broadlink responde "ok", mas esse ok é do emissor, não do ar-condicionado. Por isso nunca vira "confirmado".

## 4. Etapas

1. Motor IR em WASM e extração automática das funções de cada protocolo.
2. Banco de fabricantes e modelos gerado a partir de fontes citadas.
3. Núcleo: estado, emissores, Wi-Fi, Home Assistant, descoberta, automação, histórico, cofre.
4. Casa virtual e testes automatizados.
5. Interface e layouts dos controles.
6. Casca Android, firmware ESP32 e compilação do APK.
7. Manual, instalação e guia para adicionar modelos.

## 5. Limites conhecidos

- Emissor IR no celular existe em poucos aparelhos; o app consulta o hardware antes de oferecer a opção.
- Midea, LG, Samsung e outros usam nuvem própria. O caminho suportado para eles por Wi-Fi é o Home Assistant.
- "Documentado" quer dizer que a fonte cita o modelo, não que nós o testamos.
