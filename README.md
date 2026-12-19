# BottlePass

**BottlePass** 是一个面向 macOS 的小工具：为已安装的 CrossOver 26.3 生成一份可自由运行的独立副本。它只改主程序里 `-[CXApplication isDemo]` 的返回值，然后对生成的副本重新签名；原版 `/Applications/CrossOver.app` 保持原样。

> 非官方项目，与 CodeWeavers 无关。BottlePass 不包含 CrossOver 本体、安装包或任何授权文件。

## 亮点

- **只改两处**：arm64 与 x86_64 的 `-[CXApplication isDemo]` 各改一条返回值序列，其余代码与资源不动。
- **原版不动**：从 `/Applications/CrossOver.app` 读取并复制到新位置，原版 bundle 的哈希与签名保持一致。
- **可复现**：源码公开、零第三方 Python 依赖、有单元测试，补丁偏移和原始字节全部写死在脚本里。
- **版本自校验**：只接受 CrossOver `26.3.0.39832`；版本或字节不匹配时立即报错，不会生成半成品。
- **懂签名**：自动保留 entitlements 和 Hardened Runtime，用 ad-hoc 签名重签并执行 `codesign --verify --deep --strict`。
- **内置诊断**：`doctor`、`build`、`verify`、`remove` 四个子命令。

## 要求

- macOS（建议 13+，Apple Silicon 与 Intel 均可）
- 已安装 **CrossOver 26.3.0.39832**（`/Applications/CrossOver.app`）
- 命令行工具：`python3`（3.9+）、`codesign`、`xattr`、`cp`（macOS 自带）
- 输出目录默认为 `~/Applications/BottlePass.app`，位于 iCloud 同步目录之外

## 快速开始

```bash
git clone https://github.com/MyBartholomew/bottlepass.git
cd bottlepass

# 1. 查看环境和源包是否匹配
./bottlepass doctor

# 2. 生成补丁副本并重签
./bottlepass build

# 3. 检查机器码与签名
./bottlepass verify

# 4. 启动（与已安装的 CrossOver 共存）
open -na "$HOME/Applications/BottlePass.app"
```

不想先克隆也可以直接运行仓库内脚本：

```bash
./bottlepass build --force
```

## 命令

| 命令 | 作用 |
|---|---|
| `./bottlepass doctor` | 检查 Python、CrossOver 版本、主程序哈希、补丁位置和源签名 |
| `./bottlepass build` | 复制、打补丁、ad-hoc 重签并校验；默认输出 `~/Applications/BottlePass.app` |
| `./bottlepass build --dry-run` | 只检查源包与补丁计划，不写文件 |
| `./bottlepass build --force` | 覆盖已有的 BottlePass 输出 |
| `./bottlepass build --source /path/to/CrossOver.app --output ~/Applications/BottlePass.app` | 指定源包与输出位置 |
| `./bottlepass verify` | 校验两个 slice 的 getter 已打补丁，且 bundle 签名有效 |
| `./bottlepass remove --yes` | 删除生成的 `~/Applications/BottlePass.app` |
| `./bottlepass --version` | 显示版本 |

## 补丁做了什么

`-[CXApplication isDemo]` 是主程序里返回“当前是否为 Demo 模式”的 getter，被启动门禁、运行时限检查和评分提示检查。BottlePass 把它改成恒返回 `NO`：

| 架构 | VM 地址 | 原机器码 | 补丁后机器码 |
|---|---|---|---|
| arm64 | `0x10001d078` | `adrp x8,...; ldrsw x8,[x8,#0x518]; ldrb w0,[x0,x8]; ret` | `mov w0,#0; ret; nop; nop` |
| x86_64 | `0x10001eb75` | 读 ivar 并 `movsbl (%rdi,%rax),%eax; ...; retq` | `xor eax,eax; retq; nop...` |

效果：

- 启动时 `-[CXServer demoCheck]` 不再弹出 DemoNag/注册提醒；
- `-[CXServerCrossOver runClient:inBottle:withDialog:]` 跳过 Demo 限时分支；
- `-[SubmitRatingController doRegister]` 不再走 Demo 注册提示；
- 其它 license/自动更新提示仍按未激活状态显示，核心 Demo 门禁已失效。

更详细的逆向记录见 [docs/PATCH.md](docs/PATCH.md)。

## 工作原理

```
/Applications/CrossOver.app（原版，只读）
        │  cp -cR
        ▼
~/Applications/BottlePass.app（独立副本）
        │  Python 解析 fat Mach-O，校验并改写 arm64 / x86_64 getter
        │  codesign：主程序 ad-hoc 重签，再签整个 bundle（保留 runtime + entitlements）
        ▼
codesign --verify --deep --strict   →   open -na .../BottlePass.app
```

生成副本保留与 CrossOver 相同的 bundle identifier，因此共享 Bottle 和偏好设置；路径与显示名称是独立的。

## 卸载

```bash
./bottlepass remove --yes
```

原版 `/Applications/CrossOver.app` 不受影响。

## 兼容性

目前只针对并验证了 **CrossOver 26.3.0.39832**、主程序 SHA-256：

```
1d245f2f9f52bd56a120616fede8b1eb9cca9fa228319de04a2cbeabd8de7174
```

其它版本会安全失败并提示字节不匹配。新版本适配只需更新 `scripts/bottlepass.py` 顶部的 `SUPPORTED_CROSSOVER`、`SUPPORTED_MAIN_SHA256` 与 `PATCHES`。

## 开发与测试

```bash
make test          # 在任意平台运行合成 fat Mach-O 单元测试
make doctor        # macOS + CrossOver 环境检查
make build         # 构建并重签
make verify        # 校验补丁与签名
```

测试不依赖 CrossOver：`tests/test_patch.py` 会构造一个带真实补丁位置和原始字节的合成 universal Mach-O，验证解析、干跑、字节级改动范围、已打补丁输入、未知版本、缺架构和非 fat 输入。

## 项目结构

```
bottlepass/
├── bottlepass                 # 启动脚本
├── scripts/bottlepass.py      # 核心实现与 CLI
├── tests/test_patch.py        # 合成 Mach-O 单元测试
├── docs/
│   ├── PATCH.md               # 逆向与补丁说明
│   └── PUBLISHING.md          # GitHub 发布步骤
├── .github/workflows/ci.yml   # CI：测试 + py_compile
├── Makefile
├── LICENSE                    # MIT
├── CHANGELOG.md
└── CONTRIBUTING.md
```

## 发布

仓库地址：[github.com/MyBartholomew/bottlepass](https://github.com/MyBartholomew/bottlepass)。发布步骤见 [docs/PUBLISHING.md](docs/PUBLISHING.md)。

## License

[MIT](LICENSE)
