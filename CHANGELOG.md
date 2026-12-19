# Changelog

本项目遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。

## [1.0.0] - 2026-12-19

### Added

- BottlePass 初始版本：一个高二学生为了让 Mac 也能打 Windows 游戏写的小工具。
- 针对版本 26.3.0.39832 的双架构（arm64 + x86_64）`isDemo` getter 补丁。
- 独立副本构建、entitlements / Hardened Runtime 保留与 ad-hoc 重签。
- `doctor` / `build` / `verify` / `remove` 子命令与 `--dry-run`、`--force`。
- 合成 fat Mach-O 单元测试与 GitHub Actions CI。
