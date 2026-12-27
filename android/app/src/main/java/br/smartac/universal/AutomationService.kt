package br.smartac.universal

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.util.Log

/**
 * Executa uma automação sem abrir a tela. Usa a mesma página do aplicativo, invisível, para que o comando
 * passe exatamente pelo mesmo caminho de um toque. Encerra ao terminar ou em 60 segundos.
 */
class AutomationService : Service() {
    private val main = Handler(Looper.getMainLooper())
    private val queue = ArrayDeque<String>()
    private var page: Page? = null
    private var current: String? = null
    private var wake: PowerManager.WakeLock? = null
    private val giveUp = Runnable { Log.w(TAG, "Tempo esgotado: $current"); finish() }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        getSystemService(NotificationManager::class.java).let { if (Build.VERSION.SDK_INT >= 26) it.createNotificationChannel(NotificationChannel(CHANNEL, getString(R.string.channel), NotificationManager.IMPORTANCE_LOW)) }
        wake = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "smartac:automacao").apply { setReferenceCounted(false) }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        @Suppress("DEPRECATION")
        val n = (if (Build.VERSION.SDK_INT >= 26) Notification.Builder(this, CHANNEL) else Notification.Builder(this)).setSmallIcon(R.drawable.ic_small).setContentTitle(getString(R.string.running)).build()
        if (Build.VERSION.SDK_INT >= 34) startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SHORT_SERVICE) else startForeground(1, n)
        wake?.acquire(120_000)
        intent?.getStringExtra("id")?.let(queue::addLast)
        if (current == null) next()
        return START_NOT_STICKY
    }

    private fun next() {
        val id = queue.removeFirstOrNull() ?: return stopSelf()
        current = id
        main.postDelayed(giveUp, 60_000)
        // Com o aplicativo aberto, ele mesmo executa: duas cópias da página brigariam pelo mesmo estado.
        val open = MainActivity.page
        if (open != null) { open.done = ::finish; open.alarm(id) { handled -> if (!handled) headless(id) } } else headless(id)
    }
    private fun headless(id: String) {
        if (current != id) return
        page = Page(this).also { it.done = ::finish; it.load("executar-$id") }
    }
    private fun finish() { main.post {
        if (current == null) return@post
        Log.i(TAG, "Automação encerrada: $current, ${if (page == null) "na tela aberta" else "sem tela"}")
        main.removeCallbacks(giveUp)
        MainActivity.page?.done = null
        page?.destroy(); page = null; current = null
        next()
    } }

    override fun onTimeout(startId: Int) { stopSelf() }
    override fun onDestroy() { main.removeCallbacksAndMessages(null); page?.destroy(); page = null; if (wake?.isHeld == true) wake?.release(); super.onDestroy() }

    companion object {
        private const val TAG = "SmartAC"; private const val CHANNEL = "automacoes"
        const val RESCHEDULE = "reagendar"
        fun start(context: Context, id: String) {
            val i = Intent(context, AutomationService::class.java).putExtra("id", id)
            try { if (Build.VERSION.SDK_INT >= 26) context.startForegroundService(i) else context.startService(i) } catch (e: RuntimeException) { Log.w(TAG, "O sistema impediu a automação em segundo plano", e) }
        }
    }
}
