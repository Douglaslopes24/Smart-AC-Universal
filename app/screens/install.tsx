import { APK_OUT, APK_URL, app, REPO_URL, VERSION } from '../app.ts'
import { Icon } from '../ui/icons.tsx'
import { Page } from '../ui/kit.tsx'
import { APK_QR } from '../ui/qr.ts'

const onPhone = () => /Android/i.test(navigator.userAgent)
/** Passo a passo do aplicativo Android. */
export const Install = () => (
  <Page title="Instalar no Android" back={app.mode === 'sim' ? 'inicio' : 'ajustes'}>
    <div class="prose">
      <p class="lead">Grátis, sem conta e sem anúncios. É o aplicativo que usa o infravermelho do celular e fala com os aparelhos da sua rede.</p>
      {APK_OUT && !onPhone() && <div class="scan"><svg viewBox={`-3 -3 ${APK_QR.size + 6} ${APK_QR.size + 6}`} role="img" aria-label="Código QR para baixar o aplicativo"><rect x="-3" y="-3" width={APK_QR.size + 6} height={APK_QR.size + 6} rx="3" fill="#fff" /><path d={APK_QR.path} fill="#04150f" /></svg><p>No computador? Aponte a câmera do celular para o código e o arquivo baixa direto nele.</p></div>}
      <ol class="steps">
        <li><h3>Baixe</h3>{APK_OUT ? <><p>O arquivo é o smart-ac-universal.apk, sempre na versão mais nova.</p><a class="btn" href={APK_URL}><Icon n="download" size={20} />Baixar o aplicativo</a></> : <p>A versão {VERSION} ainda não foi publicada no GitHub. O botão de baixar aparece aqui quando ela sair.</p>}</li>
        <li><h3>Permita e instale</h3><p>Toque no arquivo baixado. Na primeira vez, o Android pergunta se o navegador pode instalar aplicativos: ligue a permissão, volte e toque em Instalar. O Play Protect pode sugerir verificar o aplicativo, porque ele não veio da loja. Aceite e continue.</p></li>
        <li><h3>Escolha a marca do ar</h3><p>Se o celular tem infravermelho, ele já aparece pronto. Aponte para o aparelho e teste.</p></li>
      </ol>
      <h2>Se o Android barrar</h2>
      <p>Desde setembro de 2026, o Google exige registro de quem publica aplicativos no Brasil. Por enquanto a regra vale para as lojas participantes, e não para um arquivo baixado direto. Em 2027 ela deve alcançar todos os aplicativos.</p>
      <p>Quando isso acontecer, dá para liberar a instalação uma única vez nas opções do desenvolvedor, com um dia de espera. <a href="https://developer.android.com/developer-verification/guides/faq?hl=pt-br">Regra explicada pelo Google</a>.</p>
      <h2>iPhone</h2><p>Ainda não há versão para iPhone, que também não emite infravermelho.</p>
      <p><a href={REPO_URL}>Código-fonte no GitHub</a></p>
    </div>
  </Page>
)
