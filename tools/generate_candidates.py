from __future__ import annotations

import argparse
import copy
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from env_config import ROOT, load_env_file
from extract_function import function_name_from_signature
from judge_problem import run_case
from validate_problem import jsonable, validate_problem


DEFAULT_BASE_URL = "https://www.niubiapi.com/v1"


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def load_api_key() -> str | None:
    return os.environ.get("OPENAI_API_KEY")


def render_template(template: str, values: dict[str, str]) -> str:
    rendered = template
    for key, value in values.items():
        rendered = rendered.replace("{{" + key + "}}", value)
    return rendered


def chat_completion(
    prompt: str,
    model: str,
    base_url: str,
    api_key: str,
    temperature: float,
    top_p: float,
    max_tokens: int,
    timeout: float,
    json_mode: bool,
    max_retries: int = 3,
    retry_base_delay: float = 1.0,
) -> str:
    url = base_url.rstrip("/") + "/chat/completions"
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": temperature,
        "top_p": top_p,
        "max_tokens": max_tokens,
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/126.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "en-US,en;q=0.9",
    }
    attempts = max(1, max_retries)
    last_error: Exception | None = None
    for attempt in range(attempts):
        request = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw_body = response.read().decode("utf-8", errors="replace")
            try:
                payload = json.loads(raw_body)
            except json.JSONDecodeError as exc:
                preview = raw_body[:1000].replace("\r", "\\r").replace("\n", "\\n")
                raise RuntimeError(f"Non-JSON response from API: {preview}") from exc
            return payload["choices"][0]["message"]["content"]
        except urllib.error.HTTPError as exc:
            response_body = exc.read().decode("utf-8", errors="replace")
            last_error = RuntimeError(f"HTTP {exc.code} {exc.reason}: {response_body[:1000]}")
            retryable = exc.code in {429, 500, 502, 503, 504}
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = RuntimeError(f"Network error: {type(exc).__name__}: {exc}")
            retryable = True
        if not retryable or attempt == attempts - 1:
            raise last_error
        # Add bounded jitter so concurrent generation workers do not retry in lockstep.
        delay = retry_base_delay * (2 ** attempt) + random.uniform(0, retry_base_delay)
        time.sleep(delay)
    raise last_error or RuntimeError("chat completion failed without an error")


def extract_json_object(text: str) -> dict[str, Any]:
    stripped = text.strip()
    fenced = re.findall(r"```(?:json)?\s*([\s\S]*?)```", stripped, flags=re.IGNORECASE)
    candidates = fenced + [stripped]

    for candidate in candidates:
        candidate = candidate.strip()
        for variant in [candidate, repair_json_escapes(candidate)]:
            try:
                value = json.loads(variant)
            except json.JSONDecodeError:
                pass
            else:
                if isinstance(value, dict):
                    return value

    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end > start:
        candidate = stripped[start : end + 1]
        for variant in [candidate, repair_json_escapes(candidate)]:
            try:
                value = json.loads(variant)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                return value
    raise ValueError("model output did not contain a JSON object")


def repair_json_escapes(text: str) -> str:
    # Common model mistake: escaping single quotes in JSON strings. JSON does
    # not allow \', and in generated Python code it usually meant a plain quote.
    repaired = text.replace("\\'", "'")
    # Preserve intended backslashes before non-JSON escape characters, such as
    # \: or \,. Valid JSON escapes are left alone.
    return re.sub(r'\\(?!["\\/bfnrtu])', r"\\\\", repaired)


def safe_id(problem: dict[str, Any], fallback: str) -> str:
    raw = str(problem.get("id") or fallback).lower()
    safe = re.sub(r"[^a-z0-9_]+", "_", raw).strip("_")
    return safe or fallback


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def save_candidate(
    problem: dict[str, Any] | None,
    raw_output: str,
    validation: dict[str, Any] | None,
    valid: bool,
    attempt: int,
) -> Path:
    stamp = time.strftime("%Y%m%d_%H%M%S")
    base_name = safe_id(problem or {}, f"candidate_{stamp}_{attempt}")
    folder = ROOT / ("candidates" if valid else "rejects")
    path = folder / f"{base_name}.json"
    if path.exists():
        path = folder / f"{base_name}_{stamp}_{attempt}.json"

    if valid and problem is not None:
        write_json(path, problem)
        return path

    write_json(
        path,
        {
            "raw_output": raw_output,
            "problem": problem,
            "validation": validation,
        },
    )
    return path


def validation_feedback(report: dict[str, Any] | None, raw_error: str | None = None) -> str:
    if raw_error:
        return raw_error
    if not report:
        return ""
    issues = report.get("issues", [])
    if not issues:
        return ""
    lines = []
    for issue in issues[:12]:
        lines.append(f"- {issue.get('level')}: {issue.get('code')}: {issue.get('message')}")
    reference = report.get("reference_report") if isinstance(report, dict) else None
    if isinstance(reference, dict):
        bad_cases = [case for case in reference.get("cases", []) if case.get("result") != "passed"]
        if bad_cases:
            lines.append("Reference bad cases:")
        for case in bad_cases[:5]:
            if case.get("result") == "failed":
                lines.append(
                    "- "
                    + str(case.get("id"))
                    + ": expected "
                    + json.dumps(case.get("expected"), ensure_ascii=False)
                    + ", actual "
                    + json.dumps(case.get("actual"), ensure_ascii=False)
                )
            else:
                lines.append(
                    "- "
                    + str(case.get("id"))
                    + ": "
                    + str(case.get("error_type"))
                    + " "
                    + str(case.get("error"))
                )
    return "\n".join(lines)


def repair_expected_from_reference(problem: dict[str, Any], timeout: float) -> tuple[dict[str, Any], dict[str, Any]]:
    """Replace every test expected value with the reference solution output."""
    repaired = copy.deepcopy(problem)
    report: dict[str, Any] = {"enabled": True, "changed": 0, "errors": []}
    try:
        function_name = function_name_from_signature(str(repaired.get("signature", "")))
    except Exception as exc:  # noqa: BLE001 - validation reports exact signature errors later.
        report["errors"].append(f"signature: {type(exc).__name__}: {exc}")
        return repaired, report

    reference = repaired.get("reference_solution")
    if not isinstance(reference, str):
        report["errors"].append("reference_solution is not a string")
        return repaired, report

    for group_name in ["public_tests", "hidden_tests"]:
        tests = repaired.get(group_name)
        if not isinstance(tests, list):
            continue
        for index, test in enumerate(tests):
            if not isinstance(test, dict) or not isinstance(test.get("kwargs"), dict):
                continue
            outcome = run_case(reference, function_name, test["kwargs"], timeout)
            case_id = test.get("id", f"{group_name}[{index}]")
            if outcome.get("status") != "ok":
                report["errors"].append(
                    f"{case_id}: {outcome.get('error_type')} {outcome.get('error')}"
                )
                continue
            actual = outcome.get("value")
            if not jsonable(actual):
                report["errors"].append(f"{case_id}: reference output is not JSON serializable")
                continue
            if test.get("expected") != actual:
                report["changed"] += 1
            test["expected"] = actual

    return repaired, report


def run(args: argparse.Namespace) -> list[dict[str, Any]]:
    env_path = load_env_file(args.env_file)
    if args.env_file and env_path is None:
        raise RuntimeError(f"environment file not found: {args.env_file}")
    base_url = os.environ.get("OPENAI_BASE_URL") or args.base_url
    api_key = load_api_key()
    if not api_key and not args.from_file:
        raise RuntimeError("OPENAI_API_KEY is not set. Set it in the environment file or process environment.")

    template = read_text(Path(args.prompt))
    feedback = args.feedback or "无。"
    results = []

    for attempt in range(args.attempts):
        if args.from_file:
            raw_output = read_text(Path(args.from_file))
        else:
            prompt = render_template(template, {"direction": args.direction, "feedback": feedback})
            raw_output = chat_completion(
                prompt=prompt,
                model=args.model,
                base_url=base_url,
                api_key=api_key or "",
                temperature=args.temperature,
                top_p=args.top_p,
                max_tokens=args.max_tokens,
                timeout=args.api_timeout,
                json_mode=not args.no_json_mode,
                max_retries=args.api_max_retries,
            )

        problem = None
        report = None
        raw_error = None
        try:
            problem = extract_json_object(raw_output)
            expected_repair = {"enabled": False, "changed": 0, "errors": []}
            if args.repair_expected:
                problem, expected_repair = repair_expected_from_reference(problem, args.case_timeout)
            report = validate_problem(problem, args.public_count, args.hidden_count, args.case_timeout)
            valid = bool(report["valid"])
        except Exception as exc:  # noqa: BLE001 - generation loop records malformed output.
            valid = False
            raw_error = f"{type(exc).__name__}: {exc}"
            expected_repair = {"enabled": bool(args.repair_expected), "changed": 0, "errors": [raw_error]}

        saved_path = save_candidate(problem, raw_output, report, valid, attempt)
        item = {
            "attempt": attempt,
            "valid": valid,
            "saved_path": str(saved_path),
            "problem_id": problem.get("id") if problem else None,
            "summary": report.get("summary") if report else None,
            "issues": report.get("issues", [])[:5] if report else [],
            "expected_repair": expected_repair,
            "error": raw_error,
        }
        results.append(item)

        if args.stop_on_valid and valid:
            break
        feedback = validation_feedback(report, raw_error) or "上一轮未提供可操作错误，但请重新自检 JSON 与参考答案。"
        if args.from_file:
            break

    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate and validate candidate programming problems.")
    parser.add_argument("--model", default="gpt-5.5", help="Generator model name.")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="OpenAI-compatible base URL.")
    parser.add_argument("--env-file", default=str(ROOT / ".env.generator"), help="Role-specific .env file.")
    parser.add_argument("--prompt", default=str(ROOT / "prompts" / "generate_problem.txt"), help="Prompt template path.")
    parser.add_argument("--direction", default="设计一道确定性强、边界条件丰富、能考验大模型细节处理的函数题。")
    parser.add_argument("--feedback", default="")
    parser.add_argument("--attempts", type=int, default=1)
    parser.add_argument("--stop-on-valid", action="store_true", default=True)
    parser.add_argument("--temperature", type=float, default=0.7)
    parser.add_argument("--top-p", type=float, default=0.95)
    parser.add_argument("--max-tokens", type=int, default=4096)
    parser.add_argument("--no-json-mode", action="store_true", help="Do not request response_format=json_object.")
    parser.add_argument("--api-timeout", type=float, default=300)
    parser.add_argument("--api-max-retries", type=int, default=3, help="Retries for transient 429/5xx/network API failures.")
    parser.add_argument("--case-timeout", type=float, default=2.0)
    parser.add_argument(
        "--no-repair-expected",
        action="store_false",
        dest="repair_expected",
        help="Do not recompute test expected outputs with the reference solution before validation.",
    )
    parser.set_defaults(repair_expected=True)
    parser.add_argument("--public-count", type=int, default=2)
    parser.add_argument("--hidden-count", type=int, default=5)
    parser.add_argument("--from-file", help="Validate a saved raw model output instead of calling an API.")
    parser.add_argument("--json", action="store_true", help="Print compact JSON.")
    args = parser.parse_args()

    try:
        results = run(args)
        ok = any(item["valid"] for item in results)
        output = {"ok": ok, "results": results}
    except Exception as exc:  # noqa: BLE001 - CLI reports operational failures.
        output = {
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "model": args.model,
            "base_url": os.environ.get("OPENAI_BASE_URL") or args.base_url,
            "results": [],
        }

    if args.json:
        text = json.dumps(output, ensure_ascii=False, separators=(",", ":"))
    else:
        text = json.dumps(output, ensure_ascii=False, indent=2)
    sys.stdout.buffer.write(text.encode("utf-8"))
    sys.stdout.buffer.write(b"\n")
    return 0 if output["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
