/*
 * Copyright (C) 2023 The Android Open Source Project
 * Upstream ViewModel/Repository pattern: Apache License, Version 2.0.
 * https://www.apache.org/licenses/LICENSE-2.0
 * Adapted from Android's Mars Photos course for AnyAuth approval workflows.
 * Copyright (C) 2026 @phil616 <omendecat@gmail.com>
 * AnyAuth additions and modifications: AGPL-3.0-or-later; see the root LICENSE and NOTICE.
 */
package com.altasci.aaa.authenticator.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.ViewModelProvider.AndroidViewModelFactory.Companion.APPLICATION_KEY
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import com.altasci.aaa.authenticator.AuthenticatorApplication
import com.altasci.aaa.authenticator.data.AuthRepository
import com.altasci.aaa.authenticator.model.DeviceInfo
import com.altasci.aaa.authenticator.model.EnrollmentForm
import com.altasci.aaa.authenticator.model.VerifiedRequest
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow

class AuthViewModel(
    private val repository: AuthRepository,
    private val operationTimeoutMillis: Long = 300_000,
) : ViewModel() {
    private val mutableDevice = MutableStateFlow<DeviceInfo?>(null)
    val device = mutableDevice.asStateFlow()
    private val mutableRequests = MutableStateFlow<List<VerifiedRequest>>(emptyList())
    val requests = mutableRequests.asStateFlow()
    private val mutableBusy = MutableStateFlow(false)
    val busy = mutableBusy.asStateFlow()
    private val mutableMessage = MutableStateFlow("")
    val message = mutableMessage.asStateFlow()
    private val mutableLoading = MutableStateFlow(false)
    val loading = mutableLoading.asStateFlow()
    private val mutableOperation = MutableStateFlow("")
    val activeOperation = mutableOperation.asStateFlow()
    private var activeJob: Job? = null
    private var refreshJob: Job? = null
    private var operationGeneration = 0L

    init {
        operation("读取本机配置", refreshAfter = true) { mutableDevice.value = repository.device() }
    }

    private fun operation(label: String, refreshAfter: Boolean = false, block: suspend () -> Unit) {
        if (!mutableBusy.compareAndSet(false, true)) return
        operationGeneration++
        refreshJob?.cancel()
        mutableOperation.value = label
        com.altasci.aaa.authenticator.diagnostics.AppDiagnostics.operation(label)
        val job =
            viewModelScope.launch(start = CoroutineStart.LAZY) {
                try {
                    withTimeout(operationTimeoutMillis) { block() }
                } catch (_: TimeoutCancellationException) {
                    mutableMessage.value = "操作等待超时，界面已恢复。已发送的操作请刷新确认结果。"
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    com.altasci.aaa.authenticator.diagnostics.AppDiagnostics.record(
                        "user-operation",
                        e,
                    )
                    mutableMessage.value = e.message?.take(240) ?: "操作失败，请检查连接与设备状态"
                } finally {
                    if (activeJob === currentCoroutineContext()[Job]) {
                        activeJob = null
                        mutableOperation.value = ""
                        com.altasci.aaa.authenticator.diagnostics.AppDiagnostics.operation("")
                        mutableBusy.value = false
                    }
                }
                if (refreshAfter && device.value != null) refreshNow()
            }
        activeJob = job
        job.start()
    }

    fun cancelOperation() {
        val job = activeJob ?: return
        val generation = operationGeneration
        job.cancel()
        mutableMessage.value = "已取消本次等待。已发送的注册或审批可能已处理，请刷新确认结果。"
        viewModelScope.launch {
            job.join()
            try {
                val restored = repository.device()
                if (operationGeneration == generation) {
                    mutableDevice.value = restored
                    if (restored == null) mutableRequests.value = emptyList()
                }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (failure: Exception) {
                com.altasci.aaa.authenticator.diagnostics.AppDiagnostics.record(
                    "recover-after-cancellation",
                    failure,
                )
            }
        }
    }

    fun enroll(form: EnrollmentForm, token: String) =
        operation("正在注册设备，请完成系统认证", refreshAfter = true) {
            mutableDevice.value = repository.enroll(form, token)
            mutableMessage.value = "设备注册成功，私钥保存在 Android Keystore"
        }

    suspend fun refresh() = coroutineScope {
        if (busy.value || device.value == null || !mutableLoading.compareAndSet(false, true))
            return@coroutineScope
        val currentDeviceId = device.value?.id
        val job =
            launch(start = CoroutineStart.LAZY) {
                try {
                    val result = withTimeout(20_000) { repository.pending() }
                    if (device.value?.id == currentDeviceId) mutableRequests.value = result
                } catch (_: TimeoutCancellationException) {
                    mutableMessage.value = "请求刷新超时，仍可进行其他操作"
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    mutableMessage.value = e.message?.take(240) ?: "请求获取失败，保留上次已验证的记录"
                } finally {
                    if (refreshJob === currentCoroutineContext()[Job]) {
                        refreshJob = null
                        mutableLoading.value = false
                    }
                }
            }
        refreshJob = job
        try {
            job.start()
            job.join()
        } finally {
            if (refreshJob === job) {
                refreshJob = null
                mutableLoading.value = false
            }
        }
    }

    fun refreshNow() {
        val previous = refreshJob
        previous?.cancel()
        viewModelScope.launch {
            previous?.join()
            refresh()
        }
    }

    fun decide(request: VerifiedRequest, decision: String) =
        operation("正在提交审批，请完成所需系统认证", refreshAfter = true) {
            repository.decide(request, decision)
            mutableRequests.value = mutableRequests.value.filterNot { it.id == request.id }
            mutableMessage.value =
                if (decision == "approve") "服务器已确认批准；业务系统将独立领取并验证授权" else "服务器已确认拒绝"
        }

    fun health(origin: String) =
        operation("正在检查服务器连接") { mutableMessage.value = repository.health(origin) }

    fun rotate() =
        operation("正在轮换通信凭据") {
            mutableDevice.value = repository.rotateToken()
            mutableMessage.value = "设备通信凭据已轮换"
        }

    fun updateKeys(manifest: String) =
        operation("正在更新可信公钥") {
            repository.updateTrustedKeys(manifest)
            mutableMessage.value = "可信公钥已更新"
        }

    fun clear() =
        operation("正在清除本机凭据") {
            repository.clearLocal()
            mutableDevice.value = null
            mutableRequests.value = emptyList()
            mutableMessage.value = "本机凭据已清除，请联系管理员确认旧设备已撤销"
        }

    fun showMessage(value: String) {
        mutableMessage.value = value.take(240)
    }

    fun clearMessage() {
        mutableMessage.value = ""
    }

    companion object {
        val Factory: ViewModelProvider.Factory = viewModelFactory {
            initializer {
                AuthViewModel(
                    (this[APPLICATION_KEY] as AuthenticatorApplication).container.authRepository
                )
            }
        }
    }
}
