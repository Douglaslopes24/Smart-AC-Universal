# Ponte infravermelha para ESP32

Um ESP32, um LED infravermelho e, para aprender controles, um receptor de 38 kHz.

| Peça | Ligação |
|---|---|
| ESP32 DevKit ou ESP32-C3 | alimentado por USB, 5 V |
| LED infravermelho 940 nm + transistor NPN (2N2222) | GPIO 4 → resistor de 1 kΩ → base; emissor no GND; coletor no cátodo do LED; ânodo do LED → resistor de 33 Ω → 5 V |
| Receptor VS1838B ou TSOP38238 | OUT no GPIO 14 (GPIO 5 no C3), VCC em 3,3 V, GND |

Não ligue o LED direto no pino: a corrente é pequena demais para atravessar a sala e pode danificar o ESP32.

## Gravar

1. Instale o [PlatformIO](https://platformio.org/install/cli).
2. Nesta pasta: `pio run -e esp32 -t upload` (ou `-e esp32c3`).
3. `pio device monitor` mostra o Wi-Fi de configuração e a senha dele.
4. Conecte o celular a esse Wi-Fi, abra `http://192.168.4.1`, informe a rede da casa e crie a senha da ponte.
5. No aplicativo: **Procurar aparelhos**. A ponte aparece por Wi-Fi e por Bluetooth.

Segurar o botão BOOT por 6 segundos apaga tudo e volta ao passo 3.

## Segurança

A senha da ponte fica gravada só como resumo SHA-256 com sal; cinco erros bloqueiam por 30 segundos. A senha do Wi-Fi precisa ficar no ESP32 para ele se conectar: quem tiver a placa na mão pode extraí-la, a não ser que você ative a criptografia de flash do ESP-IDF. O tráfego por HTTP e Bluetooth não é cifrado; use a ponte só na rede da casa.
