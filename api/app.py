from __future__ import annotations

import asyncio
import base64
import hmac
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "runs"
WEB_DIST = ROOT / "web" / "dist"
RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,96}$")
processes: dict[str, subprocess.Popen[bytes]] = {}


class BasicAuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        expected_user = os.getenv("LAB_USERNAME")
        expected_password = os.getenv("LAB_PASSWORD")
        if not expected_user or not expected_password or request.url.path == "/api/health":
            return await call_next(request)
        value = request.headers.get("authorization", "")
        valid = False
        if value.lower().startswith("basic "):
            try:
                decoded = base64.b64decode(value[6:]).decode("utf-8")
                user, password = decoded.split(":", 1)
                valid = hmac.compare_digest(user, expected_user) and hmac.compare_digest(password, expected_password)
            except (ValueError, UnicodeError):
                valid = False
        if not valid:
            return Response("Authentication required", status_code=401, headers={"WWW-Authenticate": 'Basic realm="LLM Problem Lab"'})
        return await call_next(request)


def read_json(path: Path, fallback: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return fallback


def run_path(run_id: str) -> Path:
    if not RUN_ID_RE.fullmatch(run_id):
        raise HTTPException(400, "invalid run id")
    path = (RUNS / run_id).resolve()
    if path.parent != RUNS.resolve():
        raise HTTPException(400, "invalid run path")
    return path


def line_events(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    events: list[dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                value = json.loads(line)
                if isinstance(value, dict):
                    events.append(value)
            except json.JSONDecodeError:
                continue
    except OSError:
        pass
    return events


def is_idea_event(event: dict[str, Any]) -> bool:
    return "idea_id" in event or "cycle" in event


def run_summary(path: Path) -> dict[str, Any]:
    manifest = read_json(path / "manifest.json", {}) or {}
    state = read_json(path / "state.json", {}) or {}
    events = line_events(path / "events.jsonl")
    analysis = read_json(path / "analysis.json", {}) or {}
    running = path.name in processes and processes[path.name].poll() is None
    last = events[-1] if events else None
    status = "running" if running else (str(last.get("status", "unknown")) if last else "partial")
    if not running and last and last.get("stage") in {"analyze", "export_finalists", "mutate"}:
        status = "completed" if last.get("status") == "ok" else "completed_with_warnings"
    idea_events = [e for e in events if is_idea_event(e)]
    return {
        "run_id": path.name,
        "created_at": manifest.get("created_at"),
        "status": status,
        "running": running,
        "manifest": manifest,
        "state": state,
        "last_event": last,
        "idea_event_count": len(idea_events),
        "stage_event_count": len(events) - len(idea_events),
        "candidate_count": len(list((path / "candidates").glob("*.json"))) if (path / "candidates").exists() else 0,
        "reject_count": len(list((path / "rejects").glob("*.json"))) if (path / "rejects").exists() else 0,
        "analysis": {k: analysis.get(k) for k in ("total_problems", "submission_ready_count", "weakness_summary") if k in analysis},
    }


def analysis_evidence() -> dict[str, Any]:
    """Build teacher-facing evidence from the newest usable analysis."""
    analyses: list[tuple[Path, dict[str, Any]]] = []
    if RUNS.exists():
        for path in RUNS.iterdir():
            analysis = read_json(path / "analysis.json", None)
            if isinstance(analysis, dict) and isinstance(analysis.get("problems"), list):
                analyses.append((path, analysis))
    if not analyses:
        return {"run_id": None, "problems": 0, "models": [], "failure_types": [], "leaders": []}
    path, analysis = max(
        analyses,
        key=lambda pair: (pair[0] / "analysis.json").stat().st_mtime,
    )
    models: dict[str, dict[str, Any]] = {}
    failure_types: dict[str, int] = {}
    leaders: list[dict[str, Any]] = []
    for problem in analysis.get("problems", []):
        leaders.append({
            "problem": problem.get("problem"),
            "attack_score": problem.get("attack_score", 0),
            "submission_ready": bool(problem.get("submission_ready")),
            "strong_fail_count": problem.get("strong_fail_count", 0),
        })
        for failure, count in (problem.get("failure_types") or {}).items():
            failure_types[failure] = failure_types.get(failure, 0) + int(count or 0)
        for provider in problem.get("providers", []):
            label = str(provider.get("label") or "unknown")
            item = models.setdefault(label, {"model": label, "passed": 0, "semantic": 0, "other": 0, "total": 0})
            item["total"] += 1
            failure = provider.get("failure_type")
            if failure == "passed":
                item["passed"] += 1
            elif failure == "wrong_output":
                item["semantic"] += 1
            else:
                item["other"] += 1
    leaders.sort(key=lambda item: item["attack_score"] or 0, reverse=True)
    failure_rows = [{"type": key, "count": value} for key, value in sorted(failure_types.items(), key=lambda item: item[1], reverse=True)]
    return {
        "run_id": path.name,
        "problems": len(analysis.get("problems", [])),
        "models": sorted(models.values(), key=lambda item: item["model"]),
        "failure_types": failure_rows,
        "leaders": leaders[:5],
    }


class RunRequest(BaseModel):
    run_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,96}$")
    ideas: str = "ideas/seed_ideas.jsonl"
    cycles: int = Field(default=1, ge=1, le=10)
    attempts: int = Field(default=2, ge=1, le=10)
    max_valid: int = Field(default=3, ge=1, le=50)
    evaluate: bool = False
    analyze: bool = False


app = FastAPI(title="LLM Problem Lab Console", version="0.1.0")
app.add_middleware(BasicAuthMiddleware)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"ok": True, "root": str(ROOT), "runs": RUNS.exists(), "time": time.time()}


@app.get("/api/dashboard")
def dashboard() -> dict[str, Any]:
    runs = [run_summary(p) for p in RUNS.iterdir() if p.is_dir()] if RUNS.exists() else []
    runs.sort(key=lambda item: item.get("created_at") or "", reverse=True)
    candidates = list_candidates(limit=500, include_rejects=False)["items"]
    analyses = [read_json(p / "analysis.json", {}) or {} for p in RUNS.iterdir() if p.is_dir() and (p / "analysis.json").exists()] if RUNS.exists() else []
    ready = sum(int(a.get("submission_ready_count", 0) or 0) for a in analyses)
    return {"runs": runs[:8], "stats": {"runs": len(runs), "running": sum(r["running"] for r in runs), "candidates": len(candidates), "submission_ready": ready}, "recent_candidates": candidates[:8], "evidence": analysis_evidence()}


@app.get("/api/runs")
def list_runs(limit: int = Query(default=100, ge=1, le=500)) -> dict[str, Any]:
    paths = [p for p in RUNS.iterdir() if p.is_dir()] if RUNS.exists() else []
    items = sorted((run_summary(p) for p in paths), key=lambda x: x.get("created_at") or "", reverse=True)
    return {"items": items[:limit], "total": len(items)}


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    path = run_path(run_id)
    if not path.exists():
        raise HTTPException(404, "run not found")
    events = line_events(path / "events.jsonl")
    summary = run_summary(path)
    analysis = read_json(path / "analysis.json", None)
    return {**summary, "idea_events": [e for e in events if is_idea_event(e)], "stage_events": [e for e in events if not is_idea_event(e)], "analysis_detail": analysis}


@app.get("/api/runs/{run_id}/stream")
async def stream_run(run_id: str):
    path = run_path(run_id)
    if not path.exists():
        raise HTTPException(404, "run not found")
    async def generator():
        sent = 0
        while True:
            events = line_events(path / "events.jsonl")
            for event in events[sent:]:
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            sent = len(events)
            yield f"data: {json.dumps({'type': 'heartbeat', 'running': run_id in processes and processes[run_id].poll() is None})}\n\n"
            if run_id not in processes or processes[run_id].poll() is not None:
                if sent == len(events):
                    break
            await asyncio.sleep(1)
    return StreamingResponse(generator(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def list_candidates(limit: int = 100, include_rejects: bool = True) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    roots = [(ROOT / "candidates", "candidate"), (ROOT / "problems", "problem")]
    if include_rejects:
        roots.append((ROOT / "rejects", "reject"))
    for folder, kind in roots:
        if not folder.exists():
            continue
        for file in folder.glob("*.json"):
            data = read_json(file, {}) or {}
            if not isinstance(data, dict):
                continue
            items.append({"id": str(data.get("id") or file.stem), "title": data.get("title", file.stem), "kind": kind, "path": str(file.relative_to(ROOT)), "weaknesses": data.get("target_weaknesses", []), "coverage": data.get("coverage_requirements", []), "tests": len(data.get("public_tests", [])) + len(data.get("hidden_tests", [])), "updated_at": file.stat().st_mtime})
    items.sort(key=lambda item: item["updated_at"], reverse=True)
    return {"items": items[:limit], "total": len(items)}


@app.get("/api/candidates")
def candidates(limit: int = Query(default=100, ge=1, le=500), include_rejects: bool = True) -> dict[str, Any]:
    return list_candidates(limit, include_rejects)


@app.get("/api/candidates/{candidate_id}")
def candidate(candidate_id: str) -> dict[str, Any]:
    for folder in (ROOT / "candidates", ROOT / "problems", ROOT / "rejects"):
        for file in folder.glob("*.json") if folder.exists() else []:
            data = read_json(file, {}) or {}
            if data.get("id") == candidate_id or file.stem == candidate_id:
                evaluations = []
                if RUNS.exists():
                    for run_dir in RUNS.iterdir():
                        analysis = read_json(run_dir / "analysis.json", {}) or {}
                        for problem in analysis.get("problems", []):
                            if str(problem.get("problem")) == candidate_id:
                                evaluations.append({"run_id": run_dir.name, **problem})
                evaluations.sort(key=lambda item: item.get("run_id", ""), reverse=True)
                return {"id": candidate_id, "kind": folder.name, "path": str(file.relative_to(ROOT)), "data": data, "evaluations": evaluations}
    raise HTTPException(404, "candidate not found")


@app.post("/api/runs")
def start_run(request: RunRequest) -> dict[str, Any]:
    run_id = request.run_id or time.strftime("web_%Y%m%d_%H%M%S")
    run_path(run_id)
    if any(proc.poll() is None for proc in processes.values()):
        raise HTTPException(409, "another run is already active")
    ideas = Path(request.ideas)
    if ideas.is_absolute() or ".." in ideas.parts:
        raise HTTPException(400, "ideas path must be relative")
    ideas_path = (ROOT / ideas).resolve()
    if not ideas_path.is_relative_to(ROOT.resolve()) or ideas_path.suffix != ".jsonl" or not ideas_path.is_file():
        raise HTTPException(400, "ideas file must be an existing project JSONL file")
    command = [sys.executable, str(ROOT / "tools" / "run_full_loop.py"), "--run-id", run_id, "--ideas", str(ideas), "--cycles", str(request.cycles), "--attempts", str(request.attempts), "--max-valid", str(request.max_valid)]
    if request.evaluate: command.append("--eval")
    if request.analyze: command.append("--analyze")
    RUNS.joinpath(run_id).mkdir(parents=True, exist_ok=True)
    popen_options: dict[str, Any] = {}
    if os.name == "nt":
        popen_options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        popen_options["start_new_session"] = True
    processes[run_id] = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **popen_options)
    return {"run_id": run_id, "status": "started"}


@app.post("/api/runs/{run_id}/cancel")
def cancel_run(run_id: str) -> dict[str, Any]:
    run_path(run_id)
    proc = processes.get(run_id)
    if not proc or proc.poll() is not None:
        raise HTTPException(409, "run is not active")
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, check=False)
    else:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    return {"run_id": run_id, "status": "cancelling"}


if WEB_DIST.exists():
    @app.get("/{path:path}")
    def frontend(path: str):
        requested = (WEB_DIST / path).resolve()
        if requested.is_file() and requested.is_relative_to(WEB_DIST.resolve()):
            return FileResponse(requested)
        return FileResponse(WEB_DIST / "index.html")
