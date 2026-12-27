# Instalação

## No celular

1. **[Baixe o aplicativo](https://github.com/Douglaslopes24/Smart-AC-Universal/releases/latest/download/smart-ac-universal.apk)**. O link leva sempre à versão mais nova.
2. Toque no arquivo baixado. Na primeira vez, o Android pergunta se o navegador pode instalar aplicativos: ligue a permissão, volte e toque em **Instalar**. O Play Protect pode sugerir verificar o aplicativo, porque ele não veio da loja. Aceite e continue.
3. Abra e escolha a marca do ar. Se o celular tem infravermelho, ele já aparece pronto.

Precisa de Android 7 ou mais novo, com o Android System WebView atualizado.

**Atualizar**: o aplicativo consulta o GitHub uma vez por dia e avisa na tela inicial. Baixe e instale por cima; aparelhos e ajustes continuam. Quem prefere não consultar desliga em **Ajustes**, **Avisar quando sair versão nova**.

Se o Android disser que o aplicativo **não foi instalado** ou que há **conflito de pacote**, há no celular um APK de teste, com outra assinatura. Exporte uma cópia em **Ajustes**, **Cópia de segurança**, desinstale e instale de novo.

### Se o Android barrar

Desde 30 de setembro de 2026, no Brasil, o Google exige que quem publica aplicativos se registre. Segundo a [página do Google](https://developer.android.com/developer-verification/guides/faq?hl=pt-br), por enquanto a regra vale para as lojas participantes, e um APK baixado direto ainda não é afetado. Em 2027 ela deve valer para todos. Este projeto ainda não está registrado.

Quando a regra chegar, há três caminhos:

- **Liberar no celular**: nas opções do desenvolvedor, permitir aplicativos de desenvolvedores não verificados. É feito uma vez, com reinício e um dia de espera.
- **Instalar por cabo**: `adb install smart-ac-universal.apk` não passa por essa regra.
- **Registrar o aplicativo**: a [conta de distribuição limitada](https://developer.android.com/developer-verification/guides/limited-distribution) do Google é gratuita, não pede documento e serve para poucos aparelhos. O registro usa o nome `br.smartac.universal` e a chave de assinatura descrita abaixo.

## Gerar o APK no computador

Precisa de Node 22.18 ou mais novo, JDK 17 ou 21 e o Android SDK 36 (o Android Studio instala). Se o SDK não for encontrado, defina `ANDROID_HOME`.

```sh
npm ci
npm run android:apk
# android/app/build/outputs/apk/debug/app-debug.apk
adb install -r android/app/build/outputs/apk/debug/app-debug.apk
```

### APK de lançamento

O Android só instala uma versão por cima da outra se as duas tiverem a mesma assinatura. A chave fica fora do repositório; aqui está apenas a impressão digital do certificado, em [`android/certificado.sha256`](../android/certificado.sha256), para o GitHub recusar uma chave trocada.

Para o GitHub assinar sozinho, crie o segredo **CHAVE_ANDROID** em **Settings**, **Secrets and variables**, **Actions**. O valor é uma linha só: a senha, um espaço e o arquivo `.p12` em base64.

Para publicar uma versão nova:

1. Aumente `version` no `package.json` e conte as novidades em [`docs/NOVIDADES.md`](NOVIDADES.md).
2. Envie para `main`. Depois dos testes no emulador, o lançamento sai publicado e os celulares recebem o aviso.

Só o `main` publica. Sem o segredo, a versão fica como rascunho, com o APK sem assinatura, e nada muda para quem usa. Depois de criar o segredo, rode o fluxo de novo em **Actions**, **Re-run all jobs**.

Para assinar no computador, crie `android/keystore.properties`, que o git ignora, e rode `npm run android:assets && cd android && ./gradlew assembleRelease`:

```properties
storeFile=smartac.p12
storePassword=...
keyAlias=smartac
keyPassword=...
```

Quem montar a própria versão, com outra chave, precisa trocar o `applicationId` ou desinstalar a versão daqui antes. Uma chave nova se cria assim:

```sh
keytool -genkeypair -keystore android/smartac.p12 -storetype PKCS12 -alias smartac -keyalg RSA -keysize 3072 -validity 14600
```

## Versão web

`npm run build` gera `dist/`, que qualquer servidor de arquivos entrega. O navegador não alcança UDP, Bluetooth da ponte nem infravermelho; fora da casa virtual, só o Home Assistant funciona. Se a página for servida por https, o Home Assistant também precisa de https.

Para uma cópia que saia antes do APK, `VITE_SEM_APK=1 npm run build` tira o link de baixar da tela de instalação.

## Emissores

- **Broadlink RM3, RM4 Mini ou Pro**: configure o Wi-Fi no aplicativo da Broadlink e desligue nele a opção *Bloquear dispositivo*.
- **Ponte ESP32**: [montagem e gravação](../firmware/esp32-ir-bridge/README.md).
- **Tasmota IR**: precisa da versão `tasmota32-ir` ou `tasmota-ir`, que tem o comando `IRHVAC`.

## Home Assistant

1. No Home Assistant: seu perfil, **Segurança**, **Tokens de acesso de longa duração**, **Criar token**.
2. No aplicativo: **Ajustes**, **Home Assistant**. Informe o endereço (por exemplo `http://homeassistant.local:8123`) e o token.

## Recompilar o motor infravermelho

Só é necessário para trocar a versão da IRremoteESP8266. Com o Emscripten instalado: `native/irengine/build.sh`, depois `npm run catalog` e `npm test`.
