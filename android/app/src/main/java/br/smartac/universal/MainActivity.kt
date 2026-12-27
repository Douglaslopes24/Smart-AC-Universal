package br.smartac.universal

import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.view.Gravity
import android.view.ViewGroup
import android.view.WindowInsets
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.widget.Button
import android.widget.FrameLayout
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.TimeUnit

/** Janela única: uma WebView com a interface. Toda a lógica está no núcleo em TypeScript. */
class MainActivity : Activity() {
    private lateinit var own: Page
    private var chooser: ValueCallback<Array<Uri>>? = null
    private val permission = ArrayBlockingQueue<Boolean>(1)
    private val document = ArrayBlockingQueue<List<Uri>>(1)

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        own = Page(this, this)
        page = own
        own.view.setBackgroundColor(Color.TRANSPARENT)
        own.view.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(v: WebView, callback: ValueCallback<Array<Uri>>, p: FileChooserParams): Boolean {
                chooser?.onReceiveValue(null); chooser = callback
                return runCatching { @Suppress("DEPRECATION") startActivityForResult(p.createIntent(), PICK) }.onFailure { chooser = null }.isSuccess
            }
        }
        val frame = FrameLayout(this).apply { setBackgroundColor(getColor(R.color.ground)); addView(own.view, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT) }
        // Desde o Android 15 a janela vai de borda a borda: recua a página para fora das barras e do teclado.
        if (Build.VERSION.SDK_INT >= 35) frame.setOnApplyWindowInsetsListener { v, i ->
            val b = i.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout() or WindowInsets.Type.ime())
            v.setPadding(b.left, b.top, b.right, b.bottom); WindowInsets.CONSUMED
        }
        setContentView(frame)
        if (Page.chrome() in 1..83) return oldBrowser(frame)
        if (state == null || own.view.restoreState(state) == null) own.load()
    }

    /** A interface precisa do Chrome 84 ou mais novo; quem fornece isso é um componente que a loja atualiza. */
    private fun oldBrowser(frame: FrameLayout) {
        frame.removeAllViews()
        frame.addView(Button(this).apply {
            text = getString(R.string.old_browser, Page.chrome())
            setOnClickListener { runCatching { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://play.google.com/store/apps/details?id=com.google.android.webview"))) } }
        }, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.CENTER))
    }

    override fun onSaveInstanceState(out: Bundle) { super.onSaveInstanceState(out); own.view.saveState(out) }
    override fun onDestroy() { if (page === own) page = null; own.destroy(); super.onDestroy() }

    @Deprecated("Compatível com todas as versões suportadas")
    override fun onBackPressed() { if (own.view.canGoBack()) own.view.goBack() else @Suppress("DEPRECATION") super.onBackPressed() }

    /** Pede permissões e espera a resposta. Chamado fora da linha principal. */
    @Synchronized fun ask(names: Array<String>): Boolean {
        fun granted() = names.any { checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED } && names.none { it.endsWith("FINE_LOCATION") && checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED } && names.none { it.contains("BLUETOOTH") && checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }
        if (granted()) return true
        permission.clear()
        runOnUiThread { requestPermissions(names, ASK) }
        permission.poll(120, TimeUnit.SECONDS)
        return granted()
    }
    override fun onRequestPermissionsResult(code: Int, names: Array<out String>, results: IntArray) { if (code == ASK) permission.offer(true) }

    /** Salva um texto onde a pessoa escolher. Chamado fora da linha principal. */
    @Synchronized fun save(name: String, type: String, text: String) {
        document.clear()
        @Suppress("DEPRECATION")
        runOnUiThread { runCatching { startActivityForResult(Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType(type).putExtra(Intent.EXTRA_TITLE, name), SAVE) }.onFailure { document.offer(emptyList()) } }
        val uri = document.poll(10, TimeUnit.MINUTES)?.firstOrNull() ?: throw BridgeError("refused", "Nada foi salvo")
        contentResolver.openOutputStream(uri)?.use { it.write(text.toByteArray()) } ?: throw BridgeError("protocol", "Não foi possível gravar o arquivo")
    }

    @Deprecated("Compatível com todas as versões suportadas")
    override fun onActivityResult(code: Int, result: Int, data: Intent?) {
        when (code) {
            PICK -> { chooser?.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(result, data)); chooser = null }
            SAVE -> document.offer(listOfNotNull(data?.data.takeIf { result == RESULT_OK }))
        }
    }

    companion object {
        private const val PICK = 1; private const val SAVE = 2; private const val ASK = 3
        /** Página da tela aberta, se houver. Só tocada na linha principal. */
        var page: Page? = null
    }
}
