import httpx
import pytest

from fakes import FakeMemory, FakeSocket, FakeTTS, make_config
from jotahcron.hub import Hub
from jotahcron.llm import OllamaClient
from jotahcron.session import Session

MODEL = "gemma3:1b"


def _model_installed() -> bool:
    try:
        tags = httpx.get("http://127.0.0.1:11434/api/tags", timeout=3).json()
    except (httpx.HTTPError, ValueError):
        return False
    return any(m.get("name") == MODEL for m in tags.get("models", []))


pytestmark = [pytest.mark.ollama, pytest.mark.skipif(not _model_installed(), reason=f"needs Ollama with {MODEL}")]


async def test_real_turns_are_clean_and_reuse_the_prompt_cache():
    cfg = make_config({"llm": {"chat_model": MODEL}})
    llm = OllamaClient(cfg)
    hub = Hub()
    panel = FakeSocket()
    hub.add(panel, "panel")
    session = Session(cfg, hub, llm, FakeMemory(recall=["Tiene un perro llamado Toby."]), tts=FakeTTS())
    session.start()
    try:
        assert await session.prime()
        replies = [(await session.chat(text)) for text in ("Hola, ¿cómo estás?", "¿Te acuerdas de mi perro?")]
        await session.schedule_prime()
        reply, _, error = await session.chat("Cuéntame algo breve.")
    finally:
        await session.stop()
        await llm.aclose()

    for text, _, err in replies + [(reply, None, error)]:
        assert err is None and text.strip()
        assert "contexto" not in text.lower() and "<" not in text and "Ahora:" not in text
    metrics = panel.messages("metrics")
    assert len(metrics) == 3 and all(m["model"] == MODEL for m in metrics)
    last = metrics[-1]
    assert last["prompt_ms"] <= last["prompt_tokens"] * 8, last
