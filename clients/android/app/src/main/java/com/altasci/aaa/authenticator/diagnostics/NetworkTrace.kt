package com.altasci.aaa.authenticator.diagnostics

import java.io.IOException
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.Proxy
import java.util.UUID
import okhttp3.Call
import okhttp3.Connection
import okhttp3.EventListener
import okhttp3.Handshake
import okhttp3.Request
import okhttp3.Response
import org.json.JSONArray
import org.json.JSONObject

/** One call only. Never retain a URL, address, header value, request body or exception message. */
class NetworkTrace(path: String) : EventListener() {
    val requestId: String = UUID.randomUUID().toString().replace("-", "")
    private val endpoint =
        when (path) {
            "/healthz" -> "health"
            "/api/v1/enrollment/challenge" -> "enrollment_challenge"
            "/api/v1/enrollment/complete" -> "enrollment_complete"
            else -> "authenticated_api"
        }
    private val started = System.nanoTime()
    private var phase = "queued"
    private var outcome = "running"
    private var protocol = ""
    private var status = 0
    private val events = ArrayDeque<Pair<String, Long>>()

    @Synchronized
    private fun mark(value: String) {
        phase = value
        if (events.size == 24) events.removeFirst()
        events.addLast(value to ((System.nanoTime() - started) / 1_000_000))
    }

    @Synchronized
    fun snapshot(): JSONObject =
        JSONObject()
            .put("request_id", requestId)
            .put("timestamp", System.currentTimeMillis())
            .put("endpoint", endpoint)
            .put("phase", phase)
            .put("outcome", outcome)
            .put("elapsed_ms", (System.nanoTime() - started) / 1_000_000)
            .put("protocol", protocol)
            .put("http_status", status)
            .put(
                "events",
                JSONArray(
                    events.map { (name, at) -> JSONObject().put("phase", name).put("at_ms", at) }
                ),
            )

    override fun callStart(call: Call) = mark("queued")

    override fun dnsStart(call: Call, domainName: String) = mark("dns")

    override fun dnsEnd(call: Call, domainName: String, inetAddressList: List<InetAddress>) =
        mark("dns_done")

    override fun connectStart(call: Call, inetSocketAddress: InetSocketAddress, proxy: Proxy) =
        mark("connect")

    override fun secureConnectStart(call: Call) = mark("tls")

    override fun secureConnectEnd(call: Call, handshake: Handshake?) = mark("tls_done")

    override fun connectionAcquired(call: Call, connection: Connection) {
        synchronized(this) { protocol = connection.protocol().toString() }
        mark("connection_acquired")
    }

    override fun requestHeadersStart(call: Call) = mark("request_headers")

    override fun requestHeadersEnd(call: Call, request: Request) = mark("awaiting_response_headers")

    override fun requestBodyStart(call: Call) = mark("request_body")

    override fun requestBodyEnd(call: Call, byteCount: Long) = mark("awaiting_response_headers")

    override fun responseHeadersStart(call: Call) = mark("awaiting_response_headers")

    override fun responseHeadersEnd(call: Call, response: Response) {
        synchronized(this) { status = response.code }
        mark("response_body")
    }

    override fun responseBodyEnd(call: Call, byteCount: Long) = mark("response_received")

    override fun callEnd(call: Call) {
        synchronized(this) { outcome = "received" }
        AppDiagnostics.network(snapshot())
    }

    override fun callFailed(call: Call, ioe: IOException) {
        synchronized(this) { outcome = if (call.isCanceled()) "cancelled" else "failed" }
        AppDiagnostics.network(snapshot())
    }

    @Synchronized
    fun timeoutHint(): String =
        (when (endpoint) {
            "enrollment_challenge" -> "获取注册挑战："
            "enrollment_complete" -> "提交设备注册："
            "health" -> "检查服务器连接："
            else -> "认证接口："
        }) +
            when (phase) {
                "dns",
                "dns_done",
                "connect" -> "连接服务器超时，请检查手机网络、DNS 与服务入口"
                "tls",
                "tls_done" -> "HTTPS 握手超时，请检查网络与反代的 TLS 配置"
                "request_headers",
                "request_body" -> "发送注册或认证请求超时，请检查上行网络与反代"
                "awaiting_response_headers" -> "请求已发出，等待服务器响应超时；请检查 CDN/WAF、反代及接口日志，勿重复提交注册"
                "response_body" -> "读取服务器响应超时，请检查网络与反代"
                else -> "服务器请求超时，请导出诊断检查具体阶段"
            }
}

class NetworkRequestException(message: String, cause: Exception, val network: JSONObject) :
    IOException(message, cause)
