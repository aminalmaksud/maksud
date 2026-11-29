"""AI brain for Clip Finder.

Two interchangeable backends that both return parsed JSON matching a schema:
  * "ollama"  - a local model running on your Mac (free, private, offline).
  * "claude"  - the Claude API (needs an API key, better with Bangla scripts).
"""
import json
import urllib.error
import urllib.request


class LLMError(Exception):
    pass


def chat_json(settings, system, user, schema, effort="medium"):
    if settings.get("provider") == "claude":
        return _claude(settings, system, user, schema, effort)
    return _ollama(settings, system, user, schema)


# --------------------------------------------------------------------- Ollama
def _ollama(settings, system, user, schema):
    base = settings.get("ollama_url", "http://localhost:11434").rstrip("/")
    model = settings.get("ollama_model") or "qwen2.5:7b"
    body = {
        "model": model,
        "stream": False,
        "format": schema,
        "options": {"temperature": 0.2, "num_ctx": 16384},
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    req = urllib.request.Request(
        base + "/api/chat",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=900) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:300]
        if e.code == 404:
            raise LLMError(
                f"Ollama doesn't have the model '{model}'. "
                f"Open Terminal and run:  ollama pull {model}"
            ) from e
        raise LLMError(f"Ollama error {e.code}: {detail}") from e
    except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
        raise LLMError(
            "Can't reach Ollama. Open the Ollama app (or run `ollama serve`), "
            "or switch the AI to Claude in Settings."
        ) from e
    try:
        return json.loads(data["message"]["content"])
    except (KeyError, json.JSONDecodeError) as e:
        raise LLMError("The local model returned something that wasn't valid JSON. Try again or use a bigger model.") from e


# --------------------------------------------------------------------- Claude
def _claude(settings, system, user, schema, effort):
    try:
        import anthropic
    except ImportError as e:
        raise LLMError("The 'anthropic' package isn't installed. Re-run install.sh.") from e

    key = (settings.get("claude_api_key") or "").strip() or None
    client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
    try:
        resp = client.beta.messages.create(
            model=settings.get("claude_model") or "claude-opus-5-5",
            max_tokens=16000,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={
                "effort": effort,
                "format": {"type": "json_schema", "schema": schema},
            },
            # If a request is declined by a safety classifier (rare, e.g. a
            # violent movie scene), let the API retry it on a fallback model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.AuthenticationError as e:
        raise LLMError("Claude rejected the API key. Check it in Settings.") from e
    except anthropic.RateLimitError as e:
        raise LLMError("Claude rate limit hit. Wait a minute and try again.") from e
    except anthropic.APIStatusError as e:
        raise LLMError(f"Claude API error {e.status_code}: {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise LLMError("Can't reach the Claude API. Check your internet connection.") from e
    except TypeError as e:
        raise LLMError("No Claude API key found. Add one in Settings.") from e

    if resp.stop_reason == "refusal":
        raise LLMError("Claude declined this request.")
    if resp.stop_reason == "max_tokens":
        raise LLMError("Claude's answer was cut off. Try a shorter script.")
    text = next((b.text for b in resp.content if b.type == "text"), None)
    if not text:
        raise LLMError("Claude returned an empty answer.")
    return json.loads(text)


def pull_model(settings, model, on_status, on_pct):
    """Ask Ollama to download a model, reporting progress."""
    base = settings.get("ollama_url", "http://localhost:11434").rstrip("/")
    req = urllib.request.Request(
        base + "/api/pull",
        data=json.dumps({"model": model, "stream": True}).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        r = urllib.request.urlopen(req, timeout=7200)
    except (urllib.error.URLError, ConnectionError) as e:
        raise LLMError("Ollama isn't running. Install it from ollama.com and open it first.") from e
    last = None
    with r:
        for line in r:
            if not line.strip():
                continue
            d = json.loads(line)
            if d.get("error"):
                raise LLMError(f"Ollama: {d['error']}")
            if d.get("total") and d.get("completed"):
                on_pct(int(d["completed"] * 100 / d["total"]))
            status = d.get("status", "")
            if status and not status.startswith("pulling ") and status != last:
                on_status(status)
                last = status
            elif status.startswith("pulling ") and last != "downloading":
                on_status("downloading…")
                last = "downloading"


def check_ollama(settings):
    base = settings.get("ollama_url", "http://localhost:11434").rstrip("/")
    try:
        with urllib.request.urlopen(base + "/api/tags", timeout=3) as r:
            return [m["name"] for m in json.load(r).get("models", [])]
    except Exception:
        return None
