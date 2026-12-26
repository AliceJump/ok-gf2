# MaaGF2Exilium 参考记录：日常模块

2026-10-02 最新对照见 [游戏业务与Maa完整识别链](GAMEPLAY_AND_MAA_CHAINS.md)。参考已更新到 `23cbf0d78c6f04490c2ff8bc3f8417a7b344f141`；用发行包已有 MaaFramework v5.12.3 的 Resource 实际加载源码 base/PC，确认字段继承及默认识别参数，没有创建控制器或执行游戏输入。下文 v2.7.2 清单和现场状态属于历史研究，不代表最新实现或今日账号。本轮优先补邮件状态内重试及自主循环入口重试，继续排除游戏队列已接管的任务。

2026-09-27 更新：新日常使用独立模块，只有“活动区确认完成 → 消耗体力”这一前置约束。当前源码增加可选“邮件与免费礼包”，位于活动物资与巡录之间，总开关默认关闭，不增加前置关系，并已按本机截图适配“静默突触·初篇”物资路线；详细既有模块契约见 [DAILY_MODULES.md](DAILY_MODULES.md)。旧 DailyTask 的模式与开关不再作为新入口。

Maa 来源于本次只读核对的 **v2.7.2**。下文 2026-09-20 的游戏调查、四段实现及 .4 交付保留为历史证据，后续茶区导航实证另行标注。游戏内完整 14 项列表、11 项启用状态见 [NATIVE_LOOP_COVERAGE.md](NATIVE_LOOP_COVERAGE.md)，本轮未修改这份历史表，也未因 Maa 更新而重跑原生队列。

业务继续使用 ok-script、Python 3.12 和 fork 的离线打包流程。Maa 的 JSON 管线用于理解状态和 PC 入口，不接入 MaaFramework 运行时，也不照抄其像素坐标、全部任务或消费设置。

## 固定来源与 PC 覆盖规则

| 项目 | 已核对内容 |
| --- | --- |
| 来源 | <https://github.com/DarkLingYun/MaaGF2Exilium> |
| 本地只读参考 | <MaaGF2Exilium> |
| 分支 / 提交 / 标签 | main / 895fc2a01b6ad45921159968d15259e4e7bd8829 / v2.7.2 |
| 作者日期 / 提交者日期 | 均为 2026-09-23 22:07:33 +08:00 |
| 本次查阅 / 工作树 | 2026-09-27 / 干净，只读，未操作游戏或读取 Maa 账号配置 |
| 历史比较基线 | 881dee8b516b35a93dc377297bc6983d7db3ad96；2026-09-20 查阅 |
| 下载包 | <MaaGF2Exilium>GUI-win-Release，公开 interface.version 为 v2.7.2 |
| 许可证 | MIT；Copyright (c) 2024 MaaXYZ |

assets/interface.json 注册 Adb 和 Win32，中文 PC 资源依次加载 resource/base 与 resource/resource_pc。PC 文件通常只覆盖同名节点的部分字段，必须与共享定义、interface 选项的 pipeline_override 一起合并理解。当前 PC 层有 28 份管线、48 个节点覆盖；18 个任务入口没有按控制器过滤，因此菜单可见不代表整条链都已验证 PC。参考控制器的 PrintWindow / SendMessageWithCursorPos 不构成本项目更换捕获或输入后端的依据。

下载包的 117 份管线 JSON 与源码逐文件比较一致（仅统一换行），interface 仅有打包用 version/url 差异；base 与 PC 的最大次数模板也分别字节一致。这个核对只证明参考资源版本一致，不是 Maa 的现场运行验收。

参考 README 的 PC 建议尺寸为 1280×720。本机记录包含 1918×1053 与 3838×2087 等尺寸，必须用当前画面确定区域。参考项目存在 PC 文件，只证明有对应实现，不能证明当前游戏版本和用户现场可用。

下面除 assets/interface.json 外，路径均相对于参考仓库的 assets/resource。

## v2.7.2 增量与本轮取舍

从历史基线到当前 HEAD 共新增 7 个提交，仅 8 个文件变化、116 行增加和 2 行删除，没有新增整套日常。实际变化如下：

| 变化 | 文件与节点 | 本轮处理 |
| --- | --- | --- |
| 静默突触·初篇（代理人） | assets/interface.json 的活动 case，覆盖 clickVersionActivityTagButton、switchVersionActivityChapter、selectResourceModeLevel、exitVersionActivityResourceSweep；新增 base/image/版本活动/静默突触初篇物资5.png | 已按本机页面完成适配；event-01 已由新源码模块实机完成已有3票自律、领奖、零票确认及回主页，并纳入已验证的 1.2.72.7 离线包 |
| 突触网络商店入口 | 同一 case 覆盖 enterVersionActivityItemExchange、selectExchangeType；新增 base/image/版本活动/突触网络.png | 不纳入邮件/免费礼包模块；商品、币种和数量须独立配置与核实 |
| PC 最大次数模板 | resource_pc/image/活动/最大次数按钮.png 原样移动到 resource_pc/image/公用按钮组件/最大次数按钮.png；setMaxResourceLevelSweepTimes 与 setMaxAutoBattleCountForBossFight 引用共享同名路径 | 修复 PC 模板覆盖，不是新增最大次数功能；本项目仍核实次数、费用与已有票数 |
| 循环助手入口返回 | base/pipeline/public/循环助手/循环助手.json 的 returnToHomePage 改为 [JumpBack]returnToHomePage | 原生循环范围内，仅记录修复，不新增手动替代链 |
| 委托等待与PC识别 | base/pipeline/public/ClaimRewardTasks/commission.json 的等待 1000→0；PC同路径新增 confirmEntrustedClaimPage 的 ROI | 委托已由游戏队列负责，本轮不移植整链 |
| 整备室识别ROI | base/pipeline/tasks/StartGame.json 的 StartGame_进入整备室 | 仅见美服 dark winter 选项接入该节点，不能宣称是国服 PC 通用修复 |

按 [本机 14 项循环覆盖](NATIVE_LOOP_COVERAGE.md) 排除重复项后，当前源码范围与后置候选如下。下表后三类是旧基线已有功能，不是 v2.7.2 新增：

| 范围 | 取舍与原因 |
| --- | --- |
| 邮件、每日与每周免费礼包 | 已新增 [SupplementalRewardTask](../../src/tasks/daily/SupplementalRewardTask.py)，复用 RewardMixin.collect_mail_rewards 与 [ShopRewardMixin](../../src/tasks/ShopRewardMixin.py)。总开关默认 False，三个子项各自配置；旧 DailyTask.shopping 保留原心愿单行为，新模块从不调用它或 buy_others |
| 调度/派遣、常规体力、实兵演习、每日要务、班组/尘烟、助战/祝福、契合度、日常委托 | 由原生队列负责，不因未选、失败或新增模块而补跑；邮件并不带入助战/祝福 |
| 情报补给、七日资源签到、限时十连签到 | 不在14项中，但本轮补充模块只收邮件和免费箱；public/PrepareDailyTasks/领取情报补给.json、领取七日签到资源.json、public/活动/七天签到限定十连.json 留为后续候选 |
| 活动页巡录、周常、预演、小游戏、仓库整理 | 本轮不扩范围。活动页巡录不同于主页远航；public/活动/活动巡录.json 包含固定坐标、宽泛确认及礼包自选，不能整链照搬。WeeklyTask 已有首领/峰值，未来应补结果验证，不重复新增战斗 |
| 商店兑换、心愿单、使用体力药水 | 不进入新模块；仅“购买/确认”或“最大”不是商品、价格和数量已核实的证明 |

新增模块的独立 JSON 不覆盖已有配置。历史日常的邮件、免费礼包或心愿单开关不会启用新总开关；升级仅缺 SupplementalRewardTask.json 时使用新默认值，不再读取退休的损坏 DailyTask.json。模块接入阶段的 `TestDaily*.py` 118 项与 `TestShopFlow.py` 41 项离线测试通过，覆盖32种模块选择、配置保护、支付拒绝、取消和旧商城兼容。商城同时补上原有商品混淆边界：同一确认区域出现其他礼包名时，即使总价为零也不借背景目标卡片授权购买。

[supplement-01](../../build/maa-port-20260927/supplement-01/result.json) 已由新模块验证邮件无待领并购买每日免费礼包，但多层奖励关闭后未确认回到礼包列表，结果为 incomplete、退出码2、20.5秒，运行中源码未变化。新增 ESC 收尾和入口重试源码已完成，`TestShop*.py` 共 80 项离线测试通过，每日首次多层奖励完整收尾尚无实机闭环证据。[shop-finish-03](../../build/maa-port-20260927/shop-finish-03/result.json) 的 [before](../../build/maa-port-20260927/shop-finish-03/before.png) 与 [after](../../build/maa-port-20260927/shop-finish-03/after.png) 均为游戏主页，全程没有点击或按键输入；未观察到奖励弹窗，因此为 incomplete、退出码2、23.25秒、source_changed=[]。本次没有执行 ESC 收尾，不能视作收尾修复失败证据，也不能标为成功。

[supplement-04](../../build/maa-port-20260927/supplement-04/result.json) 再次确认邮件无待领。北京时间13:30:20点击侧栏“品质甄选”(270,755)后，[after](../../build/maa-port-20260927/supplement-04/after.png) 仍是商城“精品推荐”首页；礼包标签等待耗尽，最终 incomplete、退出码2、19.938秒、source_changed=[]。这是商城入口首击未切页，尚未进入商品或奖励收尾。入口有限重试源码已完成：首击未切页后，只有当前帧不存在任何已知礼包页标签、侧栏“品质甄选”唯一存在，且无确认或奖励弹窗，才最多重试3次（初击1次加重试3次）；不重复发送 E，不点购买。80项回归包含新增3项入口测试：首击丢失后恢复、重试耗尽和弹窗遮罩下禁止点击背景入口。该历史失败保留，后续正常入口复测如下。

[supplement-05](../../build/maa-port-20260927/supplement-05/result.json) 已由当前 `SupplementalRewardTask` 完成邮件无待领、每日补给箱与周周乐补给箱已售罄状态核实，并[返回主页](../../build/maa-port-20260927/supplement-05/after.png)：**confirmed、退出码0、28.438秒、source_changed=[]**，没有重复购买。每周已售罄复查和该状态下的整模块现已通过；日志仅一次“品质甄选”点击，证明正常入口成功，未实机触发入口重试分支。每日首次多层领奖完整收尾、每周未领首次领取仍待刷新后验证，不由本次已售罄复查替代。

## 静默突触：当前源码与验证边界

参考主链是 base/pipeline/tasks/VersionActivityTask.json 与 public/VersionActivity/enterVersionActivityResourceSweep.json，再合并 PC 同路径和 interface 活动 case。Maa 通过章节 OCR、AF-1-5 的 OCR/模板、物资自律、最大次数和结算节点推进。本项目 [ActivitySupplyMixin](../../src/tasks/ActivitySupplyMixin.py) 已使用 2026-09-27 本机证据适配“静默突触·初篇”，保留旧 CF 活动的红星及黄色选中标记识别；不推断其他新活动或未开放章节也可运行。

本机保存截图位于 `build/maa-port-20260927`，均为 3838×2133：`inspect-123310.png` 主页、`123404` 总览、`123436` 初篇剧情模式、`123509` 物资列表、`123618` 已选 AF-1-5 详情、`123657` 初始自律准备、`123814` 最大次数准备。取证阶段最大值为次数3、消耗3、已有票3，随后取消，未消耗活动票。完整页面仅作本地证据；入库的模板、横条和最小 OCR 记录不含账号标识，来源与裁剪见 [素材说明](../../assets/images/activity_supply/README.md)。

| 条件 | 已落地行为与证据 |
| --- | --- |
| 主页入口 | 首横幅实际是“金秋臻礼”，目标“静默突触”位于第二行。改为按已验证活动名定位，允许空格和相邻两行 OCR；名字缺失、重复或配置不符即停止，不再盲点第一横幅 |
| 标题与章节 | 总览同时确认中央“静默突触”、活动时间、左下“静默突触·初篇”和“突触网络”后进入初篇；随后验证顶部章节标题，剧情模式只点右下“物资”，已在物资模式则继续。其他篇章不纳入支持 |
| 关卡编号与通关星 | 从当帧至少两个同前缀编号中选择最高已观察满星关卡，不固定选5。初篇识别 AF-1-n；真实 OCR 的“*** AF-1-4”仅去掉明确的三星装饰，仍须图像证明三星。新增本机白色多角三星模板，未沿用旧红色阈值 |
| 选中标记 | 每张已通关卡均有橙勾，不能作为选中依据。目标卡必须同时具有三白星、白色倒三角、金色顶线，以及该关卡名、挑战目标、自律和消耗1。未选卡为紫色顶线 |
| 同帧 OCR 回读 | 原生尺寸整页 OCR 漏主页目标横幅、剧情页物资按钮及详情消耗数字。同帧局部回读已验证补齐；已读到歧义、越界或不符数字时不借局部识别覆盖 |
| 自律准备与收尾 | 初始及最大准备页的旧按钮区域仍符合本机画面。ALL只点一次，连续两帧都须满足“次数=消耗=已有票数=初始目标”才确认，中间未知页或弹窗重置连续计数；购买/补票提示仍停止。确认后继续要求领奖、已识别侧栏关闭及两帧余额0 |

[旧活动测试](../../tests/TestActivitySupply.py) 34项与 [静默突触测试](../../tests/TestActivitySupplySynapse.py) 24项共58项全部通过，覆盖新旧星形、缺星、缺指针或金线、章节不符、横幅歧义、AF4装饰、最大次数变化与连续双帧。新测试保留真实全图OCR与裁剪OCR的区别；奖励和最终零票明确为模拟数据，不称作真实结算。另以原3838×2133截图及完整实际OCR记录进行了离线流程回放，到第二个最大值观察后的模拟确认边界成功，未发送游戏输入。

2026-09-27 北京时间13:06:45–13:07:12，[event-01](../../build/maa-port-20260927/event-01/result.json) 已实际调用新 `src.tasks.daily.EventSupplyTask.EventSupplyTask`，从主页进入静默突触初篇，选择 AF-1-5，核实最大次数/消耗/已有票数均为3后执行一次确认。实际领奖后关闭详情侧栏，两帧确认余额0并返回主页；runner 为 **confirmed、退出码0、29.969秒、source_changed=[]**，没有强制终止。对应[领奖截图](../../build/maa-port-20260927/event-01/screenshots/13-07-01.613_activity_supply_rewards_original.png)、[零票截图](../../build/maa-port-20260927/event-01/screenshots/13-07-05.571_activity_supply_zero_tickets_original.png)及[回主页截图](../../build/maa-port-20260927/event-01/after.png)均已核对。

这是静默突触新源码业务链首次正向实机成功，补齐了此前只到准备页回放的边界；它不证明其他活动/章节或整条一键日常均已通过。本次适配已纳入完成构建和验证的 **1.2.72.7**，见 [构建记录](../../packaging/BUILD_1.2.72.7.md)。

## 原生自主循环：代码能证明什么

| 来源 | 可核实内容 | 证据边界 |
| --- | --- | --- |
| assets/interface.json 中“循环助手” | 入口为“开始循环助手任务”，default_check 为 true；该任务没有逐项队列 options | 不列出游戏原生循环支持的完整任务，也没有用户当前选中清单 |
| base/pipeline/public/循环助手/循环助手.json | 从“委托”进入，确认“日活跃/每日订单”，再点“自主循环” | 这是参考项目的入口链，不是本机入口已通过的记录 |
| 同文件“退出循环任务排序” | 识别并点击“确认排序”后接启动 | 本项目保留用户排序，不因参考文件有该节点而主动改队列 |
| 同文件启动与运行节点 | “开始循环”→可选“确认”→模板“循环进行中”→OCR“循环结束” | 只判断整个循环的运行/结束，没有解析每项成功、失败或跳过 |
| 同文件“确认循环结束” | 确认后返回主页 | 没有奖励总额、任务数量或逐项结果校验 |
| resource_pc/pipeline/public/循环助手/循环助手.json | 入口覆盖为 DirectHit + ClickKey，虚拟键 65，即 A；结束沿用确认后回主页 | 快捷键依赖用户实际游戏设置，仍需现场验证 |

共享文件的启动/确认 timeout 为 6,000,000 毫秒，注释解释部分用户用循环打尘烟，因此可能耗时较长。这个参考超时值不能当成本项目应无限等待的理由；本项目循环须有明确总时限、状态推进检查和停止响应。

源代码中只有以下功能线索，不能据此列出本机已启用或已经完成的任务：

| 线索来源 | 源码表述 | 可以得出的结论 |
| --- | --- | --- |
| base/pipeline/public/PublicAreaDailyTasks/schedulingGains.json | “请使用官方循环助手领取情报储备” | Maa 建议把情报储备交给原生循环 |
| base/pipeline/public/SimulatedCombat/liveDrill.json | “请使用官方循环助手进行实兵演习战斗，此处仅领取奖励” | Maa 把演习战斗交给原生循环；该文件自身偏重领奖 |
| 循环助手 JSON 的超时注释 | 部分用户用循环助手打尘烟前线 | 存在这类使用意图；不是当前账号队列或胜利证明 |

Maa 源码没有原生队列完整能力表或结束摘要逐项解析。本轮已独立完成 [本机队列调查与运行记录](NATIVE_LOOP_COVERAGE.md)：启动前 14 项中 11 项启用，心智/决策未勾选、尘烟锁定；调查时未启动，随后 native-loop-01 实际启动一次并到结算。上、下两张结果截图覆盖全部 11 个启用项的实际奖励或已领取状态。这些是本机证据，不来自 Maa。首次 runner 因标题 OCR“循环结束_”未完成收尾，状态仍为 incomplete；随后 native-loop-finish-01 已从已有结算页确认并回主页，confirmed、退出码 0、6.046 秒，未再次启动。首次失败记录保留。

历史 1.2.72.4 的原生模式 run 曾由 auto_loop_basic_steps 限定为四段，尊重保存开关，其他旧支线记录“自主循环基础流程未包含（保留原选项）”；关闭原生模式保留旧完整调度。六项去重已由 auto_loop_manual_steps 接入配置说明、run 和单步 runner，相关 TestDailySequence 24 项、TestRewardFlows 47 项通过。原生模式无论旧手动开关、游戏内是否取消对应项、循环失败或返回 None，都不执行六项旧方法；只有关闭“自主循环”时才按原选项回退。旧“公共区/调度室”UI 已移除，手动调度不恢复。

一般情况下，只见到“循环结束”时，最多声明循环到达结束页，仍需逐项结果证据。本次虽已有 11 项结算，也没有逐次审计全部消耗和子奖励，更不能把完整列表未见的邮件、商城、活动补给、限时活动、探索、巡录、活动层称为覆盖或完成。

## 活动层：参考与本机差异

| 子流程 | 参考源 | 本项目采用的依据与限制 |
| --- | --- | --- |
| 茶歇一刻 | base/pipeline/tasks/活动层.json；base/pipeline/public/活动层/茶歇一刻.json；对应 PC 覆盖 | PC F 交互和菜单状态可参考。已用本机茶歇 0/1、今日已饮用及饮品加成取证；实际行走必须独立验证 |
| 美味烹调 | base/pipeline/public/活动层/美味烹调.json；对应 PC 覆盖 | 本机常规菜品菜单底部“每日首次免费”是说明，不能点击。真实顺序为下一步、邀请、确认邀请、动画、用餐效果、确认；不再假定餐食有 0/1 或追加未知确认 |
| 食品每日状态 | 本机 B 菜品档案及灰/蓝餐叉截图；不来自 Maa 素材 | FoodStatusMixin 只用正向增益证明已完成；无增益不等于可以消费。灰餐叉与免费菜单的首次流程仍待下一次日常重置验证 |
| 栽培与种植奖励 | 本机 2026-09-20 F2/栽培/前往/浇灌/种植奖励证据 | 该适配以本机截图为准。浇灌和施肥计数不同，不引入施肥或其他消耗 |
| 逸趣导算 | base/pipeline/public/活动层/逸趣导算.json；对应 PC 覆盖 | 使用 F2，并明确切回逸趣标签；领取、弹窗关闭与回主页分别验证 |

tea-menu-02 的源码 worker 已实际完成饮茶菜单；手动 probe065421/065611 已确认当日用餐；probe063629 显示浇灌成功及 1/1，probe063901 保留种植奖励处理后页面。文件路径与能证明的范围见 [DAILY_CHECKLIST.md](DAILY_CHECKLIST.md)。

历史 activity-layer-02 为 confirmed、退出码 0、59.156 秒，复查当天茶、饭、栽培、逸趣已完成并退出，不能替代首次正向分支。后续固定导航已纳入 .6：tea-corner-09 从已打开地图在后台行走到茶提示，meal-corner-04 前台整路到餐提示，tea-corner-10 使用含两轮容错的最终源码前台首轮成功。上述导航均未按 F 或吃喝；后台 M 仍可能无响应，建议前台运行。二轮加时只做离线模拟，首次免费餐饮/浇水仍需未清状态实测，详见 [DAILY_CHECKLIST.md](DAILY_CHECKLIST.md)。

## 活动物资与巡录：独立模块及历史证据

活动物资模式按当前票数自律、巡录领奖是独立模块。默认仍安排在循环后、巡录最后，中间新增可选邮件与免费礼包，但没有新增强制依赖。二者均不在本机原生 14 项列表中，须独立核对当前页面与结果。EventSupplyTask 与 PassRewardTask 提供新入口；DailyTask.activity 与 xunlu 保留历史诊断入口。以下数字来自2026-09-20：活动物资实际使用已有3票；巡录领前每日四项80/80、2/2、1/1、1/1，pass-daily-01完成四项领取。pass-complete-01停在免费预览，其后 [pass-complete-02](../../build/daily-live-20260920-d/runs/pass-complete-02/task/result.json) 为 confirmed、退出码0、25.609秒，核实每日已领、远航领取及回主页。该补丁纳入历史 .4，48项巡录测试也属当时记录，不能证明新活动或新一期已通过。

2026-09-27 的新模块 [pass-05](../../build/maa-port-20260927/pass-05/result.json) 为 **confirmed、退出码0、13.485秒、source_changed=[]**：当前每日四项0/80、0/2、0/1、0/1均未达成，正确继续核实远航无可领奖励并[回主页](../../build/maa-port-20260927/pass-05/after.png)。这证明 `PassRewardTask` 的每日未达成与远航无奖励分支通过，本轮没有实际领取巡录奖励；不能与历史 pass-complete-02 的实际领取混为一次运行。

活动参考索引为 base/pipeline/tasks/VersionActivityTask.json，巡录为 base/pipeline/public/ClaimRewardTasks/passSystem.json，具体字段必须重新读取并与 PC 覆盖、本机截图合并理解。目标为当前已有票数的最大数量自律，以及巡录每日行动后接远航现有奖励，不扩展额外票数、商店、挑战或历史旧领奖业务。验证记录统一写入 [DAILY_CHECKLIST.md](DAILY_CHECKLIST.md)。

## 保留的历史研究索引

下列文件曾用于旧独立方法的防空值、取消传播、资源验证和有界循环修复。原生模式依照 [本机覆盖映射](NATIVE_LOOP_COVERAGE.md) 跳过重复逻辑，手动模式暂保留其他旧方法作为回退；手动调度已删除，不因参考管线存在而恢复。这些文件不构成应追加执行的清单，也不代表对应独立代码已经真机通过。

| 历史代码范围 | Maa 来源 | 当前处理原则 |
| --- | --- | --- |
| 手动调度、派遣、资源生产 | base/pipeline/tasks/PublicAreaDailyTasks.json；public/PublicAreaDailyTasks/{dispatchCenter,schedulingGains,lounge}.json | 原生循环替代手动调度主链，不再扩展或恢复旧前置 |
| 免费礼包 | base/pipeline/public/PrepareDailyTasks/shop.json；对应 PC 覆盖 | “购买/确认”本身不是免费证据；独立方法只在当前确认页明确零价时可推进，图标含义未知就停止 |
| 心愿单兑换 | base/pipeline/public/BulkExchangeTasks/；PC 目录实际拼为 BlukExchangeTasks | 参考的“最大数量/购买”不是用户心愿单授权，不复制为全部购买 |
| 班组、尘烟 | base/pipeline/public/PrepareDailyTasks/PlatoonTasks.json | 本轮已交原生队列，不恢复手动链；历史废弃节点不能作为当前 PC 界面证据 |
| 通用战斗与扫荡 | base/pipeline/public/通用战斗.json；base/pipeline/tasks/AutoSweepBattle.json；对应 PC 覆盖 | 本轮已增加有限等待、胜败识别和消耗保护；不据此声称当前主链需要再打独立战斗 |
| 邮件、助战与祝福 | public/PrepareDailyTasks/getNewEmails.json；public/ClaimRewardTasks/{supportDollRewards,动态招募祝福}.json | 邮件复用 RewardMixin 接入可选补充模块；助战与祝福仍由原生循环处理，不能随邮件一起补跑 |
| 委托与巡录奖励 | public/ClaimRewardTasks/{commission,passSystem}.json | 委托已交原生循环；巡录第四段含每日行动及远航现有奖励。最新 pass-complete-02 已通过每日复查、远航领取及回主页，业务源码与 1.2.72.4 一致；不照搬参考的自选奖励或购买处理 |
| 活动、周常与扩展 | tasks/VersionActivityTask.json、tasks/SimulatedCombat.json 等 | 本轮只补当前活动物资的最大已有票数自律，其他周常与扩展后置，不因参考实现存在扩大范围 |

2026-09-20的旧活动物资已实际最大选择并消耗 3 票领奖；activity-supply-01 的侧栏收尾失败保留，activity-zero-01 零票复查 confirmed。巡录每日四勾、首次远航免费预览及最新领取回主页均来自本机实证：pass-complete-01 停预览时尚未发奖，pass-complete-02 才完成本轮远航领取，两次结果分开保留。详细 runner 状态见 [DAILY_CHECKLIST.md](DAILY_CHECKLIST.md)。

巡录新增素材来源：pass_claimed_check.png 取自 094702.722472Z 的 x=1680..1735、y=268..323，保存绿色圆勾 mask；pass_level_claimed_check.png 取自 093128.822028Z 的 x=817..856、y=476..515，使用更高亮度排除绿色道具底图。daily_ready/claimed OCR 和窄列回放分别来自 093142/094702；远航 ready/empty/confirm 来自 095326/093128/100757。测试只保留所需 OCR、状态列与控件局部，均为用户本机素材，不来自 Maa。

## 验证与许可

源码模拟测试、保存截图/OCR 回放、当天手动操作、单个 worker 成功和完整主链实测是不同层次。当前其他新增独立业务代码主要只有单测结果，不能标记全功能完成。旧 TestEnglish 仍有框架 API 兼容问题；不将针对性回归称为全仓全绿。

历史离线包 1.2.72.4 曾通过 499 项选定回归、独立依赖自检及 GUI 冒烟，62 份源码/app 哈希一致；pass-complete-02 与该包源码相同，不需为当时巡录重打包。当前已交付版本为 **1.2.72.7**，从干净提交 `7fd9ff1` 构建，包含固定导航、本轮邮件/免费礼包模块、商城修复、静默突触初篇适配和巡录未达成状态处理。24 个发现模式、34 个文件共 783 项预检通过；84 份源码/app/ZIP 文件哈希一致，18 份配置与 .6 原字节一致。GUI 运行 36 秒、检查总耗时 39.3 秒、启动器退出码 0、更新卡 null、子进程数 0，检查后配置未变化。见 [构建记录](../../packaging/BUILD_1.2.72.7.md) 和 [验证报告](../../build/package-1.2.72.7-verification.json)，默认下一版为 1.2.72.8。

交付验证不扩大游戏实测结论：商城入口重试分支、每日首次多层奖励收尾和每周未领首次领取仍待对应现场；pass-05 只通过每日未达成和远航无奖励分支，本轮没有实际领取巡录奖励。历史失败及完整主链边界保留在 [DAILY_CHECKLIST.md](DAILY_CHECKLIST.md)。

本轮改写参考流程时保留固定来源、节点路径和完整 MIT 原文，见 [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md) 与 [MaaGF2Exilium-LICENSE.txt](../../third_party/MaaGF2Exilium-LICENSE.txt)。

没有复制 MaaGF2Exilium 的截图、模板、OCR 模型或依赖目录。新增餐叉状态素材来自用户本机取证，与 Maa 素材分开说明。参考仓库的 MaaCommonAssets 子模块及 OCR 模型各有来源，不能仅凭主仓库 MIT 许可整体搬入本项目。
