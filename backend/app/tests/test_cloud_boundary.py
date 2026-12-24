import httpx
import pytest
from app.core.config import settings
from app.services.rag.embeddings import embed_texts

@pytest.fixture
def cloud(monkeypatch):
    for k,v in dict(embedding_provider="dashscope",embedding_model="text-embedding-v4",embedding_dimensions=2,
                    llm_api_key="fake-chat-only",dashscope_api_key="fake-vector-only",
                    dashscope_embedding_base_url="https://unit.invalid/v1").items():
        monkeypatch.setattr(settings,k,v)

def test_remote_batches_and_order(cloud,monkeypatch):
    sizes=[]
    def fake(self,url,*,headers,json):
        assert url=="https://unit.invalid/v1/embeddings" and headers["Authorization"]=="Bearer fake-vector-only"
        texts=json["input"]; sizes.append(len(texts))
        rows=[{"index":i,"embedding":[float(t),1]} for i,t in enumerate(texts)]
        return httpx.Response(200,json={"data":rows[::-1]},request=httpx.Request("POST",url))
    monkeypatch.setattr(httpx.Client,"post",fake)
    assert embed_texts([str(i) for i in range(21)])==[[float(i),1] for i in range(21)]
    assert sizes==[10,10,1]

def test_dashscope_missing_key_no_chat_fallback(cloud,monkeypatch):
    monkeypatch.setattr(settings,"dashscope_api_key",None)
    monkeypatch.setattr(httpx.Client,"post",lambda *a,**k: pytest.fail("unexpected external request"))
    with pytest.raises(RuntimeError,match="DASHSCOPE_API_KEY"):embed_texts(["x"])

@pytest.mark.parametrize("rows,error",[([{"index":1,"embedding":[0,1]}],"indices"),
    ([{"index":0,"embedding":[1]}],"dimensions")])
def test_malformed_vectors_rejected(cloud,monkeypatch,rows,error):
    monkeypatch.setattr(httpx.Client,"post",lambda self,url,**kw:httpx.Response(200,json={"data":rows},request=httpx.Request("POST",url)))
    with pytest.raises(ValueError,match=error):embed_texts(["x"])
