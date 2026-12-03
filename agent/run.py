"""M1 批量驱动 —— eval 用，不是产品形态。

产品形态是前端 + HTTP，见 api.py。这个脚本的作用是：
    一条命令跑完一章，出数字，能进 CI 和回归对比。

用法：
    python3 -m agent.run                          # 默认合成学生，全章跑一遍
    python3 -m agent.run --seed 7 --verbose
    python3 -m agent.run --mastery heat=0.9,fuse=0.2
    python3 -m agent.run --repeat 20              # 20 个随机种子，出分布
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent.grade_adapter import RuleGrader          # noqa: E402
from agent.llm import StubTeacher                   # noqa: E402
from agent.loop import (COURSE, Ctx, Store, Trace, run)  # noqa: E402
from agent.student import SyntheticStudent          # noqa: E402


def parse_mastery(s: str | None) -> dict[str, float]:
    if not s:
        return {}
    out = {}
    for part in s.split(","):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        try:
            out[k.strip()] = float(v)
        except ValueError:
            print(f"忽略无法解析的 mastery 项: {part}", file=sys.stderr)
    return out


def make_lookup(store):
    """合成学生用：按 q_id/example_id 从 DB 取标准答案（eval 专用，不进主流程）。"""
    def lookup(qid: str | None):
        if not qid:
            return None
        r = store.con.execute(
            "SELECT answer FROM question WHERE q_id=?", (qid,)).fetchone()
        if r is None:
            r = store.con.execute(
                "SELECT answer FROM example WHERE id=?", (qid,)).fetchone()
        return r["answer"] if r else None
    return lookup


def one_run(seed: int | None, mastery: dict[str, float], verbose: bool) -> dict:
    store = Store()
    trace = Trace(os.path.join(os.path.dirname(__file__), "..",
                               f"trace_seed{seed if seed is not None else 'r'}.jsonl"))
    ctx = Ctx(store=store, teacher=StubTeacher(), grader=RuleGrader(),
              trace=trace, student_id="synth_001", course_id=COURSE)

    # 每次运行前重置该学生的状态，保证可复现
    store.con.execute("DELETE FROM answer WHERE student_id='synth_001'")
    store.con.execute("DELETE FROM mastery WHERE student_id='synth_001'")
    store.con.execute("UPDATE outline SET status='pending' WHERE student_id='synth_001'")
    store.con.commit()

    student = SyntheticStudent(true_mastery=mastery, seed=seed,
                               lookup=make_lookup(store))
    sid = store.new_session("synth_001")
    stats = run(ctx, sid, student, verbose=verbose)

    summary = store.con.execute(
        "SELECT AVG(level) a, COUNT(*) n FROM mastery WHERE student_id='synth_001'"
    ).fetchone()
    rows = store.con.execute(
        "SELECT kp_id, level FROM mastery WHERE student_id='synth_001' ORDER BY kp_id"
    ).fetchall()

    store.con.close()
    return {
        "seed": seed,
        "steps": stats.steps,
        "nodes_done": stats.nodes_done,
        "nodes_abandoned": stats.nodes_abandoned,
        "questions": stats.questions,
        "correct": stats.correct,
        "examples": stats.examples,
        "replans": stats.replans,
        "stopped": stats.stopped_reason,
        "mastery_avg": round(summary["a"] or 0.0, 4),
        "mastery_nodes": summary["n"],
        "measured": {r["kp_id"].split("#")[-1]: round(r["level"], 3) for r in rows},
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--mastery", type=str, default=None,
                    help="如 heat=0.9,fuse=0.2（知识点 anchor 名）")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    truth = parse_mastery(a.mastery)
    results = []
    for i in range(a.repeat):
        seed = a.seed + i if a.repeat > 1 else a.seed
        r = one_run(seed, truth, a.verbose and a.repeat == 1)
        r["truth_avg"] = round(statistics.mean(truth.values()), 3) if truth else None
        results.append(r)

    if a.json or a.repeat > 1:
        print(json.dumps(results if a.repeat > 1 else results[0],
                         ensure_ascii=False, indent=2))
    if a.repeat > 1:
        avgs = [r["mastery_avg"] for r in results]
        done = [r["nodes_done"] for r in results]
        aband = [r["nodes_abandoned"] for r in results]
        print(f"\n{len(results)} 次运行：")
        print(f"  mastery_avg   mean={statistics.mean(avgs):.3f} "
              f"sd={statistics.pstdev(avgs):.3f} "
              f"min={min(avgs):.3f} max={max(avgs):.3f}")
        print(f"  nodes_done    mean={statistics.mean(done):.2f}  "
              f"nodes_abandoned mean={statistics.mean(aband):.2f}")
        if truth:
            print(f"  真值 mastery_avg={statistics.mean(truth.values()):.3f}")
    elif not a.json:
        r = results[0]
        print("\n===== 结果 =====")
        print(f"  步骤 {r['steps']}  节点通过 {r['nodes_done']}  "
              f"未通过 {r['nodes_abandoned']}  重讲 {r['replans']}")
        print(f"  练习题 {r['questions']}  答对 {r['correct']}  "
              f"例题 {r['examples']}")
        print(f"  测出 mastery_avg = {r['mastery_avg']}  ({r['mastery_nodes']} 个节点)")
        if r.get("truth_avg") is not None:
            print(f"  预设真值 avg     = {r['truth_avg']}")
        print(f"  测出明细: {r['measured']}")
        print(f"  停止原因: {r['stopped']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
