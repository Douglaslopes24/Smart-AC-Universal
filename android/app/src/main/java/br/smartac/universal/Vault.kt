package br.smartac.universal

import android.content.Context
import android.os.Build
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyInfo
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.GCMParameterSpec

/** Senhas e tokens cifrados com AES-GCM. A chave nasce no Android Keystore e nunca sai dele. */
@android.annotation.SuppressLint("ApplySharedPref") // já roda fora da linha principal, e o segredo precisa estar no disco ao responder
class Vault(context: Context) {
    private val prefs = context.getSharedPreferences("vault", Context.MODE_PRIVATE)

    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").run {
            init(KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).setKeySize(256).build())
            generateKey()
        }
    }

    @Suppress("DEPRECATION")
    val level: String by lazy {
        val hardware = runCatching {
            val k = key(); val info = SecretKeyFactory.getInstance(k.algorithm, "AndroidKeyStore").getKeySpec(k, KeyInfo::class.java) as KeyInfo
            if (Build.VERSION.SDK_INT >= 31) info.securityLevel != KeyProperties.SECURITY_LEVEL_SOFTWARE else info.isInsideSecureHardware
        }.getOrDefault(false)
        if (hardware) "Cifrado com chave guardada no chip de segurança do celular" else "Cifrado com chave guardada pelo Android"
    }

    @Synchronized fun get(name: String): String? {
        val parts = prefs.getString(name, null)?.split(':') ?: return null
        return try {
            val c = Cipher.getInstance(ALGORITHM)
            c.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, Base64.decode(parts[0], Base64.NO_WRAP)))
            c.updateAAD(name.toByteArray())
            String(c.doFinal(Base64.decode(parts[1], Base64.NO_WRAP)))
        } catch (_: Exception) { remove(name); null } // chave trocada pelo sistema: o segredo está perdido e será pedido de novo
    }

    @Synchronized fun set(name: String, value: String) {
        val c = Cipher.getInstance(ALGORITHM)
        c.init(Cipher.ENCRYPT_MODE, key()); c.updateAAD(name.toByteArray())
        val data = c.doFinal(value.toByteArray())
        prefs.edit().putString(name, Base64.encodeToString(c.iv, Base64.NO_WRAP) + ":" + Base64.encodeToString(data, Base64.NO_WRAP)).commit().let { if (!it) throw BridgeError("protocol", "Não foi possível gravar no cofre") }
    }

    fun remove(name: String) { prefs.edit().remove(name).commit() }

    private companion object { const val ALIAS = "smartac"; const val ALGORITHM = "AES/GCM/NoPadding" }
}
