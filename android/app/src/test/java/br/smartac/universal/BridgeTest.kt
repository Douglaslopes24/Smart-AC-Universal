package br.smartac.universal

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.net.ConnectException
import java.net.InetAddress
import java.net.URL

class BridgeTest {
    private fun ip(s: String) = InetAddress.getByName(s)

    @Test fun broadcast() {
        assertEquals("192.168.1.255", Net.broadcastOf(ip("192.168.1.20").address, 24))
        assertEquals("10.0.3.255", Net.broadcastOf(ip("10.0.1.7").address, 22))
        assertEquals("172.16.5.9", Net.broadcastOf(ip("172.16.5.9").address, 32))
    }
    @Test fun cleartextStaysHome() {
        Net.requireSafe(URL("http://192.168.0.9/x"), ip("192.168.0.9"))
        Net.requireSafe(URL("https://example.com/x"), ip("93.184.216.34"))
        assertThrows(BridgeError::class.java) { Net.requireSafe(URL("http://example.com/x"), ip("93.184.216.34")) }
        assertThrows(BridgeError::class.java) { Net.requireSafe(URL("ftp://192.168.0.9/x"), ip("192.168.0.9")) }
        assertTrue(Net.isPrivate(ip("fd00::1"))); assertFalse(Net.isPrivate(ip("2001:4860:4860::8888")))
    }
    @Test fun onlyCallsItRefusedWhenItWas() {
        assertEquals("refused", Net.explain(ConnectException("Connection refused"), "x").code)
        assertEquals("refused", Net.explain(ConnectException("Failed to connect").apply { initCause(Exception("connect failed: ECONNREFUSED")) }, "x").code)
        assertEquals("offline", Net.explain(ConnectException("Failed to connect to /10.0.0.2:80"), "x").code)
    }
    @Test fun knowsWhoSharesTheNetwork() {
        fun same(a: String, prefix: Int, b: String) = Net.inside(ip(a).address, prefix, ip(b).address)
        assertTrue(same("192.168.1.20", 24, "192.168.1.99")); assertFalse(same("192.168.1.20", 24, "192.168.2.99"))
        assertTrue(same("10.0.1.7", 22, "10.0.3.250")); assertFalse(same("10.0.1.7", 22, "10.0.4.1"))
        assertTrue(same("172.16.5.9", 32, "172.16.5.9")); assertFalse(same("172.16.5.9", 32, "172.16.5.8"))
        assertFalse(same("fe80::1", 64, "192.168.1.99"))
        for (a in listOf("255.255.255.255", "224.0.0.251", "239.255.255.250", "ff02::fb")) assertTrue(a, Net.isGroup(ip(a)))
        assertFalse(Net.isGroup(ip("192.168.1.255")))
    }
    @Test fun picksTheNetworkThatReachesTheDevice() {
        val home = true; val default = false
        assertEquals("aparelho na mesma rede do celular, ou busca", listOf(home, default), Net.order(local = true, homeReaches = true, vpnReaches = true))
        assertEquals("Wi-Fi recém-conectado, ainda sem endereço", listOf(default), Net.order(local = false, homeReaches = false, vpnReaches = false))
        assertEquals("em outro Wi-Fi, com VPN até a casa", listOf(default, home), Net.order(local = false, homeReaches = true, vpnReaches = true))
        assertEquals("Wi-Fi sem internet, aparelho em outra faixa da casa", listOf(home, default), Net.order(local = false, homeReaches = true, vpnReaches = false))
    }
    @Test fun nightIsReadFromTheSystem() {
        // UI_MODE_TYPE_NORMAL com claro, escuro e sem informação.
        assertFalse(Bridge.isNight(0x11)); assertTrue(Bridge.isNight(0x21)); assertFalse(Bridge.isNight(0x01))
    }
    @Test fun frames() {
        val f = Frames()
        assertFalse(f.add(byteArrayOf(0, 9))) // meio de outra mensagem
        assertFalse(f.add(byteArrayOf(1, 10, 11))); assertFalse(f.add(byteArrayOf(0, 12))); assertTrue(f.add(byteArrayOf(2, 13)))
        assertArrayEquals(byteArrayOf(10, 11, 12, 13), f.bytes())
        assertTrue(Frames().add(byteArrayOf(3, 1)))
    }
}
