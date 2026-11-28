import json
import statistics
import time

import httpx
import pytest

from jotahcron.config import load_config
from jotahcron.llm import OllamaClient
from jotahcron.memory import build_memory
from jotahcron.memory.textutil import fold

pytestmark = [pytest.mark.ollama, pytest.mark.slow]


def _installed() -> set[str] | None:
    base = load_config(persist=False).get("llm.base_url")
    try:
        models = httpx.get(f"{base}/api/tags", timeout=2.0).json()["models"]
    except (httpx.HTTPError, ValueError, KeyError):
        return None
    names = {m["name"] for m in models}
    return names | {n.removesuffix(":latest") for n in names}


INSTALLED = _installed()


def need(*models):
    if INSTALLED is None:
        pytest.skip("Ollama no responde")
    missing = [m for m in models if m not in INSTALLED]
    if missing:
        pytest.skip(f"faltan modelos en Ollama: {missing}")


@pytest.fixture
async def real(tmp_path):
    cfg = load_config(persist=False)
    cfg.patch({"memory": {"kb_dir": str(tmp_path / "kb")}, "persona": {"name": "Alma"}})
    llm = OllamaClient(cfg)
    yield cfg, llm, build_memory(cfg, llm)
    await llm.aclose()


def kb_hits(root, *needles):
    hits = []
    for path in root.rglob("*"):
        if path.is_file():
            content = fold(path.read_bytes().decode("utf-8", "ignore"))
            hits += [(path.name, n) for n in needles if fold(n) in content]
    return hits


CONVERSATION = [
    ("user", "hola, me llamo Mario"),
    ("assistant", "¡Hola, Mario! Encantada. ¿Qué tal tu día?"),
    ("user", "bien, aunque cansado. Trabajo de enfermero en el hospital y hoy tuve turno de noche"),
    ("assistant", "Uf, qué duro. ¿Tienes a alguien que te ayude en casa?"),
    ("user", "sí, vivo con mi hermana Ana y mi perro Toby"),
    ("assistant", "¡Qué bonito! A mí me encantan los gatos."),
    ("user", "y me encanta el café sin azúcar, lo tomo todas las mañanas"),
    ("assistant", "Un buen café siempre ayuda."),
]


@pytest.mark.parametrize("model, min_markers", [("gemma3:4b", 3), ("gemma3:1b", 1)])
async def test_consolidate_with_real_model(real, model, min_markers):
    need(model, "embeddinggemma")
    cfg, llm, mem = real
    cfg.patch({"llm": {"memory_model": model}})
    pid = mem.get_or_create_person("Mario").id
    for role, text in CONVERSATION:
        await mem.log_turn(pid, role, text)
    await llm.warmup("memory")
    started = time.perf_counter()
    added = await mem.consolidate(pid)
    seconds = time.perf_counter() - started
    texts = [m.text for m in mem.list_memories(pid)]
    print(f"\n[{model}] consolidate 1 batch of 8 turns: {seconds:.1f} s -> {texts}")
    joined = fold(" ".join(texts))
    markers = [m for m in ("enfermer", "ana", "toby", "cafe") if m in joined]
    assert len(markers) >= min_markers, texts
    assert "gato" not in joined and "alma" not in joined
    user_ids = {t.id for t in mem.recent_turns(pid) if t.role == "user"}
    for memory in added:
        assert memory.source_turns and set(memory.source_turns) <= user_ids
        assert memory.text.endswith(".") and "?" not in memory.text


async def test_recall_with_real_embeddings_is_fast(real):
    need("embeddinggemma")
    cfg, llm, mem = real
    pid = mem.get_or_create_person("Ana").id
    folder = cfg.path("memory.kb_dir") / "people" / pid
    topics = ["el cine", "la cocina", "el ajedrez", "la jardinería", "el ciclismo", "la pintura", "la historia",
              "los videojuegos", "la astronomía", "el teatro", "la natación", "la fotografía"]
    lines = [f"- Le interesa {topics[i % len(topics)]} desde hace {i % 9 + 2} años, sobre todo el tema {i}."
             for i in range(150)]
    lines.insert(77, "- Su perro se llama Toby.")
    (folder / "memories.md").write_text("# Recuerdos de Ana\n\n## Gustos\n\n" + "\n".join(lines) + "\n", "utf-8")
    turns = [{"id": f"20261101-{10 + i // 60:02d}{i % 60:02d}00-000", "ts": f"2026-11-01T{10 + i // 60:02d}:{i % 60:02d}:00",
              "role": "user", "text": f"hoy hablé con mi vecino sobre {topics[i % len(topics)]} y el detalle {i}"}
             for i in range(150)]
    (folder / "turns").mkdir()
    (folder / "turns" / "2026-11-01.jsonl").write_text("".join(json.dumps(t) + "\n" for t in turns), "utf-8")
    (folder / "state.json").write_text(json.dumps({"cursor": turns[-1]["id"]}), "utf-8")
    started = time.perf_counter()
    await mem.consolidate(pid)
    warm_s = time.perf_counter() - started
    queries = ["¿cómo se llama mi mascota?", "¿qué me gusta del cine?", "cuéntame algo de astronomía",
               "¿te acuerdas de mi vecino?", "¿qué deporte me gusta?", "¿cómo se llama mi perro?"]
    await mem.recall(pid, queries[0])
    timings, results = [], {}
    for q in queries:
        t0 = time.perf_counter()
        results[q] = await mem.recall(pid, q)
        timings.append((time.perf_counter() - t0) * 1000)
    median = statistics.median(timings)
    print(f"\n[recall] 301 items, warm-up {warm_s:.1f} s, recall ms: {[round(t) for t in timings]} median {median:.0f}")
    assert results["¿cómo se llama mi mascota?"][0] == "Su perro se llama Toby."
    assert results["¿cómo se llama mi perro?"][0] == "Su perro se llama Toby."
    assert any("vecino" in line for line in results["¿te acuerdas de mi vecino?"])
    assert median < 300


async def test_forget_topic_with_real_models(real):
    need("gemma3:4b", "embeddinggemma")
    cfg, llm, mem = real
    cfg.patch({"llm": {"memory_model": "gemma3:4b"}})
    pid = mem.get_or_create_person("Ana").id
    for text, category in [("Tiene diabetes tipo 2.", "salud"), ("Se inyecta insulina por las mañanas.", "salud"),
                           ("Le gusta el café sin azúcar.", "gustos"), ("Su hermana se llama Lucía.", "familia"),
                           ("Juega fútbol los sábados.", "rutina"), ("Trabaja como profesora de historia.", "trabajo")]:
        await mem.add_memory(pid, text, category)
    for role, text in [("user", "me diagnosticaron diabetes el año pasado"), ("assistant", "¿Cómo llevas la diabetes?"),
                       ("user", "bien, ya me acostumbré a controlarme el azúcar"), ("assistant", "Me alegro mucho."),
                       ("user", "el sábado jugamos fútbol con mi hermana"), ("assistant", "¡Qué divertido!")]:
        await mem.log_turn(pid, role, text)
    await llm.warmup("memory")
    started = time.perf_counter()
    result = await mem.forget(pid, "olvida que tengo diabetes")
    seconds = time.perf_counter() - started
    remaining = [m.text for m in mem.list_memories(pid)]
    print(f"\n[forget topic] {seconds:.1f} s, {result.forgotten_memories} memories, {result.forgotten_turns} turns; "
          f"remaining: {remaining}; turns: {[t.text for t in mem.recent_turns(pid)]}")
    assert result.handled and result.scope == "topic"
    assert kb_hits(cfg.path("memory.kb_dir"), "diabetes") == []
    assert {"Le gusta el café sin azúcar.", "Su hermana se llama Lucía.", "Juega fútbol los sábados."} <= set(remaining)
    assert "diabetes" not in fold(result.spoken_reply)
