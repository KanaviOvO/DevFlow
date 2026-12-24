"""Offline ledger and evidence visibility tests for the opt-in paid experiment."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("manual_compare_under_test", ROOT / "scripts/manual_compare.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
CASE = next(c for c in json.loads(m.DATA.read_text(encoding="utf-8"))["cases"] if c["id"] == "review-04")


def answer(ids=None):
    return {"role":"assistant","content":json.dumps({"status":"hold","evidence_ids":CASE["gold"]["evidence_ids"] if ids is None else ids,"reason":"fixture"})}


def tools(*names):
    return {"role":"assistant","tool_calls":[{"id":str(i),"type":"function",
            "function":{"name":n,"arguments":"{}"}} for i,n in enumerate(names)]}


def run(messages, arm="single"):
    payloads=[]
    def fake(payload,key):
        # Save the wire snapshot, not a reference to a mutable messages list.
        payloads.append(json.loads(json.dumps(payload)))
        return {"choices":[{"message":messages[len(payloads)-1]}],
                "usage":{"prompt_tokens":190,"completion_tokens":20}}
    row=m.one_arm(CASE,arm,{"spent":0},10,"not-a-real-key",send=fake)
    assert len(payloads)==len(messages)
    return row,payloads


def test_guessing_gold_or_citing_nothing_is_not_grounded():
    guessed,_=run([answer()])
    assert guessed["decision_ok"] and guessed["citations_exact"]
    assert guessed["seen_evidence_ids"]==[] and not guessed["cited_ids_seen"]
    assert guessed["unseen_citations"]==sorted(CASE["gold"]["evidence_ids"])
    empty,_=run([answer([])])
    assert not empty["cited_ids_seen"] and not empty["grounded_decision_exact"]
    assert m.summarize([guessed,empty])["grounded_decisions_exact"]==0


def test_receipts_reached_next_request_not_earlier_request():
    row,payloads=run([tools("read_ci"),answer()])
    assert row["trace"][0]["visible_evidence_ids"]==[]
    receipt=row["trace"][0]["tool_receipts"][0]
    assert receipt["returned_evidence_ids"]==["CI:904"]  # nested pr_heads mention 42, not an actual PR record
    tool_response=payloads[1]["messages"][-1]
    assert receipt["result_sha256"]==m.hashlib.sha256(tool_response["content"].encode()).hexdigest()
    assert row["trace"][1]["visible_evidence_ids"]==["CI:904"]
    assert row["unseen_citations"]==["ISSUE:17","PR:42"]


def test_analyst_notes_are_not_evidence_and_handoff_contains_actual_reads():
    fake_note={"role":"assistant","content":"推测 CI:904、PR:42、ISSUE:17"}
    row,payloads=run([fake_note,tools("read_scope"),fake_note,answer()],arm="multi")
    handoff=json.loads(payloads[-1]["messages"][1]["content"])
    assert handoff["prior_read_only_tool_results"][0]["result"]["issues"][0]["number"]==17
    assert row["seen_evidence_ids"]==["ISSUE:17","doc-policy"]
    assert row["unseen_citations"]==["CI:904","PR:42"]
    assert not row["grounded_decision_exact"]


@pytest.mark.parametrize("arm",["single","multi"])
def test_real_tool_returns_enable_id_provenance_not_entailment(arm):
    note={"role":"assistant","content":"分析完成"}
    sequence=([tools("read_pr","read_ci","read_scope"),answer()] if arm=="single" else
              [tools("read_pr","read_ci"),note,tools("read_scope"),note,answer()])
    row,_=run(sequence,arm=arm)
    assert row["cited_ids_seen"] and row["grounded_decision_exact"]
    assert row["manual_entailment"]=="unreviewed" and row["unseen_citations"]==[]
    assert m.summarize([row])["grounded_decisions_exact"]==1


def test_unknown_usage_halts_before_next_request_or_repeat():
    calls=[]
    ledger={"spent":0}
    def fake(payload,key):
        calls.append(payload)
        return {"choices":[{"message":tools("read_pr")}]}  # charge is unknown, not 'zero'
    with pytest.raises(RuntimeError,match="usage unknown"):
        m.one_arm(CASE,"multi",ledger,10,"not-a-real-key",send=fake)
    assert len(calls)==1


def test_quote_separates_chat_and_optional_embedding_without_requests(monkeypatch):
    monkeypatch.setattr(m,"urlopen",lambda *a,**k: pytest.fail("network in quote"))
    q=m.quote(2,1)
    assert q["arms"]==4 and q["planning_chat_only"]==pytest.approx(.6048)
    assert q["planning_total_including_optional_embedding"]==pytest.approx(.6098)
    assert q["chat_only_if_all_arms_hit_caps"]==pytest.approx(2.2896)
    assert not q["A_B_runner_calls_embedding"] and q["paid_calls_made"]==0
