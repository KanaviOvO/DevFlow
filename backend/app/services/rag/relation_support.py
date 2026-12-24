"""Conservative, inspectable proof shapes for named error/version questions.

Not a general entailment checker. Query scope is one version and one error.
Two documents can complement each other only via an asserted run observation
and the version tested by that SAME run. Caller already scopes to one repo.
"""
import re
from typing import Any

VERSION = r"v\d+(?:\.\d+)+(?:[-+][a-z0-9.]+)?"
ERROR = r"(?:err(?:or)?[_-][a-z0-9_-]+|e\d{3,}|[a-z][a-z0-9_]*(?:exception|error))"
RUN = r"(?:\brun|运行)\s*#?\s*(\d+)"
UNCERTAIN = re.compile(r"\?|？|是否|假设|可能|疑似|尚未确认|未证实|\b(?:may|could|might|unconfirmed|hypothetical|if|suspected)\b", re.I)
OBS = r"(?:observed|reproduced|encountered|reported|复现了?|出现了?|记录了?|触发了?)"
TEST = r"(?:tested|executed|ran|测试了?|运行了?)"


def exact(token: str) -> str:
    # No matching v1.1 inside v1.10, v1.1.2 or v1.1-beta.
    return r"(?<![a-z0-9_./-])" + re.escape(token) + r"(?![a-z0-9_/-]|\.[a-z0-9])"


def _identifiers(query: str, pattern: str) -> list[str]:
    return list(dict.fromkeys(m.group(0).lower() for m in re.finditer(r"(?<![a-z0-9_])" + pattern + r"(?![a-z0-9_/-])", query, re.I)))


def item_id(item: dict[str, Any]) -> str:
    return str(item.get("id") or item.get("document_id") or "")


def _named_patterns(error: str, version: str):
    e, v = exact(error), exact(version)
    negative = [rf"{e}\s*(?:does not affect|doesn't affect|不影响)\s*{v}",
                rf"{v}\s*(?:未受|不受)\s*{e}\s*影响"]
    positive = [rf"{e}\s*(?:affects?|影响)\s*{v}",
                rf"{e}\s*(?:was\s+)?(?:reproduced|observed|confirmed)\s+(?:in|on)\s+{v}",
                rf"{e}\s*在\s*{v}\s*(?:中)?(?:复现|出现)",
                rf"{v}\s*{OBS}\s*{e}", rf"{v}\s*受\s*{e}\s*影响"]
    return positive, negative, rf"{RUN}\s+{OBS}\s*{e}", rf"{RUN}\s+{TEST}\s*{v}"


def _sentences(text: str):
    # Keep questions and uncertainty within the unit checked by the rules.
    return re.split(r"[。；;\n!]|\.(?=\s|$)", text)


def relation_evidence_window(query: str, text: str) -> str | None:
    """Identify original proof-bearing sentences; never use this as a gate verdict."""
    versions, errors = _identifiers(query, VERSION), _identifiers(query, ERROR)
    if len(versions) != 1 or len(errors) != 1:
        return None
    positive, negative, observation, build = _named_patterns(errors[0], versions[0])
    patterns = (*positive, *negative, observation, build)
    spans = [sentence.strip() for sentence in _sentences(text)
             if not UNCERTAIN.search(sentence) and any(re.search(p, sentence, re.I) for p in patterns)]
    return "\n".join(dict.fromkeys(spans)) or None


def relation_support(query: str, items: list[dict[str, Any]]) -> dict[str, Any] | None:
    versions, errors = _identifiers(query, VERSION), _identifiers(query, ERROR)
    if not versions or not errors:
        return None
    out = {"required_signals": [*errors, *versions], "accepted_evidence_ids": []}
    if len(versions) != 1 or len(errors) != 1:
        return {**out, "decision": "ask_clarification", "reason": "请一次指定一个错误与一个待核实版本"}
    positive, negative, observation_pattern, build_pattern = _named_patterns(errors[0], versions[0])
    direct: dict[str, list[str]] = {"positive": [], "negative": []}
    observations: dict[str, list[str]] = {}
    builds: dict[str, list[str]] = {}
    for item in items:
        eid = item_id(item)
        if not eid:
            continue
        # Only snippet handed to the answering model counts, never title/filename.
        for sentence in _sentences(str(item.get("snippet") or "")):
            if UNCERTAIN.search(sentence):
                continue
            for stance, patterns in (("negative", negative), ("positive", positive)):
                if any(re.search(p, sentence, re.I) for p in patterns):
                    direct[stance].append(eid)
            # Join key is read from an explicit factual clause, not a title or an arbitrary tag.
            for dest, pattern in ((observations, observation_pattern), (builds, build_pattern)):
                for m in re.finditer(pattern, sentence, re.I):
                    dest.setdefault(m.group(1), []).append(eid)
    joins = sorted(observations.keys() & builds.keys())
    if direct["negative"] and (direct["positive"] or joins):
        return {**out, "decision": "conflict", "reason": "版本与错误关系存在相反的直接陈述",
                "conflicting_evidence_ids": sorted(set(direct["negative"] + direct["positive"] + [i for k in joins for i in observations[k] + builds[k]]))}
    ids = direct["positive"] or direct["negative"]
    if ids:
        return {**out, "decision": "answer", "reason": "候选正文包含直接范围陈述",
                "relation": "direct_assertion", "accepted_evidence_ids": list(dict.fromkeys(ids))}
    if joins:
        return {**out, "decision": "answer", "reason": "错误观测与测试版本由同一运行编号连接",
                "relation": "shared_run", "join_run_ids": joins,
                "accepted_evidence_ids": list(dict.fromkeys(i for k in joins for i in observations[k] + builds[k]))}
    return {**out, "decision": "insufficient_evidence", "reason": "候选资料未建立错误与版本之间的可核查关系",
            "missing_relation": "error_observed_in_version"}
