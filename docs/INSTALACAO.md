# Instalação

## APK pronto, pelo GitHub

Cada envio de código roda o fluxo **Testes, APK e firmware**. No GitHub, abra **Actions**, escolha a execução mais recente e baixe `smart-ac-universal-apk`. Dentro do zip está `app-debug.apk`: copie para o celular, toque nele e permita instalar de fonte desconhecida.

Esse APK é de teste, assinado com uma chave que muda a cada máquina. Para atualizar sem desinstalar, gere um APK próprio de lançamento.

Requisitos: Android 7 ou mais novo, com o Android System WebView atualizado.

## Gerar o APK no computador

Precisa de Node 22.18 ou mais novo, JDK 17 ou 21 e o Android SDK 36 (o Android Studio instala). Se o SDK não for encontrado, defina `ANDROID_HOME`.

```sh
npm ci
npm run android:apk
# android/app/build/outputs/apk/debug/app-debug.apk
adb install -r android/app/build/outputs/apk/debug/app-debug.apk
```

### APK de lançamento

```sh
keytool -genkeypair -v -keystore android/smartac.jks -alias smartac -keyalg RSA -keysize 3072 -validity 10000
```

Crie `android/keystore.properties`, que o git ignora:

```properties
storeFile=smartac.jks
storePassword=...
keyAlias=smartac
keyPassword=...
```

Depois: `npm run android:assets && cd android && ./gradlew assembleRelease`. Guarde o arquivo `.jks`: sem ele não há como atualizar o aplicativo instalado.

## Versão web

`npm run build` gera `dist/`, que qualquer servidor de arquivos entrega. O navegador não alcança UDP, Bluetooth da ponte nem infravermelho; fora da casa virtual, só o Home Assistant funciona. Se a página for servida por https, o Home Assistant também precisa de https.

## Emissores

- **Broadlink RM3, RM4 Mini ou Pro**: configure o Wi-Fi no aplicativo da Broadlink e desligue nele a opção *Bloquear dispositivo*.
- **Ponte ESP32**: [montagem e gravação](../firmware/esp32-ir-bridge/README.md).
- **Tasmota IR**: precisa da versão `tasmota32-ir` ou `tasmota-ir`, que tem o comando `IRHVAC`.

## Home Assistant

1. No Home Assistant: seu perfil, **Segurança**, **Tokens de acesso de longa duração**, **Criar token**.
2. No aplicativo: **Ajustes**, **Home Assistant**. Informe o endereço (por exemplo `http://homeassistant.local:8123`) e o token.

## Recompilar o motor infravermelho

Só é necessário para trocar a versão da IRremoteESP8266. Com o Emscripten instalado: `native/irengine/build.sh`, depois `npm run catalog` e `npm test`.
