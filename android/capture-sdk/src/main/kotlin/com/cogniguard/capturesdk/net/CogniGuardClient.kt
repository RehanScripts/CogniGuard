package com.cogniguard.capturesdk.net

import com.cogniguard.capturesdk.integrity.Signer
import com.cogniguard.capturesdk.model.SignedBehaviorPayload
import com.cogniguard.capturesdk.model.UnsignedBehaviorPayload
import org.json.JSONArray
import org.json.JSONObject
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL

/**
 * Thin HTTP client mirroring `web-app/src/api.ts` field-for-field: the
 * native app's only network surface; activities never open an
 * `HttpURLConnection` directly.
 *
 * `JSONObject.put(key, null)` removes/omits the key rather than writing JSON `null` --
 * harmless here because every nullable `BehaviorPayload` field defaults to `None`
 * server-side when its key is absent (Pydantic `Optional[...] = None`), the same
 * effective contract as sending an explicit `null`.
 */
class CogniGuardClient(private val apiBase: String) {
    data class ApiResult(val status: Int, val body: JSONObject)
    data class ApiArrayResult(val status: Int, val body: JSONArray)

    private fun requestRaw(path: String, method: String, body: JSONObject?, token: String? = null): Pair<Int, String> {
        val url = URL("$apiBase$path")
        val conn = url.openConnection() as HttpURLConnection
        try {
            conn.connectTimeout = 15_000   // 15 s – fail fast if adb reverse not set
            conn.readTimeout    = 30_000   // 30 s – allow scoring pipeline latency
            conn.requestMethod = method
            conn.setRequestProperty("Content-Type", "application/json")
            conn.setRequestProperty("User-Agent", "CogniGuard-Android/1.0")
            token?.let { conn.setRequestProperty("Authorization", "Bearer $it") }
            conn.doInput = true
            if (body != null) {
                conn.doOutput = true
                OutputStreamWriter(conn.outputStream, Charsets.UTF_8).use { it.write(body.toString()) }
            }
            val status = conn.responseCode
            val stream = if (status in 200..299) conn.inputStream else conn.errorStream
            val text = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() } ?: "{}"
            return status to text
        } finally {
            conn.disconnect()
        }
    }

    private fun request(path: String, method: String, body: JSONObject?, token: String? = null): ApiResult {
        val (status, text) = requestRaw(path, method, body, token)
        return ApiResult(status, JSONObject(text))
    }

    /** GET endpoints that return a JSON array body (the `/api/v1/banking` list
     * endpoints) rather than an object -- mirrors `web-app/src/api.ts`'s array-typed
     * `ApiResult<T[]>` calls. */
    private fun requestArray(path: String, token: String? = null): ApiArrayResult {
        val (status, text) = requestRaw(path, "GET", null, token)
        val trimmed = text.trim()
        val arr = if (trimmed.startsWith("[")) JSONArray(trimmed) else JSONArray()
        return ApiArrayResult(status, arr)
    }

    /** A single-use nonce and the HMAC key that is valid for that nonce only. */
    data class IssuedNonce(val nonce: String, val signingKey: ByteArray)

    fun fetchNonce(): IssuedNonce {
        val body = request("/api/v1/auth/nonce", "GET", null).body
        return IssuedNonce(body.getString("nonce"), Signer.fromHex(body.getString("signing_key")))
    }

    fun register(
        username: String,
        password: String,
        email: String? = null,
        fullName: String? = null,
    ): ApiResult {
        val body = JSONObject().put("username", username).put("password", password)
        email?.let { body.put("email", it) }
        fullName?.let { body.put("full_name", it) }
        return request("/api/v1/auth/register", "POST", body)
    }

    fun verifyRegistrationEmail(challengeId: String, otpCode: String): ApiResult {
        val body = JSONObject().put("challenge_id", challengeId).put("otp_code", otpCode)
        return request("/api/v1/auth/register/verify-email", "POST", body)
    }

    /** The password proves ownership: consent is given before the first login. */
    fun setConsent(
        username: String,
        password: String,
        action: String = "GRANT",
        consentVersion: String = "v1",
    ): ApiResult {
        val body =
            JSONObject()
                .put("username", username)
                .put("password", password)
                .put("action", action)
                .put("consent_version", consentVersion)
        return request("/api/v1/auth/consent", "POST", body)
    }

    fun signBehavior(partial: UnsignedBehaviorPayload): JSONObject {
        val issued = fetchNonce()
        val signed = Signer.sign(partial, issued.nonce, issued.signingKey)
        return toJson(signed)
    }

    fun login(username: String, password: String, behavior: UnsignedBehaviorPayload): ApiResult {
        val body =
            JSONObject()
                .put("username", username)
                .put("password", password)
                .put("behavior", signBehavior(behavior))
        return request("/api/v1/auth/login", "POST", body)
    }

    /** Step-up verify: OTP/MPIN demo code or a biometric/passkey assertion.
     * Mirrors `web-app/src/api.ts` `verifyStepUp`. */
    fun verifyStepUp(challengeId: String, otpOrAssertion: String): ApiResult {
        val body =
            JSONObject().put("challenge_id", challengeId).put("otp_or_assertion", otpOrAssertion)
        return request("/api/v1/auth/step-up/verify", "POST", body)
    }

    /** Transaction step-up verify -- resumes the SAME pending transfer, which
     * must belong to the signed-in customer. Mirrors `web-app/src/api.ts`
     * `verifyPaymentStepUp`. */
    fun verifyPaymentStepUp(token: String, challengeId: String, otpOrAssertion: String): ApiResult {
        val body =
            JSONObject().put("challenge_id", challengeId).put("otp_or_assertion", otpOrAssertion)
        return request("/api/v1/payment/step-up/verify", "POST", body, token = token)
    }

    fun ingest(token: String, behavior: UnsignedBehaviorPayload): ApiResult =
        request("/api/v1/behavior/ingest", "POST", signBehavior(behavior), token = token)

    fun scorePayment(
        token: String,
        amount: Double,
        beneficiaryVpa: String?,
        transferType: String,
        behavior: UnsignedBehaviorPayload,
    ): ApiResult {
        val body =
            JSONObject()
                .put("amount", amount)
                .put("beneficiary_vpa", beneficiaryVpa)
                .put("transfer_type", transferType)
                .put("channel", "mobile")
                .put("behavior", signBehavior(behavior))
        return request("/api/v1/payment/score", "POST", body, token = token)
    }

    fun getAeModel(): ApiResult = request("/api/v1/mobile/ae-model", "GET", null)

    fun getAeCalib(token: String, userId: String): ApiResult =
        request("/api/v1/mobile/ae-calib/$userId", "GET", null, token = token)

    // Customer banking read endpoints (gateway/app/schemas/banking.py) -- the
    // same risk-free, PII-masked surface `web-app/src/api.ts` reads for Dashboard/
    // Transactions/Security. Mirrors it field-for-field; no risk/trust data here.
    fun getProfile(token: String): ApiResult = request("/api/v1/banking/profile", "GET", null, token = token)

    fun listAccounts(token: String): ApiArrayResult = requestArray("/api/v1/banking/accounts", token)

    fun listTransactions(token: String, limit: Int = 50): ApiArrayResult =
        requestArray("/api/v1/banking/transactions?limit=$limit", token)

    fun listBeneficiaries(token: String): ApiArrayResult = requestArray("/api/v1/banking/beneficiaries", token)

    fun getSecuritySettings(token: String): ApiResult =
        request("/api/v1/banking/security-settings", "GET", null, token = token)

    // trusted-device / session write endpoints
    fun trustDevice(token: String, deviceId: String): ApiResult =
        request("/api/v1/banking/devices/$deviceId/trust", "POST", JSONObject(), token = token)

    fun revokeSession(token: String, sessionId: String): ApiResult =
        request("/api/v1/banking/sessions/$sessionId", "DELETE", null, token = token)

    fun logout(token: String): ApiResult =
        request("/api/v1/auth/logout", "POST", null, token = token)

    fun getLoginHistory(token: String): ApiArrayResult =
        requestArray("/api/v1/banking/login-history", token)

    // KeyStore biometric binding
    fun getEnrollChallenge(token: String): ApiResult =
        request("/api/v1/mobile/device/enroll-challenge", "GET", null, token = token)

    fun bindBiometric(
        token: String,
        deviceId: String,
        enrollmentNonce: String,
        publicKeyPem: String,
        signatureB64: String,
    ): ApiResult {
        val body = JSONObject()
            .put("device_id", deviceId)
            .put("enrollment_nonce", enrollmentNonce)
            .put("public_key_pem", publicKeyPem)
            .put("signature_b64", signatureB64)
        return request("/api/v1/mobile/device/bind-biometric", "POST", body, token = token)
    }

    companion object {
        fun toJson(signed: SignedBehaviorPayload): JSONObject {
            val p = signed.unsigned
            val json = JSONObject()
            json.put("channel", p.channel)
            json.put("source", p.source)
            json.put("nonce", signed.nonce)
            json.put("seq", signed.seq)
            json.put("ts", signed.ts)
            json.put("integrity_sig", signed.integritySig)

            val device =
                JSONObject()
                    .put("fingerprint", p.device.fingerprint)
                    .put("ua", p.device.ua)
                    .put("screen", p.device.screen)
                    .put("timezone", p.device.timezone)
                    .put("language", p.device.language)
                    .put("platform", p.device.platform)
                    .put("is_rooted", p.device.isRooted)
                    .put("is_emulator", p.device.isEmulator)
            json.put("device", device)

            json.put("action", JSONObject().put("type", p.action.type))

            json.put(
                "keystroke",
                p.keystroke?.let { ks ->
                    JSONObject()
                        .put("field_id", ks.fieldId)
                        .put(
                            "events",
                            JSONArray(
                                ks.events.map { e ->
                                    JSONObject().put("key", e.key).put("down", e.down).put("up", e.up)
                                },
                            ),
                        )
                },
            )
            json.put(
                "mouse",
                p.mouse?.let { m ->
                    JSONObject()
                        .put(
                            "moves",
                            JSONArray(m.moves.map { JSONObject().put("x", it.x).put("y", it.y).put("t", it.t) }),
                        )
                        .put(
                            "clicks",
                            JSONArray(m.clicks.map { JSONObject().put("t", it.t).put("dur", it.dur) }),
                        )
                },
            )
            json.put(
                "touch",
                p.touch?.let { t ->
                    JSONObject().put(
                        "swipes",
                        JSONArray(
                            t.swipes.map {
                                JSONObject().put("len", it.len).put("dur", it.dur).put("vx", it.vx).put("vy", it.vy)
                            },
                        ),
                    )
                },
            )
            json.put(
                "derived_features",
                p.derivedFeatures?.let { df ->
                    val obj = JSONObject()
                    df.forEach { (k, v) -> obj.put(k, v) }
                    obj
                },
            )
            json.put("ae_recon_error", p.aeReconError)
            json.put("ae_model_version", p.aeModelVersion)

            json.put(
                "context",
                JSONObject()
                    .put("submitted_at", p.context.submittedAt)
                    .put("page", p.context.page)
                    .put("pre_txn_dwell_ms", p.context.preTxnDwellMs)
                    .put("session_age_s", p.context.sessionAgeS)
                    .put("correction_rate", p.context.correctionRate),
            )
            return json
        }
    }
}
