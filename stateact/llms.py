"""Minimal OpenAI-compatible model client.

There is one provider path: an HTTP endpoint returning the OpenAI
chat/completions or completions shape. Point it at a local vLLM server or a
remote API; the client only needs ``requests``.
"""

import os
import time

__all__ = ["LLM", "url_chat", "url_completion"]

RETRY_STATUS_CODES = {408, 409, 429, 500, 502, 503, 504}
DEFAULT_TIMEOUT = 60
DEFAULT_MAX_RETRIES = 4


def _as_list(value):
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def _post_json(url, payload, headers=None, timeout=DEFAULT_TIMEOUT,
               max_retries=DEFAULT_MAX_RETRIES):
    try:
        import requests
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise ImportError(
            "URL models need the 'requests' package (pip install requests)."
        ) from exc

    last_error = None
    for attempt in range(max_retries + 1):
        try:
            response = requests.post(
                url, json=payload, headers=headers or {}, timeout=timeout
            )
        except requests.RequestException as exc:
            last_error = exc
            if attempt == max_retries:
                raise RuntimeError(f"Request to {url} failed: {exc}") from exc
            time.sleep(min(2 ** attempt, 30))
            continue

        if response.status_code in RETRY_STATUS_CODES and attempt < max_retries:
            last_error = response
            time.sleep(min(2 ** attempt, 30))
            continue

        if response.status_code >= 400:
            raise RuntimeError(
                f"{url} returned HTTP {response.status_code}: "
                f"{response.text[:500]}"
            )

        try:
            return response.json()
        except ValueError as exc:
            raise RuntimeError(
                f"{url} returned non-JSON content: {response.text[:500]}"
            ) from exc

    raise RuntimeError(f"Request to {url} failed: {last_error}")


def _extract_text(data, mode):
    choices = data.get("choices") or []
    if choices:
        first = choices[0]
        if mode == "completion":
            text = first.get("text")
        else:
            message = first.get("message") or {}
            text = message.get("content")
            if isinstance(text, list):
                text = "".join(
                    part.get("text", "") if isinstance(part, dict) else str(part)
                    for part in text
                )
        if text is not None:
            return text

    for key in ("text", "completion", "response", "output_text"):
        if key in data:
            return data[key]

    raise RuntimeError(f"Could not find generated text in response: {data}")


def _headers(api_key, api_key_env, headers):
    request_headers = {"Content-Type": "application/json"}
    request_headers.update(headers or {})
    key = api_key or (os.environ.get(api_key_env) if api_key_env else None)
    if key:
        request_headers["Authorization"] = f"Bearer {key}"
    return request_headers


def url_chat(url, model, messages, *, temperature=0.0, stop=None,
             max_tokens=1000, api_key=None, api_key_env=None, headers=None,
             timeout=DEFAULT_TIMEOUT, max_retries=DEFAULT_MAX_RETRIES, **extra):
    """Call an OpenAI-compatible ``/chat/completions`` endpoint."""
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
    }
    if stop is not None:
        payload["stop"] = _as_list(stop)
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens
    payload.update(extra)
    return _extract_text(
        _post_json(
            url, payload, _headers(api_key, api_key_env, headers),
            timeout, max_retries,
        ),
        "chat",
    )


def url_completion(url, model, prompt, *, temperature=0.0, stop=None,
                   max_tokens=250, api_key=None, api_key_env=None,
                   headers=None, timeout=DEFAULT_TIMEOUT,
                   max_retries=DEFAULT_MAX_RETRIES, **extra):
    """Call an OpenAI-compatible legacy ``/completions`` endpoint."""
    payload = {
        "model": model,
        "prompt": prompt,
        "temperature": temperature,
    }
    if stop is not None:
        payload["stop"] = _as_list(stop)
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens
    payload.update(extra)
    return _extract_text(
        _post_json(
            url, payload, _headers(api_key, api_key_env, headers),
            timeout, max_retries,
        ),
        "completion",
    )


class LLM:
    """Call an OpenAI-compatible endpoint.

    ``url`` may be a base URL (``http://host:8000/v1``) or a full endpoint
    (``.../v1/chat/completions``). ``mode`` selects chat or legacy completion
    when the URL is a base.
    """

    def __init__(self, model, url=None, api_key=None, api_key_env=None,
                 mode="chat", temperature=0.0, max_tokens=1000, stop=None,
                 timeout=60, max_retries=4):
        self.model = model
        self.url = url or os.environ.get("STATEACT_LLM_URL")
        if not self.url:
            raise ValueError(
                "LLM needs a url=... or STATEACT_LLM_URL "
                "(either a local vLLM server or a remote OpenAI-compatible API)."
            )
        self.api_key = api_key
        self.api_key_env = api_key_env
        self.mode = mode
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.stop = stop
        self.timeout = timeout
        self.max_retries = max_retries

    @classmethod
    def from_env(cls, model, **kwargs):
        kwargs.setdefault("url", os.environ.get("STATEACT_LLM_URL"))
        kwargs.setdefault("api_key", os.environ.get("STATEACT_LLM_API_KEY"))
        kwargs.setdefault("api_key_env", os.environ.get("STATEACT_LLM_API_KEY_ENV"))
        kwargs.setdefault("mode", os.environ.get("STATEACT_LLM_MODE", "chat"))
        return cls(model=model, **kwargs)

    def _endpoint(self, mode):
        url = self.url.rstrip("/")
        if url.endswith("/chat/completions") or url.endswith("/completions"):
            return url
        suffix = "/chat/completions" if mode == "chat" else "/completions"
        return url + suffix

    def _kwargs(self, stop, max_tokens, temperature, **overrides):
        return {
            "temperature": self.temperature if temperature is None else temperature,
            "stop": self.stop if stop is None else stop,
            "max_tokens": self.max_tokens if max_tokens is None else max_tokens,
            "api_key": self.api_key,
            "api_key_env": self.api_key_env,
            "timeout": self.timeout,
            "max_retries": self.max_retries,
            **overrides,
        }

    def chat(self, messages, stop=None, max_tokens=None, temperature=None, **kwargs):
        return url_chat(
            self._endpoint("chat"), self.model, messages,
            **self._kwargs(stop, max_tokens, temperature, **kwargs),
        )

    def complete(self, prompt, stop=None, max_tokens=None, temperature=None, **kwargs):
        return url_completion(
            self._endpoint("completion"), self.model, prompt,
            **self._kwargs(stop, max_tokens, temperature, **kwargs),
        )

    def __call__(self, prompt, stop=None, mode=None):
        mode = mode or self.mode
        if mode == "chat":
            return self.chat([{"role": "user", "content": prompt}], stop=stop)
        return self.complete(prompt, stop=stop)
