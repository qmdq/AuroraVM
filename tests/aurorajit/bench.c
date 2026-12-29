/* SPDX-License-Identifier: GPL-2.0-only */
#include "machine.h"
#include "dispatch.h"
#include "classify.h"
#include "mmu.h"
#include "sysreg.h"
#include "translate.h"
#include <dlfcn.h>
#include <inttypes.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/time.h>
#include <time.h>
#include <ucontext.h>

extern uint64_t aurora_compute(uint64_t, uint64_t, uint64_t);
extern uint64_t aurora_memory(uint64_t, uint64_t, uint64_t);
extern uint64_t aurora_straight(uint64_t, uint64_t, uint64_t);
extern uint64_t aurora_load(uint64_t, uint64_t, uint64_t);
extern uint64_t aurora_pageend(uint64_t, uint64_t, uint64_t);
extern uint64_t aurora_narrow(uint64_t, uint64_t, uint64_t);
extern const unsigned char aurora_narrow_end[];
extern uint64_t aurora_pairload(uint64_t, uint64_t, uint64_t);
extern uint64_t aurora_vec_load(uint64_t, uint64_t, uint64_t);
extern uint64_t aurora_counter(uint64_t, uint64_t, uint64_t);
extern const unsigned char aurora_counter_end[];
extern uint64_t aurora_tpidr(uint64_t, uint64_t, uint64_t);
extern const unsigned char aurora_tpidr_end[];
extern const unsigned char aurora_compute_end[], aurora_memory_end[], aurora_straight_end[], aurora_load_end[], aurora_pageend_end[], aurora_pairload_end[], aurora_vec_load_end[];

/* Standalone harness only: QEMU's optional shadow-GIC instrumentation is absent.
 * Not a substitute for GIC or an implementation used by the VM. */
int henge_gic_instr_active(void) { return 0; }
int henge_shadow_bb(HvCpu *cpu) { (void)cpu; abort(); }

enum { CODE = 0x10000, DATA = 0x20000, STOP = 0x11000, DATA_BYTES = 0x10000, SAMPLES = 32768 };
typedef uint64_t (*Fixture)(uint64_t, uint64_t, uint64_t);
static uintptr_t samples[SAMPLES];
enum { DEPTH = 12 };
static uintptr_t callers[SAMPLES][DEPTH];
static uintptr_t stack_lo, stack_hi, jit_lo, jit_hi;
static volatile sig_atomic_t nsamples;
static unsigned char altstack[65536] __attribute__((aligned(16)));
static void sample_pc(int sig, siginfo_t *info, void *context) {
    (void)sig; (void)info;
    sig_atomic_t i = nsamples;
    if (i < SAMPLES) {
        mcontext_t *mc = &((ucontext_t *)context)->uc_mcontext;
        samples[i] = mc->pc;
        /* Host frame records only. In a translated block both SP and x29
           can be guest values. Never walk that stack or symbolize in-handler. */
        if ((mc->pc < jit_lo || mc->pc >= jit_hi) &&
            mc->sp >= stack_lo && mc->sp < stack_hi) {
            uintptr_t fp = mc->regs[29], bottom = mc->sp;
            for (int j=0; j<DEPTH && fp>=bottom && fp<=stack_hi-16 && !(fp&15); j++) {
                const uintptr_t *frame=(const uintptr_t *)fp;
                callers[i][j]=frame[1];
                bottom=fp+16;
                fp=frame[0];
            }
        }
        nsamples = i + 1;
    }
}
static int sampler(int enable) {
    if (enable) {
        pthread_attr_t attr;
        void *base;
        size_t size;
        if (pthread_getattr_np(pthread_self(), &attr) ||
            pthread_attr_getstack(&attr, &base, &size)) return -1;
        pthread_attr_destroy(&attr);
        stack_lo=(uintptr_t)base;
        stack_hi=stack_lo+size;
        stack_t ss = {.ss_sp=altstack,.ss_size=sizeof altstack};
        struct sigaction sa = {.sa_sigaction=sample_pc,.sa_flags=SA_SIGINFO|SA_ONSTACK|SA_RESTART};
        sigemptyset(&sa.sa_mask);
        if (sigaltstack(&ss,NULL) || sigaction(SIGPROF,&sa,NULL)) return -1;
    }
    struct itimerval it = {0};
    if (enable) it.it_value.tv_usec = it.it_interval.tv_usec = 1000;
    return setitimer(ITIMER_PROF,&it,NULL);
}
static uint64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC,&ts);
    return (uint64_t)ts.tv_sec*1000000000+ts.tv_nsec;
}
static uint64_t reference(uint64_t x, uint64_t n) {
    while(n--) { x ^= x<<13; x ^= x>>7; x ^= x<<17; }
    return x;
}

static int run_load(HvCpu *cpu, uint64_t addr, uint64_t *result) {
    cpu->pc=CODE; cpu->x[30]=STOP; cpu->x[0]=addr; cpu->x[2]=0;
    int rc=hv_run(cpu);
    *result=cpu->x[0];
    return rc==HV_EXIT_HALT && cpu->pc==STOP;
}

/* Real stage-1 4KiB tables, non-identity mapping, TLBI and PAN fault. */
static int validate_mmu(HvMachine *m, HvCpu *cpu, uint64_t *data) {
    enum { PT=0x30000, VA=0x50000, VBAR=0x40000 };
    uint64_t *pt=mmap(NULL,12288,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
    if(pt==MAP_FAILED || hv_machine_add_ram(m,PT,12288,pt,0)) return 20;
    pt[0]=(PT+4096)|3; pt[512]=(PT+8192)|3;
    uint64_t *l3=pt+1024;
    l3[CODE/4096]=CODE|0x403|(2u<<6); /* EL1 RO executable */
    uint64_t attr=0x403|(1u<<6)|(UINT64_C(3)<<53); /* EL0 RW, no execute */
    l3[VA/4096]=DATA|attr;
    cpu->ttbr0_el1=PT;cpu->tcr_el1=25;cpu->mair_el1=0xff;cpu->sctlr_el1|=1;
    cpu->vbar_el1=VBAR;m->stop_pc2=VBAR+0x200;hv_tlb_flush(cpu);
    uint64_t x;
#ifdef HV_DISPATCH_LOOKUP_STATS
    int saved_stats = m->stats_interval;
    m->stats_interval = 3600;
    uint64_t cold_misses = cpu->pc_state->tb_lookup_misses;
#endif
    if(!run_load(cpu,VA+8,&x)||x!=data[1]) return 21;
#ifdef HV_DISPATCH_LOOKUP_STATS
    uint64_t warm_hits = cpu->pc_state->tb_lookup_hits;
    if (!run_load(cpu, VA + 8, &x) || x != data[1] ||
        cpu->pc_state->tb_lookup_hits - warm_hits != (unsigned)m->tb_lookup_stats ||
        cpu->pc_state->tb_lookup_misses - cold_misses != (unsigned)m->tb_lookup_stats) {
        fprintf(stderr, "dispatcher TB lookup cold/warm accounting failed\n");
        return 34;
    }
    m->stats_interval = saved_stats;
#endif
    /* Map the same VA to a different physical page. Use real TLBI helper. */
    l3[VA/4096]=(DATA+4096)|attr;hv_tlb_flush_va(cpu,VA);
    if(!run_load(cpu,VA+8,&x)||x!=data[513]) return 22;
    cpu->pstate_extra|=HV_PSTATE_PAN;hv_tlb_flush(cpu);
    if(run_load(cpu,VA+8,&x) || cpu->pc!=VBAR+0x200 || cpu->far_el1!=VA+8 ||
        cpu->elr_el1!=CODE || (cpu->esr_el1>>26)!=0x25 || (cpu->esr_el1&63)!=0xf || x!=VA+8) {
        fprintf(stderr,"unexpected PAN fault: pc=%"PRIx64" esr=%"PRIx64" far=%"PRIx64" x0=%"PRIx64"\n",cpu->pc,cpu->esr_el1,cpu->far_el1,x);return 23;
    }
    cpu->pstate_extra&=~HV_PSTATE_PAN;l3[VA/4096]=0;hv_tlb_flush_va(cpu,VA);
    if(run_load(cpu,VA+8,&x) || cpu->pc!=VBAR+0x200 || cpu->far_el1!=VA+8 || (cpu->esr_el1&63)!=7 || x!=VA+8) return 24;
    /* Return to the original MMU-off configuration; rewrite translated code
       through the machine's mediated physical write API, not a raw host store. */
    cpu->sctlr_el1&=~UINT64_C(1);cpu->pstate_extra&=~HV_PSTATE_PAN;hv_tlb_flush(cpu);
    const uint32_t mov42=0xd2800540; /* mov x0,#42 */
    if(hv_phys_write(m,CODE,&mov42,4) || !run_load(cpu,DATA+8,&x) || x!=42) return 25;
    /* A cross-page exit chained to a block in another page, after which that
       page is rewritten: the stale chain must be undone, or the exit jumps
       straight into the old translation and runs code the guest replaced. */
    enum { CODE2 = CODE + 0x4000 };
    unsigned char *code2=mmap(NULL,4096,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
    if(code2==MAP_FAILED || hv_machine_add_ram(m,CODE2,4096,code2,0)) return 26;
    ((uint32_t *)code2)[0]=0xd2800020; /* mov x0,#1 */
    ((uint32_t *)code2)[1]=0xd65f03c0; /* ret */
    l3[CODE2/4096]=CODE2|0x403|(2u<<6);
    uint32_t jump=0x14000000u|((CODE2-CODE)>>2); /* b CODE2 */
    if(hv_phys_write(m,CODE,&jump,4)) return 27;
    uint64_t chained0=m->stats.chained;
    if(!run_load(cpu,0,&x) || x!=1) return 28;
    if(!run_load(cpu,0,&x) || x!=1) return 29;
    if(m->stats.chained==chained0) { fprintf(stderr,"chain test: the exit was never chained\n"); return 30; }
    const uint32_t mov_x0_2=0xd2800040; /* mov x0,#2 */
    if(hv_phys_write(m,CODE2,&mov_x0_2,4)) return 31;
    if(!run_load(cpu,0,&x)) return 32;
    if(x!=2) { fprintf(stderr,"chain test: stale chained exit ran x0=%"PRIu64" after its target page was rewritten\n",x); return 33; }
    puts("{\"mode\":\"validate\",\"correct\":true,\"split\":true,\"mmu\":\"4k nonidentity\",\"tlbi\":true,\"pan_fault\":true,\"translation_fault\":true,\"smc\":true,\"chained_smc\":true}");
    /* Keep page table mapping until machine teardown; process exit releases it. */
    return 0;
}

typedef struct ThreadArgs {
    pthread_barrier_t *barrier;HvCpu *cpu;Fixture fn;
    uint64_t native_arg,guest_arg,n,arg2,result;int guest,rc;
} ThreadArgs;
static void *thread_run(void *ptr) {
    ThreadArgs *a=ptr;
    pthread_barrier_wait(a->barrier);
    if(a->guest) {
        a->cpu->pc=CODE;a->cpu->x[0]=a->guest_arg;a->cpu->x[1]=a->n;a->cpu->x[2]=a->arg2;a->cpu->x[30]=STOP;
        a->rc=hv_run(a->cpu);a->result=a->cpu->x[0];
        if(a->rc!=HV_EXIT_HALT||a->cpu->pc!=STOP) a->rc=-1;
    } else a->result=a->fn(a->native_arg,a->n,a->arg2);
    return NULL;
}
static uint64_t thread_round(ThreadArgs *a,int count,int guest) {
    pthread_t threads[HV_MAX_CPUS];pthread_barrier_t barrier;
    if(pthread_barrier_init(&barrier,NULL,count+1)) exit(26);
    for(int i=0;i<count;i++) {a[i].barrier=&barrier;a[i].guest=guest;if(pthread_create(&threads[i],NULL,thread_run,&a[i])) exit(27);}
    uint64_t t=now_ns();pthread_barrier_wait(&barrier);
    for(int i=0;i<count;i++) if(pthread_join(threads[i],NULL)) exit(28);
    pthread_barrier_destroy(&barrier);return now_ns()-t;
}
static int validate_smp(HvMachine *m,HvCpu *first,Fixture fn,uint64_t *data,uint64_t n,int mem,int count) {
    ThreadArgs a[HV_MAX_CPUS]={0};uint64_t expected[HV_MAX_CPUS];
    for(int i=0;i<count;i++) {
        a[i].cpu=i?calloc(1,sizeof(HvCpu)):first;if(!a[i].cpu) return 29;
        if(i) hv_cpu_reset_index(a[i].cpu,m,i);
        a[i].fn=fn;a[i].n=n;a[i].arg2=mem?(123*i+17):0;
        a[i].native_arg=mem?(uintptr_t)data:UINT64_C(0x123456789abcdef)+i;
        a[i].guest_arg=mem?DATA:a[i].native_arg;
    }
    uint64_t nt=thread_round(a,count,0);
    for(int i=0;i<count;i++) expected[i]=a[i].result;
    uint64_t gt=thread_round(a,count,1);
    for(int i=0;i<count;i++) if(a[i].rc==-1||a[i].result!=expected[i]) return 30;
    printf("{\"mode\":\"%s\",\"iterations\":%"PRIu64",\"vcpus\":%d,\"native_ns\":%"PRIu64",\"guest_ns\":%"PRIu64",\"correct\":true,\"split\":true}\n",mem?"smp-memory":"smp-compute",n,count,nt,gt);
    /* The process owns the machine and all vCPUs until exit. */
    return 0;
}

/* One outstanding request at a time. Require both consumption of the kick
   (a real device tick) and acknowledgement of the TLB/branch-cache work. */
static uint64_t ticks;
static unsigned finished;
static uint64_t count_tick(HvMachine *m, HvCpu *cpu) {
    (void)m; (void)cpu;
    __atomic_add_fetch(&ticks,1,__ATOMIC_RELEASE);
    return 0;
}
static void *poster(void *arg) {
    HvCpu *cpu = arg;
    for (int i=0;i<2000;i++) {
        uint64_t seq=hv_cpu_post(cpu,i%2 ? HV_REQ_TLB_ALL : HV_REQ_IJC_RESET);
        while (__atomic_load_n(&cpu->pc_state->ack_seq,__ATOMIC_ACQUIRE)<seq) sched_yield();
        uint64_t old=__atomic_load_n(&ticks,__ATOMIC_ACQUIRE);
        hv_cpu_kick(cpu);
        while (__atomic_load_n(&ticks,__ATOMIC_ACQUIRE)==old) sched_yield();
    }
    __atomic_store_n(&finished,1,__ATOMIC_RELEASE);
    return NULL;
}
static int validate_kicks(HvMachine *m, HvCpu *cpu) {
    pthread_t p;
    m->tick=count_tick;
    if (pthread_create(&p,NULL,poster,cpu)) return 31;
    uint64_t deadline=now_ns()+15000000000ull, rounds=0;
    do {
        cpu->pc=CODE; cpu->x[30]=STOP; cpu->x[0]=++rounds; cpu->x[1]=512;
        if (hv_run(cpu)!=HV_EXIT_HALT || cpu->pc!=STOP ||
            cpu->x[0]!=reference(rounds,512) || now_ns()>deadline) return 32;
    } while (!__atomic_load_n(&finished,__ATOMIC_ACQUIRE));
    if (pthread_join(p,NULL) || ticks<2000) return 33;
    printf("{\"mode\":\"kicks\",\"correct\":true,\"split\":true,\"posted\":2000,\"ticks\":%"PRIu64",\"rounds\":%"PRIu64"}\n",ticks,rounds);
    return 0;
}
static int publish_test(uint64_t n) {
    HvJitRegion region;
    if (!n || hv_jit_region_open(&region, 65536)) return 41;
    uint32_t *code = region.base + 15;
    uint32_t ret = 0xd65f03c0;
    hv_jit_write(&region, code + 1, &ret, 4);
    hv_jit_finish(&region, code + 1, 1);
    for (unsigned words = 1; words <= 64; words *= 8) {
        uint64_t start = now_ns();
        for (uint64_t k = 0; k < n; k++) {
            uint32_t mov = 0x52800000u | ((k & 65535) << 5);
            hv_jit_write(&region, code, &mov, 4);
            hv_jit_finish(&region, code, words);
            if (((unsigned (*)(void))code)() != (k & 65535)) return 42;
        }
        printf("words=%u ns/op=%.2f\n", words, (double)(now_ns() - start) / n);
    }
    hv_jit_region_close(&region);
    return 0;
}

typedef struct {
    pthread_barrier_t phase;
    uint32_t *rx;
    uint64_t rounds;
    bool correct;
} PublishAcrossThreads;

static void *execute_published(void *opaque) {
    PublishAcrossThreads *test = opaque;
    for (uint64_t k = 0; k < test->rounds; k++) {
        pthread_barrier_wait(&test->phase);
        /* The executing thread needs its own context synchronization. */
        __asm__ volatile("isb" ::: "memory");
        if (((unsigned (*)(void))test->rx)() != (k & 65535)) test->correct = false;
        pthread_barrier_wait(&test->phase);
    }
    return NULL;
}

static int publish_thread_test(uint64_t n) {
    HvJitRegion region;
    if (!n || hv_jit_region_open(&region, 65536)) return 45;
    PublishAcrossThreads test = { .rx = region.base + 15, .rounds = n, .correct = true };
    uint32_t ret = 0xd65f03c0;
    hv_jit_write(&region, test.rx + 1, &ret, 4);
    hv_jit_finish(&region, test.rx + 1, 1);
    if (pthread_barrier_init(&test.phase, NULL, 2)) {
        hv_jit_region_close(&region);
        return 46;
    }
    pthread_t reader;
    if (pthread_create(&reader, NULL, execute_published, &test)) {
        pthread_barrier_destroy(&test.phase);
        hv_jit_region_close(&region);
        return 47;
    }
    for (uint64_t k = 0; k < n; k++) {
        uint32_t mov = 0x52800000u | ((k & 65535) << 5);
        hv_jit_write(&region, test.rx, &mov, 4);
        hv_jit_finish(&region, test.rx, 2);
        pthread_barrier_wait(&test.phase);
        pthread_barrier_wait(&test.phase);
    }
    if (pthread_join(reader, NULL)) return 48;
    pthread_barrier_destroy(&test.phase);
    hv_jit_region_close(&region);
    printf("{\"mode\":\"publish-threads\",\"rounds\":%" PRIu64 ",\"correct\":%s}\n",
           n, test.correct ? "true" : "false");
    return test.correct ? 0 : 49;
}

extern void bench_xjump(HvCpu *, uint64_t *, uint64_t, uint64_t *, uint64_t, uint64_t);
extern int hv_cpu_wait(HvCpu *, int64_t);

static int desktop_test(HvMachine *m, HvCpu *cpu, const char *mode, uint64_t n) {
    uint64_t start;
    if (!strcmp(mode, "walk")) {
        enum { PT = 0x400000 };
        uint64_t *pt = mmap(NULL, 131072, PROT_READ|PROT_WRITE,
                            MAP_PRIVATE|MAP_ANONYMOUS, -1, 0);
        if (pt == MAP_FAILED || hv_machine_add_ram(m, PT, 131072, pt, 0)) return 41;
        for (int i = 0; i < 3; i++) pt[512*i] = (PT + 4096*(i+1)) | 3;
        for (int i = 0; i < 512; i++) pt[1536+i] = DATA | 0x443;
        cpu->ttbr0_el1 = PT;
        cpu->tcr_el1 = 16;
        cpu->mair_el1 = 255;
        cpu->sctlr_el1 |= 1;
        HvWalk w;
        start = now_ns();
        for (uint64_t i = 0; i < n; i++) {
            hv_mmu_walk(cpu, (i & 511) << 12, HV_ACC_READ, 0, &w);
            if (w.fsc || w.pa != DATA || !w.r) return 42;
        }
        uint64_t elapsed = now_ns() - start;
        pt[512] = 0x800003;
        hv_mmu_walk(cpu, 0, HV_ACC_READ, 0, &w);
        if (!w.s1ptw || w.fsc != 0x16) return 43;
        printf("walk ns/op=%.3f\n", (double)elapsed/n);
        return 0;
    }
    if (!strcmp(mode, "wake")) {
        start = now_ns();
        for (uint64_t i = 0; i < n; i++) hv_cpu_wake(cpu);
        uint64_t elapsed = now_ns() - start;
        if (!hv_cpu_wait(cpu, 1000000) || hv_cpu_wait(cpu, 10000)) return 44;
        printf("wake ns/op=%.3f\n", (double)elapsed/n);
        return 0;
    }
    for (int f = 0; f <= 3; f += 3) {
        uint64_t site[] = { f, CODE };
        uint64_t tag = CODE ^ cpu->ijc_salt[f & 1];
        uint64_t *set = (uint64_t *)cpu->ijc_tab[f] + 2 * hv_ijc_index(tag);
        for (int way = 0; way < 2; way++) {
            set[0] = ~tag;
            set[2*way] = tag;
            start = now_ns();
            uint64_t thunk = cpu->xjump_thunk;
#ifdef HV_CPU_XJUMP_USER
            if (!f) thunk = cpu->xjump_user;
#endif
            bench_xjump(cpu, site, n, set + 2*way, 0, thunk);
            printf("ijc%d.%d ns/op=%.3f\n", f, way, (double)(now_ns()-start)/n);
        }
    }
    return 0;
}

int main(int argc, char **argv) {
    const char *mode = argc>1 ? argv[1] : "compute";
    uint64_t n = argc>2 ? strtoull(argv[2],NULL,10) : 1000000;
    if (!strcmp(mode, "publish")) return publish_test(n);
    if (!strcmp(mode, "publish-threads")) return publish_thread_test(n);
    int desktop = !strcmp(mode,"ijc") || !strcmp(mode,"walk") || !strcmp(mode,"wake");
    const char *scenario = mode;
    if (desktop) mode = "compute";
    int kicks=!strcmp(mode,"kicks");
    int counter=!strcmp(mode,"counter");
    int tpidr=!strcmp(mode,"tpidr");
    int chase=!strcmp(mode,"chase"); /* the memory fixture over a random permutation */
    if (kicks) mode="compute";
    int profile = argc>3 && !strcmp(argv[3],"profile");
    int stats = argc>3 && !strcmp(argv[3],"stats");
    int validate=!strcmp(mode,"validate"),smp=!strcmp(mode,"smp-memory")||!strcmp(mode,"smp-compute");
    int count=smp&&argc>3?atoi(argv[3]):2;
    int pair=!strcmp(mode,"pair-boundary"),vec=!strcmp(mode,"vec-boundary"),pageend=!strcmp(mode,"pageend"),narrow=!strcmp(mode,"narrow"),narrow_boundary=!strcmp(mode,"narrow-boundary");
    int mem = !strcmp(mode,"memory")||!strcmp(mode,"smp-memory"), straight = !strcmp(mode,"straight"), boundary = !strcmp(mode,"boundary")||validate||pair||vec||narrow_boundary;
    int memlike = mem || chase;
    if ((!memlike && !straight && !boundary && !smp && !pageend && !narrow && !counter && !tpidr && strcmp(mode,"compute")) || !n || n>1000000000 || (boundary && n>100000) || (smp&&(count<2||count>8||count>HV_MAX_CPUS))) return 2;
    Fixture fn = counter ? aurora_counter : tpidr ? aurora_tpidr : narrow||narrow_boundary ? aurora_narrow : memlike ? aurora_memory : straight ? aurora_straight : pair ? aurora_pairload : vec ? aurora_vec_load : boundary ? aurora_load : pageend ? aurora_pageend : aurora_compute;
    const unsigned char *end = counter ? aurora_counter_end : tpidr ? aurora_tpidr_end : narrow||narrow_boundary ? aurora_narrow_end : memlike ? aurora_memory_end : straight ? aurora_straight_end : pair ? aurora_pairload_end : vec ? aurora_vec_load_end : boundary ? aurora_load_end : pageend ? aurora_pageend_end : aurora_compute_end;
    size_t bytes = (uintptr_t)end-(uintptr_t)fn;
    /* HV_BENCH_DATA_KB sizes the data RAM: 64 KB by default, hundreds of MB
       to expose host TLB and huge-page effects on guest memory access. */
    size_t data_bytes = DATA_BYTES;
    const char *data_kb = getenv("HV_BENCH_DATA_KB");
    if (data_kb) data_bytes = (size_t)strtoull(data_kb, NULL, 10) << 10;
    HvMachine *m=calloc(1,sizeof *m);
    HvCpu *cpu=calloc(1,sizeof *cpu);
    unsigned char *code=mmap(NULL,4096,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
    uint64_t *data=mmap(NULL,data_bytes,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
    if (!m || !cpu || code==MAP_FAILED || data==MAP_FAILED || bytes>4096 || data_bytes < 8192 || data_bytes % 8) return 3;
    memcpy(code,(const void *)(uintptr_t)fn,bytes);
    const size_t nwords = data_bytes / 8;
    if (chase) {
        /* A random permutation: every load lands anywhere in the region. */
        for (size_t i = 0; i < nwords; i++) data[i] = i;
        uint64_t r = 0x9e3779b97f4a7c15ull;
        for (size_t i = nwords - 1; i > 0; i--) {
            r ^= r << 13; r ^= r >> 7; r ^= r << 17;
            size_t j = (size_t)(r % (i + 1));
            uint64_t t = data[i]; data[i] = data[j]; data[j] = t;
        }
    } else {
        for (size_t i = 0; i < nwords; i++) data[i] = (i + 1) % nwords;
    }
    /* Neither variant may allocate an RWX mapping. */
    setenv("HV_JIT_SPLIT","1",1);
    unsetenv("HV_FM_WIN"); /* never bypass the validated TLB even if inherited */
    size_t jit_mb = 16;
    const char *jit_size = getenv("HV_BENCH_JIT_MB");
    if (jit_size) {
        char *end;
        unsigned long parsed = strtoul(jit_size, &end, 10);
        if (!*jit_size || *end || parsed < 16 || parsed > 1024) return 2;
        jit_mb = parsed;
    }
    if (hv_machine_init(m, jit_mb * 1024 * 1024) || !m->jit.rw_diff ||
        hv_machine_add_ram(m,CODE,4096,code,0) || hv_machine_add_ram(m,DATA,data_bytes,data,0)) return 4;
    hv_cpu_reset_index(cpu,m,0);
    if (desktop) return desktop_test(m, cpu, scenario, n);
    if(vec) {
        /* Test unaligned vector data in Normal memory. MMU-off Device faults
           are tested separately by the full-system smoke.S exception handler. */
        enum { PT=0x30000 };
        uint64_t *pt=mmap(NULL,12288,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
        if(pt==MAP_FAILED || hv_machine_add_ram(m,PT,12288,pt,0)) return 34;
        pt[0]=(PT+4096)|3; pt[512]=(PT+8192)|3;
        pt[1024+CODE/4096]=CODE|0x483;
        for(int i=0;i<DATA_BYTES/4096;i++) pt[1024+DATA/4096+i]=(DATA+4096*i)|0x403;
        cpu->ttbr0_el1=PT;cpu->tcr_el1=25;cpu->mair_el1=0xff;cpu->sctlr_el1|=1;
        cpu->cpacr_el1=3u<<20;
        hv_tlb_flush(cpu);
    }
    m->stop_pc=STOP;
    m->stats_interval=stats?3600:0;
    if (counter) {
        m->stats_interval = 1;
        cpu->el = 1; /* the kernel's CNTVCT reads are EL1: exercise the inline path */
        /* QEMU starts the guest's counter near zero: the helper subtracts this
           epoch, and so must any inline read. Without it the test only proved
           monotonicity, and an un-epoched inline read passed while the guest's
           timer never fired (0023). */
        m->timer_epoch = hv_guest_ticks(m);
        uint64_t prev = 0, first = 0, last = 0;
        for (uint64_t i = 0; i < n; i++) {
            uint64_t before = hv_guest_ticks(m) - m->timer_epoch;
            cpu->pc = CODE; cpu->x[30] = STOP;
            int rc = hv_run(cpu);
            uint64_t after = hv_guest_ticks(m) - m->timer_epoch;
            uint64_t value = cpu->x[0];
            if (rc != HV_EXIT_HALT || cpu->pc != STOP) return 40;
            if (value < before || value > after) return 41;
            if (i && value < prev) return 42;
            if (!i) first = value;
            prev = last = value;
        }
        printf("{\"mode\":\"counter\",\"iterations\":%"PRIu64",\"first\":%"PRIu64",\"last\":%"PRIu64",\"mrs_helpers\":%"PRIu64",\"correct\":true,\"split\":true}\n",
               n, first, last, m->stats.helper[HV_OP_MRS]);
        return 0;
    }
    if (tpidr) {
        /* TPIDR_EL0 lives in the CPU struct: both directions are plain loads
           and stores from the translated code, never MRS/MSR helper exits. */
        m->stats_interval = 1;
        cpu->el = 1;
        uint64_t mrs0 = m->stats.helper[HV_OP_MRS], msr0 = m->stats.helper[HV_OP_MSR];
        cpu->tpidr_el0 = 100;
        cpu->pc = CODE; cpu->x[30] = STOP; cpu->x[1] = n;
        int rc = hv_run(cpu);
        uint64_t mrs = m->stats.helper[HV_OP_MRS] - mrs0, msr = m->stats.helper[HV_OP_MSR] - msr0;
        int ok = rc == HV_EXIT_HALT && cpu->pc == STOP && cpu->x[0] == 100 + n && !mrs && !msr;
        printf("{\"mode\":\"tpidr\",\"iterations\":%"PRIu64",\"value\":%"PRIu64",\"mrs_helpers\":%"PRIu64",\"msr_helpers\":%"PRIu64",\"correct\":%s,\"split\":true}\n",
               n, cpu->x[0], mrs, msr, ok ? "true" : "false");
        return ok ? 0 : 45;
    }
    if(kicks) return validate_kicks(m,cpu);
    if(validate) return validate_mmu(m,cpu,data);
    if(smp) return validate_smp(m,cpu,fn,data,n,mem,count);
    /* Give the final four bytes a nonzero value, distinct from the next page. */
    if(narrow) { uint32_t value=0x12345678; memcpy((unsigned char *)data+4092,&value,4); }
    uint64_t seed=UINT64_C(0x123456789abcdef), arg0=narrow?(uintptr_t)data+4092:pageend?(uintptr_t)data+4088:memlike?(uintptr_t)data:seed;
    uint64_t arg2=memlike?nwords-3:0;
    uint64_t total=0, result=0, expected=0;
    uint64_t repeats = straight||boundary?n:1;
    /* Native oracle and exact same instruction stream, not a C optimizer comparison. */
    uint64_t t0=now_ns();
    for (uint64_t i=0;i<repeats;i++) {
        size_t off=4096-16+(i%32)+4096*((i/32)%14);
        result=fn(boundary?(uintptr_t)data+off:straight?seed+i:arg0,narrow_boundary?1:n,arg2); total+=result;
    }
    uint64_t native_ns=now_ns()-t0;
    expected=total;
    if ((!memlike && !straight && !boundary && !pageend && !narrow && result!=reference(seed,n)) || (mem && !chase && result!=(arg2+n)%nwords) || (pageend&&result!=data[511]*n) || (narrow&&result!=UINT64_C(0x12345678)*n)) return 5;
    total=0;
    jit_lo=(uintptr_t)m->jit.base;
    jit_hi=jit_lo+m->jit.capacity*4;
    if (profile && sampler(1)) {perror("sampler");return 6;}
    t0=now_ns();
    for (uint64_t i=0;i<repeats;i++) {
        size_t off=4096-16+(i%32)+4096*((i/32)%14);
        cpu->pc=CODE; cpu->x[30]=STOP;
        cpu->x[0]=boundary?DATA+off:narrow?DATA+4092:pageend?DATA+4088:memlike?DATA:straight?seed+i:seed; cpu->x[1]=narrow_boundary?1:n; cpu->x[2]=arg2;
        int rc=hv_run(cpu);
        if (rc!=HV_EXIT_HALT || cpu->pc!=STOP) {fprintf(stderr,"guest exit %d pc=%"PRIx64"\n",rc,cpu->pc);return 7;}
        if (boundary) { uint64_t oracle=0,hi; memcpy(&oracle,(unsigned char *)data+off,narrow_boundary?4:8); if(pair||vec) {memcpy(&hi,(unsigned char *)data+off+8,8);oracle^=hi;} if(cpu->x[0]!=oracle) return 10; }
        total+=cpu->x[0];
    }
    uint64_t guest_ns=now_ns()-t0;
    if (profile && sampler(0)) return 8;
    if (total!=expected) {fprintf(stderr,"differential mismatch: %"PRIu64" != %"PRIu64"\n",total,expected);return 9;}
    uint64_t rss_kb = 0, huge_kb = 0, minflt = 0, majflt = 0;
    hv_host_mem_stats(&rss_kb, &huge_kb, &minflt, &majflt);
    printf("{\"host_mem\":{\"rss_mb\":%.1f,\"anon_huge_mb\":%.1f,\"minflt\":%"PRIu64",\"majflt\":%"PRIu64"}}\n", rss_kb / 1024.0, huge_kb / 1024.0, minflt, majflt);
    printf("{\"mode\":\"%s\",\"iterations\":%"PRIu64",\"data_kb\":%zu,\"native_ns\":%"PRIu64",\"guest_ns\":%"PRIu64",\"guest_insns\":%"PRIu64",\"translations\":%"PRIu64",\"translated_insns\":%"PRIu64",\"inline_words\":%"PRIu64",\"memory_translated\":%"PRIu64",\"memory_inline_words\":%"PRIu64",\"refill_calls\":%"PRIu64",\"memory_helpers\":%"PRIu64",\"arena_words\":%zu,\"samples\":%d,\"split\":true,\"correct\":true}\n",mode,n,data_bytes>>10,native_ns,guest_ns,boundary?n*(narrow_boundary?7:vec?5:pair?3:2):(pageend||narrow)?n*4+3:straight?n*4:memlike?n*3+2:n*5+3,m->stats.translations,m->stats.translated_insns,m->stats.words_inline,m->stats.kind_insns[HV_INSN_MEMORY],m->stats.kind_words[HV_INSN_MEMORY],m->stats.refill_calls,m->stats.helper[1],m->jit.used,nsamples);
    for (int i=0;i<nsamples;i++) {
        uintptr_t p=samples[i], jit=(uintptr_t)m->jit.base;
        Dl_info di;
        if (p-jit < m->jit.capacity*4) printf("S jit %"PRIxPTR" %08x\n",p-jit,*(const uint32_t *)p);
        else if (dladdr((void*)p,&di)) {
            printf("S %s %"PRIxPTR,strrchr(di.dli_fname,'/')?strrchr(di.dli_fname,'/')+1:di.dli_fname,p-(uintptr_t)di.dli_fbase);
            Dl_info host;
            if (dladdr((void*)main,&host)) {
                for (int j=0;j<DEPTH && callers[i][j];j++) {
                    uintptr_t ret=callers[i][j]-4;
                    if (dladdr((void*)ret,&di) && di.dli_fbase==host.dli_fbase)
                        printf(" %"PRIxPTR,ret-(uintptr_t)host.dli_fbase);
                }
            }
            putchar('\n');
        }
        else puts("S unknown 0");
    }
    hv_machine_free(m);free(m);free(cpu);munmap(code,4096);munmap(data,DATA_BYTES);
    return 0;
}
