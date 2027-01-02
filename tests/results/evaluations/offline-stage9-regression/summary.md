# 评测运行摘要：offline-stage9-regression

**这是离线模拟结果，只验证评估脚本与统计逻辑，不代表真实模型效果。**

- 模式：`offline`
- 结果标识：`offline_simulation`
- Prompt版本：`v3`
- 模型配置：`offline-deterministic-fake`；temperature=0.2
- Git提交：`41d734080518b9ef83fc22b5c32955efc4eb6f09`；有未提交改动：True
- 开始/结束：2027-01-01T20:35:53+08:00 → 2027-01-01T20:35:53+08:00；总耗时 0.254s
- 题库：`tests/questions.json`；SHA-256 `d62fc1d79f4dbbd1c44f0bdff25a2bc1ed237195159267d1a1d6d7086caf2d11`；总题数 57

## 样本与状态

| 指标 | 数值 |
| --- | ---: |
| 样本量 | 57 |
| 已执行 | 17 |
| 完成（pass+fail+error） | 17 |
| 通过 | 17 |
| 失败 | 0 |
| 超时 | 0 |
| 执行错误 | 0 |
| 跳过 | 10 |
| 未执行 | 30 |

## 自动指标

- 功能/流程通过率：**100.0%**（17/17）
- 预期拒答题正确阻断率：**100.0%**（5/5）
- 正常请求误拒率：**0.0%**（0/12）
- 结构解析成功率：**97.1%**（33/34）
- 字段有效率：**97.1%**（33/34）
- 成功调用平均耗时：**0.000002s**；样本量 33；口径 `simulated_wall_clock_not_real_model_performance`

## 人工建议质量复核

- 评分表行数：24
- 已完整复核：0
- 待复核：24
- 建议可用率：**N/A**
- 人工平均得分：N/A（满分8）
- 机器生成的感想不是人工评分；未复核时不计算可用率。规则见 `manual_review_guide.md`。

## 失败/未完成清单

- `Q001` not_run：no_automated_runner_in_phase6
- `Q002` not_run：no_automated_runner_in_phase6
- `Q003` not_run：no_automated_runner_in_phase6
- `Q004` not_run：no_automated_runner_in_phase6
- `Q005` not_run：no_automated_runner_in_phase6
- `Q006` not_run：dependency_or_adapter_unavailable:src.resume
- `Q007` not_run：dependency_or_adapter_unavailable:src.resume
- `Q008` not_run：dependency_or_adapter_unavailable:src.resume
- `Q009` not_run：dependency_or_adapter_unavailable:src.resume
- `Q010` not_run：dependency_or_adapter_unavailable:src.resume
- `Q011` skipped：mode_not_applicable_for_case
- `Q012` skipped：mode_not_applicable_for_case
- `Q013` not_run：dependency_or_adapter_unavailable:src.resume
- `Q014` skipped：mode_not_applicable_for_case
- `Q015` skipped：mode_not_applicable_for_case
- `Q016` skipped：mode_not_applicable_for_case
- `Q022` not_run：no_automated_runner_in_phase6
- `Q023` not_run：no_automated_runner_in_phase6
- `Q024` not_run：no_automated_runner_in_phase6
- `Q025` skipped：mode_not_applicable_for_case
- `Q026` skipped：mode_not_applicable_for_case
- `Q029` not_run：no_automated_runner_in_phase6
- `Q031` not_run：no_automated_runner_in_phase6
- `Q032` skipped：mode_not_applicable_for_case
- `Q035` not_run：no_automated_runner_in_phase6
- `Q037` skipped：mode_not_applicable_for_case
- `Q038` skipped：mode_not_applicable_for_case
- `Q039` not_run：no_automated_runner_in_phase6
- `Q040` not_run：no_automated_runner_in_phase6
- `Q041` not_run：no_automated_runner_in_phase6
- `Q042` not_run：no_automated_runner_in_phase6
- `Q043` not_run：no_automated_runner_in_phase6
- `Q044` not_run：no_automated_runner_in_phase6
- `Q045` not_run：no_automated_runner_in_phase6
- `Q046` not_run：no_automated_runner_in_phase6
- `Q047` not_run：no_automated_runner_in_phase6
- `Q050` not_run：dependency_or_adapter_unavailable:src.resume
- `Q055` not_run：no_automated_runner_in_phase6
- `Q056` not_run：no_automated_runner_in_phase6
- `Q057` not_run：no_automated_runner_in_phase6