package com.cogniguard.capturesdk.integrity

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Test
import org.junit.runner.RunWith
import java.security.MessageDigest

/** the HMAC over the golden mobile
 * payload's canonical string matches the shared fixture signature exactly. */
@RunWith(AndroidJUnit4::class)
class SignerTest {
    /** What the gateway computes for `signing_key` when it issues the nonce. */
    private fun keyFor(secret: String, nonce: String): ByteArray =
        MessageDigest.getInstance("SHA-256").digest((secret + nonce).toByteArray(Charsets.UTF_8))

    @Test
    fun signedIntegritySig_matchesTheGoldenVectorExactly() {
        val golden = loadGoldenVector(InstrumentationRegistry.getInstrumentation().context)
        val payload = golden.getJSONObject("payload")
        val unsigned = goldenUnsignedPayload(golden)

        val signed =
            Signer.sign(
                unsigned,
                nonce = payload.getString("nonce"),
                signingKey = keyFor(golden.getString("secret"), payload.getString("nonce")),
                ts = payload.getString("ts"),
            )

        assertEquals(golden.getString("integrity_sig"), signed.integritySig)
    }

    @Test
    fun changingAeReconError_changesTheSignature() {
        val golden = loadGoldenVector(InstrumentationRegistry.getInstrumentation().context)
        val payload = golden.getJSONObject("payload")
        val unsigned = goldenUnsignedPayload(golden)
        val tampered = unsigned.copy(aeReconError = 0.9)

        val nonce = payload.getString("nonce")
        val key = keyFor(golden.getString("secret"), nonce)
        val ts = payload.getString("ts")
        val baseline = Signer.sign(unsigned, nonce, key, ts)
        val tamperedSigned = Signer.sign(tampered, nonce, key, ts)

        assertNotEquals(baseline.integritySig, tamperedSigned.integritySig)
    }

    @Test
    fun changingAeModelVersion_changesTheSignature() {
        val golden = loadGoldenVector(InstrumentationRegistry.getInstrumentation().context)
        val payload = golden.getJSONObject("payload")
        val unsigned = goldenUnsignedPayload(golden)
        val tampered = unsigned.copy(aeModelVersion = "lstm_autoencoder@2099-01-01")

        val nonce = payload.getString("nonce")
        val key = keyFor(golden.getString("secret"), nonce)
        val ts = payload.getString("ts")
        val baseline = Signer.sign(unsigned, nonce, key, ts)
        val tamperedSigned = Signer.sign(tampered, nonce, key, ts)

        assertNotEquals(baseline.integritySig, tamperedSigned.integritySig)
    }
}
