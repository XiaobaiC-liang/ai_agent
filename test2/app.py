import time
from datetime import datetime
from io import BytesIO
from pathlib import Path
import re

import streamlit as st
from agent.react_agent import ReactAgent

# 标题
st.title("智扫通机器人智能客服")
st.divider()

if "agent" not in st.session_state:
    st.session_state["agent"] = ReactAgent()

if "message" not in st.session_state:
    st.session_state["message"] = []


def create_pdf_report(content: str) -> bytes | None:
    """将 Markdown 文本内容生成为 PDF 二进制数据。"""
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.platypus import (
            ListFlowable,
            ListItem,
            Paragraph,
            Preformatted,
            SimpleDocTemplate,
            Spacer,
        )
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
    except ImportError:
        return None

    def pick_cjk_font() -> str:
        """优先选择系统中文字体，避免中文乱码。"""
        font_candidates = [
            ("MicrosoftYaHei", r"C:\Windows\Fonts\msyh.ttc"),
            ("SimSun", r"C:\Windows\Fonts\simsun.ttc"),
            ("SimHei", r"C:\Windows\Fonts\simhei.ttf"),
        ]
        for font_name, font_path in font_candidates:
            if Path(font_path).exists():
                pdfmetrics.registerFont(TTFont(font_name, font_path))
                return font_name
        return "Helvetica"

    def inline_md_to_rich_text(text: str) -> str:
        """把常见行内 Markdown 转成 reportlab Paragraph 可识别的富文本。"""
        escaped = (
            text.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )
        escaped = re.sub(r"`([^`]+)`", r"<font name='Courier'>\1</font>", escaped)
        escaped = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", escaped)
        escaped = re.sub(r"__([^_]+)__", r"<b>\1</b>", escaped)
        escaped = re.sub(r"\*([^*]+)\*", r"<i>\1</i>", escaped)
        escaped = re.sub(r"_([^_]+)_", r"<i>\1</i>", escaped)
        return escaped

    buffer = BytesIO()
    font_name = pick_cjk_font()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
    )

    styles = getSampleStyleSheet()
    base_style = ParagraphStyle(
        "BaseCN",
        parent=styles["BodyText"],
        fontName=font_name,
        fontSize=11,
        leading=16,
        spaceBefore=2,
        spaceAfter=4,
    )
    code_style = ParagraphStyle(
        "CodeCN",
        parent=base_style,
        fontName="Courier",
        fontSize=9.5,
        leading=13,
        backColor=colors.HexColor("#f5f5f5"),
        borderPadding=5,
    )
    h1_style = ParagraphStyle("H1CN", parent=base_style, fontSize=18, leading=24, spaceBefore=8, spaceAfter=8)
    h2_style = ParagraphStyle("H2CN", parent=base_style, fontSize=15, leading=20, spaceBefore=6, spaceAfter=6)
    h3_style = ParagraphStyle("H3CN", parent=base_style, fontSize=13, leading=18, spaceBefore=4, spaceAfter=4)

    story = []
    lines = (content or "").splitlines()
    if not lines:
        lines = [""]

    in_code_block = False
    code_lines: list[str] = []
    bullet_items: list[str] = []
    ordered_items: list[str] = []

    def flush_code():
        nonlocal code_lines
        if code_lines:
            story.append(Preformatted("\n".join(code_lines), style=code_style))
            story.append(Spacer(1, 4))
            code_lines = []

    def flush_lists():
        nonlocal bullet_items, ordered_items
        if bullet_items:
            flow = ListFlowable(
                [ListItem(Paragraph(inline_md_to_rich_text(item), base_style)) for item in bullet_items],
                bulletType="bullet",
                start="circle",
                leftIndent=14,
            )
            story.append(flow)
            story.append(Spacer(1, 4))
            bullet_items = []
        if ordered_items:
            flow = ListFlowable(
                [ListItem(Paragraph(inline_md_to_rich_text(item), base_style)) for item in ordered_items],
                bulletType="1",
                leftIndent=14,
            )
            story.append(flow)
            story.append(Spacer(1, 4))
            ordered_items = []

    for line in lines:
        stripped = line.strip()

        if stripped.startswith("```"):
            flush_lists()
            if in_code_block:
                flush_code()
                in_code_block = False
            else:
                in_code_block = True
            continue

        if in_code_block:
            code_lines.append(line)
            continue

        bullet_match = re.match(r"^\s*[-*+]\s+(.*)$", line)
        ordered_match = re.match(r"^\s*\d+\.\s+(.*)$", line)
        if bullet_match:
            flush_code()
            ordered_items = []
            bullet_items.append(bullet_match.group(1))
            continue
        if ordered_match:
            flush_code()
            bullet_items = []
            ordered_items.append(ordered_match.group(1))
            continue

        flush_code()
        flush_lists()

        if stripped == "":
            story.append(Spacer(1, 4))
            continue

        if stripped.startswith("### "):
            story.append(Paragraph(inline_md_to_rich_text(stripped[4:]), h3_style))
            continue
        if stripped.startswith("## "):
            story.append(Paragraph(inline_md_to_rich_text(stripped[3:]), h2_style))
            continue
        if stripped.startswith("# "):
            story.append(Paragraph(inline_md_to_rich_text(stripped[2:]), h1_style))
            continue

        story.append(Paragraph(inline_md_to_rich_text(line), base_style))

    flush_code()
    flush_lists()
    doc.build(story)
    buffer.seek(0)
    return buffer.getvalue()


for message in st.session_state["message"]:
    st.chat_message(message["role"]).write(message["content"])

# 下载最新 assistant 消息的 PDF 报表
latest_assistant_message = next(
    (msg["content"] for msg in reversed(st.session_state["message"]) if msg["role"] == "assistant"),
    None,
)
if latest_assistant_message:
    report_bytes = create_pdf_report(latest_assistant_message)
    if report_bytes is None:
        st.info("请先安装 reportlab 后即可下载 PDF：pip install reportlab")
    else:
        st.download_button(
            label="下载PDF报表",
            data=report_bytes,
            file_name=f"report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf",
            mime="application/pdf",
        )

# 用户输入提示词
prompt = st.chat_input()

if prompt:
    st.chat_message("user").write(prompt)
    st.session_state["message"].append({"role": "user", "content": prompt})

    response_messages = []
    with st.spinner("智能客服思考中..."):
        res_stream = st.session_state["agent"].execute_stream(prompt)

        def capture(generator, cache_list):

            for chunk in generator:
                cache_list.append(chunk)

                for char in chunk:
                    time.sleep(0.01)
                    yield char

        st.chat_message("assistant").write_stream(capture(res_stream, response_messages))
        assistant_content = response_messages[-1]
        st.session_state["message"].append({"role": "assistant", "content": assistant_content})
        print(assistant_content)
        st.rerun()
