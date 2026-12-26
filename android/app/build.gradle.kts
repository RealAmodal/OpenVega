plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.plugin.compose")
    id("com.chaquo.python")
}

val openvega = rootDir.parentFile
val number = Regex("^VERSION = \"(.+)\"", RegexOption.MULTILINE).find(File(openvega, "openvega/__init__.py").readText())!!.groupValues[1]  // written once, for every system

// OpenVega's core is the same files as everywhere else. What only the window or another system uses stays out.
val ours = tasks.register<Sync>("ours") {
    from(File(openvega, "openvega")) {
        exclude("desktop/**", "logo/**", "root/source/**", "root/build.sh", "**/__pycache__/**", "**/*.pyc", "system/linux*", "system/windows*", "system/mac*")
        into("openvega")
    }
    into(layout.buildDirectory.dir("ours"))
}

android {
    namespace = "io.github.realamodal.openvega"
    compileSdk = 36
    defaultConfig {
        applicationId = "io.github.realamodal.openvega"
        minSdk = 24
        targetSdk = 36
        versionName = number
        versionCode = number.split(".").fold(0) { sum, part -> sum * 1000 + part.toInt() }
        ndk { abiFilters += listOf("arm64-v8a", "x86_64") }
    }
    buildFeatures { compose = true }
    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            // Android only updates an app that is signed with the same key as before. The key is its owner's, never in here: see packaging/README.md
            val key = System.getenv("OPENVEGA_KEYSTORE")
            signingConfig = if (key == null) signingConfigs.getByName("debug") else signingConfigs.create("release") {
                storeFile = File(key)
                storePassword = System.getenv("OPENVEGA_KEYSTORE_PASSWORD")
                keyAlias = "openvega"
                keyPassword = System.getenv("OPENVEGA_KEYSTORE_PASSWORD")
            }
        }
    }
}

chaquopy {
    defaultConfig {
        version = "3.12"
        extractPackages("openvega")
    }
    sourceSets { getByName("main") { setSrcDirs(listOf(layout.buildDirectory.dir("ours").get().asFile)) } }
}

tasks.configureEach { if (name.contains("PythonSources")) dependsOn(ours) }

dependencies {
    implementation(platform("androidx.compose:compose-bom:2025.10.01"))
    implementation("androidx.compose.material3:material3")
    implementation("androidx.activity:activity-compose:1.11.0")
    implementation("androidx.core:core-ktx:1.17.0")
}
