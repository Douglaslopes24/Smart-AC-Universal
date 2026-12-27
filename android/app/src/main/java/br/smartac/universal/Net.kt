package br.smartac.universal

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.wifi.WifiManager
import android.os.ParcelFileDescriptor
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
    private val sockets = ConcurrentHashMap<Int, Udp>()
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

    /**
     * Por onde tentar chegar a um endereço da casa, em ordem; null é a rota padrão do celular. Só há dúvida quando o Wi-Fi
     * não é a rede principal: está sem internet, acabou de conectar ou há uma VPN ligada.
     */
    private fun ways(to: InetAddress): List<Network?> {
        val main = connectivity.activeNetwork
        val home = home()?.takeIf { it != main } ?: return listOf(null)
        fun reaches(n: Network?) = n != null && connectivity.getLinkProperties(n)?.routes?.any { it.matches(to) } == true
        val direct = connectivity.getLinkProperties(home)?.linkAddresses?.any { inside(it.address.address, it.prefixLength, to.address) } == true
        val vpn = connectivity.getNetworkCapabilities(main)?.hasTransport(NetworkCapabilities.TRANSPORT_VPN) == true && reaches(main)
        return order(direct || isGroup(to), reaches(home), vpn).map { if (it) home else null }
    }

    /** Usa o primeiro caminho que abrir. Se nenhum abrir, vale o erro do primeiro, que era o mais provável. */
    private fun <T> firstOpen(ways: List<Network?>, use: (Network?) -> T): T {
        var first: Exception? = null
        for (way in ways) try { return use(way) } catch (e: Exception) {
            Log.w("SmartAC", "Conexão falhou ${if (way != null) "pelo Wi-Fi" else "pela rota padrão"}: ${e.javaClass.simpleName} ${e.cause?.message ?: e.message}")
            if (first == null) first = e
        }
        throw first!!
    }

    /** Um soquete da página. A rede de saída muda conforme o destino; as respostas chegam por qualquer uma. */
    private class Udp(val socket: DatagramSocket) {
        // Pelo próprio soquete, a troca de rede esperaria a leitura em andamento, que só termina quando chega resposta.
        private val handle = ParcelFileDescriptor.fromDatagramSocket(socket)
        private var via: Network? = null
        @Synchronized fun send(packet: DatagramPacket, way: Network?, main: Network?) {
            val to = way ?: main.takeIf { via != null }
            if (to != null && to != via) { to.bindSocket(handle.fileDescriptor); via = to }
            socket.send(packet)
        }
        fun close() { socket.close(); handle.close() }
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
        val id = next.getAndIncrement()
        sockets[id] = Udp(socket)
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
        val udp = sockets[a.getInt("id")] ?: throw BridgeError("offline", "A conexão já foi fechada")
        val data = Base64.decode(a.getString("data"), Base64.NO_WRAP)
        try {
            val to = InetAddress.getByName(a.getString("host"))
            firstOpen(ways(to)) { udp.send(DatagramPacket(data, data.size, to, a.getInt("port")), it, connectivity.activeNetwork) }
        } catch (e: Exception) { throw explain(e, a.getString("host")) }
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
        val ways = if (isPrivate(address) && !address.isLoopbackAddress) ways(address) else listOf(null)
        val c = try { firstOpen(ways) { connect(it, url, a) } } catch (e: Exception) { throw explain(e, url.host) }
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

        /** O endereço está na mesma rede de quem tem este IP e esta máscara? */
        fun inside(ip: ByteArray, prefix: Int, other: ByteArray) = ip.size == other.size && (0 until prefix).all { ((ip[it / 8].toInt() xor other[it / 8].toInt()) shr (7 - it % 8)) and 1 == 0 }

        /** Mensagem para todos da rede, usada para procurar aparelhos. */
        fun isGroup(a: InetAddress) = a.isMulticastAddress || a.address.all { it == (-1).toByte() }

        /** Ordem dos caminhos: true é a rede da casa, false é a rota padrão. [local]: aparelho na mesma rede do celular, ou busca. */
        fun order(local: Boolean, homeReaches: Boolean, vpnReaches: Boolean) = when {
            local -> listOf(true, false)
            // Wi-Fi que ainda não recebeu endereço: por ele nada sai.
            !homeReaches -> listOf(false)
            // Fora de casa, em outro Wi-Fi, com a VPN levando até a casa.
            vpnReaches -> listOf(false, true)
            else -> listOf(true, false)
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
