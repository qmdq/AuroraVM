/* SPDX-License-Identifier: GPL-2.0-only
 * Standalone AArch64 Linux initramfs PID 1, no disk, users or network.
 * Check the PID before requesting power-off inside the test VM.
 */
.text
.global _start
_start:
    mov x8, #172
    svc #0
    cmp x0, #1
    b.ne exit
    mov x0, #1
    adr x1, message
    mov x2, #length
    mov x8, #64
    svc #0
    /* Keep the vCPU busy past the 1 s stats interval so the engine emits
       its counter block before the test powers off. */
    ldr x4, =1000000000
1:  subs x4, x4, #1
    b.ne 1b
    ldr w0, =0xfee1dead
    ldr w1, =0x28121969
    ldr w2, =0x4321fedc
    mov x3, #0
    mov x8, #142
    svc #0
exit:
    mov x0, #1
    mov x8, #93
    svc #0
message:
    .ascii "AURORA_LINUX_ARM64_PID1_READY\n"
.set length, . - message
