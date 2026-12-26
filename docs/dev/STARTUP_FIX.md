# 启动器反复出现：根因与修复

后续本 fork 已增加[独立离线打包流程](../../packaging/README.md)：原生启动入口直接执行包内 Python，并通过 `OK_GF2_LOCAL_PACKAGE=1` 关闭应用内更新控件。本文保留原协议故障的诊断和兼容补丁记录；新离线包不依赖旧启动器。

## 已确认的故障链

2026-09-12 的原安装版日志显示，问题发生在 **ok-gf2 自身的更新检查**，尚未进入少女前线 2 的日常任务。

```mermaid
flowchart TD
    A[ok-gf2 主界面打开] --> B[30 秒后查询可更新版本]
    B --> C[pyappify Python SDK 调用启动器管理接口]
    C --> D[旧启动器不认识管理参数]
    D --> E[启动 main.py 并透传 --get-version-list]
    E --> F[第二实例争用互斥锁并结束原实例]
    F --> A
```

本次诊断依据：

- `<legacy-ok-gf2>\logs\app.2026-09-12` 第 132 行：启动器版本为 `1.1.6`。
- 同文件第 310 行：启动器将 `--get-version-list ... --response-file ...` 传给 `working\main.py`。
- 同文件第 322 行：第二实例记录 `Terminating stuck previous instance`。
- `<legacy-ok-gf2>\data\apps\ok-gf2\working\logs\ok-script.log`：反复出现 `schedule pyappify update check in 30000ms`、`calling pyappify.get_version_list`。

`Kill Launcher After Start` 是主界面打开后关闭启动器的选项；仅关闭它不能修正接口不兼容。启动器设置中的 `AUTO_UPDATE` 与主界面的 30 秒更新检查也不是同一个开关。

## 协议版本依据

Python 依赖 `pyappify==1.0.9` 和启动器 EXE 有独立的版本号，不能相互替代。

- [启动器 v1.1.14 源码](https://github.com/ok-oldking/pyappify/blob/v1.1.14/src-tauri/src/lib.rs) 尚无 `--get-version-list` / `--response-file` 协议。
- [启动器 v1.1.15 源码](https://github.com/ok-oldking/pyappify/blob/v1.1.15/src-tauri/src/lib.rs#L87) 增加管理参数解析、JSON 响应与 CLI 分派。

因此本补丁要求启动器报告稳定版本 `1.1.15` 或以上。未知、缺失、旧版和未经验证的预发布版本不执行应用内更新调用。源码直接启动时没有启动器版本，也适用此限制。正常运行和游戏任务不依赖此接口。

## 修复位置

- [`src/launcher_compat.py`](../../src/launcher_compat.py)：独立于框架和 Qt 的启动兼容层。
- 四个启动入口在导入 `ok` / `src.config` 前调用 `prepare_startup()`。
- 管理参数误入入口时返回退出码 `2`；如提供响应文件，以独占创建方式写入 JSON 错误，避免 SDK 长时间等待。写入失败仍退出，不启动 GUI，不争用应用互斥锁。
- 不兼容环境中的版本查询、查询别名和版本更新 API 立即返回明确错误，阻止它们创建启动器进程。兼容启动器保留原 API。
- 普通启动、调试模式、DirectML 入口以及 `-t` / `-e` / `.okscript` 参数保留原行为。DirectML 的旧依赖和其他历史问题不属于本补丁的已验证范围。

补丁在 fork 中维护，不改 `.venv` 或原安装版的框架文件。当前离线构建按白名单复制 `src`，兼容层会随业务代码进入新包；旧 `deploy.txt` 发布链已移除。

## 本地运行与验证

在 fork 根目录使用独立环境运行。曾因缺少 `configs/launcher.json` 而报错的旧根目录 EXE 已移除；现在根目录的 `ok-gf2.lnk` 用于打开打包版，源码开发仍使用：

```powershell
Set-Location '<repo-root>'
.\.venv\Scripts\python.exe main.py
# 需要更详细日志时使用 main_debug.py；调试模式可能处理模板素材。
```

PC 游戏交互的管理员权限要求见 README。当前环境的基线是 Python 3.12 和 `requirements.txt`；不要使用系统默认的 Python 3.14，也不要把依赖安装到原打包版环境。

启动回归测试不需要游戏或 GUI，且不会执行更新：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p TestLauncherCompat.py -v
```

覆盖旧/新/未知启动器、SDK 与 EXE 版本区分、普通任务参数、四个入口误入管理参数、响应文件异常及不覆盖已有文件。入口测试使用 `python -S` 子进程，确认未安装框架也能在导入前退出。

真实 SDK 和 Qt 更新卡的集成回归：

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -p TestLauncherUpdateCard.py -v
```

2026-09-12 本机验证结果：

- Python 3.12.13 独立 `.venv` 已建立，按当前 `requirements.txt` 和 `requirements-dev.txt` 安装；`uv pip check` 检查 36 个包全部兼容。
- `TestLauncherCompat` 11 项通过，`TestLauncherUpdateCard` 2 项通过，共 13 项。集成测试经过真实 Qt 后台更新线程与 SDK，确认旧/未知启动器不调用 `Popen`，兼容版本保留协议请求。
- 通过 `main.py` 进行完整应用的 Qt 离屏启动检查，模拟启动器版本 `1.1.6`，使用单独测试配置、禁用游戏进程启动，并监测子进程创建。运行 36.7 秒，实际触发 30 秒更新检查，显示兼容性错误，子进程创建次数为 0，正常退出。临时检查脚本和日志保存在本机忽略目录 `.venv/startup_smoke.py`、`.venv/startup-smoke.log`。
- 源码配置、`DailyTask`、`WeeklyTask` 导入成功；`git diff --check` 通过。

上述结果验证了启动循环的两处阻断，不代表所有截图测试、DirectML 环境或真实游戏任务已通过。此次没有启动游戏，也没有执行日常。

人工验收时，打开 fork 的主界面，等待超过 30 秒并尝试一次“检查更新”：旧启动器环境应显示兼容性错误，不能再生成启动器或第二个应用实例。退出应正常。该验收不需要执行日常任务。

本修复没有部署到 `<legacy-ok-gf2>`；继续打开原安装版 EXE 仍会使用原代码。自己的安装包和自动更新渠道需单独配置。GUI 启动验证也不能替代游戏抓帧、输入或整条日常的验收。
