/* SPDX-License-Identifier: GPL-2.0-only */
/* App-UID storage benchmark for the F2FS path holding the Windows disk.
 *
 * Read modes fill the test file with real data first, fsync it and drop the
 * clean page cache with POSIX_FADV_DONTNEED, so a sparse zero page cannot
 * masquerade as storage throughput. Writes use a fresh file.
 *
 * Usage: diskbench MODE PATH BLOCK_KB SIZE_MB [THREADS]
 * Modes: seqread seqreaddirect randread randreaddirect
 *        seqwrite seqwritedirect randwrite randwritedirect mmapread
 * Prints one JSON object and removes its own test file.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define LAT_CAP 65536

struct worker {
    pthread_t thread;
    int fd;
    size_t block, size;
    uint64_t seed;
    int write;
    uint64_t *lat_ns;
    size_t lat_cap, lat_n;
    uint64_t bytes;
    int error;
};

static uint64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + ts.tv_nsec;
}

static uint64_t rnd(uint64_t *s) {
    *s = *s * 6364136223846793005ull + 1442695040888963407ull;
    return *s >> 33;
}

static int cmp_u64(const void *a, const void *b) {
    uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;
    return x < y ? -1 : x > y ? 1 : 0;
}

static void *run(void *opaque) {
    struct worker *w = opaque;
    char *buf;
    if (posix_memalign((void **)&buf, 16384, w->block)) {
        w->error = ENOMEM;
        return NULL;
    }
    memset(buf, 0x5a, w->block);
    size_t blocks = w->size / w->block;
    for (size_t i = 0; i < blocks; i++) {
        off_t off = w->seed
            ? (off_t)(rnd(&w->seed) % (w->size / w->block)) * (off_t)w->block
            : (off_t)i * (off_t)w->block;
        uint64_t t = now_ns();
        ssize_t n = w->write
            ? pwrite(w->fd, buf, w->block, off)
            : pread(w->fd, buf, w->block, off);
        uint64_t d = now_ns() - t;
        if (n != (ssize_t)w->block) {
            w->error = errno ? errno : EIO;
            break;
        }
        if (w->lat_n < w->lat_cap) w->lat_ns[w->lat_n++] = d;
        w->bytes += (uint64_t)n;
    }
    free(buf);
    return NULL;
}

static int prepare(int fd, size_t size) {
    const size_t chunk = 1024 * 1024;
    char *buf;
    if (posix_memalign((void **)&buf, 16384, chunk)) return ENOMEM;
    memset(buf, 0x5a, chunk);
    for (off_t off = 0; off < (off_t)size; off += (off_t)chunk) {
        size_t n = (size_t)size - (size_t)off < chunk ? (size_t)size - (size_t)off : chunk;
        if (pwrite(fd, buf, n, off) != (ssize_t)n) {
            free(buf);
            return errno ? errno : EIO;
        }
    }
    free(buf);
    if (fsync(fd)) return errno ? errno : EIO;
    posix_fadvise(fd, 0, 0, POSIX_FADV_DONTNEED);
    return 0;
}

int main(int argc, char **argv) {
    if (argc < 5) {
        fprintf(stderr, "usage: %s MODE PATH BLOCK_KB SIZE_MB [THREADS]\n", argv[0]);
        return 2;
    }
    const char *mode = argv[1], *path = argv[2];
    size_t block = (size_t)strtoull(argv[3], NULL, 10) * 1024;
    size_t size = (size_t)strtoull(argv[4], NULL, 10) * 1024 * 1024;
    int threads = argc > 5 ? atoi(argv[5]) : 1;
    if (!block || !size || threads < 1 || threads > 64) return 2;
    if (block > 16 * 1024 * 1024 || size > 8ull * 1024 * 1024 * 1024) return 2;

    int direct = strstr(mode, "direct") != NULL;
    int write = strstr(mode, "write") != NULL;
    int random = strstr(mode, "rand") != NULL;
    int use_mmap = strcmp(mode, "mmapread") == 0;
    int flags = O_RDWR | O_CREAT | O_EXCL;
    if (direct) flags |= O_DIRECT;
    int fd = open(path, flags, 0600);
    if (fd < 0) {
        if (errno == EEXIST) fprintf(stderr, "refusing to overwrite %s\n", path);
        else perror("open");
        return 3;
    }
    if (ftruncate(fd, (off_t)size)) {
        perror("ftruncate");
        close(fd);
        unlink(path);
        return 3;
    }
    posix_fadvise(fd, 0, 0, random ? POSIX_FADV_RANDOM : POSIX_FADV_SEQUENTIAL);

    if (!write && prepare(fd, size)) {
        fprintf(stderr, "prepare failed\n");
        close(fd);
        unlink(path);
        return 3;
    }
    if (use_mmap) {
        uint64_t start = now_ns();
        void *p = mmap(NULL, size, PROT_READ, MAP_SHARED, fd, 0);
        if (p == MAP_FAILED) {
            perror("mmap");
            close(fd);
            unlink(path);
            return 3;
        }
        volatile unsigned char sink = 0;
        for (size_t i = 0; i < size; i += 4096) sink ^= ((unsigned char *)p)[i];
        munmap(p, size);
        uint64_t end = now_ns();
        (void)sink;
        printf("{\"mode\":\"%s\",\"block_kb\":%zu,\"size_mb\":%zu,\"threads\":%d,"
               "\"mb_s\":%.3f,\"avg_ms\":%.4f,\"p95_ms\":0,\"p99_ms\":0,"
               "\"bytes\":%zu,\"ios\":%zu,\"error\":0}\n",
               mode, block / 1024, size / 1048576, threads,
               size / 1048576.0 / ((end - start) / 1e9),
               (end - start) / 1e6 / (size / 4096), size, size / 4096);
        close(fd);
        unlink(path);
        return 0;
    }

    uint64_t *lat = calloc((size_t)threads * LAT_CAP, sizeof(uint64_t));
    struct worker *w = calloc((size_t)threads, sizeof(*w));
    if (!lat || !w) return 4;
    for (int i = 0; i < threads; i++) {
        w[i].fd = fd;
        w[i].block = block;
        w[i].size = size;
        w[i].seed = random ? (0x9e3779b97f4a7c15ull ^ (uint64_t)(i + 1)) : 0;
        w[i].write = write;
        w[i].lat_ns = lat + (size_t)i * LAT_CAP;
        w[i].lat_cap = LAT_CAP;
    }
    uint64_t start = now_ns();
    for (int i = 0; i < threads; i++)
        if (pthread_create(&w[i].thread, NULL, run, &w[i])) return 5;
    for (int i = 0; i < threads; i++) pthread_join(w[i].thread, NULL);
    uint64_t end = now_ns();
    if (write) fsync(fd);

    uint64_t bytes = 0, ios = 0, lat_total = 0;
    for (int i = 0; i < threads; i++) {
        bytes += w[i].bytes;
        ios += w[i].lat_n;
        lat_total += w[i].lat_n;
    }
    uint64_t *all = calloc(lat_total ? (size_t)lat_total : 1, sizeof(uint64_t));
    if (!all) return 4;
    size_t at = 0;
    for (int i = 0; i < threads; i++) {
        memcpy(all + at, w[i].lat_ns, w[i].lat_n * sizeof(uint64_t));
        at += w[i].lat_n;
    }
    qsort(all, lat_total, sizeof(uint64_t), cmp_u64);
    double sec = (end - start) / 1e9;
    double avg = lat_total ? (double)all[lat_total / 2] / 1e6 : 0;
    double p95 = lat_total ? (double)all[(size_t)(lat_total * 0.95)] / 1e6 : 0;
    double p99 = lat_total ? (double)all[(size_t)(lat_total * 0.99)] / 1e6 : 0;
    int error = 0;
    for (int i = 0; i < threads; i++) if (w[i].error) error = w[i].error;
    printf("{\"mode\":\"%s\",\"block_kb\":%zu,\"size_mb\":%zu,\"threads\":%d,"
           "\"mb_s\":%.3f,\"avg_ms\":%.4f,\"p95_ms\":%.4f,\"p99_ms\":%.4f,"
           "\"bytes\":%llu,\"ios\":%llu,\"error\":%d}\n",
           mode, block / 1024, size / 1048576, threads,
           bytes / 1048576.0 / sec, avg, p95, p99,
           (unsigned long long)bytes, (unsigned long long)lat_total, error);
    free(all);
    free(w);
    free(lat);
    close(fd);
    unlink(path);
    return error ? 6 : 0;
}
