plugins {
    alias(libs.plugins.android.library)
}

// ndk-build on Windows can lose non-ASCII path components. Use the same
// source and NDK flags via clang directly for the opt-in Windows lab build.
val windowsLab = System.getProperty("os.name").startsWith("Windows") &&
    providers.gradleProperty("auroraLab").orNull == "true"
val labJni = layout.buildDirectory.dir("aurora-jni")
android {
    namespace = "com.termux.emulator"
    ndkVersion = providers.gradleProperty("auroraNdk").getOrElse("27.3.13750724")
    compileSdk = 36

    defaultConfig {
        minSdk = 26

        if (!windowsLab) externalNativeBuild {
            ndkBuild {
                cFlags += listOf("-std=c11", "-Wall", "-Wextra", "-Werror", "-Os", "-fno-stack-protector")
                // Linker flags (16 KB page alignment + gc-sections) live in Android.mk via LOCAL_LDFLAGS.
            }
        }

        ndk {
            abiFilters += "arm64-v8a"
        }
    }

    if (windowsLab) sourceSets["main"].jniLibs.srcDir(labJni.get().asFile)
    if (!windowsLab) externalNativeBuild {
        ndkBuild {
            path = file("src/main/jni/Android.mk")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

if (windowsLab) {
    val clang = file(providers.environmentVariable("ANDROID_HOME").get() +
        "/ndk/${android.ndkVersion}/toolchains/llvm/prebuilt/windows-x86_64/bin/clang.exe")
    val source = file("src/main/jni/termux.c")
    val output = labJni.get().file("arm64-v8a/libtermux.so").asFile
    val compileTermux = tasks.register<Exec>("compileLabTermux") {
        inputs.files(source, clang)
        outputs.file(output)
        doFirst { output.parentFile.mkdirs() }
        commandLine(clang, "--target=aarch64-linux-android26", "-shared", "-fPIC",
            "-std=c11", "-Wall", "-Wextra", "-Werror", "-Os", "-fno-stack-protector",
            "-Wl,-soname,libtermux.so,-z,max-page-size=16384,-z,common-page-size=16384,--gc-sections",
            source, "-o", output)
    }
    tasks.named("preBuild").configure { dependsOn(compileTermux) }
}

dependencies {
    implementation("androidx.annotation:annotation:1.9.0")
}
