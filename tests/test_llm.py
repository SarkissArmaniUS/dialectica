from types import SimpleNamespace

from dialectica import llm


class FakeModels:
    def __init__(self, resp):
        self.resp, self.calls = resp, []

    def generate_content(self, **kw):
        self.calls.append(kw)
        return self.resp


def _resp(text, finish="STOP", block=None):
    cand = SimpleNamespace(finish_reason=SimpleNamespace(name=finish))
    return SimpleNamespace(text=text, candidates=[cand], prompt_feedback=SimpleNamespace(block_reason=block),
                           model_version="gemini-test",
                           usage_metadata=SimpleNamespace(prompt_token_count=3, candidates_token_count=2))


def test_gemini_structured_and_roles(monkeypatch):
    fake = FakeModels(_resp('{"intent": "drift"}'))
    monkeypatch.setattr(llm, "_gemini", SimpleNamespace(models=fake))
    parsed, reply = llm.structured("hi", {"type": "object"}, provider="gemini")
    assert parsed == {"intent": "drift"} and reply.model == "gemini-test"
    llm.chat([{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"},
              {"role": "user", "content": "c"}], provider="gemini")
    roles = [c.role for c in fake.calls[-1]["contents"]]
    assert roles == ["user", "model", "user"]


def test_gemini_safety_block_is_refusal(monkeypatch):
    monkeypatch.setattr(llm, "_gemini", SimpleNamespace(models=FakeModels(_resp(None, finish="SAFETY"))))
    reply = llm.chat([{"role": "user", "content": "x"}], provider="gemini")
    assert reply.refused_by_api and reply.stop_reason == "refusal"


def test_auto_provider(monkeypatch):
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    assert llm.resolve_provider("auto") == "gemini"
    monkeypatch.delenv("GEMINI_API_KEY")
    assert llm.resolve_provider("auto") == "anthropic"


def test_gemini_server_error_is_provider_error(monkeypatch):
    import pytest
    from google.genai import errors

    class Busy:
        def generate_content(self, **kw):
            raise errors.ServerError(503, {"error": {"code": 503, "message": "busy", "status": "UNAVAILABLE"}})

    monkeypatch.setattr(llm, "_gemini", SimpleNamespace(models=Busy()))
    with pytest.raises(llm.ProviderError):
        llm.chat([{"role": "user", "content": "x"}], provider="gemini")
