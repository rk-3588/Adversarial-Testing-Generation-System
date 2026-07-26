"""Send an exact prompt to an OpenAI-compatible model and preserve its trace."""

from __future__ import annotations

import argparse
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from env_config import load_env_file


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prompt-file", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--env-file", default=".env.solvers")
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--output", required=True)
    parser.add_argument("--stream", action="store_true")
    args = parser.parse_args()

    load_env_file(args.env_file)
    base_url = os.environ["OPENAI_BASE_URL"].rstrip("/")
    api_key = os.environ["OPENAI_API_KEY"]
    prompt = Path(args.prompt_file).read_text(encoding="utf-8")
    body = {
        "model": args.model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.0,
        "top_p": 1.0,
        "stream": args.stream,
    }
    request = urllib.request.Request(
        base_url + "/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    started = time.monotonic()
    if not args.stream:
        with urllib.request.urlopen(request, timeout=args.timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
        message = payload["choices"][0]["message"]
        result = {
            "model": args.model,
            "latency_sec": round(time.monotonic() - started, 3),
            "usage": payload.get("usage"),
            "finish_reason": payload["choices"][0].get("finish_reason"),
            "message": message,
        }
    else:
        reasoning_parts: list[str] = []
        content_parts: list[str] = []
        event_count = 0
        error = None
        try:
            with urllib.request.urlopen(request, timeout=args.timeout) as response:
                for raw_line in response:
                    line = raw_line.decode("utf-8").strip()
                    if not line.startswith("data: "):
                        continue
                    data = line[6:]
                    if data == "[DONE]":
                        break
                    event_count += 1
                    delta = json.loads(data).get("choices", [{}])[0].get("delta", {})
                    reasoning_parts.append(delta.get("reasoning_content") or "")
                    content_parts.append(delta.get("content") or "")
        except (TimeoutError, urllib.error.URLError, json.JSONDecodeError) as exc:
            error = f"{type(exc).__name__}: {exc}"
        result = {
            "model": args.model,
            "latency_sec": round(time.monotonic() - started, 3),
            "stream": True,
            "event_count": event_count,
            "transport_error": error,
            "message": {
                "reasoning_content": "".join(reasoning_parts),
                "content": "".join(content_parts),
            },
        }
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: result[key] for key in ("model", "latency_sec", "usage", "finish_reason")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
