package com.altasci.aaa.authenticator.model

const val DEFAULT_SERVER_URL = "https://anyauth-api.example.com"

/** Constructed only after pinned server signature and all request bindings are verified. */
data class VerifiedRequest(
    val id: String,
    val title: String,
    val description: String,
    val action: String,
    val application: String,
    val subject: String,
    val context: String,
    val bindingCode: String,
    val expiresAt: Long,
    val hash: String,
    val jws: String,
    val authLevel: String = "confirm",
)

data class DeviceInfo(
    val id: String,
    val subjectId: String,
    val name: String,
    val serverUrl: String,
    val issuer: String,
    val expiresAt: Long,
    val authenticationLevels: List<String> = listOf("confirm"),
)

data class EnrollmentForm(
    val serverUrl: String = DEFAULT_SERVER_URL,
    val issuer: String = "anyauth",
    val name: String = "Android Authenticator",
    val trustedKeys: String = "",
    val subjectId: String? = null,
    val enrollmentId: String? = null,
    val enabledLevels: List<String>? = null,
)
