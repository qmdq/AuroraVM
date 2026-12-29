"""Exercise the actual Neptune scanout helpers with fake DMA-BUF and display calls."""
from pathlib import Path
import subprocess
import tempfile

patch = Path(__file__).resolve().parents[2] / "build-tools/aurorajit/experimental-rutabaga-neptune-scanout.patch"
added = "\n".join(line[1:] for line in patch.read_text().splitlines() if line.startswith("+"))
helpers = added[added.index("static bool rutabaga_sync_read"):added.index("static void\nrutabaga_cmd_set_scanout_blob")]
source = """
#include <assert.h>
#include <stddef.h>
#include <errno.h>
#include <linux/dma-buf.h>
#include <poll.h>
#include <stdint.h>
#include <stdbool.h>
#include <sys/ioctl.h>

typedef int pixman_image_t;
typedef struct { int image; } DisplaySurface;
struct virtio_gpu_scanout { DisplaySurface *ds; int width, height; };
struct virtio_gpu_simple_resource { int dmabuf_fd; };
static int events, calls, fail_at, copies, updates, released, freed, pixel;
static DisplaySurface frame;
static int fake_poll(struct pollfd *p, int n, int ms) {
    assert(n == 1 && ms == 33 && p->events == POLLIN);
    p->revents = events;
    return events != 0;
}
static int fake_ioctl(int fd, unsigned long op, struct dma_buf_sync *s) {
    assert(op == DMA_BUF_IOCTL_SYNC);
    assert(s->flags == (DMA_BUF_SYNC_READ | (calls ? DMA_BUF_SYNC_END : DMA_BUF_SYNC_START)));
    errno = EIO;
    return ++calls == fail_at ? -1 : 0;
}
#define poll fake_poll
#define ioctl fake_ioctl
#define qemu_console_surface(...) NULL
#define surface_width(...) 0
#define surface_height(...) 0
#define pixman_image_create_bits(...) (&pixel)
#define pixman_image_unref(p) (++released)
#define qemu_create_displaysurface(...) (&frame)
#define pixman_image_composite32(...) (++copies)
#define qemu_free_displaysurface(...) (++freed)
#define qemu_console_set_surface(...) ((void)0)
#define qemu_console_update_full(...) (++updates)
""" + helpers + """
int main(void) {
    struct virtio_gpu_scanout scan = {0};
    struct virtio_gpu_simple_resource res = {0};
    assert(rutabaga_copy_scanout_blob(&scan, &res));
    events = POLLERR | POLLIN;
    assert(!rutabaga_copy_scanout_blob(&scan, &res));
    assert(!calls && !copies && !updates);
    events = POLLIN;
    fail_at = 1;
    assert(!rutabaga_copy_scanout_blob(&scan, &res));
    assert(calls == 1 && released == 1 && !copies);
    calls = 0;
    fail_at = 2;
    assert(!rutabaga_copy_scanout_blob(&scan, &res));
    assert(calls == 2 && released == 2 && freed == 1 && !updates && !scan.ds);
    calls = fail_at = 0;
    assert(rutabaga_copy_scanout_blob(&scan, &res));
    assert(calls == 2 && released == 3 && copies == 2 && updates == 1 && scan.ds == &frame);
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "scanout"
    subprocess.run(["cc", "-Wall", "-Werror", "-x", "c", "-", "-o", exe], input=source, text=True, check=True)
    subprocess.run([exe], check=True)

