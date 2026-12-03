package com.altasci.aaa.authenticator.diagnostics

import android.app.ActivityManager
import android.content.Context
import android.os.Build
import com.altasci.aaa.authenticator.BuildConfig
import java.io.File
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.ThreadPoolExecutor
import java.util.concurrent.TimeUnit
import org.json.JSONArray
import org.json.JSONObject

/**
 * Local-only diagnostic data: never record throwable messages, URLs, tokens or enrollment material.
 */
object AppDiagnostics {
    @Volatile private var context: Context? = null
    @Volatile private var operation = ""
    @Volatile private var operationStarted = 0L

    fun operation(label: String) {
        operation = label
        operationStarted = (System.nanoTime() / 1_000_000)
    }

    private val writer =
        ThreadPoolExecutor(
            1,
            1,
            30,
            TimeUnit.SECONDS,
            ArrayBlockingQueue(1),
            { task -> Thread(task, "AnyAuth-diagnostics").apply { isDaemon = true } },
            ThreadPoolExecutor.DiscardOldestPolicy(),
        )

    @Synchronized
    fun install(app: Context) {
        if (context != null) return
        context = app.applicationContext
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, failure ->
            write("uncaught-exception", failure)
            if (previous != null) previous.uncaughtException(thread, failure)
            else {
                android.os.Process.killProcess(android.os.Process.myPid())
                kotlin.system.exitProcess(1)
            }
        }
    }

    fun record(event: String, failure: Throwable) {
        writer.execute { write(event, failure) }
    }

    fun network(snapshot: JSONObject) {
        val data = snapshot.toString()
        writer.execute {
            runCatching { context?.let { File(it.filesDir, "last-network.json").writeText(data) } }
        }
    }

    private fun write(event: String, failure: Throwable) {
        runCatching {
            val app = context ?: return
            val causes = JSONArray()
            var error: Throwable? = failure
            repeat(6) {
                val current = error ?: return@repeat
                val item =
                    JSONObject()
                        .put("type", current.javaClass.name)
                        .put("frames", JSONArray(current.stackTrace.take(40).map { it.toString() }))
                if (current is NetworkRequestException) item.put("network", current.network)
                causes.put(item)
                error = current.cause?.takeIf { it !== current }
            }
            File(
                    app.filesDir,
                    if (event == "uncaught-exception") "last-crash.json" else "last-failure.json",
                )
                .writeText(
                    JSONObject()
                        .put("event", event)
                        .put("timestamp", System.currentTimeMillis())
                        .put("version", BuildConfig.VERSION_NAME)
                        .put("causes", causes)
                        .toString()
                )
        }
    }

    fun report(app: Context): String {
        val result =
            JSONObject()
                .put("version", BuildConfig.VERSION_NAME)
                .put("debug", BuildConfig.DEBUG)
                .put("operation", operation)
                .put(
                    "operation_elapsed_ms",
                    if (operation.isBlank()) 0L
                    else (System.nanoTime() / 1_000_000) - operationStarted,
                )
                .put("android_api", Build.VERSION.SDK_INT)
                .put("android_version", Build.VERSION.RELEASE)
                .put("manufacturer", Build.MANUFACTURER)
                .put("model", Build.MODEL)
                .put("abis", JSONArray(Build.SUPPORTED_ABIS.toList()))
                .put("font_scale", app.resources.configuration.fontScale)
        runCatching {
            val manager = app.getSystemService(ActivityManager::class.java)
            result
                .put("memory_class_mb", manager.memoryClass)
                .put("low_ram_device", manager.isLowRamDevice)
                .put(
                    "heap_used_mb",
                    (Runtime.getRuntime().totalMemory() - Runtime.getRuntime().freeMemory()) /
                        1048576,
                )
        }
        for (name in listOf("last-failure", "last-crash", "last-network")) {
            val file = File(app.filesDir, "$name.json")
            runCatching {
                if (file.exists() && file.length() <= 65536)
                    result.put(name, JSONObject(file.readText()))
            }
        }
        runCatching {
            val exits =
                app.getSystemService(ActivityManager::class.java)
                    .getHistoricalProcessExitReasons(app.packageName, 0, 5)
            result.put(
                "process_exits",
                JSONArray(
                    exits.map {
                        JSONObject()
                            .put("reason", it.reason)
                            .put("timestamp", it.timestamp)
                            .put("status", it.status)
                    }
                ),
            )
        }
        return result.toString(2)
    }
}
