<p align="center">
  <img
    src="icons/icon.png"
    alt="ok-gf2 game automation tool logo"
    width="256"
    height="256"
  />
</p>

<h1 align="center">ok-gf2</h1>

<p align="center">
  基于图像识别的《少女前线2：追放》（Girls' Frontline 2）PC 自动化工具，基于 <a href="https://github.com/ok-oldking/ok-script">ok-script 3.x</a> 与 <a href="https://github.com/ok-oldking/OnnxOCR">OnnxOCR (PP-OCRv6)</a> 开发，支持 1080p / 2K / 4K 多分辨率与后台截图运行。
  <br />
  An image-recognition-based automation tool for Girls' Frontline 2 (PC), built on <a href="https://github.com/ok-oldking/ok-script">ok-script 3.x</a> &amp; <a href="https://github.com/ok-oldking/OnnxOCR">OnnxOCR</a>, supporting 1080p / 2K / 4K displays and modular daily/weekly automation.
</p>

<p align="center"><i>完全通过模拟 Windows 键鼠与窗口画面识别交互，无内存读取、无游戏文件修改</i></p>

<div align="center">

![平台](https://img.shields.io/badge/platform-Windows-blue)
[![GitHub release](https://img.shields.io/github/v/release/alicejump/ok-gf2)](https://github.com/alicejump/ok-gf2/releases)
[![总下载量](https://img.shields.io/github/downloads/alicejump/ok-gf2/total)](https://github.com/alicejump/ok-gf2/releases)
[![Ask DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/AliceJump/ok-gf2)

</div>

---

## ⚠️ 免责声明

本软件为外部辅助工具，旨在自动化《少女前线2：追放》的部分重复性日常流程。它完全通过常规用户界面截图与模拟键鼠与游戏交互，不会破坏游戏平衡或提供不公平优势，也绝不会读取内存或修改任何游戏文件与数据。

本软件开源、免费，仅供个人学习与交流使用，请勿用于任何商业或营利性目的。因使用本软件而产生的任何问题，均与本项目及开发者无关。

**使用本软件即表示您已阅读、理解并同意以上声明，并自愿承担一切潜在风险。**

---

## ✨ 新版 v2 架构亮点

相比早期单文件日常脚本，新版基于 **`ok-script 3.x` + `ok-pyside-minimal` + `onnxocr-ppocrv6` + `openvino-minimal`** 完成了全面重构：

- **模块化「一键日常」体系**：将原有耦合的日常拆分为 8 个可独立开关、可单独运行、互不污染配置的一级日常模块，并内置**已保存账号列表自动遍历切换**（支持上下拖拽翻页，位于「一键日常」末尾，默认开启）。
- **原生「游戏自主循环」协作**：沿用游戏内置的保存队列完成常规副本/竞技场/班组等流程，不再与游戏新版本循环机制冲突；支持中途恢复与完成状态核验。
- **4K / 高分屏深度适配**：新增 `onnxocr` 检测下采样 `cv2.INTER_AREA` 抗锯齿启动补丁，根治 4K 图像缩放引起的细笔画漏检与图标粘连；统一采用“区域 + 非汉字图标容忍 + 关键词 + 语义黑名单”匹配策略，大幅降低误停。
- **零硬编码活动与委托直达**：
  - **通用限时活动签到**：不依赖活动名称，自动翻页扫描竖排签到列表与横排发光签到卡片，异常仅告警跳过不阻断主流程。
  - **统一周常任务（委托 → 周期订单）**：整合**商店心愿单购买 + 首领挑战 + 峰值推定**，支持按星期（默认周一，凌晨 05:00 切周）每账号每子项独立记录；放弃易受主页背景影响的模拟作战轮播，直接走 `委托 → 周期订单` 读状态并直达。
- **活动区完整闭环**：支持靠墙稳健导航、多行堆叠交互列表切换（防活动家具抢占 `[F]`）、茶歇/烹调对话防呆跳过、**成熟花朵前往收获 + 自动重种 + 浇水 + 种植奖励**全自动闭环，以及逸趣导算领奖。
- **官网/社区纯 HTTP 接口签到**：保留并模块化上游 `#160`/`#163` 散爆官网与社区 API，直填官服手机号/邮箱与明文密码即可自动完成月度每日签到、限时签到、每日积分任务与可选积分兑换，支持多账号配置且无需打开浏览器。
- **严格安全防线与无头友好**：默认强制 `zh_CN` 语言避免无头运行 OCR 词库中翻英倒置；所有消费/充值/坍塌晶条确认窗严格拦截；自带 34 组 2,230+ 项离线单元测试覆盖。

---

## 🖥️ 界面预览

### 1. 「一键日常」主控与模块化任务列表

左侧「日常」分组展示主任务及独立子模块；右侧按顺序开关各个模块，末尾可控制 **自动切换账号**（自动遍历登录列表中全部已保存 PC 账号，支持拖拽翻页并校验 UID 变化）。

<p align="center">
  <img src="docs/images/gui-daily-routine.png" alt="一键日常主界面与模块列表" width="960" />
</p>

### 2. 「周常任务」统一周期调度

整合易物所 6 大商店心愿单一键购买、首领挑战自律与峰值推定周期报酬；在「一键日常」中按配置星期每周每账号各子项仅执行一次，单独点击「运行任务」时则立即执行所选项目。

<p align="center">
  <img src="docs/images/gui-weekly-task.png" alt="周常任务配置界面" width="960" />
</p>

### 3. 「邮件与免费礼包」（含助战奖励）

整合邮件领取、个人信息页助战人形奖励及商城每日/每周免费补给箱，仅在明确免费或零价时领取。

<p align="center">
  <img src="docs/images/gui-supplemental-rewards.png" alt="邮件与免费礼包配置界面" width="960" />
</p>

---

## 🎮 核心模块一览

### 日常模块（可由「一键日常」按序编排，也可单模块直接运行）

| 顺序 | 模块名 | 默认 | 说明 |
| :---: | --- | :---: | --- |
| 1 | **限时活动签到** (`EventRewardTask`) | 开启 | 自动扫描活动面板中所有常规限时签到（竖排 `01`–`14` 列表与横排发光多日卡片）；单活动异常或弹窗仅记警告并跳过，绝不阻塞后续日常。 |
| 2 | **周常任务** (`WeeklyTask`) | 开启 | 含 `执行日期`（周一–周日，默认周一，05:00 切周）与三项子开关：**商店心愿单购买**（易物所 6 大商店，拒绝付费晶条弹窗）、**首领挑战**（经 `委托 → 周期订单` 查余量，0 权限直接跳过，有余量直达自律）、**峰值推定**（经 `委托 → 周期订单` 严格点上卡片 `前往` 领周期报酬，绝不误入极限峰值）。 |
| 3 | **活动区日常** (`ActivityAreaTask`) | 开启 | 一次进入活动区依次完成 **茶歇一刻**、**美味烹调**、**栽培与浇水**（含花朵 90/90 成熟前往花盆收获、自动重种、浇水与种植奖励检查）、**逸趣奖励**；兼容多行堆叠 `[F]` 交互列表，失败自动就地补做未完成小项。 |
| 4 | **游戏自主循环** (`NativeLoopTask`) | 开启 | 在活动区完成后启动，沿用游戏内已保存队列执行常规玩法，支持进度监控与意外中断恢复。 |
| 5 | **活动物资** (`EventSupplyTask`) | 开启 | 自动从主页「限时开启」识别开启中的活动与关卡（支持可选 `活动名称关键词` 与 `未通关关卡自动挑战` 开关），仅使用已有票券最大次数自律，不购买额外票券。 |
| 6 | **社区与官网签到** (`CommunityTask`) | 关闭 | 纯 HTTP 接口直连散爆官网与社区，自动完成月度每日签到、限时签到、社区每日积分任务与可选积分兑换（发至游戏邮箱）；支持单账号与多行 `更多账号`，整轮日常仅运行一次且不阻塞游戏流程。 |
| 7 | **邮件与免费礼包** (`SupplementalRewardTask`) | 关闭 | 按需领取 **邮件**（最多尝试 3 次无响应跳过）、**助战奖励**（个人信息页收益为 0 自动跳过）、**每日免费礼包** 与 **每周免费礼包**。 |
| 8 | **巡录领奖** (`PassRewardTask`) | 开启 | 最后执行，领取沿途行动与远航巡录奖励；支持配置 `标准武器自选` 与 `远行守护自选`；前序核心日常均未完成时暂不空查。 |
| 控制 | **自动切换账号** | 开启 | 位于「一键日常」末尾，当前账号确认安全回导航后自动登出并遍历登录列表内的其余已保存 PC 账号（支持上下拖拽翻页并校验 UID 变更），无新账号时自动结束。 |

### 其他任务

- **推图 (`ClearMapTask`)**：统一坐标尺度的自动地图推进与清图。
- **诊断 (`DiagnosisTask`)** / **测试启动游戏 (`TestStartGame`)**：环境与截图识别自检。

---

## ⚙️ 运行要求与推荐设置

- **操作系统**：Windows 10 / 11（64 位）
- **客户端**：国服 PC 版《少女前线2：追放》（`GF2_Exilium.exe`）
- **分辨率**：支持 16:9 及常见宽屏分辨率（最低 `1280×720`，已实测 `1080p`、`2K` 与 `4K 3838×2133`）
- **帧率**：推荐 60～120 FPS
- **语言**：简体中文（默认 `zh_CN`）
- **显示**：建议关闭 Windows 自动 HDR（可使用 RTX HDR）
- **运行权限**：建议管理员权限运行（源码运行与游戏窗口自动化必需）
- **安装路径**：请放在纯英文路径下，并按需加入杀毒软件/Windows Defender 白名单
- **游戏内设置**：开启 **设置 → 其他 → 自动战斗设置（全局自动战斗）**，并在游戏内提前配置好「自主循环」队列

---

## 📥 下载与安装

### 上游发布渠道

* **[GitHub Releases](https://github.com/alicejump/ok-gf2/releases)**（请下载打包压缩包，而不是 `Source Code`）
* **[Mirror酱](https://mirrorchyan.com/zh/projects?rid=okgf2&source=okgf2readme)**
* **[夸克网盘](https://pan.quark.cn/s/a1052cec4d13)**

### 从源码运行（Python 3.12）

```powershell
# 1. 克隆仓库与子模块
git clone --recursive https://github.com/alicejump/ok-gf2.git
cd ok-gf2

# 2. 创建并安装依赖（推荐 uv 或 pip，仅支持 Python 3.12）
uv sync
# 或使用 pip：
# python -m venv .venv
# .\.venv\Scripts\pip.exe install -r requirements.txt

# 3. 在管理员 PowerShell 中启动 GUI
.\.venv\Scripts\python.exe main.py
```

### 本地离线打包（生成独立便携包 + NSIS 安装程序）

支持将当前源码直接构建为自包含 Windows 便携目录、ZIP 与安装程序（内置独立运行时、OpenVINO 与 PP-OCRv6 模型），详见 [本地离线打包说明](packaging/README.md)：

```powershell
.\local_build.ps1 -Version 2.0.0.12
```

### 命令行参数

```powershell
# 启动后自动执行第 1 个任务（一键日常），完成后自动退出
ok-gf2.exe -t 1 -e
```

---

## 🧪 开发调试与测试

本项目包含 34 组 2,230+ 项无游戏 I/O 离线单元测试（覆盖活动区导航/栽培/餐饮、4K OCR 补丁、限时签到、周常委托周期订单、官网/社区签到 API、邮件/助战/免费礼包、巡录领奖、多账号列表切换与配置迁移）：

```powershell
# 运行全套测试
.\run_tests.ps1

# 或运行单个测试模块
.\.venv\Scripts\python.exe -m unittest tests/TestWeeklyRewardFlows.py
```

### 开发者文档

| 文档 | 说明 |
| --- | --- |
| [本地离线打包](packaging/README.md) | 构建独立安装包、便携包与原生启动器 |
| [开发指南 (DEVELOPMENT.md)](docs/dev/DEVELOPMENT.md) | 架构总览、目录结构、开发与测试流程 |
| [API 参考 (API.md)](docs/dev/API.md) | `BaseGfTask`、Mixin 与坐标封装说明 |
| [日常模块设计 (DAILY_MODULES.md)](docs/dev/DAILY_MODULES.md) | 模块化日常编排、依赖与恢复契约 |
| [i18n 与 OCR 配置流程](docs/dev/i18n_OCR配置流程.md) | 语言包、OCR 识别与错字容错机制 |
| [键盘操作体系](docs/dev/键盘操作体系.md) | 热键映射与安全按键封装 |

---

## 💬 交流与反馈

* **QQ 交流群**：`1033950808`（入群答案：`老王同学OK`）

本项目基于 [ok-script](https://github.com/ok-oldking/ok-script) 框架开发，欢迎参与讨论与贡献。

## ❤️ 赞助与致谢

### 赞助商 (Sponsors)

[![爱发电](https://img.shields.io/badge/爱发电-赞助-blue?style=flat-square)](https://afdian.com/a/AliceJump)
[![爱发电](https://img.shields.io/badge/爱发电-赞助-blue?style=flat-square)](https://afdian.com/a/ok-oldking)
[![Patreon](https://img.shields.io/badge/Patreon-支持-orange?style=flat-square)](https://patreon.com/ok_oldking)
[![PayPal](https://img.shields.io/badge/PayPal-捐赠-blue?style=flat-square)](https://www.paypal.com/ncp/payment/JWQBH7JZKNGCQ)

### 致谢

* [ok-oldking/ok-script](https://github.com/ok-oldking/ok-script)
* [ok-oldking/OnnxOCR](https://github.com/ok-oldking/OnnxOCR)
* [DarkLingYun/MaaGF2Exilium](https://github.com/DarkLingYun/MaaGF2Exilium)（部分 PC 识别思路与参考模板，见 `THIRD_PARTY_NOTICES.md`）
