/* SPDX-License-Identifier: GPL-2.0-only
 * Diskless virt -kernel payload. Exercise RAM across a 4 KiB boundary,
 * register-indexed loads, LDXR/STXR, NEON, then PL011 and PSCI SYSTEM_OFF.
 */
.text
.global _start
_start:
    adr x17,vectors
    msr vbar_el1,x17
    mov x16, #0x300000
    msr cpacr_el1,x16
    isb
    mov x0, #0x41000000
    mov x1, #4088
    mov x2, #0x1357
    mov x3, #0x2468
    str x2, [x0,x1]
    str x3, [x0,#4096]
    mov x4, #0x100000
1:  ldr x5, [x0,x1]
    cmp x5, x2
    b.ne fail
    add x1,x1,#8
    ldr x6, [x0,x1]
    cmp x6,x3
    b.ne fail
    sub x1,x1,#8
    subs x4,x4,#1
    b.ne 1b
    add x7,x0,x1
    movi v0.16b,#0
faulting_load:
    ldr q0,[x7]
    b fail
resume:
    sub x7,x7,#8
    sub x1,x1,#8
    stp x2,x3,[x7]
    ldr q0,[x7]
    addp d1,v0.2d
    fmov x8,d1
    add x9,x2,x3
    cmp x8,x9
    b.ne fail
2:  ldxr x10,[x7]
    add x10,x10,#1
    stxr w11,x10,[x7]
    cbnz w11,2b
    ldr x12,[x0,x1]
    sub x12,x12,#1
    cmp x12,x2
    b.ne fail
    adr x13,ok
    b print
fail:
    adr x13,bad
print:
    mov x14,#0x09000000
3:  ldrb w15,[x13],#1
    cbz w15,done
    str w15,[x14]
    b 3b
done:
    mov w0,#0x84000000
    add w0,w0,#8
    hvc #0
4:  wfi
    b 4b
ok: .asciz "AURORA:PASS\n"
bad: .asciz "AURORA:FAIL\n"
.balign 2048
vectors:
    b fail
.balign 512
    mrs x16,esr_el1
    mov w17,#0x96000000
    add w17,w17,#0x21
    cmp x16,x17
    b.ne fail
    mrs x16,far_el1
    cmp x16,x7
    b.ne fail
    mrs x16,elr_el1
    adr x17,faulting_load
    cmp x16,x17
    b.ne fail
    umov x16,v0.d[0]
    cbnz x16,fail
    umov x16,v0.d[1]
    cbnz x16,fail
    adr x17,resume
    msr elr_el1,x17
    eret
