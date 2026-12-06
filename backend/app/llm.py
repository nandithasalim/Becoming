from google import genai
from google.genai import types
import time

from .observe import event, llm_purpose
from .retry import retry
from .config import get_settings
import logging
from  google.genai import errors
log = logging.getLogger(__name__)      # a logger named after this file: "app.llm"
import hashlib
import math
import httpx
import re
from pydantic import BaseModel
    
def temp_should_retry(e:Exception) -> bool:
    if isinstance(e, (TimeoutError, httpx.TransportError)):  #Google’s library sends requests through httpx
        return True
    if isinstance(e, errors.APIError):
        if e.code == 429 and "PerDay" in str(e):     # daily quota used up: retrying won't help until tomorrow
            return False
        if e.code in [429, 500, 502, 503, 504]:
            return True
    return False

def server_wait(e: Exception) -> float | None:
    """For 429 (too many requests), wait as long as Google asks ("retryDelay": "37s"), up to a minute."""
    if isinstance(e, errors.APIError) and e.code == 429:
        found = re.search(r"retryDelay['\"]?\s*:\s*['\"](\d+(?:\.\d+)?)s", str(e))
        return min(float(found.group(1)) + 1, 60.0) if found else 20.0
    return None


class LLM:
    def __init__(self):
        settings = get_settings()
        self.model = settings.llm_model
        self.price_in = settings.llm_price_in_per_m
        self.price_out = settings.llm_price_out_per_m
        self.embed_model = settings.embed_model
        self.embed_dims = settings.embed_dims
        self.price_embed = settings.llm_price_embed_per_m
        self.client = genai.Client(api_key=settings.gemini_api_key, http_options=types.HttpOptions(timeout=30000,api_version="v1beta"))

    # 1. The courier: only sends the request to Google
    async def call_gemini(self, system: str, prompt: str, temperature: float, max_tokens: int, schema=None):
        extra = {}
        if schema is not None:
            extra = {"response_mime_type": "application/json", "response_schema": schema}
        return await self.client.aio.models.generate_content(
            model=self.model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system,
                temperature=temperature,
                max_output_tokens=max_tokens,
                **extra,
            ),
        )

    # 2. The shared steps, written ONCE
    def _log_call(self, kind: str, usage, started: float, **extra) -> None:
        """One JSON line per Gemini call: tokens, time, cost (+ extra fields, e.g. time to first token)."""
        tokens_in = (usage.prompt_token_count or 0) if usage else 0
        tokens_out = (usage.candidates_token_count or 0) if usage else 0
        cost = (tokens_in * self.price_in + tokens_out * self.price_out) / 1_000_000
        event(log, "llm_call", kind=kind, purpose=llm_purpose.get() or kind, model=self.model,
              in_tokens=tokens_in, out_tokens=tokens_out,
              ms=round((time.perf_counter() - started) * 1000),
              cost_usd=round(cost, 6), **extra)

    async def _ask(self, system: str, prompt: str, temperature: float, max_tokens: int, schema=None) -> str:
        started = time.perf_counter()
        response = await retry(
            self.call_gemini,
            system=system,
            prompt=prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            schema=schema,                 # None for text, a class for JSON
            should_retry=temp_should_retry,
            wait_hint=server_wait,
            max_attempts=5,
        )
        self._log_call("json" if schema else "text", response.usage_metadata, started)
        if not response.text:
            raise ValueError("No response from Gemini API")
        return response.text               # always gives back plain text

    # 3a. For chat: just the text , schema is None
    async def generate_text(self, system: str, prompt: str, temperature: float, max_tokens: int) -> str:
        return await self._ask(system, prompt, temperature, max_tokens)

    # 3b. For the profile: schema is added 
    async def generate_json_text(self, system: str, prompt: str, schema: type[BaseModel],
                                 temperature: float, max_tokens: int) -> str:
        return await self._ask(system, prompt, temperature, max_tokens, schema=schema)
    
    async def open_stream(self, system: str, prompt: str, temperature: float, max_tokens: int):
        """Start a streaming request. Returns something you can `async for` over."""
        return await self.client.aio.models.generate_content_stream(
            model=self.model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system,
                temperature=temperature,
                max_output_tokens=max_tokens,
            ),
        )

    async def stream_text(self, system: str, prompt: str, temperature: float, max_tokens: int):
        """Give Gemini's reply in small pieces, as it writes them."""
        started = time.perf_counter()
        stream = await retry(
            self.open_stream,
            system=system, prompt=prompt, temperature=temperature, max_tokens=max_tokens,
            should_retry=temp_should_retry,
            wait_hint=server_wait,
            max_attempts=5,
        )
        usage = None
        first_token_ms = None
        async for chunk in stream:
            if chunk.usage_metadata:
                usage = chunk.usage_metadata      # Google sends the token counts with the chunks
            if chunk.text:
                if first_token_ms is None:        # time to first token: how long the user waits to SEE something
                    first_token_ms = round((time.perf_counter() - started) * 1000)
                yield chunk.text                  # hand this piece out right away
        self._log_call("stream", usage, started, first_token_ms=first_token_ms)

    # ---------- embeddings (long-term memory) ----------
    async def call_embed(self, texts: list[str], task: str):
        return await self.client.aio.models.embed_content(
            model=self.embed_model,
            contents=texts,
            config=types.EmbedContentConfig(task_type=task, output_dimensionality=self.embed_dims),
        )

    async def embed(self, texts: list[str], task: str = "RETRIEVAL_DOCUMENT") -> list[list[float]]:
        """Turn texts into vectors (lists of numbers) whose closeness means 'similar meaning'.

        task: RETRIEVAL_DOCUMENT for things we store, RETRIEVAL_QUERY for the message we search with.
        Vectors are normalised to length 1, so cosine similarity is just a dot product.
        """
        started = time.perf_counter()
        response = await retry(self.call_embed, texts, task,
                               should_retry=temp_should_retry, wait_hint=server_wait, max_attempts=5)
        vectors = [unit(e.values) for e in response.embeddings]
        tokens = sum(len(t) for t in texts) // 4           # the embed API doesn't return counts: ~4 chars per token
        event(log, "llm_call", kind="embed", purpose=llm_purpose.get() or "embed", model=self.embed_model, in_tokens=tokens, out_tokens=0,
              texts=len(texts), ms=round((time.perf_counter() - started) * 1000),
              cost_usd=round(tokens * self.price_embed / 1_000_000, 6))
        return vectors


def unit(v: list[float]) -> list[float]:
    """Scale a vector to length 1 (Google asks for this when you shrink the vector size)."""
    norm = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / norm for x in v]


def fake_vector(text: str, dims: int = 256) -> list[float]:
    """For tests: a 'bag of words' vector, so texts that share words are close. Same text → same vector."""
    v = [0.0] * dims
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        if len(word) > 2:                                   # skip tiny words like "i", "is", "my"
            v[int(hashlib.md5(word.encode()).hexdigest(), 16) % dims] += 1.0
    return unit(v)


class FakeLLM:
    """A pretend LLM for tests: same methods as LLM, but never calls Google."""

    def __init__(self, reply: str = "Fake reply from the future."):
        self.replies = [reply]   # replies used in order; the last one repeats
        self.error = None        # set an exception here to pretend Gemini is down
        self.calls = []
        self.embed_calls = []    # kept apart, so tests that count chat calls don't change
        self.model = "fake"

    def _next(self, system, prompt, temperature, max_tokens) -> str:
        self.calls.append({"system": system, "prompt": prompt,
                           "temperature": temperature, "max_tokens": max_tokens})
        if self.error:
            raise self.error
        if len(self.replies) > 1:
            return self.replies.pop(0)
        return self.replies[0]

    async def generate_text(self, system: str, prompt: str, temperature: float, max_tokens: int) -> str:
        return self._next(system, prompt, temperature, max_tokens)

    async def generate_json_text(self, system: str, prompt: str, schema: type[BaseModel],
                                 temperature: float, max_tokens: int) -> str:
        return self._next(system, prompt, temperature, max_tokens)
    
    async def stream_text(self, system: str, prompt: str, temperature: float, max_tokens: int):
        text = self._next(system, prompt, temperature, max_tokens)
        for i, word in enumerate(text.split(" ")):
            yield word if i == 0 else " " + word      # one word at a time, like real streaming

    async def embed(self, texts: list[str], task: str = "RETRIEVAL_DOCUMENT") -> list[list[float]]:
        self.embed_calls.append({"texts": list(texts), "task": task})
        if self.error:
            raise self.error
        return [fake_vector(t) for t in texts]
