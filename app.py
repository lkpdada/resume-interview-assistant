"""Streamlit 入口占位页（成员 4 负责实现正式 F1–F8 界面）。

成员 1 的开工解锁包只保证依赖可导入、样例可读取；本文件用于确认环境可用，
不是最终演示界面，也不会主动调用模型或产生费用。
"""

from pathlib import Path

import streamlit as st

from src.contracts import CONTRACT_VERSION
from src.history_store import list_sessions

# 中文仅用于界面显示；本地会话仍保存契约规定的英文枚举值，不能因翻译而改字段。
_FEEDBACK_MODE_LABELS = {
    "immediate": "即时反馈",
    "deferred": "结束后统一反馈",
}
_DISPLAY_STATUS_LABELS = {
    "in_progress": "进行中",
    "completed": "已完成",
}

st.set_page_config(page_title="简历优化与模拟面试助手", page_icon="📝", layout="wide")
st.title("简历优化与模拟面试助手")
st.caption("组内开发骨架 · 开工解锁包 v0.1 · 成员 4 将在此实现正式交互界面")

st.subheader("当前可用基础模块")
st.markdown(
    f"""
- 公共契约 **v{CONTRACT_VERSION}**：统一信封、错误码、共享数据结构。
- 模型调用：`src/llm_client.py`，支持非流式对话与结构化 JSON 校验。
- 本地持久化：`src/history_store.py`，读写、列表、损坏文件隔离。
- 本页面仅为环境自检占位；请勿把样例结果当成本组真实验收记录。
"""
)

samples_dir = Path(__file__).resolve().parent / "data" / "samples"
listing = list_sessions(sessions_dir=samples_dir)
st.subheader("可用脱敏样例（F8）")
if listing["state"] == "success":
    for item in listing["data"]["sessions"]:
        mode = _FEEDBACK_MODE_LABELS.get(item["feedback_mode"], item["feedback_mode"])
        status = _DISPLAY_STATUS_LABELS.get(item["display_status"], item["display_status"])
        st.write(
            f"**{item['record_id']}** · {mode} · {status} · "
            f"回答 {item['answered_count']}/{item['question_count']} · "
            f"综合得分 {item['total_score'] if item['total_score'] is not None else '待生成'}"
        )
else:
    st.error(listing["message"])

st.info("下一步由成员 4 按公共字段渲染正式页面；成员 2/3/5 可先用样例并行开发。")
