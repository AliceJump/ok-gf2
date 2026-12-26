# Third-party notices

## MaaGF2Exilium

部分 Windows PC 日常流程的设计参考或改写自 MaaGF2Exilium，包括邮件、免费礼包、活动物资、巡录，以及历史活动层和助战/祝福流程。新主链由游戏自主循环接管的任务不重复执行。

- Project: <https://github.com/DarkLingYun/MaaGF2Exilium>
- Current referenced revision: `23cbf0d78c6f04490c2ff8bc3f8417a7b344f141` (2026-09-29; reviewed 2026-10-02)
- Previous reference: `895fc2a01b6ad45921159968d15259e4e7bd8829` (v2.7.2, 2026-09-23)
- Historical reference: `881dee8b516b35a93dc377297bc6983d7db3ad96` (2026-09-15)
- License: MIT
- Upstream copyright notice: `Copyright (c) 2024 MaaXYZ`
- Full, unmodified upstream license: [third_party/MaaGF2Exilium-LICENSE.txt](third_party/MaaGF2Exilium-LICENSE.txt)

Referenced source files:

- `assets/interface.json`
- `assets/resource/base/default_pipeline.json`
- `assets/resource/base/pipeline/public/循环助手/循环助手.json`
- `assets/resource/resource_pc/pipeline/public/循环助手/循环助手.json`
- `assets/resource/base/pipeline/public/PrepareDailyTasks/shop.json`
- `assets/resource/resource_pc/pipeline/public/PrepareDailyTasks/shop.json`
- `assets/resource/base/pipeline/tasks/VersionActivityTask.json`
- `assets/resource/base/pipeline/public/VersionActivity/enterVersionActivityResourceSweep.json`
- `assets/resource/resource_pc/pipeline/public/VersionActivity/enterVersionActivityResourceSweep.json`
- `assets/resource/base/pipeline/public/ClaimRewardTasks/passSystem.json`
- `assets/resource/base/pipeline/public/PrepareDailyTasks/getNewEmails.json`
- `assets/resource/resource_pc/pipeline/public/PrepareDailyTasks/getNewEmails.json`
- `assets/resource/base/pipeline/public/ClaimRewardTasks/supportDollRewards.json`
- `assets/resource/resource_pc/pipeline/public/ClaimRewardTasks/supportDollRewards.json`
- `assets/resource/base/pipeline/public/ClaimRewardTasks/动态招募祝福.json`
- `assets/resource/resource_pc/pipeline/public/ClaimRewardTasks/动态招募祝福.json`
- `assets/resource/base/pipeline/tasks/活动层.json`
- `assets/resource/resource_pc/pipeline/tasks/活动层.json`
- `assets/resource/base/pipeline/public/活动层/茶歇一刻.json`
- `assets/resource/resource_pc/pipeline/public/活动层/茶歇一刻.json`
- `assets/resource/base/pipeline/public/活动层/美味烹调.json`
- `assets/resource/resource_pc/pipeline/public/活动层/美味烹调.json`
- `assets/resource/base/pipeline/public/活动层/逸趣导算.json`
- `assets/resource/resource_pc/pipeline/public/活动层/逸趣导算.json`
- `assets/resource/base/pipeline/public/PrepareDailyTasks/BoundaryAdvance.json`
- `assets/resource/resource_pc/pipeline/public/BoundaryAdvance/BoundaryAdvance.json`
- `assets/resource/base/pipeline/public/PrepareDailyTasks/领取情报补给.json`
- `assets/resource/base/pipeline/public/PrepareDailyTasks/领取七日签到资源.json`
- `assets/resource/base/pipeline/public/活动/七天签到限定十连.json`
- `assets/resource/base/pipeline/public/活动/一次性领取十连.json`
- `assets/resource/base/pipeline/public/活动/活动巡录.json`
- `assets/resource/base/pipeline/public/活动/活动选择.json`
- `assets/resource/base/pipeline/public/SimulatedCombat/bossChallenge.json`
- `assets/resource/base/pipeline/public/SimulatedCombat/peakValueAssessment.json`

移植细节、功能对照与验证记录见 [docs/dev/MAA_PORTING.md](docs/dev/MAA_PORTING.md)。候选功能的实际启用状态以该文档和代码为准。

2026-10-03 从上述当前参考提交原字节复制的模板如下，仍受完整 MIT 许可约束；未复制 OCR 模型、子模块或框架运行时：

| 本项目目录 | Maa 源文件 |
| --- | --- |
| `assets/images/weekly_rewards/max_count.png` | `assets/resource/resource_pc/image/公用按钮组件/最大次数按钮.png` |
| `assets/images/event_rewards/` | 七天签到 PC 图标与专访许可三张、共享活动领取图；逐文件来源见该目录 README |

Redistributions containing these adaptations must retain this notice and the full MIT license above. This notice records the source used by this maintenance work; it does not change the licensing of other project files or replace notices supplied with other dependencies.
