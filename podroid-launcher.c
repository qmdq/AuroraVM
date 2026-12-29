/*
 * podroid-launcher — decouples QEMU's lifetime from the app process.
 *
 * Why the change: this wrapper used to call prctl(PR_SET_PDEATHSIG, SIGKILL)
 * before exec'ing QEMU, which killed QEMU the moment the app process died.
 * That was fine for Linux guests (the VM is cheap to restart) but fatal for a
 * Windows ARM64 guest under TCG: it takes ~7.5 min to reach the desktop, and
 * any background app kill (MIUI background management on lock, force-stop,
 * lmkd) destroyed the boot in progress. Decoupling lets the VM survive the app
 * so a long TCG boot is not lost to a background kill.
 *
 * What this wrapper now does:
 *   - No PR_SET_PDEATHSIG: QEMU outlives the app process.
 *   - signal(SIGPIPE, SIG_IGN): QEMU's stderr is a pipe to the app's error
 *     drain. When the app dies the read end closes; without this, QEMU's next
 *     stderr write would SIGPIPE it to death (the very thing we're preventing).
 *   - setsid(): moves QEMU into its own session, out of the app's process
 *     group, so Android's process-group kill (am force-stop / lmkd / MIUI
 *     background management) does not reach it.
 *   - Writes its own pid (== QEMU's pid after execve) to $PODROID_PIDFILE so
 *     a later app launch can adopt this still-running QEMU instead of
 *     double-starting it. Set by the engine before ProcessBuilder.start().
 *
 * Args:
 *   argv[0] = launcher path (set by ProcessBuilder)
 *   argv[1] = real QEMU binary path
 *   argv[2..] = QEMU arguments
 *
 * Build (mirrors podroid-bridge):
 *   ${CC} --sysroot=${LLVM}/sysroot -target aarch64-linux-android28 \
 *       -fPIE -pie -Wl,-z,max-page-size=16384 \
 *       podroid-launcher.c -o libpodroid-launcher.so
 */

/* Bionic only exposes the cpu_set_t / CPU_SET / CPU_SETSIZE macros from
 * <sched.h> when _GNU_SOURCE is defined. Without it the affinity code below
 * does not compile — which is why the packaged libpodroid-launcher.so shipped
 * for weeks without it (the Docker build failed and the stale binary was kept). */
#define _GNU_SOURCE

#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <sched.h>
#include <errno.h>
#include <string.h>

/* Parse a comma-separated CPU list and pin the launcher before exec'ing QEMU.
 * PODROID_AUX_CORES is the heterogeneous mode: QEMU's main loop and helper
 * threads inherit this mask, while Henge vCPU threads override it after they
 * start. PODROID_BIG_CORES remains the legacy fallback for old callers. */
static void bind_aux_cores(void) {
    const char *cores = getenv("PODROID_AUX_CORES");
    const int split = cores != NULL && cores[0] != '\0';
    if (!split) {
        cores = getenv("PODROID_BIG_CORES");
    }
    if (cores == NULL || cores[0] == '\0') {
        return;
    }
    cpu_set_t allowed, set;
    if (sched_getaffinity(0, sizeof(allowed), &allowed) != 0) {
        fprintf(stderr, "podroid-launcher: cannot read CPU affinity: %s\n", strerror(errno));
        return;
    }
    CPU_ZERO(&set);
    const char *p = cores;
    for (;;) {
        char *end;
        long cpu = strtol(p, &end, 10);
        if (p == end || cpu < 0 || cpu >= CPU_SETSIZE || (*end && *end != ',')) {
            fprintf(stderr, "podroid-launcher: invalid CPU affinity list\n");
            return;
        }
        if (CPU_ISSET((int)cpu, &allowed)) {
            CPU_SET((int)cpu, &set);
        }
        if (!*end) {
            break;
        }
        p = end + 1;
    }
    if (CPU_COUNT(&set) < (split ? 2 : 1)) {
        fprintf(stderr, "podroid-launcher: insufficient allowed auxiliary CPUs for %s\n", cores);
        return;
    }
    if (sched_setaffinity(0, sizeof(set), &set) != 0) {
        fprintf(stderr, "podroid-launcher: auxiliary sched_setaffinity failed: %s\n", strerror(errno));
        return;
    }
    cpu_set_t effective;
    if (sched_getaffinity(0, sizeof(effective), &effective) != 0) {
        fprintf(stderr, "podroid-launcher: cannot confirm auxiliary affinity: %s\n", strerror(errno));
        return;
    }
    char mask[CPU_SETSIZE * 5];
    size_t len = 0;
    for (int cpu = 0; cpu < CPU_SETSIZE; cpu++) {
        if (CPU_ISSET(cpu, &effective)) {
            len += (size_t)snprintf(mask + len, sizeof(mask) - len, "%s%d", len ? "," : "", cpu);
        }
    }
    fprintf(stderr, "podroid-launcher: auxiliary CPUs effective=%s requested=%s\n",
            len ? mask : "<empty>", cores);
}

int main(int argc, char *argv[]) {
    if (argc < 2) {
        fprintf(stderr, "podroid-launcher: usage: launcher <qemu-path> [args...]\n");
        return 2;
    }

    /* Ignore SIGPIPE so a write to a broken stderr pipe (read end owned by a
     * dead app process) is a clean EPIPE, not a fatal SIGPIPE. */
    (void)signal(SIGPIPE, SIG_IGN);

    /* Detach into our own session so process-group kills cannot reach QEMU.
     * Failure is non-fatal — we still launch QEMU, just without the
     * process-group protection (revert to surviving per-process only). */
    if (setsid() < 0) {
        /* We were already a group leader (rare): fall back to a new group. */
        (void)setpgid(0, 0);
    }

    /* Record our pid, which execve() preserves into QEMU, so a later app
     * launch can adopt the surviving VM instead of double-starting. */
    const char *pidfile = getenv("PODROID_PIDFILE");
    if (pidfile != NULL && pidfile[0] != '\0') {
        FILE *f = fopen(pidfile, "w");
        if (f != NULL) {
            fprintf(f, "%d\n", (int)getpid());
            fclose(f);
        }
    }

    /* In split mode this is the small/auxiliary group. */
    bind_aux_cores();

    /* exec the real QEMU. */
    execv(argv[1], &argv[1]);

    /* execv only returns on failure. */
    perror("podroid-launcher: execv");
    return 127;
}
