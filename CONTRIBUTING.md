# Contributing to BottlePass

欢迎提交 issue 和 PR。

## 本地开发

```bash
make test
python3 -m py_compile scripts/bottlepass.py
```

单元测试不依赖 macOS 或 CrossOver，可在 Linux 上运行。

## 适配新版本

1. 将新版本 CrossOver.app 的 `Contents/MacOS/CrossOver` 复制到隔离目录并用 `lipo -thin` 拆出各架构。
2. 用 `llvm-objdump --macho --disassemble --dis-symname '-[CXApplication isDemo]'` 找每个 slice 的 getter。
3. 在 `scripts/bottlepass.py` 更新 `SUPPORTED_CROSSOVER`、`SUPPORTED_MAIN_SHA256`、`PATCHES` 的偏移与原始/替换字节。
4. 更新 `tests/test_patch.py` 的 `SLICE_SIZE`（如有需要）并补充版本说明。
5. 在 macOS 上真实运行 `doctor → build → verify`，并做启动冒烟测试。

## 提交规范

- 一个 PR 只做一件事。
- 涉及补丁字节变更时，请同时给出原字节、替换字节、地址与验证结果。
- 不要提交 `~/Applications/BottlePass.app`、`dist/` 或任何 CrossOver 二进制/签名文件。
