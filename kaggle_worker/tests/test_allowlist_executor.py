"""Testes unitários e verificação estática AST do executor restrito por allowlist."""

from __future__ import annotations

import ast
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from kaggle_worker.allowlist_executor import ActionRejectedError, AllowlistExecutor  # noqa: E402


class FakeBackend:
    """Backend em memória para validar dispatch sem GUI real."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple]] = []

    def click(self, x: int, y: int, button: str = "left", clicks: int = 1) -> None:
        self.calls.append(("click", (x, y, button, clicks)))

    def move_to(self, x: int, y: int) -> None:
        self.calls.append(("move_to", (x, y)))

    def drag_and_drop(self, x1: int, y1: int, x2: int, y2: int) -> None:
        self.calls.append(("drag_and_drop", (x1, y1, x2, y2)))

    def scroll(self, x: int, y: int, delta_x: int, delta_y: int) -> None:
        self.calls.append(("scroll", (x, y, delta_x, delta_y)))

    def type_text(self, text: str) -> None:
        self.calls.append(("type_text", (text,)))

    def press_key(self, key: str) -> None:
        self.calls.append(("press_key", (key,)))

    def hotkey(self, keys: list[str]) -> None:
        self.calls.append(("hotkey", (tuple(keys),)))

    def wait(self, seconds: float) -> None:
        self.calls.append(("wait", (seconds,)))

    def navigate(self, url: str) -> None:
        self.calls.append(("navigate", (url,)))

    def screenshot(self) -> str:
        self.calls.append(("screenshot", ()))
        return "fake_shot.png"


class TestAllowlistExecutor(unittest.TestCase):
    def setUp(self) -> None:
        self.policy = json.loads((ROOT / "config" / "allowlist.policy.json").read_text(encoding="utf-8"))
        self.executor = AllowlistExecutor(self.policy, allowed_domains_override=["example.com"])
        self.backend = FakeBackend()

    def test_allowed_actions_execute(self) -> None:
        res_click = self.executor.execute({"action": "click", "params": {"x": 100, "y": 200}}, self.backend)
        self.assertTrue(res_click.accepted)
        res_type = self.executor.execute({"action": "type_text", "params": {"text": "consulta"}}, self.backend)
        self.assertTrue(res_type.accepted)
        res_key = self.executor.execute({"action": "press_key", "params": {"key": "enter"}}, self.backend)
        self.assertTrue(res_key.accepted)
        res_hk = self.executor.execute({"action": "hotkey", "params": {"keys": ["ctrl", "c"]}}, self.backend)
        self.assertTrue(res_hk.accepted)
        res_nav = self.executor.execute(
            {"action": "navigate", "params": {"url": "https://example.com/page"}}, self.backend
        )
        self.assertTrue(res_nav.accepted)
        self.assertEqual(len(self.backend.calls), 5)

    def test_rejects_arbitrary_code_and_disallowed_actions(self) -> None:
        bad_commands = [
            {"action": "shell", "params": {"cmd": "ls"}},
            {"action": "click", "code": "eval('1+1')", "params": {"x": 10, "y": 10}},
            {"action": "click", "script": "import os", "params": {"x": 10, "y": 10}},
            {"action": "click", "command": "rm -rf /", "params": {"x": 10, "y": 10}},
            {"action": "hotkey", "params": {"keys": ["ctrl", "alt", "t"]}},
            {"action": "press_key", "params": {"key": "f12"}},
            {"action": "click", "params": {"x": 1920, "y": 100}},
            {"action": "click", "params": {"x": True, "y": 100}},
            {"action": "wait", "params": {"seconds": 99}},
            {"action": "navigate", "params": {"url": "http://example.com"}},
            {"action": "navigate", "params": {"url": "https://127.0.0.1/admin"}},
            {"action": "navigate", "params": {"url": "https://unlisted.invalid"}},
        ]
        for bad in bad_commands:
            with self.subTest(bad=bad):
                with self.assertRaises(ActionRejectedError):
                    self.executor.execute(bad, self.backend)
        self.assertEqual(len(self.backend.calls), 0)

    def test_policy_mutation_does_not_expand_executor(self) -> None:
        self.policy["allowed_actions"].append("shell")
        with self.assertRaises(ActionRejectedError):
            self.executor.validate({"action": "shell", "params": {}})

    def test_fail_closed_without_allowed_domains(self) -> None:
        strict_exec = AllowlistExecutor(self.policy, allowed_domains_override=[])
        with self.assertRaises(ActionRejectedError):
            strict_exec.validate({"action": "navigate", "params": {"url": "https://example.com"}})

    def test_static_ast_no_forbidden_calls_in_worker_package(self) -> None:
        forbidden_names = {"eval", "exec", "compile", "__import__"}
        forbidden_imports = {"subprocess", "pickle", "marshal"}
        py_files = sorted((SRC / "kaggle_worker").glob("*.py"))
        self.assertGreater(len(py_files), 0)

        for py_file in py_files:
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(
                        node.func.id,
                        forbidden_names,
                        msg=f"Chamada proibida '{node.func.id}' em {py_file.name}",
                    )
                if isinstance(node, ast.Attribute) and node.attr == "popen":
                    self.fail(f"Chamada de shell proibida '.{node.attr}' em {py_file.name}")
                if (
                    isinstance(node, ast.Attribute)
                    and node.attr == "system"
                    and isinstance(node.value, ast.Name)
                    and node.value.id == "os"
                ):
                    self.fail(f"Chamada de shell proibida 'os.system' em {py_file.name}")
                if isinstance(node, ast.keyword) and node.arg == "shell":
                    if isinstance(node.value, ast.Constant) and node.value.value is True:
                        self.fail(f"Uso proibido de shell=True em {py_file.name}")
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotIn(
                            alias.name.split(".")[0],
                            forbidden_imports,
                            msg=f"Import proibido '{alias.name}' em {py_file.name}",
                        )
                if isinstance(node, ast.ImportFrom) and node.module:
                    self.assertNotIn(
                        node.module.split(".")[0],
                        forbidden_imports,
                        msg=f"Import proibido '{node.module}' em {py_file.name}",
                    )


if __name__ == "__main__":
    unittest.main()
