"""Teacher-side MAIC-11 conversion. Only a paired release may serve students."""
from __future__ import annotations

import base64
import json
import re
import sqlite3
from contextlib import closing
from html import escape
from pathlib import Path

from app import openmaic_scenes as native
from app import source_units as units
from app.openmaic_new_book import NewBook, _SourceDOM, _json, _preview, _sha, _teacher_only, parse_source

PILOTS = {
    ("ch23_heating_effect_of_an_electric_current.html", "heat"): "physics_heat",
    ("Maths/3. length_area_volume.html", "circles"): "maths_circles",
}
# Existing simulations were reviewed against these exact KP spans.
SIMULATION_SOURCES = {
    "physics_heat": "c29aaf8217d6f1c984f763df20e155b1bdffa2aec6664697f79b9eb2638bdf59",
    "maths_circles": "04c1403d2af7a57e85438e80a210502ceac52864567acbe545412e26cdff07f2",
}
TAGS = set("p div section article h1 h2 h3 h4 h5 h6 span strong i b em sub sup ul li ol br "
           "figure figcaption table thead tbody tr th td caption label math mrow mi mn mo mfrac "
           "msup msub msqrt mtext mark code pre blockquote".split())
PRIVATE = re.compile(r"answer|solution|teacher|hint|feedback|explanation|worked-step|circle-example-layout|"
                     r"mark.scheme|correct|rationale|sr-only|visually-hidden", re.I)
LAB_IDS = set("sectorDrawing sectorRout sectorR sectorAout sectorA segmentToggle sectorMetrics "
              "degRadDegOut degRadRadOut degRadSlider degRadDegreesSvg degRadRadiansSvg".split())
STYLE = """<style>body{font:17px/1.55 system-ui;color:#f2f5fb;background:transparent;margin:1em auto;width:92%;max-width:810px}
img,svg{display:block;max-width:100%;max-height:390px;margin:auto}table{display:block;overflow:auto}
td,th{padding:.4em;border-bottom:1px solid #617086}figure{margin:1em 0}article{margin:1em 0}
.fraction{display:inline-grid;text-align:center;vertical-align:middle}.numerator{border-bottom:1px solid}
label{display:block}input{min-height:32px;vertical-align:middle}main{overflow-wrap:anywhere}
.active{box-shadow:0 0 0 3px #ffa930}</style>"""
READER = """<script>
const page=document.querySelector('main'),size=document.querySelector('#size');
size.oninput=()=>page.style.fontSize=size.value+'px';
addEventListener('message',e=>{
 if(e.source!==parent||e.data?.type!=='HIGHLIGHT_ELEMENT'||!/^#(reading|cue[0-9]+)$/.test(e.data.target))return;
 const node=document.querySelector(e.data.target);
 if(!node)return;
 page.querySelectorAll('.active').forEach(el=>el.classList.remove('active'));
 node.scrollIntoView({block:'center'});node.classList.add('active');
 setTimeout(()=>node.classList.remove('active'),5000);
});
</script>"""


def _labs(html):
    # Only two audited, byte-pinned geometry functions. Never execute the document.
    end = "['sectorR','sectorA','segmentToggle'].forEach(id=>$(id).addEventListener('input',updateSector));"
    sector = html[html.index("function updateSector(){"):html.index(end)+len(end)]
    radians = html.rsplit("<script>", 1)[-1].split("</script>")[0]
    if (_sha(sector) != "b4d229155454f1c125116f929e76fedae323506b183a18635a7fa55645350f25"
            or _sha(radians) != "b5a5a0e92d460303d057176dca303ca697464861642dc2a32f8b7613af669a70"):
        raise ValueError("interaction_changed")
    return """<script>const $=id=>document.getElementById(id),PI=Math.PI,
    num=(n,d)=>n.toFixed(d),metric=(a,b,c)=>'<p>'+a+' '+b+' · '+c+'</p>';
    """ + sector + "\nupdateSector();\n" + radians + "</script>"


def _private(node):
    # A document print preference can coexist with genuine private markers.
    classes = node.class_set() - {"print-no-answers"} if node.tag == "body" else node.class_set()
    return (_teacher_only(node) or node.tag in {"details", "dialog", "template"}
            or "hidden" in node.attrs or node.get("aria-hidden") == "true"
            or PRIVATE.search(node.get("id", "")) or any(PRIVATE.search(c) for c in classes)
            or re.search(r"display\s*:\s*none|visibility\s*:\s*hidden", node.get("style", ""), re.I))


def _raster(src):
    if not re.fullmatch(r"data:image/(png|jpeg|gif|webp);base64,[A-Za-z0-9+/=\s]+", src):
        raise ValueError("unsupported_asset")
    raw = base64.b64decode("".join(src.split(",")[1].split()), validate=True)
    mime = src.split(";")[0].split("/")[1]
    if not raw.startswith({"png": b"\x89PNG\r\n\x1a\n", "jpeg": b"\xff\xd8\xff",
                           "gif": b"GIF8", "webp": b"RIFF"}[mime]):
        raise ValueError("invalid_image")
    return src


def _asset(node, item, html, redraw):
    raw = html[item["start"]:item["end"]]
    digest = item["content_sha256"]
    if _sha(raw) != digest:
        raise ValueError("asset_mismatch")
    if redraw is not None:
        if (not isinstance(redraw, dict) or set(redraw) != {"original", "src", "reviewer", "reason"}
                or redraw["original"] != digest
                or not all(isinstance(v, str) and v.strip() for v in redraw.values())):
            raise ValueError("redraw_review_required")
        src = _raster(redraw["src"])
    elif node.tag == "img":
        src = _raster(node.get("src", ""))
    elif node.tag == "svg":
        if (any(_private(c) for c in units._iter_descendants(node))
                or re.search(r"<(?:script|foreignObject|style|image|a\b)|\son\w+\s*=|<!--|data-|href=", raw, re.I)):
            raise ValueError("unsafe_svg")
        if node.get("id") in LAB_IDS:
            if node.children:
                raise ValueError("interaction_changed")
            return raw, digest
        if not node.get("xmlns"):
            raw = raw.replace("<svg", '<svg xmlns="http://www.w3.org/2000/svg"', 1)
        src = "data:image/svg+xml;base64," + base64.b64encode(raw.encode()).decode()
    else:
        raise ValueError("redraw_required:" + node.path)
    return f'<img src="{escape(src)}" alt="">', _sha(src)


def _reading(source, roots, redraws, circles, *, skip=frozenset()):
    items = {i["anchor"]: i for i in source["items"]}
    if not isinstance(roots, (list, tuple)):
        roots = [roots]
    assets, excluded, anchors, controls, words = [], [], [], set(), []
    narration, unsupported = [], []

    def render(node):
        if node.tag == "#text":
            words.append(node.text)
            return escape(node.text)
        if node.path in skip:
            return ""
        tag, key = node.tag, node.get("id")
        item = items.get(node.path)
        if not _private(node) and (tag in {"button", "select", "textarea", "iframe", "video", "audio", "script"}
                                   or (tag == "input" and not (circles and key in LAB_IDS))
                                   or any(a.startswith("on") for a in node.attrs)):
            unsupported.append(dict(anchor=node.path, tag=tag))
        if _private(node) or tag in {"script", "style", "noscript", "textarea", "button", "select"}:
            excluded.append(node.path)
            return ""
        if item:
            anchors.append(node.path)
        if circles and key in LAB_IDS:
            controls.add(key)
        if tag in {"svg", "img", "image", "canvas"}:
            if not item:
                raise ValueError("missing_asset_anchor")
            markup, digest = _asset(node, item, source["html"], redraws.get(node.path))
            assets.append(dict(anchor=node.path, original=item["content_sha256"], asset_id=digest,
                               redrawn=node.path in redraws))
            return markup
        attrs = ""
        if circles and key in LAB_IDS:
            attrs = f' id="{key}"'
        if tag == "input":
            if not attrs:
                if node.get("type") == "range":
                    raise ValueError("unsupported_interaction:" + node.path)
                return ""
            kind = node.get("type")
            if kind not in {"range", "checkbox"}:
                raise ValueError("interaction_changed")
            for k in ("min", "max", "step", "value"):
                if k in node.attrs:
                    attrs += f' {k}="{escape(node.get(k))}"'
            return f'<input type="{kind}"{attrs}'+(" checked" if "checked" in node.attrs else "")+">"
        if tag == "output":
            tag = "span"
        for cls in ("fraction", "numerator", "denominator"):
            if node.has_cls(cls):
                attrs += f' class="{cls}"'
        start, prior = len(words), len(narration)
        inner = "".join(render(c) for c in node.children)
        # Use only projected words, never MAIC-10's aggregated parent text.
        if (tag in {"p", "li", "figcaption", "h2", "h3", "h4", "div", "article", "section"}
                and prior == len(narration) and not attrs and 'class="fraction"' not in inner
                and "<math" not in inner and "<table" not in inner):
            quote = " ".join("".join(words[start:]).split())
            if quote and len(quote) <= 600:
                target = "cue" + str(node.order)
                attrs = f' id="{target}"'
                narration.append(dict(anchor=node.path, target="#" + target, quote=quote))
        if tag == "br":
            return "<br>"
        return f"<{tag}{attrs}>{inner}</{tag}>" if tag in TAGS else inner

    body = "".join(render(root) for root in roots)
    if not (assets or "".join(words).strip()):
        raise ValueError("empty_student_content")
    if circles and controls != LAB_IDS:
        raise ValueError("interaction_changed")
    if set(redraws) != {a["anchor"] for a in assets if a["redrawn"]}:
        raise ValueError("unknown_redraw")
    document = ('<!DOCTYPE html><html><head><meta charset="utf-8">' + STYLE +
                '</head><body><label>Text size <input id="size" type="range" min="14" max="28" '
                'step="1" value="17"></label><main id="reading">' + body + "</main>" + READER +
                (_labs(source["html"]) if circles else "") + "</body></html>")
    return document, anchors, assets, excluded, narration, unsupported


def _intro_figure(source, cue_anchor, assets, question_anchors):
    """Only the illustration belonging to this exact public caption is eligible."""
    if "/figcaption" not in cue_anchor:
        return None
    parent = cue_anchor.rsplit("/", 1)[0] + "/"
    if any(cue_anchor.startswith(path + "/") for path in question_anchors):
        return None
    matches = [a for a in assets if a["anchor"].startswith(parent) and not a["redrawn"]]
    if len(matches) != 1:
        return None
    item = next(i for i in source["items"] if i["anchor"] == matches[0]["anchor"])
    raw = source["html"][item["start"]:item["end"]]
    if item["teacher_only"] or not raw.startswith("<svg ") or re.search(r"\sid=", raw.split(">")[0]):
        return None
    return [{"inline_svg": raw}]


def _intro(seed, title, cue, suggestions, *, assets=None):
    # Extractive narration only. The model can sequence cues at speech boundaries.
    facts = {"title": title, "body": cue}
    if suggestions is None:
        suggestions = [dict(effect="spotlight", quote=title), dict(effect="laser", quote=cue)]
    if not isinstance(suggestions, list) or not 1 <= len(suggestions) <= 6:
        raise ValueError("invalid_suggestions")
    content, ids = native._slide_canvas(seed, title, cue, [dict(rule="", observable="")],
                                         dict(prompt=""), "", assets=assets)
    actions = []
    for suggestion in suggestions:
        if (not isinstance(suggestion, dict) or set(suggestion) != {"effect", "quote"}
                or suggestion["effect"] not in ("laser", "spotlight", "speech")
                or suggestion["quote"] not in facts.values()):
            raise ValueError("invalid_suggestions")
        quote = suggestion["quote"]
        if suggestion["effect"] != "speech":
            name = next(k for k in facts if facts[k] == quote)
            actions.append(dict(type=suggestion["effect"], elementId=ids[name]))
        actions.append(dict(type="speech", text=quote))
    return content, actions, dict(type="slide_walkthrough", targets=list(ids.values())[:2])


def _simulation(course):
    path = Path(__file__).resolve().parents[1] / "tests/fixtures/openmaic_scenes"
    segments = native.load_annotations(path / f"{course}.annotations.json")["segments"]
    spec, = [s["interactive"] for s in segments.values() if "interactive" in s]
    # Do not include the example's final numerical answer, prediction or rubric.
    actions = spec.pop("actions")[:-1] + [dict(type="speech", text="Compare the formula with your observations.")]
    content = dict(type="interactive", html=spec.pop("html"), widgetType=spec["widgetType"],
                   widgetConfig=spec.pop("widgetConfig"), url="")
    return content, actions, dict(type="interactive_experiment", **spec)


def _reader(document, title, narration):
    actions = [dict(type="speech", text=title)]
    targets = ["#size", "#reading"]
    for item in narration:
        targets.append(item["target"])
        actions.extend([dict(type="widget_highlight", target=item["target"]),
                        dict(type="speech", text=item["quote"])])
    if not narration:
        actions.extend([dict(type="widget_highlight", target="#reading"),
                        dict(type="speech", text="Follow the original lesson in order.")])
    return (dict(type="interactive", widgetType="diagram", html=document, url=""),
            actions,
            dict(type="interactive_experiment", targets=targets,
                 variables=[dict(name="size", min=14, max=28, step=1, default=17)],
                 constraints=[dict(id="font", rule="14 <= size <= 28", description="Text size in pixels.")]))


def _verified_nodes(source):
    path = source["path"]
    if (NewBook._revision(path, _sha(source["html"])) != source["revision"]
            or parse_source(path, source["html"]) != (source["items"], source["report"])):
        raise ValueError("invalid_source")
    dom = _SourceDOM(source["html"])
    return {n.path: n for n in units._iter_descendants(dom.root)}


def _split_roots(root, question_anchors):
    """Split a KP section into teaching children and worked/practice children."""
    reading, practice = [], []
    for child in root.children:
        if child.tag == "#text":
            continue
        subtree = [child.path]
        stack = [child]
        while stack:
            node = stack.pop()
            for grand in node.children:
                if grand.tag != "#text":
                    subtree.append(grand.path)
                    stack.append(grand)
        (practice if any(path in question_anchors for path in subtree) else reading).append(child)
    return reading, practice


def _compile(source, target, suggestions, redraws, previous, nodes, *, split_practice=False):
    path = source["path"]
    kps = [i for i in source["items"] if i["kind"] == "kp" and i["target"] == target]
    if len(kps) != 1 or kps[0]["teacher_only"]:
        raise ValueError("missing_anchor")
    kp = kps[0]
    root = nodes[kp["anchor"]]
    ancestor = root.parent
    while ancestor:
        if _private(ancestor):
            raise ValueError("private_anchor")
        ancestor = ancestor.parent
    course = PILOTS.get((path, target))
    if course and kp["content_sha256"] != SIMULATION_SOURCES[course]:
        raise ValueError("simulation_source_drift")
    question_anchors = {
        item["anchor"] for item in source["items"] if item["kind"] in ("example", "practice")
    }
    practice_document = None
    practice_anchors, practice_assets, practice_narration = [], [], []
    if split_practice:
        reading_roots, practice_roots = _split_roots(root, question_anchors)
    else:
        reading_roots, practice_roots = [root], []
    if practice_roots:
        document, anchors, assets, excluded, narration, unsupported = _reading(
            source, reading_roots, redraws, course == "maths_circles")
        if kp["anchor"] not in anchors:
            anchors.insert(0, kp["anchor"])
        (practice_document, practice_anchors, practice_assets,
         practice_excluded, practice_narration, practice_unsupported) = _reading(
            source, practice_roots, redraws, course == "maths_circles")
        excluded = excluded + practice_excluded
        unsupported = unsupported + practice_unsupported
    else:
        document, anchors, assets, excluded, narration, unsupported = _reading(
            source, root, redraws, course == "maths_circles")
    title = next((n["quote"] for n in narration if re.search(r"/h[123][#\[]", n["anchor"])
                  and len(n["quote"]) <= 80), "Lesson " + str(kp["order"]))
    cue = next((n["quote"] for n in narration if n["quote"] != title
                and len(n["quote"]) <= 120 and not n["anchor"].split("/")[-1].startswith("div")), title)
    seed = _sha(_json([source["revision"], target, suggestions, redraws, previous]))
    cue_anchor = next((n["anchor"] for n in narration if n["quote"] == cue), "")
    art = _intro_figure(source, cue_anchor, assets, question_anchors)
    stages = [("intro", _intro(seed, title, cue, suggestions, assets=art))]
    if course:
        stages.append(("simulation", _simulation(course)))
    stages.append(("reading", _reader(document, title, narration)))
    if practice_document is not None:
        stages.append(("practice", _reader(practice_document, title, practice_narration)))
    revision = _sha(_json([seed, stages, native.UPSTREAM_SNAPSHOT]))
    plans = []
    for index, (role, (content, actions, evidence)) in enumerate(stages, 1):
        key = f"{revision}:{index}"
        for j, action in enumerate(actions):
            action["id"] = native._action_id(key, j)
        scene = dict(id="scene_" + _sha(key)[:16], stageId="stage_" + revision[:16],
                     type=content["type"], title=title, order=index, content=content, actions=actions)
        plan = dict(scene=scene, scene_type=scene["type"], title=title, kp_id=target,
                    segment_id=key, role=role, source_revision=source["revision"],
                    revision=revision, fallback_revision=previous, source_order=kp["order"],
                    anchors=anchors if role == "reading" else practice_anchors if role == "practice" else [kp["anchor"]],
                    assets=assets if role == "reading" else practice_assets if role == "practice" else [],
                    evidence=dict(action=evidence),
                    upstream_snapshot=native.UPSTREAM_SNAPSHOT, status="validated",
                    playback_policy=dict(effect_auto_clear_ms=native.EFFECT_AUTO_CLEAR_MS))
        diagnostics = []
        native._validate_scene(plan, diagnostics)
        if diagnostics:
            raise ValueError(diagnostics)
        plans.append(plan)
    narrations = {"reading": narration}
    if practice_document is not None:
        narrations["practice"] = practice_narration
    return dict(path=path, target=target, source_revision=source["revision"], revision=revision,
                fallback_revision=previous, suggestions=suggestions, redraws=redraws,
                excluded=excluded, unsupported_interactions=unsupported, narration=narration,
                narrations=narrations, plans=plans)


class Lessons:
    """Append-only reviewed revisions. Conversion failure cannot advance the head."""

    def __init__(self, book: NewBook):
        self.book = book
        with closing(sqlite3.connect(book.db)) as conn, conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS lesson_reviews(
                revision TEXT PRIMARY KEY, path TEXT NOT NULL, target TEXT NOT NULL,
                payload TEXT NOT NULL, reviewer TEXT NOT NULL, checksum TEXT NOT NULL)""")

    @staticmethod
    def _head(conn, path, target):
        row = conn.execute("""SELECT revision FROM lesson_reviews WHERE path=? AND target=?
                              ORDER BY rowid DESC LIMIT 1""", (path, target)).fetchone()
        return row[0] if row else None

    def draft(self, path, target, *, suggestions=None, redraws=None):
        source = self.book.approved(path)
        with closing(sqlite3.connect(self.book.db)) as conn:
            previous = self._head(conn, path, target)
        return _compile(source, target, suggestions, {} if redraws is None else redraws, previous, _verified_nodes(source))

    def chapter(self, path):
        source = self.book.approved(path)
        nodes = _verified_nodes(source)
        plans, blocked = [], []
        with closing(sqlite3.connect(self.book.db)) as conn:
            heads = {target: rev for target, rev in conn.execute(
                "SELECT target,revision FROM lesson_reviews WHERE path=? ORDER BY rowid", (path,))}
        for item in source["items"]:
            if item["kind"] != "kp":
                continue
            try:
                target = item["target"]
                plans.append(_compile(source, target, None, {}, heads.get(target), nodes))
            except ValueError as exc:
                blocked.append(dict(anchor=item["anchor"], reason=str(exc)))
        covered = {a for draft in plans for plan in draft["plans"] for a in plan["anchors"]}
        return dict(drafts=plans, blocked=blocked,
                    unmapped=[i["anchor"] for i in source["items"] if i["anchor"] not in covered])

    def approve(self, draft, reviewer):
        if not isinstance(reviewer, str) or not reviewer.strip():
            raise ValueError("teacher_review_required")
        path, target = draft["path"], draft["target"]
        expected = self.draft(path, target, suggestions=draft["suggestions"], redraws=draft["redraws"])
        payload = _json(expected)
        if _json(draft) != payload:
            raise ValueError("lesson_drift")
        revision = expected["revision"]
        with closing(sqlite3.connect(self.book.db)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if (self._head(conn, path, target) != expected["fallback_revision"]
                    or self.book._pointers(conn, path)[0] != expected["source_revision"]):
                raise ValueError("stale_revision")
            checksum = _sha(_json([revision, path, target, payload, reviewer]))
            conn.execute("INSERT INTO lesson_reviews VALUES (?,?,?,?,?,?)",
                         (revision, path, target, payload, reviewer, checksum))
        return revision

    def approved(self, path, target):
        if _preview(path):
            raise ValueError("preview_only")
        with closing(sqlite3.connect(self.book.db)) as conn:
            for row in conn.execute("""SELECT * FROM lesson_reviews WHERE path=? AND target=?
                                       ORDER BY rowid DESC""", (path, target)):
                revision, _, _, payload, reviewer, checksum = row
                if not reviewer.strip() or checksum != _sha(_json(row[:-1])):
                    continue
                # A checksum alone cannot prove a scene still corresponds to its
                # reviewed source. Rebuild against that immutable revision, even
                # when a newer book revision has since been approved.
                try:
                    lesson = json.loads(payload)
                    source_id = lesson["source_revision"]
                    if not conn.execute("SELECT 1 FROM reviews WHERE revision=?", (source_id,)).fetchone():
                        continue
                    source = self.book._snapshot(conn, source_id)
                    if not source or source["path"] != path or source["report"]["blockers"]:
                        continue
                    expected = _compile(source, target, lesson["suggestions"], lesson["redraws"],
                                        lesson["fallback_revision"], _verified_nodes(source))
                    if expected["revision"] == revision and payload == _json(expected):
                        return expected
                except (KeyError, ValueError, TypeError):
                    continue
        raise ValueError("lesson_review_required")
