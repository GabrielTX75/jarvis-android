package com.gabriel.jarvis

import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class VaultPinVerifierTest {
    @Test
    fun verifiesExistingWebCryptoPbkdf2Format() {
        val stored = "150000:AAECAwQFBgcICQoLDA0ODw==:7W7qqxtMvmwTVGGAJ31PLrvMy5oZdKGX5wvL3040sxA="
        assertTrue(VaultPinVerifier.verify("abc123", stored))
        assertFalse(VaultPinVerifier.verify("wrong", stored))
    }

    @Test
    fun createsAndVerifiesANewVaultPin() {
        val stored = VaultPinVerifier.createHash("jarvis123")
        assertNotNull(stored)
        assertTrue(VaultPinVerifier.verify("jarvis123", stored!!))
        assertFalse(VaultPinVerifier.verify("jarvis124", stored))
    }

    @Test
    fun rejectsMalformedOrUnsupportedHashes() {
        assertFalse(VaultPinVerifier.verify("abc123", "not-a-hash"))
        assertFalse(VaultPinVerifier.verify("abc123", "999999:AAECAwQFBgcICQoLDA0ODw==:7W7qqxtMvmwTVGGAJ31PLrvMy5oZdKGX5wvL3040sxA="))
        assertFalse(VaultPinVerifier.verify("", "150000:AAECAwQFBgcICQoLDA0ODw==:7W7qqxtMvmwTVGGAJ31PLrvMy5oZdKGX5wvL3040sxA="))
        assertFalse(VaultPinVerifier.createHash("ab") != null)
    }
}
