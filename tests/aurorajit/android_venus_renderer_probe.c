#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include <virgl/virglrenderer.h>

int main(int argc, char **argv)
{
    enum { VENUS_CAPSET = 4, NEPTUNE_CAPSET = 7, CONTEXT_ID = 1 };
    if (argc > 2 || (argc == 2 && strcmp(argv[1], "--neptune"))) {
        fprintf(stderr, "usage: %s [--neptune]\n", argv[0]);
        return 2;
    }
    int neptune = argc == 2;
    uint32_t capset = neptune ? NEPTUNE_CAPSET : VENUS_CAPSET;
    const char *label = neptune ? "neptune" : "venus";
    const char *name = neptune ? "AuroraVM Neptune probe" : "AuroraVM Venus probe";
    int cookie = 0;
    struct virgl_renderer_callbacks callbacks = { .version = 1 };
    int flags = VIRGL_RENDERER_NO_VIRGL | VIRGL_RENDERER_USE_EXTERNAL_BLOB |
                VIRGL_RENDERER_RENDER_SERVER;
    flags |= neptune ? VIRGL_RENDERER_NEPTUNE : VIRGL_RENDERER_VENUS;
    int ret = virgl_renderer_init(&cookie, flags, &callbacks);
    printf("virgl_renderer_init=%d\n", ret);
    if (ret) return 1;

    uint32_t version = 0, size = 0;
    virgl_renderer_get_cap_set(capset, &version, &size);
    printf("%s capset=%u version=%u bytes=%u\n", label, capset, version, size);
    if (size)
        ret = virgl_renderer_context_create_with_flags(CONTEXT_ID, capset, (uint32_t)strlen(name), name);
    printf("%s context=%d\n", label, size ? ret : -1);
    if (size && !ret) virgl_renderer_context_destroy(CONTEXT_ID);
    virgl_renderer_cleanup(&cookie);
    return !size || ret;
}
