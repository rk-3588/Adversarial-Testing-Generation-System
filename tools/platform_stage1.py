"""Losslessly move a candidate JSON through the local CodeSetArena Stage 1 UI."""

from __future__ import annotations

import argparse
import json
import re
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BASE_URL = "http://127.0.0.1:8000"


def load_candidate(path: Path) -> dict[str, Any]:
    candidate = json.loads(path.read_text(encoding="utf-8"))
    if len(candidate.get("public_tests", [])) != 2 or len(candidate.get("hidden_tests", [])) != 5:
        raise ValueError("candidate must contain exactly 2 public_tests and 5 hidden_tests")
    return candidate


def encode(value: Any) -> str:
    # Do not use a shell pipeline: PowerShell turns one-item arrays into scalars.
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def candidate_form(candidate: dict[str, Any], model: str | None = None) -> dict[str, str]:
    form = {
        "statement": str(candidate["statement"]),
        "signature": str(candidate["signature"]),
        "reference_solution": str(candidate["reference_solution"]),
    }
    for index, test in enumerate(candidate["public_tests"]):
        form[f"public_kwargs_{index}"] = encode(test["kwargs"])
        form[f"public_expected_{index}"] = encode(test["expected"])
    for index, test in enumerate(candidate["hidden_tests"]):
        form[f"author_kwargs_{index}"] = encode(test["kwargs"])
        form[f"author_expected_{index}"] = encode(test["expected"])
    if model:
        form["model"] = model
    return form


def request(url: str, form: dict[str, str] | None = None, timeout: float = 15) -> tuple[str, str]:
    data = urllib.parse.urlencode(form).encode("utf-8") if form is not None else None
    response = urllib.request.urlopen(urllib.request.Request(url, data=data, method="POST" if form is not None else "GET"), timeout=timeout)
    return response.geturl(), response.read().decode("utf-8")


def problem_id_from_url(url: str) -> str:
    match = re.search(r"/stage1/problems/(pb_[0-9a-f]+)", url)
    if not match:
        raise RuntimeError(f"could not infer problem id from redirect URL: {url}")
    return match.group(1)


def save_page(path: Path | None, html: str) -> None:
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(html, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Create, validate, and run local CodeSetArena Stage 1 candidates.")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--request-timeout", type=float, default=70, help="Client wait budget; platform model verdict still uses its own 60-second limit.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    create = subparsers.add_parser("create")
    create.add_argument("--page-output")

    for command in ("validate", "run"):
        item = subparsers.add_parser(command)
        item.add_argument("--problem-id", required=True)
        item.add_argument("--candidate", required=True)
        item.add_argument("--page-output", required=True)
        if command == "run":
            item.add_argument("--model", required=True)

    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    if args.command == "create":
        url, html = request(f"{base}/stage1/problems", {}, args.request_timeout)
        problem_id = problem_id_from_url(url)
        save_page(Path(args.page_output) if args.page_output else None, html)
        print(json.dumps({"problem_id": problem_id, "url": url}, ensure_ascii=False))
        return 0

    candidate = load_candidate(Path(args.candidate))
    form = candidate_form(candidate, getattr(args, "model", None))
    action = "validate" if args.command == "validate" else "run"
    # The local platform may serialize validation behind an in-flight model run.
    # This is a client wait allowance, not a change to its 60-second model limit.
    url, html = request(f"{base}/stage1/problems/{args.problem_id}/{action}", form, args.request_timeout)
    save_page(Path(args.page_output), html)
    notice = re.search(r'<div class="notice[^>]*">(.*?)</div>', html, re.S)
    message = re.sub(r"<[^>]+>", "", notice.group(1)).strip() if notice else ""
    print(json.dumps({"problem_id": args.problem_id, "url": url, "notice": message}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
