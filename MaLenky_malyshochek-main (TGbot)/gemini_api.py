from __future__ import annotations

import asyncio
import base64
import json
import logging
from dataclasses import dataclass
from typing import Any

import aiohttp

from config import settings

# ── Polza.ai endpoints ──
# /v1/media is THE ONLY endpoint on Polza.ai that accepts reference images for
# Nano Banana / Gemini image models. /v2/images/generations is OpenAI-compatible
# and silently ignores any `images` field, which is exactly why the bot used to
# return a completely re-imagined subject (see the "cat" regression).
POLZA_MEDIA_CREATE_URL = "https://polza.ai/api/v1/media"
POLZA_MEDIA_STATUS_URL = "https://polza.ai/api/v1/media/{task_id}"
POLZA_CHAT_URL = "https://polza.ai/api/v1/chat/completions"
POLZA_IMAGES_URL = "https://polza.ai/api/v2/images/generations"  # text-to-image fallback only
_POLZA_POLL_INTERVAL = 4
_POLZA_POLL_MAX = 50  # 50 * 4 = 200 sec max wait

# ── Google native Gemini API (fallback / direct keys) ──
GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

# ── Public model aliases (exposed to CRM panel + /ai command) ──
# Values must match one of `settings.gemini_models` so the router can pin the call.
MODEL_ALIAS: dict[str, str] = {
    "nano2":   "gemini-3.1-flash-image-preview",  # Nano Banana 2 — fastest, cheaper
    "pro":     "gemini-3-pro-image-preview",      # Nano Banana Pro — best quality
    "classic": "gemini-2.5-flash-image",           # original Nano Banana
    # GPT-5.4 Image 2 — OpenAI multimodal image model proxied through Polza.ai.
    # Used as a manual fallback when Gemini keeps producing puffy faces /
    # phantom objects on a specific reference (different generation backbone
    # → different failure modes). The assistant can pin it from the CRM card.
    "gpt54":   "openai/gpt-5.4-image-2",
    "gpt":     "openai/gpt-5.4-image-2",
}
MODEL_DISPLAY: dict[str, str] = {
    "gemini-3.1-flash-image-preview": "Nano Banana 2 (Flash)",
    "gemini-3-pro-image-preview":    "Nano Banana Pro",
    "gemini-2.5-flash-image":        "Nano Banana (classic)",
    "openai/gpt-5.4-image-2":        "GPT-5.4 Image 2 (alt-fallback)",
}

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class GenerationResult:
    ok: bool
    image_bytes: bytes | None = None
    mime_type: str = "image/png"
    error: str | None = None
    used_model: str | None = None


class GeminiClient:
    """Supports two backends:
    1. Polza.ai (OpenAI-compat) — if API key starts with 'pza_'
    2. Google native Gemini API — standard Google keys
    """

    def __init__(self) -> None:
        self._key_index = 0
        self._lock = asyncio.Lock()

    async def _next_key(self) -> str | None:
        if not settings.gemini_api_keys:
            return None
        async with self._lock:
            key = settings.gemini_api_keys[self._key_index % len(settings.gemini_api_keys)]
            self._key_index += 1
            return key

    @staticmethod
    def _is_polza_key(key: str) -> bool:
        return key.strip().startswith("pza_")

    @classmethod
    def resolve_model(cls, alias_or_name: str | None) -> str | None:
        """Return a concrete gemini model id from an alias (nano2/pro/classic) or raw name."""
        if not alias_or_name:
            return None
        value = alias_or_name.strip().lower()
        if value in MODEL_ALIAS:
            return MODEL_ALIAS[value]
        # Accept raw model id as well (pass-through when it matches a configured one).
        for configured in settings.gemini_models:
            if configured.lower() == value:
                return configured
        return None

    @staticmethod
    def _inline_part(mime_type: str, data: bytes) -> dict[str, Any]:
        return {
            "inline_data": {
                "mime_type": mime_type,
                "data": base64.b64encode(data).decode("ascii"),
            }
        }

    @staticmethod
    def _extract_image(payload: Any) -> tuple[bytes | None, str | None]:
        if not isinstance(payload, dict):
            return None, None

        inline_data = payload.get("inlineData") or payload.get("inline_data")
        if isinstance(inline_data, dict):
            raw = inline_data.get("data")
            if isinstance(raw, str):
                try:
                    return base64.b64decode(raw), inline_data.get("mimeType") or inline_data.get("mime_type") or "image/png"
                except (ValueError, TypeError):
                    return None, None

        for key in ("candidates", "parts"):
            nested = payload.get(key)
            if isinstance(nested, list):
                for item in nested:
                    image_bytes, mime_type = GeminiClient._extract_image(item)
                    if image_bytes:
                        return image_bytes, mime_type

        for key in ("content", "candidate", "response"):
            nested = payload.get(key)
            if isinstance(nested, dict):
                image_bytes, mime_type = GeminiClient._extract_image(nested)
                if image_bytes:
                    return image_bytes, mime_type

        return None, None

    @staticmethod
    def _extract_image_from_openai(body: dict[str, Any]) -> tuple[bytes | None, str | None]:
        """Extract base64 image from OpenAI-compatible chat/completions response.

        Handles multiple response formats from different providers:
        - image_url with data: URI
        - inline_data / inlineData
        - type=image with nested image object
        - b64_image / b64_json top-level fields
        - data[] array (images/generations style)
        """
        # --- 1. Try data[] or output[] array (images/generations + media status) ---
        data_array = body.get("data") or body.get("output")
        if isinstance(data_array, list):
            for item in data_array:
                if not isinstance(item, dict):
                    continue
                # b64_json field
                b64 = item.get("b64_json") or item.get("b64_image")
                if b64:
                    try:
                        return base64.b64decode(b64), "image/png"
                    except (ValueError, TypeError):
                        continue
                # url field — data: URI or regular URL (will be downloaded later)
                url = item.get("url") or ""
                if url.startswith("data:"):
                    try:
                        header, b64data = url.split(",", 1)
                        mime = header.split(":")[1].split(";")[0] if ":" in header else "image/png"
                        return base64.b64decode(b64data), mime
                    except (ValueError, IndexError):
                        continue
                if url.startswith("http"):
                    # Store URL for async download — caller handles it
                    # We can't do async I/O here (static method), so mark it
                    item["_download_url"] = url

        # --- 2. Try choices[].message.content (chat/completions response) ---
        choices = body.get("choices") or []
        for choice in choices:
            message = choice.get("message") or {}
            content = message.get("content")

            if isinstance(content, list):
                for part in content:
                    if not isinstance(part, dict):
                        continue

                    # image_url type with data: URI
                    if part.get("type") == "image_url":
                        image_url = part.get("image_url", {})
                        url = image_url.get("url", "") if isinstance(image_url, dict) else ""
                        if url.startswith("data:"):
                            try:
                                header, b64data = url.split(",", 1)
                                mime = header.split(":")[1].split(";")[0] if ":" in header else "image/png"
                                return base64.b64decode(b64data), mime
                            except (ValueError, IndexError):
                                continue

                    # type=image with nested image object (some providers)
                    if part.get("type") == "image":
                        img = part.get("image", {})
                        if isinstance(img, dict):
                            raw = img.get("data") or img.get("b64") or img.get("b64_json")
                            if raw:
                                try:
                                    mime = img.get("mime_type") or img.get("mimeType") or img.get("format") or "image/png"
                                    if "/" not in mime:
                                        mime = f"image/{mime}"
                                    return base64.b64decode(raw), mime
                                except (ValueError, TypeError):
                                    continue

                    # inline_data / inlineData (Google-style via proxy)
                    inline_data = part.get("inline_data") or part.get("inlineData")
                    if isinstance(inline_data, dict):
                        raw = inline_data.get("data")
                        if raw:
                            try:
                                mime = inline_data.get("mimeType") or inline_data.get("mime_type") or "image/png"
                                return base64.b64decode(raw), mime
                            except (ValueError, TypeError):
                                continue

            # content is a data: URI string
            if isinstance(content, str) and content.startswith("data:image"):
                try:
                    header, b64data = content.split(",", 1)
                    mime = header.split(":")[1].split(";")[0]
                    return base64.b64decode(b64data), mime
                except (ValueError, IndexError):
                    pass

        return None, None

    def _generation_config(self, model: str) -> dict[str, Any]:
        config: dict[str, Any] = {
            "responseModalities": ["TEXT", "IMAGE"],
        }
        if model.startswith("gemini-3"):
            config["imageConfig"] = {
                "aspectRatio": settings.gemini_aspect_ratio,
                "imageSize": settings.gemini_image_size,
            }
        return config

    def _polza_model_id(self, model: str) -> str:
        """Map model name to Polza.ai model ID."""
        # Polza.ai uses google/ prefix for Gemini models
        mapping = {
            "gemini-3.1-flash-image-preview": "google/gemini-3.1-flash-image-preview",
            "gemini-3-pro-image-preview": "google/gemini-3-pro-image-preview",
            "gemini-2.5-flash-image": "google/gemini-2.5-flash-image",
            # OpenAI-backed fallback — already includes the provider prefix.
            "openai/gpt-5.4-image-2": "openai/gpt-5.4-image-2",
        }
        if model in mapping:
            return mapping[model]
        # Pass-through for any model id that already carries an explicit
        # provider prefix (e.g. ``openai/...`` or ``anthropic/...``).
        if "/" in model:
            return model
        return f"google/{model}"

    # ── Polza /v1/media (primary) ──────────────────────────────
    # This endpoint accepts BOTH prompt and input.images[] base64 refs — the only
    # Polza path that actually feeds reference photos to Nano Banana / Gemini.

    async def _polza_poll_media(self, session: aiohttp.ClientSession, task_id: str, api_key: str) -> dict[str, Any] | None:
        """Poll GET /v1/media/{id} until completed or failed."""
        url = POLZA_MEDIA_STATUS_URL.format(task_id=task_id)
        for _ in range(_POLZA_POLL_MAX):
            await asyncio.sleep(_POLZA_POLL_INTERVAL)
            async with session.get(url, headers={"Authorization": f"Bearer {api_key}"}) as resp:
                if resp.status != 200:
                    continue
                data = await resp.json()
                status = data.get("status", "")
                if status == "completed":
                    return data
                if status in {"failed", "cancelled"}:
                    logger.warning("Polza media task %s %s: %s", task_id, status, data.get("error"))
                    return None
                # keep polling on 'pending' / 'processing'
        logger.warning("Polza media task %s timed out after polling", task_id)
        return None

    async def _generate_polza(
        self,
        api_key: str,
        model: str,
        prompt: str,
        references: list[dict[str, Any]],
        timeout: aiohttp.ClientTimeout,
    ) -> GenerationResult:
        """Generate image via Polza.ai /v1/media.

        Per https://polza.ai/docs/api-reference/media/create this endpoint accepts
        an `input.images[]` array where each item is either a URL or a base64
        data URI. Reference photos are ACTUALLY forwarded to the Gemini model,
        unlike /v2/images/generations which silently drops them.

        Flow:
          1. POST /v1/media with input={prompt, images[]}
          2. If the response is already status=completed, extract the image.
          3. Otherwise Polza returns status=pending with an id — poll
             GET /v1/media/{id} every _POLZA_POLL_INTERVAL until completed/failed.
        """
        polza_model = self._polza_model_id(model)

        image_items: list[dict[str, str]] = []
        for ref in references:
            b64 = base64.b64encode(ref["data"]).decode("ascii")
            image_items.append({
                "type": "base64",
                "data": f"data:{ref['mime_type']};base64,{b64}",
            })

        input_block: dict[str, Any] = {"prompt": prompt}
        if image_items:
            input_block["images"] = image_items

        payload: dict[str, Any] = {
            "model": polza_model,
            "input": input_block,
        }

        try:
            async with aiohttp.ClientSession(timeout=timeout) as session, session.post(
                POLZA_MEDIA_CREATE_URL,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            ) as response:
                if "application/json" in response.headers.get("Content-Type", ""):
                    body = await response.json()
                else:
                    body = {"raw": await response.text()}

                if response.status >= 400:
                    error = body.get("error", {})
                    error_msg = error.get("message") if isinstance(error, dict) else str(error)
                    logger.warning(
                        "Polza /v1/media error %d (model=%s): %s",
                        response.status, polza_model, error_msg,
                    )
                    # Fall back to chat/completions (multimodal) — still better than
                    # dropping references entirely on /v2/images/generations.
                    return await self._generate_polza_chat(
                        api_key, model, prompt, references, timeout,
                    )

                status = body.get("status", "")
                if status in {"pending", "processing"} and body.get("id"):
                    logger.info(
                        "Polza media task %s is %s, polling (model=%s) …",
                        body["id"], status, polza_model,
                    )
                    completed = await self._polza_poll_media(session, body["id"], api_key)
                    if not completed:
                        return GenerationResult(
                            ok=False,
                            error="polza_generation_timeout",
                            used_model=polza_model,
                        )
                    body = completed

                if body.get("status") == "failed":
                    err = body.get("error", {})
                    err_msg = err.get("message") if isinstance(err, dict) else str(err)
                    return GenerationResult(
                        ok=False,
                        error=err_msg or "polza_generation_failed",
                        used_model=polza_model,
                    )

                # Try extraction across all known response shapes.
                image_bytes, mime_type = self._extract_image_from_openai(body)
                if not image_bytes:
                    image_bytes, mime_type = self._extract_image(body)
                if image_bytes:
                    return GenerationResult(
                        ok=True,
                        image_bytes=image_bytes,
                        mime_type=mime_type or "image/png",
                        used_model=polza_model,
                    )

                # Last resort: a provider might return an http(s) URL in data[].url
                # with no base64 payload — download it.
                for candidate in (body.get("data") or body.get("output") or []):
                    if not isinstance(candidate, dict):
                        continue
                    dl_url = candidate.get("_download_url") or candidate.get("url")
                    if isinstance(dl_url, str) and dl_url.startswith("http"):
                        async with session.get(dl_url) as img_resp:
                            if img_resp.status == 200:
                                ct = img_resp.headers.get("Content-Type", "image/png")
                                return GenerationResult(
                                    ok=True,
                                    image_bytes=await img_resp.read(),
                                    mime_type=ct.split(";")[0],
                                    used_model=polza_model,
                                )

                logger.warning(
                    "Polza /v1/media returned 200 but no image (model=%s). "
                    "Keys: %s, preview: %.500s",
                    polza_model,
                    list(body.keys()),
                    json.dumps(body, ensure_ascii=False, default=str)[:500],
                )
                # Try the chat fallback as a second chance (some providers route
                # image output exclusively through chat/completions).
                return await self._generate_polza_chat(
                    api_key, model, prompt, references, timeout,
                )

        except aiohttp.ClientError as exc:
            return GenerationResult(ok=False, error=str(exc), used_model=polza_model)

    # ── Polza chat/completions fallback ─────────────────────────

    async def _generate_polza_chat(
        self,
        api_key: str,
        model: str,
        prompt: str,
        references: list[dict[str, Any]],
        timeout: aiohttp.ClientTimeout,
    ) -> GenerationResult:
        """Fallback: try Polza chat/completions with modalities=[text,image]."""
        polza_model = self._polza_model_id(model)

        content_parts: list[dict[str, Any]] = []
        for ref in references:
            b64 = base64.b64encode(ref["data"]).decode("ascii")
            data_uri = f"data:{ref['mime_type']};base64,{b64}"
            content_parts.append({
                "type": "image_url",
                "image_url": {"url": data_uri, "detail": "high"},
            })
        content_parts.append({"type": "text", "text": prompt})

        payload: dict[str, Any] = {
            "model": polza_model,
            "messages": [{"role": "user", "content": content_parts}],
            "modalities": ["text", "image"],
            "max_tokens": 4096,
        }

        try:
            async with aiohttp.ClientSession(timeout=timeout) as session, session.post(
                POLZA_CHAT_URL,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            ) as response:
                if "application/json" in response.headers.get("Content-Type", ""):
                    body = await response.json()
                else:
                    body = {"raw": await response.text()}

                if response.status >= 400:
                    error = body.get("error", {})
                    error_msg = error.get("message") if isinstance(error, dict) else str(error)
                    return GenerationResult(
                        ok=False,
                        error=error_msg or f"polza_http_{response.status}",
                        used_model=polza_model,
                    )

                image_bytes, mime_type = self._extract_image_from_openai(body)
                if not image_bytes:
                    image_bytes, mime_type = self._extract_image(body)

                if image_bytes:
                    return GenerationResult(
                        ok=True,
                        image_bytes=image_bytes,
                        mime_type=mime_type or "image/png",
                        used_model=polza_model,
                    )

                logger.warning(
                    "Polza chat fallback returned 200 but no image (model=%s). "
                    "Keys: %s, preview: %.500s",
                    polza_model,
                    list(body.keys()),
                    json.dumps(body, ensure_ascii=False, default=str)[:500],
                )
                return GenerationResult(
                    ok=False,
                    error="polza_empty_image_response",
                    used_model=polza_model,
                )

        except aiohttp.ClientError as exc:
            return GenerationResult(ok=False, error=str(exc), used_model=polza_model)

    async def _generate_google(
        self,
        api_key: str,
        model: str,
        prompt: str,
        references: list[dict[str, Any]],
        timeout: aiohttp.ClientTimeout,
    ) -> GenerationResult:
        """Generate image using Google native Gemini API."""
        contents = [
            {
                "parts": [
                    self._inline_part(item["mime_type"], item["data"])
                    for item in references
                ] + [{"text": prompt}]
            }
        ]

        try:
            async with aiohttp.ClientSession(timeout=timeout) as session, session.post(
                GEMINI_API_URL.format(model=model),
                headers={
                    "x-goog-api-key": api_key,
                    "Content-Type": "application/json",
                },
                json={
                    "contents": contents,
                    "generationConfig": self._generation_config(model),
                },
            ) as response:
                if "application/json" in response.headers.get("Content-Type", ""):
                    body = await response.json()
                else:
                    body = {"raw": await response.text()}

                if response.status >= 400:
                    error_payload = body.get("error", {})
                    return GenerationResult(
                        ok=False,
                        error=error_payload.get("message") or f"http_{response.status}",
                        used_model=model,
                    )

                image_bytes, mime_type = self._extract_image(body)
                if image_bytes:
                    return GenerationResult(
                        ok=True,
                        image_bytes=image_bytes,
                        mime_type=mime_type or "image/png",
                        used_model=model,
                    )

                return GenerationResult(
                    ok=False,
                    error="gemini_empty_image_response",
                    used_model=model,
                )

        except aiohttp.ClientError as exc:
            return GenerationResult(ok=False, error=str(exc), used_model=model)

    async def generate(
        self,
        prompt: str,
        references: list[dict[str, Any]],
        *,
        model_preference: str | None = None,
        disabled_models: set[str] | None = None,
    ) -> GenerationResult:
        """Run image generation with automatic model/key rotation.

        `model_preference` — alias (``nano2``/``pro``/``classic``) or concrete
        model id. When set, the router pins generation to just that model and
        does NOT fall through the whole list.

        `disabled_models` — set of concrete model ids that should be skipped
        (wired from the CRM toggles: e.g. "Nano Banana 2 OFF").
        """
        if not settings.gemini_api_keys:
            return GenerationResult(ok=False, error="gemini_keys_missing")

        timeout = aiohttp.ClientTimeout(total=settings.gemini_timeout_sec)
        last_error = "gemini_generation_failed"
        empty_response_count = 0
        disabled = {m.lower() for m in (disabled_models or set())}

        forced_model = self.resolve_model(model_preference) if model_preference else None
        candidate_models: tuple[str, ...]
        if forced_model:
            candidate_models = (forced_model,)
        else:
            candidate_models = tuple(
                m for m in settings.gemini_models if m.lower() not in disabled
            ) or settings.gemini_models

        if not candidate_models:
            return GenerationResult(ok=False, error="gemini_all_models_disabled")

        for model in candidate_models:
            if not forced_model and model.lower() in disabled:
                continue
            for _ in settings.gemini_api_keys:
                api_key = await self._next_key()
                if not api_key:
                    continue

                if self._is_polza_key(api_key):
                    result = await self._generate_polza(api_key, model, prompt, references, timeout)
                else:
                    result = await self._generate_google(api_key, model, prompt, references, timeout)

                if result.ok:
                    logger.info(
                        "Image generated via %s (model=%s, refs=%d, prompt_len=%d)",
                        "polza" if self._is_polza_key(api_key) else "google",
                        result.used_model,
                        len(references),
                        len(prompt or ""),
                    )
                    return result

                last_error = result.error or last_error
                logger.warning("Generation failed for model %s: %s", model, result.error)

                # Stop burning credits if the provider consistently returns no image
                if result.error in ("polza_empty_image_response", "gemini_empty_image_response"):
                    empty_response_count += 1
                    if empty_response_count >= 3:
                        logger.error(
                            "Stopping retries: %d consecutive empty image responses.",
                            empty_response_count,
                        )
                        return GenerationResult(ok=False, error=last_error)

        return GenerationResult(ok=False, error=last_error)


gemini_client = GeminiClient()
