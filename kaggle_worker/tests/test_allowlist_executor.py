"""Testes unitários e auditoria AST do executor restrito (7 ações) e do adaptador Agent S3."""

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

from kaggle_worker.agent_s3_adapter import (  # noqa: E402
    AgentS3InvalidResponseError,
    AgentS3ModelUnavailableError,
    AgentS3Observation,
    AgentS3SessionAdapter,
    build_agent_s3_engine_params,
    parse_agent_s3_response,
)
from kaggle_worker.allowlist_executor import (  # noqa: E402
    ActionRejectedError,
    AllowlistExecutor,
    UncertainActionEffectError,
)


class FakeBackend:
    """Backend em memória restrito estritamente às operações permitidas."""

    def __init__(self, *, fail_click: Exception | None = None) -> None:
        self.calls: list[tuple[str, tuple]] = []
        self._fail_click = fail_click

    def click(self, x: int, y: int, clicks: int = 1) -> None:
        if self._fail_click is not None:
            raise self._fail_click
        self.calls.append(("click", (x, y, clicks)))

    def scroll(self, x: int, y: int, delta_x: int, delta_y: int) -> None:
        self.calls.append(("scroll", (x, y, delta_x, delta_y)))

    def type_text(self, text: str, field_id: str) -> None:
        self.calls.append(("type_text", (text, field_id)))

    def press_key(self, key: str) -> None:
        self.calls.append(("press_key", (key,)))

    def wait(self, seconds: float) -> None:
        self.calls.append(("wait", (seconds,)))

    def screenshot(self) -> str:
        self.calls.append(("screenshot", ()))
        return "fake_shot.png"


class FakeAgentS3SDK:
    """Simula apenas o contrato tipado de predict(instruction, observation)."""

    def __init__(self, scripted_outputs: list) -> None:
        self._outputs = list(scripted_outputs)
        self.reset_calls = 0
        self.observations: list[dict] = []

    def reset(self) -> None:
        self.reset_calls += 1

    def predict(self, *, instruction: str, observation: dict) -> tuple[dict, list]:
        self.observations.append(observation)
        item = self._outputs.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class TestAllowlistExecutor(unittest.TestCase):
    def setUp(self) -> None:
        self.policy = json.loads((ROOT / "config" / "allowlist.policy.json").read_text(encoding="utf-8"))
        self.executor = AllowlistExecutor(
            self.policy,
            allowed_domains_override=["example.com"],
            allowed_field_ids=["search_box"],
            allow_double_click=False,
        )
        self.backend = FakeBackend()

    def test_exact_seven_allowed_actions(self) -> None:
        expected = {"screenshot", "click", "double_click", "scroll", "press_key", "type_text", "wait"}
        self.assertEqual(set(self.executor.allowed_actions), expected)

    def test_authorized_actions_execute(self) -> None:
        self.assertTrue(self.executor.execute({"action": "screenshot"}, self.backend).accepted)
        self.assertTrue(
            self.executor.execute({"action": "click", "params": {"x": 100, "y": 200}}, self.backend).accepted
        )
        self.assertTrue(
            self.executor.execute(
                {"action": "scroll", "params": {"x": 500, "y": 500, "delta_x": 0, "delta_y": 300}},
                self.backend,
            ).accepted
        )
        self.assertTrue(
            self.executor.execute({"action": "press_key", "params": {"key": "enter"}}, self.backend).accepted
        )
        self.assertTrue(
            self.executor.execute(
                {"action": "type_text", "params": {"text": "consulta", "field_id": "search_box"}},
                self.backend,
            ).accepted
        )
        self.assertTrue(
            self.executor.execute({"action": "wait", "params": {"seconds": 0.5}}, self.backend).accepted
        )
        self.assertEqual(len(self.backend.calls), 6)

    def test_double_click_requires_explicit_authorization(self) -> None:
        with self.assertRaises(ActionRejectedError):
            self.executor.execute({"action": "double_click", "params": {"x": 10, "y": 20}}, self.backend)

        authorized_exec = AllowlistExecutor(
            self.policy,
            allowed_domains_override=["example.com"],
            allow_double_click=True,
        )
        res = authorized_exec.execute({"action": "double_click", "params": {"x": 10, "y": 20}}, self.backend)
        self.assertTrue(res.accepted)
        self.assertEqual(self.backend.calls[-1], ("click", (10, 20, 2)))

    def test_rejects_removed_actions_unauthorized_fields_and_code(self) -> None:
        bad_commands = [
            {"action": "right_click", "params": {"x": 10, "y": 10}},
            {"action": "move_to", "params": {"x": 10, "y": 10}},
            {"action": "drag_and_drop", "params": {"x1": 10, "y1": 10, "x2": 50, "y2": 50}},
            {"action": "hotkey", "params": {"keys": ["ctrl", "c"]}},
            {"action": "navigate", "params": {"url": "https://example.com"}},
            {"action": "shell", "params": {"cmd": "ls"}},
            {"action": "click", "code": "eval('1+1')", "params": {"x": 10, "y": 10}},
            {"action": "click", "script": "import os", "params": {"x": 10, "y": 10}},
            {"action": "click", "command": "rm -rf /", "params": {"x": 10, "y": 10}},
            {"action": "type_text", "params": {"text": "abc"}},
            {"action": "type_text", "params": {"text": "abc", "field_id": "other_field"}},
            {"action": "type_text", "params": {"text": "abc", "field_id": "search_box", "field_type": "password"}},
            {"action": "press_key", "params": {"key": "f12"}},
            {"action": "click", "params": {"x": 1920, "y": 100}},
            {"action": "click", "params": {"x": True, "y": 100}},
            {"action": "wait", "params": {"seconds": 99}},
        ]
        for bad in bad_commands:
            with self.subTest(bad=bad):
                with self.assertRaises(ActionRejectedError):
                    self.executor.execute(bad, self.backend)
        self.assertEqual(len(self.backend.calls), 0)

    def test_validate_page_url_enforces_domain_rules(self) -> None:
        self.assertEqual(self.executor.validate_page_url("https://example.com/ok"), "https://example.com/ok")
        for bad_url in (
            "http://example.com",
            "https://127.0.0.1/admin",
            "https://unlisted.invalid/",
        ):
            with self.subTest(url=bad_url):
                with self.assertRaises(ActionRejectedError):
                    self.executor.validate_page_url(bad_url)

    def test_mutating_action_error_raises_uncertain_effect(self) -> None:
        failing = FakeBackend(fail_click=TimeoutError("browser froze"))
        with self.assertRaises(UncertainActionEffectError):
            self.executor.execute({"action": "click", "params": {"x": 50, "y": 50}}, failing)

    def test_policy_mutation_does_not_expand_executor(self) -> None:
        self.policy["allowed_actions"].append("right_click")
        with self.assertRaises(ActionRejectedError):
            self.executor.validate({"action": "right_click", "params": {"x": 10, "y": 10}})

    def test_agent_s3_adapter_integrates_with_allowlist_and_feedback(self) -> None:
        params = build_agent_s3_engine_params(
            main_model_id="CONFIGURE_MAIN_MODEL_ID",
            main_endpoint_url="CONFIGURE_MAIN_MODEL_HTTPS_ENDPOINT",
            grounding_model_id="UI-TARS-1.5-7B",
            grounding_endpoint_url="CONFIGURE_GROUNDING_HTTPS_ENDPOINT",
        )
        sdk = FakeAgentS3SDK(
            [
                ({"reason": "clique inicial"}, [{"action": "click", "params": {"x": 120, "y": 240}}]),
                ({"reason": "concluído"}, ["DONE"]),
            ]
        )
        adapter = AgentS3SessionAdapter(sdk, engine_params=params)
        obs = AgentS3Observation(
            step_index=0,
            screenshot_ref="shot_0.png",
            url="https://example.com/",
            title="Example",
            untrusted_text_sample="texto",
        )
        d1 = adapter.request_next_decision(instruction="testar", observation=obs)
        self.assertEqual(d1.kind, "action")
        res = self.executor.execute(d1.action_payload or {}, self.backend)
        self.assertTrue(res.accepted)
        adapter.record_execution_feedback(step_index=0, action=res.action, accepted=True, detail=res.detail)

        obs2 = AgentS3Observation(
            step_index=1,
            screenshot_ref="shot_1.png",
            url="https://example.com/",
            title="Example",
            untrusted_text_sample="texto",
            last_execution_feedback=adapter.last_feedback,
        )
        d2 = adapter.request_next_decision(instruction="testar", observation=obs2)
        self.assertEqual(d2.kind, "done")
        self.assertEqual(sdk.reset_calls, 1)
        self.assertEqual(sdk.observations[1]["last_execution_feedback"]["action"], "click")

    def test_agent_s3_rejects_raw_code_and_handles_model_unavailable(self) -> None:
        with self.assertRaises(AgentS3InvalidResponseError):
            parse_agent_s3_response({}, ["import os; os.system('id')"])
        with self.assertRaises(AgentS3InvalidResponseError):
            parse_agent_s3_response({}, [{"action": "click", "code": "eval('1')"}])

        params = build_agent_s3_engine_params(
            main_model_id="m",
            main_endpoint_url="CONFIGURE_MAIN_MODEL_HTTPS_ENDPOINT",
            grounding_model_id="UI-TARS-1.5-7B",
            grounding_endpoint_url="CONFIGURE_GROUNDING_HTTPS_ENDPOINT",
        )
        sdk = FakeAgentS3SDK([ConnectionError("offline")])
        adapter = AgentS3SessionAdapter(sdk, engine_params=params)
        obs = AgentS3Observation(0, "s.png", "https://example.com/", "t", "")
        with self.assertRaises(AgentS3ModelUnavailableError):
            adapter.request_next_decision(instruction="x", observation=obs)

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
