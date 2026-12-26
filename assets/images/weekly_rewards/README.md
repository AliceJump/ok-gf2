# Weekly reward controls

`max_count.png` is copied unchanged from MaaGF2Exilium commit
`23cbf0d78c6f04490c2ff8bc3f8417a7b344f141`,
`assets/resource/resource_pc/image/公用按钮组件/最大次数按钮.png`.
The PC resource overrides the base image at the same resource path.
The bright green border is masked during matching, as in Maa's `green_mask`.
Reference chain: `base/pipeline/public/SimulatedCombat/bossChallenge.json`.
Its `setMaxAutoBattleCountForBossFight` ROI is overridden by
`resource_pc/pipeline/public/SimulatedCombat/bossChallenge.json` to
`[221, 101, 760, 502]` at 1280×720 (right/bottom 981/603), replacing the base ROI.

This is a reference template, not an ok-gf2 live gameplay verification.
See the repository's THIRD_PARTY_NOTICES.md for attribution and license.
