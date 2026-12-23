/* SPDX-License-Identifier: GPL-2.0-only */
/* Force a second producer to publish exactly after the consumer releases
 * req_mu. Only this test executable has linker interposition, never timings. */
#include "machine.h"
#include "mmu.h"
#include <inttypes.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>

int henge_gic_instr_active(void) { return 0; }
int henge_shadow_bb(HvCpu *vcpu) { (void)vcpu; abort(); }

static HvMachine machine;
static HvCpu cpu;
static int armed, count;
static uint64_t drops[2], second;
extern int __real_pthread_mutex_unlock(pthread_mutex_t *);
extern void __real_hv_ijc_drop_code_page(HvCpu *, uint64_t);

int __wrap_pthread_mutex_unlock(pthread_mutex_t *mu) {
    int result = __real_pthread_mutex_unlock(mu);
    if (armed && mu == &cpu.pc_state->req_mu) {
        armed = 0;
        second = hv_cpu_post_ijc_page(&cpu, 0x81000);
    }
    return result;
}

void __wrap_hv_ijc_drop_code_page(HvCpu *target, uint64_t page) {
    if (count < 2) drops[count] = page;
    count++;
    __real_hv_ijc_drop_code_page(target, page);
}

int main(void) {
    setenv("HV_JIT_SPLIT", "1", 1);
    if (hv_machine_init(&machine, 16*1024*1024) || !machine.jit.rw_diff) return 2;
    hv_cpu_reset_index(&cpu, &machine, 0);
    uint64_t first = hv_cpu_post_ijc_page(&cpu, 0x41000);
    armed = 1;
    hv_cpu_process_requests(&cpu);
    uint64_t ack = __atomic_load_n(&cpu.pc_state->ack_seq, __ATOMIC_ACQUIRE);
    hv_cpu_process_requests(&cpu);
    if (second != first+1 || ack != first || count != 2 ||
        __atomic_load_n(&cpu.pc_state->ack_seq, __ATOMIC_ACQUIRE) != second) return 3;
    printf("IJC pages %#"PRIx64" %#"PRIx64" ack %"PRIu64" %"PRIu64"\n",
           drops[0], drops[1], ack, second);
    return drops[0] == 0x41000 && drops[1] == 0x81000 ? 0 : 1;
}
