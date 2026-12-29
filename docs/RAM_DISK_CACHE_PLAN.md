# AuroraVM RAM 磁盘缓存实施记录

## 已完成

- 在 QEMU block layer 增加 `ramcache` filter，4 KiB 按需分配、哈希查找和 LRU 淘汰。
- `safe` 模式写穿，`balanced` 和 `high` 模式使用 RAM 读缓存与异步脏块回写。
- 脏块回写使用 generation 保护。`FLUSH`、FUA、Discard 和 Write Zeroes 先排空或失效缓存，再调用底层节点。
- 应用设置增加 RAM 缓存模式和容量，支持关闭、安全、均衡、高性能以及自动容量。
- 只有可写磁盘接入过滤器。ISO、只读 rootfs 不启用 RAM 写回。
- 通过 `AURORA_RAMCACHE_MODE` 和 `AURORA_RAMCACHE_MB` 传递运行策略，关闭模式保持旧的 QEMU `-drive` 路径。

## 代码位置

- `build-tools/aurorajit/0048-aurora-ram-cache.patch`
- `app/src/main/java/com/pxkf/qodroid/engine/QemuEngine.kt`
- `app/src/main/java/com/pxkf/qodroid/engine/VmEngine.kt`
- `app/src/main/java/com/pxkf/qodroid/data/repository/SettingsRepository.kt`
- `app/src/main/java/com/pxkf/qodroid/ui/screens/qemu/QemuSettingsScreen.kt`
- `app/src/main/java/com/pxkf/qodroid/ui/screens/qemu/QemuSettingsViewModel.kt`

## 当前验证状态

- `git apply --check` 已通过，说明 QEMU 补丁可以应用到锁定的 QEMU 11.1.3 源码。
- `:app:compileDebugKotlin` 已通过。
- 尚未在本机 Windows 环境编译 Android QEMU 原生库，也尚未在魅族 21 上测量真实缓存命中率、持续写入和断电一致性。
- 在原生库重编译前，安装的旧 APK 不会包含 `ramcache` 驱动。真机验证必须先用 0048 配方构建新的 QEMU/Henge native 库，再构建 APK。

## 验证顺序

1. 在 Linux/WSL Android NDK 构建器执行 `prepare-aurora-native.py page8`，确认 0048 patch 被纳入 recipe。
2. 先用 `off` 启动 Windows，确认回退路径正常。
3. 用 `safe` 验证启动、安装、重启和 FLUSH。
4. 用 `balanced` 做冷启动、重复启动、4 KiB 随机读写和持续写入测试。
5. 用 `high` 做超过缓存容量的数据集测试，重点观察回写背压和宿主机内存压力。

目标中的 20 MB/s、80% 命中率和 P95/P99 延迟均需通过同一镜像、同一温度窗口和同一客户机负载实测后填写，当前不预填性能数字。
