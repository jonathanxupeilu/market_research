Status: ready-for-agent

# 01 标定实验：量出真实的耗时与花费

## What to build

用样本 01（`docs/samples/nio-a159233-jd.md`）作为硬编码输入，跑通一次真实链路，不要求报告质量，只要数字。

链路：检索机构来源（3~5 家）→ 调接口取财务与行情 → 生成七段粗糙正文。命令行脚本即可，不做界面。

产出两样东西：一份能读的粗糙报告，一张成本表。成本表要能回答一个问题——**「5 分钟 / 5 元一份」这个前提成立吗**。

## Acceptance criteria

- [ ] 用样本 01 跑完一次完整链路，产出七段粗糙正文（可直接是 markdown）
- [ ] 成本表分项记录：每段输入 token、输出 token、对应花费
- [ ] 记录总耗时、总花费、检索次数、精读篇数、接口调用次数
- [ ] 记录至少 3 个真实失败点（抓取被拦 / 接口无数据 / JD 解析不准）
- [ ] 给出明确结论：5 分钟 / 5 元是否成立；不成立则给出可达的档位（时间与钱各一档）
- [ ] 结论写入 `docs/calibration.md`，并附「据此需要调整的 PRD 条目」

## Blocked by

None — can start immediately

## Comments

**2026-12-02 — dry-run 完成，真实运行仍被阻断**

- 成本账本已按 TDD 落地：`src/market_research/calibration.py`，4 个单测全绿。
- `scripts/calibrate.py --dry-run` 可跑，输出三档画像的成本表。
- 结论见 `docs/calibration.md`：5 分钟成立；标准档 5.44 元略超 5 元。
- **未完成项**：`--run` 真实运行未实现，依赖 05（检索通道）与 06（接口通道）。因此本 issue 不关闭。
- **待替换**：`DEFAULT_PRICES` 是占位单价，必须换成真实报价后重算。
