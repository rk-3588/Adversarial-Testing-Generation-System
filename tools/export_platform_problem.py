"""Export a Stage 1 problem's current editor form without modifying the platform."""

from __future__ import annotations

import argparse
import json
import urllib.request
from html.parser import HTMLParser
from pathlib import Path


class EditorParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.values: dict[str, str] = {}
        self._textarea_name: str | None = None
        self._textarea_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        data = dict(attrs)
        if tag == "textarea" and data.get("name"):
            self._textarea_name = data["name"]
            self._textarea_parts = []
        elif tag == "input" and data.get("name") and data.get("value") is not None:
            self.values[data["name"]] = data["value"] or ""

    def handle_data(self, data: str) -> None:
        if self._textarea_name:
            self._textarea_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "textarea" and self._textarea_name:
            self.values[self._textarea_name] = "".join(self._textarea_parts)
            self._textarea_name = None
            self._textarea_parts = []


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--problem-id", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    url = args.base_url.rstrip("/") + "/stage1/problems/" + args.problem_id
    with urllib.request.urlopen(url, timeout=15) as response:
        page = response.read().decode("utf-8")
    form = EditorParser()
    form.feed(page)

    candidate = {
        "id": args.problem_id,
        "title": "current platform export",
        "statement": form.values["statement"],
        "input_desc": "",
        "output_desc": "",
        "signature": form.values["signature"],
        "reference_solution": form.values["reference_solution"],
        "forbidden": [],
        "target_weaknesses": [],
        "public_tests": [],
        "hidden_tests": [],
    }
    for index in range(2):
        candidate["public_tests"].append(
            {"id": f"p-{index}", "kwargs": json.loads(form.values[f"public_kwargs_{index}"]), "expected": json.loads(form.values[f"public_expected_{index}"])}
        )
    for index in range(5):
        candidate["hidden_tests"].append(
            {"id": f"a-{index}", "kwargs": json.loads(form.values[f"author_kwargs_{index}"]), "expected": json.loads(form.values[f"author_expected_{index}"])}
        )
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(candidate, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"problem_id": args.problem_id, "output": args.output}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
