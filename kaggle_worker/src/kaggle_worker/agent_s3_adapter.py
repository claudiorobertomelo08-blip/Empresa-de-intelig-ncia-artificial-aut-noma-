"""Integração concreta e segura com o SDK Agent S3 (`gui-agents==0.3.2`).

Evidências verificadas do código-fonte público de `simular-ai/Agent-S` (v0.3.2):
- Módulos/classes oficiais:
  - `from gui_agents.s3.agents.agent_s import AgentS3`
  - `from gui_agents.s3.agents.grounding import OSWorldACI`
- Restrição de Python em `setup.py`: `python_requires=">=3.9, <3.13"`
  (alinhada à política do projeto: 3.11 preferencial, 3.12 aceito, 3.10 e >=3.13 bloqueados).
- Inicialização de grounding e agente principal:
  - `grounding_agent = OSWorldACI(env=None, platform=platform, engine_params_for_generation=..., engine_params_for_grounding=..., width=1920, height=1080)`
  - `agent = AgentS3(engine_params, grounding_agent, platform=platform, max_trajectory_length=8, enable_reflection=True)`
  - `env=None` garante que nenhum ambiente local de código (`LocalEnv` / `--enable_local_env`) seja habilitado.
- Ciclo de observação/previsão:
  - Entrada: `obs = {"screenshot": <bytes PNG>}`
  - Chamada: `info, actions = agent.predict(instruction=instruction, observation=obs)`
  - Saída upstream: `actions` é uma lista cujo item `actions[0]` pode ser:
    - Sentinela de controle: `"DONE"`, `"FAIL"` ou `"WAIT"`
    - Trecho de código Python emitindo `pyautogui.*` ou `time.sleep(...)`
      (o exemplo upstream chama `exec(action[0])`, o que é PROIBIDO neste projeto!)

Solução segura implementada aqui:
- NUNCA executa `exec()`, `eval()`, `compile()`, shell ou `subprocess` em respostas do modelo.
- Converte strings `pyautogui.*` / `time.sleep(...)` em ações tipadas exclusivamente via
  análise sintática inerte (`ast.parse`), aceitando somente imports `pyautogui`/`time`
  e uma única chamada de função permitida com argumentos literais constantes.
- Também aceita payloads dict/JSON estruturados (sem chaves `code`/`script`/`command`).
- Qualquer resposta não interpretável com segurança é rejeitada (`AgentS3InvalidResponseError`).
"""

from __future__ import annotations

import ast
import importlib
import importlib.metadata
import json
import math
import struct
from dataclasses import dataclass, field
from typing import Any, Callable, Literal, Protocol

from .model_endpoints import ModelEndpointSpec, probe_model_endpoint
from .secrets_loader import SecretHandle, SecretUnavailableError, build_secret_handle

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
DEFAULT_MAX_SCREENSHOT_BYTES = 2_097_152
DEFAULT_MAX_RAW_ACTION_CHARS = 2048
DEFAULT_MAX_X = 1919
DEFAULT_MAX_Y = 1079
DEFAULT_MAX_SCROLL_DELTA = 1200


class AgentS3AdapterError(RuntimeError):
    """Erro ao validar, inicializar ou consultar o adaptador Agent S3."""


class AgentS3ModelUnavailableError(AgentS3AdapterError):
    """Modelo principal ou grounding indisponível durante o ciclo de previsão."""


class AgentS3InvalidResponseError(AgentS3AdapterError):
    """Resposta do Agent S3 não é interpretável com segurança ou viola o contrato."""


class ScreenshotValidationError(AgentS3AdapterError):
    """Screenshot ausente, inválido, fora do formato PNG ou acima do limite de bytes."""


def validate_png_screenshot_bytes(
    data: Any,
    *,
    max_bytes: int = DEFAULT_MAX_SCREENSHOT_BYTES,
) -> bytes:
    """Valida que a captura entregue ao Agent S3 é um PNG real em `bytes` dentro do limite."""
    if max_bytes <= 0:
        raise ValueError("max_bytes deve ser > 0.")
    if data is None:
        raise ScreenshotValidationError(
            "screenshot_capture_invalid: captura PNG ausente (None). Referência textual não é aceita."
        )
    if not isinstance(data, bytes):
        raise ScreenshotValidationError(
            f"screenshot_capture_invalid: esperado bytes PNG, recebido {type(data).__name__}."
        )
    if not data:
        raise ScreenshotValidationError("screenshot_capture_invalid: captura PNG vazia (0 bytes).")
    if len(data) > max_bytes:
        raise ScreenshotValidationError(
            f"screenshot_capture_invalid: captura PNG excede limite ({len(data)} > {max_bytes} bytes)."
        )
    if len(data) < 33 or not data.startswith(PNG_MAGIC):
        raise ScreenshotValidationError(
            "screenshot_capture_invalid: assinatura mágica PNG ausente ou arquivo truncado."
        )
    ihdr_len = struct.unpack(">I", data[8:12])[0]
    ihdr_type = data[12:16]
    if ihdr_len != 13 or ihdr_type != b"IHDR":
        raise ScreenshotValidationError(
            "screenshot_capture_invalid: cabeçalho IHDR PNG inválido."
        )
    width, height = struct.unpack(">II", data[16:24])
    if width <= 0 or height <= 0:
        raise ScreenshotValidationError(
            f"screenshot_capture_invalid: dimensões PNG inválidas ({width}x{height})."
        )
    if data[-8:-4] != b"IEND":
        raise ScreenshotValidationError(
            "screenshot_capture_invalid: chunk final IEND ausente (PNG incompleto ou corrompido)."
        )
    return data


DecisionKind = Literal["action", "done", "fail"]

_ALLOWED_IMPORTS = frozenset({"pyautogui", "time"})
_ALLOWED_PYAUTOGUI_CALLS = frozenset(
    {"click", "doubleClick", "scroll", "write", "typewrite", "press"}
)
_FORBIDDEN_DICT_KEYS = frozenset({"code", "script", "command"})


@dataclass(frozen=True)
class AgentS3Observation:
    """Observação sanitizada entregue a cada passo do ciclo do Agent S3."""

    step_index: int
    screenshot_ref: str
    url: str
    title: str
    untrusted_text_sample: str
    screenshot_bytes: bytes | None = None
    last_execution_feedback: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AgentS3Decision:
    """Decisão tipada resultante da resposta real ou estruturada do Agent S3."""

    kind: DecisionKind
    action_payload: dict[str, Any] | None
    reason: str
    source_format: str = "structured_dict"
    raw_info: dict[str, Any] = field(default_factory=dict)


class AgentS3PredictClient(Protocol):
    """Interface pública real do `AgentS3` (`reset()` e `predict(instruction, observation)`)."""

    def reset(self) -> None: ...

    def predict(
        self,
        instruction: str,
        observation: dict[str, Any],
    ) -> tuple[dict[str, Any], list[Any]]: ...


@dataclass(frozen=True)
class AgentS3ImportCheck:
    """Resultado verificável da checagem de importação do Agent S3."""

    package_installed: bool
    installed_version: str | None
    expected_version: str
    version_matches: bool
    imported_modules: dict[str, bool]
    classes_found: dict[str, bool]
    enable_local_env: bool
    execute_model_code: bool
    sdk_signature_verified: bool
    notes: list[str]

    @property
    def ok(self) -> bool:
        return (
            self.package_installed
            and self.version_matches
            and not self.enable_local_env
            and not self.execute_model_code
            and self.classes_found.get("AgentS3", False)
            and self.classes_found.get("OSWorldACI", False)
        )


def check_agent_s3_imports(
    expected_version: str = "0.3.2",
    enable_local_env: bool = False,
    execute_model_code: bool = False,
) -> AgentS3ImportCheck:
    """Verifica versão instalada, módulos e classes `AgentS3` e `OSWorldACI` sem executar ações."""
    if enable_local_env:
        raise AgentS3AdapterError(
            "Política de segurança violada: enable_local_env deve permanecer False."
        )
    if execute_model_code:
        raise AgentS3AdapterError(
            "Política de segurança violada: execute_model_code deve permanecer False."
        )

    notes: list[str] = []
    installed_version: str | None = None
    package_installed = False

    try:
        installed_version = importlib.metadata.version("gui-agents")
        package_installed = True
    except importlib.metadata.PackageNotFoundError:
        notes.append("Pacote 'gui-agents' não encontrado neste ambiente.")

    version_matches = installed_version == expected_version
    if package_installed and not version_matches:
        notes.append(
            f"Versão instalada ({installed_version}) difere da versão fixada ({expected_version})."
        )

    candidate_modules = (
        "gui_agents",
        "gui_agents.s3",
        "gui_agents.s3.agents.agent_s",
        "gui_agents.s3.agents.grounding",
    )
    imported: dict[str, bool] = {}
    loaded_mods: dict[str, Any] = {}
    for mod_name in candidate_modules:
        try:
            loaded_mods[mod_name] = importlib.import_module(mod_name)
            imported[mod_name] = True
        except Exception as exc:
            imported[mod_name] = False
            notes.append(f"Módulo '{mod_name}' indisponível: {type(exc).__name__}.")

    agent_mod = loaded_mods.get("gui_agents.s3.agents.agent_s")
    ground_mod = loaded_mods.get("gui_agents.s3.agents.grounding")
    classes_found = {
        "AgentS3": bool(agent_mod is not None and hasattr(agent_mod, "AgentS3")),
        "OSWorldACI": bool(ground_mod is not None and hasattr(ground_mod, "OSWorldACI")),
    }

    sdk_signature_verified = False
    if classes_found["AgentS3"] and classes_found["OSWorldACI"]:
        agent_cls = getattr(agent_mod, "AgentS3")
        has_predict = callable(getattr(agent_cls, "predict", None))
        has_reset = callable(getattr(agent_cls, "reset", None))
        sdk_signature_verified = has_predict and has_reset
        if not sdk_signature_verified:
            notes.append("AgentS3 encontrado, porém métodos predict/reset não estão presentes.")
    else:
        notes.append(
            "Classes AgentS3/OSWorldACI não carregadas localmente; "
            "validação em runtime depende da instalação de gui-agents==0.3.2 no Kaggle."
        )

    return AgentS3ImportCheck(
        package_installed=package_installed,
        installed_version=installed_version,
        expected_version=expected_version,
        version_matches=version_matches,
        imported_modules=imported,
        classes_found=classes_found,
        enable_local_env=False,
        execute_model_code=False,
        sdk_signature_verified=sdk_signature_verified,
        notes=notes,
    )


def build_agent_s3_engine_params(
    *,
    main_engine_type: str = "openai",
    main_model_id: str,
    main_endpoint_url: str,
    grounding_engine_type: str = "huggingface",
    grounding_model_id: str,
    grounding_endpoint_url: str,
    display_width: int = 1920,
    display_height: int = 1080,
    platform: str = "linux",
    max_trajectory_length: int = 8,
    enable_reflection: bool = True,
) -> dict[str, Any]:
    """Constrói parâmetros separados (sem segredos) no formato real de `AgentS3` e `OSWorldACI`."""
    return {
        "engine_params": {
            "engine_type": main_engine_type,
            "model": main_model_id,
            "base_url": main_endpoint_url,
        },
        "engine_params_for_grounding": {
            "engine_type": grounding_engine_type,
            "model": grounding_model_id,
            "base_url": grounding_endpoint_url,
            "grounding_width": int(display_width),
            "grounding_height": int(display_height),
        },
        "runtime_options": {
            "platform": platform,
            "width": int(display_width),
            "height": int(display_height),
            "max_trajectory_length": int(max_trajectory_length),
            "enable_reflection": bool(enable_reflection),
        },
        "safety_flags": {
            "env": None,
            "enable_local_env": False,
            "execute_model_code": False,
        },
    }


def _literal_value(node: ast.AST) -> Any:
    """Extrai somente literais constantes seguros (int, float finito, str, bool, None)."""
    if isinstance(node, ast.Constant):
        value = node.value
        if value is None or isinstance(value, (bool, str, int)):
            return value
        if isinstance(value, float):
            if not math.isfinite(value):
                raise AgentS3InvalidResponseError(
                    "Número não finito (NaN/Inf) rejeitado na ação do Agent S3."
                )
            return value
        raise AgentS3InvalidResponseError(
            f"Tipo de literal não permitido na ação do Agent S3: {type(value).__name__}."
        )
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant):
        operand_val = node.operand.value
        if isinstance(operand_val, (int, float)) and not isinstance(operand_val, bool):
            result = -operand_val
            if isinstance(result, float) and not math.isfinite(result):
                raise AgentS3InvalidResponseError("Número não finito rejeitado.")
            return result
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.UAdd) and isinstance(node.operand, ast.Constant):
        operand_val = node.operand.value
        if isinstance(operand_val, (int, float)) and not isinstance(operand_val, bool):
            result = +operand_val
            if isinstance(result, float) and not math.isfinite(result):
                raise AgentS3InvalidResponseError("Número não finito rejeitado.")
            return result
    raise AgentS3InvalidResponseError(
        "Argumento não literal detectado na ação do Agent S3; rejeitado por segurança."
    )


def _require_non_bool_int(value: Any, *, field_name: str) -> int:
    if isinstance(value, bool):
        raise AgentS3InvalidResponseError(f"Campo '{field_name}' não pode ser booleano.")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    raise AgentS3InvalidResponseError(f"Campo '{field_name}' deve ser inteiro exato, recebido {value!r}.")


def _require_non_bool_number(value: Any, *, field_name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AgentS3InvalidResponseError(f"Campo '{field_name}' deve ser numérico, recebido {value!r}.")
    num = float(value)
    if not math.isfinite(num):
        raise AgentS3InvalidResponseError(f"Campo '{field_name}' deve ser número finito.")
    return num


def _validate_bounds(x: int, y: int, *, max_x: int, max_y: int) -> tuple[int, int]:
    if not (0 <= x <= max_x and 0 <= y <= max_y):
        raise AgentS3InvalidResponseError(
            f"Coordenadas fora dos limites permitidos (0..{max_x}, 0..{max_y}): ({x}, {y})."
        )
    return x, y


def _reject_unexpected_kwargs(kwargs: dict[str, Any], allowed: frozenset[str], func_label: str) -> None:
    extra = set(kwargs.keys()) - allowed
    if extra:
        raise AgentS3InvalidResponseError(
            f"Argumento(s) nomeado(s) não permitido(s) em '{func_label}': {sorted(extra)}."
        )


def _translate_call_to_action_dict(
    call_node: ast.Call,
    *,
    default_field_id: str | None = None,
    max_x: int = DEFAULT_MAX_X,
    max_y: int = DEFAULT_MAX_Y,
    max_scroll_delta: int = DEFAULT_MAX_SCROLL_DELTA,
) -> dict[str, Any]:
    """Traduz uma única chamada AST allowlisted (`pyautogui.*` ou `time.sleep`) para ação tipada."""
    if not isinstance(call_node.func, ast.Attribute) or not isinstance(call_node.func.value, ast.Name):
        raise AgentS3InvalidResponseError("Apenas chamadas 'pyautogui.<acao>' ou 'time.sleep' são aceitas.")

    module_name = call_node.func.value.id
    func_name = call_node.func.attr

    args = [_literal_value(a) for a in call_node.args]
    kwargs: dict[str, Any] = {}
    for kw in call_node.keywords:
        if kw.arg is None:
            raise AgentS3InvalidResponseError("Desempacotamento **kwargs proibido na ação.")
        if kw.arg in kwargs:
            raise AgentS3InvalidResponseError(f"Argumento nomeado duplicado: '{kw.arg}'.")
        kwargs[kw.arg] = _literal_value(kw.value)

    if module_name == "time":
        if func_name != "sleep":
            raise AgentS3InvalidResponseError(f"Chamada 'time.{func_name}' não permitida.")
        _reject_unexpected_kwargs(kwargs, frozenset({"secs"}), "time.sleep")
        if len(args) == 1 and not kwargs:
            secs = _require_non_bool_number(args[0], field_name="secs")
        elif not args and "secs" in kwargs:
            secs = _require_non_bool_number(kwargs["secs"], field_name="secs")
        else:
            raise AgentS3InvalidResponseError("Assinatura inválida para time.sleep.")
        if secs < 0:
            raise AgentS3InvalidResponseError("time.sleep exige duração >= 0.")
        return {"action": "wait", "params": {"seconds": secs}}

    if module_name != "pyautogui":
        raise AgentS3InvalidResponseError(f"Módulo '{module_name}' não permitido.")

    if func_name not in _ALLOWED_PYAUTOGUI_CALLS:
        raise AgentS3InvalidResponseError(
            f"Função 'pyautogui.{func_name}' não permitida pela allowlist do protótipo."
        )

    if func_name == "click":
        if len(args) > 2:
            raise AgentS3InvalidResponseError("pyautogui.click aceita no máximo 2 argumentos posicionais (x, y).")
        _reject_unexpected_kwargs(kwargs, frozenset({"x", "y", "button", "clicks"}), "pyautogui.click")
        if (len(args) >= 1 and "x" in kwargs) or (len(args) >= 2 and "y" in kwargs):
            raise AgentS3InvalidResponseError("Coordenada x/y duplicada em pyautogui.click.")
        raw_button = kwargs.get("button", "left")
        if not isinstance(raw_button, str):
            raise AgentS3InvalidResponseError(f"Botão de mouse inválido: {raw_button!r}.")
        button = raw_button.lower()
        if button != "left":
            raise AgentS3InvalidResponseError(f"Botão de mouse não autorizado: {button!r}.")
        raw_clicks = kwargs.get("clicks", 1)
        if isinstance(raw_clicks, bool) or not isinstance(raw_clicks, int):
            raise AgentS3InvalidResponseError(f"Quantidade de cliques inválida: {raw_clicks!r}.")
        if raw_clicks not in (1, 2):
            raise AgentS3InvalidResponseError(f"Quantidade de cliques não autorizada: {raw_clicks}.")
        raw_x = args[0] if len(args) >= 1 else kwargs.get("x")
        raw_y = args[1] if len(args) >= 2 else kwargs.get("y")
        if raw_x is None or raw_y is None:
            raise AgentS3InvalidResponseError("pyautogui.click exige coordenadas x e y explícitas.")
        x, y = _validate_bounds(
            _require_non_bool_int(raw_x, field_name="x"),
            _require_non_bool_int(raw_y, field_name="y"),
            max_x=max_x,
            max_y=max_y,
        )
        action_name = "double_click" if raw_clicks == 2 else "click"
        return {"action": action_name, "params": {"x": x, "y": y}}

    if func_name == "doubleClick":
        if len(args) > 2:
            raise AgentS3InvalidResponseError("pyautogui.doubleClick aceita no máximo 2 argumentos posicionais (x, y).")
        _reject_unexpected_kwargs(kwargs, frozenset({"x", "y", "button"}), "pyautogui.doubleClick")
        if (len(args) >= 1 and "x" in kwargs) or (len(args) >= 2 and "y" in kwargs):
            raise AgentS3InvalidResponseError("Coordenada x/y duplicada em pyautogui.doubleClick.")
        raw_button = kwargs.get("button", "left")
        if not isinstance(raw_button, str):
            raise AgentS3InvalidResponseError(f"Botão de mouse inválido em doubleClick: {raw_button!r}.")
        button = raw_button.lower()
        if button != "left":
            raise AgentS3InvalidResponseError(f"Botão de mouse não autorizado em doubleClick: {button!r}.")
        raw_x = args[0] if len(args) >= 1 else kwargs.get("x")
        raw_y = args[1] if len(args) >= 2 else kwargs.get("y")
        if raw_x is None or raw_y is None:
            raise AgentS3InvalidResponseError("pyautogui.doubleClick exige coordenadas x e y explícitas.")
        x, y = _validate_bounds(
            _require_non_bool_int(raw_x, field_name="x"),
            _require_non_bool_int(raw_y, field_name="y"),
            max_x=max_x,
            max_y=max_y,
        )
        return {"action": "double_click", "params": {"x": x, "y": y}}

    if func_name == "scroll":
        if len(args) > 3:
            raise AgentS3InvalidResponseError("pyautogui.scroll aceita no máximo 3 argumentos posicionais.")
        _reject_unexpected_kwargs(kwargs, frozenset({"clicks", "x", "y"}), "pyautogui.scroll")
        if (len(args) >= 1 and "clicks" in kwargs) or (len(args) >= 2 and "x" in kwargs) or (len(args) >= 3 and "y" in kwargs):
            raise AgentS3InvalidResponseError("Argumento duplicado em pyautogui.scroll.")
        raw_clicks = args[0] if len(args) >= 1 else kwargs.get("clicks")
        delta_y = _require_non_bool_int(raw_clicks, field_name="clicks")
        if abs(delta_y) > max_scroll_delta:
            raise AgentS3InvalidResponseError(
                f"Scroll excede limite permitido ({abs(delta_y)} > {max_scroll_delta})."
            )
        raw_x = args[1] if len(args) >= 2 else kwargs.get("x", min(960, max_x))
        raw_y = args[2] if len(args) >= 3 else kwargs.get("y", min(540, max_y))
        x, y = _validate_bounds(
            _require_non_bool_int(raw_x, field_name="x"),
            _require_non_bool_int(raw_y, field_name="y"),
            max_x=max_x,
            max_y=max_y,
        )
        return {
            "action": "scroll",
            "params": {"x": x, "y": y, "delta_x": 0, "delta_y": delta_y},
        }

    if func_name in ("write", "typewrite"):
        if len(args) > 1:
            raise AgentS3InvalidResponseError(f"pyautogui.{func_name} aceita no máximo 1 argumento posicional.")
        _reject_unexpected_kwargs(kwargs, frozenset({"message", "interval"}), f"pyautogui.{func_name}")
        if len(args) >= 1 and "message" in kwargs:
            raise AgentS3InvalidResponseError(f"Argumento 'message' duplicado em pyautogui.{func_name}.")
        if "interval" in kwargs:
            interval = _require_non_bool_number(kwargs["interval"], field_name="interval")
            if interval < 0 or interval > 1.0:
                raise AgentS3InvalidResponseError("interval fora da faixa segura (0..1.0s).")
        text = args[0] if len(args) >= 1 else kwargs.get("message")
        if not isinstance(text, str):
            raise AgentS3InvalidResponseError(f"pyautogui.{func_name} exige string literal.")
        if not text or "\x00" in text:
            raise AgentS3InvalidResponseError(f"Texto vazio ou com byte nulo em pyautogui.{func_name}.")
        params: dict[str, Any] = {"text": text}
        if default_field_id:
            params["field_id"] = default_field_id
        return {"action": "type_text", "params": params}

    if func_name == "press":
        if len(args) > 1:
            raise AgentS3InvalidResponseError("pyautogui.press aceita no máximo 1 argumento posicional.")
        _reject_unexpected_kwargs(kwargs, frozenset({"keys"}), "pyautogui.press")
        if len(args) >= 1 and "keys" in kwargs:
            raise AgentS3InvalidResponseError("Argumento 'keys' duplicado em pyautogui.press.")
        key = args[0] if len(args) >= 1 else kwargs.get("keys")
        if not isinstance(key, str) or not key.strip():
            raise AgentS3InvalidResponseError("pyautogui.press exige uma única tecla literal string não vazia.")
        return {"action": "press_key", "params": {"key": key.strip().lower()}}

    raise AgentS3InvalidResponseError(f"Chamada 'pyautogui.{func_name}' sem tradutor.")


def translate_pyautogui_snippet_to_action(
    snippet: str,
    *,
    default_field_id: str | None = None,
    max_raw_action_chars: int = DEFAULT_MAX_RAW_ACTION_CHARS,
    max_x: int = DEFAULT_MAX_X,
    max_y: int = DEFAULT_MAX_Y,
    max_scroll_delta: int = DEFAULT_MAX_SCROLL_DELTA,
) -> AgentS3Decision:
    """Converte snippet emitido pelo Agent S3/OSWorldACI via `ast.parse` inerte (ZERO exec/eval)."""
    if not isinstance(snippet, str):
        raise AgentS3InvalidResponseError("Snippet do Agent S3 deve ser string.")
    if len(snippet) > max_raw_action_chars:
        raise AgentS3InvalidResponseError(
            f"Snippet do Agent S3 excede limite máximo ({len(snippet)} > {max_raw_action_chars} chars)."
        )
    raw = snippet.strip()
    if not raw:
        raise AgentS3InvalidResponseError("Snippet vazio retornado pelo Agent S3.")

    # Sentinelas oficiais de controle (match exato, evita bug de substring em texto digitado).
    upper = raw.upper()
    if upper == "DONE":
        return AgentS3Decision(
            kind="done",
            action_payload=None,
            reason="Agent S3 retornou sentinela DONE.",
            source_format="sentinel",
        )
    if upper == "FAIL":
        return AgentS3Decision(
            kind="fail",
            action_payload=None,
            reason="Agent S3 retornou sentinela FAIL.",
            source_format="sentinel",
        )
    if upper == "WAIT":
        return AgentS3Decision(
            kind="action",
            action_payload={"action": "wait", "params": {"seconds": 1.0}},
            reason="Agent S3 retornou sentinela WAIT.",
            source_format="sentinel",
        )

    try:
        tree = ast.parse(raw, mode="exec")
    except SyntaxError as exc:
        raise AgentS3InvalidResponseError(
            f"Snippet do Agent S3 não é Python sintaticamente válido: {exc.msg}"
        ) from exc

    action_calls: list[ast.Call] = []
    for stmt in tree.body:
        if isinstance(stmt, ast.Import):
            for alias in stmt.names:
                if alias.name not in _ALLOWED_IMPORTS or alias.asname is not None:
                    raise AgentS3InvalidResponseError(
                        f"Import proibido no snippet do Agent S3: '{alias.name}'."
                    )
            continue
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            action_calls.append(stmt.value)
            continue
        raise AgentS3InvalidResponseError(
            f"Construção Python proibida no snippet do Agent S3: {type(stmt).__name__}."
        )

    if len(action_calls) != 1:
        raise AgentS3InvalidResponseError(
            f"Esperada exatamente 1 chamada de ação segura por passo; encontradas {len(action_calls)}."
        )

    action_dict = _translate_call_to_action_dict(
        action_calls[0],
        default_field_id=default_field_id,
        max_x=max_x,
        max_y=max_y,
        max_scroll_delta=max_scroll_delta,
    )
    return AgentS3Decision(
        kind="action",
        action_payload=action_dict,
        reason="Traduzido via AST segura (sem exec/eval).",
        source_format="pyautogui_ast",
    )


def _reject_forbidden_keys_recursive(obj: Any) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).strip().lower() in _FORBIDDEN_DICT_KEYS:
                raise AgentS3InvalidResponseError(
                    f"Resposta do Agent S3 contém campo proibido '{k}'."
                )
            _reject_forbidden_keys_recursive(v)
    elif isinstance(obj, list):
        for item in obj:
            _reject_forbidden_keys_recursive(item)


def parse_agent_s3_response(
    info: Any,
    raw_actions: Any,
    *,
    default_field_id: str | None = None,
    max_raw_action_chars: int = DEFAULT_MAX_RAW_ACTION_CHARS,
    max_x: int = DEFAULT_MAX_X,
    max_y: int = DEFAULT_MAX_Y,
    max_scroll_delta: int = DEFAULT_MAX_SCROLL_DELTA,
) -> AgentS3Decision:
    """Interpreta resposta `(info, actions)` do Agent S3 com segurança estrita."""
    safe_info = dict(info) if isinstance(info, dict) else {}
    if not isinstance(raw_actions, list) or not raw_actions:
        raise AgentS3InvalidResponseError("Agent S3 retornou lista de ações vazia ou inválida.")

    if len(raw_actions) > 1:
        raise AgentS3InvalidResponseError(
            "Mais de uma ação retornada no mesmo passo; modo seguro exige 1 ação por vez."
        )

    candidate = raw_actions[0]

    if isinstance(candidate, str):
        if len(candidate) > max_raw_action_chars:
            raise AgentS3InvalidResponseError(
                f"Resposta textual do Agent S3 excede limite ({len(candidate)} > {max_raw_action_chars} chars)."
            )
        token = candidate.strip()
        if token.startswith("{"):
            try:
                parsed = json.loads(token)
            except json.JSONDecodeError as exc:
                raise AgentS3InvalidResponseError("String JSON inválida retornada pelo Agent S3.") from exc
            if not isinstance(parsed, dict):
                raise AgentS3InvalidResponseError("JSON do Agent S3 deve ser um objeto estruturado.")
            candidate = parsed
        else:
            decision = translate_pyautogui_snippet_to_action(
                token,
                default_field_id=default_field_id,
                max_raw_action_chars=max_raw_action_chars,
                max_x=max_x,
                max_y=max_y,
                max_scroll_delta=max_scroll_delta,
            )
            return AgentS3Decision(
                kind=decision.kind,
                action_payload=decision.action_payload,
                reason=str(safe_info.get("reason") or decision.reason),
                source_format=decision.source_format,
                raw_info=safe_info,
            )

    if not isinstance(candidate, dict):
        raise AgentS3InvalidResponseError("Ação do Agent S3 deve ser string segura ou dict estruturado.")

    control = str(candidate.get("control", "")).strip().upper()
    if control == "DONE":
        return AgentS3Decision(
            kind="done",
            action_payload=None,
            reason=str(candidate.get("reason", "DONE")),
            source_format="structured_dict",
            raw_info=safe_info,
        )
    if control == "FAIL":
        return AgentS3Decision(
            kind="fail",
            action_payload=None,
            reason=str(candidate.get("reason", "FAIL")),
            source_format="structured_dict",
            raw_info=safe_info,
        )

    _reject_forbidden_keys_recursive(candidate)

    return AgentS3Decision(
        kind="action",
        action_payload=candidate,
        reason=str(safe_info.get("reason", "")),
        source_format="structured_dict",
        raw_info=safe_info,
    )


def create_agent_s3_sdk_client(
    engine_params: dict[str, Any],
    *,
    main_api_key_handle: SecretHandle | None = None,
    grounding_api_key_handle: SecretHandle | None = None,
) -> AgentS3PredictClient:
    """Instancia `OSWorldACI` (com `env=None`) e `AgentS3` a partir do pacote `gui-agents==0.3.2`.

    Requer `gui-agents==0.3.2` efetivamente instalado no ambiente Linux/Kaggle.
    Chaves são resolvidas em memória sob demanda e nunca registradas em logs.
    """
    safety = engine_params.get("safety_flags", {})
    if safety.get("enable_local_env") is not False or safety.get("env") is not None:
        raise AgentS3AdapterError("Violação de segurança: env deve ser None e enable_local_env=False.")
    if safety.get("execute_model_code") is not False:
        raise AgentS3AdapterError("Violação de segurança: execute_model_code deve ser False.")

    try:
        from gui_agents.s3.agents.agent_s import AgentS3  # type: ignore[import-not-found]
        from gui_agents.s3.agents.grounding import OSWorldACI  # type: ignore[import-not-found]
    except ImportError as exc:
        raise AgentS3ModelUnavailableError(
            "dependency_unavailable: SDK 'gui-agents==0.3.2' não instalado neste ambiente."
        ) from exc

    main_ep = dict(engine_params["engine_params"])
    ground_ep = dict(engine_params["engine_params_for_grounding"])
    opts = dict(engine_params.get("runtime_options", {}))

    try:
        if main_api_key_handle is not None:
            main_ep["api_key"] = main_api_key_handle.resolve()
        if grounding_api_key_handle is not None:
            ground_ep["api_key"] = grounding_api_key_handle.resolve()
    except SecretUnavailableError as exc:
        raise AgentS3ModelUnavailableError(
            f"dependency_unavailable: credencial obrigatória ausente ({exc})."
        ) from exc

    platform_name = str(opts.get("platform", "linux"))
    width = int(opts.get("width", 1920))
    height = int(opts.get("height", 1080))
    max_traj = int(opts.get("max_trajectory_length", 8))
    enable_reflection = bool(opts.get("enable_reflection", True))

    grounding_agent = OSWorldACI(
        env=None,
        platform=platform_name,
        engine_params_for_generation=main_ep,
        engine_params_for_grounding=ground_ep,
        width=width,
        height=height,
    )
    return AgentS3(
        main_ep,
        grounding_agent,
        platform=platform_name,
        max_trajectory_length=max_traj,
        enable_reflection=enable_reflection,
    )


class AgentS3SessionAdapter:
    """Ponte episódica que conecta observação visual (bytes PNG) -> Agent S3 -> tradução segura -> feedback.

    Cada sessão Kaggle / retomada instancia um NOVO objeto `AgentS3SessionAdapter`,
    sem presumir que uma sessão anterior do SDK continua viva.
    """

    def __init__(
        self,
        sdk_client: AgentS3PredictClient,
        *,
        engine_params: dict[str, Any],
        enable_local_env: bool = False,
        execute_model_code: bool = False,
        default_field_id: str | None = None,
        max_screenshot_bytes: int = DEFAULT_MAX_SCREENSHOT_BYTES,
        max_raw_action_chars: int = DEFAULT_MAX_RAW_ACTION_CHARS,
        max_x: int = DEFAULT_MAX_X,
        max_y: int = DEFAULT_MAX_Y,
    ) -> None:
        if enable_local_env or engine_params.get("safety_flags", {}).get("enable_local_env") is not False:
            raise AgentS3AdapterError("enable_local_env deve permanecer False.")
        if execute_model_code or engine_params.get("safety_flags", {}).get("execute_model_code") is not False:
            raise AgentS3AdapterError("execute_model_code deve permanecer False.")
        self._client = sdk_client
        self.engine_params = dict(engine_params)
        self.default_field_id = default_field_id
        self.max_screenshot_bytes = int(max_screenshot_bytes)
        self.max_raw_action_chars = int(max_raw_action_chars)
        self.max_x = int(max_x)
        self.max_y = int(max_y)
        self.last_feedback: dict[str, Any] = {}
        self.initialized = False
        self.closed = False

    @classmethod
    def from_installed_sdk(
        cls,
        engine_params: dict[str, Any],
        *,
        main_api_key_handle: SecretHandle | None = None,
        grounding_api_key_handle: SecretHandle | None = None,
        default_field_id: str | None = None,
        max_screenshot_bytes: int = DEFAULT_MAX_SCREENSHOT_BYTES,
        max_raw_action_chars: int = DEFAULT_MAX_RAW_ACTION_CHARS,
        max_x: int = DEFAULT_MAX_X,
        max_y: int = DEFAULT_MAX_Y,
        factory: Callable[..., AgentS3PredictClient] = create_agent_s3_sdk_client,
    ) -> AgentS3SessionAdapter:
        """Constrói o adaptador conectado à interface real `AgentS3` + `OSWorldACI`."""
        sdk_client = factory(
            engine_params,
            main_api_key_handle=main_api_key_handle,
            grounding_api_key_handle=grounding_api_key_handle,
        )
        return cls(
            sdk_client,
            engine_params=engine_params,
            enable_local_env=False,
            execute_model_code=False,
            default_field_id=default_field_id,
            max_screenshot_bytes=max_screenshot_bytes,
            max_raw_action_chars=max_raw_action_chars,
            max_x=max_x,
            max_y=max_y,
        )

    def initialize(self) -> None:
        """Reinicializa o cliente SDK para uma execução limpa."""
        self._client.reset()
        self.last_feedback = {}
        self.initialized = True
        self.closed = False

    def close(self) -> None:
        """Encerra logicamente o ciclo episódico sem manter estado ativo entre tarefas."""
        self.initialized = False
        self.closed = True

    def _build_instruction_with_feedback(self, instruction: str, observation: AgentS3Observation) -> str:
        """Anexa feedback estruturado da última ação ao contexto de instrução (sem segredos)."""
        feedback = observation.last_execution_feedback or self.last_feedback
        if not feedback:
            return instruction
        fb_line = (
            f"\n[feedback_ultima_acao] step={feedback.get('step_index')} "
            f"action={feedback.get('action')} accepted={feedback.get('accepted')} "
            f"detail={feedback.get('detail')}"
        )
        if feedback.get("error"):
            fb_line += f" error={feedback.get('error')}"
        return instruction + fb_line

    def request_next_decision(
        self,
        *,
        instruction: str,
        observation: AgentS3Observation,
    ) -> AgentS3Decision:
        """Valida bytes PNG obrigatórios, envia ao Agent S3 e traduz a resposta sem exec/eval."""
        if self.closed:
            raise AgentS3AdapterError("Adaptador já foi encerrado; crie nova sessão para retomar.")
        if not self.initialized:
            self.initialize()

        # NUNCA substitui bytes PNG por screenshot_ref textual.
        valid_png_bytes = validate_png_screenshot_bytes(
            observation.screenshot_bytes,
            max_bytes=self.max_screenshot_bytes,
        )
        obs_dict: dict[str, Any] = {
            "screenshot": valid_png_bytes,
        }
        effective_instruction = self._build_instruction_with_feedback(instruction, observation)

        try:
            info, raw_actions = self._client.predict(
                instruction=effective_instruction,
                observation=obs_dict,
            )
        except TimeoutError as exc:
            raise AgentS3ModelUnavailableError(f"Timeout ao consultar Agent S3: {exc}") from exc
        except ConnectionError as exc:
            raise AgentS3ModelUnavailableError(f"Modelo indisponível no Agent S3: {exc}") from exc
        except AgentS3AdapterError:
            raise
        except Exception as exc:
            raise AgentS3AdapterError(
                f"Falha no ciclo predict do Agent S3: {type(exc).__name__}: {exc}"
            ) from exc

        return parse_agent_s3_response(
            info,
            raw_actions,
            default_field_id=self.default_field_id,
            max_raw_action_chars=self.max_raw_action_chars,
            max_x=self.max_x,
            max_y=self.max_y,
        )

    def record_execution_feedback(
        self,
        *,
        step_index: int,
        action: str | None,
        accepted: bool,
        detail: str,
        error: str | None = None,
    ) -> None:
        """Devolve resultado da execução ao próximo ciclo de observação."""
        self.last_feedback = {
            "step_index": step_index,
            "action": action,
            "accepted": accepted,
            "detail": detail[:400],
            "error": error[:400] if error else None,
        }


def build_agent_s3_adapter_from_config(
    worker_config_raw: dict[str, Any],
    *,
    main_spec: ModelEndpointSpec,
    grounding_spec: ModelEndpointSpec,
    main_api_key_handle: SecretHandle | None = None,
    grounding_api_key_handle: SecretHandle | None = None,
    require_api_keys: bool = True,
    allow_network_probe: bool = False,
    allow_env_secret_fallback: bool = False,
    default_field_id: str | None = None,
    factory: Callable[..., AgentS3PredictClient] = create_agent_s3_sdk_client,
) -> AgentS3SessionAdapter:
    """Liga `model_endpoints` + `secrets_loader` + `build_agent_s3_engine_params` + `from_installed_sdk`.

    Falha fechada com `AgentS3ModelUnavailableError` (`dependency_unavailable`) quando
    endpoints obrigatórios permanecem em placeholder, não usam HTTPS ou estão inacessíveis.
    """
    agent_cfg = worker_config_raw.get("agent_s3", {})
    if agent_cfg.get("enable_local_env") is not False:
        raise AgentS3AdapterError("Violação de segurança: agent_s3.enable_local_env deve ser False.")
    if agent_cfg.get("execute_model_code") is not False:
        raise AgentS3AdapterError("Violação de segurança: agent_s3.execute_model_code deve ser False.")

    for spec in (main_spec, grounding_spec):
        status = probe_model_endpoint(spec, allow_network=allow_network_probe)
        if spec.required and not status.configured:
            raise AgentS3ModelUnavailableError(
                f"dependency_unavailable: {spec.role} não configurado ({status.reason})."
            )
        if spec.required and allow_network_probe and not status.reachable:
            raise AgentS3ModelUnavailableError(
                f"dependency_unavailable: {spec.role} inacessível ({status.reason})."
            )

    display_cfg = worker_config_raw.get("display", {})
    width = int(display_cfg.get("width", 1920))
    height = int(display_cfg.get("height", 1080))
    models_cfg = worker_config_raw.get("models", {})
    main_engine_type = str(models_cfg.get("main_model", {}).get("engine_type", "openai"))
    grounding_engine_type = str(models_cfg.get("grounding_model", {}).get("engine_type", "huggingface"))
    art_cfg = worker_config_raw.get("artifacts_and_logs", {})

    engine_params = build_agent_s3_engine_params(
        main_engine_type=main_engine_type,
        main_model_id=main_spec.model_id,
        main_endpoint_url=main_spec.endpoint_url,
        grounding_engine_type=grounding_engine_type,
        grounding_model_id=grounding_spec.model_id,
        grounding_endpoint_url=grounding_spec.endpoint_url,
        display_width=width,
        display_height=height,
        platform=str(agent_cfg.get("platform", "linux")),
    )

    resolved_main_handle = main_api_key_handle
    resolved_ground_handle = grounding_api_key_handle
    if require_api_keys:
        if resolved_main_handle is None:
            resolved_main_handle = build_secret_handle(
                main_spec.api_key_secret_name,
                allow_env_fallback=allow_env_secret_fallback,
            )
        if resolved_ground_handle is None:
            resolved_ground_handle = build_secret_handle(
                grounding_spec.api_key_secret_name,
                allow_env_fallback=allow_env_secret_fallback,
            )

    return AgentS3SessionAdapter.from_installed_sdk(
        engine_params,
        main_api_key_handle=resolved_main_handle,
        grounding_api_key_handle=resolved_ground_handle,
        default_field_id=default_field_id,
        max_screenshot_bytes=int(art_cfg.get("max_screenshot_bytes", DEFAULT_MAX_SCREENSHOT_BYTES)),
        max_raw_action_chars=int(agent_cfg.get("max_raw_action_chars", DEFAULT_MAX_RAW_ACTION_CHARS)),
        max_x=width - 1,
        max_y=height - 1,
        factory=factory,
    )
