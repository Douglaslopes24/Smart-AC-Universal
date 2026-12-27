package br.smartac.universal

import android.content.Context
import android.content.res.Configuration
import android.graphics.Color
import android.hardware.ConsumerIrManager
import org.json.JSONArray
import org.json.JSONObject

/** Métodos que a página pode chamar. O contrato do outro lado está em core/platform/android.ts. */
class Bridge(private val context: Context, private val activity: MainActivity?, emit: (String, JSONObject) -> Unit, private val done: () -> Unit) {
    private val net = Net(context, emit)
    private val ble = Ble(context, emit)
    private val vault = Vault(context)
    private val alarms = Alarms(context)
    private val ir = context.getSystemService(ConsumerIrManager::class.java)

    /** Roda fora da linha principal; pode esperar rede e hardware. */
    fun run(method: String, a: JSONObject): Any? = when (method) {
        "info" -> JSONObject().put("label", Page.label).put("ble", ble.available).put("vault", vault.level)
        "ir.info" -> irInfo()
        "ir.transmit" -> { transmit(a); null }
        "net.info" -> net.info()
        "udp.open" -> net.open(a)
        "udp.send" -> { net.send(a); null }
        "udp.close" -> { net.close(a.getInt("id")); null }
        "http" -> net.http(a)
        "ble.scan" -> { ble.scan(a.getString("service"), a.getLong("ms")); null }
        "ble.exchange" -> ble.exchange(a)
        "secret.get" -> JSONObject().put("value", vault.get(a.getString("name")) ?: JSONObject.NULL)
        "secret.set" -> { vault.set(a.getString("name"), a.getString("value")); null }
        "secret.remove" -> { vault.remove(a.getString("name")); null }
        "alarm.sync" -> alarms.sync(a.getJSONArray("alarms"))
        "alarm.done" -> { done(); null }
        "permission.discovery" -> JSONObject().put("granted", !ble.available || activity?.ask(ble.permissions()) ?: false)
        "ui.bars" -> { activity?.bars(Color.parseColor(a.getString("top")), Color.parseColor(a.getString("bottom")), a.getBoolean("light")); null }
        "ui.night" -> JSONObject().put("on", isNight((activity ?: context).resources.configuration.uiMode))
        "file.save" -> { (activity ?: throw BridgeError("unsupported", "Abra o aplicativo para salvar")).save(a.getString("name"), a.getString("type"), a.getString("text")); null }
        else -> throw BridgeError("unsupported", "Método desconhecido: $method")
    }

    private fun irInfo(): JSONObject {
        val has = ir?.hasIrEmitter() == true; val ranges = JSONArray()
        if (has) ir?.carrierFrequencies?.forEach { ranges.put(JSONArray().put(it.minFrequency).put(it.maxFrequency)) }
        return JSONObject().put("available", has).put("ranges", ranges)
    }

    private fun transmit(a: JSONObject) {
        val m = ir?.takeIf { it.hasIrEmitter() } ?: throw BridgeError("unsupported", "Este celular não tem emissor infravermelho")
        val p = a.getJSONArray("pulses"); val pulses = IntArray(p.length(), p::getInt)
        if (pulses.isEmpty() || pulses.any { it <= 0 } || pulses.sumOf { it.toLong() } > 2_000_000) throw BridgeError("protocol", "Sinal fora do limite do Android (2 segundos)")
        synchronized(this) { m.transmit(a.getInt("frequency"), pulses) }
    }

    fun close() = net.closeAll()

    companion object {
        /** O sistema está no tema escuro? */
        fun isNight(uiMode: Int) = (uiMode and Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES
    }
}
