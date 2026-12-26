package com.cogniguard.capturesdk.integrity

import com.cogniguard.capturesdk.model.SignedBehaviorPayload
import com.cogniguard.capturesdk.model.UnsignedBehaviorPayload
import java.time.Instant
import java.util.concurrent.atomic.AtomicLong
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

/**
 * `msg = nonce + canonical(metrics) + fingerprint + ts`, keyed with the one-time
 * `signing_key` the gateway hands out together with the nonce, so the app ships no
 * secret -- mirrors `gateway/app/services/integrity.py::compute_signature`
 * and `behavior-sdk/src/payload.ts::signPayload` exactly. `ts` uses `Instant.now().toString()` (`...Z` suffix, ISO-8601), the same
 * format `new Date().toISOString()` already produces on the web side and that the
 * gateway's `datetime.fromisoformat` (Python 3.11+) already parses successfully.
 */
object Signer {
    // Seeded from wall-clock epoch millis, not 0: the gateway's per-binding seq floor
    // (`seq:{device_fp}` in integrity.py) is monotonic and persists across login cycles,
    // so a client that restarts seq at 0/1 on every fresh launch collides with that
    // stored floor and trips SEQ_REPLAY on the second login from the same device. An
    // epoch-millis base is strictly increasing across process restarts and matches the
    // gateway's own seq convention (its fixtures use epoch-millis seqs).
    private val seqCounter = AtomicLong(Instant.now().toEpochMilli())

    /** Re-seeds the monotonic seq counter for a fresh login/session (a fresh nonce
     * cycle). Uses `max(current, now)` so seq is *never* moved backward -- the server
     * floor only ever advances, so the client must too (mirrors
     * `behavior-sdk/src/payload.ts::resetSequence`). */
    fun resetSequence() {
        val nowMillis = Instant.now().toEpochMilli()
        seqCounter.updateAndGet { prev -> maxOf(prev, nowMillis) }
    }

    fun fromHex(hex: String): ByteArray =
        ByteArray(hex.length / 2) { i -> hex.substring(2 * i, 2 * i + 2).toInt(16).toByte() }

    private fun hmacSha256Hex(signingKey: ByteArray, msg: String): String {
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(SecretKeySpec(signingKey, "HmacSHA256"))
        val sig = mac.doFinal(msg.toByteArray(Charsets.UTF_8))
        // Byte is signed in Kotlin/Java -- formatting it directly with "%02x" lets
        // Java's Formatter sign-extend any byte >= 0x80 to a 4-byte int (e.g. -1 ->
        // "ffffffff" instead of "ff"), silently producing an 8-hex-char run instead of
        // 2 and corrupting every digest byte with its high bit set. Mask to the low 8
        // bits first.
        return sig.joinToString("") { "%02x".format(it.toInt() and 0xFF) }
    }

    fun sign(
        partial: UnsignedBehaviorPayload,
        nonce: String,
        signingKey: ByteArray,
        ts: String = Instant.now().toString(),
    ): SignedBehaviorPayload {
        val seq = seqCounter.incrementAndGet()
        val canonicalStr = canonical(buildCanonicalMetricsTree(partial))
        val msg = nonce + canonicalStr + partial.device.fingerprint + ts
        val sig = hmacSha256Hex(signingKey, msg)
        return SignedBehaviorPayload(unsigned = partial, nonce = nonce, seq = seq, ts = ts, integritySig = sig)
    }
}
