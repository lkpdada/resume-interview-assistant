# 成员 4｜GitHub 网页版提交与 PR 指引（不用装任何软件）

> 仓库：`https://github.com/lkpdada/resume-interview-assistant`
> 目标分支：`feat/web-ui`（从 `main` 新建）　→　最终向 `main` 发起 Pull Request
> 已为你整理好一个纯净的「网页版上传包」，共 14 个文件、1.7 MB，可直接拖进网页。

---

## 零、先确认你有没有直接上传的权限

打开 https://github.com/lkpdada/resume-interview-assistant 并登录 GitHub。

- **看文件列表上方有没有 `Add file`（添加文件）绿色按钮**：有 → 你是协作者，走【路线 A】。
- **看不到 `Add file`，或上传时提示没有权限**：先点右上角 `Fork`（复刻）按钮，把仓库复制到你自己账号下，再走【路线 B】。

> 若页面加载慢或报错，先确认 VPN 已开启并稳定，再刷新页面。

---

## 路线 A：有写权限，直接在团队仓库操作（推荐）

### 第 1 步：新建自己的分支 `feat/web-ui`

1. 在仓库首页，找到文件列表左上方显示 **`main`** 的分支下拉框（写着 `Branch: main` 或 `main` ▾），点开它。
2. 在输入框里输入 `feat/web-ui`。
3. 下方会出现 **`Create branch: feat/web-ui from main`**（从 main 创建分支），点它。
4. 页面左上角的分支名应变成 `feat/web-ui`。**确认这一步成功再继续，千万不要直接提交到 `main`。**

### 第 2 步：上传文件（一次拖完）

1. 确保当前分支仍是 `feat/web-ui`。
2. 点文件列表上方的 **`Add file` ▾ → `Upload files`**（上传文件）。
3. 打开电脑上这个文件夹：
   `D:\WorkBuddy_job\job_24_简历助手成员4前端\网页版上传包`
4. **全选里面的 3 项：`app.py`、`src` 文件夹、`docs` 文件夹**，一起拖进网页的虚线框（或点 `choose your files` 选择这 3 项）。
   - 注意：拖的是这 3 项本身，**不要把外层的「网页版上传包」文件夹整个拖进去**，否则文件会多套一层目录。
   - `app.py` 与仓库现有同名：在同一目录上传会覆盖旧占位页；如果页面提示「文件已存在」而没覆盖，先按下方「常见问题 1」处理。
5. 等待全部 14 个文件上传完成，页面下方会出现绿色对勾和文件清单。

### 第 3 步：填写提交信息并真正提交

1. 在 **`Commit message`**（提交信息）里填：

   ```
   feat(ui): implement F1-F8 Streamlit interface with sample drill and history
   ```

2. 下方选择 **`Commit directly to the feat/web-ui branch`**（直接提交到 feat/web-ui 分支）。**不要选 `Create a new branch`**，因为第 1 步已经建好分支了。
3. 点绿色 **`Commit changes`**（提交更改）。
4. 稍等几秒，页面回到 `feat/web-ui` 的文件列表，能看到新上传的 `src/ui.py`、`docs/member4/`、`docs/screenshots/`，说明提交成功。

### 第 4 步：发起 Pull Request（PR）

1. 提交成功后，文件列表上方会出现黄色横幅 **`Compare & pull request`**，点它。
   （若没看到，点顶部 `Pull requests` → `New pull request`。）
2. 核对两个分支：
   - **base**（合并到哪）：`lkpdada/resume-interview-assistant` 的 **`main`**
   - **compare**（从哪合并）：**`feat/web-ui`**
3. 标题填：

   ```
   成员4｜实现 F1–F8 Streamlit 前端界面与样例演练（feat/web-ui）
   ```

4. 描述框直接粘贴下方【PR 描述草稿】。
5. 点绿色 **`Create pull request`**。完成后把 PR 链接发到小组群，请成员 1 或组员审阅；CI 通过且至少一人审阅后再由有权限的同学点 `Merge pull request`。

---

## 路线 B：没有写权限，先 Fork 再提交

1. 打开 https://github.com/lkpdada/resume-interview-assistant，点右上角 **`Fork`** → **`Create fork`**，等它复制到你自己的账号（如 `你的用户名/resume-interview-assistant`）。
2. 进入**你自己 Fork 出来的仓库**，按【路线 A】的第 1～3 步建 `feat/web-ui`、拖入上传包、提交。
3. 回到**原团队仓库**页面，点 `Pull requests` → `New pull request` → **`Compare across forks`**：
   - base：`lkpdada/resume-interview-assistant` 的 `main`
   - head fork / compare：选你自己的 Fork 与其 `feat/web-ui` 分支
4. 填标题与描述（同路线 A），点 **`Create pull request`**。

---

## PR 描述草稿（可直接复制粘贴）

```markdown
## 改动内容
- 成员 4 负责的 F1–F8 Streamlit 界面：重写 app.py，新增 src/ui.py。
- 覆盖材料输入与脱敏提醒、诊断与 STAR 改写展示、反馈时机与题量设置、
  即时/结束后统一双模式模拟面试、综合报告与逐题回看、F8 历史列表与切换、
  加载/空/错误状态；仅按 src/contracts.py v0.1 字段渲染，不拼 Prompt、不读密钥。
- 附 docs/screenshots 8 张真实运行截图与 docs/member4 操作说明、贡献声明、回归记录。

## 如何验证
- [x] pytest -q（39 passed）
- [x] scripts/llm_smoke.py --offline（成功，未联网）
- [x] 本机 streamlit run app.py，按 docs/member4/界面操作说明.md 走通样例演练与双反馈模式，
      证据见 docs/member4/界面回归与证据记录.md

## 安全与协作自查
- [x] 只修改本人负责的 app.py、src/ui.py 及本人文档/截图，未改公共契约
- [x] 无 .env、密钥、.venv、真实简历或真实会话数据；截图全部为虚构脱敏样例
- [x] 已在 src/ui.py 预留 BackendAdapter 绑定位，待成员 2/3 模块冻结接口后联调

## 已知限制
- 成员 2/3/5 业务模块尚未合入，当前为样例演练模式，未接入真实模型评分与 .docx 解析；
- F8 自动保存责任需与成员 2 确认后再将 AUTO_SAVE_BY_UI 置为 False。
```

---

## 常见问题（新手最易卡住的地方）

**1. 上传时提示 `app.py` 已存在 / 没有覆盖旧文件**
先在当前 `feat/web-ui` 分支点进根目录的 `app.py` → 右上角垃圾桶或 `...` → `Delete file` → 提交删除（同样选直接提交到 `feat/web-ui`）；然后回到 `Add file → Upload files` 重新只拖入 `app.py`，再提交一次即可。分两次提交不影响最终 PR 结果。

**2. 网页提示 `Protected branch` 或不能上传**
说明该分支受保护；先按第 1 步新建 `feat/web-ui`，绝不要往 `main` 直接传。若仍被拦，走【路线 B】Fork。

**3. 上传后目录变成 `网页版上传包/app.py`**
说明把外层文件夹整个拖进去了。在该分支点进 `网页版上传包` 文件夹，把里面的文件逐个删除（或删掉文件夹后再重传），然后按第 2 步只拖 `app.py`、`src`、`docs` 三项。

**4. 提交后 GitHub 页面一直转圈 / 报网络错误**
VPN 切到稳定节点后刷新；不要重复连点提交按钮，先刷新看是否已经提交成功。

**5. 上传被 `Push protection` 拦截**
说明检测到疑似密钥。本次 14 个文件已扫描过，正常不会触发；若真被拦，先截图发群里，不要强行绕过或改文件塞密钥。

---

## 上传包文件清单（14 个，1.7 MB）

| 仓库路径 | 作用 |
|---|---|
| `app.py` | 覆盖成员 1 的占位入口；Streamlit 启动页与深蓝＋香槟金样式 |
| `src/ui.py` | 成员 4 全部界面逻辑（F1–F8 五阶段＋历史页） |
| `docs/screenshots/01_*.png` ～ `08_*.png` | 8 张真实运行截图 |
| `docs/member4/界面操作说明.md` | 操作说明 |
| `docs/member4/成员4_贡献声明.md` | 本人 262 字贡献声明 |
| `docs/member4/界面回归与证据记录.md` | 回归证据记录 |
| `docs/member4/GitHub提交与PR指引.md` | 本指引 |

> 上传包里**不含** `.venv/`、`.env`、`data/sessions/*.json`、`.git/`，也不含任何真实简历或密钥。

---

## 提交前自查清单

- □ 当前分支是 `feat/web-ui`，不是 `main`
- □ 上传的只有上述 14 个文件，目录层级与表格一致（没有多套一层文件夹）
- □ 无 `.env`、API Key、真实简历、真实会话 JSON、`.venv`
- □ 离线单测与冒烟已实际执行并如实记录
- □ 截图来自真实运行，全部为虚构脱敏样例
- □ PR 说明写清改了什么、怎么测、已知限制

## 红线

遇到冲突、红叉、权限错误：**不删库、不删别人分支、不强推、不把密钥写进文件**；先截图发群里，由成员 1 一起处理。
