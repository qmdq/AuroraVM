/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * Freestanding WinPE ARM64 benchmark. It only opens a 2 GiB scratch disk
 * whose 4 KiB block at 1 GiB is filled with the fixture marker byte.
 */
#include <stdint.h>
#include <stddef.h>

typedef void *Handle;
#define API __declspec(dllimport)
API Handle CreateFileW(const uint16_t *, uint32_t, uint32_t, void *,
                       uint32_t, uint32_t, Handle);
API int CloseHandle(Handle);
API int DeviceIoControl(Handle, uint32_t, void *, uint32_t, void *,
                        uint32_t, uint32_t *, void *);
API int SetFilePointerEx(Handle, int64_t, int64_t *, uint32_t);
API int ReadFile(Handle, void *, uint32_t, uint32_t *, void *);
API int WriteFile(Handle, const void *, uint32_t, uint32_t *, void *);
API int FlushFileBuffers(Handle);
API int QueryPerformanceCounter(int64_t *);
API int QueryPerformanceFrequency(int64_t *);
API Handle GetStdHandle(int);
API __declspec(noreturn) void ExitProcess(uint32_t);

#ifndef AVM_DEPTH
#define AVM_DEPTH 1
#endif
#if AVM_DEPTH > 1
typedef struct {
    uintptr_t internal, internal_high;
    uint32_t offset, offset_high;
    Handle event;
} Overlapped;
API Handle CreateIoCompletionPort(Handle, Handle, uintptr_t, uint32_t);
API int GetQueuedCompletionStatus(Handle, uint32_t *, uintptr_t *, Overlapped **, uint32_t);
API int GetOverlappedResult(Handle, Overlapped *, uint32_t *, int);
API uint32_t GetLastError(void);
static Handle async_disk, async_port;
#endif

enum {
    BLOCK = 4096, MIB = 1024 * 1024, SPAN = 64 * MIB,
    BLOCKS = SPAN / BLOCK, SAMPLES = 8192, MARKER = 0x73,
};
static _Alignas(BLOCK) unsigned char buf[MIB];
static _Alignas(BLOCK) char out[BLOCK];
static uint32_t out_len;
static uint32_t order[BLOCKS];
static unsigned char modified[BLOCKS];
static uint64_t write_ticks[SAMPLES], read_ticks[SAMPLES];
static int64_t frequency;

static void append(const char *s)
{
    while (*s) {
        out[out_len++] = *s++;
    }
}

static void number(uint64_t value)
{
    char digits[24];
    unsigned n = 0;

    do {
        digits[n++] = '0' + value % 10;
        value /= 10;
    } while (value);
    while (n) {
        out[out_len++] = digits[--n];
    }
}

static __declspec(noreturn) void fail(const char *phase)
{
    if (out_len) {
        append("\n");
    }
    append("{\"error\":\"");
    append(phase);
    append("\"}\n");
    uint32_t done;
    WriteFile(GetStdHandle(-11), out, out_len, &done, NULL);
    ExitProcess(1);
}

static uint64_t ticks(void)
{
    int64_t value;

    if (!QueryPerformanceCounter(&value)) {
        fail("QueryPerformanceCounter");
    }
    return value;
}

static uint64_t us(uint64_t elapsed)
{
    return elapsed * 1000000 / (uint64_t)frequency;
}

static int transfer(Handle disk, uint32_t bytes, uint64_t offset, int write,
                    void *data)
{
    uint32_t done;

    if (!SetFilePointerEx(disk, offset, NULL, 0)) {
        return 0;
    }
    int ok = write ? WriteFile(disk, data, bytes, &done, NULL)
                   : ReadFile(disk, data, bytes, &done, NULL);
    return ok && done == bytes;
}

#if AVM_DEPTH > 1
static void open_async_disk(const uint16_t *path)
{
    /* ReOpenFile does not support the WinPE physical-disk handle. Open the
     * path with its own flags and independently check the same marker. */
    async_disk = CreateFileW(path, 0xc0000000u, 3, NULL, 3, 0x60000000u, NULL);
    if (async_disk == (Handle)-1) fail("open scratch disk for overlapped IO");
    uint64_t length = 0;
    uint32_t done;
    Overlapped request = {0};
    int ok = DeviceIoControl(async_disk, 0x7405c, NULL, 0, &length, sizeof(length),
                             &done, &request);
    if ((!ok && GetLastError() != 997) ||
        !GetOverlappedResult(async_disk, &request, &done, 1) || done != sizeof(length) ||
        length != 2ULL * 1024 * MIB) fail("overlapped scratch disk length");
    request = (Overlapped){ .offset = 1024 * MIB };
    ok = ReadFile(async_disk, buf, BLOCK, &done, &request);
    if ((!ok && GetLastError() != 997) ||
        !GetOverlappedResult(async_disk, &request, &done, 1) || done != BLOCK) {
        fail("overlapped scratch disk marker read");
    }
    for (uint32_t i = 0; i < BLOCK; ++i) {
        if (buf[i] != MARKER) fail("overlapped scratch disk marker");
    }
    async_port = CreateIoCompletionPort(async_disk, NULL, 1, 1);
    if (!async_port) fail("create IO completion port");
}
#endif

static Handle scratch_disk(void)
{
    for (uint16_t digit = '0'; digit <= '9'; ++digit) {
        uint16_t path[] = {'\\','\\','.','\\','P','h','y','s','i','c','a','l',
                           'D','r','i','v','e',digit,0};
        Handle disk = CreateFileW(path, 0xc0000000u, 3, NULL, 3, 0x20000000u, NULL);
        if (disk == (Handle)-1) {
            continue;
        }
        uint64_t length;
        uint32_t done;
        if (DeviceIoControl(disk, 0x7405c, NULL, 0, &length, sizeof(length),
                            &done, NULL) && done == sizeof(length) &&
            length == 2ULL * 1024 * MIB &&
            transfer(disk, BLOCK, 1024ULL * MIB, 0, buf)) {
            uint32_t i = 0;
            while (i < BLOCK && buf[i] == MARKER) {
                ++i;
            }
            if (i == BLOCK) {
#if AVM_DEPTH > 1
                open_async_disk(path);
#endif
                return disk;
            }
        }
        CloseHandle(disk);
    }
    fail("marked scratch disk missing");
}

static void shuffle(uint32_t seed)
{
    for (uint32_t i = 0; i < BLOCKS; ++i) {
        order[i] = i;
    }
    for (uint32_t i = BLOCKS - 1; i; --i) {
        seed ^= seed << 13;
        seed ^= seed >> 17;
        seed ^= seed << 5;
        uint32_t j = seed % (i + 1), swap = order[j];
        order[j] = order[i];
        order[i] = swap;
    }
}

static void sift_down(uint64_t *a, uint32_t i, uint32_t n)
{
    while (2 * i + 1 < n) {
        uint32_t child = 2 * i + 1;
        if (child + 1 < n && a[child + 1] > a[child]) {
            ++child;
        }
        if (a[i] >= a[child]) {
            break;
        }
        uint64_t swap = a[i];
        a[i] = a[child];
        a[child] = swap;
        i = child;
    }
}

static void random_stats(const char *key, uint64_t *samples, uint64_t elapsed)
{
    uint64_t total = 0;
    for (uint32_t i = 0; i < SAMPLES; ++i) {
        total += samples[i];
    }
    for (uint32_t i = SAMPLES / 2; i; --i) {
        sift_down(samples, i - 1, SAMPLES);
    }
    for (uint32_t i = SAMPLES - 1; i; --i) {
        uint64_t swap = samples[i];
        samples[i] = samples[0];
        samples[0] = swap;
        sift_down(samples, 0, i);
    }
    append(key);
    append("{\"bytes\":"); number(SAMPLES * BLOCK);
    append(",\"elapsed_us\":"); number(us(elapsed));
    append(",\"mean_us\":"); number(us(total) / SAMPLES);
    append(",\"p50_us\":"); number(us(samples[SAMPLES / 2]));
    append(",\"p95_us\":"); number(us(samples[SAMPLES * 95 / 100]));
    append(",\"p99_us\":"); number(us(samples[SAMPLES * 99 / 100]));
    append("}");
}

static uint64_t flush(Handle disk)
{
    uint64_t start = ticks();
    if (!FlushFileBuffers(disk)) {
        fail("flush");
    }
    return ticks() - start;
}

static void set_pattern(unsigned char value, uint32_t bytes)
{
    for (uint32_t i = 0; i < bytes; ++i) {
        buf[i] = value;
    }
}

#if AVM_DEPTH > 1
typedef struct {
    Overlapped request;
    uint64_t started;
    uint32_t sample;
} AsyncSlot;
static AsyncSlot slots[AVM_DEPTH];
static _Alignas(BLOCK) unsigned char async_buf[AVM_DEPTH][BLOCK];

static void submit(Handle disk, unsigned slot, uint32_t sample, int writing)
{
    AsyncSlot *s = &slots[slot];
    uint32_t block = order[sample];
    s->request = (Overlapped){ .offset = block * BLOCK };
    s->sample = sample;
    s->started = ticks();
    int ok = writing ? WriteFile(disk, async_buf[slot], BLOCK, NULL, &s->request)
                     : ReadFile(disk, async_buf[slot], BLOCK, NULL, &s->request);
    if (!ok && GetLastError() != 997) {
        fail(writing ? "async write submission" : "async read submission");
    }
    if (writing) modified[block] = 1;
}

static uint64_t async_random(int writing, uint64_t *samples)
{
    for (unsigned i = 0; i < AVM_DEPTH && writing; ++i) {
        for (unsigned j = 0; j < BLOCK; ++j) async_buf[i][j] = 0xa9;
    }
    uint64_t start = ticks();
    uint32_t submitted = 0;
    for (; submitted < AVM_DEPTH; ++submitted) {
        submit(async_disk, submitted, submitted, writing);
    }
    for (uint32_t received = 0; received < SAMPLES; ++received) {
        Overlapped *request = NULL;
        uintptr_t key;
        uint32_t bytes;
        if (!GetQueuedCompletionStatus(async_port, &bytes, &key, &request, 15000) ||
            key != 1 || !request || bytes != BLOCK) {
            fail(writing ? "async write completion" : "async read completion");
        }
        AsyncSlot *s = (AsyncSlot *)request;
        samples[s->sample] = ticks() - s->started;
        if (submitted < SAMPLES) {
            submit(async_disk, (unsigned)(s - slots), submitted++, writing);
        }
    }
    return ticks() - start;
}
#endif

void entry(void)
{
    if (!QueryPerformanceFrequency(&frequency) || frequency <= 0) {
        fail("QueryPerformanceFrequency");
    }
    Handle disk = scratch_disk();
    set_pattern(0x25, MIB);
    uint64_t start = ticks();
    for (uint32_t off = 0; off < SPAN; off += MIB) {
        if (!transfer(disk, MIB, off, 1, buf)) {
            fail("seq write");
        }
    }
    uint64_t seq_write = ticks() - start;
    uint64_t seq_flush = flush(disk);

    start = ticks();
    for (uint32_t off = 0; off < SPAN; off += MIB) {
        if (!transfer(disk, MIB, off, 0, buf)) {
            fail("seq read");
        }
    }
    uint64_t seq_read = ticks() - start;

    set_pattern(0xa9, BLOCK);
    shuffle(1);
#if AVM_DEPTH > 1
    uint64_t random_write = async_random(1, write_ticks);
#else
    start = ticks();
    for (uint32_t i = 0; i < SAMPLES; ++i) {
        uint32_t block = order[i];
        uint64_t t = ticks();
        if (!transfer(disk, BLOCK, (uint64_t)block * BLOCK, 1, buf)) {
            fail("random write");
        }
        write_ticks[i] = ticks() - t;
        modified[block] = 1;
    }
    uint64_t random_write = ticks() - start;
#endif
    uint64_t random_flush = flush(disk);

    shuffle(2);
#if AVM_DEPTH > 1
    uint64_t random_read = async_random(0, read_ticks);
    CloseHandle(async_disk);
    CloseHandle(async_port);
#else
    start = ticks();
    for (uint32_t i = 0; i < SAMPLES; ++i) {
        uint64_t t = ticks();
        if (!transfer(disk, BLOCK, (uint64_t)order[i] * BLOCK, 0, buf)) {
            fail("random read");
        }
        read_ticks[i] = ticks() - t;
    }
    uint64_t random_read = ticks() - start;
#endif

    unsigned verified = 0;
    for (uint32_t i = 0; i < BLOCKS; i += 127) {
        if (!transfer(disk, BLOCK, (uint64_t)i * BLOCK, 0, buf)) {
            fail("verify read");
        }
        unsigned char expected = modified[i] ? 0xa9 : 0x25;
        for (uint32_t j = 0; j < BLOCK; ++j) {
            if (buf[j] != expected) {
                fail("verify data");
            }
        }
        ++verified;
    }

    append("{\"bench\":\"avm_qd1_v2\",\"qpc_hz\":"); number(frequency);
    append(",\"iodepth\":"); number(AVM_DEPTH);
    append(",\"seq_bytes\":"); number(SPAN);
    append(",\"seq_write_us\":"); number(us(seq_write));
    append(",\"seq_read_us\":"); number(us(seq_read));
    append(",\"seq_flush_us\":"); number(us(seq_flush));
    append(",\"random_flush_us\":"); number(us(random_flush));
    random_stats(",\"write\":", write_ticks, random_write);
    random_stats(",\"read\":", read_ticks, random_read);
    append(",\"verified_blocks\":"); number(verified);
    append("}\n");
    if (!transfer(disk, BLOCK, 0, 1, out)) {
        fail("result write");
    }
    flush(disk);
    uint32_t done;
    WriteFile(GetStdHandle(-11), out, out_len, &done, NULL);
    CloseHandle(disk);
    ExitProcess(0);
}
