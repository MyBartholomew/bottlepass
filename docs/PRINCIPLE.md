# 原理：Mac 为什么能跑 Windows 游戏

BottlePass 处理的是一层 macOS 上的 **用户态 Windows 兼容环境**。它既不是传统虚拟机，也不是逐条指令模拟 x86 的模拟器；核心思路是：**让 Windows 程序以为自己在 Windows 上运行，同时把系统调用实时翻译成 macOS 能理解的形式**。

## 1. 整体结构

```
┌──────────────────────────────────────────────┐
│ Windows 游戏 / 安装器 (.exe, .dll)            │
├──────────────────────────────────────────────┤
│ Windows API 层                               │
│ kernel32 / user32 / gdi32 / ntdll / d3d11... │
├──────────────────────────────────────────────┤
│ 兼容层运行时                                   │
│ PE 加载器 · API 实现 · 图形/音频/输入转换       │
├──────────────────────────────────────────────┤
│ wineserver：进程、同步对象、注册表、消息协调     │
├──────────────────────────────────────────────┤
│ macOS 内核与系统框架                          │
│ Mach / POSIX · Cocoa · Metal · CoreAudio      │
└──────────────────────────────────────────────┘
```

## 2. 程序怎么被加载

Windows 程序是 PE 格式，macOS 原生程序是 Mach-O。兼容层自带一个 PE 加载器：

- 解析 `.exe` / `.dll` 的 DOS/NT 头、节表、导入表和重定位表；
- 把 PE 映像按 Windows 习惯的地址空间映射到当前进程；
- 对导入函数做地址绑定：如果游戏调用 `CreateWindowEx`、`ReadFile` 或 `D3D11CreateDevice`，实际跳转进的是兼容层提供的实现；
- 需要时把 Windows 异常、TLS、SEH 等机制转换为 macOS 上可执行的信号/线程状态机。

因此用户双击的是一个普通的 macOS 进程，但进程空间里运行的是 Windows 代码。

## 3. API 转译

Windows API 分成很多 DLL，兼容层按模块逐个重新实现：

| Windows 层 | 在 macOS 上的实现方式 |
|---|---|
| `ntdll.dll` | 最底层系统调用模拟，负责文件、内存、线程、同步和异常；通过专用协议与 `wineserver` 通信 |
| `kernel32.dll` / `advapi32.dll` | 文件、进程、注册表、服务、安全令牌等，底层落到 macOS 文件系统与兼容层注册表 |
| `user32.dll` / `gdi32.dll` / `comctl32.dll` | 窗口、消息循环、控件与 GDI 绘图，映射到 Cocoa/Quartz 或兼容层自带的窗口驱动 |
| `d3d11.dll` / `d3d12.dll` / `dxgi.dll` | Direct3D 调用转换：在 macOS 上可经 D3DMetal 转到 Metal，或经 MoltenVK 把 Vulkan 转到 Metal |
| `msvcrt.dll` / `ucrtbase.dll` | C/C++ 运行库，由兼容层提供兼容实现或映射到系统 C 库 |
| `winmm.dll` / `xaudio2` / WASAPI | 音频输出与混音，映射到 CoreAudio |

有些 DLL 是 **PE 格式的兼容实现**（扩展名为 `.dll.so` 或内置的 PE 模块），有些是 **Unix 动态库**（`.dylib` / `.so`）；加载器会根据模块登记表选择对应实现。

## 4. wineserver 与 Windows 进程模型

Windows 与 Unix 的进程/同步语义不同，因此兼容层启动一个后台服务 `wineserver`：

- 每个 Windows 进程在 macOS 上是独立进程，但会通过 Unix socket 或共享内存连接同一个 wineserver；
- 事件、互斥量、信号量、临界区、等待多个对象、命名管道、窗口消息队列等由 wineserver 统一维护；
- 进程创建、线程挂起/恢复、调试事件、进程退出和资源回收也由它协调；
- 这使多个 Windows 进程看起来共享同一个 Windows 会话，而不是各自独立的 macOS 进程。

## 5. 独立前缀：Bottle

每个 Bottle 本质上是一个隔离的 Windows 用户环境（类似 Windows 的 `C:\` 盘）：

```
Bottle/
├── drive_c/          模拟的 C: 盘
│   ├── windows/system32/
│   ├── Program Files/
│   └── users/<name>/
├── dosdevices/       C:、Z: 等盘符到 Unix 路径的映射
├── registry/         注册表 hive
└── system.reg / user.reg ...
```

好处：

- 不同游戏可以放在不同 Bottle 中，注册表、DLL 覆盖和 Windows 版本互不干扰；
- 删除 Bottle 等于重装一台干净的 Windows 用户环境；
- `Z:` 通常映射到 macOS 根目录，`/Users/...` 可在 `Z:Users...` 访问。

## 6. 图形、音频与输入

- **窗口系统**：Windows 程序的窗口由兼容层创建为 macOS 窗口，消息循环、菜单、剪贴板、拖放和焦点在 Cocoa 侧实现。
- **图形**：旧游戏可能走 OpenGL，新游戏走 Direct3D 11/12 或 Vulkan。在 Apple Silicon 上，图形栈通常是：Windows 游戏 → Direct3D/Vulkan 调用 → D3DMetal / MoltenVK → Metal → GPU。
- **音频**：Windows 音频 API 被转换成 CoreAudio 输出；麦克风输入则反向采集。
- **输入**：键盘、鼠标、手柄事件从 macOS 的 HID/GameController 层转换到 Windows 消息与 XInput/DirectInput 接口。

## 7. 外层 GUI 与兼容层的关系

整个应用通常由两层组成：

1. **外层 macOS GUI**（Objective-C/AppKit + Python 辅助模块）：管理 Bottle、安装游戏、文件关联、菜单栏图标、更新与 Demo/注册状态；
2. **底层兼容运行时**（PE 加载器、`wineserver`、系统 DLL、图形与音频转换库）：负责真正执行 Windows 程序。

BottlePass 的补丁只作用于 **外层 GUI 的 `isDemo` getter**，让启动门禁和限时检查不再拦住用户；它不改 PE 加载器、API 转译或图形转换逻辑。也就是说：

- BottlePass 去掉的是外层 Demo 门禁；
- 游戏能不能运行，仍取决于底层兼容层对 Direct3D 版本、反作弊、DRM、内核驱动和系统组件的支持程度。

## 8. 常见限制

- **反作弊与内核驱动**：很多在线游戏的反作弊会读取内核级信息或安装驱动，用户态兼容层很难提供完整内核环境；
- **DRM/启动器**：部分数字版权管理组件依赖 Windows 内核服务，可能在兼容层下启动失败；
- **性能**：API 翻译与图形后端转换有额外开销，着色器编译也可能造成首次进入游戏时卡顿；
- **架构**：Apple Silicon 上运行 x86/x86_64 游戏还涉及 Rosetta 2 转译，64 位支持通常比 32 位更好；
- **字体与输入法**：部分游戏依赖 Windows 字体或输入法组件，需要额外安装运行库。

以上是兼容层路线的固有限制，与 BottlePass 的 Demo 门禁补丁无关。
