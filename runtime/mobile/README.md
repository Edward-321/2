# iOS NodeMobile 运行时基础层

本目录由上游 iOS 实际依赖的共享 JavaScript/宿主基础层解耦而来，不再依赖 HAP、ArkTS 或鸿蒙工程。

- iOS 原生入口：`runtime/ios/host/`，共享宿主核心：`runtime/ios/host/core/`。
- `process/` 提供 just-bash/Node Worker 与受限文件、Git、搜索后端。
- `net/`、`publication/`、`plugins/`、`lifecycle/` 保留 iOS 所需的网络、原子落盘、插件与生命周期安全边界。
- `package/` 是独立 `ios` target 的依赖锁校验和组成入口。
- 可选 Linux 在 iOS 走 `tooling/ios/ish/`，不构建或运行 TinyEMU/HAP 原生库。

目标 DSH 为 `0.2.2-rc.5`；真实依赖锁已用 Node 24.22.1 / npm 11.9.0 从官方 registry 解析，735 个锁包逐包核对，干净 `npm ci` 安装 655 包通过。`package/prepare-inputs.py` 会在 npm 执行前检查实际锁摘要、根包元数据及内部包版本/下载地址一致性。完整平台补丁链及原生构建尚未验收，不可把本目录配置值当成新版引擎已可用。旧补丁文件名及局部 `ohos*` 标识为上游来源/字节固定变换保留，不代表鸿蒙构建产品仍被打包。

详见 `app/ios/README.md` 与 `runtime/locks/dsh-0.2.2-rc.5/migration-status.json`。
