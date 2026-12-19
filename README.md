# BottlePass

> 我是 **Thomas**，一名高二学生。我想用 Mac 打 Windows 游戏。

BottlePass 是我为这个想法写的小工具：在本机已经装好的兼容环境基础上，生成一份可以独立运行的副本，并自动完成最小补丁和重新签名。原应用保持不动，产物放在单独的 `~/Applications/BottlePass.app`，打开就能用。

## 它做什么

- 复制本机已有的原始应用到独立目录，不破坏原版；
- 只改动主程序里 `-[CXApplication isDemo]` 的两条返回值序列（Apple Silicon 与 Intel 各一处）；
- 自动保留 entitlements 与 Hardened Runtime，重签生成的副本并校验签名；
- 让你在 Mac 上更省心地启动 Windows 游戏，不再被 Demo/注册弹窗拦住。

> 项目里不包含任何商业应用本体或安装包，运行前需要本机已经装好受支持的原始应用。

## 原理：Mac 为什么能跑 Windows 游戏

这类工具不是虚拟机，也不是逐指令模拟 CPU，而是运行在 macOS 上的**用户态兼容层**（Wine 系思路）：

1. **PE 加载器**：兼容层直接读取 Windows `.exe/.dll` 的 PE 格式，把节表、导入表、重定位映射进进程，并由自己的加载器启动，不需要 Windows 内核。
2. **API 转译**：程序调用 `kernel32`、`user32`、`ntdll`、Direct3D 等接口时，实际进入兼容层的实现；图形调用在 macOS 上经 D3DMetal / MoltenVK 转到 Metal，音频转到 CoreAudio。
3. **`wineserver` 协调**：多个 Windows 进程通过 Unix socket / 共享内存连接同一个后台服务，由它统一管理进程线程、事件、互斥量、窗口消息和注册表。
4. **独立 Bottle**：模拟的 `C:\` 盘、注册表、`system32` 和已装游戏放在各自的 Bottle 目录里，彼此隔离，删掉就相当于重装一台干净的 Windows 环境。
5. **外壳与兼容层分离**：外层 GUI 负责创建 Bottle、安装游戏、文件关联与 Demo 状态；真正把 Windows 调用翻译成 macOS 调用的是底层运行时。

BottlePass 只改外层 GUI 的 Demo 门禁，不改变底层 API 转译。游戏能不能跑，仍取决于兼容层对图形接口、反作弊和系统组件的支持。

详细版原理见 [docs/PRINCIPLE.md](docs/PRINCIPLE.md)。

## 为什么做这个

我平时用 Mac，但很多想玩的游戏只有 Windows 版。折腾兼容环境的时候，每次启动都被试用提示或注册窗口打断，所以干脆写了这个脚本，一键生成独立的可运行副本。代码全部开源，逻辑也很短，欢迎同学一起看、一起改。

## 要求

- macOS（建议 13+，Apple Silicon 与 Intel 都支持）
- 已安装受支持的原始应用，版本 **`26.3.0.39832`**（脚本会自动检测）
- `python3`（3.10+）、`codesign`、`xattr`、`cp`（均为 macOS 自带或命令行工具提供）
- 输出目录默认 `~/Applications/BottlePass.app`，不在 iCloud 同步目录里

## 快速开始

```bash
git clone https://github.com/MyBartholomew/bottlepass.git
cd bottlepass

# 1. 检查环境和原始应用
./bottlepass doctor

# 2. 生成副本、打补丁并重签
./bottlepass build

# 3. 验证机器码和签名
./bottlepass verify

# 4. 启动
open -na "$HOME/Applications/BottlePass.app"
```

## 命令

| 命令 | 作用 |
|---|---|
| `./bottlepass doctor` | 检查 Python、原始应用版本、哈希、补丁位置和签名 |
| `./bottlepass build` | 复制、打补丁、ad-hoc 重签并校验，默认输出 `~/Applications/BottlePass.app` |
| `./bottlepass build --dry-run` | 只检查源应用与补丁计划，不写文件 |
| `./bottlepass build --force` | 覆盖已有的 BottlePass 输出 |
| `./bottlepass build --source /path/to/原始应用.app --output ~/Applications/BottlePass.app` | 手动指定源应用和输出位置 |
| `./bottlepass verify` | 校验两个架构的 getter 已打补丁，且签名有效 |
| `./bottlepass remove --yes` | 删除生成的 `~/Applications/BottlePass.app` |
| `./bottlepass --version` | 显示版本 |

## 补丁做了什么

主程序里有一个判断“当前是不是 Demo 模式”的 getter，启动门禁、运行时限和评分提示都会读它。BottlePass 把它改成永远返回“不是 Demo”：

| 架构 | 虚拟机地址 | 补丁前 | 补丁后 |
|---|---|---|---|
| arm64 | `0x10001d078` | 读取 `isDemo` 字段并返回 | `mov w0,#0; ret; nop; nop` |
| x86_64 | `0x10001eb75` | 读取 `isDemo` 字段并返回 | `xor eax,eax; ret; nop...` |

效果：

- 启动时不再弹出 Demo/注册提醒；
- 启动 Windows 程序时跳过 Demo 限时分支；
- 评分提示不再额外要求注册；
- 其它更新/支持状态提示仍按未激活显示，但不影响核心使用。

更详细的记录在 [docs/PATCH.md](docs/PATCH.md)。

## BottlePass 的工作流程

```
本机已安装的原始应用.app（只读）
        │  cp -cR
        ▼
~/Applications/BottlePass.app（独立副本）
        │  Python 解析 fat Mach-O，校验并改写 arm64 / x86_64 getter
        │  codesign：主程序 ad-hoc 重签，再签整个 bundle（保留 runtime + entitlements）
        ▼
codesign --verify --deep --strict   →   open -na .../BottlePass.app
```

生成的副本沿用原应用的 bundle identifier，因此会共享已有的 Bottle 和偏好设置；文件位置和显示名称则是独立的。

## 卸载

```bash
./bottlepass remove --yes
```

原应用不受影响。

## 兼容性

目前只针对并验证了版本 **26.3.0.39832**，主程序 SHA-256：

```
1d245f2f9f52bd56a120616fede8b1eb9cca9fa228319de04a2cbeabd8de7174
```

其它版本会安全失败并提示字节不匹配。新版本适配只需更新 `scripts/bottlepass.py` 顶部的 `SUPPORTED_APP_VERSION`、`SUPPORTED_MAIN_SHA256` 与 `PATCHES`。

## 开发与测试

```bash
make test          # 在任意平台运行合成 fat Mach-O 单元测试
make doctor        # macOS 环境检查
make build         # 构建并重签
make verify        # 校验补丁与签名
```

测试不依赖真实应用：`tests/test_patch.py` 会构造一个带真实补丁位置和原始字节的合成 universal Mach-O，验证解析、干跑、字节级改动范围、已打补丁输入、未知版本、缺架构和非 fat 输入。

## 项目结构

```
bottlepass/
├── bottlepass                 # 启动脚本
├── scripts/bottlepass.py      # 核心实现与 CLI
├── tests/test_patch.py        # 合成 Mach-O 单元测试
├── docs/
│   ├── PRINCIPLE.md           # 兼容层原理：Mac 怎么跑 Windows 游戏
│   ├── PATCH.md               # BottlePass 补丁技术细节
│   └── PUBLISHING.md          # 发布记录
├── .github/workflows/ci.yml   # CI：测试 + py_compile
├── Makefile
├── LICENSE                    # MIT
├── CHANGELOG.md
└── CONTRIBUTING.md
```

## 关于作者

**Thomas**，高二学生，平时喜欢研究 Mac、Windows 游戏和写小工具。

仓库：[github.com/MyBartholomew/bottlepass](https://github.com/MyBartholomew/bottlepass)

## License

[MIT](LICENSE)
