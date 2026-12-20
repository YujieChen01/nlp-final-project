"""Direct Chat Completions transport with no implicit retries.

MODEL_PROVIDER selects siliconflow (default) or deepseek.
"""

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_MODEL = "deepseek-ai/DeepSeek-V4-Flash"
DEEPSEEK_MODEL = "deepseek-chat"
_ENV_KEYS = frozenset({
    "SILICONFLOW_API_KEY", "SILICONFLOW_MODEL",
    "DEEPSEEK_API_KEY", "DEEPSEEK_MODEL", "MODEL_PROVIDER",
})


def load_local_env():
    path = Path(__file__).resolve().parents[1] / ".env"
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, separator, value = line.partition("=")
            if separator and key.strip() in _ENV_KEYS:
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


@dataclass(frozen=True)
class Completion:
    message: Dict[str, Any]
    usage: Optional[Dict[str, Any]] = None


class ModelError(Exception):
    """Raise when a request fails or returns an unusable response."""


class _ChatCompletions:
    provider = "provider"
    endpoint = ""
    key_env = ""
    default_model = ""
    thinking_field = False

    def __init__(self, model: str, timeout: float = 60.0):
        self.model = model
        self.timeout = timeout
        self._key = os.environ.get(self.key_env, "").strip()
        if not self._key or self._key == "replace_with_your_siliconflow_key":
            raise ValueError(f"Set {self.key_env} in project/.env or the environment before running live evaluation.")

    def _body(self, messages, tools, max_tokens):
        body = {
            "model": self.model, "messages": messages, "tools": tools,
            "tool_choice": "auto", "temperature": 0, "stream": False,
            "max_tokens": max_tokens,
        }
        if self.thinking_field:
            body["enable_thinking"] = False
        return body

    def complete(self, messages, tools, max_tokens: int) -> Completion:
        request = Request(
            self.endpoint, data=json.dumps(self._body(messages, tools, max_tokens)).encode("utf-8"),
            headers={"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout) as reply:
                payload = json.load(reply)
        except HTTPError as exc:
            raise ModelError(f"{self.provider} HTTP {exc.code}") from None
        except (URLError, OSError):
            raise ModelError(f"{self.provider} connection failed or timed out") from None
        except (ValueError, UnicodeError):
            raise ModelError(f"{self.provider} returned invalid JSON") from None
        try:
            message = payload["choices"][0]["message"]
            if not isinstance(message, dict):
                raise TypeError
            return Completion(message, payload.get("usage"))
        except (KeyError, IndexError, TypeError):
            raise ModelError(f"{self.provider} response has no assistant message") from None


class SiliconFlow(_ChatCompletions):
    provider = "SiliconFlow"
    endpoint = "https://api.siliconflow.cn/v1/chat/completions"
    key_env = "SILICONFLOW_API_KEY"
    default_model = DEFAULT_MODEL
    thinking_field = True


class DeepSeek(_ChatCompletions):
    provider = "DeepSeek"
    endpoint = "https://api.deepseek.com/chat/completions"
    key_env = "DEEPSEEK_API_KEY"
    default_model = DEEPSEEK_MODEL
    thinking_field = False


def create_model(model: str = None, timeout: float = 60.0):
    """Build the transport selected by MODEL_PROVIDER (default: siliconflow)."""
    provider = os.environ.get("MODEL_PROVIDER", "siliconflow").strip().lower()
    if provider == "siliconflow":
        return SiliconFlow(model or os.environ.get("SILICONFLOW_MODEL") or DEFAULT_MODEL, timeout)
    if provider == "deepseek":
        return DeepSeek(model or os.environ.get("DEEPSEEK_MODEL") or DEEPSEEK_MODEL, timeout)
    raise ValueError(f"Unknown MODEL_PROVIDER: {provider} (choose siliconflow or deepseek)")
