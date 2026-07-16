from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

_TOOLS_DIR = Path(__file__).resolve().parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

from env_config import ROOT, load_env_file
from generate_candidates import load_api_key


def main() -> int:
    parser = argparse.ArgumentParser(description="List model ids from an OpenAI-compatible /models endpoint.")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--env-file", default=str(ROOT / ".env.generator"))
    parser.add_argument("--contains", default="")
    parser.add_argument("--limit", type=int, default=200)
    args = parser.parse_args()
    if args.env_file and load_env_file(args.env_file) is None:
        parser.error(f"environment file not found: {args.env_file}")

    api_key = load_api_key()
    if not api_key:
        sys.stderr.write("no API key found for base url\n")
        return 1

    request = urllib.request.Request(
        args.base_url.rstrip("/") + "/models",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/126.0.0.0 Safari/537.36"
            ),
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw_body = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        sys.stderr.write(f"HTTP {exc.code} {exc.reason}: {body[:1000]}\n")
        return 1

    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError:
        sys.stderr.write(f"non-JSON response: {raw_body[:1000]}\n")
        return 1

    data = payload.get("data", payload)
    if not isinstance(data, list):
        sys.stderr.write(json.dumps(payload, ensure_ascii=False)[:2000] + "\n")
        return 1

    needle = args.contains.lower()
    model_ids = []
    for item in data:
        if isinstance(item, dict):
            model_id = str(item.get("id", ""))
        else:
            model_id = str(item)
        if model_id and (not needle or needle in model_id.lower()):
            model_ids.append(model_id)

    for model_id in sorted(model_ids)[: args.limit]:
        print(model_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
