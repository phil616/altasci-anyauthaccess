package com.altasci.aaa.authenticator.data

import android.os.Looper
import com.altasci.aaa.authenticator.BuildConfig
import com.altasci.aaa.authenticator.diagnostics.NetworkRequestException
import com.altasci.aaa.authenticator.diagnostics.NetworkTrace
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InterruptedIOException
import java.net.ConnectException
import java.net.URI
import java.net.UnknownHostException
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLException
import javax.net.ssl.SSLHandshakeException
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeout
import okhttp3.Call
import okhttp3.Callback
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import org.json.JSONObject

/** Shared bounded transport. Mutating requests are never retried or redirected automatically. */
class ApiClient(client: OkHttpClient = sharedClient) {
    private val transport =
        client
            .newBuilder()
            .eventListenerFactory { call ->
                requireNotNull(call.request().tag(NetworkTrace::class.java))
            }
            .build()

    fun validateOrigin(origin: String) {
        val uri =
            try {
                URI(origin)
            } catch (_: Exception) {
                error("服务器地址格式无效，请填写完整 HTTPS 地址")
            }
        require(
            uri.userInfo == null &&
                uri.query == null &&
                uri.fragment == null &&
                !uri.host.isNullOrBlank() &&
                uri.path in listOf("", "/")
        ) {
            "服务器地址必须是无路径、账号或参数的 HTTPS 地址"
        }
        val debugLoopback =
            BuildConfig.DEBUG &&
                uri.scheme == "http" &&
                uri.host in listOf("127.0.0.1", "localhost", "10.0.2.2")
        require(uri.scheme == "https" || debugLoopback) { "正式连接必须使用 HTTPS；仅调试构建允许本机回环 HTTP" }
    }

    private fun build(
        origin: String,
        path: String,
        method: String,
        token: String?,
        body: JSONObject?,
    ): Call {
        validateOrigin(origin)
        require(path.startsWith("/") && !path.startsWith("//"))
        val bytes = body?.toString()?.toByteArray(Charsets.UTF_8)
        require(bytes == null || bytes.size <= 65536) { "请求数据超过限制" }
        val trace = NetworkTrace(path)
        val request =
            Request.Builder()
                .url(origin.trimEnd('/') + path)
                .tag(NetworkTrace::class.java, trace)
                .header("X-Request-ID", trace.requestId)
                .header("Accept", "application/json")
                .header("Cache-Control", "no-store")
        if (token != null) request.header("Authorization", "Bearer $token")
        request.method(
            method,
            bytes?.toRequestBody("application/json; charset=utf-8".toMediaType())
                ?: if (method == "POST") ByteArray(0).toRequestBody(null) else null,
        )
        return transport.newCall(request.build())
    }

    suspend fun request(
        origin: String,
        path: String,
        method: String = "GET",
        token: String? = null,
        body: JSONObject? = null,
    ): JSONObject {
        val call = build(origin, path, method, token, body)
        return withTimeout(16_000) {
            suspendCancellableCoroutine { continuation ->
                continuation.invokeOnCancellation { call.cancel() }
                call.enqueue(
                    object : Callback {
                        override fun onFailure(call: Call, e: IOException) {
                            if (continuation.isActive)
                                continuation.resumeWithException(friendly(e, call))
                        }

                        override fun onResponse(call: Call, response: Response) {
                            try {
                                val result = response.use { decode(it) }
                                if (continuation.isActive) continuation.resume(result)
                            } catch (failure: Exception) {
                                if (continuation.isActive)
                                    continuation.resumeWithException(friendly(failure, call))
                            }
                        }
                    }
                )
            }
        }
    }

    /** Blocking convenience for non-UI callers and transport instrumentation. */
    fun call(
        origin: String,
        path: String,
        method: String = "GET",
        token: String? = null,
        body: JSONObject? = null,
    ): JSONObject {
        check(Looper.myLooper() != Looper.getMainLooper()) { "网络操作不能在界面主线程执行" }
        val call = build(origin, path, method, token, body)
        try {
            return call.execute().use { decode(it) }
        } catch (failure: Exception) {
            throw friendly(failure, call)
        }
    }

    private fun decode(response: Response): JSONObject {
        val output = ByteArrayOutputStream()
        response.body.byteStream().use { stream ->
            val buffer = ByteArray(4096)
            while (true) {
                val count = stream.read(buffer)
                if (count < 0) break
                require(output.size() + count <= 524288) { "服务器响应超过限制" }
                output.write(buffer, 0, count)
            }
        }
        val data = runCatching { JSONObject(output.toString("UTF-8")) }.getOrNull()
        val status = response.code
        if (status in 300..399)
            throw IOException("HTTP $status：接口被反代重定向，请使用最终服务地址，并将 /api/v1/ 原样转发到 AnyAuth")
        if (status !in 200..299) {
            val code =
                data?.optJSONObject("error")?.optString("code")?.takeIf {
                    it.matches(Regex("[A-Z_]{1,64}"))
                } ?: "REQUEST_FAILED"
            val hint =
                when {
                    status == 403 && data == null -> "CDN/WAF 或反代拒绝了 App 请求，请检查是否对接口启用了浏览器验证"
                    status == 404 -> "检查反代是否完整转发 /api/v1/ 路径"
                    code in
                        listOf(
                            "ENROLLMENT_EXPIRED",
                            "INVALID_ENROLLMENT",
                            "ENROLLMENT_ALREADY_USED",
                        ) -> "请在 Web 重新生成一次性绑定信息"
                    code == "ATTESTATION_REQUIRED" || code == "INVALID_ATTESTATION" ->
                        "无法验证此设备的硬件密钥证明；请检查系统状态，或只登记确认级"
                    status == 429 -> "请求过于频繁，请稍后重试"
                    status >= 500 -> "服务端暂时不可用，请检查服务日志和数据库状态"
                    else -> "请检查绑定信息和服务端状态"
                }
            throw IOException("HTTP $status / $code：$hint")
        }
        return data
            ?: throw IOException("HTTP $status：服务器未返回 JSON，请检查反代是否将 /api/v1/ 转发到了 AnyAuth，而非网页或登录页")
    }

    private fun friendly(failure: Exception, call: Call): Exception {
        val trace = requireNotNull(call.request().tag(NetworkTrace::class.java))
        val hint =
            when (failure) {
                is UnknownHostException -> "无法解析服务器域名，请检查地址和设备 DNS"
                is InterruptedIOException -> trace.timeoutHint()
                is SSLHandshakeException -> "HTTPS 证书校验失败，请检查证书链、域名及手机时间"
                is SSLException -> "TLS 连接失败，请检查反代 HTTPS 配置"
                is ConnectException -> "无法连接服务器，请检查服务端口、防火墙及局域网访问权限"
                is SecurityException -> "网络访问未获授权，请允许应用的网络及局域网权限"
                else -> null
            }
        // Preserve structured HTTP errors; attach a safe per-request trace to exported failures.
        return NetworkRequestException(hint ?: failure.message.orEmpty(), failure, trace.snapshot())
    }

    companion object {
        private val sharedClient =
            OkHttpClient.Builder()
                .connectTimeout(8, TimeUnit.SECONDS)
                .readTimeout(10, TimeUnit.SECONDS)
                .writeTimeout(10, TimeUnit.SECONDS)
                .callTimeout(15, TimeUnit.SECONDS)
                .followRedirects(false)
                .followSslRedirects(false)
                .retryOnConnectionFailure(false)
                .build()
    }
}
