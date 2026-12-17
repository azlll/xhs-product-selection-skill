#!/usr/bin/env python3
"""Render a local Markdown selection report with the bundled static HTML template."""

from __future__ import annotations

import argparse
import json
from rank_products import instant, calculate, status
import html
import re
import sys
from pathlib import Path


TOKEN_RE = re.compile(r"(!\[[^\]]*\]\([^)]+\)|\[[^\]]+\]\([^)]+\)|`[^`\n]+`|\*\*.+?\*\*)")
IMAGE_RE = re.compile(r"^!\[([^\]]*)\]\(([^)]+)\)$")
LINK_RE = re.compile(r"^\[([^\]]+)\]\(([^)]+)\)$")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
FRESHNESS = {
    "fresh": ("fresh", "有效"),
    "snapshot_only": ("warning", "仅页面快照"),
    "historical": ("unknown", "历史参考"),
    "unknown": ("unknown", "待核验"),
    "stale": ("stale", "已过期"),
    "有效": ("fresh", "有效"),
    "仅页面快照": ("warning", "仅页面快照"),
    "历史参考": ("unknown", "历史参考"),
    "待核验": ("unknown", "待核验"),
    "已过期": ("stale", "已过期"),
}


def clean_target(target: str) -> str:
    return target.strip().strip("<>").strip()


def safe_url(target: str, *, image: bool = False) -> str | None:
    target = clean_target(target)
    if re.match(r"(?i)^(javascript|vbscript|data|file):", target):
        return None
    if target.startswith(("http://", "https://", "#", "/", "./", "../")):
        return target
    if not image and target.startswith("mailto:"):
        return target
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", target):
        return None
    return target or None


def render_inline(text: str) -> str:
    """Render a deliberately small, safe subset of Markdown inline syntax."""
    output: list[str] = []
    cursor = 0
    for match in TOKEN_RE.finditer(text):
        output.append(html.escape(text[cursor:match.start()]))
        token = match.group(0)
        image = IMAGE_RE.match(token)
        link = LINK_RE.match(token)
        if image:
            alt, raw_target = image.groups()
            target = safe_url(raw_target, image=True)
            if target:
                output.append(
                    f'<img src="{html.escape(target, quote=True)}" alt="{html.escape(alt, quote=True)}" loading="lazy">'
                )
            else:
                output.append(html.escape(alt))
        elif link:
            label, raw_target = link.groups()
            target = safe_url(raw_target)
            if target:
                external = target.startswith(("http://", "https://"))
                attrs = ' target="_blank" rel="noopener noreferrer"' if external else ""
                output.append(
                    f'<a href="{html.escape(target, quote=True)}"{attrs}>{render_inline(label)}</a>'
                )
            else:
                output.append(render_inline(label))
        elif token.startswith("`"):
            output.append(f"<code>{html.escape(token[1:-1])}</code>")
        elif token.startswith("**"):
            output.append(f"<strong>{render_inline(token[2:-2])}</strong>")
        else:
            output.append(html.escape(token))
        cursor = match.end()
    output.append(html.escape(text[cursor:]))
    return "".join(output)


def plain_text(text: str) -> str:
    text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return text.replace("**", "").replace("`", "").strip()


def split_table_row(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith(r"\|"):
        line = line[:-1]
    cells: list[str] = []
    current: list[str] = []
    escaped = False
    for char in line:
        if escaped:
            current.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == "|":
            cells.append("".join(current).strip())
            current = []
        else:
            current.append(char)
    if escaped:
        current.append("\\")
    cells.append("".join(current).strip())
    return cells


def is_table_delimiter(line: str) -> bool:
    cells = split_table_row(line)
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell.replace(" ", "")) for cell in cells)


def parse_table(lines: list[str], start: int) -> tuple[list[str], list[list[str]], int] | None:
    if start + 1 >= len(lines) or "|" not in lines[start] or not is_table_delimiter(lines[start + 1]):
        return None
    headers = split_table_row(lines[start])
    rows: list[list[str]] = []
    index = start + 2
    while index < len(lines) and lines[index].strip() and "|" in lines[index]:
        row = split_table_row(lines[index])
        if len(row) < len(headers):
            row.extend([""] * (len(headers) - len(row)))
        if len(row)>len(headers):
            raise ValueError(f"表格列数超过表头：{lines[index]}")
        rows.append(row)
        index += 1
    return headers, rows, index


def render_table(headers: list[str], rows: list[list[str]]) -> str:
    head = "".join(f"<th>{render_inline(cell)}</th>" for cell in headers)
    body_rows = []
    for row in rows:
        body_rows.append("<tr>" + "".join(f"<td>{render_inline(cell)}</td>" for cell in row) + "</tr>")
    return (
        '<div class="table-wrap"><table><thead><tr>' + head + "</tr></thead><tbody>"
        + "".join(body_rows) + "</tbody></table></div>"
    )


def extract_title_and_meta(lines: list[str]) -> tuple[str, dict[str, str], list[str]]:
    title = "小红书选品报告"
    meta: dict[str, str] = {}
    remaining = list(lines)
    for index, line in enumerate(remaining):
        match = re.match(r"^#\s+(.+?)\s*$", line)
        if match:
            title = plain_text(match.group(1))
            remaining.pop(index)
            break
    # Only the introductory blockquote is metadata; later quotes remain report content.
    index = 0
    while index < len(remaining):
        line = remaining[index].strip()
        if not line:
            index += 1
            continue
        match = re.match(r"^>\s*([^：:]+)[：:]\s*(.*)$", line)
        if not match:
            break
        meta[match.group(1).strip()] = match.group(2).strip()
        remaining.pop(index)
    return title, meta, remaining


def extract_metrics(lines: list[str]) -> tuple[list[tuple[str, str, str]], list[str]]:
    start = next((i for i, line in enumerate(lines) if re.match(r"^##\s+核心指标\s*$", line)), None)
    if start is None:
        return [], lines
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"^##\s+", lines[i])), len(lines))
    metrics: list[tuple[str, str, str]] = []
    for index in range(start + 1, end):
        parsed = parse_table(lines, index)
        if parsed:
            _, rows, _ = parsed
            for row in rows:
                padded = (row + ["", "", ""])[:3]
                metrics.append((padded[0], padded[1], padded[2]))
            return metrics, lines[:start] + lines[start+1:index] + lines[parsed[2]:]
    return [], lines


def is_standalone_image(line: str) -> re.Match[str] | None:
    return IMAGE_RE.match(line.strip())


def is_special_block(lines: list[str], index: int) -> bool:
    stripped = lines[index].strip()
    return bool(
        HEADING_RE.match(stripped)
        or stripped.startswith(("```", ">", "- ", "* ", "+ "))
        or re.match(r"^\d+[.)]\s+", stripped)
        or re.match(r"^(-{3,}|\*{3,}|_{3,})$", stripped)
        or is_standalone_image(stripped)
        or parse_table(lines, index)
    )


class MarkdownRenderer:
    def __init__(self) -> None:
        self.nav: list[tuple[str, str]] = []
        self.section_open = False
        self.section_count = 0

    def open_section(self, section_id: str, heading: str | None = None) -> str:
        closing = "</section>" if self.section_open else ""
        self.section_open = True
        title = f"<h2>{render_inline(heading)}</h2>" if heading else ""
        return f'{closing}<section class="panel" id="{section_id}">{title}'

    def render(self, lines: list[str]) -> tuple[str, list[tuple[str, str]]]:
        output: list[str] = []
        index = 0
        while index < len(lines):
            line = lines[index]
            stripped = line.strip()
            if not stripped:
                index += 1
                continue

            heading = HEADING_RE.match(stripped)
            if heading:
                level = len(heading.group(1))
                text = heading.group(2).strip()
                if level <= 2:
                    self.section_count += 1
                    section_id = f"section-{self.section_count}"
                    label = plain_text(text)
                    self.nav.append((section_id, label))
                    output.append(self.open_section(section_id, text))
                else:
                    if not self.section_open:
                        self.section_count += 1
                        section_id = f"section-{self.section_count}"
                        self.nav.append((section_id, "报告说明"))
                        output.append(self.open_section(section_id))
                    tag = "h3" if level == 3 else "h4"
                    output.append(f"<{tag}>{render_inline(text)}</{tag}>")
                index += 1
                continue

            if not self.section_open:
                self.section_count += 1
                section_id = f"section-{self.section_count}"
                self.nav.append((section_id, "报告说明"))
                output.append(self.open_section(section_id))

            parsed_table = parse_table(lines, index)
            if parsed_table:
                headers, rows, index = parsed_table
                output.append(render_table(headers, rows))
                continue

            if stripped.startswith("```"):
                language = stripped[3:].strip()
                code_lines: list[str] = []
                index += 1
                while index < len(lines) and not lines[index].strip().startswith("```"):
                    code_lines.append(lines[index])
                    index += 1
                index += 1 if index < len(lines) else 0
                class_attr = f' class="language-{html.escape(language, quote=True)}"' if language else ""
                output.append(f"<pre><code{class_attr}>{html.escape(chr(10).join(code_lines))}</code></pre>")
                continue

            image = is_standalone_image(stripped)
            if image:
                alt, raw_target = image.groups()
                target = safe_url(raw_target, image=True)
                if target:
                    output.append(
                        f'<figure class="report-image"><img src="{html.escape(target, quote=True)}" '
                        f'alt="{html.escape(alt, quote=True)}" loading="lazy"><figcaption>{render_inline(alt)}</figcaption></figure>'
                    )
                else:
                    output.append(f"<p>{html.escape(alt)}</p>")
                index += 1
                continue

            list_match = re.match(r"^([-+*]|\d+[.)])\s+(.+)$", stripped)
            if list_match:
                ordered = bool(re.match(r"^\d", list_match.group(1)))
                tag = "ol" if ordered else "ul"
                items: list[str] = []
                while index < len(lines):
                    item = re.match(r"^([-+*]|\d+[.)])\s+(.+)$", lines[index].strip())
                    if not item or bool(re.match(r"^\d", item.group(1))) != ordered:
                        break
                    task = re.match(r"^\[([ xX])\]\s+(.+)$", item.group(2))
                    if task:
                        checked = " checked" if task.group(1).lower() == "x" else ""
                        items.append(f'<li class="task-item"><label><input type="checkbox" data-task-check{checked}> {render_inline(task.group(2))}</label></li>')
                    else:
                        items.append(f"<li>{render_inline(item.group(2))}</li>")
                    index += 1
                output.append(f"<{tag}>" + "".join(items) + f"</{tag}>")
                continue

            if stripped.startswith(">"):
                quotes: list[str] = []
                while index < len(lines) and lines[index].strip().startswith(">"):
                    quotes.append(re.sub(r"^\s*>\s?", "", lines[index]))
                    index += 1
                output.append(f"<blockquote><p>{render_inline(' '.join(quotes))}</p></blockquote>")
                continue

            if re.match(r"^(-{3,}|\*{3,}|_{3,})$", stripped):
                output.append("<hr>")
                index += 1
                continue

            paragraph = [stripped]
            index += 1
            while index < len(lines) and lines[index].strip() and not is_special_block(lines, index):
                paragraph.append(lines[index].strip())
                index += 1
            output.append(f"<p>{render_inline(' '.join(paragraph))}</p>")

        if self.section_open:
            output.append("</section>")
        return "".join(output), self.nav


def validate_and_prepare_images(markdown: str, report_dir: Path) -> int:
    count = 0
    for match in re.finditer(r"!\[[^\]]*\]\(([^)]+)\)", markdown):
        target = clean_target(match.group(1))
        if target.startswith(("http://", "https://", "#")):
            raise ValueError("请先将真实图片保存至任务目录并使用相对路径")
        if not target or target.startswith(("/", "../")) or "/../" in target:
            raise ValueError(f"图片必须使用报告目录内的相对路径：{target}")
        image_path = report_dir / target.split("#", 1)[0]
        if report_dir.resolve() not in image_path.resolve().parents or not image_path.is_file():
            raise FileNotFoundError(f"报告图片不存在：{image_path}")
        count += 1
    return count


def check_data(root, markdown, meta, metrics):
    keys = ["工作流","生成时间","数据截至","时效状态","摘要"]
    for key in keys:
        if not meta.get(key):
            raise ValueError(f"未填写 {key}")
    generated = instant(meta["生成时间"])
    if meta["时效状态"] not in FRESHNESS:
        raise ValueError("未知时效状态")
    body = re.sub(r'^\x60{3}.*?^\x60{3}', '', markdown, flags=re.M|re.S)
    body = re.sub(r"\x60[^\x60\n]*\x60", "", body)
    if re.search(r'(?<!\{)\{[^{}\n:]{1,130}\}(?!\})',body):
        raise ValueError("存在未填写的 Markdown 模板字段")
    def load(name):
        path = root/"data"/(name+".json")
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    ranked, evidence, inputs = load("ranked"), load("evidence"), load("candidates")
    checklist_path = root/"data"/"deliverables.json"
    checklist = json.loads(checklist_path.read_text(encoding="utf-8")) if checklist_path.is_file() else None
    if checklist is not None:
        if not isinstance(checklist, dict) or not isinstance(checklist.get("items"), list):
            raise ValueError("deliverables.json 必须包含 items 数组")
        lines = [line.strip() for line in markdown.splitlines() if line.strip()]
        for item in checklist["items"]:
            if not isinstance(item, dict) or not item.get("id") or not item.get("section") or not item.get("minimum"):
                raise ValueError("交付清单每项需有 id、section 和 minimum")
            heading = item["section"]
            if not any(line.lstrip("#").strip() == heading for line in lines):
                raise ValueError("报告缺少交付章节："+heading)
            if not all(term in markdown for term in item["minimum"]):
                raise ValueError("报告未覆盖交付项："+item["id"])
    flags = []
    if ranked is not None:
        if not inputs or ranked.get("version")!=2 or ranked.get("errors"):
            raise ValueError("请提供对应的候选数据并重新评分，先修正行错误")
        check = calculate(inputs, ranked["strategy"], instant(ranked["calculated_at"]))
        if ranked!=check:
            raise ValueError("排序结果与输入数据不一致")
        rows = ranked["products"]
        for r in rows:
            flags.append(status(r,generated))
        counts = {"首测候选":sum(r["recommendation"]=="首测" for r in rows),"候选商品":len(rows)}
        for key,value,_ in metrics:
            if key in counts and value.strip().rstrip("件款个 ")!=str(counts[key]):
                raise ValueError(f"{key} 数量与排序结果不一致")
        summary = comparison(ranked)
        if summary not in markdown:
            raise ValueError("缺少一致的商品对比表，请使用 --comparison 取得最新 Markdown 表格")
    if evidence is not None:
        for item in evidence:
            if item.get("critical", True):
                f = item.get("freshness_status","unknown")
                if item.get("valid_until") and instant(item["valid_until"]) <= generated:
                    f = "stale"
                elif f=="fresh" and (not item.get("valid_until") or not item.get("source")):
                    f = "unknown"
                elif f=="fresh" and item.get("type")=="sales" and item.get("data_period") in (None,"","unknown"):
                    f = "snapshot_only"
                flags.append(f)
    order = ["fresh","snapshot_only","historical","unknown","stale"]
    label = FRESHNESS[meta["时效状态"]][1]
    if flags:
        worst = max(flags,key=order.index)
        if label!=FRESHNESS[worst][1]:
            raise ValueError(f"时效与关键证据不符，应为 {worst}")
    if label=="有效" and (not flags or re.search(r"(?m)^(?:关键证据|数据|商品).*?(?:已过期|stale)",body)):
        raise ValueError("当前有效状态缺少结构化证据或与正文过期说明冲突")
    return ranked,load("review")


def comparison(data):
    lines = ["|商品|销量变化|流量 / 70|转化 / 30|预计净收益|策略分|建议|主要限制|","|---|---|---|---|---|---|---|---|"]
    for row in data["products"]:
        t = row["trend"]
        g = t.get("growth")
        amt = row["profit"].get("net")
        cells = [row["name"],f"{g:+.1%}" if g is not None else t.get("signal"),row["flow_score"],
                 row["conversion_score"],f"¥{amt:.2f}" if amt is not None else None,row["strategy_score"],
                 row["recommendation"],"、".join(row["blockers"]) or row.get("risk") or "需拿样"]
        lines.append("|"+"|".join(str(x).replace("|",r"\|").replace("\n"," ") if x is not None else "待核" for x in cells)+"|")
    return "\n".join(lines)


def charts(ranked, review):
    parts = []
    if ranked:
        for r in ranked["products"]:
            seq = r["trend"].get("units",[])
            if len(seq)>=2 and max(seq)>0:
                bars = "".join(f'<i style="height:{int(100*x/max(seq))}%"></i>' for x in seq)
                parts.append('<div><b>'+html.escape(r["name"])+'</b><div class="spark">'+bars+
                             '</div>各期销量 · '+html.escape(" → ".join(map(str,seq)))+'</div>')
        profits = [(r["name"],r["profit"]["net"]) for r in ranked["products"] if "net" in r["profit"]]
        if len(profits)>1:
            parts.append(barchart("预计净收益（元）",profits))
    if review:
        values = [(label,review.get(k)) for k,label in zip(["exposures","clicks","orders"],["曝光","点击","下单"])]
        if all(type(x) in (int,float) and x>=0 for _,x in values) and values[0][1]:
            parts.append(barchart("测品漏斗",values))
    return '<section class="plots">'+''.join(parts)+'</section>' if parts else ""


def barchart(title,values):
    peak = max(abs(v) for _,v in values) or 1
    bars = "".join(f'<p>{html.escape(k)}　{v:g}<i class="{"loss" if v<0 else ""}" style="width:{abs(v)/peak*100:.2f}%"></i></p>' for k,v in values)
    return f'<div><b>{title}</b>{bars}</div>'


def render_report(report_path: Path, template_path: Path, output_path: Path) -> tuple[int, int, int]:
    markdown = report_path.read_text(encoding="utf-8")
    if output_path.resolve() in (template_path.resolve(),report_path.resolve()) or output_path.suffix.lower() != ".html":
        raise ValueError("请选择独立 HTML 文件")
    if output_path.parent.resolve() != report_path.parent.resolve():
        raise ValueError("report.html 必须与 report.md 位于同一目录，以保持 Markdown 和图片相对路径有效")
    image_count = validate_and_prepare_images(markdown, report_path.parent)
    title, meta, lines = extract_title_and_meta(markdown.splitlines())
    if not any(line.startswith("# ") for line in markdown.splitlines()):
        raise ValueError("报告缺少标题")
    metrics, body_lines = extract_metrics(lines)
    ranked,review = check_data(report_path.parent,markdown,meta,metrics)
    content, nav = MarkdownRenderer().render(body_lines)
    for sid,label in nav:
        if re.search("查询日志|数据来源|检索过程|研究范围", label):
            content = re.sub(f'<section class="panel" id="{sid}"><h2>(.*?)</h2>(.*?)</section>',
                lambda m:f'<details class="panel" id="{sid}"><summary>{m[1]}</summary>{m[2]}</details>',content,flags=re.S)
    if not nav:
        raise ValueError("报告正文为空")

    nav_html = "".join(
        f'<a href="#{html.escape(section_id, quote=True)}">{html.escape(label)}</a>'
        for section_id, label in nav
    ) or '<a href="#report-content" class="active">报告正文</a>'
    metrics_html = "".join(
        '<div class="metric">'
        f'<div class="metric-label">{render_inline(label)}</div>'
        f'<div class="metric-value">{render_inline(value)}</div>'
        f'<div class="metric-note">{render_inline(note)}</div></div>'
        for label, value, note in metrics
    )

    freshness_value = meta.get("时效状态", "unknown")
    freshness_class, freshness_label = FRESHNESS.get(freshness_value, ("unknown", freshness_value or "待核验"))
    replacements = {
        "TITLE": html.escape(title),
        "CHARTS": charts(ranked, review),
        "RISK": html.escape(meta.get("主要风险","")),
        "NEXT": html.escape(meta.get("下一步","")),
        "WORKFLOW": html.escape(meta.get("工作流", "选品决策")),
        "GENERATED_AT": html.escape(meta.get("生成时间", "unknown")),
        "DATA_AS_OF": html.escape(meta.get("数据截至", "unknown")),
        "SUMMARY": html.escape(meta.get("摘要", "请查看报告正文与证据边界。")),
        "FRESHNESS_CLASS": freshness_class,
        "FRESHNESS_LABEL": html.escape(freshness_label),
        "NAV_HTML": nav_html,
        "METRICS_HTML": metrics_html,
        "CONTENT_HTML": content,
        "REPORT_MD_NAME": html.escape(report_path.name, quote=True),
    }
    template = template_path.read_text(encoding="utf-8")
    missing = [key for key in replacements if "{{" + key + "}}" not in template]
    if missing:
        raise ValueError("HTML 模板缺少占位符：" + ", ".join(missing))
    rendered = template
    for key, value in replacements.items():
        rendered = rendered.replace("{{" + key + "}}", value)
    unresolved = re.findall(r"\{\{[A-Z_]+\}\}", rendered)
    if unresolved:
        raise ValueError("HTML 仍有未替换占位符：" + ", ".join(sorted(set(unresolved))))

    output_path.write_text(rendered, encoding="utf-8")
    return len(nav), len(metrics), image_count


def main() -> int:
    script_dir = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="将小红书选品 Markdown 数据渲染为静态 HTML 报告")
    parser.add_argument("--comparison",action="store_true",help="传 ranked.json 打印标准对比表")
    parser.add_argument("report_md", type=Path, help="报告 Markdown 数据文件")
    parser.add_argument("--template", type=Path, default=script_dir.parent / "assets" / "report-template.html", help="HTML 骨架路径")
    parser.add_argument("-o", "--output", type=Path, help="输出 HTML；默认与 Markdown 同目录同名")
    args = parser.parse_args()
    if args.comparison:
        print(comparison(json.loads(args.report_md.read_text(encoding="utf-8"))))
        return 0
    report_path = args.report_md.expanduser().resolve()
    template_path = args.template.expanduser().resolve()
    output_path = (args.output.expanduser() if args.output else report_path.with_suffix(".html")).resolve()
    if not report_path.is_file():
        parser.error(f"Markdown 文件不存在：{report_path}")
    if not template_path.is_file():
        parser.error(f"HTML 模板不存在：{template_path}")
    try:
        sections, metrics, images = render_report(report_path, template_path, output_path)
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"渲染失败：{exc}", file=sys.stderr)
        return 1
    print(f"HTML 报告已生成：{output_path}")
    print(f"目录 {sections} 项｜指标 {metrics} 项｜本地图片 {images} 张｜{output_path.stat().st_size} 字节")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
