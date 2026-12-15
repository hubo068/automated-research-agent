"""Static evidence for reads of the frozen protocol in generated Python files."""

import ast
from pathlib import PurePosixPath


def env_load(node, key):
    if not isinstance(node, ast.Call) or not node.args or ast.unparse(node.func) not in ("json.loads", "loads"):
        return False
    ref = node.args[0]
    if isinstance(ref, ast.Subscript) and ast.unparse(ref.value) in ("os.environ", "environ"):
        return isinstance(ref.slice, ast.Constant) and ref.slice.value == key
    return (isinstance(ref, ast.Call) and ast.unparse(ref.func) in ("os.getenv", "os.environ.get", "environ.get")
            and bool(ref.args) and isinstance(ref.args[0], ast.Constant) and ref.args[0].value == key)


class ProtocolAccessError(ValueError):
    def __init__(self, path, message, report):
        self.path = path
        self.report = report
        super().__init__(message)


def _module(path):
    return path[:-3].replace("/", ".")


class _Reads(ast.NodeVisitor):
    """Follow only known origins, simple aliases and direct calls. Never import the generated code."""

    def __init__(self, trees, params):
        self.params = params
        self.functions = {f"{_module(path)}.{n.name}": n for path, tree in trees.items()
                          for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        self.exports = {}
        self.inputs = {}
        self.outputs = {}
        self.function = None
        self.references = {}
        self.loads = set()
        self.issues = {}
        # Propagate through wrapper functions, including calls into earlier files.
        # Cap passes even for cyclic or deliberately complex generated call graphs.
        for _ in range(12):
            self.issues.clear()
            self.references.clear()
            self.changed = False
            for self.path, tree in trees.items():
                self.bindings, self.imports = {}, {}
                self.visit(tree)
                for name, origin in self.bindings.items():
                    key = f"{_module(self.path)}.{name}"
                    if key not in self.exports:
                        self.exports[key] = origin
                        self.changed = True
            if not self.changed:
                break
        else:
            self.issues["experiment.py", 1] = "协议传参层级过深，请在使用参数的模块直接读取冻结协议。"

    def visit_Import(self, node):
        for item in node.names:
            self.imports[item.asname or item.name] = item.name

    def visit_ImportFrom(self, node):
        if node.module:
            for item in node.names:
                name = item.asname or item.name
                qualified = f"{node.module}.{item.name}"
                self.imports[name] = qualified
                if qualified in self.exports:
                    self.bindings[name] = self.exports[qualified]

    def visit_FunctionDef(self, node):
        outer, parent, imports = self.bindings, self.function, self.imports
        self.function = node
        args = node.args
        self.bindings = outer.copy()
        self.imports = imports.copy()
        for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]:
            if arg:
                self.bindings.pop(arg.arg, None)
                self.imports.pop(arg.arg, None)
        self.bindings.update(self.inputs.get(node, {}))
        self.generic_visit(node)
        self.bindings, self.function, self.imports = outer, parent, imports

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_Lambda = visit_FunctionDef

    def _callee(self, node):
        if not isinstance(node.func, (ast.Name, ast.Attribute)):
            return None
        head, dot, tail = ast.unparse(node.func).partition(".")
        qualified = self.imports.get(head, f"{_module(self.path)}.{head}") + dot + tail
        return self.functions.get(qualified)

    def visit_Return(self, node):
        self.generic_visit(node)
        origin = self._origin(node.value)
        if origin and self.function:
            if self.function not in self.outputs:
                self.outputs[self.function] = origin
                self.changed = True
            elif self.outputs[self.function] != origin:
                self._issue(node, "同一函数混合返回了完整协议和子配置，请显式区分。")

    def _origin(self, node):
        # A nested dictionary is still immutable, but its fields are not top-level parameters.
        if isinstance(node, ast.Name):
            return self.bindings.get(node.id)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            module = self.imports.get(node.value.id)
            return self.exports.get(f"{module}.{node.attr}") if module else None
        if env_load(node, "RESEARCH_PROTOCOL"):
            return "root"
        if isinstance(node, ast.Subscript) and self._origin(node.value):
            return "child"
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get" and self._origin(node.func.value)):
            return "child"
        if isinstance(node, ast.Call):
            return self.outputs.get(self._callee(node))
        return None

    def _issue(self, node, reason):
        self.issues[self.path, node.lineno] = reason

    def _record(self, node, key):
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            if node is getattr(self, "discarded", None) and key.value in self.params:
                return
            self.references.setdefault(key.value, set()).add((self.path, node.lineno))
        else:
            self._issue(node, "无法核实动态协议键，请改为显式读取冻结键。")

    def visit_Expr(self, node):
        # A bare expression like protocol['seed'] is not a use of a parameter.
        self.discarded = node.value
        self.generic_visit(node)
        self.discarded = None

    def visit_Assign(self, node):
        self.generic_visit(node)
        origin = self._origin(node.value)
        for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
            if not isinstance(target, ast.Name):
                continue
            self.imports.pop(target.id, None)
            if ((target.id == "protocol" or self._origin(target) == "root") and origin != "root"
                    or isinstance(node, ast.AugAssign) and self._origin(target)):
                self._issue(node, "不能覆盖冻结协议。")
            if origin:
                self.bindings[target.id] = origin
            else:
                self.bindings.pop(target.id, None)

    visit_AnnAssign = visit_Assign
    visit_NamedExpr = visit_Assign
    visit_AugAssign = visit_Assign

    def visit_Subscript(self, node):
        self.generic_visit(node)
        origin = self._origin(node.value)
        if origin and not isinstance(node.ctx, ast.Load):
            self._issue(node, "不能改写冻结协议。")
        elif origin == "root":
            self._record(node, node.slice)

    def visit_Call(self, node):
        self.generic_visit(node)
        if env_load(node, "RESEARCH_PROTOCOL"):
            self.loads.add(self.path)
            return
        func = node.func
        if isinstance(func, ast.Attribute):
            origin = self._origin(func.value)
            if origin and func.attr in {"clear", "pop", "popitem", "setdefault", "update", "append", "extend",
                                        "remove", "insert", "reverse", "sort", "__setitem__", "__delitem__"}:
                self._issue(node, "不能改写冻结协议。")
            if origin == "root" and func.attr == "get":
                self._record(node, node.args[0] if node.args else None)
        callee = self._callee(node)
        if not callee:
            return
        args = callee.args
        pairs = [(arg.arg, value) for arg, value in zip([*args.posonlyargs, *args.args], node.args)]
        pairs.extend((keyword.arg, keyword.value) for keyword in node.keywords if keyword.arg)
        for name, value in pairs:
            origin = self._origin(value)
            if origin:
                known = self.inputs.setdefault(callee, {})
                if name not in known:
                    known[name] = origin
                    self.changed = True
                elif known[name] != origin:
                    self._issue(node, "同一形参混用了完整协议和子配置，请显式区分。")


def analyze(trees, params):
    reads = _Reads(trees, params)
    refs = reads.references
    missing = sorted(params.keys() - refs.keys())
    extra = sorted(refs.keys() - params.keys())
    return reads, {
        "allowed": sorted(params), "missing": missing, "unexpected": extra,
        "loadedIn": sorted(reads.loads),
        "references": {k: [f"{p}:{n}" for p, n in sorted(v)[:8]] for k, v in refs.items()},
        "nestedMatches": {key: [f"protocol[{k!r}][{key!r}]" for k, value in params.items()
                                if isinstance(value, dict) and key in value] for key in extra},
    }


def check(trees, params):
    reads, report = analyze(trees, params)
    if reads.issues:
        (path, line), reason = next(iter(reads.issues.items()))
        raise ProtocolAccessError(path, f"{path}:{line} {reason}", report)
    missing, extra = report["missing"], report["unexpected"]
    path = "experiment.py"
    problems = []
    if not reads.loads:
        problems.append("未找到 json.loads(os.environ['RESEARCH_PROTOCOL'])")
    if extra:
        path, line = min(reads.references[extra[0]])
        problems.append(f"{path}:{line} 读取了未冻结的顶层键 " + "、".join(extra))
        hints = report["nestedMatches"][extra[0]]
        if hints:
            problems.append("同名子字段见 " + "、".join(hints))
    if missing:
        problems.append("未检出对冻结键的读取 " + "、".join(missing))
        if not extra and reads.loads:
            # A matching module is a repair hint only, never evidence that a parameter is used.
            path = next((p for p in trees if PurePosixPath(p).stem in missing), path)
    if problems:
        problems.append("冻结顶层键为 " + ("、".join(report["allowed"]) or "空"))
        raise ProtocolAccessError(path, "。".join(problems) + "。", report)
