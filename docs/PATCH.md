# BottlePass 技术原理

本文记录 BottlePass 的工作方式。目标为 macOS 应用的 `26.3.0.39832` 通用二进制（x86_64 + arm64），只做静态分析与副本冒烟测试。

## 1. 两层状态

1. **14 天试用倒计时**：`-[CXApplication setDaysLeft]`（arm64 `0x10001daf0`）读取用户默认配置里的 `FirstRunDate`，按 `daysLeft = max(0, 14 - elapsedDays)` 计算。
2. **Demo / 激活状态**：`-[CXApplication setIsDemo]`（arm64 `0x10001d088`）读取用户级和本地级 `Preferences` 下的签名 license 文件（优先 `.sha256`，否则 `.sig`），交给内嵌 Python 3.13 的 `DemoUtils.demo_status()` 校验，再设置 `isDemo` 字段。

`demo_status()` 的校验流程：

- 用包内固定的 RSA 2048 公钥执行 `openssl dgst -sha256/-sha1 -verify`；
- 解析 `customer`、`expires`、`license.id` 等字段；
- 检查吊销列表；
- 比较 `expires` 与构建日期 `2026/07/13`。

因为 license 由原厂私钥签名，伪造不可行；不过客户端只在若干入口读取 `isDemo` getter，所以可以走最小客户端补丁。

## 2. `isDemo` 的读取者

arm64 主程序中通过 `objc_msgSend` 读取 `isDemo` 的位置：

| 函数 | 地址 | 行为 |
|---|---|---|
| `-[CXServer demoCheck]` | `0x100012c7c` | `isDemo` 为真时创建 Demo 提醒窗口，否则继续正常启动 |
| `-[SubmitRatingController doRegister]` | `0x10002a580` | Demo 状态下额外弹出注册流程 |
| 主程序运行入口 `runClient:inBottle:withDialog:` | `0x100047ea8` | Demo 状态下检查试用时间 |

主程序里对 `isDemo` 字段的直接读取只有 getter 本身；Python 侧只有 `demoutils.pyc` 引用 demo/license 状态，并通过 `demo_status()` 向 Objective-C 返回元组。所以把 getter 改为恒返回 `NO` 就能让上述三个门禁全部走“已激活”路径。

## 3. 机器码补丁

### arm64

```asm
; 原 getter  @ 0x10001d078 (thin slice file offset 0x1d078)
adrp    x8, 168 ; 0x1000c5000
ldrsw   x8, [x8, #0x518]
ldrb    w0, [x0, x8]
ret
```

原字节（16 字节）：

```
48 05 00 90  08 19 85 b9  00 68 68 38  c0 03 5f d6
```

替换为 `mov w0,#0; ret; nop; nop`：

```
00 00 80 52  c0 03 5f d6  1f 20 03 d5  1f 20 03 d5
```

### x86_64

```asm
; 原 getter  @ 0x10001eb75 (thin slice file offset 0x1eb75)
pushq   %rbp
movq    %rsp, %rbp
movq    _OBJC_IVAR_$_CXApplication.isDemo(%rip), %rax
movsbl  (%rdi,%rax), %eax
popq    %rbp
retq
```

原字节（17 字节）：

```
55 48 89 e5 48 8b 05 68 d4 0a 00 0f be 04 07 5d c3
```

替换为 `xor eax,eax; ret; nop × 14`：

```
31 c0 c3 90 90 90 90 90 90 90 90 90 90 90 90 90 90
```

## 4. 为什么不改 Python 或伪造 license

- `.pyc` 只被桥接层调用，改动它会破坏 PyObjC 方法名/元组契约，升级时也容易失效。
- 公钥校验覆盖 license 内容，没有原厂私钥就无法生成被 `demo_status()` 接受的文件。
- 改 `isDemo` getter 不动授权验证本身，也不改证书、哈希或网络协议，补丁面最小。

## 5. 签名与分发

修改主程序会破坏原厂签名。BottlePass 的处理：

1. 把整个 app `cp -cR` 到独立目录；
2. 写入两个 slice 的补丁；
3. 对主程序做 ad-hoc 重签；
4. 对 bundle 做 ad-hoc 重签，带 `--options runtime` 与原 entitlements；
5. 运行 `codesign --verify --deep --strict` 确认。

输出路径不要放在 iCloud/FileProvider 同步目录内，否则 FinderInfo/fileprovider 扩展属性会导致 `codesign` 报 detritus。脚本默认输出 `~/Applications/BottlePass.app`。

## 6. 已知边界

- 仅支持版本 26.3.0.39832；其它版本字节不匹配会直接终止。
- 保留了未激活状态的更新/支持提示；核心 Demo 门禁已被移除。
- 冒烟测试只确认主窗口正常出现、没有 Demo 提醒，不覆盖所有 Bottle 安装场景。
