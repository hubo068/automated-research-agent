"""Validation and deterministic evaluation of reported research metrics."""

import math


LITERATURE_THRESHOLD = 80


def _text(value, field, maximum):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ValueError(f"请填写有效的{field}。")
    return value.strip()


def _direction(value):
    if value not in ("max", "min"):
        raise ValueError("指标方向须为越大越好或越小越好。")
    return value


def _number(value, optional=False):
    if optional and value is None:
        return None
    if type(value) not in (int, float) or abs(value) > 1e15 or not math.isfinite(value):
        raise ValueError("请为指标填写有效的数值。")
    return value


def metric_specs(rows):
    if not isinstance(rows, list) or len(rows) > 32:
        raise ValueError("每项研究最多配置 32 个指标。")
    result, seen = [], set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("指标配置格式无效。")
        name = _text(row.get("name"), "指标名称", 100)
        if name.casefold() in seen:
            raise ValueError(f"指标「{name}」重复。")
        seen.add(name.casefold())
        result.append({"name": name, "direction": _direction(row.get("direction")),
                       "target": _number(row.get("target"), optional=True)})
    return result


def literature_rows(rows):
    if not isinstance(rows, list) or len(rows) > 100:
        raise ValueError("每项研究最多录入 100 条文献对标记录。")
    result, seen, confirmed_directions = [], set(), {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("文献对标记录格式无效。")
        reference = _text(row.get("reference"), "文献 DOI 或题名", 500)
        name = _text(row.get("metric"), "文献指标名称", 100)
        direction = _direction(row.get("direction"))
        key = (reference_key(reference), name.casefold())
        if key in seen:
            raise ValueError(f"同一篇文献的「{name}」指标只填写一次。")
        seen.add(key)
        value = _number(row.get("value"))
        comparable = row.get("comparable", False)
        if type(comparable) is not bool:
            raise ValueError("文献可比性须经研究者确认。")
        protocol = row.get("protocol", "")
        if not isinstance(protocol, str) or len(protocol) > 2000:
            raise ValueError("文献评测口径格式无效。")
        if comparable:
            protocol = _text(protocol, "可比性依据，例如数据集、划分和评测协议", 2000)
            if confirmed_directions.setdefault(name.casefold(), direction) != direction:
                raise ValueError(f"可比文献对「{name}」设置了不同的指标方向。")
        result.append({"reference": reference, "metric": name, "direction": direction,
                       "value": value, "protocol": protocol.strip(), "comparable": comparable})
    return result


def reference_key(reference):
    value = " ".join(reference.casefold().strip().split())
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if value.startswith(prefix):
            return value[len(prefix):].strip()
    return value


def _latest_scores(task):
    scores = {}
    attempt = task.get("attempt", 0)
    for row in task.get("metrics", []):
        if row.get("attempt", attempt) != attempt:
            continue
        name, value = row.get("name"), row.get("value")
        if isinstance(name, str) and type(value) in (float, int) and math.isfinite(value):
            scores[name.casefold()] = (name, value)
    return scores


def _met(value, target, direction, strict=False):
    if value is None or target is None:
        return None
    difference = value - target if direction == "max" else target - value
    return difference > 0 if strict else difference >= 0


def evaluate(task):
    mode = task.get("evaluationMode", "metrics")
    scores = _latest_scores(task)
    result = {"mode": mode, "achieved": None, "metrics": [], "wins": 0,
              "eligible": 0, "percent": None, "threshold": LITERATURE_THRESHOLD, "reason": "", "comparisons": []}

    if mode == "literature":
        papers = {}
        for row in task.get("literatureBenchmarks", []):
            if row.get("comparable"):
                papers.setdefault(reference_key(row["reference"]), []).append(row)
        result["eligible"] = len(papers)
        complete = 0
        for rows in papers.values():
            outcomes = []
            for row in rows:
                score = scores.get(row["metric"].casefold(), (None, None))[1]
                wins = _met(score, row["value"], row["direction"], strict=True)
                outcomes.append(wins)
                result["comparisons"].append(dict(row, observed=score, met=wins))
            if None not in outcomes:
                complete += 1
                result["wins"] += int(all(outcomes))
        total = result["eligible"]
        if not total:
            result["reason"] = "请添加并确认可比文献的指标和评测协议。"
        elif complete < total:
            result["reason"] = f"已确认 {total} 篇可比文献，其中 {complete} 篇具有完整的本轮对照数据。"
        else:
            result["percent"] = 100 * result["wins"] / total
            result["achieved"] = 100 * result["wins"] > LITERATURE_THRESHOLD * total
            result["reason"] = f"本轮超过 {result['wins']}/{total} 篇已确认可比文献（{result['percent']:.1f}%）。"
        result["metrics"] = [{"name": name, "direction": None, "target": None, "value": val, "met": None}
                             for name, val in scores.values()]
        return result

    specs = task.get("metricSpecs")
    if specs is None and task.get("metric"):
        specs = [{"name": task["metric"], "direction": task.get("metricDirection", "max"), "target": task.get("target")}]
    seen = set()
    for row in specs or []:
        key = row["name"].casefold()
        seen.add(key)
        value = scores.get(key, (None, None))[1]
        result["metrics"].append(dict(row, value=value, met=_met(value, row["target"], row["direction"])))
    result["metrics"].extend({"name": name, "direction": None, "target": None, "value": val, "met": None}
                             for key, (name, val) in scores.items() if key not in seen)
    targets = [row for row in result["metrics"] if row["target"] is not None]
    if targets:
        count = sum(row["met"] is True for row in targets)
        result["achieved"] = count == len(targets)
        result["reason"] = f"本轮末次上报值满足 {count}/{len(targets)} 项指标目标。"
    else:
        result["reason"] = "本次研究未预设数值目标，按已记录的实验数据整理结果。"
    return result
