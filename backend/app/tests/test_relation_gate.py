"""Version-scoped fact gates and the actual QA generation boundary (no API calls)."""
import asyncio
import json
from pathlib import Path

import pytest

from app.core.config import settings
from app.services.rag.answer_gate import evaluate_answer_gate
from app.services.rag.qa import answer_question


SUITE = Path(__file__).resolve().parents[3] / "docs/evidence/frozen_cases.json"
RAG = [case for case in json.loads(SUITE.read_text(encoding="utf-8"))["cases"] if case["group"] == "rag"]


@pytest.mark.parametrize("case", RAG, ids=[case["id"] for case in RAG])
def test_rag_gate_and_generation_boundary(case, monkeypatch):
    """Use the actual sources→gate→generation path. Only retrieval and model are doubles."""
    monkeypatch.setattr(settings, "llm_api_key", "offline-test")
    monkeypatch.setattr(settings, "rag_llm_enabled", True)
    hits = case["world"]["evidence"]
    monkeypatch.setattr("app.services.rag.qa.search_similar_documents", lambda *a, **kw: hits)
    calls = []

    class Capture:
        async def chat_text(self, _, message):
            calls.append(message)
            return "fixture answer, not model quality"

    result = asyncio.run(answer_question(object(), "00000000-0000-0000-0000-000000000001",
                                         case["question"], llm=Capture()))
    gold = case["gold"]
    assert result["answer_gate"]["decision"] == gold["decision"]
    assert len(calls) == int(gold["decision"] == "answer")
    if calls:
        assert [s["document_id"] for s in result["sources"]] == gold["evidence_ids"]
        assert [s["citation"] for s in result["sources"]] == list(range(1, len(result["sources"]) + 1))
        for hit in hits:
            assert (hit["snippet"] in calls[0]) == (hit["id"] in gold["evidence_ids"])
    else:
        assert result["generation_mode"] == "no_evidence" and result["model"] is None


def test_direct_contradiction_is_reported():
    def hit(k, text): return {"id": k, "source_id": k, "snippet": text, "score": .91}
    decision = evaluate_answer_gate("v1.1 ERR_X", [hit("a", "ERR_X affects v1.1."), hit("b", "ERR_X does not affect v1.1.")])
    assert decision["decision"] == "conflict" and not decision["accepted_evidence_ids"]


def test_title_is_not_relationship_support():
    d = evaluate_answer_gate("ERR_517 是否影响 v1.1", [{"id":"a", "title":"ERR_517 affects v1.1",
                                                           "snippet":"TODO", "score":.92}])
    assert d["decision"] == "insufficient_evidence"


def test_ordinary_topic_still_uses_original_conflict_gate():
    d = evaluate_answer_gate("导出数据策略", [
        {"id":"a","snippet":"允许导出","score":.95},
        {"id":"b","snippet":"禁止导出","score":.94}])
    assert d["decision"] == "conflict"


def test_production_db_path_generator_only_receives_accepted_sources(monkeypatch):
    hits = RAG[3]["world"]["evidence"]
    q = RAG[3]["question"]

    async def retrieve(*args, **kwargs):
        return hits, {"answer_gate": evaluate_answer_gate(q, hits)}, 0

    class DB:
        query = True

    capture = []

    class LLM:
        async def chat_text(self, _, message):
            capture.append(message)
            return "fake, directly supported [1]"

    monkeypatch.setattr(settings, "rag_llm_enabled", True)
    monkeypatch.setattr(settings, "llm_api_key", "offline-test")
    monkeypatch.setattr("app.services.rag.qa.retrieve_knowledge", retrieve)
    result = asyncio.run(answer_question(DB(), "00000000-0000-0000-0000-000000000001", q, llm=LLM()))
    assert len(capture) == 1 and hits[1]["snippet"] not in capture[0]
    assert [s["document_id"] for s in result["sources"]] == ["incident4"]


def test_sqlite_to_actual_qa_conflict_free_but_unrelated_facts_abstain(monkeypatch):
    """Exercise actual fulltext retrieval→compression→gate→no-model, not a mocked gate."""
    import uuid
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.db.models import Base, Document, Repository
    from app.services.rag.knowledge_base import get_or_create_config

    monkeypatch.setattr(settings, "milvus_enabled", False)
    monkeypatch.setattr(settings, "embedding_provider", "deterministic")
    monkeypatch.setattr(settings, "embedding_model", "deterministic-demo")
    monkeypatch.setattr(settings, "embedding_dimensions", 128)
    monkeypatch.setattr(settings, "rag_llm_enabled", True)
    monkeypatch.setattr(settings, "llm_api_key", "offline-test")
    calls = []

    class LLM:
        async def chat_text(self, _, message):
            calls.append(message)
            return "captured"

    engine = create_engine("sqlite+pysqlite:///:memory:")
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            repo = Repository(owner="course", name="orders", full_name="course/orders")
            db.add(repo)
            db.flush()
            cfg = get_or_create_config(db, repo.id)
            cfg.retrieval_method = "fulltext"
            cfg.rerank_enabled = False
            cfg.score_threshold_enabled = False
            for item in RAG[1]["world"]["evidence"]:
                db.add(Document(repo_id=repo.id, source_type="knowledge_file", source_id=uuid.uuid4(),
                                title=item["title"], content=item["snippet"], meta={}))
            db.commit()
            result = asyncio.run(answer_question(db, repo.id, RAG[1]["question"], llm=LLM()))
            assert result["retrieval_count"] == 2
            assert result["answer_gate"]["decision"] == "insufficient_evidence"
            assert result["answer_gate"]["missing_relation"] == "error_observed_in_version"
            assert not calls
    finally:
        engine.dispose()


@pytest.mark.parametrize("with_conflict", [False, True])
def test_long_evidence_window_is_exactly_what_generator_sees(monkeypatch, with_conflict):
    import uuid
    import asyncio
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.db.models import Base, Document, Repository
    from app.services.rag.knowledge_base import get_or_create_config
    from app.services.rag import knowledge_base

    monkeypatch.setattr(settings, "milvus_enabled", False)
    monkeypatch.setattr(settings, "embedding_provider", "deterministic")
    monkeypatch.setattr(settings, "embedding_model", "deterministic-demo")
    monkeypatch.setattr(settings, "embedding_dimensions", 128)
    monkeypatch.setattr(settings, "rag_llm_enabled", True)
    monkeypatch.setattr(settings, "llm_api_key", "offline-test")
    sent, gated = [], []
    proof = "ERR_421 was observed in v2.1"
    opposite = "ERR_421 does not affect v2.1"
    if with_conflict:
        proof = "v2.1 observed ERR_421"
    raw = ("Unrelated maintenance notes for a different system. " * 80) + proof
    if with_conflict:
        raw += "\n" + opposite
    assert raw.index(proof) > 300
    real_gate = knowledge_base.evaluate_answer_gate
    def observe(question, items, **kw):
        gated.extend((item["id"], item["snippet"]) for item in items)
        return real_gate(question, items, **kw)
    monkeypatch.setattr(knowledge_base, "evaluate_answer_gate", observe)

    class Capture:
        async def chat_text(self, system, prompt):
            sent.append(prompt)
            return "The logs establish the relationship. [资料 1]"

    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            repo = Repository(owner="fixture", name="long", full_name="fixture/long")
            db.add(repo); db.flush()
            cfg = get_or_create_config(db, repo.id)
            cfg.retrieval_method = "fulltext"
            cfg.rerank_enabled = False
            cfg.score_threshold_enabled = False
            db.add(Document(repo_id=repo.id, source_type="knowledge_file", source_id=uuid.uuid4(),
                            title="Compatibility log", content=raw, meta={}))
            db.commit()
            answer = asyncio.run(answer_question(db, repo.id, "Does ERR_421 affect v2.1?", top_k=1, llm=Capture()))
            if with_conflict:
                assert answer["answer_gate"]["decision"] == "conflict" and not sent
                assert len(gated) == 1 and gated[0][1].splitlines() == [proof, opposite]
                return
            assert answer["answer_gate"]["decision"] == "answer" and len(sent) == 1
            assert gated == [(answer["sources"][0]["document_id"], answer["sources"][0]["snippet"])]
            assert gated[0][1] == proof and f"\n{proof}\n" in sent[0]
            assert "Unrelated maintenance" not in sent[0]
    finally:
        engine.dispose()
