from __future__ import annotations

import ast
import re
from dataclasses import dataclass


@dataclass
class ExtractionResult:
    code: str
    function_name: str | None
    error: str | None = None


def function_name_from_signature(signature: str) -> str:
    module = ast.parse(signature.rstrip() + "\n    pass\n")
    node = module.body[0]
    if not isinstance(node, ast.FunctionDef):
        raise ValueError("signature is not a function definition")
    return node.name


def strip_markdown_fences(answer: str) -> str:
    fenced = re.findall(r"```(?:python|py)?\s*([\s\S]*?)```", answer, flags=re.IGNORECASE)
    if fenced:
        return "\n\n".join(block.strip() for block in fenced)
    return answer.strip()


def extract_function(answer: str, signature: str) -> ExtractionResult:
    expected_name = function_name_from_signature(signature)
    text = strip_markdown_fences(answer)

    direct = _try_find_function(text, expected_name)
    if direct is not None:
        return ExtractionResult(code=direct, function_name=expected_name)

    # Some models prepend prose without fences. Start at the expected def line.
    match = re.search(rf"(^|\n)(def\s+{re.escape(expected_name)}\s*\()", text)
    if match:
        candidate = _slice_function_candidate(text[match.start(2) :])
        found = _try_find_function(candidate, expected_name)
        if found is not None:
            return ExtractionResult(code=found, function_name=expected_name)

    return ExtractionResult(code=text, function_name=None, error=f"could not extract function {expected_name}")


def _try_find_function(code: str, expected_name: str) -> str | None:
    try:
        module = ast.parse(code)
    except (SyntaxError, UnicodeError):
        return None

    for node in module.body:
        if isinstance(node, ast.FunctionDef) and node.name == expected_name:
            return code
    return None


def _slice_function_candidate(text: str) -> str:
    lines = text.splitlines()
    if not lines:
        return text

    first = lines[0]
    base_indent = len(first) - len(first.lstrip(" "))
    collected = [first]
    seen_body = False

    for line in lines[1:]:
        stripped = line.strip()
        if not stripped:
            collected.append(line)
            continue

        indent = len(line) - len(line.lstrip(" "))
        if indent > base_indent:
            seen_body = True
            collected.append(line)
            continue

        if not seen_body and stripped.startswith("@"):
            collected.append(line)
            continue

        break

    return "\n".join(collected).rstrip()
