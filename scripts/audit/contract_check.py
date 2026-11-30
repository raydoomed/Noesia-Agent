"""engine_wire 的 `_call("方法", {...})` 与引擎契约对账：方法名、参数名、必填项。

查表口径跟 `/api/ws` 分发器一致（`gateway/session_controls.py`）：canonical 优先，没有
canonical 契约才退到 TUI 面的 METHODS。参数值按契约注解填占位值，只让键名（多余/缺失）
暴露出来——类型错归 handler 的域错误码，探针不越权改判。

`**` 展开与运行时才成形的参数静态求不出来，逐条按 SKIP 打出来；方法名本身是变量的
调用（`_call(method, ...)`）计 DYNAMIC，不进 CALLS。
"""
from __future__ import annotations

import ast
import pathlib
import sys
import types
import typing

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src" / "engine"))

from pydantic import BaseModel  # noqa: E402

from tui_gateway.contracts import registry as R  # noqa: E402

_UNION = (typing.Union, types.UnionType)


def placeholder(annotation, depth: int = 0):
    """A value that satisfies `annotation`, so only key names can fail validation."""
    if depth > 4:
        return None
    origin = typing.get_origin(annotation)
    if origin in _UNION:
        inner = [arg for arg in typing.get_args(annotation) if arg is not type(None)]
        return placeholder(inner[0], depth + 1) if inner else None
    if origin is typing.Literal:
        return typing.get_args(annotation)[0]
    if origin in (list, set, tuple):
        return []
    if origin is dict:
        return {}
    if annotation is int:
        return 0
    if annotation is float:
        return 0.0
    if annotation is str:
        return "x"
    if annotation is bool:
        return False
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        # Required fields only: a None for an optional-but-non-Optional field
        # (`is_bot: bool = False`) is a type error, not a key problem.
        return {
            name: placeholder(field.annotation, depth + 1)
            for name, field in annotation.model_fields.items()
            if field.is_required()
        }
    return None


def fill(contract, keys: list[str]) -> dict:
    fields = contract.params.model_fields
    return {key: placeholder(fields[key].annotation) if key in fields else None for key in keys}


def scan(tree: ast.AST) -> tuple[list[tuple[str, list[str] | None, int, str | None]], int]:
    calls = []
    dynamic = 0
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "_call"
            and node.args
        ):
            continue
        head = node.args[0]
        if not (isinstance(head, ast.Constant) and isinstance(head.value, str)):
            dynamic += 1
            continue
        name = head.value
        if len(node.args) < 2:
            calls.append((name, None, node.lineno, "no-args"))
        elif isinstance(node.args[1], ast.Dict):
            keys = [key.value for key in node.args[1].keys if isinstance(key, ast.Constant)]
            if len(keys) != len(node.args[1].keys):
                calls.append((name, None, node.lineno, "**unpack"))
            else:
                calls.append((name, keys, node.lineno, None))
        else:
            calls.append((name, None, node.lineno, "non-dict"))
    return calls, dynamic


def _event_hits(root: pathlib.Path) -> dict[str, list[str]]:
    """每个事件名在 5 种出口形态里逐字命中没有（单双引号都认）；`contracts/` 的声明算同一计数。"""
    names = [
        "approval.request", "approval.settled", "clarify.request", "clarify.settled",
        "agent.step", "session.replay_gap", "session.appended", "message.reaction",
    ]
    texts = {
        path: path.read_text(encoding="utf-8", errors="ignore")
        for path in sorted(root.rglob("*.py")) if "__pycache__" not in path.parts
    }
    hits: dict[str, list[str]] = {}
    for name in names:
        forms = []
        for quote in ("\"", "'"):
            forms += [
                f"_emit({quote}{name}{quote}",
                f"_broadcast_global_event({quote}{name}{quote}",
                f"type{quote}: {quote}{name}{quote}",
                f"desktop_ui.emit({quote}{name}{quote}",
                f"event_type={quote}{name}{quote}",
                f"event({quote}{name}{quote}",
            ]
        hits[name] = [str(path.relative_to(root)) for path, text in texts.items()
                      if any(form in text for form in forms)]
    return hits


def _literal_keys(root: pathlib.Path, name: str) -> set[str]:
    """发射点那个字面量 dict 的顶层键。"""
    keys: set[str] = set()
    for path in sorted(root.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="ignore"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant)):
                continue
            if node.args[0].value != name:
                continue
            for arg in node.args[1:]:
                if isinstance(arg, ast.Dict):
                    keys |= {key.value for key in arg.keys
                             if isinstance(key, ast.Constant) and isinstance(key.value, str)}
    return keys


def _events_report(root: pathlib.Path) -> list[str]:
    """EVENTS 名字命中数 + FIELDS 逐条判定（口径写死，别在这儿另起一套）。"""
    hits = _event_hits(root)
    found = sum(1 for where in hits.values() if where)
    lines = [f"EVENTS {found}/{len(hits)}"]
    limited = {"approval.request", "approval.settled", "clarify.request", "clarify.settled"}
    # session 两帧的键在 emit 点的嵌套 payload(`{'replay_epoch':…}`) 和 `**notice` 展开里，
    # 发射点没有完整的顶层字面量 dict，静态核不了 —— 与 limited 同款 SKIP，不进 FIELDS 分母。
    nested = {"session.replay_gap", "session.appended"}
    checked = compared = 0
    for name in hits:
        contract = R.EVENTS.get(name)
        if name in limited or name in nested:
            lines.append(f"FIELD-SKIP {name}")
            continue
        # 没有 payload 契约（未登记 / payload=None / 空模型）时 declared 恒为空集，
        # `set() <= keys` 恒真，一行字段都没比；这种不能算 FIELD-OK，也不进分母。
        declared = (set(contract.payload.model_fields)
                    if contract is not None and contract.payload is not None else set())
        if not declared:
            lines.append(f"FIELD-SKIP {name}（reason: no payload contract）")
            continue
        keys = _literal_keys(root, name)
        compared += 1
        if declared <= keys:
            lines.append(f"FIELD-OK {name}")
            checked += 1
        else:
            lines.append(f"MISSING {name} 缺 {sorted(declared - keys)}")
    lines.append(f"FIELDS {checked}/{compared}")
    return lines


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    target = ROOT / "src" / "app" / "engine_wire.py"
    if "--file" in args:
        index = args.index("--file")
        if index + 1 >= len(args):
            print("用法：contract_check.py [--file <engine_wire.py>]", file=sys.stderr)
            return 2
        target = pathlib.Path(args[index + 1])
    if not target.is_file():
        print(f"找不到文件：{target}", file=sys.stderr)
        return 2

    tree = ast.parse(target.read_text(encoding="utf-8"))
    calls, dynamic = scan(tree)
    names = {name for name, _keys, _line, _skip in calls}
    known = set(R.METHODS) | set(R.CANONICAL_METHODS)
    unknown = sorted(names - known)
    print(
        f"CALLS {len(calls)}  METHODS {len(names)}  CONTRACTS {len(known)}  "
        f"UNKNOWN {unknown}"
    )

    checked, skipped, bad = 0, [], []
    for name, keys, line, skip in calls:
        if skip is not None or keys is None:
            skipped.append((line, name, skip or "no-keys"))
            continue
        contract = R.CANONICAL_METHODS.get(name)
        if contract is not None:
            problems = R.canonical_param_problems(contract, fill(contract, keys))
        else:
            contract = R.METHODS.get(name)
            if contract is None:
                skipped.append((line, name, "unknown"))
                continue
            problems = R.validate_params(contract, fill(contract, keys))[1]
        checked += 1
        if problems:
            bad.append((line, name, problems if isinstance(problems, str) else ", ".join(problems)))

    print(f"CHECKED {checked}  SKIP {len(skipped)}  DYNAMIC {dynamic}  PARAM_MISMATCH {len(bad)}")
    for line, name, reason in sorted(skipped):
        print(f"SKIP ({line}, '{name}', '{reason}')")
    for line, name, problems in bad:
        print(f"MISMATCH ({line}, '{name}', {problems})")
    for line in _events_report(ROOT / "src" / "engine"):
        print(line)
    return 1 if (bad or unknown) else 0


if __name__ == "__main__":
    raise SystemExit(main())
