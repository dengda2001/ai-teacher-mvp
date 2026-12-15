"""完整图构建冒烟测试：节点齐全、fan-out/join 可编译。"""
from __future__ import annotations

import unittest

from runtime.teaching.contracts import RunContext
from runtime.teaching.graph import GraphDeps, build_graph


class GraphTest(unittest.TestCase):
    def test_graph_compiles_with_all_nodes(self) -> None:
        ctx = RunContext(
            trace_id="trace-1",
            thread_id="2:1:10",
            lesson_session_id=10,
            kp_id=1,
            step="graph",
            purpose="graph",
        )
        graph = build_graph(
            GraphDeps(
                repos=None,  # type: ignore[arg-type]
                ctx=ctx,
                teacher=None,  # type: ignore[arg-type]
                grader=None,  # type: ignore[arg-type]
                planner=None,  # type: ignore[arg-type]
                now_fn=lambda: 1_000,
            )
        )
        node_names = set(graph.get_graph().nodes)
        for name in (
            "begin", "prepare", "review_prev", "review", "review_grade",
            "review_end", "explain_plan", "explain_kp", "worked_example",
            "example_grade", "example_solution", "practice", "grade",
            "student_turn", "followup_agent", "decide", "finish_kp",
            "next_kp", "summary",
        ):
            self.assertIn(name, node_names)


if __name__ == "__main__":
    unittest.main()
