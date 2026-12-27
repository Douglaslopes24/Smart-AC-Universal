package br.smartac.universal

import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.webkit.JavascriptInterface
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import org.json.JSONObject
import java.io.ByteArrayInputStream
import java.util.concurrent.Executors

/** A página do aplicativo e a ponte entre ela e o Android. Só carrega os arquivos que vieram no APK. */
@SuppressLint("SetJavaScriptEnabled")
class Page(private val context: Context, activity: MainActivity? = null) {
    val view = WebView(context)
    /** Chamado quando a automação em segundo plano termina. */
    var done: (() -> Unit)? = null
    /** view.post só roda com a página numa janela; em segundo plano não há janela. */
    private val main = Handler(Looper.getMainLooper())
    private val pool = Executors.newCachedThreadPool()
    private val bridge = Bridge(context.applicationContext, activity, ::emit) { main.post { done?.invoke() } }
    private var alive = true

    init {
        view.settings.apply { javaScriptEnabled = true; domStorageEnabled = true; allowFileAccess = false; allowContentAccess = false; setGeolocationEnabled(false); setSupportMultipleWindows(false); textZoom = 100 }
        userAgent = view.settings.userAgentString.orEmpty()
        WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG)
        view.addJavascriptInterface(this, "SmartACNative")
        view.webViewClient = object : WebViewClient() {
            override fun shouldInterceptRequest(v: WebView, r: WebResourceRequest) = asset(r.url)
            override fun shouldOverrideUrlLoading(v: WebView, r: WebResourceRequest): Boolean {
                if (isOurs(r.url)) return false
                if (activity != null && r.url.scheme == "https") runCatching { activity.startActivity(Intent(Intent.ACTION_VIEW, r.url)) }
                return true
            }
        }
    }

    fun load(hash: String = "") = view.loadUrl("$ORIGIN/index.html" + if (hash.isEmpty()) "" else "#$hash")

    fun destroy() { alive = false; bridge.close(); pool.shutdownNow(); view.removeJavascriptInterface("SmartACNative"); view.stopLoading(); view.destroy() }

    /** Entrega o alarme à página aberta; ela responde se está no modo que cuida de automações. */
    fun alarm(id: String, handled: (Boolean) -> Unit) = offer("alarm", JSONObject().put("id", id), handled)
    /** O gesto de voltar fecha primeiro o painel aberto na página, se houver um. */
    fun back(handled: (Boolean) -> Unit) = offer("back", JSONObject(), handled)
    /** Avisa a página e recebe de volta se alguém lá atendeu. */
    private fun offer(name: String, json: JSONObject, handled: (Boolean) -> Unit) = view.evaluateJavascript(script("window.__smartacEvent", name, json)) { handled(it == "true") }

    /** O sistema trocou entre claro e escuro. O navegador interno antigo não conta isso à página. */
    fun night(on: Boolean) = emit("night", JSONObject().put("on", on))

    @JavascriptInterface
    fun call(id: Int, method: String, args: String) {
        if (!alive) return
        pool.execute {
            val (ok, json) = try { true to (bridge.run(method, JSONObject(args)) ?: "null").toString() } catch (e: BridgeError) { false to error(e.code, e.message) } catch (e: SecurityException) { false to error("auth", "Falta uma permissão do Android") } catch (e: Exception) { false to error("protocol", "Falha no Android: ${e.javaClass.simpleName}") }
            eval("window.__smartac && window.__smartac($id, $ok, ${JSONObject.quote(json)})")
        }
    }
    private fun error(code: String, message: String?) = JSONObject().put("code", code).put("message", message ?: "Falha").toString()
    private fun emit(name: String, json: JSONObject) = eval(script("window.__smartacEvent", name, json))
    private fun script(fn: String, name: String, json: JSONObject) = "$fn ? $fn(${JSONObject.quote(name)}, ${JSONObject.quote(json.toString())}) : false"
    private fun eval(js: String) { main.post { if (alive) view.evaluateJavascript(js, null) } }

    private fun asset(url: Uri): WebResourceResponse? {
        if (!isOurs(url)) return blocked() // a página nunca busca nada fora do APK; WebSocket não passa por aqui
        val path = (url.path ?: "/").trimStart('/').ifEmpty { "index.html" }
        if (path.contains("..")) return blocked()
        return try {
            WebResourceResponse(typeOf(path), if (typeOf(path).startsWith("text") || path.endsWith("js")) "utf-8" else null, 200, "OK", mapOf("Content-Security-Policy" to csp, "Cache-Control" to "no-cache", "X-Content-Type-Options" to "nosniff"), context.assets.open("www/$path"))
        } catch (_: java.io.IOException) { blocked() }
    }
    private fun blocked() = WebResourceResponse("text/plain", "utf-8", 404, "Not Found", emptyMap(), ByteArrayInputStream(ByteArray(0)))

    companion object {
        /** http, e não https: de uma página https o navegador proibiria o WebSocket sem TLS do Home Assistant local. localhost conta como contexto seguro. */
        const val ORIGIN = "http://localhost"
        private val csp by lazy { "default-src 'none'; script-src 'self' ${if (chrome() < 97) "'unsafe-eval'" else "'wasm-unsafe-eval'"}; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; connect-src 'self' ws: wss:; base-uri 'none'; form-action 'none'" }
        /** Antes do Chrome 97, WebAssembly só roda com 'unsafe-eval'. */
        fun chrome() = Regex("Chrome/(\\d+)").find(userAgent)?.groupValues?.get(1)?.toIntOrNull() ?: 0
        private var userAgent = ""
        fun isOurs(u: Uri) = u.scheme == "http" && u.host == "localhost" && (u.port == -1 || u.port == 80)
        fun typeOf(path: String) = when (path.substringAfterLast('.')) { "html" -> "text/html"; "js", "mjs" -> "text/javascript"; "css" -> "text/css"; "svg" -> "image/svg+xml"; "woff2" -> "font/woff2"; "json" -> "application/json"; "wasm" -> "application/wasm"; "png" -> "image/png"; else -> "application/octet-stream" }
        val label: String get() = "${Build.MANUFACTURER.replaceFirstChar(Char::uppercase)} ${Build.MODEL}, Android ${Build.VERSION.RELEASE}"
    }
}
