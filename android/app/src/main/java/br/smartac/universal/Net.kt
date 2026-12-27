package br.smartac.universal

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.wifi.WifiManager
import android.util.Base64
import android.util.Log
import org.json.JSONObject
import java.net.ConnectException
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.HttpURLConnection
import java.net.Inet4Address
import java.net.Inet6Address
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.NoRouteToHostException
import java.net.SocketTimeoutException
import java.net.URL
import java.net.UnknownHostException
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicInteger

/** Rede local: UDP para descoberta e Broadlink/Gree, HTTP para Daikin e pontes. */
class Net(private val context: Context, private val emit: (String, JSONObject) -> Unit) {
    private val connectivity = context.getSystemService(ConnectivityManager::class.java)
    private val sockets = ConcurrentHashMap<Int, DatagramSocket>()
    private val next = AtomicInteger(1)
    private val multicast by lazy {
        (context.applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager).createMulticastLock("smartac").apply { setReferenceCounted(false) }
    }

    /** A rede da casa, mesmo quando o celular prefere os dados móveis porque o Wi-Fi está sem internet. */
    @Suppress("DEPRECATION")
    private fun home(): Network? {
        fun local(n: Network) = connectivity.getNetworkCapabilities(n)?.let {
            !it.hasTransport(NetworkCapabilities.TRANSPORT_VPN) && (it.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) || it.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET))
        } ?: false
        return connectivity.activeNetwork?.takeIf(::local) ?: connectivity.allNetworks.firstOrNull(::local)
    }

    @Suppress("DEPRECATION")
    fun info(): JSONObject? {
        val address = home()?.let(connectivity::getLinkProperties)?.linkAddresses?.firstOrNull { it.address is Inet4Address } ?: return null
        // O nome da rede exige permissão de localização; sem ela o sistema devolve <unknown ssid>.
        val ssid = runCatching { (context.applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager).connectionInfo.ssid.trim('"') }
            .getOrNull()?.takeIf { it.isNotBlank() && !it.startsWith("<unknown") }
        return JSONObject().put("ssid", ssid ?: JSONObject.NULL).put("address", address.address.hostAddress)
            .put("broadcast", broadcastOf(address.address.address, address.prefixLength))
    }

    fun open(a: JSONObject): JSONObject {
        val socket = DatagramSocket(null).apply { reuseAddress = true; broadcast = a.optBoolean("broadcast"); bind(InetSocketAddress(a.optInt("port", 0))) }
        runCatching { home()?.takeIf { it != connectivity.activeNetwork }?.bindSocket(socket) }
        val id = next.getAndIncrement()
        sockets[id] = socket
        runCatching { multicast.acquire() }
        Thread({
            val buffer = ByteArray(8192)
            while (!socket.isClosed) {
                val p = DatagramPacket(buffer, buffer.size)
                try { socket.receive(p) } catch (_: Exception) { if (socket.isClosed) break else continue }
                emit("udp", JSONObject().put("id", id).put("data", Base64.encodeToString(p.data, p.offset, p.length, Base64.NO_WRAP)).put("host", p.address.hostAddress).put("port", p.port))
            }
        }, "udp-$id").start()
        return JSONObject().put("id", id)
    }

    fun send(a: JSONObject) {
        val socket = sockets[a.getInt("id")] ?: throw BridgeError("offline", "A conexão já foi fechada")
        val data = Base64.decode(a.getString("data"), Base64.NO_WRAP)
        try { socket.send(DatagramPacket(data, data.size, InetAddress.getByName(a.getString("host")), a.getInt("port"))) } catch (e: Exception) { throw explain(e, a.getString("host")) }
    }

    fun close(id: Int) {
        sockets.remove(id)?.close()
        if (sockets.isEmpty()) runCatching { multicast.release() }
    }

    fun closeAll() = sockets.keys.toList().forEach(::close)

    fun http(a: JSONObject): JSONObject {
        val url = URL(a.getString("url"))
        val address = try { InetAddress.getByName(url.host) } catch (e: Exception) { throw explain(e, url.host) }
        requireSafe(url, address)
        // Endereço da casa: primeiro pelo Wi-Fi, mesmo que o celular prefira os dados móveis. Se não abrir, pela rota
        // padrão, que é o caminho de quem está fora e usa uma VPN.
        val wifi = if (isPrivate(address) && !address.isLoopbackAddress) home()?.takeIf { it != connectivity.activeNetwork } else null
        val c = try { connect(wifi, url, a) } catch (e: Exception) {
            Log.w("SmartAC", "Conexão falhou${if (wifi != null) " pelo Wi-Fi" else ""}: ${e.javaClass.simpleName} ${e.message}")
            if (wifi == null) throw explain(e, url.host)
            try { connect(null, url, a) } catch (e2: Exception) { Log.w("SmartAC", "Conexão falhou pela rota padrão: ${e2.javaClass.simpleName} ${e2.message}"); throw explain(e2, url.host) }
        }
        try {
            if (a.has("body")) c.outputStream.use { it.write(a.getString("body").toByteArray()) }
            val status = c.responseCode
            val body = (if (status >= 400) c.errorStream else c.inputStream)?.use { readLimited(it) } ?: ""
            return JSONObject().put("status", status).put("body", body)
        } catch (e: BridgeError) { throw e } catch (e: Exception) { throw explain(e, url.host) } finally { c.disconnect() }
    }

    /** Só abre a conexão; nada do pedido é enviado aqui, então repetir por outro caminho não duplica comandos. */
    private fun connect(network: Network?, url: URL, a: JSONObject): HttpURLConnection {
        val c = (network?.openConnection(url) ?: url.openConnection()) as HttpURLConnection
        val timeout = a.optInt("timeoutMs", 8000)
        c.connectTimeout = timeout; c.readTimeout = timeout; c.useCaches = false
        // Redirecionar poderia levar um cabeçalho com senha para outro endereço.
        c.instanceFollowRedirects = false
        a.optJSONObject("headers")?.let { h -> h.keys().forEach { c.setRequestProperty(it, h.getString(it)) } }
        c.requestMethod = a.optString("method", "GET")
        c.doOutput = a.has("body")
        try { c.connect() } catch (e: Exception) { c.disconnect(); throw e }
        return c
    }

    companion object {
        private const val LIMIT = 24 * 1024 * 1024
        private val REFUSED = Regex("ECONNREFUSED|refused", RegexOption.IGNORE_CASE)
        fun readLimited(s: java.io.InputStream): String {
            val out = java.io.ByteArrayOutputStream(); val b = ByteArray(16384)
            while (true) { val n = s.read(b); if (n < 0) break; out.write(b, 0, n); if (out.size() > LIMIT) throw BridgeError("protocol", "Resposta grande demais") }
            return out.toString("UTF-8")
        }

        fun broadcastOf(ip: ByteArray, prefix: Int): String {
            val v = ip.fold(0) { n, b -> (n shl 8) or (b.toInt() and 255) }
            val mask = if (prefix <= 0) 0 else -1 shl (32 - prefix)
            val r = v or mask.inv()
            return listOf(24, 16, 8, 0).joinToString(".") { ((r ushr it) and 255).toString() }
        }

        fun isPrivate(a: InetAddress) = a.isLoopbackAddress || a.isSiteLocalAddress || a.isLinkLocalAddress || (a is Inet6Address && (a.address[0].toInt() and 0xfe) == 0xfc)

        /** Fora da rede da casa, só https. */
        fun requireSafe(url: URL, address: InetAddress) {
            if (url.protocol != "https" && !(url.protocol == "http" && isPrivate(address))) throw BridgeError("refused", "Endereço fora da rede da casa: use https")
        }

        fun explain(e: Exception, host: String) = when (e) {
            is SocketTimeoutException -> BridgeError("timeout", "$host não respondeu")
            // O Android usa ConnectException também para rede sem caminho; só fala em recusa quando houve recusa.
            is ConnectException -> if (generateSequence<Throwable>(e) { it.cause }.any { REFUSED.containsMatchIn(it.message.orEmpty()) }) BridgeError("refused", "$host recusou a conexão") else BridgeError("offline", "Não foi possível conectar a $host")
            is NoRouteToHostException -> BridgeError("offline", "$host está fora de alcance")
            is UnknownHostException -> BridgeError("offline", "Endereço $host não encontrado")
            else -> BridgeError("offline", "Falha ao falar com $host")
        }
    }
}
