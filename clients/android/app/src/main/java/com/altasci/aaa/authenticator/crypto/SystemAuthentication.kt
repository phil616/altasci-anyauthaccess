package com.altasci.aaa.authenticator.crypto

import android.app.KeyguardManager
import androidx.biometric.BiometricManager
import androidx.biometric.BiometricPrompt
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity
import androidx.lifecycle.Lifecycle
import com.altasci.aaa.authenticator.diagnostics.AppDiagnostics
import java.lang.ref.WeakReference
import java.util.concurrent.atomic.AtomicBoolean
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.first
import org.json.JSONObject

/** Each prompt owns its continuation. Destruction and cancellation always terminate the wait. */
object SystemAuthentication {
    @Volatile private var activity = WeakReference<FragmentActivity>(null)
    @Volatile private var active: Session? = null

    fun bind(host: FragmentActivity) {
        active?.takeIf { it.host !== host }?.cancel("认证界面已重建，请重新操作")
        activity = WeakReference(host)
    }

    fun unbind(host: FragmentActivity) {
        active?.takeIf { it.host === host }?.cancel("认证界面已关闭，请重新操作")
        if (activity.get() === host) activity.clear()
    }

    fun availableLevels(): List<String> {
        val context = activity.get()?.applicationContext ?: return listOf("confirm")
        return buildList {
            add("confirm")
            runCatching {
                context.getSystemService(KeyguardManager::class.java)?.isDeviceSecure == true
            }
                .onSuccess { if (it) add("password") }
                .onFailure { AppDiagnostics.record("lockscreen-capability", it) }
            runCatching {
                BiometricManager.from(context)
                    .canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_STRONG) ==
                    BiometricManager.BIOMETRIC_SUCCESS
            }
                .onSuccess { if (it) add("bio") }
                .onFailure { AppDiagnostics.record("biometric-capability", it) }
        }
    }

    private class Session(
        val host: FragmentActivity,
        val continuation: CancellableContinuation<String>,
    ) {
        private val finished = AtomicBoolean(false)
        private val signing = AtomicBoolean(false)
        var prompt: BiometricPrompt? = null
        var work: Job? = null

        fun finish(result: Result<String>) {
            if (!finished.compareAndSet(false, true)) return
            if (active === this) active = null
            if (continuation.isActive) continuation.resumeWith(result)
        }

        fun cancel(message: String) {
            ContextCompat.getMainExecutor(host).execute {
                if (finished.get()) return@execute
                work?.cancel()
                runCatching { prompt?.cancelAuthentication() }
                    .onFailure { AppDiagnostics.record("cancel-system-authentication", it) }
                finish(Result.failure(IllegalStateException(message)))
            }
        }

        fun signed(
            result: BiometricPrompt.AuthenticationResult,
            signature: java.security.Signature,
            input: String,
            level: String,
        ) {
            if (finished.get() || !signing.compareAndSet(false, true)) return
            work =
                CoroutineScope(continuation.context).launch(Dispatchers.IO) {
                    try {
                        val expected =
                            if (level == "bio") BiometricPrompt.AUTHENTICATION_RESULT_TYPE_BIOMETRIC
                            else BiometricPrompt.AUTHENTICATION_RESULT_TYPE_DEVICE_CREDENTIAL
                        check(result.authenticationType == expected) { "系统返回了不匹配的认证类型" }
                        val operation = result.cryptoObject?.signature ?: error("系统未授权本次签名")
                        check(operation === signature) { "系统认证与签名操作不匹配" }
                        operation.update(input.toByteArray(Charsets.US_ASCII))
                        val token = Jws.finishSignature(input, operation.sign())
                        ensureActive()
                        finish(Result.success(token))
                    } catch (failure: Exception) {
                        finish(Result.failure(failure))
                    }
                }
        }
    }

    suspend fun sign(
        keys: DeviceKeys,
        alias: String,
        payload: JSONObject,
        level: String,
        title: String,
    ): String {
        if (level == "confirm") return withContext(Dispatchers.IO) { keys.sign(alias, payload) }
        require(withContext(Dispatchers.IO) { level in availableLevels() }) {
            "设备尚未启用此系统认证方式，请先在 Android 设置中配置"
        }
        val (input, signature) =
            withContext(Dispatchers.IO) {
                Jws.signingInput(payload, keys.publicKey(alias)) to keys.signature(alias)
            }
        return showPrompt(
            title = if (level == "bio") "生物级认证" else "密码级认证",
            subtitle = title,
            authenticators =
                if (level == "bio") BiometricManager.Authenticators.BIOMETRIC_STRONG
                else BiometricManager.Authenticators.DEVICE_CREDENTIAL,
            signature = signature,
        ) { session, result ->
            session.signed(result, signature, input, level)
        }
    }

    /** Local app entry protection accepts any supported biometric or the device screen lock. */
    suspend fun authenticateDevice(title: String) {
        val host = activity.get() ?: error("请返回应用前台后重试认证")
        val authenticators =
            BiometricManager.Authenticators.BIOMETRIC_WEAK or
                BiometricManager.Authenticators.DEVICE_CREDENTIAL
        check(
            BiometricManager.from(host).canAuthenticate(authenticators) ==
                BiometricManager.BIOMETRIC_SUCCESS
        ) {
            "请先在 Android 系统设置中启用指纹或锁屏 PIN、图案、密码，再重试"
        }
        showPrompt(title, "使用指纹或系统锁屏凭据验证身份", authenticators) { session, _ ->
            session.finish(Result.success(""))
        }
    }

    private suspend fun showPrompt(
        title: String,
        subtitle: String,
        authenticators: Int,
        signature: java.security.Signature? = null,
        authenticated: (Session, BiometricPrompt.AuthenticationResult) -> Unit,
    ): String {
        return withContext(Dispatchers.Main.immediate) {
            val host = activity.get() ?: error("请返回应用前台后重试认证")
            withTimeoutOrNull(5000) {
                host.lifecycle.currentStateFlow.first {
                    it.isAtLeast(Lifecycle.State.RESUMED) || it == Lifecycle.State.DESTROYED
                }
            } ?: error("请将应用切回前台后重新认证")
            check(
                !host.isFinishing && !host.isDestroyed && !host.supportFragmentManager.isStateSaved
            ) {
                "认证界面已关闭，请重试"
            }
            check(active == null) { "已有系统认证正在进行，请稍后重试" }
            try {
                withTimeout(90_000) {
                    suspendCancellableCoroutine { continuation ->
                        val session = Session(host, continuation)
                        active = session
                        continuation.invokeOnCancellation { session.cancel("系统认证已取消，请重新操作") }
                        try {
                            val callback =
                                object : BiometricPrompt.AuthenticationCallback() {
                                    override fun onAuthenticationError(
                                        code: Int,
                                        message: CharSequence,
                                    ) {
                                        session.finish(
                                            Result.failure(
                                                IllegalStateException("系统认证未完成：$message")
                                            )
                                        )
                                    }

                                    override fun onAuthenticationSucceeded(
                                        result: BiometricPrompt.AuthenticationResult
                                    ) {
                                        authenticated(session, result)
                                    }
                                }
                            session.prompt =
                                BiometricPrompt(host, ContextCompat.getMainExecutor(host), callback)
                            val builder =
                                BiometricPrompt.PromptInfo.Builder()
                                    .setTitle(title)
                                    .setSubtitle(subtitle.take(100))
                                    .setConfirmationRequired(true)
                                    .setAllowedAuthenticators(authenticators)
                            if (
                                authenticators and
                                    BiometricManager.Authenticators.DEVICE_CREDENTIAL == 0
                            )
                                builder.setNegativeButtonText("取消")
                            if (signature == null) session.prompt!!.authenticate(builder.build())
                            else
                                session.prompt!!.authenticate(
                                    builder.build(),
                                    BiometricPrompt.CryptoObject(signature),
                                )
                        } catch (failure: Exception) {
                            AppDiagnostics.record("launch-system-authentication", failure)
                            session.cancel("无法启动系统认证，请检查锁屏设置后重试")
                        }
                    }
                }
            } catch (_: TimeoutCancellationException) {
                error("系统认证等待超时，请重新操作")
            }
        }
    }
}
