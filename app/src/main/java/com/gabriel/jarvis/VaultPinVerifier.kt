package com.gabriel.jarvis

import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

/** Formato compatível com o PBKDF2-HMAC-SHA256 anterior: iterations:base64(salt):base64(hash). */
internal object VaultPinVerifier {
    const val ITERATIONS = 150_000
    private const val SALT_BYTES = 16
    private const val KEY_BYTES = 32
    private const val MIN_ITERATIONS = 100_000
    private const val MAX_ITERATIONS = 500_000

    fun createHash(pin: String): String? {
        if (pin.length !in 3..128) return null
        return try {
            val salt = ByteArray(SALT_BYTES)
            SecureRandom().nextBytes(salt)
            val derived = derive(pin, salt, ITERATIONS)
            "$ITERATIONS:${Base64.getEncoder().encodeToString(salt)}:${Base64.getEncoder().encodeToString(derived)}"
        } catch (_: Exception) {
            null
        }
    }

    fun verify(pin: String, encoded: String): Boolean {
        if (pin.isEmpty() || pin.length > 128 || encoded.length > 256) return false
        val parts = encoded.split(':')
        if (parts.size != 3) return false
        val iterations = parts[0].toIntOrNull() ?: return false
        if (iterations !in MIN_ITERATIONS..MAX_ITERATIONS) return false
        return try {
            val salt = Base64.getDecoder().decode(parts[1])
            val expected = Base64.getDecoder().decode(parts[2])
            if (salt.size != SALT_BYTES || expected.size != KEY_BYTES) return false
            MessageDigest.isEqual(derive(pin, salt, iterations), expected)
        } catch (_: Exception) {
            false
        }
    }

    private fun derive(pin: String, salt: ByteArray, iterations: Int): ByteArray {
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(SecretKeySpec(pin.toByteArray(Charsets.UTF_8), "HmacSHA256"))
        mac.update(salt)
        var u = mac.doFinal(byteArrayOf(0, 0, 0, 1))
        val result = u.copyOf()
        for (round in 1 until iterations) {
            u = mac.doFinal(u)
            for (index in result.indices) result[index] = (result[index].toInt() xor u[index].toInt()).toByte()
        }
        return result
    }
}
