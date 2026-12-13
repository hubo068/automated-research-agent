"""Validation and task snapshots for the local researcher directory."""

import re
from uuid import uuid4


RESEARCHER_FIELDS = {
    "name": ("姓名", 120),
    "title": ("职称", 120),
    "email": ("邮箱", 254),
    "organization": ("单位名称", 240),
    "organizationAddress": ("单位地址", 600),
    "orcid": ("ORCID", 100),
}
AUTHOR_PROFILE_FIELDS = ("authors", "affiliations", "correspondingEmail")


def normalize_orcid(value):
    value = re.sub(r"^(?:https?://)?orcid\.org/", "", value, flags=re.IGNORECASE).strip("/").upper()
    if not re.fullmatch(r"(?:[0-9]{15}[0-9X]|[0-9]{4}(?:-[0-9]{4}){2}-[0-9]{3}[0-9X])", value):
        raise ValueError("请填写有效的 ORCID，例如 0000-0002-1825-0097。")
    digits = value.replace("-", "")
    total = 0
    for digit in digits[:-1]:
        total = 2 * (total + int(digit))
    check = (12 - total % 11) % 11
    if digits[-1] != ("X" if check == 10 else str(check)):
        raise ValueError("ORCID 校验位不正确，请核对原始编号。")
    return "https://orcid.org/" + "-".join(digits[index:index + 4] for index in range(0, len(digits), 4))


def new_researcher(body, researcher_id=None):
    researcher = {"id": researcher_id or uuid4().hex}
    for key, (label, limit) in RESEARCHER_FIELDS.items():
        value = body.get(key, "")
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError(f"{label}须为不超过 {limit} 个字符的文本。")
        value = value.strip()
        if key == "organizationAddress":
            value = " ".join(value.split())
        if value and not value.isprintable():
            raise ValueError(f"{label}含有无效字符。")
        researcher[key] = value
    if not researcher["name"]:
        raise ValueError("请填写研究者姓名。")
    if researcher["email"] and not re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+", researcher["email"]):
        raise ValueError("邮箱格式不正确。")
    if researcher["orcid"]:
        researcher["orcid"] = normalize_orcid(researcher["orcid"])
    return researcher


def author_selection(body):
    ids = body.get("researcherIds")
    if (not isinstance(ids, list)
            or any(not isinstance(researcher_id, str) or not re.fullmatch(r"[a-f0-9]{32}", researcher_id) for researcher_id in ids)):
        raise ValueError("请选择有效的研究者。")
    if len(set(ids)) != len(ids):
        raise ValueError("同一研究者不能重复署名。")
    corresponding = body.get("correspondingResearcherId")
    if corresponding in ("", None):
        corresponding = ""
    elif not isinstance(corresponding, str) or corresponding not in ids:
        raise ValueError("通讯作者须从已选作者中指定。")
    return ids, corresponding


def author_profile(authors, corresponding):
    affiliations = dict.fromkeys(", ".join(filter(None, (author["organization"], author["organizationAddress"])))
                                 for author in authors if author["organization"] or author["organizationAddress"])
    return {
        "authors": ", ".join(author["name"] for author in authors),
        "affiliations": "\n".join(affiliations),
        "correspondingEmail": next((author["email"] for author in authors if author["id"] == corresponding), ""),
    }
