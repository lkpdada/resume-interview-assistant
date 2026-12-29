# 简历优化与模拟面试助手

《智能系统》课程大作业 · 结合大模型的求职辅导智能系统 · 组内工程仓库

[![离线检查](https://github.com/lkpdada/resume-interview-assistant/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/lkpdada/resume-interview-assistant/actions/workflows/ci.yml)

**GitHub 仓库：** <https://github.com/lkpdada/resume-interview-assistant> · 默认分支：`main`

## 1. 已完成项目及待完成目标


| 项目 | 当前状态 | 位置 / 说明 |
| --- | --- | --- |
| 标准目录骨架 | 已建立 | `src/`、`scripts/`、`tests/`、`data/`、`docs/`、`.streamlit/` |
| 独立 Python 环境与锁定版本 | 已建立 | `.venv` 仅本地使用，不提交；依赖见 `requirements.txt` |
| 公共契约 v0.1 | 可用 | `src/contracts.py`：统一信封、错误码、示例数据结构 |
| 模型调用封装 | 可用（离线测试通过；基础真实联网冒烟通过） | `src/llm_client.py`：DeepSeek / OpenAI 兼容接口、有限重试、JSON 校验 |
| 本地会话存储 F8 | 可用（v0.1） | `src/history_store.py`：安全 ID、原子写入、读取、列表、损坏隔离 |
| 脱敏演示样例 | 可用 | `data/samples/s_demo_in_progress.json`、`s_demo_completed.json` |
| 环境/链路自检 | 已提供 | `pytest`、`scripts/llm_smoke.py --offline`、`--live` |
| Prompt 模板与面试引擎 | 已交付（离线测试通过；真实联网待配 Key 复测） | `src/prompts.py`：三类角色 × v1–v3；`src/interview.py`：开场—提问—追问—反馈—报告，支持即时/延迟反馈与 F8 自动保存 |
| 正式 Web 界面 F1–F8 | **未完成，成员 4 负责** | 当前 `app.py` 只是环境自检占位页 |
| 简历解析、安全、完整评估 | **未完成，分别由成员 3/5 负责** | 本包只给样例与字段，不等于这些模块的交付 |

**说明**：单元测试和离线冒烟使用模拟的 SDK 替身，不需要真实密钥、不联网，也不会产生费用。2026-12-22 已完成基础真实联网冒烟：`chat` 与 `chat_json` 均成功，实测模型、回复、用量与耗时见 `docs/开工交付说明.md` 第六节。这只证明当前网络、凭据、模型服务和基础调用可用，不代表后续业务 Prompt、诊断或面试评分效果已验收。成员 2 的 Prompt/面试引擎已于 2026-12-28 交付并通过离线测试；真实模型走查入口为 `scripts/interview_smoke.py --live`，未配置 `LLM_API_KEY` 时不应把离线走查当作在线效果结论。向 `main` 推送或提交合并请求（Pull Request，以下简称 PR）时，GitHub Actions 会自动运行离线检查。

## 2. 目录结构

```text
resume-interview-assistant/
├─ README.md                     # 本说明
├─ requirements.txt              # 直接依赖及固定版本
├─ pytest.ini                    # 测试路径
├─ .env.example                  # 环境变量模板；无真实密钥
├─ .gitignore                    # 忽略 .env、.venv、缓存、真实会话
├─ .gitattributes                # 统一文本换行、声明常见二进制文件
├─ app.py                        # Streamlit 占位页；成员 4 后续实现正式界面
├─ .github/
│  ├─ PULL_REQUEST_TEMPLATE.md   # PR 改动、验证与安全检查清单
│  └─ workflows/ci.yml           # 推送 / PR 自动跑离线测试与冒烟
├─ src/
│  ├─ __init__.py
│  ├─ contracts.py               # 成员 1：公共契约 v0.1
│  ├─ llm_client.py              # 成员 1：统一模型调用
│  ├─ history_store.py           # 成员 1：F8 本地会话读写
│  ├─ prompts.py                 # 成员 2：三类角色 Prompt 与三个迭代版本
│  └─ interview.py               # 成员 2：面试状态机、评分与综合报告
├─ scripts/
│  ├─ llm_smoke.py               # 离线 / 真实调用冒烟
│  ├─ interview_smoke.py         # 成员 2：面试引擎离线 / 真实冒烟
│  └─ make_demo_sessions.py      # 重新生成两份虚构脱敏样例
├─ tests/
│  ├─ test_contracts.py
│  ├─ test_llm_client.py         # 离线桩测试：成功、重试、异常、JSON 校验
│  ├─ test_history_store.py      # 往返、排序、损坏文件、原子写失败
│  ├─ test_prompts.py            # 成员 2：Prompt 版本与消息组装
│  └─ test_interview.py          # 成员 2：面试流程离线测试
├─ data/
│  ├─ samples/                   # 可提交的虚构脱敏样例 JSON
│  └─ sessions/                  # 运行时真实会话，仅本地，*.json 已被忽略
├─ docs/
│  ├─ 开工交付说明.md            # 本次交付、验证与交接
│  ├─ member2_交付说明.md        # 成员 2：接口、验证与协作注意
│  ├─ member2_prompt_iterations.md # 成员 2：三轮 Prompt 迭代记录
│  ├─ meetings/                  # 会议/协作备忘
│  └─ screenshots/               # 后续真实运行截图
└─ .streamlit/config.toml        # 关闭使用统计；基础主题色
```

> 其余成员后续把代码放到对应位置即可：成员 3 → `src/resume.py`；成员 4 → `app.py`、`src/ui.py`；成员 5 → `src/safety.py`、`tests/`；成员 6 → `docs/`、报告与 PPT。成员 2 的 Prompt/面试引擎已交付，接口见 `docs/member2_交付说明.md`。

## 3. 环境准备

项目基线：**Python 3.11 / 3.12**（当前 `.venv` 使用 3.12.14）。不需要 GPU，不需要数据库。

如果当前目录已含 `.venv` 且 `pip list` 正常，可直接跳到第 4 节。新成员首次从 GitHub 克隆：

```powershell
git clone https://github.com/lkpdada/resume-interview-assistant.git
cd resume-interview-assistant
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env      # 只在本机填写真实 LLM_API_KEY，保存后关闭
```

若机器没有 `py` 启动器，可用已安装的 `python`（3.11/3.12）执行第一行。若官方源下载很慢，可在安装行末尾加 `-i https://pypi.tuna.tsinghua.edu.cn/simple`；本项目实测该镜像可用。

本机已安装的主要版本：

```text
openai==2.54.0
pydantic==2.14.4
python-dotenv==1.2.4
streamlit==1.69.0
python-docx==1.2.0
pytest==9.2.0
```

`.env` **已经被忽略**。不要使用、打印或上传真实 API Key；不要将真实简历写入 `data/samples`、截图或文档。

## 4. 5 分钟自检

以下命令均在项目根目录执行，不需要先激活虚拟环境：

```powershell
# 1) 离线单测：不需要 Key，不联网
.\.venv\Scripts\python.exe -m pytest

# 2) 不联网的模型调用回路自检（假 SDK）
.\.venv\Scripts\python.exe scripts\llm_smoke.py --offline

# 3) 真实调用一次（需先在本地 .env 配好 Key；会消耗极少量额度）
.\.venv\Scripts\python.exe scripts\llm_smoke.py --live

# 4) 占位页（成员 4 正式页面尚未实现）
.\.venv\Scripts\python.exe -m streamlit run app.py
```

第 3 步成功时输出统一信封：`state="success"`、`error_code=None`、`data.content` 为模型回复、`data.usage` 为用量。失败时仅输出可读错误，不输出 Key 或上游原始响应。

## 5. 模型调用约定（给成员 2/3/4/5）

### 5.1 配置

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `LLM_API_KEY` | 无，必填 | 仅放本地 `.env` 或系统环境变量 |
| `LLM_BASE_URL` | `https://api.deepseek.com` | 任何 OpenAI 兼容地址均可改此变量 |
| `LLM_MODEL` | `deepseek-chat` | 模型名 |
| `LLM_TIMEOUT_SECONDS` | `30` | 单次请求超时，必须大于 0 |
| `LLM_MAX_RETRIES` | `2` | 瞬时错误重试次数；总尝试次数 = 重试次数 + 1 |

### 5.2 基础调用

```python
from src.llm_client import LLMClient

client = LLMClient()  # 自动读取 .env；也可显式传 model=... 做对照实验
reply = client.chat(
    [
        {"role": "system", "content": "你是只输出 JSON 的诊断助手。"},
        {"role": "user", "content": "请根据给定 JD 与简历输出摘要与匹配项。"},
    ],
    temperature=0.2,
    max_tokens=1024,
)
if reply["state"] == "success":
    text = reply["data"]["content"]
else:
    code, message = reply["error_code"], reply["message"]  # 交给 UI 做可读提示
```

### 5.3 结构化 JSON（推荐业务模块使用）

```python
from pydantic import BaseModel, Field
from src.llm_client import LLMClient

class QuickVerdict(BaseModel):
    summary: str = Field(min_length=1)
    score: int = Field(ge=0, le=100)

client = LLMClient()
result = client.chat_json(
    [
        {"role": "system", "content": "只输出符合字段要求的 JSON，不编造事实。"},
        {"role": "user", "content": "对这份脱敏样例做快速诊断。"},
    ],
    schema=QuickVerdict,
    temperature=0.2,
)
if result["state"] == "success":
    verdict_dict = result["data"]["content"]  # 已是校验后的普通 dict
```

`chat_json` 只保证“合法 JSON 且符合传入 schema”，不保证模型判断正确；业务事实性、证据与防注入仍由 Prompt 和成员 5 的安全层负责。正式共享复杂对象请直接使用 `src.contracts` 里的模型。

### 5.4 统一信封与错误

所有公共函数返回**恰好四个顶层字段**：

```json
{"state": "success", "data": {}, "error_code": null, "message": "ok"}
```

| `error_code` | 典型场景 | `chat` 是否自动重试 |
| --- | --- | --- |
| `INPUT_INVALID` | 空消息、非法角色、temperature 越界、模型服务返回 400 | 否 |
| `CONFIG_ERROR` | 缺少 Key/依赖，鉴权失败、地址或模型名错误、余额/权限异常 | 否 |
| `TIMEOUT` | 请求超时 | 是（有上限） |
| `RATE_LIMITED` | HTTP 429 限流/额度受限 | 是（有上限） |
| `UPSTREAM_ERROR` | 网络连接失败或上游 5xx 等可恢复故障 | 是（有上限） |
| `INVALID_MODEL_OUTPUT` | 模型返回空内容、非法 JSON、schema 不符 | 否 |
| `INTERNAL_ERROR` | 未预期异常 | 否 |
| `UNSUPPORTED_FORMAT` / `PARSE_FAILED` / `STORAGE_ERROR` / `NOT_FOUND` | 供简历解析、存储等模块复用 | — |

重试退避为 `backoff_seconds × 2^attempt`，默认 `0.5s、1s`。`OpenAI(..., max_retries=0)` 禁用了 SDK 自带重试，避免重复叠加。异常只映射为安全提示，不把上游 `message`、请求头、Key 直接返回或打印。

### 5.5 面试引擎（成员 2）

`src/interview.py` 在三类 Prompt 之上实现开场—提问—追问—评分—复盘。推荐用 `InterviewEngine` 按会话 ID 连续调用；也可直接使用模块级函数：

```python
from src.interview import InterviewEngine

engine = InterviewEngine()
started = engine.start(job_profile="...", resume="...", feedback_mode="immediate", question_count=5)
session_id = started["data"]["session_id"]
print(started["data"]["opening"], started["data"]["question"]["text"])

result = engine.submit(session_id, "候选人的回答")
# result["data"]["feedback"]：即时模式的逐题反馈；result["data"]["question"]：下一问
# result["data"]["completed"] 为 True 时，result["data"]["report"] 即综合报告

finished = engine.finish(session_id)   # 提前结束 / 补生成报告
```

- 主问题数量由 `question_count`（3–8）控制；每个主问题最多追问一次，追问以 `kind="follow_up"` 追加，不计入主问题配额。
- `feedback_mode="immediate"` 每题后给反馈；`"deferred"` 在结束时统一评分。
- 开始面试后 Prompt 版本随会话固定；续问、逐题反馈和报告默认沿用该版本，显式传入不一致版本会返回 `CONFIG_ERROR`。
- 评分维度为岗位匹配、表达逻辑、专业能力、真实性与证据，权重见 `DIMENSION_WEIGHTS`；总分由引擎计算。
- 每一步成功自动保存到 `data/sessions/`；模型失败不写入半份状态。接口细节、验证与限制见 `docs/member2_交付说明.md`，三轮 Prompt 迭代见 `docs/member2_prompt_iterations.md`。

## 6. 本地会话存储 F8（给成员 2/4/5）

```python
from src.history_store import (
    create_session_record, save_session, load_session, list_sessions,
)

record = create_session_record(
    job_profile="目标岗位 JD（仅用脱敏样例）",
    resume="虚构简历文本",
    feedback_mode="immediate",   # 或 deferred
    question_count=5,            # 3–8
    resume_points=["可追问要点"],
)

saved = save_session(record)     # -> data/sessions/<record_id>.json
if saved["state"] == "success":
    record_id = saved["data"]["record_id"]

loaded = load_session(record_id)
if loaded["state"] == "success":
    record_dict = loaded["data"]["record"]

history = list_sessions()        # 按创建时间倒序，返回轻量摘要，不返回整份简历
```

- `save_session(record, overwrite=True)`：默认同一 `record_id` 更新最新快照；`overwrite=False` 时遇到同名文件返回 `STORAGE_ERROR` 且不覆盖。写入使用同目录临时文件 + `fsync` + 原子替换；写入失败时保留旧文件并清理临时文件。v0.1 不做版本分支，不记录删除功能。
- `load_session(record_id)`：重新按 `SessionRecord` 契约校验；不存在 → `NOT_FOUND`，非法 ID → `INPUT_INVALID`，损坏/不符合契约 → `STORAGE_ERROR`，**绝不改原文件**。
- `list_sessions()`：目录不存在当空列表；只读 `*.json` 普通文件；坏文件进入 `data.invalid_files`，不阻断其余历史展示。排序依据 `created_at`（UTC 时间可比，输出保留原始时区偏移）。
- 读取成功 `data` 是 `{"record": <SessionRecord 的 JSON dict>}`；列表成功 `data` 是 `{"sessions": [...], "count": n, "invalid_files": [...]}`。
- ID 只允许字母数字开头、随后字母数字 `_ -`，最长 128；写入和读取都拒绝路径穿越。默认数据目录 `data/sessions/`，测试可传 `sessions_dir=tmp_path` 隔离。
- F8 的“每一步自动保存、追问状态写入、报告引用落盘”由成员 2/4 在接入状态机时调用本存储层完成；本包只负责可靠读写与契约校验。

## 7. 脱敏样例怎么用

`scripts/make_demo_sessions.py` 生成两份**完全虚构**的样例，数据均标有“虚构/脱敏”字样，不代表真实面试结果：

| 文件 | 场景 | 可给谁用 |
| --- | --- | --- |
| `data/samples/s_demo_in_progress.json` | 即时反馈、进行中，已回答 1 题、含 1 条逐题反馈 | 成员 4 调进行中页面/即时点评；成员 2 看 `QuestionFeedback` |
| `data/samples/s_demo_completed.json` | 结束后统一反馈、已完成，总分 82，有逐题反馈与综合报告 | 成员 4 调复盘/历史列表；成员 5 测报告渲染与统计 |

查看样例：

```powershell
.\.venv\Scripts\python.exe -c "from src.history_store import list_sessions; from pathlib import Path; import json; print(json.dumps(list_sessions(sessions_dir=Path('data/samples')), ensure_ascii=False, indent=2))"
```

需要重置为初始样例时运行 `python scripts\make_demo_sessions.py`（只覆盖 `data/samples/` 两个演示文件，不动 `data/sessions/`）。

## 8. 并行开工交接

| 成员 | 现在就可以开始 | 依赖本包的部分 |
| --- | --- | --- |
| 2 Prompt/面试 | 已交付 `src/prompts.py`、`src/interview.py`；接口、验证与限制见 `docs/member2_交付说明.md` | `InterviewState`、`QuestionFeedback`、`EvaluationReport` 字段；模型统一走 `LLMClient.chat_json` |
| 3 简历优化 | 虚构 JD/简历样例、DOCX 段落/表格解析、改写输出 | `ResumeAnalysis`、`MatchItem`、`RewritePair`；先保证字段与脱敏约束 |
| 4 前端 | 页面线框、状态与空态/错误态、历史列表 | 直接渲染 `data/samples` 两份 JSON；模型调用不得在前端直接拼 SDK |
| 5 测试/安全 | 测试矩阵、提示词注入/超范围用例、统计脚本 | 可直接断言 `fail` 信封、用 `history_store` 做损坏/越界测试；至少一项安全措施用真实运行结果验收 |
| 6 文档/展示 | 会议模板、报告框架、PPT 提纲、目录归档 | 本 README 与 `docs/开工交付说明.md` 作为工程状态证据，不编造测试结果 |

共同约定：不要改名或删除公共字段；确需扩展先在组内同步。跨模块只交换约定字段，不读取其他模块内部实现。详见报告第 4、5、6、8 节。

## 9. GitHub 协作流程

仓库地址：<https://github.com/lkpdada/resume-interview-assistant>。`main` 保持随时可克隆、可测试、可演示；每人使用自己的工作分支，通过合并请求（PR）合入，不直接在 `main` 上堆积未验证改动。

| 成员 | 建议分支 | 主要改动范围 |
| --- | --- | --- |
| 1 组长 / 公共架构与模型接入 | `feat/infra-core` | `src/contracts.py`、`src/llm_client.py`、`src/history_store.py`、集成与评审 |
| 2 Prompt / 面试状态机与评估 | `feat/interview-engine` | `src/prompts.py`、`src/interview.py` |
| 3 简历解析与优化 | `feat/resume-optimizer` | `src/resume.py` 及对应自测 |
| 4 产品与前端 | `feat/web-ui` | `app.py`、`src/ui.py` |
| 5 测试、评估与安全 | `feat/tests-safety` | `src/safety.py`、`tests/`、评估脚本与结果 |
| 6 文档、展示与归档 | `docs/report-demo` | `docs/`、报告、PPT、Demo 脚本与过程记录 |

分支名可按实际需要调整，原则是**一人一支线、一个 PR 只做一件事**。第一次贡献的操作顺序：

1. **准备分支**：先 `git clone https://github.com/lkpdada/resume-interview-assistant.git`，然后 `cd resume-interview-assistant`。之后每次开工先 `git switch main`、`git pull --ff-only`，再 `git switch -c feat/resume-optimizer main`（换成自己的分支名）。
2. **本地开发并自检**：只改本人模块；运行 `pytest` 与相关脚本。需要给主分支演示的样例或接口变更要先同步给依赖它的成员。
3. **提交前检查**：用 `git status` 和 `git diff` 核对改动，只 `git add` 本次相关文件；提交信息写清类型、模块、做了什么，例如 `feat(resume): parse docx paragraphs and tables`。
4. **推送并开 PR**：`git push -u origin feat/resume-optimizer`；在 GitHub 打开绿色的 **Compare & pull request**（比较并创建合并请求），基准分支（base）选 `main`、比较分支（compare）选自己的分支，按模板填写改动、验证命令和证据。等待离线持续集成（CI）通过及至少一名相关模块负责人或组长审阅。
5. **合并与同步**：组内确认后由审阅人合并（优先 **Create a merge commit**，即创建合并提交并保留完整历史）；作者再 `git switch main`、`git pull --ff-only`，从最新 `main` 开下一次分支。图形界面的逐步操作见组长开题报告附录 A（GitHub Desktop + GitHub 网页）。

协作红线：

- 不提交 `.env`、`.streamlit/secrets.toml`、`.venv/`、真实简历、真实面试记录或未脱敏截图；**不要用 `git add -f` 强行加入被忽略的文件**。
- 不覆盖别人的代码；发现冲突、未通过的测试或看不懂的提示先保留现场并找模块负责人/组长处理，不直接 `git reset --hard`、不强制推送。
- 如真实 Key 被误推送到远端，立即到平台作废/轮换 Key；仅删除提交不能消除已泄露风险。

## 10. 安全与数据边界

- 真实 `.env`、`.streamlit/secrets.toml`、`.venv/`、真实会话 `data/sessions/*.json` 均不提交。
- 样例、测试、PPT 只用虚构或彻底脱敏材料；不要上传真实姓名、电话、学校和公司信息。
- 失败时保留原文件；不以 0 分冒充未评分；不确定信息标注待确认，不编造经历或结果。
- 本包没有网络扫描、系统配置修改、删除用户文件等行为；运行脚本只会写入项目内指定目录。
