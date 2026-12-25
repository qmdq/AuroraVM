/* SPDX-License-Identifier: GPL-2.0-only */
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>

#include "dispatch.h"
#include "machine.h"

extern uint64_t aurora_regmap_fixture(uint64_t seed, uint64_t iterations);
extern const unsigned char aurora_regmap_fixture_end[];
extern const unsigned char aurora_regmap_trap[], aurora_regmap_trap_end[];

/* The standalone fixture has no QEMU interrupt controller. */
int henge_gic_instr_active(void) { return 0; }
int henge_shadow_bb(HvCpu *cpu) { (void)cpu; abort(); }

enum { CODE = 0x10000, STACK = 0x20000, PAGE_BYTES = 4096, STOP = CODE + PAGE_BYTES,
       TRAP = CODE + 0x400, VBAR = CODE + 0x800, VECTOR = VBAR + 0x200 };

int main(void) {
    HvMachine *machine = calloc(1, sizeof(*machine));
    HvCpu *cpu = calloc(1, sizeof(*cpu));
    unsigned char *ram = mmap(NULL, 2 * PAGE_BYTES, PROT_READ | PROT_WRITE,
                              MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    size_t size = (uintptr_t)aurora_regmap_fixture_end - (uintptr_t)aurora_regmap_fixture;
    if (!machine || !cpu || ram == MAP_FAILED || !size || size > PAGE_BYTES) return 2;
    memcpy(ram, (const void *)(uintptr_t)aurora_regmap_fixture, size);
    memcpy(ram + (TRAP - CODE), aurora_regmap_trap,
           (uintptr_t)aurora_regmap_trap_end - (uintptr_t)aurora_regmap_trap);
    setenv("HV_JIT_SPLIT", "1", 1);
    if (hv_machine_init(machine, 16 * 1024 * 1024) || !machine->jit.rw_diff ||
        hv_machine_add_ram(machine, CODE, PAGE_BYTES, ram, 0) ||
        hv_machine_add_ram(machine, STACK, PAGE_BYTES, ram + PAGE_BYTES, 0)) return 3;
    hv_cpu_reset_index(cpu, machine, 0);
    machine->stop_pc = STOP;
    machine->stats_interval = 3600;

    uint64_t sum = 0;
    for (unsigned i = 1; i <= 256; i++) {
        uint64_t seed = UINT64_C(0x9e3779b97f4a7c15) * i;
        uint64_t expected = aurora_regmap_fixture(seed, i);
        cpu->pc = CODE;
        cpu->sp = STACK + PAGE_BYTES;
        cpu->x[0] = seed;
        cpu->x[1] = i;
        cpu->x[18] = seed ^ UINT64_C(0x88181818abcdef41);
        cpu->x[28] = ~seed;
        cpu->x[30] = STOP;
        int exit = hv_run(cpu);
        if (exit != HV_EXIT_HALT || cpu->x[0] != expected || cpu->sp != STACK + PAGE_BYTES ||
            cpu->x[18] != (seed ^ UINT64_C(0x88181818abcdef41)) || cpu->x[28] != ~seed) {
            fprintf(stderr, "regmap: case %u exit=%d pc=%" PRIx64 " expected=%" PRIx64 " actual=%" PRIx64 "\n",
                    i, exit, cpu->pc, expected, cpu->x[0]);
            return 4;
        }
        sum += expected;
    }

    const HvStats *s = &machine->stats;
    if (machine->register_residency && (!s->regmap_regions ||
        s->regmap_fills + s->regmap_writes >= s->regmap_old_fills + s->regmap_old_writes)) return 5;
    uint64_t helpers = 0;
    for (unsigned i = 0; i < sizeof(s->helper) / sizeof(s->helper[0]); i++) helpers += s->helper[i];
    printf("regmap=%d cases=256 checksum=%016" PRIx64 " translated=%" PRIu64
           " inline=%" PRIu64 " regions=%" PRIu64 " region_guest=%" PRIu64
           " fills=%" PRIu64 " writes=%" PRIu64 " baseline_fills=%" PRIu64 " baseline_writes=%" PRIu64
           " dispatch_entries=%" PRIu64 " full_helpers=%" PRIu64 "\n",
           machine->register_residency, sum, s->translated_insns, s->words_inline,
           s->regmap_regions, s->regmap_insns, s->regmap_fills, s->regmap_writes,
           s->regmap_old_fills, s->regmap_old_writes, s->blocks, helpers);

    uint64_t before_trap = s->regmap_regions;
    machine->stop_pc = VECTOR;
    cpu->pc = TRAP;
    cpu->el = 1;
    cpu->spsel = 1;
    cpu->vbar_el1 = VBAR;
    cpu->x[18] = UINT64_C(0xffffffff00005678);
    int trap_exit = hv_run(cpu);
    if (trap_exit != HV_EXIT_HALT || cpu->pc != VECTOR || cpu->elr_el1 != TRAP + 12 ||
        cpu->esr_el1 != UINT64_C(0xf2000321) || cpu->x[18] != UINT64_C(0x43215681) ||
        (machine->register_residency && s->regmap_regions <= before_trap)) {
        fprintf(stderr, "regmap: BRK exit=%d pc=%" PRIx64 " elr=%" PRIx64 " esr=%" PRIx64
                " x18=%" PRIx64 "\n", trap_exit, cpu->pc, cpu->elr_el1, cpu->esr_el1, cpu->x[18]);
        return 6;
    }
    printf("regmap=%d precise_brk=pass elr=%" PRIx64 " esr=%" PRIx64 " x18=%" PRIx64 "\n",
           machine->register_residency, cpu->elr_el1, cpu->esr_el1, cpu->x[18]);
    return 0;
}
