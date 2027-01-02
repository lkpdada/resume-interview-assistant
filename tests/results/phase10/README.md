# 阶段 10 机器可读归档索引

本目录只汇总成员 5 的测试、评估与风险证据；原始证据仍在 `tests/results/` 各阶段及 `tests/results/evaluations/`。全部真实评估输入为虚构样例，无真实 Key 或真实联系方式。记录日期 2027-01-01。

| 文件 | 用途 |
| --- | --- |
| `counts.json` | 环境、Git、最终 pytest 分模块计数、离线评估、四 run 真实用量/结果与阻塞项 |
| `test_matrix.csv` | 当前模块/层的测试数量、真实执行状态、覆盖与未覆盖边界；PR8候选17项单列不计入当前210 |
| `real_vs_offline_comparison.csv` | 离线确定性和四真实 run 的标签、状态计数、调用、token、墙钟、人工pending |
| `manual_review_status.csv` | 真实run的Q019/Q025人工模板行索引；全部review_status=pending、评分列为空 |
| `risk_register.csv` | R-01至R-09：描述、观察证据、现有控制、残余风险、状态、关联问题、建议 |
| `sanitization_check.json` | 扫描结果/文档是否含真实Key明文；不含Key本身 |
| `evidence_manifest.json` | `tests/results/`内除清单自身外全部文件的相对路径、字节数、SHA-256、类别 |

## 当前口径

- 最终离线默认pytest：**210 passed**，0 fail/error/skip，测试进程空Key离线。
- offline-stage9-regression：57样本，17执行全过，10跳过，30未执行；是离线确定性模拟，不是真实效果。
- 真实验证：1次最小冒烟 + v1、v2首次、v3、v2重跑共4run；3用例/run；65次尝试调用，64解析且字段有效，1次v2 Q019无效JSON失败保留；无超时/鉴权/网络/安全误拒。
- 人工质量：四run各2个模板行共8 pending，**复核0行，建议可用率/平均人工分N/A**；AI辅助预审不写入正式分数。
- F1–F4（PR8）未合入、真实前端未接线、F8页面级未联调，均不能宣称验收通过。

## 复核顺序

1. `counts.json` → 对 `tests/results/phase9/pytest-phase9.xml` 核对总数与分模块。
2. `real_vs_offline_comparison.csv` → 对 `tests/results/evaluations/live-prompt-*/summary.json` 和 `raw_results.json` 核对，保留v2首次失败。
3. `evidence_manifest.json` → 校验证据文件哈希；新运行使用新run_id，不覆盖旧文件。
4. 人工复核 → 按各run的 `manual_review_guide.md` 双评填写 `manual_review.csv`；未填前不使用可用率或平均分。
