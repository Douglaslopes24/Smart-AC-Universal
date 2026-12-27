package br.smartac.universal

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import org.json.JSONArray
import org.json.JSONObject

/** Alarmes do sistema para as automações. Quem calcula os horários é o núcleo; aqui só se agenda. */
class Alarms(private val context: Context) {
    private val manager = context.getSystemService(AlarmManager::class.java)
    private val prefs = context.getSharedPreferences("alarms", Context.MODE_PRIVATE)

    private fun intent(id: String): PendingIntent = PendingIntent.getBroadcast(context, 0,
        Intent(context, AlarmReceiver::class.java).setData(Uri.fromParts("automacao", id, null)), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
    private val exact get() = Build.VERSION.SDK_INT < 31 || manager.canScheduleExactAlarms()

    @Synchronized fun sync(alarms: JSONArray): JSONObject {
        for (id in prefs.getStringSet("ids", emptySet()).orEmpty()) manager.cancel(intent(id))
        val ids = HashSet<String>(); val exact = exact
        for (i in 0 until alarms.length()) {
            val a = alarms.getJSONObject(i); val id = a.getString("id"); val at = a.getLong("at")
            ids += id
            if (exact) manager.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, intent(id)) else manager.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, intent(id))
        }
        prefs.edit().putStringSet("ids", ids).apply()
        return JSONObject().put("exact", exact)
    }
    val any get() = !prefs.getStringSet("ids", emptySet()).isNullOrEmpty()
}

class AlarmReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) { intent.data?.schemeSpecificPart?.let { AutomationService.start(context, it) } }
}

/** O sistema apaga os alarmes ao reiniciar, e mudar o relógio muda os horários: o núcleo recalcula tudo. */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) { if (Alarms(context).any) AutomationService.start(context, AutomationService.RESCHEDULE) }
}
