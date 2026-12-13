"""Normalize experiment arguments and check generated CLI contracts without executing code."""

import argparse
import ast
import re
from collections import defaultdict


STAGES = ("freeze", "run", "report")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
_CONTROL = re.compile(r"[\x00-\x1f\x7f\ud800-\udfff]")
_MANAGED_OPTIONS = {"--data-dir", "--output-dir", "--input", "--oasis-config", "--manifest-hash", "-h", "--help"}
_BASE_OPTIONS = ("--data-dir", "--output-dir")
_PLAN_FIELDS = {"mode", "inputs", "oasisConfig", "manifestPath", "manifestHashPointer", "arguments"}


def _pointer(value):
    if (not isinstance(value, str) or len(value) > 1000 or _CONTROL.search(value)
            or (value and (not value.startswith("/") or re.search(r"~(?![01])", value)))):
        raise ValueError("JSON 指针须留空或以 / 开头，转义仅支持 ~0 和 ~1。")
    return value


def validate_execution_plan(raw, datasets):
    """Return a complete plan using only the task's confirmed dataset aliases."""
    raw = {} if raw is None else raw
    if not isinstance(raw, dict) or raw.keys() - _PLAN_FIELDS:
        raise ValueError("实验运行计划的字段无效。")
    mode = raw.get("mode", "single")
    if mode not in ("single", "staged"):
        raise ValueError("运行模式须为单阶段或 freeze、run、report 三阶段。")

    available = {row["name"] for row in (datasets or []) if isinstance(row, dict) and isinstance(row.get("name"), str)}
    original = raw.get("inputs", [])
    if not isinstance(original, list) or len(original) > 32:
        raise ValueError("输入映射最多允许 32 项。")
    inputs = []
    parameters = set()
    for row in original:
        if not isinstance(row, dict) or row.keys() - {"parameter", "alias", "pointer"}:
            raise ValueError("输入映射必须包含参数名和任务中的数据别名。")
        parameter, alias = row.get("parameter"), row.get("alias")
        if not isinstance(parameter, str) or not _NAME.fullmatch(parameter) or parameter in parameters:
            raise ValueError("输入参数名必须唯一，使用 1 至 64 个英文字母、数字、点、短横线或下划线，并以字母或数字开头。")
        if not isinstance(alias, str) or alias not in available:
            raise ValueError(f"输入参数 {parameter} 需要选择本任务已确认的数据别名。")
        parameters.add(parameter)
        inputs.append({"parameter": parameter, "alias": alias, "pointer": _pointer(row.get("pointer", ""))})

    oasis = raw.get("oasisConfig", "")
    if not isinstance(oasis, str) or (oasis and oasis not in available):
        raise ValueError("OASIS 配置须选择本任务已确认的数据别名。")
    manifest = raw.get("manifestPath", "")
    if (not isinstance(manifest, str) or len(manifest) > 240
            or (manifest and not all(_NAME.fullmatch(part) for part in manifest.split("/")))):
        raise ValueError("冻结清单须使用相对于实验输出目录的文件路径。")
    manifest_pointer = _pointer(raw.get("manifestHashPointer", ""))
    if (manifest and mode != "staged") or (manifest_pointer and not manifest):
        raise ValueError("清单及哈希指针仅用于三阶段计划，填写哈希指针时须指定清单文件。")

    stages = STAGES if mode == "staged" else ("run",)
    configured = raw.get("arguments", {})
    if not isinstance(configured, dict) or configured.keys() - set(stages):
        raise ValueError("额外参数必须按运行阶段填写。")
    arguments = {}
    for stage in stages:
        tokens = configured.get(stage, [])
        if (not isinstance(tokens, list) or len(tokens) > 32
                or any(not isinstance(token, str) or len(token) > 1024 or _CONTROL.search(token) for token in tokens)
                or sum(map(len, tokens)) > 4096):
            raise ValueError(f"{stage} 最多允许 32 个参数，各参数长度不超过 1024 字符，合计不超过 4096 字符。")
        if any(token.split("=", 1)[0] in _MANAGED_OPTIONS or token == "--" for token in tokens):
            raise ValueError(f"{stage} 的额外参数含有平台管理的参数或参数终止符。请使用对应的配置字段。")
        arguments[stage] = list(tokens)
    return {"mode": mode, "inputs": inputs, "oasisConfig": oasis, "manifestPath": manifest,
            "manifestHashPointer": manifest_pointer, "arguments": arguments}


def execution_commands(plan):
    """Resolve the stage and mapping arguments. Its OASIS alias is resolved on the server."""
    common = []
    for mapping in plan["inputs"]:
        pointer = "#" + mapping["pointer"] if mapping["pointer"] else ""
        common.extend(("--input", f"{mapping['parameter']}={mapping['alias']}{pointer}"))
    if plan["oasisConfig"]:
        common.extend(("--oasis-config", plan["oasisConfig"]))
    staged = plan["mode"] == "staged"
    return [{"id": stage, "arguments": ([stage] if staged else []) + common + plan["arguments"][stage]}
            for stage in (STAGES if staged else ("run",))]


def _literal(node, default=None):
    try:
        return ast.literal_eval(node)
    except (TypeError, ValueError, SyntaxError, RecursionError, MemoryError):
        return default


def _entry_body(scope):
    for statement in scope.body:
        condition = statement.test if isinstance(statement, ast.If) else None
        if (isinstance(scope, ast.Module) and isinstance(condition, ast.Compare)
                and len(condition.ops) == 1 and isinstance(condition.ops[0], ast.Eq)
                and {ast.unparse(condition.left), ast.unparse(condition.comparators[0])} == {"__name__", "'__main__'"}):
            yield from statement.body
        else:
            yield statement


def _scope_calls(body):
    pending = list(body)
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, ast.Call):
            yield node
        pending.extend(ast.iter_child_nodes(node))


def _key(node):
    return ast.unparse(node) if isinstance(node, (ast.Name, ast.Attribute)) else None


def _method(call):
    return (_key(call.func.value), call.func.attr) if isinstance(call.func, ast.Attribute) else (None, "")


def _parser_contract(design):
    entry = next((file for file in (design or {}).get("files", []) if file["path"] == "experiment.py"), None)
    if entry is None:
        return [], False
    tree = ast.parse(entry["content"], filename="experiment.py")
    constructors = {"argparse.ArgumentParser"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            constructors.update(f"{alias.asname}.ArgumentParser" for alias in node.names
                                if alias.name == "argparse" and alias.asname)
        elif isinstance(node, ast.ImportFrom) and node.module == "argparse":
            constructors.update(alias.asname or alias.name for alias in node.names if alias.name == "ArgumentParser")
    candidates = []
    for scope in (node for node in ast.walk(tree) if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef))):
        body = tuple(_entry_body(scope))
        declarations = defaultdict(list)
        created = set()
        for statement in body:
            if not isinstance(statement, (ast.Expr, ast.Assign, ast.AnnAssign)) or not isinstance(statement.value, ast.Call):
                continue
            call = statement.value
            receiver, method = _method(call)
            if receiver and method == "add_argument":
                names = tuple(_literal(arg) for arg in call.args)
                if names and all(isinstance(name, str) and name for name in names):
                    declarations[receiver].append((names, call))
            if isinstance(statement, (ast.Assign, ast.AnnAssign)) and ast.unparse(call.func) in constructors:
                if not any(keyword.arg in {"parents", "prefix_chars", "fromfile_prefix_chars", "conflict_handler", None}
                           for keyword in call.keywords):
                    targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
                    created.update(filter(None, map(_key, targets)))
        for receiver, entries in declarations.items():
            flags = {name for names, _ in entries for name in names}
            if not set(_BASE_OPTIONS).issubset(flags):
                continue
            direct = {call for _, call in entries}
            complete = receiver in created
            if complete:
                for call in _scope_calls(body):
                    owner, method = _method(call)
                    if (owner == receiver and (method in {"add_subparsers", "add_argument_group", "add_mutually_exclusive_group",
                                                          "parse_known_args", "parse_known_intermixed_args"}
                                               or (method == "add_argument" and call not in direct))
                            or any(_key(arg) == receiver for arg in call.args)
                            or any(_key(keyword.value) == receiver for keyword in call.keywords)):
                        complete = False
                        break
            candidates.append((entries, complete))
    return candidates[0] if len(candidates) == 1 else ([], False)


def _stage_declaration(entries):
    for names, call in entries:
        if names == ("stage",):
            keywords = {keyword.arg: keyword.value for keyword in call.keywords}
            choices = _literal(keywords.get("choices"), ())
            if not isinstance(choices, (list, tuple, set, frozenset)) or any(not isinstance(value, str) for value in choices):
                choices = ()
            required = "nargs" not in keywords or _literal(keywords["nargs"], "?") not in ("?", "*")
            return set(choices), required
    return None


def suggest_execution_mode(design):
    """Suggest staged mode when the three stages are explicitly declared."""
    entries, _ = _parser_contract(design)
    stage = _stage_declaration(entries)
    return "staged" if stage and set(STAGES).issubset(stage[0]) else "single"


def _check_managed_aliases(entries, plan):
    managed = set(_MANAGED_OPTIONS)
    known = set()
    switches = set()
    for names, call in entries:
        known.update(names)
        if managed.intersection(names):
            managed.update(names)
        action = next((_literal(keyword.value) for keyword in call.keywords if keyword.arg == "action"), None)
        if action in ("store_true", "store_false", "store_const", "append_const", "count"):
            switches.update(name for name in names if name.startswith("-") and not name.startswith("--") and len(name) == 2)
    for step, tokens in plan["arguments"].items():
        for token in tokens:
            option = token.partition("=")[0]
            blocked = option in managed
            if option.startswith("--") and option not in known:
                blocked |= any(name.startswith(option) for name in managed)
            elif option.startswith("-") and not option.startswith("--"):
                for char in option[1:]:
                    alias = "-" + char
                    blocked |= alias in managed
                    if blocked or alias not in switches:
                        break
            if blocked:
                raise ValueError(f"{step} 的额外参数含有平台管理的选项或选项别名。请使用对应的配置字段。")


class _ArgumentCheck(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def _static_parser(entries):
    parser = _ArgumentCheck(add_help=False, allow_abbrev=False, prog="experiment.py")
    for names, call in entries:
        options = {}
        for keyword in call.keywords:
            name = keyword.arg
            if name is None:
                return None
            if name == "type" and isinstance(keyword.value, ast.Name) and keyword.value.id in {"int", "float", "str"}:
                options[name] = {"int": int, "float": float, "str": str}[keyword.value.id]
            elif name in {"action", "nargs", "required", "choices", "dest", "const"}:
                unknown = object()
                value = _literal(keyword.value, unknown)
                if value is unknown:
                    if name in {"action", "nargs", "required"}:
                        return None
                    continue
                if name == "action" and value not in ("store", "store_const", "store_true", "store_false",
                                                       "append", "append_const", "count", "extend"):
                    return None
                options[name] = value
        try:
            parser.add_argument(*names, **options)
        except argparse.ArgumentError as error:
            raise ValueError(f"实验入口的参数声明冲突。{error}") from None
        except (TypeError, ValueError):
            return None
    return parser


def preflight_execution_plan(design, plan):
    """Check explicit argparse declarations using an isolated synthetic parser."""
    entries, complete = _parser_contract(design)
    _check_managed_aliases(entries, plan)
    stage = _stage_declaration(entries)
    staged = plan["mode"] == "staged"
    if stage:
        choices, required = stage
        if staged and choices and set(STAGES) - choices:
            raise ValueError("实验入口的 stage 不支持完整的 freeze、run、report 序列。请核对入口和运行计划。")
        if not staged and required and not plan["arguments"]["run"]:
            if set(STAGES).issubset(choices):
                raise ValueError("实验入口缺少必填位置参数 stage。请在实验运行计划中选择 freeze、run、report 三阶段模式。")
            raise ValueError("实验入口缺少必填位置参数 stage。请在实验运行计划中填写该参数。")
    parser = _static_parser(entries) if complete else None
    if parser is None:
        return
    for command in execution_commands(plan):
        stage_id = command["id"]
        arguments = command["arguments"]
        if staged and plan["manifestPath"] and stage_id != "freeze":
            arguments = ["--manifest-hash", "0" * 64, *arguments]
        try:
            parser.parse_args(["--data-dir", "data", "--output-dir", "output", *arguments])
        except ValueError as error:
            raise ValueError(f"启动前参数检查未通过（{stage_id}）。{error}") from None
