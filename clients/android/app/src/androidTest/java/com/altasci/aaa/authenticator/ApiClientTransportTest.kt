package com.altasci.aaa.authenticator

import com.altasci.aaa.authenticator.data.ApiClient
import com.altasci.aaa.authenticator.diagnostics.NetworkRequestException
import java.io.IOException
import java.net.InetAddress
import java.net.ServerSocket
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.*
import okhttp3.OkHttpClient
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class ApiClientTransportTest {
    private fun exchange(status: String, response: String, run: (String) -> Unit): String {
        ServerSocket(0, 1, InetAddress.getByName("127.0.0.1")).use { server ->
            server.soTimeout = 10000
            val executor = Executors.newSingleThreadExecutor()
            val received =
                executor.submit<String> {
                    server.accept().use { socket ->
                        socket.soTimeout = 10000
                        val input = socket.getInputStream()
                        val header = StringBuilder()
                        while (!header.endsWith("\r\n\r\n")) header.append(input.read().toChar())
                        val size =
                            Regex("Content-Length: (\\d+)", RegexOption.IGNORE_CASE)
                                .find(header)
                                ?.groupValues
                                ?.get(1)
                                ?.toInt() ?: 0
                        val bytes = ByteArray(size)
                        var offset = 0
                        while (offset < size) offset += input.read(bytes, offset, size - offset)
                        val payload = response.toByteArray(Charsets.UTF_8)
                        socket.getOutputStream().use { out ->
                            out.write(
                                ("HTTP/1.1 $status\r\nContent-Length: ${payload.size}\r\n" +
                                        "Location: /another-site\r\nConnection: close\r\n\r\n")
                                    .toByteArray()
                            )
                            out.write(payload)
                        }
                        String(bytes, Charsets.UTF_8)
                    }
                }
            try {
                run("http://127.0.0.1:${server.localPort}")
                return received.get(10, TimeUnit.SECONDS)
            } finally {
                executor.shutdownNow()
            }
        }
    }

    @Test
    fun postsUtf8JsonWithCorrectLength() {
        val body = JSONObject().put("name", "我的手机").put("public_key", "line1\nline2")
        val received =
            exchange("200 OK", "{\"status\":\"ok\"}") { origin ->
                assertEquals(
                    "ok",
                    ApiClient()
                        .call(origin, "/api/v1/test", "POST", body = body)
                        .getString("status"),
                )
            }
        assertEquals(body.toString(), JSONObject(received).toString())
    }

    @Test
    fun diagnosesProxyRedirectWithoutFollowingIt() {
        exchange("302 Found", "") { origin ->
            val error =
                assertThrows(IOException::class.java) { ApiClient().call(origin, "/api/v1/test") }
            assertTrue(error.message!!.contains("重定向"))
        }
    }

    @Test
    fun diagnosesHtmlResponseInsteadOfCallingItJsonFailure() {
        exchange("200 OK", "<html>Proxy login</html>") { origin ->
            val error =
                assertThrows(IOException::class.java) { ApiClient().call(origin, "/api/v1/test") }
            assertTrue(error.message!!.contains("反代"))
        }
    }

    @Test
    fun cancellingCoroutineCancelsNetworkCallPromptly(): Unit = runBlocking {
        ServerSocket(0, 1, InetAddress.getByName("127.0.0.1")).use { server ->
            val accepted = CountDownLatch(1)
            val release = CountDownLatch(1)
            val executor = Executors.newSingleThreadExecutor()
            executor.submit {
                server.accept().use {
                    accepted.countDown()
                    release.await(10, TimeUnit.SECONDS)
                }
            }
            val client = OkHttpClient.Builder().callTimeout(10, TimeUnit.SECONDS).build()
            try {
                val task =
                    launch(Dispatchers.Default) {
                        ApiClient(client).request("http://127.0.0.1:${server.localPort}", "/hang")
                    }
                assertTrue(accepted.await(5, TimeUnit.SECONDS))
                val started = System.nanoTime()
                withTimeout(1500) { task.cancelAndJoin() }
                assertTrue(TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started) < 1500)
                assertTrue(client.dispatcher.runningCalls().all { it.isCanceled() })
            } finally {
                release.countDown()
                executor.shutdownNow()
                client.connectionPool.evictAll()
            }
        }
    }

    @Test
    fun totalDeadlineStopsTricklingResponse() {
        ServerSocket(0, 1, InetAddress.getByName("127.0.0.1")).use { server ->
            val executor = Executors.newSingleThreadExecutor()
            executor.submit {
                runCatching {
                    server.accept().use { socket ->
                        val stream = socket.getOutputStream()
                        stream.write(
                            "HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n".toByteArray()
                        )
                        repeat(20) {
                            stream.write(32)
                            stream.flush()
                            Thread.sleep(100)
                        }
                    }
                }
            }
            val client =
                OkHttpClient.Builder()
                    .readTimeout(1, TimeUnit.SECONDS)
                    .callTimeout(400, TimeUnit.MILLISECONDS)
                    .build()
            val started = System.nanoTime()
            try {
                val error =
                    assertThrows(IOException::class.java) {
                        ApiClient(client).call("http://127.0.0.1:${server.localPort}", "/slow")
                    }
                assertTrue(error.message!!.contains("超时"))
                assertTrue(TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started) < 2000)
            } finally {
                executor.shutdownNow()
                client.connectionPool.evictAll()
            }
        }
    }

    @Test
    fun timeoutIdentifiesSubmittedRegistrationAndCorrelatesServerLogs() {
        ServerSocket(0, 1, InetAddress.getByName("127.0.0.1")).use { server ->
            val executor = Executors.newSingleThreadExecutor()
            val release = CountDownLatch(1)
            val headers =
                executor.submit<String> {
                    server.accept().use { socket ->
                        val input = socket.getInputStream()
                        val header = StringBuilder()
                        while (!header.endsWith("\r\n\r\n")) header.append(input.read().toChar())
                        release.await(5, TimeUnit.SECONDS)
                        header.toString()
                    }
                }
            val client = OkHttpClient.Builder().readTimeout(300, TimeUnit.MILLISECONDS).build()
            try {
                val error =
                    assertThrows(NetworkRequestException::class.java) {
                        ApiClient(client)
                            .call(
                                "http://127.0.0.1:${server.localPort}",
                                "/api/v1/enrollment/complete",
                                "POST",
                                body = JSONObject().put("enrollment_token", "SECRET-DO-NOT-EXPORT"),
                            )
                    }
                release.countDown()
                assertTrue(error.message!!.contains("提交设备注册"))
                assertTrue(error.message!!.contains("等待服务器响应"))
                assertEquals("enrollment_complete", error.network.getString("endpoint"))
                assertEquals("awaiting_response_headers", error.network.getString("phase"))
                assertEquals("failed", error.network.getString("outcome"))
                assertTrue(
                    headers
                        .get(5, TimeUnit.SECONDS)
                        .contains("X-Request-ID: ${error.network.getString("request_id")}")
                )
                assertFalse(error.network.toString().contains("SECRET"))
                assertFalse(error.network.toString().contains("127.0.0.1"))
            } finally {
                release.countDown()
                executor.shutdownNow()
                client.connectionPool.evictAll()
            }
        }
    }
}
