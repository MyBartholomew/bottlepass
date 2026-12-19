# BottlePass 逆向与补丁说明

本文记录 BottlePass 为什么能工作，以及为什么只改两个字节序列就够了。分析对象为 CrossOver `26.3.0.39832`（universal：x86_64 + arm64），仅做静态分析与副本冒烟测试。

## 1. 授权模型速览

CrossOver 的付费门禁由两层独立状态组成：

1. **14 天试用倒计时**：`-[CXApplication setDaysLeft]`（arm64 `0x10001daf0`）读取 `NSUserDefaults` 的 `FirstRunDate`，按 `daysLeft = max(0, 14 - elapsedDays)` 计算。
2. **Demo / 已激活状态**：`-[CXApplication setIsDemo]`（arm64 `0x10001d088`）读取用户级与本地级 `Preferences` 下的 `com.codeweavers.CrossOver.license`（签名优先 `.sha256`，否则 `.sig`），交给 Python 3.13 的 `DemoUtils.demo_status()` 校验，再设置 `isDemo` ivar。

`demo_status()` 的校验步骤：

- `fileupdate.is_signed()`：用包内 `share/crossover/data/tie.pub`（RSA 2048）执行 `openssl dgst -sha256/-sha1 -verify`；
- 解析 `crossmac` 段的 `customer` / `expires` 与顶层 `license.id`；
- 检查 `C4ProfilesSet.get_revoked_licenses()` 吊销列表；
- 比较 `expires` 与构建日期 `2026/07/13`。

因为签名由 CodeWeavers 私钥签发，伪造 license 不现实；但客户端只在若干入口读取 `isDemo` getter，于是有了最小补丁点。

## 2. `isDemo` 的读取者

arm64 主程序中通过 `objc_msgSend` 读取 `isDemo` 的位置：

| 函数 | 地址 | 行为 |
|---|---|---|
| `-[CXServer demoCheck]` | `0x100012c7c` | `isDemo` 为真时创建 `DemoNagController`，否则调用 `continueFromDemoCheck` |
| `-[SubmitRatingController doRegister]` | `0x10002a580` | Demo 状态下额外弹出注册流程 |
| `-[CXServerCrossOver runClient:inBottle:withDialog:]` | `0x100047ea8` | Demo 状态下检查试用时间（内部实现） |

主程序里对 `isDemo` ivar 的直接读取只有 getter 本身；Python 侧只有 `demoutils.pyc` 引用 demo/license 状态，而它只通过 `demo_status()` 向 ObjC 返回元组。所以把 getter 改为恒返回 `NO` 就能让上述三个门禁全部走“已激活”路径。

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

## 4. 为什么不用改 Python 或重新伪造 license

- `.pyc` 只被 `DemoUtils` 桥接调用，改动它会破坏 PyObjC 方法名/元组契约，升级时也容易失效。
- 公钥校验覆盖 license 内容；没有 CodeWeavers 私钥就生成不了被 `demo_status()` 接受的假 license。
- 改 `isDemo` getter 不动授权验证本身，也不改证书、哈希或网络协议，补丁面最小。

## 5. 签名与分发

修改主程序会破坏原 Developer ID 签名。BottlePass 的处理：

1. 把整个 app `cp -cR` 到独立目录；
2. 写入两个 slice 的补丁；
3. 对主程序做 ad-hoc 重签；
4. 对 bundle 做 ad-hoc 重签，带 `--options runtime` 与原 entitlements；
5. 运行 `codesign --verify --deep --strict` 确认。

输出路径不要放在 iCloud/FileProvider 同步目录内，否则 FinderInfo/fileprovider 扩展属性会导致 `codesign` 报 detritus。脚本默认输出 `~/Applications/BottlePass.app`。

## 6. 已知边界

- 仅支持 CrossOver 26.3.0.39832；其它版本字节不匹配会直接终止。
- 保留了未激活状态的自动更新/支持合同提示；核心 Demo 门禁已被移除。
- 冒烟测试只确认主窗口正常出现、没有 DemoNag，不覆盖所有 Bottle 安装场景。
