/* SPDX-License-Identifier: GPL-2.0-only */
/* Detect syscall availability in the current Android execution domain. */
#define _GNU_SOURCE
#include <errno.h>
#include <linux/aio_abi.h>
#include <linux/io_uring.h>
#include <stdio.h>
#include <string.h>
#include <sys/syscall.h>
#include <unistd.h>

int main(void)
{
    struct io_uring_params params = {0};
    aio_context_t ctx = 0;
    long rc;

    rc = syscall(SYS_io_uring_setup, 2u, &params);
    if (rc < 0) {
        printf("io_uring_setup: errno=%d (%s)\n", errno, strerror(errno));
    } else {
        printf("io_uring_setup: available\n");
        close(rc);
    }

    rc = syscall(SYS_io_setup, 2u, &ctx);
    if (rc < 0) {
        printf("io_setup: errno=%d (%s)\n", errno, strerror(errno));
    } else {
        printf("io_setup: available\n");
        syscall(SYS_io_destroy, ctx);
    }
    return 0;
}
