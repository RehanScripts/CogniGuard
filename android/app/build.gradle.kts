plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.cogniguard.demoapp"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.cogniguard.demoapp"
        minSdk = 26
        targetSdk = 34
        versionCode = 1
        versionName = "0.1.0"
    }

    buildTypes {
        getByName("debug") {
            // Default: this phone's loopback, forwarded to your PC by
            // `adb reverse tcp:8000 tcp:8000`. Emulator without adb reverse:
            // ./gradlew installDebug -PapiBase=http://10.0.2.2:8000
            val apiBase = (project.findProperty("apiBase") as String?) ?: "http://127.0.0.1:8000"
            buildConfigField("String", "API_BASE", "\"$apiBase\"")
        }
    }
    buildFeatures {
        buildConfig = true
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_1_8
        targetCompatibility = JavaVersion.VERSION_1_8
    }
    kotlinOptions {
        jvmTarget = "1.8"
    }
}

dependencies {
    implementation(project(":capture-sdk"))
    implementation("androidx.appcompat:appcompat:1.6.1")
    implementation("androidx.constraintlayout:constraintlayout:2.1.4")
    // Material widgets (cards/buttons/chips) for the production-banking look.
    implementation("com.google.android.material:material:1.11.0")
    // Real device biometric step-up (FINGERPRINT/FACE) for the `verify` action.
    implementation("androidx.biometric:biometric:1.1.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.7.3")
    // CameraX for dummy face-auth preview (very_high risk, no capture/storage).
    val cameraxVersion = "1.3.1"
    implementation("androidx.camera:camera-core:$cameraxVersion")
    implementation("androidx.camera:camera-camera2:$cameraxVersion")
    implementation("androidx.camera:camera-lifecycle:$cameraxVersion")
    implementation("androidx.camera:camera-view:$cameraxVersion")
}
