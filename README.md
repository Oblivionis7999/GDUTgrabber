<p align="center">
  <img src="packaging/icons/gdutgrabber.png" width="120" alt="GDUTgrabber icon">
</p>

<h1 align="center">GDUTgrabber</h1>

<p align="center">广工选课小助手 · 轻量、开箱即用的桌面抢课工具</p>

<p align="center">
  <a href="LICENSE">AGPL-3.0</a> ·
  <a href="https://github.com/GDUTMeow/gdut-course-grabber">基于 GDUTCourseGrabber 二改</a>
</p>

> 本项目不是广东工业大学或原 GDUTCourseGrabber 项目的官方软件。选课规则、开放时间和最终结果请以学校教务系统为准。

GDUTgrabber 是一个跨平台桌面应用：打开窗口 → 添加账号并自动登录 → 选择课程 → 设置开始时间 → 一键创建并启动任务。面向体育课、公选课等各类选课场景，不绑定某一门课。没有后台常驻服务、没有系统托盘，**关掉窗口就是退出**。

## 功能

- **四步向导**：登录账号 → 选择课程 → 设置时间 → 开始抢课；步骤条随时可点，说明文字可隐藏、可再显示。
- **账号**：添加账号时自动登录并验证，失败不写入；支持多账号切换；缺密码时弹窗补输。
- **选课**：按课程名称搜索、分页加载、查看节次详情、加入“我的抢课清单”，可上移/下移/移除。
- **任务**：多任务；优先顺位、失败自动重试、每轮间隔（最小 0.5 秒）可在高级设置里调整，也可以不管它直接用默认值。
- **等待与恢复**：开始时间未到时只等待；程序被重新打开时，未来才开始且已启动的任务会自动恢复“等待开始”；已经过了开始时间的任务不会被偷偷启动，而是标记“已过期”，由你点“立即开始”。
- **结果清楚**：成功选上 / 已选过 / 已满员 / 时间冲突 / 临时失败都有中文说明。
- **安全**：密码默认存进系统凭据保险箱（Windows 凭据管理器 / macOS 钥匙串 / Linux Secret Service）；也可以选择不记住；Linux 没有可用钥匙串时只在本次打开期间保留；日志脱敏，密码不回传界面。
- **离线优先**：界面字体、图标、脚本全部本地打包，没有外部 CDN；不收集遥测数据。

## 下载与平台

在 [Releases](https://github.com/Oblivionis7999/GDUTgrabber/releases) 下载对应系统的文件（CI 产物也可在 Actions 页面下载）：

| 平台 | 最低版本 | 文件 |
|---|---|---|
| Windows x64 | Windows 10 22H2 / Windows 11 | `GDUTgrabber-<版本>-windows-x64-setup.exe`（安装版）或 `...-portable.exe`（绿色单文件） |
| macOS x64 | macOS 12+ | `GDUTgrabber-<版本>-macOS-x64.dmg` |
| macOS Apple Silicon | macOS 12+ | `GDUTgrabber-<版本>-macOS-arm64.dmg`（见下方说明） |
| Linux x64 | Ubuntu 24.04+ / Debian 13+ | `GDUTgrabber-<版本>-linux-x64.deb` 或 `...-linux-x64.tar.gz`；若 CI 构建成功还会有 AppImage |

说明：

- Windows 安装版会带上 WebView2 提示/引导；绿色版双击即用。Windows 10 需要系统里有 Microsoft Edge WebView2 Runtime（大多数已带 Edge 的 Win10 机器都有）。
- macOS 包没有 Apple 开发者签名/公证，首次打开可能被 Gatekeeper 拦下：右键应用 → 打开，或到“系统设置 → 隐私与安全性”里放行。Intel 和 Apple Silicon 请下载对应架构。
- **Apple Silicon（arm64）说明**：截至 2026-12-30，GitHub-hosted 的 macOS arm64 runner 因容量不足会排队约 15 分钟后被取消（Intel runner 正常）。原生 arm64 DMG 由单独的 [Build macOS arm64 (manual)](https://github.com/Oblivionis7999/GDUTgrabber/actions/workflows/macos-arm64.yml) 工作流负责，等 GitHub 容量恢复后可在 Actions 手动运行并追加到 Release；在此之前 Apple Silicon 用户可以先下载 x64 版，通过 Rosetta 2 运行。
- Linux 包没有签名；`.deb` 依赖系统 WebKitGTK（Ubuntu 24.04+/Debian 13+ 自带相应运行时）。安装：`sudo apt install ./GDUTgrabber-<版本>-linux-x64.deb`。精简系统若缺 GTK/WebKit 运行库，按提示补装 `gir1.2-gtk-3.0`、`gir1.2-webkit2-4.1` 或 `4.0`。
- 首版不提供 Windows ARM、Linux ARM 构建，也不支持 Win7/8。

## 怎么用（界面里也会一步步提示）

1. **登录账号**：输入学号和学校统一身份认证密码，勾选“记住密码”（默认勾选）后点“添加并登录”。程序会实际登录一次验证，成功后自动进入选课。
2. **选择课程**：搜索想抢的课程，点“加入清单”。清单从上到下就是优先顺序：排第一的先抢。
3. **设置时间**：填本地日期时间（按你电脑时区），右侧会用人话显示“将在 X 月 X 日 HH:mm 开始”。高级设置里可以开关“先抢第一志愿，没抢到再试下一门”和“失败后自动重试”，以及每轮间隔。
4. **确认并开始**：核对摘要后点“确认并开始抢课”。任务出现在“我的任务”里，状态为“等待开始”；到点自动变“正在进行”。

任务开始后可以随时点“停止/删除”；停止、删除、完成、失败、过期都不会在下次打开时被偷偷恢复。

## 常见问题

**为什么我的任务没有自动开始？**
如果开始时间已经到了、而程序当时没开着，重新打开后任务会显示“已过期”，不会自动开抢，需要你在任务里点“立即开始”。如果在开始时间之前重新打开，状态为“等待开始”的任务会自动恢复。

**“先抢第一志愿”是什么意思？**
打开时，每一轮只尝试清单里当前排第一的课；只有它选上了、已满员、时间冲突或已经选过，才会轮到下一门。关闭时，每轮会依次尝试清单里所有还没结束的课。

**一直提示“现在不是选课时间”怎么办？**
保留“失败后自动重试”时会继续按间隔重试，适合提前几秒开始等待选课窗口；想彻底停下就点任务里的“停止”。如果关闭自动重试，遇到“现在不是选课时间”或网络错误会停止任务并提示。

**为什么提示“已经有一个相同设置的任务在等待或进行中”？**
防止在确认页连点两次创建重复任务。等它结束、停止或删除后再创建。

**能同时抢多所学校的课吗？**
不能。GDUTgrabber 只对接广东工业大学教务系统（`jxfw.gdut.edu.cn`）和学校统一身份认证。

**会保存我的密码吗？存哪？**
只有你勾选“记住密码”并且系统有可用凭据保险箱时才保存，保存在系统保险箱里；程序数据目录里没有明文密码。选择不记住或系统没有保险箱时，密码只在本次运行内存中。日志里不会记录密码，也不会记录完整的登录请求地址。

**数据目录在哪？**
通过 `platformdirs` 的用户数据目录：Windows 一般在 `%LOCALAPPDATA%\GDUTgrabber`，macOS 在 `~/Library/Application Support/GDUTgrabber`，Linux 在 `~/.local/share/GDUTgrabber`。里面有 `state.json`、`tasks.json` 和 `logs/gdutgrabber.log`。**不会读取旧版 GDUTCourseGrabber 的 `account.json`/`grabber.json`**。

## 开发

需要 Python 3.14 和 [uv](https://github.com/astral-sh/uv)。

```bash
# 安装依赖（含打包工具）
uv sync --extra pack

# 从源码启动桌面应用
uv run gdutgrabber

# 运行测试
uv run pytest
```

Linux 上还需要系统依赖来编译/运行 PyGObject 3.54+ 与 WebKitGTK（构建环境可参考 [`.github/workflows/build.yml`](.github/workflows/build.yml) 里的 apt 列表）。

打包：

```bash
# 当前平台构建（Windows 还会生成 Inno Setup 安装版）
uv run python scripts/build.py

# 常用选项
uv run python scripts/build.py --skip-installer   # Windows 只出绿色 exe
uv run python scripts/build.py --print-version    # 打印 pyproject 中的版本
```

构建脚本、PyInstaller spec/hooks、图标生成脚本都在 `packaging/` 和 `scripts/` 下。GitHub Actions 在以下环境分别构建并上传产物：

- `windows-latest`（x64）
- `macos-26-intel`（x64）
- `ubuntu-24.04`（x64）

macOS arm64 使用独立的 `.github/workflows/macos-arm64.yml` 手动工作流（原因见上方 Apple Silicon 说明）。

推送 `v*` tag 时额外创建 GitHub Release 并上传三端产物与 `SHA256SUMS.txt`。

## 结构

```
src/gdutgrabber/
  api.py            pywebview JS 桥（只暴露契约里的公开方法）
  app.py            桌面窗口入口、单实例锁
  accounts.py       账号、会话、已选清单
  credentials.py    系统凭据保险箱
  eas.py            教务系统选课协议（适配 gduter-py）
  tasks.py          任务持久化与 asyncio 调度
  models.py / storage.py / errors.py / logging_setup.py / proxy.py
web/                原生 HTML/CSS/JS 四步向导界面
packaging/          PyInstaller spec、hooks、图标、Inno Setup 与 Linux 打包文件
scripts/            build.py、AppImage 脚本、测试/版本校验
tests/              pytest 测试（不访问网络、不读写真实钥匙串）
docs/               需求与前后端契约
```

更细的需求和 JS 桥契约见 [docs/requirements.md](docs/requirements.md) 与 [docs/api-contract.md](docs/api-contract.md)。

## 与上游的关系

GDUTgrabber 是 [GDUTMeow/gdut-course-grabber](https://github.com/GDUTMeow/gdut-course-grabber) 的独立二改版本（fork 自其 `dev` 分支），保留并依赖 [gduter-py](https://github.com/GDUTMeow/gduter-py) 完成统一身份认证与登录协议。

- 原项目作者及所有贡献者的版权与署名保留；原项目仍受 AGPL-3.0 约束。
- 本仓库重写了桌面应用层（pywebview + asyncio + 原生前端）和任务调度，保持独立的用户体验，不追求把整个重写反向合并回上游。
- 过程中发现的通用缺陷（例如 `NO_PROXY` 中含方括号 IPv6 导致 httpx 创建客户端崩溃、登录请求日志脱敏）会另行以小的、可独立审阅的 PR 提交给上游。

## 许可

本项目沿用原项目的 **GNU Affero General Public License v3.0（AGPL-3.0）**。详见 [LICENSE](LICENSE)。你可以自由使用、修改和再分发，但需要保留同样的开源许可与署名；通过网络提供服务时同样需要提供对应源码。
