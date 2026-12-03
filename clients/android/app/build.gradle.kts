/*
 * Copyright (C) 2022 The Android Open Source Project
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy at https://www.apache.org/licenses/LICENSE-2.0
 * Modified for AltasCI AnyAuthAccess: device approval client.
 */
plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.compose.compiler)
}

abstract class PrepareLegalAssets : DefaultTask() {
    @get:InputFiles
    abstract val licenseFiles: ConfigurableFileCollection

    @get:OutputDirectory
    abstract val outputDirectory: DirectoryProperty

    @TaskAction
    fun generate() {
        val destination = outputDirectory.dir("legal").get().asFile
        destination.mkdirs()
        licenseFiles.forEach { source -> source.copyTo(destination.resolve(source.name), overwrite = true) }
    }
}

val prepareLegalAssets = tasks.register<PrepareLegalAssets>("prepareLegalAssets") {
    licenseFiles.from(
        rootProject.file("../../LICENSE"),
        rootProject.file("../../NOTICE"),
        rootProject.file("../../LICENSES/Apache-2.0.txt"),
    )
    outputDirectory.set(layout.buildDirectory.dir("generated/legalAssets"))
}

android {
    namespace = "com.altasci.aaa.authenticator"
    compileSdk = 37
    defaultConfig {
        applicationId = "com.altasci.aaa.authenticator"
        minSdk = 30
        targetSdk = 37
        versionCode = 9
        versionName = "1.0.0"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        // These require explicitly supplied disposable-emulator credentials and a live server.
        testInstrumentationRunnerArguments["notAnnotation"] = "androidx.test.filters.LargeTest"
    }
    val releaseKeystore = providers.environmentVariable("ANYAUTH_ANDROID_KEYSTORE").orNull
    if (releaseKeystore != null) {
        signingConfigs.create("production") {
            storeFile = file(releaseKeystore)
            storePassword = providers.environmentVariable("ANYAUTH_ANDROID_STORE_PASSWORD").get()
            keyAlias = providers.environmentVariable("ANYAUTH_ANDROID_KEY_ALIAS").get()
            keyPassword = providers.environmentVariable("ANYAUTH_ANDROID_KEY_PASSWORD").get()
        }
    }
    buildTypes {
        debug {
            applicationIdSuffix = ".debug"
            versionNameSuffix = "-debug"
        }
        release {
            signingConfig = signingConfigs.findByName("production")
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro",
            )
        }
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
    packaging.resources.excludes += "/META-INF/{AL2.0,LGPL2.1}"
}

androidComponents.onVariants { variant ->
    variant.sources.assets?.addGeneratedSourceDirectory(prepareLegalAssets, PrepareLegalAssets::outputDirectory)
}

dependencies {
    val composeBom = platform(libs.androidx.compose.bom)
    implementation(composeBom)
    androidTestImplementation(composeBom)
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.lifecycle.runtime.ktx)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(libs.androidx.compose.ui)
    implementation(libs.androidx.compose.material3)
    implementation(libs.androidx.compose.ui.tooling.preview)
    implementation(libs.zxing.embedded)
    // Stable Biometric pulls an obsolete Fragment transitively; explicitly align the Activity Result host.
    implementation(libs.androidx.fragment.ktx)
    implementation(libs.androidx.biometric)
    implementation(libs.okhttp)
    debugImplementation(libs.androidx.compose.ui.tooling)
    debugImplementation(libs.androidx.compose.ui.test.manifest)
    testImplementation(libs.junit)
    testImplementation(libs.kotlinx.coroutines.test)
    androidTestImplementation(libs.androidx.compose.ui.test.junit4)
    androidTestImplementation(libs.androidx.test.ext.junit)
    androidTestImplementation(libs.androidx.test.runner)
    // Current stable Espresso avoids removed InputManager reflection on newer Android.
    androidTestImplementation(libs.androidx.test.espresso)
}
