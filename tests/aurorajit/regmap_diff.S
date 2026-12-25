/* SPDX-License-Identifier: GPL-2.0-only */
.text
.p2align 2
.global aurora_regmap_fixture, aurora_regmap_fixture_end
.type aurora_regmap_fixture, %function
aurora_regmap_fixture:
    stp x18, x28, [sp, #-16]!
    mov x18, x0
    mov x28, x0
    mov x6, x0
    mov x7, x0
    mov x15, x0
    mov x4, #0
1:
    add x18, x18, #7
    movk x18, #0x5678, lsl #16
    adds w28, w18, #11
    csel x3, x18, x28, mi
    add w6, w6, #3
    movk w6, #0x1234, lsl #16
    add x7, x6, #9
    movk x7, #0x89ab, lsl #32
    subs x15, x7, #17
    csel x4, x15, x4, ne
    eor x0, x0, x3
    add x0, x0, x4
    subs x1, x1, #1
    b.ne 1b
    csinc x0, x0, xzr, eq
    ldp x18, x28, [sp], #16
    ret
aurora_regmap_fixture_end:
.size aurora_regmap_fixture, . - aurora_regmap_fixture

.p2align 2
.global aurora_regmap_trap, aurora_regmap_trap_end
aurora_regmap_trap:
    add w18, w18, #1
    movk w18, #0x4321, lsl #16
    add x18, x18, #8
    brk #0x321
aurora_regmap_trap_end:
.section .note.GNU-stack,"",%progbits
