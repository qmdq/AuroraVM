#include <stdint.h>
#include <stddef.h>

#define IMPORT __declspec(dllimport)
IMPORT char *GetCommandLineA(void);
IMPORT void *GetStdHandle(int32_t id);
IMPORT int WriteFile(void *file, const void *buf, uint32_t bytes, uint32_t *written, void *overlapped);
IMPORT void Sleep(uint32_t ms);
IMPORT int QueryPerformanceCounter(int64_t *value);
IMPORT int QueryPerformanceFrequency(int64_t *value);
IMPORT __declspec(noreturn) void ExitProcess(uint32_t code);
IMPORT int WSAStartup(uint16_t version, void *data);
IMPORT int WSACleanup(void);
IMPORT uintptr_t socket(int family, int type, int protocol);
IMPORT int connect(uintptr_t fd, const void *address, int size);
IMPORT int setsockopt(uintptr_t fd, int level, int name, const void *value, int size);
IMPORT int send(uintptr_t fd, const void *data, int size, int flags);
IMPORT int recv(uintptr_t fd, void *data, int size, int flags);
IMPORT int closesocket(uintptr_t fd);

typedef struct Draw {
    float vertices[3][4];
    float colors[3][4];
    uint32_t texels[4];
} Draw;
_Static_assert(sizeof(Draw) == 112, "draw protocol");

static uint32_t be32(uint32_t x)
{
    return (x << 24) | ((x & 0xff00) << 8) | ((x >> 8) & 0xff00) | (x >> 24);
}

static void message(const char *text)
{
    uint32_t size = 0, written;
    while (text[size]) ++size;
    WriteFile(GetStdHandle(-11), text, size, &written, 0);
}

static int token_byte(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

enum Scene { CLEAR, TRIANGLE, CUBE };

static int word_is(const char *start, const char *end, const char *word)
{
    while (start < end && *word && *start == *word) {
        ++start;
        ++word;
    }
    return start == end && !*word;
}

static int separator(char c) { return c == ' ' || c == '\t'; }

static int read_options(const char *arg, uint8_t token[16], int *hz, enum Scene *scene)
{
    // Skip the executable name, including paths quoted by the shell.
    if (*arg == '"') {
        do { ++arg; } while (*arg && *arg != '"');
        if (*arg) ++arg;
    } else {
        while (*arg && !separator(*arg)) ++arg;
    }
    while (separator(*arg)) ++arg;
    const char *end = arg;
    while (*end && !separator(*end)) ++end;
    if (end - arg != 32) return 0;
    for (unsigned i = 0; i < 16; ++i) {
        int hi = token_byte(arg[2 * i]);
        int lo = token_byte(arg[2 * i + 1]);
        if (hi < 0 || lo < 0) return 0;
        token[i] = (uint8_t)(hi * 16 + lo);
    }
    while (separator(*end)) ++end;
    *hz = -1;
    *scene = CUBE;
    if (!*end) return 1;
    arg = end;
    while (*end && !separator(*end)) ++end;
    if (word_is(arg, end, "throughput")) *hz = 0;
    else if (word_is(arg, end, "30hz")) *hz = 30;
    else if (word_is(arg, end, "60hz")) *hz = 60;
    else return 0;
    while (separator(*end)) ++end;
    if (!*end) return 1;
    arg = end;
    while (*end && !separator(*end)) ++end;
    if (word_is(arg, end, "clear")) *scene = CLEAR;
    else if (word_is(arg, end, "triangle")) *scene = TRIANGLE;
    else if (!word_is(arg, end, "cube")) return 0;
    while (separator(*end)) ++end;
    return !*end;
}

static int send_all(uintptr_t fd, const void *data, int size)
{
    const uint8_t *p = data;
    while (size > 0) {
        int n = send(fd, p, size, 0);
        if (n <= 0) return 0;
        p += n;
        size -= n;
    }
    return 1;
}

static int exchange(uintptr_t fd, uint32_t seq, uint32_t clear, const Draw *draws, unsigned count)
{
    uint32_t header[5] = { be32(0x51475055), be32(1), be32(seq), clear, be32(count) };
    if (!send_all(fd, header, sizeof(header)) || !send_all(fd, draws, (int)(count * sizeof(Draw)))) return 0;
    uint32_t ack = 0;
    uint8_t *p = (uint8_t *)&ack;
    int left = sizeof(ack);
    while (left) {
        int n = recv(fd, p, left, 0);
        if (n <= 0) return 0;
        p += n;
        left -= n;
    }
    return ack == be32(seq);
}

static void rotate(float *c, float *s, float dc, float ds)
{
    float next = *c * dc - *s * ds;
    *s = *s * dc + *c * ds;
    *c = next;
}

static void triangle(Draw *draw, float c, float s, unsigned frame)
{
    static const float xy[3][2] = { {0.0f, -0.7f}, {0.62f, 0.42f}, {-0.62f, 0.42f} };
    for (unsigned i = 0; i < 3; ++i) {
        draw->vertices[i][0] = (c * xy[i][0] - s * xy[i][1]) * 0.66f;
        draw->vertices[i][1] = s * xy[i][0] + c * xy[i][1];
        draw->vertices[i][2] = 0;
        draw->vertices[i][3] = 0;
        for (unsigned k = 0; k < 4; ++k) draw->colors[i][k] = k == 3 || k == (i + frame / 50) % 3 ? 1.0f : 0.08f;
    }
    for (unsigned i = 0; i < 4; ++i) draw->texels[i] = 0xffffffff;
}

static unsigned cube(Draw *draws, float c, float s, float cx, float sx, unsigned frame)
{
    static const unsigned faces[6][4] = {
        {0, 2, 3, 1}, {4, 5, 7, 6}, {0, 1, 5, 4},
        {2, 6, 7, 3}, {0, 4, 6, 2}, {1, 3, 7, 5},
    };
    static const unsigned order[6] = {0, 1, 2, 0, 2, 3};
    static const float uv[4][2] = {{0, 0}, {1, 0}, {1, 1}, {0, 1}};
    static const uint32_t palette[4] = {0xffeb7a23, 0xff5be3f8, 0xffe94bea, 0xff3026e9};
    float points[8][2];
    for (unsigned i = 0; i < 8; ++i) {
        float x = i & 1 ? 0.53f : -0.53f;
        float y = i & 2 ? 0.53f : -0.53f;
        float z = i & 4 ? 0.53f : -0.53f;
        float depth = -s * x + c * z;
        points[i][0] = (c * x + s * z) * 0.72f;
        points[i][1] = cx * y - sx * depth;
    }
    unsigned count = 0;
    for (unsigned f = 0; f < 6; ++f) {
        const unsigned *face = faces[f];
        const float *a = points[face[0]], *b = points[face[1]], *d = points[face[2]];
        if ((b[0] - a[0]) * (d[1] - a[1]) - (b[1] - a[1]) * (d[0] - a[0]) <= 0) continue;
        for (unsigned t = 0; t < 2; ++t) {
            Draw *draw = &draws[count++];
            for (unsigned v = 0; v < 3; ++v) {
                unsigned corner = order[t * 3 + v];
                draw->vertices[v][0] = points[face[corner]][0];
                draw->vertices[v][1] = points[face[corner]][1];
                draw->vertices[v][2] = uv[corner][0];
                draw->vertices[v][3] = uv[corner][1];
                for (unsigned k = 0; k < 3; ++k) draw->colors[v][k] = 1.0f - 0.08f * (float)f;
                draw->colors[v][3] = 1.0f;
            }
            for (unsigned p = 0; p < 4; ++p) draw->texels[p] = palette[(p + f + frame / 90) % 4];
        }
    }
    return count;
}

static uintptr_t open_lab(void)
{
    // sockaddr_in for QEMU SLIRP's default host address: 10.0.2.2:41987.
    const uint8_t address[16] = { 2, 0, 0xa4, 0x03, 10, 0, 2, 2 };
    for (unsigned attempt = 0; attempt < 80; ++attempt) {
        uintptr_t fd = socket(2, 1, 6);
        if (fd == UINTPTR_MAX) break;
        if (connect(fd, address, sizeof(address)) == 0) return fd;
        closesocket(fd);
        Sleep(250);
    }
    return UINTPTR_MAX;
}

#define MAX_SAMPLES 16384
typedef struct Sample {
    uint32_t sequence;
    uint64_t build;
    uint64_t rtt;
    uint64_t wait;
} Sample;

static Sample samples[MAX_SAMPLES];

static int64_t counter(void)
{
    int64_t ticks;
    if (!QueryPerformanceCounter(&ticks)) ExitProcess(6);
    return ticks;
}

static char *decimal(char *out, uint64_t number)
{
    char reversed[20];
    unsigned length = 0;
    do {
        reversed[length++] = (char)('0' + number % 10);
        number /= 10;
    } while (number);
    while (length) *out++ = reversed[--length];
    return out;
}

static void save_samples(int64_t frequency, unsigned count, unsigned dropped)
{
    char row[96];
    message("# qpc_hz=");
    *decimal(row, (uint64_t)frequency) = 0;
    message(row);
    message(",dropped_samples=");
    *decimal(row, dropped) = 0;
    message(row);
    message("\r\nsequence,build_ticks,ack_rtt_ticks,pacing_wait_ticks\r\n");
    for (unsigned i = 0; i < count; ++i) {
        char *p = decimal(row, samples[i].sequence);
        *p++ = ',';
        p = decimal(p, samples[i].build);
        *p++ = ',';
        p = decimal(p, samples[i].rtt);
        *p++ = ',';
        p = decimal(p, samples[i].wait);
        *p++ = '\r';
        *p++ = '\n';
        *p = 0;
        message(row);
    }
}

static int benchmark(uintptr_t fd, int hz, enum Scene scene)
{
    int64_t frequency;
    if (!QueryPerformanceFrequency(&frequency) || frequency <= 0) return 6;
    int64_t start = counter();
    int64_t warmupEnd = start + 10 * frequency;
    int64_t end = warmupEnd + 60 * frequency;
    int64_t period = hz ? frequency / hz : 0;
    int64_t deadline = start;
    unsigned captured = 0, dropped = 0;
    int result = 0;
    float c = 1, s = 0, cx = 1, sx = 0;
    Draw draws[12];
    for (uint32_t seq = 1; ; ++seq) {
        int64_t ready = counter(), build = ready;
        if (deadline > ready) {
            Sleep((uint32_t)(((deadline - ready) * 1000 + frequency - 1) / frequency));
            build = counter();
        }
        if (build >= end) break;
        if (period) {
            // Skip missed slots instead of sending catch-up bursts.
            deadline += ((build - deadline > 0 ? build - deadline : 0) / period + 1) * period;
        }
        unsigned count = 0;
        if (scene == TRIANGLE) {
            triangle(draws, c, s, seq);
            count = 1;
        } else if (scene == CUBE) {
            count = cube(draws, c, s, cx, sx, seq);
        }
        rotate(&c, &s, 0.9995500f, 0.0299955f);
        rotate(&cx, &sx, 0.9998555f, 0.0169992f);
        int64_t sent = counter();
        if (!exchange(fd, seq, 0xff242017u, draws, count)) {
            result = 5;
            break;
        }
        int64_t acked = counter();
        if (build >= warmupEnd) {
            if (captured < MAX_SAMPLES) {
                samples[captured++] = (Sample){seq, sent - build, acked - sent, build - ready};
            } else {
                ++dropped;
            }
        }
    }
    save_samples(frequency, captured, dropped);
    return result;
}

void entry(void)
{
    uint8_t token[16];
    int hz;
    enum Scene scene;
    if (!read_options(GetCommandLineA(), token, &hz, &scene)) {
        message("Usage: guest_gpu.exe <32 hex characters> [throughput|30hz|60hz] [clear|triangle|cube]\r\n");
        ExitProcess(2);
    }
    uint64_t wsa[64];
    if (WSAStartup(0x0202, wsa) != 0) ExitProcess(3);
    message("Waiting for Android GPU lab at 10.0.2.2:41987\r\n");
    uintptr_t fd = open_lab();
    uint32_t timeout = 4000;
    int enabled = 1;
    if (fd == UINTPTR_MAX ||
        setsockopt(fd, 0xffff, 0x1006, &timeout, sizeof(timeout)) != 0 ||
        setsockopt(fd, 0xffff, 0x1005, &timeout, sizeof(timeout)) != 0 ||
        setsockopt(fd, 6, 1, &enabled, sizeof(enabled)) != 0 ||
        !send_all(fd, token, sizeof(token))) {
        message("Could not connect to Android GPU lab at 10.0.2.2:41987\r\n");
        ExitProcess(4);
    }

    if (hz >= 0) {
        int result = benchmark(fd, hz, scene);
        closesocket(fd);
        WSACleanup();
        if (result == 5) message("# Guest frame was not acknowledged.\r\n");
        ExitProcess(result);
    }

    Draw draws[12];
    float c = 1, s = 0, cx = 1, sx = 0;
    for (unsigned frame = 0; frame < 1200; ++frame) {
        unsigned phase = frame % 600;
        unsigned count = 0;
        if (phase >= 60 && phase < 240) {
            triangle(draws, c, s, frame);
            count = 1;
        } else if (phase >= 240) {
            count = cube(draws, c, s, cx, sx, frame);
        }
        uint32_t clear = phase < 30 ? 0xff663322u : 0xff242017u;
        if (!exchange(fd, frame + 1, clear, draws, count)) {
            message("Guest frame was not acknowledged. Check the Android GPU lab.\r\n");
            ExitProcess(5);
        }
        rotate(&c, &s, 0.9995500f, 0.0299955f);
        rotate(&cx, &sx, 0.9998555f, 0.0169992f);
        Sleep(16);
    }
    closesocket(fd);
    WSACleanup();
    message("1200 guest frames acknowledged by the Vulkan presentation path.\r\n");
    ExitProcess(0);
}
