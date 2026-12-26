package com.cogniguard.demoapp

import android.content.Intent
import android.graphics.Color
import android.os.Bundle
import android.util.Base64
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.biometric.BiometricPrompt
import androidx.core.content.ContextCompat
import com.cogniguard.capturesdk.KeystrokeCapture
import com.cogniguard.capturesdk.MotionCapture
import com.cogniguard.capturesdk.TouchCapture
import com.cogniguard.capturesdk.edge.MobileFeatures
import com.cogniguard.capturesdk.fingerprint.DeviceFingerprint
import com.cogniguard.capturesdk.integrity.Signer
import com.cogniguard.capturesdk.ml.AeSequenceScorer
import com.cogniguard.capturesdk.model.ActionBlock
import com.cogniguard.capturesdk.model.ContextBlock
import com.cogniguard.capturesdk.model.UnsignedBehaviorPayload
import com.cogniguard.capturesdk.net.CogniGuardClient
import com.google.android.material.chip.Chip
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.time.Instant

/** Demo IB app login screen — parity with `web-app/src/pages/Login.tsx`
 *: same register → consent → login sequence,
 * same allow/verify/block branching.
 *
 * Adaptive re-authentication (Phase adaptive):
 *   Low risk   → allow → Dashboard (no re-auth)
 *   Medium risk → verify (light) → visible OTP screen → submit → Dashboard
 *   High risk   → verify (strong) → visible Step 1 OTP → Step 2 Biometric → Dashboard
 *   Critical    → verify (strong) → same 2FA; block only if all attempts exhausted
 *
 * All step-up interactions are EXPLICIT — no silent auto-submit. User must tap
 * "Verify OTP" or "Fingerprint / Face ID" buttons. The re-auth card slides in
 * automatically when action=verify; the login form is kept but dimmed. */
class LoginActivity : AppCompatActivity() {
    private lateinit var client: CogniGuardClient
    private lateinit var keystrokeCapture: KeystrokeCapture
    private lateinit var touchCapture: TouchCapture
    private lateinit var motionCapture: MotionCapture
    private val aeScorerLazy = lazy { AeSequenceScorer(this) }
    private val aeScorer by aeScorerLazy
    private var aeModelVersion: String? = null
    private var currentUsername: String = ""
    private lateinit var statusText: TextView

    // Re-auth panel views
    private lateinit var reAuthCard: View
    private lateinit var reAuthRiskLabel: TextView
    private lateinit var reAuthRiskBadge: Chip
    private lateinit var reAuthReasonText: TextView
    private lateinit var reAuthStepRow: LinearLayout
    private lateinit var reAuthStep1Bubble: TextView
    private lateinit var reAuthStep2Bubble: TextView
    private lateinit var reAuthStep2Label: TextView
    private lateinit var reAuthStepLine: View
    private lateinit var reAuthOtpSection: LinearLayout
    private lateinit var reAuthOtpInput: EditText
    private lateinit var reAuthOtpSubmitButton: Button
    private lateinit var reAuthBiometricSection: LinearLayout
    private lateinit var reAuthBiometricTitle: TextView
    private lateinit var reAuthFingerprintButton: Button
    private lateinit var reAuthFaceButton: Button
    private lateinit var reAuthStatusText: TextView
    private lateinit var reAuthRetryText: TextView
    private lateinit var reAuthCancelLink: TextView
    private lateinit var loginCard: View

    // Step-up state
    private var pendingChallengeId: String = ""
    private var pendingSecondFactor: String? = null
    private var pendingAssurance: String = "light"
    private var pendingRiskBand: String = "medium"
    private var stepUpAttempts: Int = 0
    private val maxAttempts: Int = 3
    private var otpVerified: Boolean = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.clearFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE)
        setContentView(R.layout.activity_login)
        client = CogniGuardClient(BuildConfig.API_BASE)
        Signer.resetSequence() // fresh nonce cycle on a fresh screen

        val usernameInput = findViewById<EditText>(R.id.usernameInput)
        val passwordInput = findViewById<EditText>(R.id.passwordInput)
        val loginButton = findViewById<Button>(R.id.loginButton)
        statusText = findViewById(R.id.statusText)

        // Re-auth panel view bindings
        loginCard = findViewById(R.id.loginCard)
        reAuthCard = findViewById(R.id.reAuthCard)
        reAuthRiskLabel = findViewById(R.id.reAuthRiskLabel)
        reAuthRiskBadge = findViewById(R.id.reAuthRiskBadge)
        reAuthReasonText = findViewById(R.id.reAuthReasonText)
        reAuthStepRow = findViewById(R.id.reAuthStepRow)
        reAuthStep1Bubble = findViewById(R.id.reAuthStep1Bubble)
        reAuthStep2Bubble = findViewById(R.id.reAuthStep2Bubble)
        reAuthStep2Label = findViewById(R.id.reAuthStep2Label)
        reAuthStepLine = findViewById(R.id.reAuthStepLine)
        reAuthOtpSection = findViewById(R.id.reAuthOtpSection)
        reAuthOtpInput = findViewById(R.id.reAuthOtpInput)
        reAuthOtpSubmitButton = findViewById(R.id.reAuthOtpSubmitButton)
        reAuthBiometricSection = findViewById(R.id.reAuthBiometricSection)
        reAuthBiometricTitle = findViewById(R.id.reAuthBiometricTitle)
        reAuthFingerprintButton = findViewById(R.id.reAuthFingerprintButton)
        reAuthFaceButton = findViewById(R.id.reAuthFaceButton)
        reAuthStatusText = findViewById(R.id.reAuthStatusText)
        reAuthRetryText = findViewById(R.id.reAuthRetryText)
        reAuthCancelLink = findViewById(R.id.reAuthCancelLink)

        keystrokeCapture = KeystrokeCapture.attach(passwordInput, fieldId = "password")
        touchCapture = TouchCapture()
        usernameInput.setOnTouchListener(touchCapture)
        passwordInput.setOnTouchListener(touchCapture)
        motionCapture = MotionCapture(this)
        motionCapture.start()

        loginButton.setOnClickListener {
            val username = usernameInput.text.toString()
            val password = passwordInput.text.toString()
            currentUsername = username
            statusText.text = "Signing in…"
            resetReAuthState()

            CoroutineScope(Dispatchers.Main).launch {
                try {
                    val behavior = withContext(Dispatchers.IO) { buildBehaviorPayload(action = "LOGIN") }
                    val result = withContext(Dispatchers.IO) { client.login(username, password, behavior) }
                    val body = result.body

                    renderCalibration(body)
                    renderTrust(body)

                    when (body.optString("action")) {
                        "allow" -> {
                            statusText.text = "Welcome back."
                            goToDashboard(body)
                        }
                        "verify" -> handleVerify(body)
                        "block" -> {
                            if (body.optString("risk_band") == "very_high") {
                                showVeryHighRiskBlock()
                            } else {
                                statusText.text = "Login denied. Please contact support."
                            }
                        }
                        else -> statusText.text = "Unexpected response: ${body.optString("action")}"
                    }
                } catch (e: Exception) {
                    statusText.text = "Could not reach CogniGuard: ${e.message}"
                }
            }
        }

        // OTP submit button — explicit user tap required
        reAuthOtpSubmitButton.setOnClickListener {
            val otp = reAuthOtpInput.text?.toString()?.trim() ?: ""
            if (otp.isEmpty()) {
                showReAuthStatus("Please enter your OTP code.", isError = true)
                return@setOnClickListener
            }
            reAuthOtpSubmitButton.isEnabled = false
            reAuthOtpSubmitButton.text = "Verifying…"
            submitOtpStep(otp)
        }

        // Fingerprint button — explicit user tap
        reAuthFingerprintButton.setOnClickListener {
            reAuthFingerprintButton.isEnabled = false
            reAuthFaceButton.isEnabled = false
            promptBiometric("FINGERPRINT", pendingChallengeId) { assertion ->
                onBiometricSuccess("FINGERPRINT", assertion)
            }
        }

        // Face ID button - explicit user tap
        reAuthFaceButton.setOnClickListener {
            reAuthFingerprintButton.isEnabled = false
            reAuthFaceButton.isEnabled = false
            promptBiometric("FACE", pendingChallengeId) { assertion ->
                onBiometricSuccess("FACE", assertion)
            }
        }

        // Cancel - return to login form cleanly
        reAuthCancelLink.setOnClickListener {
            resetReAuthState()
            statusText.text = "Verification cancelled. Please log in again."
        }

        // Show success banner when arriving from registration
        if (intent.getBooleanExtra("registered", false)) {
            statusText.text = "Account created successfully. Please sign in."
        }

        // "Create Account" link - navigates to RegisterActivity
        findViewById<TextView>(R.id.createAccountLink).setOnClickListener {
            startActivity(Intent(this, RegisterActivity::class.java))
        }
    }

    private fun showVeryHighRiskBlock() {
        loginCard.alpha = 0.3f
        statusText.text = ""
        // Show block overlay via a simple alert dialog
        val builder = android.app.AlertDialog.Builder(this)
        builder.setTitle("Access Blocked")
        builder.setMessage(
            "Our security system has detected critical risk indicators on this session.\n\n" +
            "For your protection, this login attempt has been blocked.\n\n" +
            "This is a demo bank, so there is no support line to call."
        )
        builder.setPositiveButton("OK") { _, _ -> loginCard.alpha = 1.0f }
        builder.setCancelable(false)
        builder.show()
    }

    // ---------------------------------------------------------------------------
    //  NAVIGATION
    // ---------------------------------------------------------------------------

    /** Lands on `DashboardActivity` on every `allow`.
     *  If no KeyStore key is bound yet, triggers a BiometricPrompt for enrollment
     *  (CryptoObject signs the server nonce), then navigates. Already-enrolled devices
     *  navigate directly. */
    private fun goToDashboard(body: JSONObject) {
        val sessionToken = body.optString("session_token", "")
        if (sessionToken.isNotEmpty() && !BiometricEnrollmentManager.isKeyBound()) {
            triggerEnrollmentThenNavigate(sessionToken, body)
        } else {
            navigateToDashboard(body, sessionToken)
        }
    }

    /** Generate the KeyStore key, fetch the server enrollment nonce, show a BiometricPrompt
     *  with the CryptoObject so the OS requires a fresh biometric before signing.
     *  On success the signed nonce is POSTed to bind-biometric then Dashboard opens.
     *  On skip / error enrollment is skipped silently and Dashboard opens anyway. */
    private fun triggerEnrollmentThenNavigate(sessionToken: String, loginBody: JSONObject) {
        CoroutineScope(Dispatchers.Main).launch {
            try {
                val generated = withContext(Dispatchers.IO) {
                    BiometricEnrollmentManager.generateKeyIfAbsent()
                }
                if (!generated) { navigateToDashboard(loginBody, sessionToken); return@launch }

                val challenge = withContext(Dispatchers.IO) {
                    BiometricEnrollmentManager.fetchEnrollChallenge(client, sessionToken)
                }
                if (challenge == null) { navigateToDashboard(loginBody, sessionToken); return@launch }

                val sig = BiometricEnrollmentManager.prepareSignature(challenge.nonce)
                if (sig == null) { navigateToDashboard(loginBody, sessionToken); return@launch }

                val executor = ContextCompat.getMainExecutor(this@LoginActivity)
                val prompt = BiometricPrompt(
                    this@LoginActivity, executor,
                    object : BiometricPrompt.AuthenticationCallback() {
                        override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                            CoroutineScope(Dispatchers.IO).launch {
                                val pubPem = BiometricEnrollmentManager.getPublicKeyPem()
                                val sigBytes = result.cryptoObject?.signature?.sign()
                                val sigB64 = sigBytes?.let { Base64.encodeToString(it, Base64.NO_WRAP) }
                                if (pubPem != null && sigB64 != null) {
                                    runCatching {
                                        client.bindBiometric(sessionToken, challenge.deviceId, challenge.nonce, pubPem, sigB64)
                                    }
                                }
                                withContext(Dispatchers.Main) { navigateToDashboard(loginBody, sessionToken) }
                            }
                        }
                        override fun onAuthenticationError(code: Int, errString: CharSequence) {
                            navigateToDashboard(loginBody, sessionToken)
                        }
                        override fun onAuthenticationFailed() { /* user can retry */ }
                    },
                )
                val info = BiometricPrompt.PromptInfo.Builder()
                    .setTitle("Set up secure device binding")
                    .setSubtitle("Authenticate to link this device to your account")
                    .setNegativeButtonText("Skip")
                    .build()
                prompt.authenticate(info, BiometricPrompt.CryptoObject(sig))
            } catch (_: Exception) {
                navigateToDashboard(loginBody, sessionToken)
            }
        }
    }

    private fun navigateToDashboard(body: JSONObject, sessionToken: String) {
        val intent = Intent(this@LoginActivity, DashboardActivity::class.java)
        intent.putExtra(DashboardActivity.EXTRA_SESSION_TOKEN, sessionToken.ifEmpty { null })
        intent.putExtra(DashboardActivity.EXTRA_USERNAME, currentUsername)
        if (!body.isNull("trust_score"))
            intent.putExtra(DashboardActivity.EXTRA_TRUST_SCORE, body.optDouble("trust_score"))
        if (!body.isNull("behavior_match_score"))
            intent.putExtra(DashboardActivity.EXTRA_BEHAVIOR_MATCH, body.optDouble("behavior_match_score"))
        if (!body.isNull("device_trust"))
            intent.putExtra(DashboardActivity.EXTRA_DEVICE_TRUST, body.optDouble("device_trust"))
        startActivity(intent)
        finish()
    }

    // ---------------------------------------------------------------------------
    //  CALIBRATION + TRUST RENDERING
    // ---------------------------------------------------------------------------

    /** "Security Profile Calibration N/10" banner. */
    private fun renderCalibration(body: JSONObject) {
        val view = findViewById<TextView>(R.id.calibrationText)
        val enrollment = body.optJSONObject("enrollment")
        if (enrollment == null) { view.text = ""; return }
        view.text = if (enrollment.optBoolean("complete")) {
            "✓ Security profile calibrated — identity verification active."
        } else {
            "Security Profile Calibration ${enrollment.optInt("collected")}/${enrollment.optInt("required")}"
        }
    }

    /** Identity-gated Trust Score + per-user behavior match. */
    private fun renderTrust(body: JSONObject) {
        val view = findViewById<TextView>(R.id.trustText)
        if (body.isNull("trust_score")) { view.text = ""; return }
        val trust = body.optDouble("trust_score")
        val match = if (body.isNull("behavior_match_score")) "calibrating…"
                    else "${body.optDouble("behavior_match_score").toInt()}%"
        view.text = "Trust ${trust.toInt()}/100 Â· Behavior match $match"
    }

    // ---------------------------------------------------------------------------
    //  ADAPTIVE RE-AUTHENTICATION — ENTRY POINT
    // ---------------------------------------------------------------------------

    /** Called when the backend returns `action=verify`.
     *
     * Instead of silently auto-submitting any code, this method:
     *   1. Reads risk_band and step_up from the server response.
     *   2. Makes the re-auth panel VISIBLE with appropriate risk badging.
     *   3. Shows OTP entry for light assurance (medium risk).
     *   4. Shows Step 1 (OTP) + Step 2 (Biometric) indicators for strong assurance.
     *   5. Waits for the user to explicitly tap the verify/biometric buttons.
     */
    private fun handleVerify(body: JSONObject) {
        val stepUp = body.optJSONObject("step_up")
        if (stepUp == null) {
            statusText.text = "Step-up required — missing challenge details."
            return
        }
        pendingChallengeId = stepUp.optString("challenge_id")
        val factor = stepUp.optString("challenge_type")
        val secondFactor = if (stepUp.isNull("second_factor")) null else stepUp.optString("second_factor")
        val assurance = stepUp.optString("assurance", "light")
        val riskBand = body.optString("risk_band", "medium")
        val riskScore = body.optDouble("risk_score", 0.0)

        pendingSecondFactor = secondFactor
        pendingAssurance = assurance
        pendingRiskBand = riskBand
        stepUpAttempts = 0
        otpVerified = false

        statusText.text = ""

        android.util.Log.d("DemoAuthFlow", "Entered Re-Auth Panel: RiskBand=$riskBand, Factor=$factor, SecondFactor=$secondFactor")

        // ── Update re-auth card visuals ──────────────────────────────────────
        showReAuthCard(riskBand, riskScore, assurance, factor, secondFactor)
    }

    // ---------------------------------------------------------------------------
    //  RE-AUTH PANEL RENDERING
    // ---------------------------------------------------------------------------

    private fun showReAuthCard(
        riskBand: String,
        riskScore: Double,
        assurance: String,
        factor: String,
        secondFactor: String?,
    ) {
        // Risk badge color + label
        val (badgeColor, badgeLabel, riskLabelText) = when (riskBand) {
            "high", "very_high" -> Triple(Color.parseColor("#DC2626"), "HIGH", "High Risk — Enhanced verification required")
            "medium"            -> Triple(Color.parseColor("#D97706"), "MEDIUM", "Medium Risk — Additional verification required")
            else                -> Triple(Color.parseColor("#0369A1"), riskBand.uppercase(), "Elevated Risk — Please verify your identity")
        }
        reAuthRiskBadge.text = badgeLabel
        reAuthRiskBadge.chipBackgroundColor = android.content.res.ColorStateList.valueOf(badgeColor)
        reAuthRiskLabel.text = riskLabelText

        // Reason explanation
        val reasonText = buildReasonText(riskBand, assurance, factor, secondFactor)
        reAuthReasonText.text = reasonText

        val isTwoFactor = assurance == "strong" && secondFactor != null

        // Step indicator: show only for 2FA
        if (isTwoFactor) {
            reAuthStepRow.visibility = View.VISIBLE
            reAuthStep2Label.text = secondFactor ?: "Biometric"
            // Step 1 active, step 2 pending
            activateStep(1)
        } else {
            reAuthStepRow.visibility = View.GONE
        }

        // OTP section: always shown first (OTP/MPIN factors or first step of 2FA)
        if (factor == "OTP" || factor == "MPIN" || isTwoFactor) {
            reAuthOtpInput.setText("")
            reAuthOtpInput.hint = if (factor == "MPIN") "Enter MPIN" else "Enter 6-digit OTP"
            reAuthOtpSubmitButton.text = if (isTwoFactor) "Verify OTP (Step 1)" else "Verify OTP"
            reAuthOtpSubmitButton.isEnabled = true
            reAuthOtpSection.visibility = View.VISIBLE
        } else {
            // Direct biometric (light assurance with biometric factor — future)
            reAuthOtpSection.visibility = View.GONE
        }

        // Biometric section: show immediately only for non-OTP single-factor challenges
        if (!isTwoFactor && (factor == "FINGERPRINT" || factor == "FACE" || factor == "PASSKEY")) {
            reAuthBiometricTitle.text = "Tap to verify with ${factor.lowercase().replaceFirstChar { it.uppercase() }}"
            reAuthBiometricSection.visibility = View.VISIBLE
        } else {
            // For 2FA biometric section is revealed after OTP succeeds in submitOtpStep()
            reAuthBiometricSection.visibility = View.GONE
        }

        reAuthStatusText.visibility = View.GONE
        reAuthRetryText.visibility = View.GONE
        reAuthCard.visibility = View.VISIBLE

        // Scroll to re-auth card
        reAuthCard.requestFocus()
    }

    private fun buildReasonText(riskBand: String, assurance: String, factor: String, secondFactor: String?): String {
        return when {
            riskBand in listOf("high", "very_high") && secondFactor != null ->
                "Our AI detected a high-risk pattern in this session (risk band: $riskBand). " +
                "Two-step verification is required: first confirm your OTP, then verify with biometrics."
            riskBand == "medium" ->
                "Our AI detected elevated risk in this session (risk band: $riskBand). " +
                "Please confirm your identity with a one-time password to continue."
            assurance == "strong" ->
                "Security policy requires strong verification for this session. " +
                "Please complete both OTP and biometric verification steps."
            else ->
                "Our security system detected unusual patterns. Please verify your identity to continue."
        }
    }

    private fun activateStep(step: Int) {
        val activeColor = ContextCompat.getColor(this, R.color.bank_primary)
        val dimColor = ContextCompat.getColor(this, R.color.bank_text_muted)

        when (step) {
            1 -> {
                reAuthStep1Bubble.alpha = 1.0f
                reAuthStep1Bubble.setTextColor(Color.WHITE)
                reAuthStep2Bubble.alpha = 0.4f
                reAuthStep2Label.setTextColor(dimColor)
                reAuthStepLine.setBackgroundColor(dimColor)
            }
            2 -> {
                reAuthStep1Bubble.alpha = 1.0f
                reAuthStep1Bubble.setTextColor(Color.WHITE)
                reAuthStep2Bubble.alpha = 1.0f
                reAuthStep2Bubble.setTextColor(Color.WHITE)
                reAuthStep2Label.setTextColor(activeColor)
                reAuthStepLine.setBackgroundColor(activeColor)
            }
        }
    }

    private fun showReAuthStatus(message: String, isError: Boolean) {
        reAuthStatusText.text = message
        reAuthStatusText.setTextColor(
            if (isError) Color.parseColor("#DC2626") else Color.parseColor("#16A34A")
        )
        reAuthStatusText.visibility = View.VISIBLE
    }

    // ---------------------------------------------------------------------------
    //  OTP STEP SUBMISSION
    // ---------------------------------------------------------------------------

    /** Submits the OTP code to the backend.
     *
     * For single-factor (light assurance): submits the plain OTP.
     * For two-factor (strong assurance): the OTP alone never opens a session. The gateway
     * answers 200 with action=verify, and the same challenge then has to be answered with a
     * signature from this device's biometric-gated key (see finishTwoFactorLogin). A wrong
     * OTP is a 401. */
    private fun submitOtpStep(otpCode: String) {
        val isTwoFactor = pendingAssurance == "strong" && pendingSecondFactor != null

        CoroutineScope(Dispatchers.Main).launch {
            try {
                val res = withContext(Dispatchers.IO) {
                    client.verifyStepUp(pendingChallengeId, otpCode)
                }
                val body = res.body
                val action = body.optString("action")

                if (action == "allow" && !isTwoFactor) {
                    // Single-factor OTP succeeded — grant access
                    showReAuthStatus("✓ OTP verified. Granting access…", isError = false)
                    reAuthOtpSection.visibility = View.GONE
                    goToDashboard(body)
                } else if (isTwoFactor && res.status == 200 && action == "verify") {
                    // The gateway accepted the OTP and now wants the KeyStore signature for
                    // the same challenge. No session exists until it has checked that too.
                    otpVerified = true
                    showReAuthStatus("✓ OTP verified. Now complete biometric verification.", isError = false)
                    reAuthOtpSection.visibility = View.GONE
                    activateStep(2)

                    // Show biometric section for second factor
                    val sf = pendingSecondFactor ?: "FINGERPRINT"
                    android.util.Log.d("DemoAuthFlow", "Entered Step 2: Biometric verification ($sf)")
                    reAuthBiometricTitle.text = "Step 2: Verify with ${sf.lowercase().replaceFirstChar { it.uppercase() }}"
                    reAuthBiometricSection.visibility = View.VISIBLE

                    // Re-enable biometric buttons
                    reAuthFingerprintButton.isEnabled = true
                    reAuthFaceButton.isEnabled = true
                } else if (action == "verify") {
                    // Wrong OTP — increment attempt counter
                    stepUpAttempts++
                    val remaining = maxAttempts - stepUpAttempts
                    reAuthOtpSubmitButton.isEnabled = true
                    reAuthOtpSubmitButton.text = if (isTwoFactor) "Verify OTP (Step 1)" else "Verify OTP"
                    reAuthOtpInput.setText("")
                    reAuthOtpInput.requestFocus()
                    showReAuthStatus("✗ Incorrect OTP. Please try again.", isError = true)
                    if (remaining > 0) {
                        reAuthRetryText.text = "$remaining attempt${if (remaining == 1) "" else "s"} remaining"
                        reAuthRetryText.visibility = View.VISIBLE
                    }
                } else {
                    // Blocked — attempts exhausted
                    onStepUpBlocked("Maximum verification attempts exceeded. Access denied.")
                }
            } catch (e: Exception) {
                reAuthOtpSubmitButton.isEnabled = true
                reAuthOtpSubmitButton.text = if (isTwoFactor) "Verify OTP (Step 1)" else "Verify OTP"
                showReAuthStatus("Network error: ${e.message}", isError = true)
            }
        }
    }

    // ---------------------------------------------------------------------------
    //  BIOMETRIC STEP
    // ---------------------------------------------------------------------------

    /**
     * Show a real BiometricPrompt gated by a KeyStore CryptoObject so the OS enforces
     * a fresh fingerprint/face scan before the private key can be used to sign.
     *
     * If the device key is bound ([BiometricEnrollmentManager.isKeyBound]), a Signature
     * pre-loaded with [nonceToSign] is wrapped in CryptoObject; on success the OS unlocks
     * the key and [onSuccess] receives "keystore-sig:<base64>" (server-verifiable via the
     * stored public key). If the key is not yet bound (enrollment still in progress) the
     * prompt runs without CryptoObject and [onSuccess] receives "biometric-$factor-ok"
     * as a graceful fallback.
     */
    private fun promptBiometric(
        factor: String,
        nonceToSign: String,
        onSuccess: (assertion: String) -> Unit,
    ) {
        val sig = if (nonceToSign.isNotEmpty()) BiometricEnrollmentManager.prepareSignature(nonceToSign) else null
        val executor = ContextCompat.getMainExecutor(this)
        val prompt = BiometricPrompt(
            this, executor,
            object : BiometricPrompt.AuthenticationCallback() {
                override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                    val assertion = if (sig != null) {
                        runCatching {
                            val bytes = result.cryptoObject?.signature?.sign()
                            "keystore-sig:" + Base64.encodeToString(bytes, Base64.NO_WRAP)
                        }.getOrElse { "biometric-$factor-ok" }
                    } else {
                        "biometric-$factor-ok"
                    }
                    onSuccess(assertion)
                }
                override fun onAuthenticationError(code: Int, errString: CharSequence) {
                    reAuthFingerprintButton.isEnabled = true
                    reAuthFaceButton.isEnabled = true
                    showReAuthStatus("Biometric error: $errString", isError = true)
                }
                override fun onAuthenticationFailed() {
                    reAuthFingerprintButton.isEnabled = true
                    reAuthFaceButton.isEnabled = true
                    showReAuthStatus("Biometric not recognised -- try again.", isError = true)
                }
            },
        )
        val info = BiometricPrompt.PromptInfo.Builder()
            .setTitle("Verify it's you")
            .setSubtitle("Confirm with ${factor.lowercase().replaceFirstChar { it.uppercase() }} to continue")
            .setNegativeButtonText("Cancel")
            .build()
        if (sig != null) {
            prompt.authenticate(info, BiometricPrompt.CryptoObject(sig))
        } else {
            prompt.authenticate(info)
        }
    }

    /** [assertion] is "keystore-sig:<b64>" when CryptoObject signed the challenge, or
     *  "biometric-$factor-ok" as a fallback when the key was not yet enrolled. */
    private fun onBiometricSuccess(factor: String, assertion: String) {
        showReAuthStatus("✓ Biometric verified. Granting access…", isError = false)
        reAuthBiometricSection.visibility = View.GONE

        if (pendingAssurance == "strong" && otpVerified) {
            finishTwoFactorLogin(assertion)
        } else {
            submitBiometricAssertion(assertion)
        }
    }

    /** Single-factor biometric: submit to backend. */
    private fun submitBiometricAssertion(assertion: String) {
        CoroutineScope(Dispatchers.Main).launch {
            try {
                val res = withContext(Dispatchers.IO) {
                    client.verifyStepUp(pendingChallengeId, assertion)
                }
                if (res.body.optString("action") == "allow") {
                    goToDashboard(res.body)
                } else {
                    onStepUpBlocked("Biometric verification failed. Access denied.")
                }
            } catch (e: Exception) {
                reAuthFingerprintButton.isEnabled = true
                reAuthFaceButton.isEnabled = true
                showReAuthStatus("Network error: ${e.message}", isError = true)
            }
        }
    }

    /** Second factor: send the signature made by the biometric-gated key. The gateway checks
     *  it against the public key bound to this device before it issues a session. */
    private fun finishTwoFactorLogin(assertion: String) {
        submitBiometricAssertion(assertion)
    }

    // ---------------------------------------------------------------------------
    //  BLOCK / RESET
    // ---------------------------------------------------------------------------

    private fun onStepUpBlocked(message: String) {
        reAuthOtpSection.visibility = View.GONE
        reAuthBiometricSection.visibility = View.GONE
        reAuthRetryText.visibility = View.GONE
        showReAuthStatus("🚫 $message", isError = true)
        reAuthCancelLink.text = "Return to login"
    }

    private fun resetReAuthState() {
        reAuthCard.visibility = View.GONE
        reAuthOtpSection.visibility = View.GONE
        reAuthBiometricSection.visibility = View.GONE
        reAuthStatusText.visibility = View.GONE
        reAuthRetryText.visibility = View.GONE
        reAuthStepRow.visibility = View.GONE
        pendingChallengeId = ""
        pendingSecondFactor = null
        pendingAssurance = "light"
        pendingRiskBand = "medium"
        stepUpAttempts = 0
        otpVerified = false
        reAuthCancelLink.text = "Cancel and return to login"
    }

    // ---------------------------------------------------------------------------
    //  BEHAVIOR PAYLOAD CONSTRUCTION
    // ---------------------------------------------------------------------------

    private suspend fun buildBehaviorPayload(action: String): UnsignedBehaviorPayload {
        val device = DeviceFingerprint.compute(this)
        val derivedFeatures =
            MobileFeatures.extract(swipes = touchCapture.drain(), motionSamples = motionCapture.drain()) +
                keystrokeCapture.derivedFeatures()
        keystrokeCapture.reset()
        if (aeModelVersion == null) {
            aeModelVersion = runCatching { client.getAeModel().body.optString("version") }.getOrNull()
        }
        val aeReconError = runCatching { aeScorer.score(derivedFeatures) }.getOrNull()
        return UnsignedBehaviorPayload(
            channel = "mobile",
            source = "mobile_edge",
            device = device,
            action = ActionBlock(type = action),
            keystroke = null, // mobile_edge sends derived_features only, never raw keystroke
            derivedFeatures = derivedFeatures.takeIf { it.isNotEmpty() },
            aeReconError = aeReconError,
            aeModelVersion = if (aeReconError != null) aeModelVersion else null,
            context = ContextBlock(submittedAt = Instant.now().toString(), page = "login"),
        )
    }

    override fun onDestroy() {
        super.onDestroy()
        motionCapture.stop()
        if (aeScorerLazy.isInitialized()) aeScorer.close()
    }
}

