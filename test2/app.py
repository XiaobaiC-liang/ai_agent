import time
from datetime import datetime
from io import BytesIO
from pathlib import Path
import re
import json
import difflib

import streamlit as st
from agent.react_agent import ReactAgent
from utils.path_tool import get_abs_path

# 标题
st.title("智扫通机器人智能客服")
st.divider()

if "agent" not in st.session_state:
    st.session_state["agent"] = ReactAgent()

if "message" not in st.session_state:
    st.session_state["message"] = []


def load_chart_templates() -> list[dict]:
    templates_path = Path(get_abs_path("config/chart_templates.json"))
    if not templates_path.exists():
        return []

    try:
        with open(templates_path, "r", encoding="utf-8") as f:
            payload = json.load(f)
    except Exception:
        return []

    if isinstance(payload, list):
        return payload
    return payload.get("templates", [])


def resolve_chart_type(user_prompt: str) -> str:
    """
    从模板库中根据关键词/别名/模糊匹配推断图类型。
    """
    prompt = (user_prompt or "").lower()
    templates = load_chart_templates()

    best_match = None
    best_score = 0.0
    for item in templates:
        chart_type = item.get("chart_type")
        aliases = item.get("aliases", [])
        for alias in aliases:
            alias_norm = str(alias).lower()
            if alias_norm and alias_norm in prompt:
                return chart_type

            score = difflib.SequenceMatcher(None, alias_norm, prompt).ratio()
            if score > best_score:
                best_score = score
                best_match = chart_type

    if best_match and best_score >= 0.25:
        return best_match

    return "折线图"


def parse_chart_request(user_prompt: str) -> dict[str, str] | None:
    """
    解析类似“xxx.xlsx的折线图展示”或“请把xxx.xlsx做成柱状图”的请求。
    """
    prompt = (user_prompt or "").strip()
    file_match = re.search(r"([^\s,，。；;:：]+\.xlsx)", prompt, re.IGNORECASE)
    if not file_match:
        return None

    chart_type = resolve_chart_type(prompt)

    # 避免任意路径访问，只允许文件名
    file_name = Path(file_match.group(1)).name
    return {"file_name": file_name, "chart_type": chart_type}


def build_chart_from_excel(file_name: str, chart_type: str) -> tuple[bytes | None, str]:
    """
    从 data 目录中的 Excel 文件生成图表 PNG。
    """
    try:
        import pandas as pd
        import matplotlib.pyplot as plt
    except ImportError:
        return None, "缺少依赖：请安装 pandas 与 matplotlib（pip install pandas matplotlib openpyxl）"

    input_path = Path(file_name)
    if input_path.is_absolute():
        file_path = input_path
    else:
        file_path = Path(get_abs_path(f"data/{Path(file_name).name}"))

    if not file_path.exists():
        return None, f"未找到文件：`{file_path}`"

    try:
        df = pd.read_excel(file_path)
    except Exception as e:
        return None, f"读取 Excel 失败：{str(e)}"

    if df.empty or len(df.columns) < 2:
        return None, "表格数据不足，至少需要 1 个横轴列和 1 个数值列。"

    x_col = df.columns[0]
    y_cols = [c for c in df.columns[1:] if pd.api.types.is_numeric_dtype(df[c])]

    # 如果原始类型不是数值，尝试强制转换
    if not y_cols:
        for col in df.columns[1:]:
            converted = pd.to_numeric(df[col], errors="coerce")
            if converted.notna().any():
                df[col] = converted
                y_cols.append(col)

    if not y_cols:
        return None, "未找到可绘制的数值列，请检查 Excel 内容。"

    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "SimSun", "Arial Unicode MS"]
    plt.rcParams["axes.unicode_minus"] = False

    fig, ax = plt.subplots(figsize=(10, 5))
    for y_col in y_cols:
        if chart_type == "柱状图":
            ax.bar(df[x_col].astype(str), df[y_col], label=str(y_col), alpha=0.75)
        elif chart_type == "面积图":
            ax.plot(df[x_col].astype(str), df[y_col], label=str(y_col), linewidth=2)
            ax.fill_between(df[x_col].astype(str), df[y_col], alpha=0.2)
        else:
            ax.plot(df[x_col].astype(str), df[y_col], marker="o", linewidth=2, label=str(y_col))

    ax.set_title(f"{file_name} - {chart_type}")
    ax.set_xlabel(str(x_col))
    ax.set_ylabel("数值")
    ax.legend()
    ax.grid(alpha=0.25)
    plt.xticks(rotation=30, ha="right")
    plt.tight_layout()

    img_buffer = BytesIO()
    fig.savefig(img_buffer, format="png", dpi=150)
    plt.close(fig)
    img_buffer.seek(0)
    return img_buffer.getvalue(), ""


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
    with st.chat_message(message["role"]):
        st.write(message["content"])
        if message.get("image_bytes"):
            st.image(message["image_bytes"], caption=message.get("image_caption", "图表预览"), use_container_width=True)
            st.download_button(
                label="下载图表PNG",
                data=message["image_bytes"],
                file_name=message.get("image_name", f"chart_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"),
                mime="image/png",
                key=f"download_{message.get('image_name', datetime.now().timestamp())}",
            )

def user_intent_generate_report(user_prompt: str) -> bool:
    """仅当用户明确要「生成/导出/下载」报表或 PDF 时才为 True，避免「报告」等日常用语误触。"""
    text = (user_prompt or "").strip()
    if not text:
        return False
    return bool(
        re.search(
            r"(生成|导出|下载|制作|输出|打印).{0,10}(报表|分析报告|总结报告|pdf|PDF)|"
            r"(报表|分析报告|总结报告).{0,10}(生成|导出|下载|制作|输出|打印)|"
            r"(下载|导出).{0,6}pdf|"
            r"pdf.{0,6}(报表|报告|下载|导出)|"
            r"生成.{0,8}报表",
            text,
            re.IGNORECASE,
        )
    )


# 仅当「最后一轮」助手回复被标为报表场景时才显示 PDF（避免旧报表会话污染后续普通问答）
latest_assistant_msg = next(
    (msg for msg in reversed(st.session_state["message"]) if msg["role"] == "assistant"),
    None,
)
latest_report_message = (
    latest_assistant_msg["content"]
    if latest_assistant_msg and latest_assistant_msg.get("is_report", False)
    else None
)
if latest_report_message:
    report_bytes = create_pdf_report(latest_report_message)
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
    is_report_request = user_intent_generate_report(prompt)

    chart_req = parse_chart_request(prompt)
    if chart_req and re.search(r"(图|chart|plot|展示|生成|绘制)", prompt, re.IGNORECASE):
        with st.spinner("正在读取 Excel 并生成图表..."):
            image_bytes, err_msg = build_chart_from_excel(chart_req["file_name"], chart_req["chart_type"])

        if image_bytes is not None:
            assistant_content = f"已根据 `data/{chart_req['file_name']}` 生成{chart_req['chart_type']}。"
            with st.chat_message("assistant"):
                st.write(assistant_content)
                st.image(image_bytes, caption=f"{chart_req['file_name']} - {chart_req['chart_type']}", use_container_width=True)
                st.download_button(
                    label="下载图表PNG",
                    data=image_bytes,
                    file_name=f"{Path(chart_req['file_name']).stem}_{chart_req['chart_type']}.png",
                    mime="image/png",
                )
            st.session_state["message"].append({
                "role": "assistant",
                "content": assistant_content,
                "image_bytes": image_bytes,
                "image_caption": f"{chart_req['file_name']} - {chart_req['chart_type']}",
                "image_name": f"{Path(chart_req['file_name']).stem}_{chart_req['chart_type']}.png",
                "is_report": False,
            })
        else:
            assistant_content = f"图表生成失败：{err_msg}"
            st.chat_message("assistant").write(assistant_content)
            st.session_state["message"].append(
                {"role": "assistant", "content": assistant_content, "is_report": False}
            )
        st.rerun()
    else:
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
            st.session_state["message"].append(
                {"role": "assistant", "content": assistant_content, "is_report": is_report_request}
            )
            print(assistant_content)
            st.rerun()
