/*
 * Copyright (C) 2023 The Android Open Source Project
 * Licensed under the Apache License, Version 2.0 (the "License");
 * https://www.apache.org/licenses/LICENSE-2.0
 * Application-level manual dependency injection, adapted from Android's Mars Photos course.
 * Copyright (C) 2026 @phil616 <omendecat@gmail.com>
 * AnyAuth additions and modifications: AGPL-3.0-or-later; see the root LICENSE and NOTICE.
 */
package com.altasci.aaa.authenticator.data

import android.content.Context

interface AppContainer {
    val authRepository: AuthRepository
}

class DefaultAppContainer(context: Context) : AppContainer {
    override val authRepository: AuthRepository by lazy { HttpAuthRepository(DeviceStore(context)) }
}
