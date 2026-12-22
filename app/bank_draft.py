"""Build one review-only multipart proposal from an isolated bank candidate."""
import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from domain.multipart import parse_spec
from llm.types import LLMRequest
from runtime.teaching.prompts import read_prompt


def read_candidate(path: Path, candidate_id: str) -> dict:
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        row = db.execute(
            """SELECT c.id, c.chapter_id, c.locator, c.stem, c.answer, c.kind,
                      c.media, ch.subject, ch.sha256
               FROM candidate c JOIN chapter ch ON ch.id=c.chapter_id WHERE c.id=?""",
            (candidate_id,),
        ).fetchone()
    if row is None:
        raise ValueError("未找到候选题")
    return dict(row)


def propose(candidate: dict, gateway) -> dict:
    source = {k: candidate[k] for k in ("id", "subject", "chapter_id", "locator", "sha256")}
    stem, answer = candidate.get("stem") or "", candidate.get("answer") or ""
    draft = dict(status="pending", source=source, stem=stem, answer=answer)
    if (not stem.strip() or not answer.strip() or candidate.get("kind") == "drawing"
            or json.loads(candidate.get("media") or "[]") or "[diagram]" in (stem + answer).lower()):
        return dict(draft, issue="题目依赖图示或缺少原文，需人工核对")
    system = read_prompt("feedback/draft_parts.md")
    result, _ = gateway.complete_json(LLMRequest(
        messages=[{"role": "system", "content": system},
                  {"role": "user", "content": json.dumps(
                      dict(subject=source["subject"], stem=stem, answer=answer), ensure_ascii=False)}],
        temperature=0, max_tokens=4096,
        metadata={"purpose": "bank_draft", "prompt_hash": hashlib.sha256(system.encode()).hexdigest()},
    ))
    try:
        if not isinstance(result, dict) or result.get("unsupported"):
            raise ValueError("存在不支持的小问")
        parts = parse_spec(result)["parts"]
        evidence, clean = {}, []
        for part in parts:
            quotes = {}
            for field, original in (("prompt_quote", stem), ("answer_quote", answer)):
                quote = part.get(field)
                if not isinstance(quote, str) or not quote.strip() or quote not in original:
                    raise ValueError("小问缺少可核对的原文依据")
                quotes[field] = quote
            evidence[part["id"]] = quotes
            clean.append({k: part[k] for k in ("id", "label", "marks", "input")})
    except ValueError as exc:
        return dict(draft, issue=str(exc))
    return dict(draft, evidence=evidence, answer_type=4,
                answer_spec={"type": "multi_part", "parts": clean})


def main():
    from api.config import load_env_file
    from llm.factory import build_llm_components

    cli = argparse.ArgumentParser(description="将单道候选题和参考答案送至配置的模型，仅打印待审 JSON")
    cli.add_argument("bank", type=Path)
    cli.add_argument("candidate_id")
    args = cli.parse_args()
    candidate = read_candidate(args.bank, args.candidate_id)
    load_env_file()
    print(json.dumps(propose(candidate, build_llm_components().gateway), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
