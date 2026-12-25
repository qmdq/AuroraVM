package com.pxkf.qodroid.engine

import android.content.Context
import android.os.Process as AndroidProcess
import android.os.SystemClock
import android.system.Os
import android.system.OsConstants
import java.io.Closeable
import java.io.File
import java.io.IOException
import java.nio.file.Files
import java.nio.file.LinkOption
import java.util.concurrent.TimeUnit

/** A software TPM identity for a lab desktop or a separate Windows installer disk. */
internal class DesktopLabTpm private constructor(
    private val helper: java.lang.Process,
    private val state: File,
    private val binding: File,
    private val socket: File,
    private val installDisk: File?,
    private val diskIdentity: String?,
) : Closeable {
    companion object {
        private const val ID = "desktopTpm"
        private const val CHR = "desktopTpmCtrl"
        private const val MODEL = "tpm-tis-device"

        private fun stateDir(context: Context) = File(context.noBackupFilesDir, "desktop-tpm2")
        private fun bindingFile(context: Context) = File(context.filesDir, "win11/desktop-tpm2.bound")

        private fun executable(context: Context) =
            File(context.applicationInfo.nativeLibraryDir, "libswtpm.so")

        fun isPackaged(context: Context): Boolean = executable(context).let { it.isFile && it.canExecute() }

        fun hasIdentity(context: Context): Boolean =
            bindingFile(context).exists() ||
                Files.exists(stateDir(context).toPath(), LinkOption.NOFOLLOW_LINKS)

        private fun identity(disk: File): String {
            val info = Os.lstat(disk.path)
            check(OsConstants.S_ISREG(info.st_mode) && disk.canWrite()) {
                "The TPM 2.0 installer disk must be a writable regular file"
            }
            return "${info.st_dev}:${info.st_ino}"
        }

        fun start(context: Context, installDisk: File? = null): DesktopLabTpm {
            check(isPackaged(context)) { "The AuroraJIT APK is missing its swtpm TPM 2.0 backend" }
            val suffix = if (installDisk == null) "desktop" else "setup-iso"
            val state = File(context.noBackupFilesDir, "$suffix-tpm2")
            val binding = File(context.filesDir, "win11/$suffix-tpm2.bound")
            val diskIdentity = installDisk?.let(::identity)
            val permanent = File(state, "tpm2-00.permall")
            if (diskIdentity != null && binding.exists() && binding.readText().trim() != diskIdentity) {
                throw IOException("The installer disk does not match its TPM 2.0 identity")
            }
            if (binding.exists() && (!permanent.isFile || permanent.length() == 0L)) {
                throw IOException("TPM 2.0 state is missing. Restore the matching TPM state to boot.")
            }
            if (!state.mkdir() && !state.isDirectory) throw IOException("Cannot open desktop TPM 2.0 state")
            if (Files.isSymbolicLink(state.toPath())) throw IOException("Invalid desktop TPM 2.0 state directory")
            Os.chmod(state.path, 448) // 0700

            // A fresh endpoint leaves a still-running helper's socket alone.
            // swtpm locks its own state, including across Android process death.
            val runtime = Files.createTempDirectory(context.cacheDir.toPath(), "tpm-").toFile()
            val socket = File(runtime, "ctrl")
            var child: java.lang.Process? = null
            try {
                require(socket.path.toByteArray().size < 108 && ',' !in socket.path && ',' !in state.path)
                val builder = ProcessBuilder(
                    executable(context).path, "socket", "--tpm2",
                    "--tpmstate", "dir=${state.path},mode=0600,lock",
                    "--ctrl", "type=unixio,path=${socket.path},mode=0600,terminate",
                ).redirectErrorStream(true).redirectOutput(File(context.cacheDir, "$suffix-tpm.log"))
                builder.environment()["LD_LIBRARY_PATH"] = context.applicationInfo.nativeLibraryDir
                val process = builder.start()
                child = process
                val deadline = SystemClock.elapsedRealtime() + 5_000
                while (process.isAlive && SystemClock.elapsedRealtime() < deadline) {
                    if (socket.exists()) {
                        val info = Os.lstat(socket.path)
                        if (OsConstants.S_ISSOCK(info.st_mode) && info.st_uid == AndroidProcess.myUid() &&
                            (info.st_mode and 511) == 384) { // 0600
                            return DesktopLabTpm(process, state, binding, socket, installDisk, diskIdentity)
                        }
                    }
                    Thread.sleep(25)
                }
                throw IOException("swtpm did not create its private control socket. See $suffix-tpm.log.")
            } catch (e: Exception) {
                child?.let(::stop)
                socket.delete()
                runtime.delete()
                throw e
            }
        }

        private fun stop(helper: java.lang.Process) {
            if (helper.isAlive) helper.destroy()
            if (!helper.waitFor(2, TimeUnit.SECONDS)) {
                helper.destroyForcibly()
                helper.waitFor(2, TimeUnit.SECONDS)
            }
        }
    }

    fun attach(args: MutableList<String>) {
        val machineIndex = args.indexOf("-M") + 1
        val machine = args.getOrNull(machineIndex).orEmpty()
        val machineOptions = setOf("-M", "-machine", "--machine")
        require(machineIndex > 0 && args.count { it.substringBefore('=') in machineOptions } == 1 &&
            machine.substringBefore(',').matches(Regex("virt(?:-[0-9.]+)?"))) {
            "Desktop TPM 2.0 requires the ARM virt machine"
        }
        val acpi = machine.split(',').firstOrNull { it.startsWith("acpi=") }
        val reserved = setOf("S", "no-acpi", "daemonize", "tpmdev", "incoming", "readconfig")
        require(acpi != "acpi=off" && args.none {
            (it.startsWith('-') && it.trimStart('-').substringBefore('=') in reserved) ||
                it.startsWith("tpm-tis") || it.startsWith("tpm-crb") || it.contains("id=$CHR")
        }) { "QEMU extra arguments conflict with desktop TPM 2.0" }
        if (acpi == null || acpi == "acpi=auto") {
            args[machineIndex] = machine.replace(",acpi=auto", "") + ",acpi=on"
        }
        args += listOf(
            "-S",
            "-chardev", "socket,id=$CHR,path=${socket.path}",
            "-tpmdev", "emulator,id=$ID,chardev=$CHR",
            "-device", "$MODEL,tpmdev=$ID,ppi=on",
        )
    }

    suspend fun resumeVerified(qmp: QmpClient) {
        val devices = qmp.execute("query-tpm").getOrThrow().getJSONArray("return")
        val matched = (0 until devices.length()).any { index ->
            val device = devices.getJSONObject(index)
            val options = device.optJSONObject("options")
            device.optString("id") == ID && device.optString("model") == "tpm-tis" &&
                options != null && options.optString("type") == "emulator" &&
                options.optJSONObject("data")?.optString("chardev") == CHR
        }
        check(matched && helper.isAlive) { "QEMU did not attach the desktop TPM 2.0 device" }
        val permanent = File(state, "tpm2-00.permall")
        check(permanent.isFile && permanent.length() > 0) { "swtpm did not initialize persistent TPM 2.0 state" }
        if (installDisk == null) {
            binding.createNewFile()
        } else {
            check(diskIdentity == identity(installDisk)) { "The installer disk changed while starting TPM 2.0" }
            if (binding.createNewFile()) {
                binding.writeText("$diskIdentity\n")
            }
            check(binding.readText().trim() == diskIdentity) { "The installer disk does not match its TPM 2.0 state" }
        }
        check(qmp.execute("cont").getOrThrow().has("return")) { "QEMU did not resume after TPM verification" }
    }

    override fun close() {
        stop(helper)
        if (!helper.isAlive) {
            socket.delete()
            socket.parentFile?.delete()
        }
    }
}
