package com.altasci.aaa.authenticator

import com.altasci.aaa.authenticator.crypto.Jws
import java.security.KeyPairGenerator
import java.security.Signature
import java.security.spec.ECGenParameterSpec
import org.junit.Assert.*
import org.junit.Test

class JwsFramingTest {
    @Test
    fun jcaSignaturesRoundTripForP256() {
        val keys =
            KeyPairGenerator.getInstance("EC")
                .apply { initialize(ECGenParameterSpec("secp256r1")) }
                .generateKeyPair()
        repeat(128) { iteration ->
            val message = "bound-operation-$iteration".toByteArray()
            val signature =
                Signature.getInstance("SHA256withECDSA").run {
                    initSign(keys.private)
                    update(message)
                    sign()
                }
            val raw = Jws.derToRaw(signature)
            assertEquals(64, raw.size)
            val verifier = Signature.getInstance("SHA256withECDSA")
            verifier.initVerify(keys.public)
            verifier.update(message)
            assertTrue(verifier.verify(Jws.rawToDer(raw)))
            assertArrayEquals(signature, Jws.rawToDer(raw))
        }
    }

    @Test
    fun signPaddingIsPreserved() {
        val raw = ByteArray(64) { 0x80.toByte() }
        assertArrayEquals(raw, Jws.derToRaw(Jws.rawToDer(raw)))
    }

    @Test
    fun zeroesRoundTripAsPositiveIntegers() {
        val raw = ByteArray(64)
        assertArrayEquals(raw, Jws.derToRaw(Jws.rawToDer(raw)))
    }

    @Test
    fun invalidRawSizeRejected() {
        assertThrows(IllegalArgumentException::class.java) { Jws.rawToDer(ByteArray(63)) }
    }

    @Test
    fun negativeDerIntegerRejected() {
        assertThrows(IllegalArgumentException::class.java) {
            Jws.derToRaw(byteArrayOf(0x30, 6, 2, 1, 0x80.toByte(), 2, 1, 1))
        }
    }

    @Test
    fun trailingDerBytesRejected() {
        assertThrows(IllegalArgumentException::class.java) {
            Jws.derToRaw(byteArrayOf(0x30, 6, 2, 1, 1, 2, 1, 1, 0))
        }
    }
}
