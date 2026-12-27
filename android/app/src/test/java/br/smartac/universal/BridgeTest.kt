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
