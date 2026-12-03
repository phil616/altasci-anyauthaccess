package com.altasci.aaa.authenticator.ui

import com.altasci.aaa.authenticator.data.AuthRepository
import com.altasci.aaa.authenticator.model.*
import java.io.IOException
import kotlinx.coroutines.*
import kotlinx.coroutines.test.*
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class AuthViewModelTest {
    private val dispatcher = StandardTestDispatcher()

    @Before
    fun setup() {
        Dispatchers.setMain(dispatcher)
    }

    @After
    fun cleanup() {
        Dispatchers.resetMain()
    }

    private class Repository : AuthRepository {
        var current: DeviceInfo? =
            DeviceInfo("device", "subject", "Phone", "https://auth.test", "issuer", Long.MAX_VALUE)
        var pendingBlock: suspend () -> List<VerifiedRequest> = { emptyList() }
        var healthBlock: suspend () -> String = { "connected" }
        var healthCalls = 0

        override suspend fun device() = current

        override suspend fun pending() = pendingBlock()

        override suspend fun health(origin: String): String {
            healthCalls++
            return healthBlock()
        }

        override suspend fun enroll(form: EnrollmentForm, enrollmentToken: String) = current!!

        override suspend fun decide(request: VerifiedRequest, decision: String) {}

        override suspend fun rotateToken() = current!!

        override suspend fun updateTrustedKeys(manifest: String) {}

        override suspend fun clearLocal() {
            current = null
        }
    }

    @Test
    fun offlineInitialRefreshNeverLocksUserOperations() =
        runTest(dispatcher) {
            val repo = Repository().apply { pendingBlock = { awaitCancellation() } }
            val model = AuthViewModel(repo)
            runCurrent()
            assertNotNull(model.device.value)
            assertFalse(model.busy.value)
            assertTrue(model.loading.value)
            model.health("https://auth.test")
            runCurrent()
            assertEquals(1, repo.healthCalls)
            assertFalse(model.busy.value)
            assertFalse(model.loading.value)
            assertEquals("connected", model.message.value)
        }

    @Test
    fun cancellationUnblocksButtonsAndNextOperation() =
        runTest(dispatcher) {
            val repo =
                Repository().apply {
                    current = null
                    healthBlock = { awaitCancellation() }
                }
            val model = AuthViewModel(repo)
            runCurrent()
            model.health("https://auth.test")
            runCurrent()
            assertTrue(model.busy.value)
            model.cancelOperation()
            runCurrent()
            assertFalse(model.busy.value)
            repo.healthBlock = { "recovered" }
            model.health("https://auth.test")
            runCurrent()
            assertEquals("recovered", model.message.value)
        }

    @Test
    fun consecutiveTapsDoNotSubmitTwice() =
        runTest(dispatcher) {
            val repo =
                Repository().apply {
                    current = null
                    healthBlock = { awaitCancellation() }
                }
            val model = AuthViewModel(repo)
            runCurrent()
            model.health("https://auth.test")
            model.health("https://auth.test")
            runCurrent()
            assertEquals(1, repo.healthCalls)
            model.cancelOperation()
            runCurrent()
        }

    @Test
    fun timeoutDoesNotLeavePermanentBusyState() =
        runTest(dispatcher) {
            val repo =
                Repository().apply {
                    current = null
                    healthBlock = { awaitCancellation() }
                }
            val model = AuthViewModel(repo, operationTimeoutMillis = 1000)
            runCurrent()
            model.health("https://auth.test")
            advanceTimeBy(1001)
            runCurrent()
            assertFalse(model.busy.value)
            assertTrue(model.message.value.contains("超时"))
        }

    @Test
    fun clearCanPreemptHungBackgroundRefresh() =
        runTest(dispatcher) {
            val repo = Repository().apply { pendingBlock = { awaitCancellation() } }
            val model = AuthViewModel(repo)
            runCurrent()
            model.clear()
            runCurrent()
            assertNull(model.device.value)
            assertFalse(model.busy.value)
            assertFalse(model.loading.value)
        }

    @Test
    fun failedRefreshPreservesPreviouslyVerifiedRequest() =
        runTest(dispatcher) {
            val request =
                VerifiedRequest(
                    "r",
                    "title",
                    "description",
                    "action",
                    "app",
                    "user",
                    "{}",
                    "123456",
                    Long.MAX_VALUE,
                    "hash",
                    "jws",
                )
            val repo = Repository().apply { pendingBlock = { listOf(request) } }
            val model = AuthViewModel(repo)
            runCurrent()
            repo.pendingBlock = { throw IOException("offline") }
            model.refreshNow()
            runCurrent()
            assertEquals(listOf(request), model.requests.value)
            assertFalse(model.loading.value)
            assertFalse(model.busy.value)
        }
}
