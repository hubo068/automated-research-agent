"""Plan and assess a paper reproduction with explicit parameter evidence."""

import ast
import hashlib
import json
import math
import re
import statistics
from urllib.parse import urlsplit


_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")
_GITHUB_PATH = re.compile(r"/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/?")
_COMMIT = re.compile(r"[a-fA-F0-9]{40}")
_DIRECT_EVIDENCE = {
    "paper", "supplement", "erratum", "author", "config", "run_log",
    "split_file", "repository_code",
}
_EVIDENCE_TYPES = _DIRECT_EVIDENCE | {"citation", "dependency", "third_party", "other"}
_STAGES = {"data", "preprocessing", "algorithm", "training", "evaluation", "environment"}
_IMPACTS = {"low", "high", "protocol"}
_EVIDENCE_STATES = {"verified", "inferred", "unknown", "conflict"}
_MAX_RUNS = 96


def _mapping(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label}格式有误。")
    return value


def _text(value, label, limit, *, optional=False):
    if optional and value in (None, ""):
        return ""
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"请填写有效的{label}。")
    value = value.strip()
    if any(ord(char) < 32 and char not in "\t\n\r" or 0xD800 <= ord(char) <= 0xDFFF
           for char in value):
        raise ValueError(f"{label}包含无效字符。")
    return value


def _identifier(value, label):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError(f"{label}须为有效的英文标识。")
    return value


def _option(value, allowed, label):
    if not isinstance(value, str) or value not in allowed:
        raise ValueError(f"{label}选项有误。")
    return value


def _number(value, label):
    if type(value) not in (int, float) or abs(value) > 1e15 or not math.isfinite(value):
        raise ValueError(f"{label}须为有效数值。")
    return value


def _nonnegative(value, label):
    if _number(value, label) < 0:
        raise ValueError(f"{label}须为非负数。")
    return value


def _setting(value):
    if type(value) is str:
        return _text(value, "参数值", 500)
    if type(value) is bool:
        return value
    return _number(value, "参数值")


def _same_value(first, second):
    return first == second and (isinstance(first, bool) == isinstance(second, bool))


def _list(value, label, limit):
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError(f"{label}格式有误或超过 {limit} 项。")
    return value


def _digest(value):
    try:
        payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()
    except (TypeError, UnicodeError, ValueError, RecursionError) as exc:
        raise ValueError("实验清单包含无法冻结的数据。") from exc


def _github_url(value):
    raw = _text(value, "GitHub 仓库地址", 300)
    url = urlsplit(raw)
    if (url.scheme != "https" or url.netloc.casefold() != "github.com"
            or url.query or url.fragment or not _GITHUB_PATH.fullmatch(url.path)):
        raise ValueError("请填写 GitHub 仓库根地址，例如 https://github.com/owner/project。")
    owner, name = url.path.strip("/").split("/")
    name = name.removesuffix(".git")
    if any(item in {".", "..", ""} for item in (owner, name)):
        raise ValueError("GitHub 仓库路径无效。")
    return f"https://github.com/{owner}/{name}"


def _github_revision(value):
    value = _text(value, "GitHub 完整提交哈希", 40)
    if not _COMMIT.fullmatch(value):
        raise ValueError("GitHub 入口须填写 40 位完整提交哈希。")
    return value.lower()


def new_task_fields(spec):
    """Initialize the persisted state for one paper outcome."""
    spec = _mapping(spec, "论文复现任务")
    mode = _option(spec.get("mode"), {"github", "paper"}, "复现入口")
    direction = spec.get("direction", "max")
    if direction == "higher":
        direction = "max"
    if direction == "lower":
        direction = "min"
    published = spec.get("publishedValue", spec.get("referenceValue"))
    return {
        "mode": mode,
        "source": _text(spec.get("source"), "论文来源", 1200, optional=True),
        "repository": _github_url(spec.get("repository")) if mode == "github" else "",
        "revision": _github_revision(spec.get("revision")) if mode == "github" else "",
        "target": _text(spec.get("target"), "复现目标", 1000),
        "metric": _text(spec.get("metric"), "主指标名称", 100),
        "direction": _option(direction, {"max", "min"}, "指标方向"),
        "tolerance": _nonnegative(spec.get("tolerance", 0), "容差"),
        "minEffect": _nonnegative(spec.get("minEffect", 0), "最小实际优势"),
        "publishedValue": None if published is None else _number(published, "论文公布值"),
        "parameters": [],
        "decisions": {},
        "adapter": None,
        "plan": None,
        "frozen": None,
        "validationResults": [],
        "formalResults": [],
        "report": None,
        "history": [],
    }


def _candidate(raw):
    raw = _mapping(raw, "候选参数")
    return {
        "value": _setting(raw.get("value")),
        "reason": _text(raw.get("reason"), "候选参数依据", 1000),
    }


def _evidence(raw):
    raw = _mapping(raw, "证据")
    evidence = {
        "kind": _option(raw.get("kind", "other"), _EVIDENCE_TYPES, "证据类型"),
        "locator": _text(raw.get("locator"), "证据位置", 1000),
        "excerpt": _text(raw.get("excerpt"), "证据内容", 2000),
        "scope": _option(raw.get("scope", "target"), {"target", "related"}, "证据适用范围"),
    }
    if raw.get("value") is not None:
        evidence["value"] = _setting(raw["value"])
    return evidence


def _parameter(raw):
    raw = _mapping(raw, "参数")
    parameter_id = _identifier(raw.get("id"), "参数标识")
    status = _option(raw.get("status", "unknown"), _EVIDENCE_STATES, "参数核实状态")
    evidence = [_evidence(item) for item in _list(raw.get("evidence", []), "参数证据", 8)]
    candidates = []
    for item in _list(raw.get("candidates", []), "候选参数", 6):
        candidate = _candidate(item)
        if any(_same_value(candidate["value"], existing["value"]) for existing in candidates):
            raise ValueError(f"参数 {parameter_id} 的候选值重复。")
        candidates.append(candidate)
    parameter = {
        "id": parameter_id,
        "label": _text(raw.get("label", parameter_id), "参数名称", 120),
        "stage": _option(raw.get("stage", "algorithm"), _STAGES, "参数阶段"),
        "impact": _option(raw.get("impact", "high"), _IMPACTS, "参数影响"),
        "status": status,
        "unit": _text(raw.get("unit"), "参数单位", 100, optional=True),
        "evidence": evidence,
        "candidates": candidates,
    }
    if raw.get("value") is not None:
        parameter["value"] = _setting(raw["value"])
    direct_values = []
    for item in evidence:
        if (item["kind"] in _DIRECT_EVIDENCE and item["scope"] == "target" and "value" in item
                and not any(_same_value(item["value"], value) for value in direct_values)):
            direct_values.append(item["value"])
    if len(direct_values) > 1:
        parameter["status"] = "conflict"
    elif status == "verified" and ("value" not in parameter or not direct_values
                                   or not _same_value(direct_values[0], parameter["value"])):
        raise ValueError(f"参数 {parameter_id} 缺少支持该值的目标实验直接证据。")
    if status == "inferred" and not (evidence or candidates):
        raise ValueError(f"参数 {parameter_id} 缺少推断依据。")
    return parameter


def adapter_source(source):
    """Validate the adapter entry point without running the submitted code."""
    if not isinstance(source, str) or not source.strip() or len(source) > 100000:
        raise ValueError("实验适配器须提供有效的 Python 源码。")
    try:
        tree = ast.parse(source)
        content = source.encode("utf-8")
    except (SyntaxError, ValueError, UnicodeError, RecursionError) as exc:
        raise ValueError("实验适配器的 Python 源码无法解析。") from exc
    entries = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "run_trial"]
    if len(entries) != 1:
        raise ValueError("适配器须提供一个顶层同步函数 run_trial(config, seed, split, phase)。")
    args = entries[0].args
    if ([param.arg for param in (*args.posonlyargs, *args.args)] != ["config", "seed", "split", "phase"]
            or args.vararg or args.kwarg or args.kwonlyargs):
        raise ValueError("实验适配器的参数须为 config、seed、split、phase。")
    pending = list(entries[0].body)
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            raise ValueError("适配器须返回指标字典。")
        pending.extend(ast.iter_child_nodes(node))
    return {"source": source, "sha256": hashlib.sha256(content).hexdigest()}


def _archive_and_reset(state):
    prior = []
    if state.get("plan"):
        prior = [{
            "plan": state["plan"],
            "adapterSha256": (state.get("adapter") or {}).get("sha256"),
            "frozen": state.get("frozen"),
            "validationResults": state.get("validationResults", []),
            "formalResults": state.get("formalResults", []),
            "report": state.get("report"),
        }]
    return {**state, "plan": None, "frozen": None, "validationResults": [], "formalResults": [],
            "report": None, "history": prior + state.get("history", [])[:9]}


def bind_adapter(state, adapter):
    """Bind server-supplied adapter provenance to the exact accepted source."""
    adapter = _mapping(adapter, "实验适配器")
    checked = adapter_source(adapter.get("source"))
    if "sha256" in adapter and adapter["sha256"] != checked["sha256"]:
        raise ValueError("实验适配器的源码与哈希不一致。")
    bound = {**adapter, **checked}
    if bound == state.get("adapter"):
        return state
    return {**_archive_and_reset(state), "adapter": bound}


def _save_evidence(state, raw):
    parameters = [_parameter(item) for item in _list(raw, "参数记录", 24)]
    old = {item["id"]: item for item in state["parameters"]}
    decisions = {}
    seen = set()
    for parameter in parameters:
        key = parameter["id"]
        if key in seen:
            raise ValueError(f"参数 {key} 重复。")
        seen.add(key)
        if parameter == old.get(key) and key in state["decisions"]:
            decisions[key] = state["decisions"][key]
    if parameters == state["parameters"]:
        return state
    return {**_archive_and_reset(state), "parameters": parameters, "decisions": decisions}


def _decide(state, body):
    parameter_id = _identifier(body.get("id"), "参数标识")
    parameter = next((row for row in state["parameters"] if row["id"] == parameter_id), None)
    if parameter is None:
        raise ValueError("未找到要裁决的参数。")
    value = _setting(body.get("value"))
    reason = _text(body.get("reason"), "裁决依据", 1500)
    vary = body.get("vary", False)
    if type(vary) is not bool:
        raise ValueError("敏感性分析授权须为布尔值。")
    if vary and (parameter["impact"] == "protocol"
                 or not any(not _same_value(value, item["value"]) for item in parameter["candidates"])):
        raise ValueError("该参数没有同一协议下可供比较的其他候选。")
    decision = {"value": value, "reason": reason, "vary": vary}
    if decision == state["decisions"].get(parameter_id):
        return state
    return {**_archive_and_reset(state), "decisions": {**state["decisions"], parameter_id: decision}}


def _settings_for_plan(state):
    anchor, alternatives, assumptions, unresolved = {}, {}, [], []
    for parameter in state["parameters"]:
        key = parameter["id"]
        decision = state["decisions"].get(key)
        candidates = parameter["candidates"]
        verified = parameter["status"] == "verified"
        if decision is not None:
            value, vary, reason = decision["value"], decision["vary"], decision["reason"]
        elif verified:
            value, vary, reason = parameter["value"], False, ""
        elif parameter["impact"] == "low" and parameter["status"] != "conflict" and (
                candidates or parameter["status"] == "inferred" and "value" in parameter):
            inferred = parameter.get("value") if parameter["status"] == "inferred" else None
            value = inferred if inferred is not None else candidates[0]["value"]
            matching = next((item for item in candidates if _same_value(item["value"], value)), None)
            vary, reason = True, matching["reason"] if matching else "采用参数记录中的推断值。"
        else:
            unresolved.append(key)
            continue
        anchor[key] = value
        if not verified or not _same_value(value, parameter["value"]):
            assumptions.append({"id": key, "value": value, "reason": reason, "status": parameter["status"]})
        if vary:
            variants = [item["value"] for item in candidates if not _same_value(item["value"], value)]
            if variants:
                alternatives[key] = variants
    if unresolved:
        raise ValueError("请先查证或裁决这些参数：" + "、".join(unresolved) + "。")
    return anchor, alternatives, assumptions


def _pair_interactions(raw, alternatives):
    pairs = []
    for row in _list(raw, "交互组合", 8):
        if not isinstance(row, list) or len(row) != 2:
            raise ValueError("每个交互组合须指定两个不同的候选参数。")
        first = _identifier(row[0], "交互参数")
        second = _identifier(row[1], "交互参数")
        if first == second or first not in alternatives or second not in alternatives:
            raise ValueError("交互参数须有已获准测试的不同候选值。")
        if [first, second] in pairs or [second, first] in pairs:
            raise ValueError("交互组合重复。")
        pairs.append([first, second])
    return pairs


def _plan(state, body):
    raw_seeds = _list(body.get("seeds"), "随机种子", 12)
    if (not raw_seeds or any(type(seed) is not int or not 0 <= seed <= 2**32 - 1 for seed in raw_seeds)
            or len(raw_seeds) != len(set(raw_seeds))):
        raise ValueError("请提供 1 至 12 个不同的有效随机种子。")
    max_runs = body.get("maxRuns")
    if type(max_runs) is not int or not 2 <= max_runs <= _MAX_RUNS:
        raise ValueError(f"总运行预算须为 2 至 {_MAX_RUNS} 次。")
    split = _text(body.get("split"), "数据划分标识", 150)
    anchor, alternatives, assumptions = _settings_for_plan(state)
    pairs = _pair_interactions(body.get("interactions", []), alternatives)
    cases = [{"id": "anchor", "config": anchor, "varying": []}]
    for key, options in alternatives.items():
        for value in options:
            cases.append({"id": f"case-{len(cases)}", "config": {**anchor, key: value}, "varying": [key]})
    for first, second in pairs:
        for left in alternatives[first]:
            for right in alternatives[second]:
                cases.append({"id": f"case-{len(cases)}", "config": {**anchor, first: left, second: right},
                              "varying": [first, second]})
    runs = 2 * len(cases) * len(raw_seeds)
    if runs > max_runs:
        raise ValueError(f"当前方案需 {runs} 次运行，含验证和正式评估。请调整候选、种子或预算。")
    trials = [
        {"id": f"{case['id']}-{seed}", "caseId": case["id"], "config": case["config"],
         "seed": seed, "split": split}
        for case in cases for seed in raw_seeds
    ]
    plan = {"trials": trials, "cases": cases, "split": split, "seeds": raw_seeds, "interactions": pairs,
            "maxRuns": max_runs, "plannedRuns": runs, "assumptions": assumptions}
    plan["sha256"] = _digest(plan)
    if plan == state.get("plan"):
        return state
    return {**_archive_and_reset(state), "plan": plan}


def _results(state, rows):
    if not state.get("plan"):
        raise ValueError("尚无有效的敏感性分析计划。")
    trials = {trial["id"]: trial for trial in state["plan"]["trials"]}
    result, seen = [], set()
    for row in _list(rows, "运行结果", len(trials)):
        row = _mapping(row, "运行结果")
        trial_id = _identifier(row.get("trialId"), "运行编号")
        if trial_id not in trials or trial_id in seen:
            raise ValueError("运行编号重复或超出已记录的计划。")
        seen.add(trial_id)
        result.append({"trialId": trial_id, "method": _number(row.get("method"), "方法得分"),
                       "baseline": _number(row.get("baseline"), "基线得分")})
    return result


def make_report(state, results=None):
    """Assess observed numeric agreement and paired effects independently."""
    if not state.get("plan"):
        raise ValueError("尚无有效的敏感性分析计划。")
    rows = _results(state, state.get("formalResults", []) if results is None else results)
    results_by_id = {row["trialId"]: row for row in rows}
    plan = state["plan"]
    multiplier = 1 if state["direction"] == "max" else -1
    by_case = {case["id"]: [] for case in plan["cases"]}
    for trial in plan["trials"]:
        if result := results_by_id.get(trial["id"]):
            by_case[trial["caseId"]].append(result)
    published = state["publishedValue"]
    tolerance = state["tolerance"]
    cases = []
    for case in plan["cases"]:
        observed = by_case[case["id"]]
        effects = [multiplier * (row["method"] - row["baseline"]) for row in observed]
        method_mean = statistics.mean(row["method"] for row in observed) if observed else None
        baseline_mean = statistics.mean(row["baseline"] for row in observed) if observed else None
        gap = method_mean - published if method_mean is not None and published is not None else None
        within_tolerance = (abs(gap) <= tolerance or math.isclose(abs(gap), tolerance, rel_tol=1e-12)
                            if gap is not None else None)
        cases.append({
            "id": case["id"], "config": case["config"], "n": len(effects), "methodMean": method_mean,
            "baselineMean": baseline_mean, "meanDelta": statistics.mean(effects) if effects else None,
            "deltaStdDev": statistics.stdev(effects) if len(effects) > 1 else None,
            "deltaRange": [min(effects), max(effects)] if effects else None,
            "withinCaseDirectionFlip": bool(effects) and min(effects) < 0 < max(effects),
            "paperGap": gap, "withinTolerance": within_tolerance,
        })
    complete = len(rows) == len(plan["trials"])
    comparable = [case["meanDelta"] for case in cases if case["n"] == len(plan["seeds"])]
    supports = [delta > 0 and delta >= state["minEffect"] for delta in comparable]
    sensitive = any(supports) and not all(supports)
    anchor = cases[0]
    numeric = "not_specified" if published is None else "pending"
    if published is not None and anchor["n"] == len(plan["seeds"]):
        numeric = "within_tolerance" if anchor["withinTolerance"] else "outside_tolerance"
    if sensitive:
        conclusion = "sensitive"
    elif not complete:
        conclusion = "pending"
    else:
        conclusion = "supports_advantage" if all(supports) else "advantage_not_observed"
    binding = (state.get("frozen") or {}).get("binding", {})
    scope = "independent_implementation"
    if state["mode"] == "github":
        scope = "github_entry"
        if binding.get("conditionsVerified") is True and not plan["assumptions"]:
            scope = "original_conditions_verified"
    prior_test = any(record.get("formalResults") and record["plan"]["split"] == plan["split"]
                     for record in state.get("history", ()))
    return {
        "status": "complete" if complete else "partial" if rows else "unavailable",
        "planned": len(plan["trials"]), "completed": len(rows), "cases": cases,
        "publishedValue": published, "numericAgreement": numeric, "conclusion": conclusion,
        "directionFlip": bool(comparable) and min(comparable) < 0 < max(comparable),
        "evidenceScope": scope, "assumptions": plan["assumptions"],
        "evaluationUse": "previously_used" if prior_test else "first_for_split",
    }


def record_results(state, phase, results):
    """Store observations for one phase of the current schedule."""
    _option(phase, {"validation", "formal"}, "实验阶段")
    if phase == "formal" and not state.get("frozen"):
        raise ValueError("正式评估前须冻结实验方案。")
    if phase == "validation" and state.get("frozen"):
        raise ValueError("此方案已冻结，验证阶段结果不可覆盖。")
    rows = _results(state, results)
    field = "formalResults" if phase == "formal" else "validationResults"
    if phase == "formal":
        submitted = {row["trialId"]: row for row in rows}
        if any(submitted.get(row["trialId"]) != row for row in state.get(field, ())):
            raise ValueError("正式评估结果只能补齐已有记录。")
    updated = {**state, field: rows}
    if phase == "formal":
        updated["report"] = make_report(updated)
    return updated


def _freeze(state, body):
    if state.get("frozen"):
        return state
    plan = state.get("plan")
    if not plan or not state.get("adapter"):
        raise ValueError("请先准备实验适配器和运行计划。")
    validation = make_report(state, state.get("validationResults", []))
    if validation["status"] != "complete":
        raise ValueError("请先按当前计划完成全部验证运行。")
    review = _text(body.get("reviewReason"), "敏感性裁决依据", 1500, optional=True)
    if validation["conclusion"] == "sensitive" and not review:
        raise ValueError("验证结果随参数配置改变，请先记录研究者的裁决依据。")
    binding = _mapping(body.get("binding"), "运行绑定")
    if binding.get("adapterSha256") != state["adapter"]["sha256"]:
        raise ValueError("实验适配器的版本与运行绑定不一致。")
    if state["mode"] == "github" and binding.get("revision", state["revision"]) != state["revision"]:
        raise ValueError("运行绑定与任务固定的 GitHub 提交不一致。")
    evidence = {field: state[field] for field in (
        "mode", "source", "repository", "revision", "target", "metric", "direction", "tolerance",
        "minEffect", "publishedValue", "parameters", "decisions",
    )}
    frozen = {"planSha256": plan["sha256"], "binding": binding, "reviewReason": review,
              "evidenceSha256": _digest(evidence), "validationSha256": _digest(state["validationResults"])}
    frozen["sha256"] = _digest(frozen)
    return {**state, "frozen": frozen}


def update_state(state, body):
    """Apply a researcher or preparatory action without mutating prior state."""
    body = _mapping(body, "论文复现操作")
    action = body.get("action")
    if action == "evidence":
        return _save_evidence(state, body.get("parameters"))
    if action == "decide":
        return _decide(state, body)
    if action == "adapter":
        return bind_adapter(state, {"source": body.get("source")})
    if action == "plan":
        return _plan(state, body)
    if action == "freeze":
        return _freeze(state, body)
    raise ValueError("未知的论文复现操作。")
