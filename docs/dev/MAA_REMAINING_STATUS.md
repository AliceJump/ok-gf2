# Maa 剩余功能与本轮源码状态

核对日期：2026-10-03（Asia/Shanghai）。本页是仓库开发盘点，不是游戏执行记录，也不是“全部 Maa 功能已移植”的声明。本轮新增和改写已随 **1.2.72.28 打包并完成包验收，尚未实机验证**；离线与启动检查不能扩大为真实领取、自律或切号成功。

## 来源与口径

- ok-gf2 开发根为 `<repo-root>`；入口以 [src/config.py](../../src/config.py) 注册任务及 [DailyRoutineTask.py](../../src/tasks/daily/DailyRoutineTask.py) 为准。旧 `DailyTask.py` 方法存在，不等于当前一键日常会执行它。
- Maa 只读参考为 `<MaaGF2Exilium>`，本次核对 HEAD 为 `23cbf0d78c6f04490c2ff8bc3f8417a7b344f141`。下文 `base/...`、`resource_pc/...` 均相对于其 `assets/resource/`；任务与选项在 `assets/interface.json`。
- 实际中文 PC 资源按 `base → resource_pc` 加载，再应用所选 `pipeline_override`。还需读取 `base/default_pipeline.json` 和共享节点；仅查看任务名或 base 文件不构成完整链路核对。2026-10-02 用 MaaFramework 5.12.3 解析的证据见 `build/maa-review-20261002/effective-pipeline.json`，该历史导出没有代替本次用户选项。
- 既有完整研究见 [GAMEPLAY_AND_MAA_CHAINS.md](GAMEPLAY_AND_MAA_CHAINS.md)、[MAA_PORTING.md](MAA_PORTING.md)；循环能力证据见 [NATIVE_LOOP_COVERAGE.md](NATIVE_LOOP_COVERAGE.md)。历史文档中的“后续候选”“本轮不做”按当时范围理解，本页记录此次新增范围，不改写旧实机结论。
- “源码新增/改写”仅指有当前实现及离线检查入口；“未接入”可能仍有旧方法；“待适配”需要当前版本 PC 页面及结果证据。本文不保存账号、凭据或今日完成状态。

## 本轮已经进入源码的具体范围

| 项目 | 当前入口及实际行为 | Maa 参考入口与文件 | 明确边界 |
| --- | --- | --- | --- |
| 情报补给 | [EventRewardTask](../../src/tasks/daily/EventRewardTask.py) 的“情报补给” → [EventRewardMixin.collect_event_reward](../../src/tasks/EventRewardMixin.py)；活动列表定位“情报补给”，领取当前已有奖励并检查反馈 | `领取情报补给`；`base/pipeline/public/PrepareDailyTasks/领取情报补给.json` | 领取体力类赠品不等于使用体力药水；放在循环前，未扩展购买或恢复资源 |
| 七日资源补给 | 同模块“七日资源补给”；识别“战前补给／超心选速递”并补领 | `领取七日签到资源`；`base/pipeline/public/PrepareDailyTasks/领取七日签到资源.json` | 仅这组入口，不代表所有未来七日活动名称均适配 |
| 七天签到赠送 | 同模块“七天签到赠送”；参考日历页签与专访许可模板，领取赠品 | `开始七天签到限定十连任务`；`base/pipeline/public/活动/七天签到限定十连.json`；PC 图像见 `resource_pc/image/活动/七天签到活动/` | 名称含“十连”指赠送招募资源，代码不执行十次招募 |
| 庆典十连赠送 | 同模块“庆典十连赠送”；定位“庆典豪礼”，识别领取控件及结果 | `开始一次性领取十连任务`；`base/pipeline/public/活动/一次性领取十连.json`；由 `base/pipeline/tasks/活动.json` 调用 | Maa 该子链没有同名独立 interface 开关；ok 本次为其提供独立选项，不推广为所有庆典活动 |
| 活动巡录奖励 | 同模块“活动巡录奖励”；活动页选定具体巡录 → 任务点数 → 奖励页 → 已有奖励与自选箱 | `开始活动巡录任务`；`base/pipeline/public/活动/活动巡录.json` | 与主页“远航巡录”不同；复用 [PassRewardMixin](../../src/tasks/PassRewardMixin.py) / [PassChoiceRewardMixin](../../src/tasks/PassChoiceRewardMixin.py) 的受限领奖与自选逻辑，不解锁付费档、不保证任意巡录皮肤 |
| 边界推进采集 | [BoundaryRewardTask](../../src/tasks/daily/BoundaryRewardTask.py) → [BoundaryRewardMixin.collect_boundary_rewards](../../src/tasks/BoundaryRewardMixin.py)；限时开启 → 边界推进 → 晶源采集，领取并复查；“一键派遣”单独选择 | `边界推进委托领取`；`base/pipeline/public/PrepareDailyTasks/BoundaryAdvance.json`；PC 覆盖实际位于 `resource_pc/pipeline/public/BoundaryAdvance/BoundaryAdvance.json` | [BoundaryRecognition.py](../../src/tasks/BoundaryRecognition.py) 区分可领/不可领 PC 模板；不进入域限突破战斗、不自动改队伍；不是整个“探索”玩法移植 |
| 首领挑战自律 | [WeeklyTask](../../src/tasks/WeeklyTask.py) 的“首领挑战” → [WeeklyRewardMixin.boss_fast](../../src/tasks/WeeklyRewardMixin.py)；常规挑战使用已有权限，核对最大次数与消耗，提交后核对结果和剩余权限 | `开始首领挑战任务`；`base/pipeline/public/SimulatedCombat/bossChallenge.json` 与 `resource_pc/pipeline/public/SimulatedCombat/bossChallenge.json` | 改写已有周常方法，不是新建第二套首领战斗；不补充权限、不购买资源、不把只点击确认算成功 |
| 峰值周期报酬 | `WeeklyTask` 的“峰值推定” → `WeeklyRewardMixin.peak_estimate_tion`；处理首次报酬弹窗或主动打开周期报酬，领取并复查 | `开始峰值推定任务`；`base/pipeline/public/SimulatedCombat/peakValueAssessment.json` 与 PC 同路径覆盖 | 当前选项不再暗含极限峰值战斗；“进入常规峰值／新周期开启”是领奖导航，不等于完成峰值战斗或提高分数 |

五类活动共用 `base/pipeline/public/活动/活动选择.json`，其 PC 列表滑动覆盖在 `resource_pc/pipeline/public/活动/活动选择.json`。Maa 源模板的来源和使用范围分别记录在 [event_rewards/README.md](../../assets/images/event_rewards/README.md)、[boundary_rewards/README.md](../../assets/images/boundary_rewards/README.md)、[weekly_rewards/README.md](../../assets/images/weekly_rewards/README.md)；模板存在不代表本机现场通过。

本轮两项新日常总开关“限时活动补领”“边界推进采集”默认关闭；五个限时子项和“一键派遣”也默认关闭，见 [defaults.py](../../src/tasks/daily/defaults.py)。仅开启限时总模块而不选择子项会报告未完成，不冒充已做了一个前序模块。所选模块的顺序为：活动区 → 限时活动补领 → 自主循环 → 活动物资 → 边界采集 → 邮件与免费礼包 → 巡录。周常仍是独立 `WeeklyTask`，没有塞进每日主链。

新增回归入口是 `tests/TestEventRewardFlows.py`、`TestEventRewardPass.py`、`TestEventRewardTemplates.py`、`TestBoundaryRewards.py`、`TestWeeklyRewardFlows.py`、`TestWeeklyRewardTemplate.py` 和 `TestDailyExtendedModules.py`；配置与任务布局还由现有 `TestDaily*.py` 检查。

本轮最终离线报告 [extensions-final-review-20261003.json](../../build/extensions-final-review-20261003.json) 为 `passed`：31组基线预检1512项通过；评审补修后边界19项、活动41项、日常169项、周常53项，共282项受影响测试通过。282项与基线有重叠，**不相加为总测试数**。补修包括边界模态前景否决与终态连续计数重置、限时模块空子项返回未完成且不解锁后续巡录、周常连续帧/截止时间检查和有效 PC ROI。上述报告记录源码阶段，故 `new_package_built=false`；后续已随 **1.2.72.28** 完成新包验收并切换入口，见 [交付记录](../../packaging/BUILD_1.2.72.28.md)。仍无新增业务实机成功证据。

## 已有功能与自主循环去重

基础活动层、活动物资、邮件/免费礼包、主页巡录已有独立源码模块：`src/tasks/daily/ActivityAreaTask.py`、`EventSupplyTask.py`、`SupplementalRewardTask.py`、`PassRewardTask.py`。本轮补项不代表重做这些完整大类；各自的旧实机范围、皮肤和首次领奖限制仍见既有研究与交付记录。浇花来自本机自有链，Maa `organizeStoreroom/flower.json` 是生长数据拆解，不能当作浇花参考。

历史本机循环完整列表有 14 项：调度室、心智勘测、决策构象、定向精研、深度搜索、军备解析、标准同调、实兵演习、每日要务、尘烟前线、班组奖励、好友祝福、契合度提升、日常委托。该表证明当时游戏能力，不证明当前账号已启用、已解锁或今日已完成。

| Maa 独立链/选项 | 当前处理 | 参考位置 |
| --- | --- | --- |
| 调度室派遣、调度收益、访问休息室 | 默认沿用游戏保存的调度与契合度队列，不恢复额外手动日常 | `base/pipeline/public/PublicAreaDailyTasks/dispatchCenter.json`、`schedulingGains.json`、`lounge.json`；休息室有 PC 同路径覆盖 |
| 补给作战、心智勘测 | 游戏队列处理所选常规养成；不因为 Maa 能选本、次数或转录序体而重配 | `base/pipeline/tasks/AutoSweepBattle.json`、`tasks/MindSurveyTask.json`、`public/MindSurveyTask/mindSurvey.json`；补给作战有 PC `tasks/AutoSweepBattle.json` |
| 实兵演习、每日订单、班组奖励 | 不在周常或补领模块重复执行；Maa 演习链自身也提示战斗交原生循环 | `base/pipeline/public/SimulatedCombat/liveDrill.json`、`public/ClaimRewardTasks/commission.json`、`public/PrepareDailyTasks/PlatoonTasks.json` |
| 助战奖励、动态祝福 | 默认随队列；现有 [RewardTask](../../src/tasks/RewardTask.py) 仍保留明确单独选择的入口，不由新日常自动补跑 | `base/pipeline/public/ClaimRewardTasks/supportDollRewards.json`、`动态招募祝福.json` 及 PC 同路径；ok 实现在 [RewardMixin](../../src/tasks/RewardMixin.py) |
| 循环入口与监控 | [NativeLoopTask](../../src/tasks/daily/NativeLoopTask.py) / [NativeLoopMixin](../../src/tasks/NativeLoopMixin.py) 已维护，不按 Maa 的独立选项展开重做 | `base/pipeline/public/循环助手/循环助手.json` 及 PC 同路径 |

没有本次明确补做指令时，未勾选、未解锁、循环失败均不自动触发独立替代任务；用户新的具体指令优先，需先确定项目、资源和去重边界。循环尚未确认结束时不能让补领或周常抢页面。Maa 的 `max_hit`、有序 `next`、`JumpBack` 不是游戏完成证据。

## 尚未实现或未接入当前模块的独立功能

### 奖励与赠品

| 项目 | Maa 入口与准确位置 | 当前状态与后续边界 |
| --- | --- | --- |
| 暗香赠礼、铁玫瑰/火玫瑰自选、信息核领取 | `开始暗香赠礼任务`；`base/pipeline/public/活动/暗香赠礼.json`；interface 中铁玫瑰/火玫瑰是奖励选择覆盖 | 不在五类补领中；包含选奖励与批量使用次数，须分别验证道具目标、数量和领取结果，不能套普通“领取” |
| 艾莫号许愿池已有奖励 | `开始艾莫号许愿池任务`；`base/pipeline/public/活动/艾莫号许愿池.json` | 未接入。Maa 此文件有“领取奖励”链；不从活动名称推导应替用户许愿、抽取或付费 |
| 险境挖掘线索、单格与连线奖励 | `开始险境挖掘任务`；`base/pipeline/public/活动/险境挖掘.json` | 未接入；线索收集、消耗/填格、单格及连线奖励应拆分，不能全部归为无消费补领 |
| 限时中型活动代币/奖励 | `开始限时中型活动任务`；`base/pipeline/public/活动/限时中型活动.json` | 未接入；参考当前识别固定“百变黑客”，不是任意中型活动的自动适配 |
| 异维探渊采样奖励 | `领取采样奖励-异维探渊`；`base/pipeline/public/小游戏/异维探渊/采样奖励.json` | 未接入；探索纪要/作战规划的奖励页与小游戏战斗分开验收 |

### 周常、周期战斗与推进

| 项目 | 参考或现有入口 | 当前状态与后续边界 |
| --- | --- | --- |
| 极限峰值战斗 | Maa `开始极限峰值任务`；`base/pipeline/public/SimulatedCombat/极限峰值.json`；interface 独立选项“极限峰值（0级战斗）” | 未移植为当前可选战斗模块。不能凭选项名假定已核验激化等级；子群1/2/3、开战条件、结算及周期报酬需要各自证据。当前“峰值推定”只做报酬，不暗含此链 |
| 扩编实练 | ok [WeeklyTask.deep_battle](../../src/tasks/WeeklyTask.py) | 保留默认关闭的原开关，但当前方法明确报告“缺少新版 PC 开战条件、实练进度及结算样本，未启动战斗”，返回失败。不能标为已支持；本次 Maa interface 未发现对应独立选项，不将 `liveDrill.json` 的实兵演习误认成扩编实练 |
| 预演（人形试用） | `开始预演任务`；`base/pipeline/public/活动/预演.json` | 未接入；需区分已领、未打和进入战斗，不是领取按钮重试即可完成 |
| 模拟习练 | `开始模拟习练任务`；`base/pipeline/public/活动/模拟习练.json` | 未接入；参考包含未完成关卡、战斗、关卡奖励页和标签切换，当前首领自律不覆盖它 |
| 域限突破战斗 | 本轮 [BoundaryRewardTask](../../src/tasks/daily/BoundaryRewardTask.py) 明确排除 | 当前只有晶源采集/可选派遣，不覆盖难度推进、战斗或整张探索地图；Maa `BoundaryAdvance.json` 也是委托采集参考，不能据此声称有完整战斗链 |

### 资源处理与商店

| 项目 | Maa 入口与准确位置 | 当前状态与后续边界 |
| --- | --- | --- |
| 使用接入密钥/体力药水 | `使用完接入密钥(体力药水)`；`base/pipeline/public/PrepareDailyTasks/staminaReplenishment.json`；interface“使用完体力药水” | 未接入新日常。领取情报补给不授权用完库存；需按本次选择确定数量、有效期与体力上限 |
| 神秘箱 | `开始神秘箱任务`；`base/pipeline/public/PublicAreaDailyTasks/神秘箱.json`；interface“收取神秘箱（需自备硬币）” | 未接入；消耗已有硬币，与免费箱和循环调度收益不同，需核验次数、币种与结果 |
| 班组、调度、讯段交易、家具商店兑换 | `BulkExchange`；`base/pipeline/tasks/BulkExchange.json`；子链位于 `public/BulkExchangeTasks/guildExchange.json`、`dispatchCenterExchange.json`、`BossChallengeExchange.json`、`enterHomeStoreExchangeTask.json` | 未做对应独立兑换模块。PC 覆盖目录实际拼作 `resource_pc/pipeline/public/BlukExchangeTasks/`，不可按拼写相同路径漏查。旧 `DailyTask.buy_others` 仍在，但遇待购买心愿单会要求核实清单、价格与币种，不是四类兑换已经移植 |
| 版本活动物资商店兑换 | `VersionActivityTask` 的兑换子链；`base/pipeline/public/VersionActivity/enterVersionActivityItemExchange.json` 及 PC 同路径，商品和活动由 interface case 覆盖 | 当前 [EventSupplyTask](../../src/tasks/daily/EventSupplyTask.py) 只处理已有票券自律，不兑换商店。兑换币与活动票、普通体力分开配置与验收 |
| 武器、配件、生长数据拆解 | `organizeStoreroom`；`base/pipeline/tasks/organizeStoreroom.json`；`public/organizeStoreroom/weapon.json`、`weaponAttachments.json`、`flower.json` | 未接入当前独立任务。Maa 有等级筛选，PC 有仓库主链/武器/配件覆盖；ok `BaseGfTask` 旧拆解辅助函数不构成完整仓库任务。涉及移除物品，需明确筛选与排除条件 |
| 仓库道具箱 | `itemBox`；`base/pipeline/public/organizeStoreroom/itemBox.json` | 未接入仓库通用开箱。当前巡录过程中处理自选箱，不意味着会打开仓库所有箱子；物资助力箱选择由 Maa interface 单独配置 |

### 版本专用玩法、小游戏及辅助任务

| 项目 | Maa 或 ok 入口 | 当前状态与适配范围 |
| --- | --- | --- |
| 格琳喵的委托 | `开始格琳喵的委托任务`；`base/pipeline/public/活动/格琳喵的委托.json` | 未接入；该链同时包含喵封物资收取、购物和愉悦馈赠，不能把购物一并包装成领奖 |
| 闪耀星愿 | `开始闪耀星愿任务`；`base/pipeline/public/活动/闪耀星愿.json` | 当前模块未接入。旧 [DailyTask.star_wish](../../src/tasks/DailyTask.py) 有版本代码，但不证明已迁入新日常或当前版本可用。Maa 包含应援、星愿券、作战、累计分数及助力奖励，须拆开适配 |
| 遗珍回收 | `开始小游戏` → `开始遗珍回收任务`；`base/pipeline/tasks/小游戏.json`、`public/小游戏/遗珍回收/遗珍回收.json`、`遗珍回收准备.json`、`遗珍回收作战.json` | 未移植。参考 interface 说明仅支持国服03期，不能推广为所有期数/难度 |
| 异维探渊 | `开始异维探渊任务`；`base/pipeline/public/小游戏/异维探渊/异维探渊.json`、`异维探渊战斗.json` | 未移植。参考 interface 说明国服第二期、自动 NC-1 至 NC-3；战斗、选人及采样奖励分别核验 |
| 新版本物资布局、横向关卡与海外第二活动 | `base/pipeline/tasks/VersionActivityTask.json`、`public/VersionActivity/enterVersionActivityResourceSweep.json` 及 PC 同路径；interface“物资模式活动选择”和海外第二活动 case | 已有 [ActivitySupplyMixin](../../src/tasks/ActivitySupplyMixin.py) / [SupplyEntrySelection](../../src/tasks/SupplyEntrySelection.py) 的当前适配，但不保证 Maa 所有活动 case 或未来皮肤。自动发现名称、入口选对、关卡可自律是三个独立条件 |
| 推图辅助、开拓之王 | Maa `ClickAssistant` / `base/pipeline/tasks/ClickAssistant.json` 与 `public/stagePromotion.json`；ok [ClearMapTask](../../src/tasks/ClearMapTask.py)、[PioneersTask](../../src/tasks/PioneersTask.py) | 当前注册的推图助手是既有独立任务，未逐项证明与 Maa 等价；开拓之王仍有占位方法且未注册，不能算探索/小游戏完成 |
| 社区每日操作 | Maa `CommunityDailyHelper`；`base/pipeline/tasks/CommunityDaillyHelper.json` 调 C# `assets/resource/custom/CommunityDailyHelper.cs`；ok [CommunityClient.py](../../src/tasks/CommunityClient.py) 与旧 `DailyTask.community_daily` | 站外 API 功能，未接入当前新日常模块。旧社区客户端存在不等于当前认证、签到、任务、兑换全部可用；不与游戏内赠品或切号混为一类 |

### 切换账号

2026-10-05 用户提供 PC 散爆已保存账号弹窗、下拉列表和设置页截图，确认切换链路，并明确要求“自动切换账号”默认开启；第一账号所选日常成功完成后，切到另一个已保存账号继续同样任务，**两个账号各执行一次后结束**。本次新增源码按这条本机链路实现，不是从 Maa 复制一个已有的多账号模块。Maa `base/pipeline/tasks/StartGame.json`、PC 同路径和 interface“服务器选择”处理启动/服务器/登录提示，社区 API 登录也不等于游戏账号切换。

一键日常所选模块中有未完成、阻断或取消时不退出账号；自主循环尚未确认结束时继续保留原页面，不能用切号绕过结果确认。正常切号从导航进入个人信息页，读取原 UID，然后进入“设置 → 退出账号”；登录动画使用既有边缘点击，出现散爆保存账号弹窗后展开列表，选与当前标识不同的一项。列表收起且顶部所选标识确认改变后才点击主“登录”按钮；随后等待导航、关闭签到/公告、核对新 UID 与原 UID 不同，再回导航开始第二轮。未确认身份、仅有同一账号、需要人工认证或切换超时均不得启动第二账号日常。

首次任务登录也复用保存账号弹窗处理：有已保存的当前账号及主登录按钮时点击登录，没有弹窗继续原动画推进；不点击“其他账号登录”进入未知认证流程。上次登录时间仅为展示信息，不作为两个账号的身份或排序依据。下拉列表的顶部摘要和第一列表项可能重复当前账号，右侧删除叉号不属于选中区域。

切换确认后，第二轮重新读取茶饭、奖励、票数和循环等状态；清除上个账号的导航、寻路与重试观察，保留用户任务设置。运行结果仅按“账号1／账号2”汇总，新增业务日志、配置、文档和测试夹具不保存真实账号、UID、密码或验证码；SDK既有debug诊断的边界见专项文档。该功能只覆盖当前截图确认的保存账号渠道，不承诺自动滚动任意数量账号或自动处理验证码/扫码。

真实截图已做离线 ONNX OCR 回放，消敏夹具保留固定标签与位置。源码流程、离线测试、打包和游戏切号实测分别验收；本节不声明新包已交付，也没有实机切号或两个账号完整日常成功证据。具体设计与复测边界见 [ACCOUNT_SWITCH.md](ACCOUNT_SWITCH.md)。

## 下一轮验收入口

本轮源码离线回归已通过，后续仍需新包构建/验收，并分别采集五类限时活动、边界可领/不可领/派遣状态、首领准备与结算、峰值首次/再次进入的本机 PC 证据。实际已有奖励、无奖励、入口未开放、模态遮挡、点击未推进和账号状态不同应分别记录；一次空状态查漏不能替代首次领取链。

后续每个剩余项目按“入口 → 前景 → 动作 → 后继状态 → 业务成功证据 → 有界恢复”单独立项。[项目玩法技能](../skills/gf2-gameplay/SKILL.md) 保存通用玩法，本文件保存仓库功能差距；两者都不把未打包源码、模板匹配或模拟流程表述成游戏已完成。
