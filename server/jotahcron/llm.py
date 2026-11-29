from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from typing import Any, AsyncIterator

import httpx

from .config import Config

CLOUD_RETRY_AFTER_S = 120.0
MODEL_LIST_TTL_S = 30.0


class LLMError(RuntimeError):
    pass


class LLMUnavailable(LLMError):
    pass


@dataclass
class ModelInfo:
    name: str
    size_bytes: int = 0
    parameter_size: str = ""
    family: str = ""
    capabilities: list[str] = field(default_factory=list)
    is_cloud: bool = False

    @property
    def is_chat(self) -> bool:
        return "completion" in self.capabilities

    @property
    def is_embedding(self) -> bool:
        return "embedding" in self.capabilities and "completion" not in self.capabilities

    @property
    def size_gb(self) -> float:
        return self.size_bytes / 1e9

    def to_dict(self) -> dict:
        d = asdict(self)
        d["size_gb"] = round(self.size_gb, 2)
        return d


def is_cloud_name(name: str) -> bool:
    return name.rsplit(":", 1)[-1].endswith("cloud")


def parse_json_loose(text: str) -> dict:
    text = text.strip()
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise LLMError(f"El modelo no devolvió JSON: {text[:160]!r}")
        try:
            value = json.loads(text[start : end + 1])
        except json.JSONDecodeError as exc:
            raise LLMError(f"JSON inválido del modelo: {text[:160]!r}") from exc
    if not isinstance(value, dict):
        raise LLMError("El modelo devolvió JSON que no es un objeto")
    return value


class OllamaClient:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        llm = cfg.section("llm")
        self.base_url = str(llm.get("base_url", "http://127.0.0.1:11434")).rstrip("/")
        timeout = httpx.Timeout(connect=5.0, read=float(llm.get("request_timeout_s", 180)), write=30.0, pool=10.0)
        self._http = httpx.AsyncClient(base_url=self.base_url, timeout=timeout)
        self._models: list[ModelInfo] = []
        self._models_at = 0.0
        self._caps: dict[str, list[str]] = {}
        self._cloud_failed_at = -1e9
        self.last_stats: dict[str, Any] = {}
        self.last_fallback: str | None = None

    async def aclose(self) -> None:
        await self._http.aclose()


    async def _post(self, path: str, payload: dict) -> dict:
        try:
            r = await self._http.post(path, json=payload)
        except httpx.ConnectError as exc:
            raise LLMUnavailable(f"No pude conectar con Ollama en {self.base_url}") from exc
        except httpx.TimeoutException as exc:
            raise LLMError(f"Ollama tardó demasiado en responder ({path})") from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"Error de red hablando con Ollama: {exc}") from exc
        if r.status_code != 200:
            raise LLMError(self._error_text(r.text, r.status_code))
        return r.json()

    @staticmethod
    def _error_text(body: str, status: int) -> str:
        try:
            return str(json.loads(body).get("error") or body)[:400]
        except (json.JSONDecodeError, AttributeError):
            return f"HTTP {status}: {body[:300]}"

    async def version(self) -> str | None:
        try:
            r = await self._http.get("/api/version", timeout=3.0)
            return r.json().get("version") if r.status_code == 200 else None
        except httpx.HTTPError:
            return None

    async def _capabilities(self, name: str) -> list[str]:
        if name not in self._caps:
            try:
                self._caps[name] = list((await self._post("/api/show", {"model": name})).get("capabilities") or [])
            except LLMError:
                self._caps[name] = []
            if not self._caps[name]:
                self._caps[name] = ["embedding"] if "embed" in name.lower() else ["completion"]
        return self._caps[name]

    async def list_models(self, refresh: bool = False) -> list[ModelInfo]:
        if self._models and not refresh and time.monotonic() - self._models_at < MODEL_LIST_TTL_S:
            return self._models
        try:
            r = await self._http.get("/api/tags", timeout=5.0)
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise LLMUnavailable(f"No pude conectar con Ollama en {self.base_url}") from exc
        models: list[ModelInfo] = []
        for m in r.json().get("models", []):
            name = m.get("name") or m.get("model") or ""
            if not name:
                continue
            details = m.get("details") or {}
            models.append(
                ModelInfo(
                    name=name,
                    size_bytes=int(m.get("size") or 0),
                    parameter_size=str(details.get("parameter_size") or ""),
                    family=str(details.get("family") or ""),
                    capabilities=await self._capabilities(name),
                    is_cloud=is_cloud_name(name) or bool(m.get("remote_host") or m.get("remote_model")),
                )
            )
        self._models, self._models_at = models, time.monotonic()
        return models


    def _cloud_allowed(self) -> bool:
        return time.monotonic() - self._cloud_failed_at > CLOUD_RETRY_AFTER_S

    async def resolve(self, role: str = "chat", *, refresh: bool = False) -> str:
        llm = self.cfg.section("llm")
        if role == "embed":
            return str(llm.get("embed_model") or "embeddinggemma")
        if role == "vision":
            return await self._resolve_vision(refresh)
        wanted = str(llm.get(f"{role}_model") or "auto")
        if wanted != "auto" and not (is_cloud_name(wanted) and not self._cloud_allowed()):
            return wanted
        cloud = str(llm.get("cloud_model") or "")
        if wanted == "auto" and llm.get("prefer_cloud") and cloud and self._cloud_allowed():
            return cloud
        return await self._auto_local(role, refresh)

    async def _auto_local(self, role: str, refresh: bool = False) -> str:
        llm = self.cfg.section("llm")
        models = await self.list_models(refresh)
        local = [m for m in models if m.is_chat and not m.is_cloud]
        if not local:
            raise LLMError("No hay ningún modelo de chat local en Ollama. Ejecuta: ollama pull gemma4:e2b-it-q4_K_M")
        lo, hi = float(llm.get("auto_min_gb", 0.5)), float(llm.get("auto_max_gb", 7.0))
        fitting = sorted([m for m in local if lo <= m.size_gb <= hi] or local, key=lambda m: m.size_bytes)
        profile = "quality" if role == "memory" else str(llm.get("chat_profile") or "fast")
        return fitting[0].name if profile == "fast" else fitting[-1].name

    async def _resolve_vision(self, refresh: bool = False) -> str:
        wanted = str(self.cfg.get("vision.model") or "auto").strip() or "auto"
        models = await self.list_models(refresh)
        cloud = {m.name for m in models if m.is_cloud}
        if wanted != "auto":
            if is_cloud_name(wanted) or wanted in cloud:
                raise LLMError(f"La cámara nunca usa un modelo en la nube ({wanted}): elige uno local.")
            if not any(m.name in (wanted, f"{wanted}:latest") for m in models):
                raise LLMError(f"{wanted} no está instalado en Ollama.")
            if "vision" not in await self._capabilities(wanted):
                raise LLMError(f"{wanted} no entiende imágenes: elige un modelo con visión.")
            return wanted
        seeing = [m for m in models if m.is_chat and not m.is_cloud and "vision" in m.capabilities]
        if not seeing:
            raise LLMError("Ningún modelo local de Ollama entiende imágenes. Instala uno, por ejemplo: "
                           "ollama pull gemma4:e2b-it-q4_K_M")
        chat = str(self.cfg.get("llm.chat_model") or "auto")
        try:
            chat = await self._auto_local("chat") if chat == "auto" or is_cloud_name(chat) or chat in cloud else chat
        except LLMError:
            chat = ""
        if any(m.name == chat for m in seeing):
            return chat
        return min(seeing, key=lambda m: m.size_bytes).name


    async def _payload(self, name: str, messages: list[dict], *, stream: bool, temperature: float | None,
                       num_predict: int | None, fmt: Any, stop: list[str] | None) -> dict:
        llm = self.cfg.section("llm")
        options: dict[str, Any] = {
            "num_ctx": int(llm.get("num_ctx", 4096)),
            "temperature": float(llm.get("temperature", 0.7) if temperature is None else temperature),
        }
        if num_predict is not None:
            options["num_predict"] = int(num_predict)
        if stop:
            options["stop"] = stop
        payload: dict[str, Any] = {
            "model": name,
            "messages": messages,
            "stream": stream,
            "keep_alive": llm.get("keep_alive", "30m"),
            "options": options,
        }
        if fmt is not None:
            payload["format"] = fmt
        if "thinking" in await self._capabilities(name):
            payload["think"] = False
        return payload

    @staticmethod
    def _refuse_cloud_images(name: str, messages: list[dict]) -> None:
        if is_cloud_name(name) and any(m.get("images") for m in messages):
            raise LLMError(f"No envío imágenes de la cámara a un modelo en la nube ({name}).")

    async def _stream(self, name: str, messages: list[dict], **kw: Any) -> AsyncIterator[str]:
        self._refuse_cloud_images(name, messages)
        payload = await self._payload(name, messages, stream=True, **kw)
        started = time.monotonic()
        first_at: float | None = None
        try:
            async with self._http.stream("POST", "/api/chat", json=payload) as r:
                if r.status_code != 200:
                    body = (await r.aread()).decode("utf-8", "replace")
                    raise LLMError(self._error_text(body, r.status_code))
                async for line in r.aiter_lines():
                    if not line.strip():
                        continue
                    obj = json.loads(line)
                    if obj.get("error"):
                        raise LLMError(str(obj["error"])[:400])
                    piece = (obj.get("message") or {}).get("content") or ""
                    if piece:
                        if first_at is None:
                            first_at = time.monotonic()
                        yield piece
                    if obj.get("done"):
                        self.last_stats = {
                            "model": name,
                            "first_token_ms": round(((first_at or time.monotonic()) - started) * 1000),
                            "total_ms": round((time.monotonic() - started) * 1000),
                            "prompt_tokens": obj.get("prompt_eval_count"),
                            "cached_tokens": obj.get("prompt_eval_cached_count"),
                            "prompt_ms": round((obj.get("prompt_eval_duration") or 0) / 1e6),
                            "output_tokens": obj.get("eval_count"),
                            "output_ms": round((obj.get("eval_duration") or 0) / 1e6),
                            "load_ms": round((obj.get("load_duration") or 0) / 1e6),
                        }
        except httpx.ConnectError as exc:
            raise LLMUnavailable(f"No pude conectar con Ollama en {self.base_url}") from exc
        except httpx.TimeoutException as exc:
            raise LLMError("Ollama tardó demasiado en responder") from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"Se cortó la conexión con Ollama: {exc}") from exc

    async def chat_stream(self, messages: list[dict], *, role: str = "chat", model: str | None = None,
                          temperature: float | None = None, num_predict: int | None = None,
                          format: Any = None, stop: list[str] | None = None) -> AsyncIterator[str]:
        kw = dict(temperature=temperature, num_predict=num_predict, fmt=format, stop=stop)
        name = model or await self.resolve(role)
        self._refuse_cloud_images(name, messages)
        self.last_fallback = None
        produced = False
        try:
            async for piece in self._stream(name, messages, **kw):
                produced = True
                yield piece
            return
        except LLMUnavailable:
            raise
        except LLMError as exc:
            if produced or not is_cloud_name(name):
                raise
            self._cloud_failed_at = time.monotonic()
            fallback = await self.resolve(role)
            if is_cloud_name(fallback):
                raise
            self.last_fallback = str(exc)
        async for piece in self._stream(fallback, messages, **kw):
            yield piece

    async def chat(self, messages: list[dict], **kw: Any) -> str:
        return "".join([piece async for piece in self.chat_stream(messages, **kw)])

    async def chat_json(self, messages: list[dict], schema: dict, *, role: str = "memory", model: str | None = None,
                        temperature: float = 0.0, num_predict: int = 512) -> dict:
        text = await self.chat(messages, role=role, model=model, temperature=temperature,
                               num_predict=num_predict, format=schema)
        return parse_json_loose(text)

    async def warmup(self, role: str = "chat", messages: list[dict] | None = None) -> bool:
        try:
            await self.chat(messages or [{"role": "user", "content": "hola"}], role=role, num_predict=1)
            return True
        except LLMError:
            return False

    async def unload(self, name: str) -> bool:
        try:
            await self._post("/api/generate", {"model": name, "keep_alive": 0})
            return True
        except LLMError:
            return False


    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        llm = self.cfg.section("llm")
        data = await self._post("/api/embed", {
            "model": await self.resolve("embed"),
            "input": [t[:2000] for t in texts],
            "truncate": True,
            "keep_alive": llm.get("keep_alive", "30m"),
        })
        vectors = data.get("embeddings") or []
        if len(vectors) != len(texts):
            raise LLMError("Ollama devolvió un número inesperado de embeddings")
        return vectors


    async def status(self) -> dict:
        version = await self.version()
        out: dict[str, Any] = {"ok": version is not None, "version": version, "base_url": self.base_url,
                               "chat": None, "memory": None, "embed": None, "models": [], "error": None}
        if version is None:
            out["error"] = f"Ollama no responde en {self.base_url}"
            return out
        try:
            out["models"] = [m.to_dict() for m in await self.list_models(refresh=True)]
            out["chat"] = await self.resolve("chat")
            out["memory"] = await self.resolve("memory")
            out["embed"] = await self.resolve("embed")
        except LLMError as exc:
            out["ok"], out["error"] = False, str(exc)
        return out
