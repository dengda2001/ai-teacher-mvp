"""Static, local teacher pages. Escaped text and bounded static data images only."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from html import escape
from pathlib import Path
from sqlite3 import Connection, Row

from app.bank_numeric import LABELS as NUMERIC_LABELS

STYLE = """<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport"
content="width=device-width,initial-scale=1"><style>
*{box-sizing:border-box}body{font:16px/1.65 system-ui;color:#173448;background:#f4f7f7;
margin:2.5em auto;padding:0 1em;max-width:1040px;overflow-wrap:anywhere}
a,summary{color:#00685f}small{color:#516574}article,table{background:white;border-radius:10px;
padding:1.3em;margin:1em 0;width:100%}article:target{outline:3px solid #148779}
td,th{text-align:left;border-bottom:1px solid #dee6e9;padding:.55em}
summary{cursor:pointer;font-weight:600}details{background:#edf7f4;padding:.7em;margin:.6em 0}
b{font-size:.85em;color:#91441c}h1{line-height:1.25}p{white-space:pre-wrap}
details img{display:block;width:100%;height:auto;background:white;margin-top:.7em}
nav{display:flex;flex-wrap:wrap;gap:1em}li{margin:.45em 0}
@media(max-width:600px){table,td,th{font-size:13px;padding:.25em}article{padding:.85em}}
</style>"""

LABELS = {
    **NUMERIC_LABELS,
    "media_count_mismatch": "图像数量不符", "invalid_svg": "独立 SVG 属性或格式异常",
    "dynamic_placeholder": "原页动态占位图",
    "check_animation": "核对动画与脚本", "check_video": "核对视频",
    "suggested_skill": "有知识点建议", "no_suggestion": "需人工定位",
    "rubric_evidence": "有参考解评分点",
    "check_subparts": "核对分问", "check_written_part": "可能漏评文字",
    "compare_seed_spec": "提取值与本章配置有差异", "drawing": "绘图",
    "verify_asset_rendering": "检查图示", "check_diagram": "检查原图",
    "no_extracted_spec": "缺评分配置", "map_skill": "待关联知识点",
    "missing_stem": "缺题干", "missing_answer": "缺答案",
    "unchecked_source": "来源待核", "empty_export": "原库零题",
    "check_worked_examples": "例题可能漏提", "no_candidates": "尚未提取",
    "missing_assets": "缺文件或依赖外部资源", "source_revision_mismatch": "源文件版本不符",
    "retired_drawing": "已停用 · 需绘图", "requires_written_scoring": "必须另评文字部分",
    "pilot_practice": "试点练习", "kwh-4.3": "同源组 4.3 kWh · 不互作独立验证",
}


def labels(flags):
    return escape(" · ".join(LABELS.get(flag, flag) for flag in flags))


def numeric_review(audit):
    lines = []
    for key, title in (("values", "提取值"), ("seed", "本章配置")):
        for v in audit.get(key, []):
            field = v.get("field") or v.get("key") or "未命名"
            lines.append(f"{title} · {field} = {v['value']} {v['unit']}")
    for c in audit["checks"]:
        verdict = "相符" if c["status"] == "consistent" else "需核对"
        lines.append(f"{c['expression']} → {c['calculated']:.10g}，"
                     f"参考解写作 {c['reported']} {c['unit']} · {verdict}")
    if not lines:
        return ""
    return "<details><summary>核对数值与单位</summary><p>" + escape("\n".join(lines)) + "</p></details>"


def media_review(media):
    items = []
    for v in media:
        if "element" in v:
            side = "解答" if v.get("side") == "answer" else "题干"
            text = f"{side} · {v['tag']} · 原文节点 {v['element']}"
        else:
            text = f"{v['kind']} · {v.get('path') or v['id']} · {v.get('description') or ''}"
        items.append(f"<li>{escape(text)}</li>")
    if not items:
        return ""
    return "<details><summary>图表定位</summary><ul>" + "".join(items) + "</ul></details>"


def part_review(parts):
    if len(parts) < 2:
        return ""
    lines = [f"<li>{escape(kind)} · {escape(prompt)}<br>{escape(rule)}"
             f"<p>{escape(reference)}</p></li>" for kind, prompt, rule, reference in parts]
    return (f"<details><summary>逐问评分建议 · {len(parts)} 项待审</summary>"
            + "<ol>" + "".join(lines) + "</ol></details>")


def chapter_media(audit, path, name, queue, books, gallery):
    if not audit:
        return ""
    rows = []
    for key, label in (("img", "图片"), ("svg", "SVG"), ("canvas", "画布"), ("video", "视频")):
        rows.append(f'<tr><th>{label}</th><td>{audit["source"][key]}</td>'
                    f'<td>{audit["exported"][key]}</td></tr>')
    details = []
    for code, messages in audit["issues"].items():
        queue[code].append((name, "media", path))
        items = "".join(f"<li>{escape(item)}</li>" for item in messages)
        details.append(f"<details><summary>{labels([code])} · {len(messages)}</summary>"
                       f"<ul>{items}</ul></details>")
    locations = escape(" · ".join(audit["locations"]) or "无媒体节点")
    link = ""
    if books is not None:
        source = (books / path).resolve()
        if source.is_relative_to(books.resolve()) and source.suffix == ".html" and source.is_file():
            link = (f'<a href="{escape(source.as_uri())}" target="_blank" rel="noopener noreferrer">'
                    '在原教材中查看图表和动画</a>')
    if gallery:
        details.append("<h3>原文图示</h3><p>按原文顺序展开静态预览。动画与交互请在原教材中查看。</p>")
    for index, (tag, line, uri) in enumerate(gallery, 1):
        title = f"图 {index} · {tag.upper()} · L{line}"
        if uri:
            details.append(f'<details><summary>{title} · 展开完整图片</summary>'
                           f'<img loading="lazy" decoding="async" alt="{title}" src="{uri}"></details>')
        else:
            details.append(f'<p>{title} · 需原页核对　{link}</p>')
    return ('<h2 id="media">原图与动画核对</h2>'
            f'<p>源文件 {escape(path)}</p>{link}<table><tr><th>类型</th><th>原文</th><th>导出</th></tr>'
            + "".join(rows) + '</table><small>仅统计静态节点，未运行脚本。数量相同仍需核对显示和播放。</small>'
            + f'<details><summary>原文行号</summary>{locations}</details>' + "".join(details))


def chapter_page(db, cid, path, flags, name, queue, audit=None, books=None, gallery=()):
    cards = {"练习": [], "例题": []}
    groups = defaultdict(list)
    for table, label in (("candidate", "练习"), ("worked_example", "例题")):
        for item in db.execute(f"SELECT * FROM {table} WHERE chapter_id=? ORDER BY rowid", (cid,)):
            origin = "原库" if item["origin"] == "export" else "补提"
            key = item["id"]
            extra = media_review(json.loads(item["media"]))
            risks = []
            if table == "candidate":
                numeric_audit = json.loads(item["numeric_audit"])
                parts = db.execute("""SELECT kind,prompt,rubric,reference FROM proposed_part
                                      WHERE candidate_id=? ORDER BY ordinal""", (key,)).fetchall()
                extra += numeric_review(numeric_audit) + part_review(parts)
                risks = list(json.loads(item["teaching"]).values()) + json.loads(item["flags"])
                if not item["skill_id"]:
                    suggestions = db.execute(
                        "SELECT reason,method FROM skill_suggestion WHERE candidate_id=? ORDER BY score DESC",
                        (key,),
                    ).fetchall()
                    risks.append("suggested_skill" if suggestions else "no_suggestion")
                    if suggestions:
                        extra += "<details><summary>知识点建议 · 待确认</summary><ul>" + "".join(
                            f"<li>{'AI 建议' if method == 'agent' else '规则匹配'} · {escape(reason)}</li>"
                            for reason, method in suggestions
                        ) + "</ul></details>"
                criteria = db.execute(
                    "SELECT ordinal,criterion FROM rubric_suggestion WHERE candidate_id=? "
                    "ORDER BY ordinal,rowid", (key,),
                ).fetchall()
                if criteria:
                    risks.append("rubric_evidence")
                    extra += "<details><summary>参考解评分点 · 待确认</summary><ol>" + "".join(
                        f"<li>第 {ordinal} 问 · {escape(criterion)}</li>"
                        for ordinal, criterion in criteria
                    ) + "</ol></details>"
                for risk in risks:
                    queue[risk].append((name, key, item["stem"][:80]))
            skill = item["skill_id"]
            title = skill.split("#")[-1] if skill else "待核对知识点"
            groups[skill].append((label, key))
            cards[label].append(f"""<article id="{escape(key)}"><small>{label} · {origin} ·
                {escape(title)} · {escape(key)}</small><p>{escape(item['stem'] or '')}</p>
                <b>{labels(risks)}</b>{extra}
                <details><summary>查看参考答案</summary>{escape(item['answer'] or '待补')}</details>
                <a href="#coverage">返回知识点</a></article>""")
    coverage = []
    skills = list(db.execute("SELECT id,coalesce(nullif(title,''),anchor) FROM skill WHERE chapter_id=? ORDER BY rowid", (cid,)))
    if None in groups:
        skills.append((None, "待核对知识点"))
    for skill, title in skills:
        links = []
        for label in ("例题", "练习"):
            keys = [key for kind, key in groups[skill] if kind == label]
            links.append(" · ".join(f'<a href="#{escape(key)}">{i}</a>'
                                    for i, key in enumerate(keys, 1)) or "—")
        coverage.append(f"<tr><td>{escape(title)}</td><td>{links[0]}</td><td>{links[1]}</td></tr>")
    heading = escape(path)
    intro = (f'<title>{heading}</title><nav><a href="index.html">← 题库目录</a>'
             '<a href="issues.html">按问题复核</a><a href="#media">图示与动画</a><a href="#练习">练习</a><a href="#例题">例题</a></nav>'
             f'<h1>{heading}</h1><b>{labels(flags)}</b><h2 id="coverage">知识点与题目</h2>'
             '编号按本表分组排列。关联来自教材位置，综合栏目需另行确认。图表与公式请核对原文。'
             '<table><tr><th>原文栏目</th><th>例题</th><th>练习</th></tr>')
    body = "".join(f'<h2 id="{label}">{label} · {len(items)}</h2>' + "".join(items)
                   for label, items in cards.items())
    media = chapter_media(audit, path, name, queue, books, gallery)
    return STYLE + intro + "".join(coverage) + "</table>" + media + body + "</html>", cards


def write_review(db: Connection, output: Path, *, books: Path | None = None, galleries=None) -> None:
    db.row_factory = Row
    chapters = db.execute("SELECT id,subject,path,flags,content FROM chapter ORDER BY subject,path")
    rows, total, queue = [], Counter(), defaultdict(list)
    for i, (cid, subject, path, flags, content) in enumerate(chapters, 1):
        name = f"chapter-{i}.html"
        page, cards = chapter_page(
            db, cid, path, json.loads(flags), name, queue, json.loads(content).get("media_audit"),
            books, (galleries or {}).get(path, ()),
        )
        (output / name).write_text(page, encoding="utf-8")
        total.update({label: len(items) for label, items in cards.items()})
        rows.append(f'<tr><td>{escape(subject)}</td><td><a href="{name}">{escape(path)}</a></td>'
                    f'<td>{len(cards["练习"])}</td><td>{len(cards["例题"])}</td>'
                    f'<td><b>{labels(json.loads(flags))}</b></td></tr>')
    (output / "index.html").write_text(
        STYLE + f'<title>教师审题目录</title><h1>教师审题目录</h1>{len(rows)} 份教材 · '
        + f'{total["练习"]} 条练习 · {total["例题"]} 条例题'
        + '<p>仅供教师本地核对，含参考答案。全部待审。</p><a href="issues.html">按问题复核 →</a>'
        + '<table><tr><th>学科</th><th>教材</th><th>练习</th><th>例题</th><th>核对项</th></tr>'
        + "".join(rows) + "</table></html>", encoding="utf-8")
    issues = [STYLE, '<title>复核清单</title><a href="index.html">← 题库目录</a>'
                     '<h1>复核清单</h1>标记由规则产生，可以重叠。点击题号核对原文与评分依据。']
    for flag, links in sorted(queue.items()):
        issues.append(f'<details><summary>{labels([flag])} · {len(links)}</summary><ul>')
        for name, key, preview in links:
            issues.append(f'<li><a href="{name}#{escape(key)}">{escape(key)}</a> · {escape(preview)}</li>')
        issues.append("</ul></details>")
    (output / "issues.html").write_text("".join(issues) + "</html>", encoding="utf-8")
