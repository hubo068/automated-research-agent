"""Read experiment resource requirements from structured or legacy blocker messages."""

from hashlib import sha256
import json
import re


RESOURCE_ROLES = frozenset({"data", "video", "model", "protocol", "baseline", "scorer", "code", "config", "events",
                            "labels", "generator", "unknown"})
RESOURCE_BLOCKER_LIMIT = 8000
_PREFIX = re.compile(r"^Experiment\s+blocked\s*\\?[:：]\s*", re.I)
_LEGACY_FIELD = re.compile(
    r"^(?P<label>[^\[\]:：]{1,140}?)\s*\[\s*(?:unbound|missing|unresolved|未绑定|缺失)\s*\]"
    r"\s*\\?[:：]\s*(?P<detail>.*)$", re.I,
)
_ROUTE_LABEL = re.compile(r"^(?:route\s+\S.*|.+\s+route|.+路线|(?:正式|代理|候选|备选|替代|评测|复现).*方案)$", re.I)
_NEED = re.compile(r"^(?:(?:needs?|requires?|required)\s+|(?:需要|需提供)\s*)", re.I)
_ALIAS = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
_STAGES = {"freeze", "run", "report"}
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]")
_ARTIFACT = re.compile(r"\b(?:artifacts?|assets?|components?|descriptors?|files?|archives?|bundles?|tools?)\b|产物|资源|文件|工具",
                       re.I)
_CONTINUATION = re.compile(r"^(?:with|whose|that|for|of|version)\b", re.I)

_ROLE_PATTERNS = tuple((role, re.compile(pattern, re.I)) for role, pattern in (
    ("scorer", r"\b(?:scorer|scoring(?:\s+(?:script|tool|code|implementation|program))?|evaluator|"
               r"evaluation\s+(?:script|tool|program|implementation))\b|评分(?:器|脚本|代码|实现)|评测(?:脚本|实现)"),
    ("generator", r"\b(?:answer|response|text|caption|language)\s+generator\b|\bgenerator\b|(?:答案|回答|文本)生成器"),
    ("events", r"\b(?:event\s+(?:descriptions?|annotations?|records?|timelines?|data|logs?)|"
               r"events|timeline\s+of\s+events)\b|事件(?:描述|标注|记录|时间线)"),
    ("labels", r"\blabels?\b|\bground[- ]truth\b|标签|真值"),
    ("baseline", r"\bbaselines?\b|\b(?:protocol[- ]matched|reference|original)\b[^,，;；]{0,100}"
                 r"\bimplementation\b|基线|原始实现|参考实现"),
    ("config", r"\b(?:configs?|configurations?)\b|配置(?:文件|项)?"),
    ("model", r"\b(?:models?|backbones?|checkpoints?|weights?|encoders?|decoders?)\b|模型|权重|检查点"),
    ("video", r"\b(?:videos?|media|video\s+clips?|timestamped\s+frames?|frame\s+(?:banks?|sequences?|files?|directories))\b|"
              r"视频|时间戳帧|帧序列|帧库"),
    ("data", r"\b(?:data(?:set)?s?|annotations?|samples?|corpus|corpora|manifests?|test\s+sets?|splits?)\b|"
             r"数据(?:集|文件)?|标注|样本|清单"),
    ("code", r"\b(?:implementations?|source(?:\s+code)?|scripts?|code|repositories?)\b|代码|脚本|实现|仓库"),
))


def _text(value, limit=RESOURCE_BLOCKER_LIMIT):
    if not isinstance(value, str):
        return ""
    return " ".join(_CONTROL.sub(" ", value).split())[:limit]


def _id(prefix, *parts):
    canonical = "\0".join(part.casefold() for part in parts)
    return f"{prefix}-" + sha256(canonical.encode("utf-8")).hexdigest()[:20]


def _infer_role(value):
    # Match the resource phrase before descriptions such as "with verified IDs".
    head = re.split(r"\b(?:with|containing|including|whose|that)\b", value, maxsplit=1, flags=re.I)[0]
    return next((role for role, pattern in _ROLE_PATTERNS if pattern.search(head)), "unknown")


def _requirement(role, label, detail, route=None, *, alias="", stage=""):
    label = _text(label, 140) or _text(detail, 140)
    detail = _text(detail) or label
    route_id, route_label = (route["id"], route["label"]) if route else ("", "")
    result = {"id": _id("req", role, label, detail, route_id, alias, stage), "role": role, "label": label,
              "detail": detail, "routeId": route_id, "routeLabel": route_label}
    if alias:
        result["alias"] = alias
    if stage:
        result["stage"] = stage
    return result


def _structured_row(item, route=None):
    if isinstance(item, str) and item.strip():
        return _requirement("unknown", "", item, route)
    if not isinstance(item, dict):
        return None
    alias, stage = item.get("alias"), item.get("stage")
    alias = alias if isinstance(alias, str) and _ALIAS.fullmatch(alias) else ""
    supplied_role = _text(item.get("role"), 80)
    label = _text(item.get("label"), 140) or supplied_role or alias
    detail = _text(item.get("detail"))
    if not (label or detail):
        return None
    role = supplied_role.casefold()
    annotation = role in {"annotation", "annotations"}
    if annotation:
        role = "data"
    row = _requirement(role if role in RESOURCE_ROLES else "unknown", label, detail, route, alias=alias,
                       stage=stage if isinstance(stage, str) and stage in _STAGES else "")
    if annotation:
        row["annotation"] = True
    return row


def _structured_requirements(message):
    try:
        document = json.loads(message)
    except (ValueError, RecursionError):
        return None
    if not isinstance(document, dict):
        return None
    items, groups = document.get("requirements", []), document.get("routes", [])
    if not isinstance(items, list) or not isinstance(groups, list) or not (items or groups):
        return None
    requirements = [row for item in items if (row := _structured_row(item)) is not None]
    routes = []
    for group in groups:
        if not isinstance(group, dict):
            continue
        label = _text(group.get("label"), 140)
        items = group.get("requirements")
        if not isinstance(items, list):
            continue
        route = {"id": _id("route", label), "label": label} if label else None
        rows = [row for item in items if (row := _structured_row(item, route)) is not None]
        if rows and route:
            routes.append(route)
        requirements.extend(rows)
    return (requirements, routes) if requirements else None


def _route_members(detail):
    parts = [part.strip() for part in re.split(r"\s*[,，、]\s*(?:and\s+)?|\s+and\s+", detail, flags=re.I)
             if part.strip()]
    roles = [_infer_role(part) for part in parts]
    if sum(role != "unknown" or bool(_ARTIFACT.search(part) and not _CONTINUATION.match(part))
           for role, part in zip(roles, parts)) < 2:
        return [(_infer_role(detail), detail)]

    members = []
    for role, part in zip(roles, parts):
        if role == "unknown" and members and _CONTINUATION.match(part):
            before_role, before_detail = members[-1]
            members[-1] = (before_role, before_detail + ", " + part)
        else:
            members.append((role, part))
    return members


def _legacy_fields(message):
    for group in re.split(r"[;；]+", message):
        fields = []
        for line in group.splitlines():
            value = re.sub(r"^[-*•]\s+", "", _text(line))
            if match := _LEGACY_FIELD.fullmatch(value):
                fields.append((match["label"].strip(), match["detail"]))
            elif value and fields and line.startswith(("  ", "\t")) and not line.lstrip().startswith(("-", "*", "•")):
                label, detail = fields[-1]
                fields[-1] = (label, f"{detail} {value}")
        yield from fields


def _legacy_requirements(message):
    requirements, routes = [], []
    for label, detail in _legacy_fields(message):
        detail = _NEED.sub("", detail).strip() or label
        if _ROUTE_LABEL.fullmatch(label):
            route = {"id": _id("route", label), "label": label}
            routes.append(route)
            requirements.extend(_requirement(role, "", member, route) for role, member in _route_members(detail))
        else:
            role = _infer_role(label)
            requirements.append(_requirement(role if role != "unknown" else _infer_role(detail), label, detail))
    return requirements, routes


def parse_resource_blocker(message):
    """Return required inputs and explicitly named alternative routes from a blocker.

    Structured diagnostics use top-level ``requirements`` and ``routes`` lists. A
    route owns its ``requirements``; top-level requirements apply to every route.
    """
    text = _PREFIX.sub("", message.strip())[:RESOURCE_BLOCKER_LIMIT] if isinstance(message, str) else ""
    if text.startswith("{"):
        structured = _structured_requirements(text)
        requirements, routes = structured or ([_requirement("unknown", "", text)], [])
    else:
        requirements, routes = _legacy_requirements(text)
    return {"requirements": list({row["id"]: row for row in requirements}.values()),
            "routes": list({row["id"]: row for row in routes}.values())}
