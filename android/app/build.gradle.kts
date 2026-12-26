plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.compose)
    alias(libs.plugins.kotlin.serialization)
}

android {
    // The code's package. It needn't match the app ID below and can stay as it is when the app is renamed.
    namespace = "io.github.atombrake.headwind"
    // Android 17 QPR2 (37.2): Compose 1.13 needs 37.1 or later to compile against. targetSdk stays 37.
    compileSdk {
        version = release(37) { minorApiLevel = 2 }
    }

    defaultConfig {
        // PLACEHOLDER until the app's new name is chosen (TODO.md, Android). Set the real one before the first APK goes to anyone:
        // changing it afterwards makes a separate app, which can't update the old one or keep its data.
        applicationId = "io.github.atombrake.headwind"
        minSdk = 28
        targetSdk = 37
        versionCode = 1
        versionName = "0.1.0"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    buildTypes {
        debug {
            // A debug build installs beside a release one rather than over it.
            applicationIdSuffix = ".debug"
        }
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    testOptions {
        unitTests.isReturnDefaultValues = true
    }

    // The iPhone app's server replies, so both apps are tested against the same JSON.
    sourceSets["test"].resources.directories.add("../../ios/HeadwindTests/Fixtures")
    sourceSets["androidTest"].assets.directories.add("../../ios/HeadwindTests/Fixtures")          // its video
}

dependencies {
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(platform(libs.compose.bom))
    implementation(libs.compose.ui)
    implementation(libs.compose.ui.tooling.preview)
    implementation(libs.compose.material3)
    implementation(libs.compose.material.icons.extended)
    implementation(libs.kotlinx.coroutines.android)
    implementation(libs.kotlinx.serialization.json)
    implementation(libs.okhttp)
    implementation(libs.play.services.code.scanner)
    implementation(libs.osmdroid.android)
    implementation(libs.androidx.exifinterface)           // where and when a photo was taken, and which way up it is
    implementation(libs.androidx.glance.appwidget)        // the Home Screen widgets, and what loads their figures
    implementation(libs.androidx.glance.material3)
    implementation(libs.androidx.work.runtime)
    implementation(libs.androidx.media3.transformer)      // makes a video smaller before its upload
    implementation(libs.androidx.media3.effect)
    implementation(libs.zxing.core)                       // draws the QR code of a friend's code
    debugImplementation(libs.compose.ui.tooling)

    testImplementation(libs.junit)
    testImplementation(libs.kotlinx.coroutines.test)
    testImplementation(libs.okhttp.mockwebserver)

    // The UI tests: on an emulator, against a Headwind server for tests (README.md, "UI tests")
    androidTestImplementation(platform(libs.compose.bom))
    androidTestImplementation(libs.compose.ui.test.junit4)
    androidTestImplementation(libs.androidx.test.runner)
    androidTestImplementation(libs.androidx.test.ext.junit)
    debugImplementation(libs.compose.ui.test.manifest)
}
