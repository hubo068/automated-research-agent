"""Export a manuscript and evidence package from a frozen research-task snapshot."""

from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import tempfile
import threading
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from research import (
    AUTHOR_FIELDS,
    generate_draft,
    manuscript_author_block,
    manuscript_author_policy,
    manuscript_authors,
    strip_manuscript_author_block,
)


PLOT_LOCK = threading.Lock()
COLORS = ("#087D75", "#316BA4", "#C66827", "#754DA4", "#7D7D2C", "#A94C63")
PROFILE_FIELDS = (
    ("dataset", "数据集"), ("protocol", "评测协议"), ("baseline", "基线"),
    ("hypotheses", "研究假设"), ("constraints", "实验约束"),
    ("availability", "数据和代码可用性"), ("ethics", "伦理声明"),
    ("funding", "经费来源"), ("conflicts", "利益冲突"),
)


def _number(value):
    try:
        return value if type(value) in (int, float) and math.isfinite(value) else None
    except OverflowError:
        return None


def _records(task):
    for record in task.get("metrics") or []:
        name = str(record.get("name") or "").strip()
        value = _number(record.get("value"))
        if name and value is not None:
            yield {
                "name": name, "value": value, "step": _number(record.get("step")),
                "attempt": _number(record.get("attempt")), "time": str(record.get("time") or ""),
            }


def _data_rows(task, records):
    evaluation = task.get("evaluation") or {}
    checkpoints = evaluation.get("metrics") or []
    grouped = {}
    for record in records:
        grouped.setdefault(record["name"].casefold(), []).append(record)
    summary = []
    for name, values in grouped.items():
        spec = next((item for item in task.get("metricSpecs") or [] if str(item.get("name", "")).casefold() == name), {})
        if not spec and name == str(task.get("metric") or "").casefold():
            spec = {"direction": task.get("metricDirection"), "target": task.get("target")}
        summary.append({
            "metric": values[-1]["name"], "observations": len(values),
            "latest_recorded": values[-1]["value"],
            "direction": spec.get("direction"), "target": spec.get("target"),
        })
    comparisons = []
    outcome = evaluation.get("comparisons") or []
    for entry in outcome or task.get("literatureBenchmarks") or []:
        comparisons.append({key: entry.get(key) for key in
            ("reference", "metric", "direction", "value", "protocol", "comparable", "observed", "met")})
    return summary, checkpoints, comparisons


def _csv(columns, rows):
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        # Keep imported titles and metric labels inert when opened in a spreadsheet.
        safe = {key: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
                else value for key, value in row.items()}
        writer.writerow(safe)
    return output.getvalue().encode("utf-8-sig")


def _label(value):
    if value is None:
        return "—"
    if value is True:
        return "是"
    if value is False:
        return "否"
    if isinstance(value, float):
        return f"{value:.8g}"
    return str(value)


def _md(value):
    text = _label(value).replace("\r", " ").replace("\n", " ")
    return text.replace("|", r"\|")


def _table_markdown(headers, rows):
    return "\n".join([
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
        *("| " + " | ".join(_md(value) for value in row) + " |" for row in rows),
    ])


def _plots(records, summaries, comparisons, journal, demo, issues, english=False):
    if not records:
        return []
    try:
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure
        from matplotlib.font_manager import FontProperties
    except ImportError:
        issues.append("图件生成需要安装 matplotlib。当前包保留了可制图的原始指标表。")
        return []

    rules = "\n".join(map(str, journal.get("requirements") or []))
    dpi_mentions = [int(value) for value in re.findall(r"\b([1-9]\d{2,3})\s*dpi\b", rules, flags=re.I)]
    limits = journal.get("limits") or {}
    configured_dpi = _number(limits.get("figureDpi")) or 300
    dpi = int(max(300, configured_dpi, max(dpi_mentions, default=300)))
    if dpi > 1200:
        issues.append("期刊页面提及超过 1200 DPI 的要求，当前导出需要人工核对图件分辨率。")
        dpi = 1200
    formats = ["png", "pdf", "svg"]
    mentioned_formats = " ".join(map(str, limits.get("figureFormats") or [])) + " " + rules
    if re.search(r"\btiff?\b", mentioned_formats, flags=re.I):
        formats.append("tiff")
    if re.search(r"\beps\b", mentioned_formats, flags=re.I):
        formats.append("eps")

    winfonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    cjk = next((path for path in (winfonts / "msyh.ttc", winfonts / "simhei.ttf",
               Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
               Path("/System/Library/Fonts/PingFang.ttc")) if path.is_file()), None)
    label_font = FontProperties(fname=str(cjk)) if cjk else FontProperties(family="DejaVu Sans")
    primary_name = summaries[0]["metric"] if summaries else ""
    if summaries:
        primary_name = next((item["metric"] for item in summaries if item.get("target") is not None), primary_name)
    grouped = defaultdict(list)
    for record in records:
        grouped[record["name"].casefold()].append(record)
    figures = []

    def figure(stem, caption, fig):
        assets = {}
        FigureCanvasAgg(fig)
        for kind in formats:
            stream = io.BytesIO()
            options = {"dpi": dpi, "facecolor": "white", "bbox_inches": "tight"}
            if kind == "tiff":
                options["pil_kwargs"] = {"compression": "tiff_lzw"}
            fig.savefig(stream, format=kind, **options)
            assets[f"figures/{stem}.{kind}"] = stream.getvalue()
        figures.append((caption, assets))

    with PLOT_LOCK:
        prioritized = sorted(summaries, key=lambda item: (item["metric"] != primary_name, -item["observations"]))
        for summary in prioritized:
            if len(figures) >= 12:
                break
            name = summary["metric"]
            observations = grouped[name.casefold()]
            if len(observations) < 2:
                continue
            attempts = defaultdict(list)
            for record in observations:
                attempts[record["attempt"]].append(record)
            comparable_steps = all(
                all(item["step"] is not None for item in rows) and
                all(first["step"] < second["step"] for first, second in zip(rows, rows[1:]))
                for rows in attempts.values()
            )
            fig = Figure(figsize=(6.5, 3.25), layout="constrained")
            ax = fig.subplots()
            for index, (attempt, rows) in enumerate(attempts.items()):
                group_name = f"Attempt {attempt:g}" if attempt is not None else "Attempt not recorded"
                x = [row["step"] for row in rows] if comparable_steps else list(range(1, len(rows) + 1))
                ax.plot(x, [row["value"] for row in rows], color=COLORS[index % len(COLORS)],
                        linewidth=1.55, marker="o", markersize=3, label=group_name)
            target = _number(summary.get("target"))
            if target is not None:
                ax.axhline(target, color="#806222", ls="--", lw=1.2, label="Target")
            ax.set_xlabel("Recorded step" if comparable_steps else "Observation order within attempt")
            ax.set_ylabel(name, fontproperties=label_font)
            ax.set_title(("SIMULATED — " if demo else "") + "Recorded metric trajectory", loc="left")
            ax.grid(axis="y", color="#DCE4E5", linewidth=0.7)
            ax.spines[["right", "top"]].set_visible(False)
            if len(attempts) > 1 or target is not None:
                ax.legend(fontsize=8, ncols=min(3, len(attempts) + (target is not None)), frameon=False)
            index = len(figures) + 1
            caption = f"图 {index}．{name} 的逐次记录。横轴为{'已记录步数' if comparable_steps else '各轮观测顺序'}，各序列按已记录的轮次分组。"
            caption += " 虚线为配置目标。" if target is not None else ""
            caption += " 演示数据。" if demo else ""
            if english:
                axis = "recorded steps" if comparable_steps else "observation order within each attempt"
                caption = f"Figure {index}. Recorded {name} by {axis}, grouped by attempt."
                caption += " The dashed line denotes the preset target." if target is not None else ""
                caption += " Simulated data." if demo else ""
            figure(f"figure-{index:02d}", caption, fig)

        eligible = [item for item in comparisons if item.get("comparable") is True and
                    _number(item.get("value")) is not None and _number(item.get("observed")) is not None]
        for name in dict.fromkeys(item.get("metric") for item in eligible):
            rows = [item for item in eligible if item.get("metric") == name]
            values = {item["observed"] for item in rows}
            if len(values) != 1 or len(figures) >= 14:
                continue
            observed = next(iter(values))
            rows = rows[:8]
            fig = Figure(figsize=(6.5, max(2.7, 1.25 + 0.37 * (len(rows) + 1))), layout="constrained")
            ax = fig.subplots()
            order = list(range(len(rows) + 1))
            ax.scatter([observed] + [row["value"] for row in rows], order,
                       color=[COLORS[0]] + [COLORS[1]] * len(rows), s=48, zorder=3)
            ax.set_yticks(order, labels=["Current result"] + [f"Reference {index}" for index in range(1, len(rows) + 1)])
            ax.invert_yaxis()
            ax.set_xlabel(str(name or "Metric"), fontproperties=label_font)
            ax.set_title(("SIMULATED — " if demo else "") + "Results under declared comparable protocols", loc="left")
            ax.grid(axis="x", color="#DCE4E5", linewidth=0.7)
            ax.spines[["right", "top"]].set_visible(False)
            index = len(figures) + 1
            references = "；".join(f"{row_index}. {row.get('reference') or '未命名文献'}" for row_index, row in enumerate(rows, 1))
            caption = (f"图 {index}．{name} 的方案与研究员标记为可比的文献值。"
                       f"引用对应为 {references}。各点对应已登记数值。")
            caption += " 演示数据。" if demo else ""
            if english:
                refs = "; ".join(f"{i}. {row.get('reference') or 'Unnamed reference'}" for i, row in enumerate(rows, 1))
                caption = (f"Figure {index}. Recorded {name} compared with cited values that the researcher designated "
                           f"as protocol-compatible. Reference numbers: {refs}.")
                caption += " Simulated data." if demo else ""
            figure(f"figure-{index:02d}", caption, fig)
    return figures


def _docx(markdown, tables=(), figures=(), double_spacing=False, english=False, author_names=None):
    from docx import Document
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt

    doc = Document()
    if author_names is not None:
        doc.core_properties.author = "; ".join(author_names)
        doc.core_properties.last_modified_by = ""
    sec = doc.sections[0]
    sec.top_margin = sec.bottom_margin = Inches(0.9)
    sec.left_margin = sec.right_margin = Inches(0.95)
    style = doc.styles["Normal"]
    style.font.name = "Times New Roman"
    style.font.size = Pt(11)
    style.element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "SimSun")
    style.paragraph_format.line_spacing = 2.0 if double_spacing else 1.5
    paragraph = []

    def flush():
        if paragraph:
            doc.add_paragraph(" ".join(paragraph))
            paragraph.clear()

    for line in markdown.splitlines():
        if line.startswith("|"):
            continue
        if not line.strip():
            flush()
            continue
        if line.startswith("#"):
            flush()
            heading = line.lstrip("#")
            level = len(line) - len(heading)
            doc.add_heading(heading.strip(), level=0 if level == 1 else min(3, level - 1))
        elif line.startswith("- "):
            flush()
            doc.add_paragraph(line[2:], style="List Bullet")
        else:
            paragraph.append(line.strip())
    flush()

    for title, headings, rows in tables:
        if not rows:
            continue
        doc.add_heading(title, level=1)
        table = doc.add_table(rows=1, cols=len(headings))
        table.style = "Table Grid"
        for cell, label in zip(table.rows[0].cells, headings):
            cell.text = label
            cell.paragraphs[0].runs[0].bold = True
        for values in rows:
            for cell, value in zip(table.add_row().cells, values):
                cell.text = _label(value)

    if figures:
        doc.add_heading("Figures" if english else "图件", level=1)
        for caption, assets in figures:
            image = next(data for name, data in assets.items() if name.endswith(".png"))
            doc.add_picture(io.BytesIO(image), width=Inches(5.7))
            doc.add_paragraph(caption, style="Caption")
    stream = io.BytesIO()
    doc.save(stream)
    return stream.getvalue()


def _requirements_note(journal):
    links = journal.get("templateUrls") or []
    descriptions = journal.get("requirements") or []
    lines = [
        "# 目标期刊与投稿要求", "",
        f"- 期刊：{journal.get('name') or '待选'}",
        f"- 栏目：{journal.get('articleType') or '待确认'}",
        f"- 核查状态：{journal.get('status') or '待核查'}",
        f"- 核查时间：{journal.get('checkedAt') or '待核查'}",
        f"- 官方来源：{journal.get('sourceUrl') or journal.get('officialUrl') or '待补充'}",
    ]
    for key, label in (("publisherUpdatedAt", "发布方页面更新日期"), ("title", "来源页面标题"), ("message", "来源说明")):
        if journal.get(key):
            lines.append(f"- {label}：{journal[key]}")
    lines.extend(["", "## 官方模板与补充资料", "", *[f"- {link}" for link in links]])
    if not links:
        lines.append("官方来源中尚未登记模板链接。")
    lines.extend(["", "## 已提取的官方要求", "", *[f"- {item}" for item in descriptions]])
    if not descriptions:
        lines.append("尚未提取可复核的官方要求。")
    if journal.get("limits"):
        lines.extend(["", "## 已识别限制", "", json.dumps(journal["limits"], ensure_ascii=False)])
    return "\n".join(lines) + "\n"


def _clean(value, settings):
    if isinstance(value, str):
        for key in ("apiKey", "remotePassword"):
            secret = settings.get(key)
            if not isinstance(secret, str) or not secret:
                continue
            pattern = re.escape(secret) if len(secret) >= 4 else rf"(?<!\w){re.escape(secret)}(?!\w)"
            value = re.sub(pattern, "[已隐藏]", value)
        return value
    if isinstance(value, dict):
        return {key: _clean(item, settings) for key, item in value.items()}
    if isinstance(value, list):
        return [_clean(item, settings) for item in value]
    return value


def _redact_manuscript_identity(value, authors, profile, english):
    if not isinstance(value, str):
        return value
    searchable = ("name", "email", "organization", "organizationAddress", "orcid")
    identities = {row[key] for row in authors for key in searchable if row[key]}
    for key in ("authors", "affiliations", "correspondingEmail"):
        identities.update(part.strip() for part in re.split(r"[;\n；]+", profile.get(key) or "") if part.strip())
    replacement = "[withheld for review]" if english else "[匿名评审隐藏]"
    for identity in sorted(identities, key=len, reverse=True):
        if len(identity) < 2:
            continue
        pattern = re.escape(identity)
        if not re.search(r"[\u3400-\u9fff]", identity):
            pattern = rf"(?<!\w){pattern}(?!\w)"
        value = re.sub(pattern, replacement, value, flags=re.I)
    return value


def build_submission(task, settings, output_path) -> dict:
    """Atomically write a ZIP and report an evidence-based package checklist."""
    allowed = ("id", "title", "goal", "references", "context", "metric", "metricDirection", "target",
               "mode", "status", "metrics", "plan", "draft", "profile", "journal",
               "evaluation", "metricSpecs", "literatureBenchmarks", "authors", "correspondingResearcherId")
    task = _clean({key: task[key] for key in allowed if key in task}, settings)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    profile = task.get("profile") or {}
    authors = manuscript_authors(task)
    author_policy = manuscript_author_policy(task)
    author_names = [row["name"] for row in authors]
    corresponding = next((row for row in authors if row["corresponding"]), None)
    journal = task.get("journal") or {}
    evaluation = task.get("evaluation") or {}
    journal_name = journal.get("name") or "目标期刊"
    title = str(task.get("title") or "研究稿件")
    demo = task.get("mode") == "demo"

    issues = []
    if demo:
        issues.append("实验使用模拟数据，只能用于演示编排流程。")
    if task.get("status") != "completed":
        issues.append("研究任务尚未收敛并完成最终评测。")
    if journal.get("status") != "verified" or not journal.get("sourceUrl"):
        issues.append("尚未核实目标期刊的官方投稿要求。")
    if not journal.get("articleType") or journal.get("articleTypeStatus") == "not_found":
        issues.append("需确认目标期刊的文章类型及其对应要求。")
    rules = "\n".join(map(str, journal.get("requirements") or []))
    limits = journal.get("limits") or {}
    template_required = limits.get("templateRequired") is True or any(
        re.search(r"(?:must|required).{0,50}template|必须.{0,30}模板|官网要求使用.{0,30}模板", line, re.I)
        and not re.search(r"not required|optional|encouraged|may use|自由格式|可选|无需", line, re.I)
        for line in rules.splitlines()
    )
    if template_required:
        issues.append("需依据已登记的官方模板复核格式，并补齐具体栏目要求的投稿材料。")
    if author_policy == "anonymous":
        issues.append("期刊要求匿名评审。作者资料放在独立标题页，请核对主稿、补充文件和外链后分开上传。")
    outcome = evaluation.get("achieved")
    if outcome is False:
        issues.append("最终评测未达到预设科研目标。")
    elif outcome is None and evaluation.get("mode") == "literature":
        issues.append("文献对照评测缺少可比结果，达成状态仍待核对。")
    for key, label in (("authors", "作者名单"), ("affiliations", "作者单位"), ("correspondingEmail", "通讯邮箱"),
                       ("dataset", "数据集"), ("protocol", "评测协议"), ("baseline", "对照基线"),
                       ("availability", "数据和代码可用性声明"), ("ethics", "伦理声明"),
                       ("funding", "经费声明"), ("conflicts", "利益冲突声明")):
        supplied = {
            "authors": bool(authors),
            "affiliations": any(row["organization"] for row in authors),
            "correspondingEmail": bool(corresponding and corresponding["email"]),
        }
        if not profile.get(key) and not supplied.get(key):
            issues.append(f"待补充{label}。")
    if not task.get("references"):
        issues.append("尚未登记可用于稿件的参考文献。")
    records = list(_records(task))
    if not records:
        issues.append("任务缺少可核对的结构化实验数据。")
    summaries, checkpoints, comparisons = _data_rows(task, records)
    english_required = limits.get("manuscriptLanguage") == "en" or re.search(
        r"(?:must|required|should).{0,40}(?:in English|English language)|(?:必须|应使用).{0,16}英[语文]", rules, re.I)
    english_required = bool(english_required)
    figures = _plots(records, summaries, comparisons, journal, demo, issues, english=english_required)
    if not figures:
        issues.append("实验记录不足以生成逐步曲线或可比结果图。")

    draft = strip_manuscript_author_block(str(task.get("draft") or ""))
    needs_draft = not draft.lstrip().startswith("#") or "\\begin{document}" in draft
    if needs_draft or (english_required and re.search(r"[\u3400-\u9fff]{2,}", draft)):
        draft = generate_draft(dict(task, template="", templateFormat="",
                                    manuscriptLanguage="en" if english_required else "zh"), settings)
    draft = strip_manuscript_author_block(_clean(draft, settings))
    abstract = re.search(r"^#{1,4}\s*(?:摘要|abstract)\s*\n(.*?)(?=^#{1,4}\s|\Z)", draft, re.M | re.S | re.I)
    abstract_max = _number(limits.get("abstractMaxWords"))
    if abstract_max:
        abstract_body = abstract.group(1).strip() if abstract else ""
        if not abstract_body:
            issues.append(f"需补齐摘要并核对 {abstract_max:g} 词上限。")
        elif re.search(r"[\u3400-\u9fff]", abstract_body):
            issues.append(f"期刊给出摘要 {abstract_max:g} 词上限，当前中文摘要需按期刊语言和字数口径复核。")
        else:
            words = re.findall(r"\b[\w]+(?:[-’'][\w]+)*", abstract_body)
            if len(words) > abstract_max:
                issues.append(f"当前摘要约 {len(words)} 词，超过官方说明中的 {abstract_max:g} 词上限。")
    manuscript_title = (profile.get("titleEnglish") or title) if english_required else title
    parallel_title = f"{profile['titleEnglish']}\n\n" if profile.get("titleEnglish") and not english_required else ""
    header = f"# {manuscript_title}\n\n{parallel_title}"
    if english_required:
        stage = ("Simulated data for workflow review." if demo else
                 "See the results tables and supplementary data for the recorded evaluation evidence.")
    else:
        stage = "模拟数据，仅供流程核对。" if demo else "实验记录与匹配的评测证据见结果表和数据附件。"
    body = draft.lstrip().split("\n", 1)
    if len(body) == 2 and body[0].startswith("# "):
        draft = body[1].lstrip()

    profile_labels = dict(PROFILE_FIELDS)
    if english_required:
        profile_labels.update(dataset="Dataset", protocol="Evaluation protocol", baseline="Baseline",
                              hypotheses="Hypotheses", constraints="Experimental constraints",
                              availability="Data and code availability", ethics="Ethics",
                              funding="Funding", conflicts="Competing interests")
    profile_details = [f"### {label}\n\n{profile[key]}" for key, label in profile_labels.items() if profile.get(key)]
    profile_section = "## Research materials and declarations" if english_required else "## 研究资料和声明"
    author_block = manuscript_author_block(authors, english=english_required)
    byline = [author_block] if author_block and author_policy == "inline" else []
    manuscript = "\n\n".join([header.rstrip(), *byline, stage, draft.strip(),
                               *([profile_section, *profile_details] if profile_details else [])])
    title_page = header + (f"Journal: {journal_name}\n\n" if english_required else f"期刊：{journal_name}\n\n")
    if journal.get("articleType"):
        title_page += (f"Article type: {journal['articleType']}\n\n" if english_required else
                       f"文章类型：{journal['articleType']}\n\n")
    labels = (("authors", "Authors"), ("affiliations", "Affiliations"), ("correspondingEmail", "Correspondence")) if english_required else (
        ("authors", "作者"), ("affiliations", "作者单位"), ("correspondingEmail", "通讯邮箱"))
    if author_block:
        title_page += author_block + "\n\n"
    else:
        for key, label in labels:
            if profile.get(key):
                title_page += f"{label}: {profile[key]}\n\n"
    if demo:
        title_page += "Simulated data.\n" if english_required else "演示数据。\n"
    if author_policy == "inline":
        signer = (corresponding or {}).get("name") or profile.get("authors") or "Corresponding author"
    else:
        signer = "Corresponding author"
    cover = (
        f"# Cover Letter — {journal_name}\n\nDear Editors,\n\n"
        f"Please consider the manuscript “{profile.get('titleEnglish') or title}”"
        f"{' for the article category '+journal['articleType'] if journal.get('articleType') else ''}.\n\n"
        f"Research objective recorded by the authors: {task.get('goal') or ''}\n\n"
        "The manuscript and supporting evidence are included in the submission materials. "
        "Please review journal-specific declarations and author approval before sending this letter.\n\n"
        f"Sincerely,\n\n{signer}\n"
    )
    if demo:
        cover += "\nDemonstration draft. Simulation data only.\n"

    table_contents = [
        ("表 1．已记录指标概览", ("指标", "记录数", "最近一次", "方向", "目标"),
         [tuple(row.get(key) for key in ("metric", "observations", "latest_recorded", "direction", "target")) for row in summaries]),
        ("表 2．最终评测", ("指标", "方向", "目标", "测得值", "达成"),
         [tuple(row.get(key) for key in ("name", "direction", "target", "value", "met")) for row in checkpoints]),
        ("表 3．文献对照", ("文献", "指标", "文献值", "当前值", "可比", "达成"),
         [tuple(row.get(key) for key in ("reference", "metric", "value", "observed", "comparable", "met")) for row in comparisons]),
    ]
    if english_required:
        headings = [
            ("Table 1. Recorded metric summary", ("Metric", "Records", "Latest", "Direction", "Target")),
            ("Table 2. Final evaluation", ("Metric", "Direction", "Target", "Observed", "Met")),
            ("Table 3. Literature comparison", ("Reference", "Metric", "Published", "Observed", "Comparable", "Met")),
        ]
        table_contents = [(heading, columns,
                           [tuple("Yes" if value is True else "No" if value is False else value for value in row)
                            for row in rows])
                          for (heading, columns), (_, _, rows) in zip(headings, table_contents)]
    figure_notes = f"\n\n{profile['figureNotes']}" if profile.get("figureNotes") else ""
    if author_policy != "inline":
        def redact(value):
            return _redact_manuscript_identity(value, authors, profile, english_required)

        manuscript, figure_notes, cover = map(redact, (manuscript, figure_notes, cover))
        table_contents = [(heading, labels, [tuple(map(redact, row)) for row in rows])
                          for heading, labels, rows in table_contents]
        figures = [(redact(caption), assets) for caption, assets in figures]
    table_text = "\n\n".join(heading + "\n\n" + _table_markdown(labels, rows)
                               for heading, labels, rows in table_contents if rows)
    alt_text = "Experiment figure" if english_required else "实验数据图"
    figure_text = "\n\n".join(caption + f"\n\n![{alt_text}](../"
                             + next(name for name in assets if name.endswith(".png")) + ")"
                             for caption, assets in figures)
    table_heading = "Supplementary results tables" if english_required else "结果补充表"
    figure_heading = "Figures" if english_required else "图件"
    manuscript_markdown = manuscript + (f"\n\n## {table_heading}\n\n{table_text}" if table_text else "") + (
        f"\n\n## {figure_heading}\n\n{figure_text}{figure_notes}" if figure_text else "") + "\n"
    if english_required and re.search(r"[\u3400-\u9fff]{2,}", manuscript_markdown):
        issues.append("期刊要求英文稿件，主稿正文或题目、声明、图表等用户资料仍含中文，需要作者复核。")
    files = {
        "manuscript/manuscript.md": manuscript_markdown,
        "manuscript/title-page.md": title_page,
        "manuscript/cover-letter.md": cover,
        "sources/journal-requirements.md": _requirements_note(journal),
        "sources/manuscript-references.md": "# 已提交的参考资料\n\n" + str(task.get("references") or "待补充") + "\n",
        "data/metric-observations.csv": _csv(("name", "value", "step", "attempt", "time"), records),
        "data/metric-summary.csv": _csv(("metric", "observations", "latest_recorded", "direction", "target"), summaries),
        "data/evaluation.csv": _csv(("name", "direction", "target", "value", "met"), checkpoints),
        "data/literature-benchmarks.csv": _csv(("reference", "metric", "direction", "value", "protocol", "comparable", "observed", "met"), comparisons),
    }
    if authors and author_policy == "inline":
        files["manuscript/author-metadata.csv"] = _csv(
            ("order", *AUTHOR_FIELDS, "corresponding"),
            [dict(author, order=index) for index, author in enumerate(authors, 1)],
        )
    for _, assets in figures:
        files.update(assets)
    try:
        double = limits.get("doubleSpacing") is True or bool(re.search(r"double[- ]spac|双倍行距", rules, re.I))
        files["manuscript/manuscript.docx"] = _docx(manuscript + figure_notes, table_contents, figures,
                                                   double_spacing=double, english=english_required,
                                                   author_names=author_names if author_policy == "inline" else [])
        files["manuscript/title-page.docx"] = _docx(title_page, author_names=author_names)
        files["manuscript/cover-letter.docx"] = _docx(cover)
    except ImportError:
        issues.append("生成 Word 文档需要安装 python-docx。当前包包含可编辑的 Markdown 文稿。")

    checklist = "\n".join(f"- [ ] {item}" for item in issues) or "已具备已核查的资料。请作者复核稿件、版权许可及投稿系统最终要求。"
    files["SUBMISSION-CHECKLIST.md"] = (
        f"# 投稿材料核对表\n\n导出时间：{now}\n\n"
        f"状态：{'待补齐或复核' if issues else '已通过本地核对'}\n\n{checklist}\n\n"
        "实验图件只使用已记录的点。各轮运行不会合并为随机种子或推断置信区间。\n"
        "材料供作者检查和整理，提交前请核对编辑部最新要求。\n"
        + ("独立标题页含作者联系方式，请按投稿要求仅发送给编辑部。\n"
           if author_policy != "inline" and (authors or profile.get("authors")) else "")
    )
    metadata = {
        "ready": not issues, "filename": output_path.name, "issues": issues,
        "files": sorted([*files, "manifest.json"]), "createdAt": now,
    }
    files["manifest.json"] = json.dumps(
        {**metadata, "taskId": task.get("id"), "dataMode": task.get("mode"),
         "journal": {"name": journal.get("name"), "sourceUrl": journal.get("sourceUrl"),
                     "articleType": journal.get("articleType")},
         "metricObservations": len(records), "figures": len(figures),
         "evaluation": {key: evaluation.get(key) for key in ("mode", "achieved", "wins", "eligible", "percent", "threshold", "reason")}},
        ensure_ascii=False, indent=2, allow_nan=False,
    )
    descriptor, temporary = tempfile.mkstemp(prefix=".submission-", suffix=".zip", dir=output_path.parent)
    os.close(descriptor)
    try:
        with ZipFile(temporary, "w", compression=ZIP_DEFLATED, compresslevel=4) as archive:
            for name, content in files.items():
                archive.writestr(name, content)
        os.replace(temporary, output_path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return metadata
