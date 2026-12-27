"""Testes unitários e auditoria AST do executor restrito (7 ações) e do adaptador Agent S3."""

from __future__ import annotations

import ast
import json
import struct
import sys
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from kaggle_worker.agent_s3_adapter import (  # noqa: E402
    AgentS3AdapterError,
    AgentS3InvalidResponseError,
    AgentS3ModelUnavailableError,
    AgentS3Observation,
    AgentS3SessionAdapter,
    ScreenshotValidationError,
    build_agent_s3_adapter_from_config,
    build_agent_s3_engine_params,
    parse_agent_s3_response,
    translate_pyautogui_snippet_to_action,
    validate_png_screenshot_bytes,
)
from kaggle_worker.allowlist_executor import (  # noqa: E402
    ActionRejectedError,
    AllowlistExecutor,
    UncertainActionEffectError,
)
from kaggle_worker.model_endpoints import ModelEndpointSpec  # noqa: E402
from kaggle_worker.secrets_loader import SecretHandle  # noqa: E402


def _make_valid_png_bytes(width: int = 1, height: int = 1) -> bytes:
    """Gera bytes PNG mínimos e íntegros (assinatura + IHDR + IDAT + IEND) sem libs externas."""
    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"\x00" + b"\x00\x00\x00" * width
    idat = zlib.compress(raw * height)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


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
    """Mock unitário que segue a assinatura real `AgentS3.predict(instruction, observation)`."""

    def __init__(self, scripted_outputs: list) -> None:
        self._outputs = list(scripted_outputs)
        self.reset_calls = 0
        self.instructions: list[str] = []
        self.observations: list[dict] = []

    def reset(self) -> None:
        self.reset_calls += 1

    def predict(self, instruction: str, observation: dict) -> tuple[dict, list]:
        self.instructions.append(instruction)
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

    def test_translate_upstream_pyautogui_snippets_safely_without_exec(self) -> None:
        c = translate_pyautogui_snippet_to_action("import pyautogui; pyautogui.click(542, 312)")
        self.assertEqual(c.source_format, "pyautogui_ast")
        self.assertEqual(c.action_payload, {"action": "click", "params": {"x": 542, "y": 312}})

        dc = translate_pyautogui_snippet_to_action("import pyautogui; pyautogui.doubleClick(10, 20)")
        self.assertEqual(dc.action_payload, {"action": "double_click", "params": {"x": 10, "y": 20}})

        sc = translate_pyautogui_snippet_to_action("import pyautogui; pyautogui.scroll(-300, x=500, y=500)")
        self.assertEqual(sc.action_payload, {"action": "scroll", "params": {"x": 500, "y": 500, "delta_x": 0, "delta_y": -300}})

        # Garante que 'done' dentro do texto NÃO encerra a tarefa (corrige bug upstream do Agent S3).
        wr = translate_pyautogui_snippet_to_action(
            "import pyautogui; pyautogui.write('all done and wait', interval=0.05)",
            default_field_id="search_box",
        )
        self.assertEqual(wr.kind, "action")
        self.assertEqual(wr.action_payload, {"action": "type_text", "params": {"text": "all done and wait", "field_id": "search_box"}})

        pr = translate_pyautogui_snippet_to_action("import pyautogui; pyautogui.press('enter')")
        self.assertEqual(pr.action_payload, {"action": "press_key", "params": {"key": "enter"}})

        wt = translate_pyautogui_snippet_to_action("import time; time.sleep(2.5)")
        self.assertEqual(wt.action_payload, {"action": "wait", "params": {"seconds": 2.5}})

        self.assertEqual(translate_pyautogui_snippet_to_action("DONE").kind, "done")
        self.assertEqual(translate_pyautogui_snippet_to_action("FAIL").kind, "fail")
        self.assertEqual(translate_pyautogui_snippet_to_action("WAIT").action_payload, {"action": "wait", "params": {"seconds": 1.0}})

    def test_rejects_unsafe_or_removed_pyautogui_snippets(self) -> None:
        bad_snippets = [
            "import os; os.system('id')",
            "import subprocess; subprocess.run(['ls'])",
            "import pyautogui as pg; pg.click(10, 10)",
            "from pyautogui import click; click(10, 10)",
            "from os import system; system('id')",
            "import pyautogui; pyautogui.rightClick(10, 10)",
            "import pyautogui; pyautogui.click(10, 10, button='right')",
            "import pyautogui; pyautogui.click(10, 10, button=123)",
            "import pyautogui; pyautogui.click(10, 10, clicks=True)",
            "import pyautogui; pyautogui.click(10, 10, clicks=2.5)",
            "import pyautogui; pyautogui.click(True, 10)",
            "import pyautogui; pyautogui.click(-1, 10)",
            "import pyautogui; pyautogui.click(1920, 10)",
            "import pyautogui; pyautogui.click(10, 1080)",
            "import pyautogui; pyautogui.click(10, 10, x=10)",
            "import pyautogui; pyautogui.click(10, 10, duration=5)",
            "import pyautogui; pyautogui.click(10, 10).strip()",
            "import pyautogui; a.pyautogui.click(10, 10)",
            "import pyautogui; pyautogui.moveTo(10, 10)",
            "import pyautogui; pyautogui.dragTo(10, 20)",
            "import pyautogui; pyautogui.hotkey('ctrl', 'c')",
            "import pyautogui; pyautogui.press(['ctrl', 'c'])",
            "import pyautogui; pyautogui.scroll(-300.5)",
            "import pyautogui; pyautogui.scroll(True)",
            "import pyautogui; pyautogui.write(b'bytes')",
            "import pyautogui; pyautogui.write('oi', interval=True)",
            "import pyautogui; pyautogui.write('oi', interval=2.0)",
            "import pyautogui; pyautogui.write(f'{1+1}')",
            "import pyautogui; pyautogui.click(x, y)",
            "import pyautogui; pyautogui.click(10, 10); pyautogui.click(20, 20)",
            "import pyautogui\npyautogui.click(10, 10)\npyautogui.press('enter')",
            "import time; time.sleep(True)",
            "import time; time.sleep(-1)",
            "eval('1+1')",
            "(lambda: 1)()",
            "x := 1",
            "async def f():\n    await g()",
            "import pyautogui; pyautogui.write('a' * 10)",
            "DONE; import os",
        ]
        for snippet in bad_snippets:
            with self.subTest(snippet=snippet):
                with self.assertRaises(AgentS3InvalidResponseError):
                    translate_pyautogui_snippet_to_action(snippet)

    def test_rejects_oversized_snippet_and_nested_forbidden_keys(self) -> None:
        huge = "import pyautogui; pyautogui.write('" + ("a" * 3000) + "')"
        with self.assertRaises(AgentS3InvalidResponseError):
            translate_pyautogui_snippet_to_action(huge, max_raw_action_chars=2048)
        with self.assertRaises(AgentS3InvalidResponseError):
            parse_agent_s3_response({}, [huge], max_raw_action_chars=2048)
        with self.assertRaises(AgentS3InvalidResponseError):
            parse_agent_s3_response({}, [{"action": "click", "params": {"x": 1, "y": 1, "command": "id"}}])

    def test_validate_png_screenshot_bytes_strict(self) -> None:
        valid = _make_valid_png_bytes(4, 4)
        self.assertEqual(validate_png_screenshot_bytes(valid, max_bytes=1024), valid)
        for bad in (None, "shot_0.png", b"", b"not-a-png", b"\x89PNG\r\n\x1a\n", valid[:-8]):
            with self.subTest(bad=bad):
                with self.assertRaises(ScreenshotValidationError):
                    validate_png_screenshot_bytes(bad, max_bytes=1024)
        with self.assertRaises(ScreenshotValidationError):
            validate_png_screenshot_bytes(valid, max_bytes=10)

    def test_agent_s3_factory_and_observation_loop_with_png_bytes(self) -> None:
        params = build_agent_s3_engine_params(
            main_model_id="CONFIGURE_MAIN_MODEL_ID",
            main_endpoint_url="CONFIGURE_MAIN_MODEL_HTTPS_ENDPOINT",
            grounding_model_id="UI-TARS-1.5-7B",
            grounding_endpoint_url="CONFIGURE_GROUNDING_HTTPS_ENDPOINT",
        )
        self.assertIn("engine_params", params)
        self.assertIn("engine_params_for_grounding", params)
        self.assertIsNone(params["safety_flags"]["env"])
        self.assertFalse(params["safety_flags"]["enable_local_env"])

        sdk = FakeAgentS3SDK(
            [
                ({"reason": "clicar"}, ["import pyautogui; pyautogui.click(120, 240)"]),
                ({"reason": "concluído"}, ["DONE"]),
            ]
        )
        captured_factory_args: dict = {}

        def fake_factory(ep, *, main_api_key_handle=None, grounding_api_key_handle=None):
            captured_factory_args["ep"] = ep
            captured_factory_args["main_key_repr"] = repr(main_api_key_handle)
            return sdk

        adapter = AgentS3SessionAdapter.from_installed_sdk(
            params,
            main_api_key_handle=SecretHandle("KW_MAIN_MODEL_API_KEY", lambda: "secret-key"),
            default_field_id="search_box",
            factory=fake_factory,
        )
        self.assertNotIn("secret-key", captured_factory_args["main_key_repr"])

        valid_png = _make_valid_png_bytes(2, 2)
        obs = AgentS3Observation(
            step_index=0,
            screenshot_ref="shot_0.png",
            screenshot_bytes=valid_png,
            url="https://example.com/",
            title="Example",
            untrusted_text_sample="texto",
        )
        d1 = adapter.request_next_decision(instruction="testar", observation=obs)
        self.assertEqual(d1.kind, "action")
        self.assertEqual(d1.source_format, "pyautogui_ast")
        self.assertIsInstance(sdk.observations[0]["screenshot"], bytes)
        self.assertEqual(sdk.observations[0]["screenshot"], valid_png)
        res = self.executor.execute(d1.action_payload or {}, self.backend)
        self.assertTrue(res.accepted)
        adapter.record_execution_feedback(step_index=0, action=res.action, accepted=True, detail=res.detail)

        obs2 = AgentS3Observation(
            step_index=1,
            screenshot_ref="shot_1.png",
            screenshot_bytes=valid_png,
            url="https://example.com/",
            title="Example",
            untrusted_text_sample="texto",
            last_execution_feedback=adapter.last_feedback,
        )
        d2 = adapter.request_next_decision(instruction="testar", observation=obs2)
        self.assertEqual(d2.kind, "done")
        self.assertEqual(sdk.reset_calls, 1)
        self.assertIn("[feedback_ultima_acao]", sdk.instructions[1])
        adapter.close()
        with self.assertRaises(AgentS3AdapterError):
            adapter.request_next_decision(instruction="depois", observation=obs2)

    def test_agent_s3_rejects_missing_png_without_falling_back_to_ref(self) -> None:
        params = build_agent_s3_engine_params(
            main_model_id="m",
            main_endpoint_url="CONFIGURE_MAIN_MODEL_HTTPS_ENDPOINT",
            grounding_model_id="UI-TARS-1.5-7B",
            grounding_endpoint_url="CONFIGURE_GROUNDING_HTTPS_ENDPOINT",
        )
        sdk = FakeAgentS3SDK([({}, ["DONE"])])
        adapter = AgentS3SessionAdapter(sdk, engine_params=params)
        obs_no_bytes = AgentS3Observation(
            step_index=0,
            screenshot_ref="shot_0.png",
            screenshot_bytes=None,
            url="https://example.com/",
            title="Example",
            untrusted_text_sample="",
        )
        with self.assertRaises(ScreenshotValidationError):
            adapter.request_next_decision(instruction="nao enviar ref", observation=obs_no_bytes)
        self.assertEqual(len(sdk.observations), 0)

    def test_build_agent_s3_adapter_from_config_wiring_and_fail_closed(self) -> None:
        cfg_raw = json.loads((ROOT / "config" / "worker.config.json").read_text(encoding="utf-8"))
        placeholder_main = ModelEndpointSpec(
            role="main_model",
            model_id="CONFIGURE_MAIN_MODEL_ID",
            endpoint_url="CONFIGURE_MAIN_MODEL_HTTPS_ENDPOINT",
            api_key_secret_name="KW_MAIN_MODEL_API_KEY",
            required=True,
        )
        placeholder_ground = ModelEndpointSpec(
            role="grounding_model",
            model_id="UI-TARS-1.5-7B",
            endpoint_url="CONFIGURE_GROUNDING_HTTPS_ENDPOINT",
            api_key_secret_name="KW_GROUNDING_API_KEY",
            required=True,
            kaggle_gpu_validated=False,
        )
        with self.assertRaises(AgentS3ModelUnavailableError):
            build_agent_s3_adapter_from_config(
                cfg_raw,
                main_spec=placeholder_main,
                grounding_spec=placeholder_ground,
                allow_network_probe=False,
            )

        real_main = ModelEndpointSpec(
            role="main_model",
            model_id="main-model-ref",
            endpoint_url="https://main.example.invalid/v1",
            api_key_secret_name="KW_MAIN_MODEL_API_KEY",
            required=True,
        )
        real_ground = ModelEndpointSpec(
            role="grounding_model",
            model_id="UI-TARS-1.5-7B",
            endpoint_url="https://ground.example.invalid/v1",
            api_key_secret_name="KW_GROUNDING_API_KEY",
            required=True,
            kaggle_gpu_validated=False,
        )
        captured: dict = {}

        def fake_factory(ep, *, main_api_key_handle=None, grounding_api_key_handle=None):
            captured["ep"] = ep
            captured["main_secret_name"] = main_api_key_handle.name if main_api_key_handle else None
            captured["ground_secret_name"] = grounding_api_key_handle.name if grounding_api_key_handle else None
            return FakeAgentS3SDK([({}, ["DONE"])])

        adapter = build_agent_s3_adapter_from_config(
            cfg_raw,
            main_spec=real_main,
            grounding_spec=real_ground,
            main_api_key_handle=SecretHandle("KW_MAIN_MODEL_API_KEY", lambda: "m-key"),
            grounding_api_key_handle=SecretHandle("KW_GROUNDING_API_KEY", lambda: "g-key"),
            allow_network_probe=False,
            factory=fake_factory,
        )
        self.assertIsNotNone(adapter)
        self.assertEqual(captured["ep"]["engine_params"]["base_url"], "https://main.example.invalid/v1")
        self.assertEqual(captured["ep"]["engine_params_for_grounding"]["base_url"], "https://ground.example.invalid/v1")
        self.assertIsNone(captured["ep"]["safety_flags"]["env"])
        self.assertEqual(captured["main_secret_name"], "KW_MAIN_MODEL_API_KEY")
        self.assertEqual(captured["ground_secret_name"], "KW_GROUNDING_API_KEY")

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
        obs = AgentS3Observation(0, "s.png", "https://example.com/", "t", "", screenshot_bytes=_make_valid_png_bytes())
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
