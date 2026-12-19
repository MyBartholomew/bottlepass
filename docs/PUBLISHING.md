# 发布记录

BottlePass 已发布到 GitHub：

- 仓库：<https://github.com/MyBartholomew/bottlepass>
- 作者：Thomas（高二学生）
- 默认分支：`main`
- 首个版本：`v1.0.0`

## 后续更新流程

```bash
cd bottlepass
git add -A
git commit -m "Describe your change"
git push origin main
```

## 发布新版本

```bash
git tag -a v1.1.0 -m "BottlePass v1.1.0"
git push origin v1.1.0
```

然后在 GitHub 仓库 Releases 页面选择新 tag 创建 Release，并注明支持的版本。

## 仓库设置

- Issues 已开启，含 Bug report / Feature request 模板
- Actions 包含 CI：Python 3.10 / 3.12 上运行 `py_compile` 与 7 个单元测试
- MIT License，版权人 Thomas
- 仓库不包含商业应用本体、app 副本或签名/授权文件

## 发布前检查清单（供后续版本参考）

- [ ] `make test` 通过
- [ ] 本机 macOS 上 `./bottlepass doctor` 通过
- [ ] `./bottlepass build --force && ./bottlepass verify` 通过
- [ ] README 版本与兼容性说明已更新
- [ ] Release notes 标明支持的版本 `26.3.0.39832`
