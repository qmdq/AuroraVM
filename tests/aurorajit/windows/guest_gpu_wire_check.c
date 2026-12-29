#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define __declspec(x)
#include "guest_gpu.c"

static unsigned sequence, state, count, remaining;
static unsigned triangles, cubes, clears;
static float saved_vertex;
static uint32_t saved_texel;
static uint32_t ack;
static int run_benchmark;

char *GetCommandLineA(void)
{
    static char demo[] = "guest_gpu.exe 0123456789abcdef0123456789abcdef";
    static char measured[] = "\"C:\\GPU Lab\\guest_gpu.exe\" 0123456789abcdef0123456789abcdef 60hz clear";
    return run_benchmark ? measured : demo;
}
void *GetStdHandle(int32_t id) { (void)id; return NULL; }
int WriteFile(void *f, const void *text, uint32_t n, uint32_t *written, void *overlapped)
{ (void)f; (void)overlapped; (void)text; *written = n; return 1; }
void Sleep(uint32_t ms) { (void)ms; }
int QueryPerformanceFrequency(int64_t *value) { *value = 1000; return 1; }
int QueryPerformanceCounter(int64_t *value)
{
    static int64_t now;
    *value = (now += 20);
    return 1;
}
void ExitProcess(uint32_t code)
{
    assert(!code);
    if (run_benchmark) {
        assert(sequence > 0 && clears == sequence && samples[0].sequence > 1);
        assert(samples[0].build == 20 && samples[0].rtt == 20);
        puts("Verified 60 Hz profiling, warmup exclusion and split ACKs with mock time.");
    } else {
        assert(sequence == 1200 && triangles && cubes && clears);
        puts("Verified 1200 guest frames and fragmented ACKs with mock Winsock.");
    }
    exit(code);
}
int WSAStartup(uint16_t version, void *data) { assert(version == 0x202 && data); return 0; }
int WSACleanup(void) { return 0; }
uintptr_t socket(int family, int type, int protocol) { assert(family == 2 && type == 1 && protocol == 6); return 1; }
int connect(uintptr_t fd, const void *a, int n)
{
    const unsigned char addr[] = {2, 0, 0xa4, 3, 10, 0, 2, 2};
    assert(fd == 1 && n == 16 && memcmp(a, addr, sizeof(addr)) == 0);
    return 0;
}
int setsockopt(uintptr_t fd, int level, int name, const void *value, int size)
{ (void)fd; (void)level; (void)name; (void)value; (void)size; return 0; }
int closesocket(uintptr_t fd) { assert(fd == 1); return 0; }
int send(uintptr_t fd, const void *p, int n, int flags)
{
    assert(fd == 1 && flags == 0);
    switch (state) {
    case 0:
        assert(n == 16 && ((const uint8_t *)p)[7] == 0xef);
        state = 1;
        break;
    case 1: {
        const uint32_t *header = p;
        assert(n == 20 && be32(header[0]) == 0x51475055 && be32(header[1]) == 1);
        ack = header[2];
        assert(be32(ack) == ++sequence);
        count = be32(header[4]);
        assert(count <= 12);
        state = count ? 2 : 3;
        if (!count) ++clears;
        remaining = sizeof(ack);
        break;
    }
    case 2: {
        const Draw *draw = p;
        assert(n == (int)(count * sizeof(*draw)));
        if (count == 1) {
            if (!triangles) saved_vertex = draw->vertices[0][1];
            else assert(draw->vertices[0][1] != saved_vertex);
            ++triangles;
        } else {
            if (sequence == 241) saved_texel = draw->texels[0];
            if (sequence == 271) assert(draw->texels[0] != saved_texel);
            ++cubes;
        }
        for (unsigned i = 0; i < count; ++i)
            for (unsigned v = 0; v < 3; ++v)
                for (unsigned k = 0; k < 4; ++k) {
                    assert(draw[i].vertices[v][k] >= -4.0f && draw[i].vertices[v][k] <= 4.0f);
                    assert(draw[i].colors[v][k] >= 0.0f && draw[i].colors[v][k] <= 1.0f);
                }
        state = 3;
        break;
    }
    default: abort();
    }
    return n;
}
int recv(uintptr_t fd, void *out, int n, int flags)
{
    assert(fd == 1 && state == 3 && flags == 0 && (unsigned)n == remaining);
    *(uint8_t *)out = ((uint8_t *)&ack)[sizeof(ack) - remaining];
    if (--remaining == 0) state = 1;
    return 1;
}

int main(int argc, char **argv)
{
    (void)argv;
    run_benchmark = argc > 1;
    uint8_t token[16];
    int hz;
    enum Scene scene;
    assert(read_options("guest.exe 0123456789abcdef0123456789abcdef throughput triangle", token, &hz, &scene));
    assert(hz == 0 && scene == TRIANGLE);
    assert(!read_options("guest.exe 0123456789abcdef0123456789abcdef 60hz invalid", token, &hz, &scene));
    entry();
}
