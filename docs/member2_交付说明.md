# 成员 2 交付说明 · Prompt 模板与面试对话引擎

日期：2026-12-28（2026-12-29 按审查修订）　负责人：成员 2（提示词工程师 / 面试对话引擎）

对应分工表：“Prompt 设计：维护 `src/prompts.py`，编写三类角色模板与示例，完成至少
3 轮迭代对比；面试引擎：实现 `src/interview.py`，编排开场、提问、追问、反馈的流程与
上下文，动态生成问题；评分反馈：围绕岗位匹配、表达逻辑、专业能力等维度给出结构化评分、
复盘与改进建议。”

## 一、交付文件

| 文件 | 说明 |
| --- | --- |
| `src/prompts.py` | 三类角色（面试官/评阅官/复盘顾问）× 三个版本（v1/v2/v3）的系统提示词、少样本示例、字段清单；上下文消息组装函数 |
| `src/interview.py` | 面试状态机：开场→主问题→追问→逐题反馈→综合报告；`InterviewEngine` 支持按 `session_id` 读写 F8 会话 |
| `tests/test_prompts.py` | Prompt 角色/版本/示例/字段与消息组装测试 |
| `tests/test_interview.py` | 假模型离线测试：完整即时反馈流程、延迟反馈、追问、失败不部分落盘、无回答报告、按会话恢复 |
| `scripts/interview_smoke.py` | `--offline` 假模型完整走查；`--live` 使用本地 `.env` 真实调用 |
| `docs/member2_prompt_iterations.md` | 三轮 Prompt 迭代记录与对比表 |

## 二、公共接口（统一信封）

所有函数返回 `contracts.Envelope` 四字段字典：
`{"state": "success"|"error", "data": ..., "error_code": ..., "message": ...}`。

### 1. 开始面试

```python
from src.interview import start_interview

result = start_interview(
    job_profile="目标岗位 JD（仅用虚构/脱敏材料）",
    resume="简历文本",
    feedback_mode="immediate",   # 或 "deferred"
    question_count=5,            # 主问题数量 3–8
    resume_points=["可追问要点"],  # 可选
    session_id=None,             # 可选；默认自动生成
)
if result["state"] == "success":
    data = result["data"]
    session_id = data["session_id"]
    record = data["record"]           # SessionRecord 的 JSON dict
    opening = data["opening"]         # 开场白
    question = data["question"]       # 第一个主问题
```

成功时会话已保存到 `data/sessions/{session_id}.json`（可用 `save=False` 关闭）。

### 2. 提交回答

```python
from src.interview import submit_answer

result = submit_answer(record, "候选人的回答")
# 不需要传 feedback_mode；它已固化在 record.interview_state.feedback_mode
if result["state"] == "success":
    data = result["data"]
    record = data["record"]
    feedback = data["feedback"]       # immediate 模式：当前题反馈；deferred：None
    next_question = data["question"]  # 下一问；最后一题时 None
    completed = data["completed"]
    report = data["report"]           # 结束时为 EvaluationReport dict，否则 None
```

- 即时反馈：每次回答后立刻生成 `QuestionFeedback` 并写入 `record.question_feedbacks`。
- 结束后统一反馈：面试过程中 `feedback=None`，最后一题完成时一次性为全部已答问题评分。
- 每一题回答成功后才保存；模型调用失败时**不会写入半份状态**，可用同一回答重试。
- 最后一题结束（或调用 `finish_interview`）自动生成综合报告并写入 `evaluation_report`。

### 3. 结束 / 生成报告

```python
from src.interview import finish_interview, generate_report

result = finish_interview(record)          # 提前结束或补生成报告
# generate_report(record) 是同一行为的别名
if result["state"] == "success":
    report = result["data"]["report"]       # EvaluationReport dict
    record_status = result["data"]["record"]["interview_state"]["status"]  # completed
```

即使尚未回答任何问题也可以结束：`total_score=None`，并在 `insufficient_info` 中说明原因。

### 4. 按 session_id 连续调用（推荐给界面层）

```python
from src.interview import InterviewEngine

engine = InterviewEngine()       # 默认使用 LLMClient() 读取 .env
started = engine.start(job_profile="...", resume="...", feedback_mode="deferred", question_count=5)
session_id = started["data"]["session_id"]

# 界面每隔一题调用：
result = engine.submit(session_id, "候选人的回答")
if result["data"]["completed"]:
    report = result["data"]["report"]

# 或提前结束：
finished = engine.finish(session_id)
```

`InterviewEngine` 内部使用 `history_store.load_session` / `save_session`，因此刷新页面后
可以按 `session_id` 恢复。模块级函数适合调用方自己持有 `record` 字典的场景。

## 三、状态机与数据流

```text
start_interview()
  └─ 生成开场白 + q1（主问题）→ InterviewState.status="interviewing" → F8 保存
submit_answer(record, answer)
  ├─ 追加 answer / score 占位
  ├─ immediate：生成当前题 QuestionFeedback
  ├─ 决定下一问：
  │    ├─ 追问：qN kind="follow_up", parent_question_id=当前题
  │    └─ 主问题：qN kind="main", parent_question_id=None
  ├─ 仍有下一问 → 更新 current_index → F8 保存
  └─ 已问完/不再追问 → _finalize()
        ├─ 补齐缺失的逐题反馈（deferred 在此一次性生成）
        ├─ 汇总维度均分与总分
        ├─ 生成 EvaluationReport
        └─ status="completed", report_ref=record_id, display_status="completed"
finish_interview(record)
  └─ 未完成时执行 _finalize()；已完成则直接返回已有报告
```

### 追问策略

- `question_count` 是**主问题数量**（3–8），追问追加为额外问题，不计入主问题配额。
- 每个主问题最多追问 `MAX_FOLLOW_UPS_PER_MAIN = 1` 次。
- 是否追问由模型根据上一回答判断（空泛、缺证据、与简历矛盾、值得深挖），由引擎检查
  是否还有追问预算；预算用尽时必须推进下一个主问题或结束。
- 追问的 `parent_question_id` 指向被追问的上一题；`reason` 保存模型给出的追问理由。

### 反馈模式

| 模式 | 逐题反馈生成时机 | `submit_answer` 返回值 |
| --- | --- | --- |
| `immediate` | 每次提交回答后 | `data.feedback` 为当前题 `QuestionFeedback` |
| `deferred` | 整场结束时 | 过程为 `None`；完成时全部写入 `question_feedbacks` |

## 四、评分与报告口径

### 维度与权重

| 维度 | 权重 | 说明 |
| --- | --- | --- |
| 岗位匹配 | 0.35 | 回答与目标岗位要求、简历经历的相关度 |
| 表达逻辑 | 0.25 | 结构、顺序、因果与可理解性 |
| 专业能力 | 0.30 | 技术/岗位知识的正确性、深度与可操作性 |
| 真实性与证据 | 0.10 | 是否区分事实与推测、是否引用可核实证据、是否诚实说明不足 |

- 每个维度由模型给 0–100 分；引擎按权重计算题目总分，保留 1 位小数，不采用模型自行
  输出的总分，避免总分与分项不一致。
- 逐题反馈字段与 `contracts.QuestionFeedback` 一致；`scores` 中的 `None` 表示未评分，
  绝不用 0 分冒充。
- 综合报告字段与 `contracts.EvaluationReport` 一致；`total_score` 为已评分题目的平均分，
  `dimension_scores` 为各题维度分的平均分。没有有效评分时 `total_score=None`，并在
  `insufficient_info` 中说明。
- 报告中的 `strengths`、`gaps`、`actionable_advice`、`insufficient_info`、`summary`
  由模型基于完整问答与逐题反馈撰写，Prompt 明确禁止编造经历、学校和数字。

### 在公共契约上的扩展字段

未删除、未改名任何 `src/contracts.py` 既有字段，只按契约允许的扩展追加：

| 所在对象 | 扩展字段 | 用途 |
| --- | --- | --- |
| `InterviewState` | `opening_message`、`prompt_version` | 前端展示开场白；记录本轮 Prompt 版本 |
| `QuestionItem` | `focus_dimension`、`reason` | 题目考察维度、追问理由 |
| `QuestionFeedback` | `session_id`、`prompt_version` | 反馈归属会话、生成版本 |
| `EvaluationReport` | `summary`、`prompt_version` | 报告摘要、生成版本 |

以上扩展均为可选读取，旧样例与旧会话缺这些字段时仍可正常加载。

## 五、验证记录

执行环境：Windows，Python 3.12.14，仓库内 `.venv`（仅本地使用，不提交），按
`requirements.txt` 安装依赖。

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 全量离线测试 | `.\.venv\Scripts\python.exe -m pytest -q` | 通过（含成员 1 原有 39 项与成员 2 新增 31 项，共 70 项） |
| Prompt/面试专项 | `.\.venv\Scripts\python.exe -m pytest tests\test_prompts.py tests\test_interview.py -q` | 通过（31 项） |
| 离线面试走查 | `.\.venv\Scripts\python.exe scripts\interview_smoke.py --offline` | 通过：3 道主问题、3 次即时评分、总分 75.9、自动生成报告 |
| 真实模型走查 | `.\.venv\Scripts\python.exe scripts\interview_smoke.py --live` | 未执行：本机/仓库无可用 `LLM_API_KEY`，不伪造在线结果 |

真实模型复测步骤：

```powershell
# 1) 在项目根目录复制环境变量模板并填写真实 Key（不要把 Key 提交到仓库）
Copy-Item .env.example .env
notepad .env

# 2) 运行真实面试走查（会消耗少量额度）
.\.venv\Scripts\python.exe scripts\interview_smoke.py --live
```

## 六、与其他成员的接口注意事项

- **成员 4（前端）**：可直接绑定 `src.interview.start_interview`、
  `submit_answer`、`finish_interview`，或使用 `InterviewEngine` 按 `session_id` 调用。
  前端只按 `record` 字段渲染，不需要自己拼 Prompt 或计算分数。
- **成员 3（简历）**：`resume_points` 可从 `ResumeAnalysis` 的匹配项/待补充信息中提取后
  传入 `start_interview`；当前模块不直接依赖 `src/resume.py`。
- **成员 5（安全）**：Prompt 已加入数据/指令隔离、隐私限制和反编造约束，但安全层仍应
  在入口做敏感信息提示/脱敏、超范围拒答和恶意输入过滤；本模块不替代安全层。
- **成员 1（F8/集成）**：会话自动保存调用 `history_store.save_session`；保存失败会返回
  统一错误信封。`prompt_version` 可在会话记录中追溯。

## 七、已知限制与后续

1. 本交付未进行真实模型效果评测；`v1`/`v2`/`v3` 的在线 A/B 需在配置 Key 后补充。
   当前结论基于模板审查、离线单测与假模型走查。
2. `MAX_FOLLOW_UPS_PER_MAIN` 目前固定为 1；如组内希望更长的追问链，可调整该常量，
   并同步更新 Prompt 上下文中的上限描述。
3. 面试官对同一主问题连续追问、跨题去重主要依赖 Prompt 与模型的 `reason` 判断；后续
   可在成员 5 的测试集上评估是否需要更严格的规则化去重。
4. 报告总分是逐题加权分的算术平均；如果后续需要按岗位或难度动态调整权重，可在
   `DIMENSION_WEIGHTS` 中统一修改。

## 八、审查修复记录（2026-12-29）

对应 PR #7 审查意见的三项修改：

1. **Prompt 版本贯穿整场面试**
   - `start_interview` 把实际使用的版本写入 `interview_state.prompt_version`（未传时用
     `CURRENT_VERSION`）。
   - `submit_answer` / `finish_interview` 的 `prompt_version` 默认改为 `None`：不传时严格
     沿用会话固定版本，续问、即时反馈、结束时统一反馈和综合报告都使用该版本。
   - 调用方显式传入不同版本时返回 `CONFIG_ERROR`，不会静默切换；`InterviewEngine`
     默认构造后恢复会话同样以会话版本为准，显式版本不一致时拒绝执行。
   - 新增回归测试覆盖：模块级 API 的即时反馈路径、延迟反馈路径、报告生成、版本不一致
     拒绝，以及新建 `InterviewEngine` 按 `session_id` 恢复会话。
2. **v3 示例与规则一致**
   - `src/prompts.py` 中三个角色的示例均按版本分别维护，不再让所有版本共用同一组示例。
   - v3 的追问示例只追问“上一回答只说了‘一些代码’，你独立完成了哪些类或函数”这一
     具体缺口，删除了 v1/v2 旧示例中“借书和还书时库存如何变更”的第二个追问点。
   - 新增测试检查 v3 示例只包含一个问句、不含库存等未在上一回答出现的信息。
3. **Prompt 迭代文档口径**
   - `docs/member2_prompt_iterations.md` 增加“证据边界”说明：当前关于模型表现不足的
     描述是模板审查、离线单测和假模型走查得出的**设计假设／待验证**，不是真实模型效果。
   - 新增“真实模型对照待办”一节，列出脱敏样例、固定参数、原始输出、失败样例和对比维度
     的补测计划；线下结构测试不再被表述为真实模型效果结论。

**复审验证结果**：全量离线测试 70 项通过；Prompt/面试专项 31 项通过；
`scripts/interview_smoke.py --offline` 通过（3 道主问题、3 次即时评分、总分 75.9）。
真实模型走查仍未执行（无可用 `LLM_API_KEY`），不伪造在线指标。
