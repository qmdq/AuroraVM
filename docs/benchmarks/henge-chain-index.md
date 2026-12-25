# JIT 链式出口反向索引（0024）

## 审计

引擎已有按物理页的反向索引：`code_pages`、`page_gen`、`ijc_va`、`whint`，
代码页写入时 `hv_invalidate_code` 只处理该页。唯一仍按全局扫描的是
**跨页直接分支的链式出口**：`m->xchained` 是一个全局数组，每次 SMC 都要
遍历全部跨页出口，逐个比较 `slot_xpa` 是否指向被失效的页。

软件 TLB 侧：`hv_tlb_refill` 只有单项 `last_refill_key`（防止同一访问反复
refill 的死循环），没有 Page Walk Cache；每次非提前拒绝的 refill 都会走
`hv_mmu_walk`。Linux 启动采样为 `refill calls 19K/s, walks 19K/s`，
`tlb misses el1 conflict 2K/s`（另一轮 15K/s）。walk 缓存和组相联 TLB
是后续候选，本轮先做收益明确的反向索引。

## 改动

- `HvRam` 新增 `chain_head`（每页，存第一个链到该页的 slot + 1）。
- `HvMachine` 新增 `slot_chain_next`（每 slot 的同页后继），移除全局
  `xchained`/`nxchained`。
- `chain()` 登记跨页出口时插入目标页的链表。
- `hv_invalidate_code` 只遍历该页的链表；`hv_flush_blocks` 清空所有页链头。
- `HvStats.chain_scans` 统计每次失效访问的 slot 数，stats 行新增
  `chain scans`。

补丁：`build-tools/aurorajit/0024-aurora-chain-index.patch`。

## 首次真机失败与修复

真机上 0023（`2068f1dc`）可以启动，加入 0024 后固件停在 “Start boot option”，
引擎日志显示 `ijc fills 0`、`ijc resets 5170/s`、`cache miss 88%`。根因是
`translate.c:398` 在**无锁**的翻译路径里复用 slot 并把 `slot_xpa` 清零，但没有
把 slot 从页链表摘除；该 slot 之后被重新链到同一页时会在链表中出现两次，
形成环并丢掉其后所有链式出口，固件因此反复跳回旧代码。

修复：新增 `hv_unchain_slot()`，在 `tr_mu` 内按 `slot_xpa` 找到目标页并把
该 slot 从页链表摘除，然后清 `slot_xpa`/`slot_chain_next`；`translate.c:398`
的 slot 复用改为调用它。tiered JIT 的 worker 只在发布阶段持 `tr_mu`，翻译
路径不持锁，因此该加锁不会递归死锁。

修复后的 0024 重新启用，PC 回归全部通过（validate 含 SMC/TLBI、kicks、SMP、
边界、memory/compute、counter）。引擎
`2bf0a1983edc7521ee1bd7644af326557349ad7afb20c9c501bad8475142da7c`，APK 已
构建；真机启动验证待手机恢复 ADB 连接。

## PC 验证（QEMU 用户态）

`tests/aurorajit/build_linux.py post-chain 24` 生成 ARM64 Linux 基准，
`qemu-aarch64 -L /usr/aarch64-linux-gnu` 运行。全部通过：

- `validate 1`：4K 非恒等 MMU、TLBI、PAN fault、translation fault、SMC
  （SMC 直接走新的链表失效路径）。
- `kicks 1`：2000 次跨线程请求与确认。
- `smp-memory` / `smp-compute`（2 vCPU）。
- `boundary` / `vec-boundary` / `memory` / `compute`。
- `counter 100`：CNTVCT 内联仍为 0 次 MRS Helper。

## 构建

- 引擎 SHA-256：`51e7334e63196955129b220555755e6d58f2b0dbed38d769798047054358fbc8`
- APK 内引擎哈希一致，含 TPM 2.0 开关与 0023/0024。
- 真机 A/B（pre-chain 2068f1dc vs post-chain 51e7334e 的 Linux 启动
  `flush_smc`、`chain scans`、启动时间）待手机恢复 ADB 连接后执行。
