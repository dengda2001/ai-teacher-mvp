"""M1 前端 demo 冒烟测试（标准库 unittest，零第三方依赖）。

覆盖：服务启动 → 重置会话 → 建 session → start → node_enter → explain（含 visuals）
     → /api/state 返回 9 个大纲节点 → 首页可访问。

运行：python3 -m unittest tests.test_web_smoke -v
"""
from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request

from agent import web


def _req(method: str, url: str, body: dict | None = None):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    r = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(r, timeout=10) as resp:
        raw = resp.read().decode("utf-8")
        ctype = resp.headers.get("Content-Type", "")
        if "json" in ctype:
            return json.loads(raw)
        return raw


class WebSmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = web.make_server("127.0.0.1", 0)
        cls.port = cls.srv.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.thread.join(timeout=5)

    def test_flow(self):
        # 重新开始，保证确定的大纲初始状态
        r = _req("POST", self.base + "/api/reset")
        sid = r["sid"]
        self.assertTrue(sid)

        # 侧栏状态：9 个节点
        state = _req("GET", self.base + f"/api/state?sid={sid}")
        self.assertEqual(len(state["outline"]), 9)
        self.assertEqual(state["outline"][0]["status"], "pending")

        # 第一步：进入第一个节点
        a1 = _req("POST", self.base + "/api/step", {"sid": sid, "event": {"type": "start"}})
        self.assertEqual(a1["type"], "node_enter")
        self.assertEqual(a1["seq"], 1)

        # 进入后当前节点应变为 current
        state2 = _req("GET", self.base + f"/api/state?sid={sid}")
        self.assertEqual(state2["outline"][0]["status"], "current")

        # 第二步：讲解，且带 visuals 键（契约）
        a2 = _req("POST", self.base + "/api/step", {"sid": sid, "event": {"type": "start"}})
        self.assertEqual(a2["type"], "explain")
        self.assertIn("visuals", a2)
        self.assertIsInstance(a2["visuals"], list)

    def test_backend_does_not_serve_html(self):
        # 前后端分离：后端不再托管页面，GET / 应 404
        with self.assertRaises(urllib.error.HTTPError) as cm:
            _req("GET", self.base + "/")
        self.assertEqual(cm.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
