/*
 * Podroid — Rootless Podman for Android
 *
 * A headless AArch64 QEMU micro-VM running Alpine Linux with Podman,
 * accessed via built-in serial terminal.
 */
plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.compose)
    alias(libs.plugins.kotlin.ksp)
    alias(libs.plugins.hilt.android)
}

val podroidQemuVersion = providers.gradleProperty("podroidQemuVersion").get()
// Per-target versions. Both binaries come out of the same source tarball, so
// they normally match — but they are separate files that can be rebuilt
// independently, and the About page reports each one. Override either in
// gradle.properties when only one target was rebuilt.
val podroidQemuVersionAarch64 =
    providers.gradleProperty("podroidQemuVersionAarch64").getOrElse(podroidQemuVersion)
val podroidQemuVersionX8664 =
    providers.gradleProperty("podroidQemuVersionX8664").getOrElse(podroidQemuVersion)

// Release channel of this branch (see docs/RELEASE_CHANNELS.md). "test" carries
// engine patches that are not promoted to the stable branch yet; auroraEngineRev
// is the highest patch enabled in build-tools/prepare-aurora-native.py.
val auroraChannel = "test"
val auroraEngineRev = "0050"
val auroraVersionSuffix = if (auroraChannel == "test") "-r$auroraEngineRev-Test" else ""
val auroraLab = providers.gradleProperty("auroraLab").orNull == "true"
val neptuneLab = providers.gradleProperty("auroraNeptuneLab").orNull == "true"
require(!neptuneLab || auroraLab) { "auroraNeptuneLab requires auroraLab=true" }

android {
    namespace = "com.pxkf.qodroid"
    ndkVersion = providers.gradleProperty("auroraNdk").getOrElse("27.3.13750724")
    externalNativeBuild {
        cmake {
            path = file("../build-tools/CMakeLists.txt")
            version = "3.22.1"
        }
    }
    if (auroraLab) {
        val tpmOutput = layout.buildDirectory.dir("aurora-tpm").get().asFile
        sourceSets.getByName("debug").apply {
            jniLibs.srcDir(tpmOutput.resolve("jniLibs"))
            assets.srcDir(tpmOutput.resolve("assets"))
        }
    }
    if (neptuneLab) {
        val neptuneJni = rootProject.file("build/neptune-apk/jniLibs")
        check(neptuneJni.resolve("arm64-v8a/libaurora-neptune-qemu.so").isFile) {
            "Stage the Neptune lab libraries with build-tools/stage-neptune-apk.py first"
        }
        sourceSets.getByName("debug").jniLibs.srcDir(neptuneJni)
    }
    compileSdk {
        version = release(36) {
            minorApiLevel = 1
        }
    }

    defaultConfig {
        applicationId = "com.pxkf.qodroid"
        minSdk = 26
        targetSdk = 36
        versionCode = 40
        versionName = "2.0.7"
        buildConfigField("boolean", "NEPTUNE_LAB", "false")
        buildConfigField("String", "QEMU_VERSION", "\"$podroidQemuVersion\"")
        buildConfigField("String", "QEMU_VERSION_AARCH64", "\"$podroidQemuVersionAarch64\"")
        buildConfigField("String", "QEMU_VERSION_X86_64", "\"$podroidQemuVersionX8664\"")
        externalNativeBuild {
            cmake {
                arguments += "-DANDROID_STL=none"
            }
        }

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"

        // Only build for arm64-v8a — we target AArch64 Android devices exclusively
        ndk {
            abiFilters += "arm64-v8a"
        }
    }

    lint {
        // Compose's LocalContextGetResourceValueCall fires on
        // context.getString() inside click handlers. Those strings are read
        // when the user taps, not during composition, and following the current
        // configuration at that moment is the intent; keep the existing
        // pattern instead of hoisting a stale value into the composition.
        disable += "LocalContextGetResourceValueCall"
    }

    signingConfigs {
        create("release") {
            val storePath = (project.findProperty("PODROID_RELEASE_STORE_FILE") as? String)
            if (storePath != null && file(storePath).exists()) {
                storeFile     = file(storePath)
                storePassword = project.findProperty("PODROID_RELEASE_STORE_PASSWORD") as? String
                keyAlias      = project.findProperty("PODROID_RELEASE_KEY_ALIAS")      as? String
                keyPassword   = project.findProperty("PODROID_RELEASE_KEY_PASSWORD")   as? String
            }
        }
        // Fixed debug signing so debug APKs are signed identically across all
        // build environments, allowing adb install -r to overwrite-install
        // regardless of which machine produced the APK.
        getByName("debug") {
            storeFile     = if (auroraLab) {
                file(System.getProperty("user.home") + "/.android/debug.keystore")
            } else file("debug.keystore")
            storePassword = "android"
            keyAlias      = "AndroidDebugKey"
            keyPassword   = "android"
        }
    }

    buildTypes {
        debug {
            if (auroraLab) {
                applicationIdSuffix = ".aurorajit"
                versionNameSuffix = "-AuroraJIT" + auroraVersionSuffix
                packaging.jniLibs.keepDebugSymbols += "**/libqemu-system-aarch64.so"
            }
            if (neptuneLab) {
                versionNameSuffix += "-Neptune"
                buildConfigField("boolean", "NEPTUNE_LAB", "true")
                packaging.jniLibs.keepDebugSymbols += setOf(
                    "**/libaurora-neptune-*.so", "**/libavmvk.so", "**/libavmvirgl.so",
                    "**/librutabaga_gfx_ffi.so", "**/libdxvk_*.so", "**/libturnip.so",
                    "**/libc++_shared.so",
                )
            }
            isDebuggable = true
            isJniDebuggable = true
            signingConfig = signingConfigs.getByName("debug")
        }
        release {
            signingConfig = signingConfigs.getByName("release")
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    // Suppress Kotlin future-compat warning about annotation targets (KT-73255)
    // and silence hiltViewModel deprecation until Hilt updates its own docs.
    tasks.withType<org.jetbrains.kotlin.gradle.tasks.KotlinCompile>().configureEach {
        compilerOptions {
            freeCompilerArgs.addAll(
                "-Xannotation-default-target=param-property",
                "-nowarn"
            )
        }
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    packaging {
        resources {
            excludes += "/META-INF/{AL2.0,LGPL2.1}"
        }
        // QEMU is an ELF executable packaged as libqemu-system-aarch64.so.
        // It must be extracted to disk so ProcessBuilder can execute it.
        jniLibs {
            useLegacyPackaging = true
        }
    }
}

dependencies {
    // Core
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.activity.compose)

    // Lifecycle & ViewModel
    implementation(libs.androidx.lifecycle.runtime.ktx)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(libs.androidx.lifecycle.runtime.compose)

    // Compose BOM — pins all Compose library versions
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.compose.ui)
    implementation(libs.androidx.compose.ui.graphics)
    implementation(libs.androidx.compose.material3)
    implementation(libs.androidx.compose.material3.windowsizeclass)
    implementation(libs.androidx.compose.material.icons.extended)

    // Navigation
    implementation(libs.androidx.navigation.compose)

    // Hilt
    implementation(libs.hilt.android)
    ksp(libs.hilt.compiler)
    implementation(libs.hilt.navigation.compose)

    // Coroutines
    implementation(libs.kotlinx.coroutines.android)

    // DataStore (app settings)
    implementation(libs.androidx.datastore.preferences)

    // Vendored Termux terminal emulator & view (MatanZ/termux-app:sixel4 — Sixel + iTerm2 image support)
    implementation(project(":terminal-emulator"))
    implementation(project(":terminal-view"))

    // HiddenApiBypass — exempts our process from Android 14+ reflection filtering
    // so we can call the @SystemApi VirtualMachineManager constructors via
    // reflection on devices where the dev-grant path holds (Pixel 8+ etc.).
    implementation("org.lsposed.hiddenapibypass:hiddenapibypass:6.1")

    // Testing
    testImplementation(libs.junit)
    debugImplementation(libs.androidx.compose.ui.tooling)
    debugImplementation(libs.androidx.compose.ui.test.manifest)
}
