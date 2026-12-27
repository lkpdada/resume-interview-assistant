# -*- coding: utf-8 -*-
r"""简历优化与模拟面试助手 —— Streamlit 正式 Web 入口（成员 4）。

职责边界（项目分工表 / README 第 2、8 节）：
- 本文件只负责页面元信息与视觉样式，全部 F1–F8 交互逻辑在 src/ui.py。
- 不拼 Prompt、不调用 llm_client、不硬编码密钥、不改动公共契约字段。
- 业务模块尚未合入时，src/ui.py 以「样例演练」模式使用虚构脱敏样例渲染，
  展示内容明确标注为样例，不冒充真实模型输出。

启动方式（项目根目录）：
    .venv\Scripts\python.exe -m streamlit run app.py
"""

from __future__ import annotations

import streamlit as st

from src import ui

# 必须在任何 st.* 渲染调用之前设置页面元信息
st.set_page_config(
    page_title="简历优化与模拟面试助手",
    page_icon="📝",
    layout="wide",
    initial_sidebar_state="expanded",
)

# 视觉样式：深蓝底色 + 香槟金点缀、圆角卡片与胶囊按钮；仅影响展示，不涉及业务逻辑
st.markdown(
    """
    <style>
    :root {
        --navy: #132238;
        --navy-soft: #1d3452;
        --gold: #b89a6a;
        --gold-soft: #f5ede0;
        --muted: #64748b;
        --line: #e3e8ef;
        --bg: #f6f8fb;
    }
    .stApp { background-color: var(--bg); }
    .block-container { padding-top: 1.4rem; padding-bottom: 3rem; max-width: 1320px; }

    .ui-hero {
        background: linear-gradient(120deg, var(--navy) 0%, var(--navy-soft) 100%);
        color: #ffffff;
        border-radius: 18px;
        padding: 22px 28px;
        margin-bottom: 18px;
        border: 1px solid rgba(184,154,106,0.35);
    }
    .ui-hero h1 { margin: 0 0 6px 0; font-size: 1.6rem; font-weight: 700; letter-spacing: .02em; }
    .ui-hero p { margin: 0; color: #d7e2f0; font-size: .92rem; }
    .ui-badge {
        display: inline-block;
        padding: 4px 14px;
        border-radius: 999px;
        font-size: .78rem;
        font-weight: 600;
        letter-spacing: .03em;
        margin-left: 10px;
        vertical-align: middle;
    }
    .ui-badge-demo { background: var(--gold-soft); color: #8a6c3d; border: 1px solid var(--gold); }
    .ui-badge-backend { background: #e3f4ec; color: #1e6b4a; border: 1px solid #9fd6bc; }

    .ui-steps { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 16px; }
    .ui-step {
        padding: 7px 16px; border-radius: 999px; font-size: .84rem;
        background: #ffffff; color: var(--muted); border: 1px solid var(--line);
    }
    .ui-step-active {
        background: var(--navy); color: #ffffff; border-color: var(--navy); font-weight: 600;
    }
    .ui-step-done {
        background: var(--gold-soft); color: #8a6c3d; border-color: #e3cda9;
    }

    .ui-section {
        background: #ffffff; border: 1px solid var(--line); border-radius: 16px;
        padding: 20px 22px; margin-bottom: 16px;
    }
    .ui-section-title {
        font-size: 1.05rem; font-weight: 700; color: var(--navy);
        margin: 0 0 4px 0; padding-left: 12px; border-left: 4px solid var(--gold);
    }
    .ui-section-sub { font-size: .84rem; color: var(--muted); margin: 0 0 14px 16px; }

    div.stButton > button:first-child, div.stDownloadButton > button:first-child {
        border-radius: 999px; padding: 8px 22px; font-weight: 600;
        border: 1px solid var(--navy);
    }
    div.stButton > button[kind="primary"]:first-child {
        background: var(--navy); color: #ffffff; border-color: var(--navy);
    }
    div.stButton > button[kind="primary"]:first-child:hover {
        background: var(--navy-soft); color: #ffffff; border-color: var(--gold);
    }

    .ui-compare-original {
        background: #fbf4f4; border: 1px solid #efd6d6; border-radius: 12px; padding: 12px 16px;
    }
    .ui-compare-suggested {
        background: #f2f8f4; border: 1px solid #cde5d6; border-radius: 12px; padding: 12px 16px;
    }
    .ui-label { font-size: .78rem; font-weight: 700; letter-spacing: .04em; color: var(--muted); }

    [data-testid="stSidebar"] { background-color: #ffffff; border-right: 1px solid var(--line); }
    [data-testid="stSidebar"] h2, [data-testid="stSidebar"] h3 { color: var(--navy); }
    </style>
    """,
    unsafe_allow_html=True,
)

ui.main()
