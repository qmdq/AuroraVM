/* SPDX-License-Identifier: GPL-2.0-only */
.text
.p2align 2
.global aurora_compute, aurora_compute_end
.type aurora_compute,%function
aurora_compute:
    mov x2, x0
1:  eor x2, x2, x2, lsl #13
    eor x2, x2, x2, lsr #7
    eor x2, x2, x2, lsl #17
    subs x1, x1, #1
    b.ne 1b
    mov x0, x2
    ret
aurora_compute_end:
.size aurora_compute, .-aurora_compute

.p2align 2
.global aurora_memory, aurora_memory_end
.type aurora_memory,%function
aurora_memory:
1:  ldr x2, [x0, x2, lsl #3]
    subs x1, x1, #1
    b.ne 1b
    mov x0, x2
    ret
aurora_memory_end:
.size aurora_memory, .-aurora_memory

.p2align 2
.global aurora_straight, aurora_straight_end
.type aurora_straight,%function
aurora_straight:
    eor x0,x0,x0,lsl #13
    eor x0,x0,x0,lsr #7
    eor x0,x0,x0,lsl #17
    ret
aurora_straight_end:
.size aurora_straight, .-aurora_straight

.p2align 2
.global aurora_load, aurora_load_end
.type aurora_load,%function
aurora_load:
    ldr x0, [x0, x2]
    ret
aurora_load_end:
.size aurora_load, .-aurora_load

.p2align 2
.global aurora_pageend, aurora_pageend_end
.type aurora_pageend,%function
aurora_pageend:
    mov x3, #0
1:  ldr x2, [x0]
    add x3, x3, x2
    subs x1, x1, #1
    b.ne 1b
    mov x0,x3
    ret
aurora_pageend_end:
.size aurora_pageend, .-aurora_pageend

.p2align 2
.global aurora_narrow, aurora_narrow_end
.type aurora_narrow,%function
aurora_narrow:
    mov x3, #0
1:  ldr w2, [x0]
    add x3, x3, x2
    subs x1, x1, #1
    b.ne 1b
    mov x0, x3
    ret
aurora_narrow_end:
.size aurora_narrow, .-aurora_narrow

.p2align 2
.global aurora_pairload, aurora_pairload_end
.type aurora_pairload,%function
aurora_pairload:
    ldp x2,x3,[x0]
    eor x0,x2,x3
    ret
aurora_pairload_end:
.size aurora_pairload, .-aurora_pairload

.p2align 2
.global aurora_vec_load, aurora_vec_load_end
.type aurora_vec_load,%function
aurora_vec_load:
    ldr q0,[x0]
    umov x0,v0.d[0]
    umov x1,v0.d[1]
    eor x0,x0,x1
    ret
aurora_vec_load_end:
.size aurora_vec_load, .-aurora_vec_load

.p2align 2
.global aurora_counter, aurora_counter_end
.type aurora_counter,%function
aurora_counter:
    isb
    mrs x0, cntvct_el0
    ret
aurora_counter_end:
.size aurora_counter, .-aurora_counter

.p2align 2
.global aurora_tpidr, aurora_tpidr_end
.type aurora_tpidr,%function
aurora_tpidr:
    mrs x3, tpidr_el0
1:  add x3, x3, #1
    subs x1, x1, #1
    b.ne 1b
    msr tpidr_el0, x3
    mrs x0, tpidr_el0
    ret
aurora_tpidr_end:
.size aurora_tpidr, .-aurora_tpidr
.text
.global bench_xjump
bench_xjump:
    stp x28, x30, [sp, #-16]!
    mov x28, x0
    adr x4, 2f
    str x4, [x3, #8]
1:  mov x7, x1
    br x5
2:  sub x2, x2, #1
    cbnz x2, 1b
    ldp x28, x30, [sp], #16
    ret
.section .note.GNU-stack,"",%progbits
