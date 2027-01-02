"""Compile verified AI candidates for disposable local rehearsals only."""
import argparse
import base64
import json
from copy import deepcopy
from html import escape
from pathlib import Path
import re
import tempfile

from app import openmaic_new_book as book
from app import openmaic_svg as svg
from app import openmaic_visual_source as images
from app.openmaic_auto_review import AutoReview
from app.openmaic_source_choice import structured_prediction, with_prediction
from app.openmaic_rehearsal_lines import edit_lines
from app.openmaic_visual_geometry import correct_geometry
from app.openmaic_scenes import UPSTREAM_SNAPSHOT
from scripts.openmaic_pilot import finish, save


def compile_candidate(directory, page, target, *, rehearsal=False, approved_revision=None, prediction=False, question=None):
    from app.openmaic_auto_author import load_verified

    if (rehearsal is not True and not approved_revision) or page not in book.MANIFEST:
        raise ValueError("isolated_rehearsal_required")
    context, spec, report = load_verified(directory, book.ROOT / page)
    if (report.get("status") != "generated" or report.get("review_status") != "pending"
            or not re.fullmatch("[a-f0-9]{64}", report.get("version", ""))
            or context["kp"]["target"] != target or context["source_page"] != page):
        raise ValueError("candidate_binding")
    evidence, data = images.extract(page, target, index=context["visual_source"]["sourceFingerprint"]["index"])
    fp = evidence["sourceFingerprint"]
    if (context["source_sha"] != fp["sha256"] or context["visual_source"]["sourceFingerprint"] != fp
            or context["visual_source"]["status"] != evidence["status"]):
        raise ValueError("source_drift")
    intro = dict(role="intro", kp_id=target, status="validated", upstream_snapshot=UPSTREAM_SNAPSHOT,
                 scene=dict(title=context["kp"]["title"], stageId="stage_" + report["version"][:16]))
    corrected, geometry = correct_geometry(spec)
    if corrected != spec and (approved_revision is not None or not rehearsal):
        raise ValueError("geometry_requires_new_review")
    rendered, script, cue = corrected, context, None
    edits = []
    key = None
    if question is not None and (not rehearsal or approved_revision is not None):
        raise ValueError("prediction_rehearsal_only")
    if rehearsal and approved_revision is None:
        script, edits = edit_lines(context)
        if question is not None:
            rendered, script, cue, key = structured_prediction(corrected, script, report["version"], question)
        elif prediction:
            rendered, script, cue = with_prediction(corrected, script)
    plan = svg.build_plan(intro, rendered, script)
    if edits:
        plan["board"]["rehearsalEdits"] = edits
    if cue:
        cue["anchorId"] = plan["scene"]["actions"][cue["action_index"] - 1]["target"]
        plan["cue_user"] = cue
        if key:
            plan["prediction_key"] = key
    content = plan["scene"]["content"]
    if data is not None:
        # Keep source and generated geometry in independent coordinate systems.
        url = "data:" + fp["mime"] + ";base64," + base64.b64encode(data).decode("ascii")
        panel = ('<details id="original"><summary>教材原图</summary>'
                 f'<img alt="{escape(evidence["label"], quote=True)}" src="{url}"></details>')
        content["html"] = content["html"].replace("<body>", "<body>" + panel, 1).replace(
            "default-src 'none';", "default-src 'none'; img-src data:;", 1)
    review = AutoReview(directory, context, spec, report["version"])
    status = review.status()
    if status == "approved" and (corrected != spec or edits or cue):
        raise ValueError("geometry_requires_new_review")
    if status == "rejected" or (approved_revision is not None and
                                (status != "approved" or approved_revision != review.revision)):
        raise ValueError("review_blocked")
    plan["board"].update(sourceFingerprint=fp, geometry=geometry, candidateVersion=report["version"],
                         review=status, reviewRevision=review.revision, preview_only=True, publishable=False,
                         document_sha256=book._sha(content["html"]))
    return plan


def insert_candidate(kp, directory, page):
    target = kp["target"]
    sidecar = Path(directory) / "prediction.json"
    question = None
    if sidecar.is_symlink():
        raise ValueError("prediction_file")
    if sidecar.exists():
        if not sidecar.is_file() or sidecar.stat().st_size > 32768:
            raise ValueError("prediction_file")
        question = json.loads(sidecar.read_text(encoding="utf-8"))
        if not isinstance(question, dict):
            raise ValueError("prediction_schema")
    plan = compile_candidate(directory, page, target, rehearsal=True, question=question,
                             prediction=not any(s.get("board") for s in kp["segments"]))
    if kp["source"]["sha256"] != plan["board"]["source_sha"]:
        raise ValueError("assignment_source_mismatch")
    if plan["board"]["review"] != "pending":
        raise ValueError("use independent approved export")
    segment = deepcopy(kp["segments"][0])
    scene = plan["scene"]
    segment.update(segment_id=target + ":visual:sync", title=scene["title"],
                   text=scene["actions"][1]["text"], sceneType="interactive", board=plan["board"],
                   interactive=dict(plan["evidence"]["action"], html=scene["content"]["html"],
                                    actions=scene["actions"], widgetConfig={"type": "diagram"}))
    if "cue_user" in plan:
        segment["cue_user"] = plan["cue_user"]
    if "prediction_key" in plan:
        segment["prediction_key"] = plan["prediction_key"]
    kp["segments"].insert(1, segment)
    for order, item in enumerate(kp["segments"], 1):
        item["order"] = order


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidate-dir", type=Path, required=True)
    parser.add_argument("--page", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--out", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--rehearsal", action="store_true")
    mode.add_argument("--approved-revision")
    args = parser.parse_args()
    root = args.out.resolve()
    if root.parent not in {Path(tempfile.gettempdir()).resolve(), Path("/tmp").resolve()}:
        parser.error("use a fresh temporary directory")
    plan = compile_candidate(args.candidate_dir, args.page, args.target, rehearsal=args.rehearsal,
                             approved_revision=args.approved_revision)
    board = plan["board"]
    course = dict(course_id="auto_" + board["candidateVersion"][:16], title=plan["title"],
                  source=dict(path=args.page, sha256=board["source_sha"]), target=args.target,
                  status="preview", review_status=board["review"], rehearsal_only=True, plans=[plan])
    finish(course, {})
    root.mkdir(mode=0o700)
    save(root / "preview.json", dict(contractVersion="0.35.0", courses=[course]))
    print(root / "preview.json")


if __name__ == "__main__":
    main()
