package br.smartac.universal

import android.Manifest
import android.annotation.SuppressLint
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattDescriptor
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.ParcelUuid
import android.util.Base64
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.util.UUID
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

/** Bluetooth LE só para as pontes ESP32: procura pelo serviço delas, envia blocos e junta a resposta. */
@SuppressLint("MissingPermission")
class Ble(private val context: Context, private val emit: (String, JSONObject) -> Unit) {
    private val adapter get() = context.getSystemService(BluetoothManager::class.java)?.adapter
    val available get() = context.packageManager.hasSystemFeature(PackageManager.FEATURE_BLUETOOTH_LE) && adapter != null

    fun permissions(): Array<String> = if (Build.VERSION.SDK_INT >= 31) arrayOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT) else arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION)

    private fun ready() {
        if (permissions().any { context.checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }) throw BridgeError("auth", "Falta a permissão de Bluetooth")
        if (adapter?.isEnabled != true) throw BridgeError("offline", "O Bluetooth está desligado")
    }

    fun scan(service: String, ms: Long) {
        ready()
        val scanner = adapter?.bluetoothLeScanner ?: throw BridgeError("offline", "O Bluetooth está desligado")
        val failed = LinkedBlockingQueue<Int>()
        val callback = object : ScanCallback() {
            override fun onScanResult(type: Int, r: ScanResult) = emit("ble", JSONObject().put("id", r.device.address).put("name", r.scanRecord?.deviceName ?: r.device.name ?: "Ponte Bluetooth").put("rssi", r.rssi))
            override fun onScanFailed(error: Int) { failed.offer(error) }
        }
        scanner.startScan(listOf(ScanFilter.Builder().setServiceUuid(ParcelUuid.fromString(service)).build()), ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build(), callback)
        val error = failed.poll(ms.coerceIn(500, 30000), TimeUnit.MILLISECONDS)
        runCatching { scanner.stopScan(callback) }
        if (error != null) throw BridgeError("protocol", "A busca por Bluetooth falhou ($error)")
    }

    private sealed interface Event { data class Step(val name: String, val ok: Boolean) : Event; class Data(val bytes: ByteArray) : Event }

    @Synchronized fun exchange(a: JSONObject): JSONObject {
        ready()
        val events = LinkedBlockingQueue<Event>(); val end = System.nanoTime() + a.getLong("timeoutMs") * 1_000_000
        fun await(name: String): Event {
            while (true) {
                val e = events.poll(end - System.nanoTime(), TimeUnit.NANOSECONDS) ?: throw BridgeError("timeout", "A ponte não respondeu por Bluetooth")
                if (e is Event.Step && e.name == "lost") throw BridgeError("offline", "A conexão Bluetooth caiu")
                if (e is Event.Step && e.name == name) { if (!e.ok) throw BridgeError("protocol", "Falha no Bluetooth ($name)"); return e }
                if (e is Event.Data && name == "data") return e
            }
        }
        val device: BluetoothDevice = try { adapter!!.getRemoteDevice(a.getString("id")) } catch (_: Exception) { throw BridgeError("protocol", "Endereço Bluetooth inválido") }
        val gatt = device.connectGatt(context, false, object : BluetoothGattCallback() {
            override fun onConnectionStateChange(g: BluetoothGatt, status: Int, state: Int) { events.offer(if (state == BluetoothProfile.STATE_CONNECTED) Event.Step("connect", status == BluetoothGatt.GATT_SUCCESS) else Event.Step("lost", false)) }
            override fun onMtuChanged(g: BluetoothGatt, mtu: Int, status: Int) { events.offer(Event.Step("mtu", true)) }
            override fun onServicesDiscovered(g: BluetoothGatt, status: Int) { events.offer(Event.Step("services", status == BluetoothGatt.GATT_SUCCESS)) }
            override fun onDescriptorWrite(g: BluetoothGatt, d: BluetoothGattDescriptor, status: Int) { events.offer(Event.Step("subscribe", status == BluetoothGatt.GATT_SUCCESS)) }
            override fun onCharacteristicWrite(g: BluetoothGatt, c: BluetoothGattCharacteristic, status: Int) { events.offer(Event.Step("write", status == BluetoothGatt.GATT_SUCCESS)) }
            @Deprecated("Até o Android 12") @Suppress("DEPRECATION")
            override fun onCharacteristicChanged(g: BluetoothGatt, c: BluetoothGattCharacteristic) { if (Build.VERSION.SDK_INT < 33) events.offer(Event.Data(c.value.clone())) }
            override fun onCharacteristicChanged(g: BluetoothGatt, c: BluetoothGattCharacteristic, value: ByteArray) { events.offer(Event.Data(value.clone())) }
        }, BluetoothDevice.TRANSPORT_LE) ?: throw BridgeError("offline", "Não foi possível abrir o Bluetooth")
        try {
            await("connect")
            if (gatt.requestMtu(247)) await("mtu") // blocos de 181 bytes não cabem no MTU padrão de 23
            gatt.discoverServices(); await("services")
            val service = gatt.getService(UUID.fromString(a.getString("service"))) ?: throw BridgeError("protocol", "Este aparelho Bluetooth não é uma ponte Smart AC")
            val write = service.getCharacteristic(UUID.fromString(a.getString("write"))); val notify = service.getCharacteristic(UUID.fromString(a.getString("notify")))
            if (write == null || notify == null) throw BridgeError("protocol", "Ponte com versão desconhecida")
            gatt.setCharacteristicNotification(notify, true)
            val cccd = notify.getDescriptor(CCCD) ?: throw BridgeError("protocol", "Ponte sem canal de resposta")
            put(gatt, cccd); await("subscribe")
            val chunks = a.getJSONArray("chunks")
            for (i in 0 until chunks.length()) { put(gatt, write, Base64.decode(chunks.getString(i), Base64.NO_WRAP)); await("write") }
            val frames = Frames()
            while (!frames.add((await("data") as Event.Data).bytes)) Unit
            return JSONObject().put("data", Base64.encodeToString(frames.bytes(), Base64.NO_WRAP))
        } finally { runCatching { gatt.disconnect() }; runCatching { gatt.close() } }
    }

    @Suppress("DEPRECATION")
    private fun put(g: BluetoothGatt, d: BluetoothGattDescriptor) {
        val on = BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
        if (Build.VERSION.SDK_INT >= 33) g.writeDescriptor(d, on) else { d.value = on; g.writeDescriptor(d) }
    }

    @Suppress("DEPRECATION")
    private fun put(g: BluetoothGatt, c: BluetoothGattCharacteristic, data: ByteArray) {
        val type = BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT
        if (Build.VERSION.SDK_INT >= 33) g.writeCharacteristic(c, data, type) else { c.writeType = type; c.value = data; g.writeCharacteristic(c) }
    }

    private companion object { val CCCD: UUID = UUID.fromString("00002902-0000-1000-8000-00805f9b34fb") }
}

/** Junta blocos [1 = início | 2 = fim] + dados. */
class Frames {
    private val out = ByteArrayOutputStream()
    private var started = false
    /** Devolve true quando a mensagem está completa. */
    fun add(b: ByteArray): Boolean {
        if (b.isEmpty()) return false
        val flags = b[0].toInt()
        if (flags and 1 != 0) { out.reset(); started = true }
        if (!started) return false
        if (out.size() + b.size > 65536) throw BridgeError("protocol", "Resposta Bluetooth grande demais")
        out.write(b, 1, b.size - 1)
        return flags and 2 != 0
    }
    fun bytes(): ByteArray = out.toByteArray()
}
