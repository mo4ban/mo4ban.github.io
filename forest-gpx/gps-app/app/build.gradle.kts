import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// 출시 서명: keystore.properties (저장소에 안 올림) 또는 CI 비밀값. 없으면 디버그 서명
val ks = Properties().apply {
    val f = rootProject.file("keystore.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}

android {
    namespace = "kr.forestsuite.gps"
    compileSdk = 35

    defaultConfig {
        applicationId = "kr.forestsuite.gps"
        minSdk = 26
        targetSdk = 35
        versionCode = 5
        versionName = "0.2.3"
    }

    signingConfigs {
        create("release") {
            val path = ks.getProperty("storeFile") ?: System.getenv("GPS_KEYSTORE")
            if (path != null) {
                storeFile = file(path)
                storePassword = ks.getProperty("storePassword") ?: System.getenv("GPS_KEYSTORE_PASSWORD")
                keyAlias = ks.getProperty("keyAlias") ?: System.getenv("GPS_KEY_ALIAS")
                keyPassword = ks.getProperty("keyPassword") ?: System.getenv("GPS_KEY_PASSWORD")
            }
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            val rel = signingConfigs.getByName("release")
            signingConfig = if (rel.storeFile != null) rel else signingConfigs.getByName("debug")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures { buildConfig = true }
    testOptions { unitTests.isReturnDefaultValues = true }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.work:work-runtime-ktx:2.9.1")
    implementation("com.google.android.gms:play-services-location:21.3.0")
    implementation("org.osmdroid:osmdroid-android:6.1.20")  // 지도 (구글 위성 XYZ·지번 타일)
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
}
