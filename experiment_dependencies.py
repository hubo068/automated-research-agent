"""Compile the resource agent's proposed transformations into an executable DAG."""
import ast
import re

from experiment_plan import STAGES, preflight_execution_plan

NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}\Z")
VERSION = 3


def split_inputs(inputs, parameters, aliases):
    """Separate references to frozen parameters from the file/state graph."""
    if not isinstance(inputs, list):
        return inputs, []
    files, keys = [], []
    for name in inputs:
        if isinstance(name, str):
            name = name.strip()
            match = re.fullmatch(r"(?:protocol|RESEARCH_PROTOCOL)(?:[.:]([\w.-]+)|\[['\"]([\w.-]+)['\"]\])", name)
            key = (match[1] or match[2]) if match else name
            if key in parameters and name not in aliases:
                keys.append(key)
                continue
        files.append(name)
    return files, list(dict.fromkeys(keys))


def plan_error(row, inputs, method, stage, primary, existing):
    """Explain which field must change. Reference quotes alone cannot diagnose a bad plan."""
    if existing:
        return "alias 与已选外部输入重复，请给内部产物使用独立别名"
    if stage not in STAGES or (primary and stage != "freeze") or (row["delivery"] == "state" and stage != "run"):
        return "stage 不匹配，主清单用 freeze，内存状态用 run，报告用 report"
    if not isinstance(inputs, list) or (not inputs and row["delivery"] != "state") or len(inputs) > 16:
        return "inputs 需要 1–16 个实际输入或上游别名，不能只列协议参数"
    if any(not isinstance(name, str) or not NAME.fullmatch(name) for name in inputs):
        return "inputs 含无效别名，请使用已授权的单级名称和已确认的协议键"
    if not isinstance(method, str) or not 6 <= len(method.strip()) <= 1800:
        return "method 需写明实际计算方式，长度为 6–1800 个字符"
    return ""


def plan_with_repair(proposal, resolve, repair, previous=()):
    """One bounded producer-completion pass. Never change an external requirement."""
    def internal(r):
        return r.get("delivery") in ("derive", "state") and r.get("kind") in ("data", "events")

    result = resolve(proposal)
    manifest, missing, nodes, sources = result
    rows = proposal["requirements"]
    issues = [r for r in missing if r.get("dependencyIssue") in {"unresolved", "cycle", "plan"}]
    pending = {r["alias"] for r in rows if internal(r) and r.get("alias")}
    verified = {r["alias"] for r in nodes}
    for old in previous:
        name = old.get("alias")
        if (not name or old.get("decision") or old.get("kind") not in {"events", "data"} or
                not (old.get("dependencyIssue") or "派生" in old.get("status", ""))):
            continue
        # A new plan may rename an old node. Require an exact, unambiguous role
        # and label match before retiring its stale alias.
        matches = [n for n in nodes if n["label"] == old.get("label") and n["kind"] == old["kind"]]
        if len(matches) != 1:
            pending.add(name)
    absent = pending - verified - {r.get("alias") for r in missing} - set(sources)
    for alias in sorted(absent):
        row = dict(alias=alias, label=alias, kind="data", evidence=alias, status="尚未核实生成步骤", dependencyIssue="plan")
        missing.append(row)
        issues.append(row)
    if not issues or any(r.get("decision") == "annotation" and r.get("alias") in pending for r in missing):
        return result
    answer = repair(rows, issues)
    amended = answer.get("requirements") if isinstance(answer, dict) else None
    if isinstance(amended, list):
        amended = [r for r in amended if not (isinstance(r, dict) and r.get("delivery") == "existing"
                   and isinstance(r.get("alias"), str) and r["alias"] in sources
                   and r.get("kind") == sources[r["alias"]]["kind"])]
    if not isinstance(amended, list) or not all(isinstance(r, dict) and internal(r) and
                                               isinstance(r.get("alias"), str) for r in amended):
        return result
    # A model may return just the missing producer. Merge it without letting
    # paraphrases overwrite previously checked methods or input bindings.
    changes = {r["alias"]: r for r in amended}
    if len(changes) != len(amended) or set(changes).intersection(sources):
        return result
    revised = []
    for row in rows:
        if not internal(row):
            revised.append(row)
            continue
        name = row["alias"]
        change = changes.pop(name, None)
        if name in verified or not change:
            revised.append(row)
        else:
            revised.append(change)
    revised.extend(changes.values())
    try:
        fixed = resolve(dict(proposal, requirements=revised))
    except ValueError:
        return result
    after = {n["alias"] for n in fixed[2]}
    # Retain verified progress when only part of the graph could be repaired.
    unresolved = pending - set(sources) - after
    if unresolved and (not verified < after or not unresolved.issubset({m.get("alias") for m in fixed[1]})):
        return result
    # Keep known inputs and established stage/role boundaries when repairing an edge.
    by_name = {r["alias"]: r for r in fixed[2]}
    for row in rows:
        if internal(row) and row.get("alias") in by_name:
            new = by_name[row["alias"]]
            if (row.get("needsMedia") and not new["needsMedia"]) or any(
                    name in sources and name not in new["inputs"] for name in (
                        row.get("inputs") if isinstance(row.get("inputs"), list) else [])
                    if isinstance(name, str)):
                return result
    return fixed


def plan_nodes(pending, external, media, missing, derived):
    """Resolve all producers before consumers, regardless of proposal order."""
    nodes = {node["alias"]: node for node in pending}
    visiting, done = [], {}
    aliases = {}
    for name in [*external, *nodes]:
        aliases.setdefault(name.casefold(), set()).add(name)

    def problem(node, text, evidence, kind=None, code="plan"):
        missing.append(dict(kind=kind or node["kind"], alias=node["alias"], label=node["label"],
                            status=text, evidence=evidence, dependencyIssue=code, stage=node["stage"], field="inputs"))
        done[node["alias"]] = False
        return False

    def visit(name):
        if name in done:
            return done[name]
        node = nodes[name]
        if name in visiting:
            return problem(node, "实验依赖存在循环", " → ".join(visiting[visiting.index(name):] + [name]), code="cycle")
        if any(key.casefold() == name.casefold() for key in external):
            return problem(node, "产物与外部输入别名冲突", name)
        visiting.append(name)
        dependencies = []
        for source in node["inputs"]:
            choices = aliases.get(source.casefold(), set())
            dependencies.append(next(iter(choices)) if len(choices) == 1 else source)
        node["inputs"] = list(dict.fromkeys(dependencies))
        unknown = [dep for dep in node["inputs"] if dep not in external and dep not in nodes]
        valid = all([visit(dep) for dep in node["inputs"] if dep in nodes])
        visiting.pop()
        if name in done:
            return done[name]
        if unknown:
            return problem(node, "等待补全上游输入或生成步骤", "、".join(unknown), code="unresolved")
        if not valid:
            return problem(node, "等待上游步骤解决", "、".join(d for d in dependencies if done.get(d) is False),
                           code="upstream")
        if node["needsMedia"] and not media.intersection(node["inputs"]):
            # A manifest is an index, not the underlying pictures.
            if len(media) == 1:
                node["inputs"].append(next(iter(media)))
            else:
                return problem(node, "需要原始视频或图像帧",
                               "请明确指定已核实的画面输入。标注文件中的视频名不能提供画面。", "video", "media")
        state_inputs = []
        for dep in node["inputs"]:
            parent = nodes.get(dep) or external[dep]
            if parent["kind"] in {"labels", "scorer"} and node["stage"] != "report":
                return problem(node, "独立评分输入只能用于评估", dep, code="boundary")
            if STAGES.index(parent["stage"]) > STAGES.index(node["stage"]):
                return problem(node, "依赖的生成阶段晚于使用阶段", dep)
            if parent.get("delivery") == "state":
                if node["stage"] != parent["stage"]:
                    return problem(node, "内存状态不能跨进程传递", dep + " 须在 run 阶段生成预测文件供 report 读取。")
                # The callback consuming the state also needs the files used to build it.
                state_inputs.extend(parent["inputs"])
        if state_inputs:
            node["inputs"] = list(dict.fromkeys(node["inputs"] + state_inputs))
        if node["delivery"] == "derive" and any(nodes.get(dep, {}).get("delivery") == "state" for dep in node["inputs"]):
            node["usesState"] = True
        node["level"] = 1 + max((nodes[dep]["level"] for dep in node["inputs"] if dep in nodes), default=0)
        node["models"] = [dep for dep in node["inputs"] if external.get(dep, {}).get("kind") == "model"]
        done[name] = True
        derived.append(node)
        return True

    for name in nodes:
        visit(name)
    derived.sort(key=lambda n: (STAGES.index(n.get("stage", "run")), n.get("level", 1)))
    return done


def external_inputs(datasets, inspection, manifest, model_aliases):
    inspected = {r["name"] for r in inspection if r.get("status") in {"complete", "partial"}
                 and r.get("kind") in {"file", "directory"}}
    media = {r["name"] for r in inspection if r["name"] in inspected and
             (r.get("format") in {"image", "video"} or (r.get("structure") or {}).get("mediaFiles", 0) > 0)}
    sources = {d["name"]: dict(kind="video" if d["name"] in media else "data", stage="freeze")
               for d in datasets if d["name"] in inspected}
    media.intersection_update(sources)
    for row in manifest:
        name, kind = row["id"], row["kind"]
        if kind not in {"data", "video", "events", "model", "config", "generator", "code", "labels", "scorer", "baseline"}:
            continue
        sources[name] = dict(kind=kind, stage=row.get("stage") or "freeze")
        if kind == "video":
            media.add(name)
    for name in model_aliases:
        if isinstance(name, str) and NAME.fullmatch(name):
            sources.setdefault(name, dict(kind="model", stage="freeze"))
    return sources, media


def make_plan(nodes, sources, guided, proposal):
    # Existing reviewed implementations are not migrated just by opening a task.
    if not nodes and not (proposal.get("pilot") is True and not guided.get("design")):
        return None
    if (len(nodes) == 1 and nodes[0]["delivery"] == "derive" and not proposal.get("pilot")
            and not any(row.get("stage") for row in proposal.get("requirements", []))):
        return None  # v1 generators write one output directly under derived/.
    return {"version": VERSION, "nodes": nodes,
            "external": [{"alias": name, **row} for name, row in sources.items()],
            "pilot": {"samples": 10, "groups": 3}}


def execution_plan(graph, current):
    """Keep existing user choices. Only supply a default when no plan exists."""
    if not graph:
        return current
    staged = any(n["stage"] != "run" for n in graph["nodes"])
    manifests = [n for n in graph["nodes"] if n.get("manifest")]
    if len(manifests) > 1:
        raise ValueError("依赖计划中只能指定一个主冻结清单。")
    if staged and current and current.get("mode") != "staged":
        raise ValueError("已有单阶段运行计划与分阶段依赖冲突，请核对运行计划。")
    plan = dict(current or {"mode": "staged" if staged else "single"})
    if manifests:
        path = manifests[0]["output"]
        if plan.get("manifestPath") not in ("", None, path) or plan.get("manifestHashPointer"):
            raise ValueError("已有冻结清单格式与依赖计划不一致，请核对清单路径和哈希规则。")
        plan["manifestPath"] = path
    return plan


def check_code(guided, design):
    graph = guided.get("dependencyPlan")
    if not graph:
        return
    plan = execution_plan(graph, guided.get("executionPlan"))
    if plan.get("arguments") is not None:
        preflight_execution_plan(design, plan)
    expected = {n["alias"]: "state" if n["delivery"] == "state" else "produce" for n in graph["nodes"]}
    models = {m for n in graph["nodes"] for m in n["models"]}
    seen, strings = set(), set()
    sampled = False
    for row in design["files"]:
        path = row["path"]
        if not path.endswith(".py") or path == "baseline.py":
            continue
        if path.casefold().split("/")[-1] == "research_steps.py" or path.casefold().startswith("research_steps/"):
            raise ValueError("research_steps.py 为平台内置模块，不能覆盖。")
        tree = ast.parse(row["content"])
        modules, functions = set(), {}
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                modules.update(a.asname or a.name for a in n.names if a.name == "research_steps")
            if isinstance(n, ast.ImportFrom) and n.module == "research_steps":
                functions.update({a.asname or a.name: a.name for a in n.names})
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                strings.add(n.value)
        for n in ast.walk(tree):
            if isinstance(n, ast.Dict):
                values = {k.value: v.value for k, v in zip(n.keys, n.values)
                          if isinstance(k, ast.Constant) and isinstance(v, ast.Constant)}
                if "role" in values and isinstance(values.get("alias"), str) and values["alias"] in expected:
                    raise ValueError(f"{path}:{n.lineno} 内部产物 {values['alias']} 不得作为缺失外部资源上报。")
            if not isinstance(n, ast.Call):
                continue
            method = functions.get(getattr(n.func, "id", ""))
            if isinstance(n.func, ast.Attribute) and getattr(n.func.value, "id", "") in modules:
                method = n.func.attr
            if method == "sample" and n.args:
                sampled = True
            if method in {"read", "attachment"} and n.args and isinstance(n.args[0], ast.Constant):
                if expected.get(n.args[0].value) != "produce":
                    raise ValueError(f"{path}:{n.lineno} {method} 只能使用计划内的文件节点。")
            if method in {"produce", "state"}:
                name = getattr(n.args[0], "value", None) if n.args else None
                if not isinstance(name, str) or expected.get(name) != method or len(n.args) != 2:
                    raise ValueError(f"{path}:{n.lineno} 依赖调用须使用已规划别名和对应的生成函数，当前为 {method}({name})。")
                seen.add(name)
    issues = [f"research_steps.{op}('{alias}', 回调)" for alias, op in expected.items() if alias not in seen]
    if not sampled:
        issues.append("research_steps.sample(样本序列, 分组函数)")
    if models and ("RESEARCH_MODEL_PATHS" not in strings or models - strings):
        issues.append("从 RESEARCH_MODEL_PATHS 读取模型 " + "、".join(sorted(models)))
    if issues:
        raise ValueError("experiment.py: 缺少依赖计划约定的调用，请接入实际计算逻辑 " + "、".join(issues))


RULES = (
    "dependencyPlan 为工作台依赖图。平台随部署提供 research_steps.py，不要创建、安装或修改它。"
    "使用 import research_steps as steps。必须用 rows=list(steps.sample(rows, lambda r: r['video_id'])) "
    "选择本轮真实样本，按实际字段改分组键，无分组时用 steps.sample(rows)。在最早的样本入口调用一次，"
    "三阶段在 freeze 调用，后续只读该清单。主冻结清单每个样本一行。它仅在隔离预实验限量，正式阶段完整透传。"
    "每个 derive 节点在指定阶段按顺序实际调用 path=steps.produce('别名', build)，别名用字符串常量。"
    "build 为零参数回调，逐条 yield 非空字典，平台写入 UTF-8 JSONL 并返回 pathlib.Path。"
    "回调须独立可重算，可从 steps.read('上游别名') 迭代 JSON 行；不能以文件是否存在代替调用。"
    "图片等附属文件在 build 中用 steps.attachment('本节点别名','唯一文件名.png',图片字节) 保存并将返回的相对路径记入行。"
    "state 节点调用 memory=steps.state('别名', dict) 或零参数初始化函数，按视频、方法与消融组独立初始化并真实更新，"
    "usesState=true 的预测文件在同一 run 进程中生成，可在生成回调内调用 steps.state 并读取其上游事件。"
    "report 只读预测文件、清单和授权评测输入。protocolKeys 通过 RESEARCH_PROTOCOL 读取，不作为文件名。"
    "无需写 JSONL。不能将内部节点当成 --data-dir 下的输入或报告为缺项。"
    "使用 os.environ['RESEARCH_MODEL_PATHS'] 中的模型别名。严格按冻结协议，禁止使用未来内容或评测答案构建记忆。"
    "预实验和正式实验复用同一实现，必须经过推理和评分并上报真实 METRIC。不要自行识别测试模式、跳过检查或模拟指标。"
)
