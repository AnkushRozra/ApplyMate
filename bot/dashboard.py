"""Local web dashboard: python main.py dashboard  ->  http://127.0.0.1:8765

Runs the bot as a child process (`main.py run` / `main.py login`), streams its
log, relays "waiting for you" prompts, and reads/writes the jobs database and
config.yaml of every profile in profiles/. Each profile has its own runner,
so several profiles can apply at the same time. Listens on 127.0.0.1 only.
"""
from __future__ import annotations

import collections
import io
import json
import datetime as dt
import os
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

import yaml
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, Response

from . import appsettings, profiles
from .db import JobDB
from .utils import WAIT_MARK

ROOT = Path(__file__).resolve().parents[1]
STATIC = Path(__file__).resolve().parent / "static"
STATUSES = ["applied", "needs_review", "manual_required", "already_applied", "skipped", "failed"]


class Runner:
    """One bot process at a time (they share the browser profile)."""

    def __init__(self, config_path: Path):
        self.config_path = config_path
        self.proc: subprocess.Popen | None = None
        self.kind = ""
        self.lines: collections.deque = collections.deque(maxlen=3000)
        self.seq = 0
        self.waiting: str | None = None
        self.started_at: str | None = None
        self.lock = threading.Lock()

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, kind: str, args: list[str]) -> None:
        with self.lock:
            if self.running:
                raise HTTPException(409, f"The bot is already running ({self.kind}). Stop it first.")
            env = {**appsettings.run_env(), "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
            cmd = [sys.executable, "-u", str(ROOT / "main.py"), "-c", str(self.config_path), *args]
            flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
            self.proc = subprocess.Popen(
                cmd, cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                bufsize=1, creationflags=flags,
            )
            self.kind = kind
            self.waiting = None
            self.started_at = dt.datetime.now().isoformat(timespec="seconds")
            self._add(f"--- started: {' '.join(args)} ---")
            threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()

    def _add(self, line: str) -> None:
        self.seq += 1
        self.lines.append((self.seq, line))

    def _read(self, proc: subprocess.Popen) -> None:
        for raw in proc.stdout:
            line = raw.rstrip("\n")
            if line.startswith(WAIT_MARK):
                self.waiting = line[len(WAIT_MARK):].strip()
                continue
            self._add(line)
        proc.wait()
        self.waiting = None
        self._add(f"--- finished (exit code {proc.returncode}) ---")

    def respond(self, text: str) -> None:
        if not self.running or not self.proc.stdin:
            raise HTTPException(409, "The bot is not running.")
        self.proc.stdin.write(text + "\n")
        self.proc.stdin.flush()
        self.waiting = None

    def stop(self) -> None:
        if not self.running:
            return
        if os.name == "nt":  # also ends the browser the bot started
            subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"], capture_output=True)
        else:
            self.proc.terminate()
        self._add("--- stopped by you ---")

    def state(self) -> dict:
        return {
            "running": self.running, "kind": self.kind if self.running else "",
            "waiting": self.waiting, "started_at": self.started_at, "last_seq": self.seq,
        }

    def logs(self, since: int) -> list[dict]:
        return [{"seq": s, "line": line} for s, line in list(self.lines) if s > since]


class Profile:
    """Paths and runner for one profile folder."""

    def __init__(self, pid: str, base: Path):
        self.id = pid
        self.config_path = base / pid / "config.yaml"
        self.runner = Runner(self.config_path)

    def cfg(self) -> dict:
        return profiles.read_config(self.config_path)

    def resolve(self, value, default: str) -> Path:
        p = Path(value or default)
        return p if p.is_absolute() else (self.config_path.parent / p)

    def db(self) -> JobDB:
        return JobDB(self.resolve((self.cfg().get("paths") or {}).get("database"), "data/jobs.db"))

    def resume_path(self) -> Path:
        return self.resolve((self.cfg().get("profile") or {}).get("resume_path"), "resume.pdf")


# Keys whose value the form replaces wholesale (so removed rows really go away).
REPLACE_KEYS = {"skills_experience", "custom_answers", "keywords", "locations", "title_include_any",
                "title_exclude_any", "company_blacklist", "description_exclude_any", "delay_seconds"}


def merge_yaml(text: str, patch: dict) -> str:
    """Apply form values to config.yaml text, keeping its comments and order."""
    from ruamel.yaml import YAML
    from ruamel.yaml.scalarstring import DoubleQuotedScalarString

    ry = YAML()
    ry.preserve_quotes = True
    ry.width = 4096
    ry.indent(mapping=2, sequence=4, offset=2)
    doc = ry.load(text) or {}

    def merge(node, upd):
        for k, v in upd.items():
            if isinstance(v, dict) and isinstance(node.get(k), dict):
                if k in REPLACE_KEYS:  # drop removed rows, keep comments on the rest
                    for old in [x for x in node[k] if x not in v]:
                        del node[k][old]
                    for kk, vv in v.items():
                        node[k][kk] = vv
                else:
                    merge(node[k], v)
            else:
                node[k] = v

    def quote(v):
        # Keep text as text: a bare Yes/No/On would be read back as true/false.
        if isinstance(v, str):
            return DoubleQuotedScalarString(v)
        if isinstance(v, list):
            return [quote(x) for x in v]
        if isinstance(v, dict):
            return {k: quote(x) for k, x in v.items()}
        return v

    merge(doc, quote(patch))
    buf = io.StringIO()
    ry.dump(doc, buf)
    return buf.getvalue()


def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def create_app(base: Path) -> FastAPI:
    app = FastAPI(title="ApplyMate", docs_url=None, redoc_url=None, openapi_url=None)
    loaded: dict[str, Profile] = {}

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        # Block other websites from driving the bot through your browser
        # (DNS rebinding / cross-site POSTs): local Host + custom header.
        host = (request.headers.get("host") or "").split(":")[0]
        if host not in ("127.0.0.1", "localhost"):
            return Response("Forbidden host", status_code=403)
        if request.method != "GET" and request.headers.get("x-jobbot") != "1":
            return Response("Missing header", status_code=403)
        return await call_next(request)

    def get(pid: str) -> Profile:
        try:
            pid = profiles.validate_id(pid)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        if not (base / pid / "config.yaml").exists():
            raise HTTPException(404, f"Profile '{pid}' not found.")
        if pid not in loaded:
            loaded[pid] = Profile(pid, base)
        return loaded[pid]

    def summary(p: Profile) -> dict:
        cfg = p.cfg()
        prof = cfg.get("profile") or {}
        limits = cfg.get("limits") or {}
        search = cfg.get("search") or {}
        jobs = p.db()
        try:
            counts = {s: 0 for s in STATUSES}
            for r in jobs.summary():
                counts[r["status"]] = counts.get(r["status"], 0) + r["n"]
            today_rows = jobs.conn.execute(
                "SELECT platform, COUNT(*) AS n FROM jobs WHERE status='applied' AND updated_at LIKE ? GROUP BY platform",
                (f"{dt.date.today().isoformat()}%",),
            ).fetchall()
        finally:
            jobs.conn.close()
        missing = profiles.missing_fields(prof)
        rp = p.resume_path()
        return {
            "id": p.id,
            "label": cfg.get("label") or p.id,
            "name": f"{prof.get('first_name', '')} {prof.get('last_name', '')}".strip(),
            "runner": p.runner.state(),
            "counts": counts,
            "applied_today": {r["platform"]: r["n"] for r in today_rows},
            "caps": {"linkedin": limits.get("linkedin_daily_cap", 40), "naukri": limits.get("naukri_daily_cap", 60)},
            "setup": {
                "missing_fields": missing,
                "profile_filled": not missing,
                "resume_exists": rp.exists(),
                "resume_name": rp.name,
                "logged_in_once": (profiles.browser_dir(p.resolve((cfg.get("paths") or {}).get("browser_profile"), ".browser_profile")) / "Default" / "Network" / "Cookies").exists(),
                "claude_key": appsettings.claude_status()["connected"],
                "questions": len(read_json(p.resolve((cfg.get("paths") or {}).get("answer_cache"), "data/answers.json").parent / "questions.json")),
            },
            "keywords": search.get("keywords", []) or [],
            "locations": search.get("locations", []) or [],
            "max_per_run": limits.get("max_applications_per_run", 30),
            "auto_submit": (cfg.get("behavior") or {}).get("external_auto_submit", False),
        }

    # ------------------------------------------------------------------ pages
    @app.get("/", response_class=HTMLResponse)
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/favicon.ico")
    def favicon():
        return Response(status_code=204)

    # --------------------------------------------------------------- profiles
    @app.get("/api/profiles")
    def list_all():
        return [summary(get(p["id"])) for p in profiles.list_profiles(base)]

    @app.post("/api/profiles")
    async def create(request: Request):
        body = await request.json()
        try:
            pid = profiles.validate_id(body.get("id", ""))
            profiles.create_profile(pid, label=body.get("label", ""),
                                    copy_from=body.get("copy_from") or None, base=base)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        return summary(get(pid))

    @app.post("/api/p/{pid}/delete")
    async def delete(pid: str, request: Request):
        p = get(pid)
        if (await request.json()).get("confirm") != p.id:
            raise HTTPException(400, "Type the profile's short name to confirm.")
        if p.runner.running:
            raise HTTPException(409, "Stop this profile's run first.")
        try:
            target = profiles.delete_profile(p.id, base)
        except (ValueError, OSError) as exc:
            raise HTTPException(400, f"Could not delete: {exc}")
        loaded.pop(p.id, None)
        return {"ok": True, "moved_to": str(target)}

    # ------------------------------------------------------------- app-wide
    @app.get("/api/app")
    def app_state():
        return {"claude": appsettings.claude_status()}

    @app.post("/api/app/claude")
    async def set_claude(request: Request):
        key = ((await request.json()).get("api_key") or "").strip()
        if key and not key.startswith("sk-ant-"):
            raise HTTPException(400, "That doesn't look like a Claude API key (they start with sk-ant-).")
        if key:
            ok, msg = await run_in_threadpool(appsettings.test_claude, key)
            if not ok:
                raise HTTPException(400, msg)
        appsettings.set_claude_key(key)
        return {"claude": appsettings.claude_status()}

    @app.post("/api/app/claude/test")
    async def test_claude():
        ok, msg = await run_in_threadpool(appsettings.test_claude, appsettings.claude_key() or None)
        return {"ok": ok, "message": msg}

    # ---------------------------------------------------- settings as a form
    @app.get("/api/p/{pid}/form")
    def get_form(pid: str):
        return get(pid).cfg()

    @app.post("/api/p/{pid}/form")
    async def save_form(pid: str, request: Request):
        p = get(pid)
        patch = (await request.json()).get("data") or {}
        if not isinstance(patch, dict):
            raise HTTPException(400, "bad form data")
        try:
            text = merge_yaml(p.config_path.read_text(encoding="utf-8"), patch)
            data = yaml.safe_load(text)
        except Exception as exc:
            raise HTTPException(400, f"Could not save: {exc}")
        if not isinstance(data, dict) or "profile" not in data:
            raise HTTPException(400, "The settings lost their 'profile' section; not saved.")
        p.config_path.write_text(text, encoding="utf-8")
        return {"ok": True}

    # ------------------------------------------------------- saved answers
    def answers_file(p: Profile) -> Path:
        return p.resolve((p.cfg().get("paths") or {}).get("answer_cache"), "data/answers.json")

    def read_answers(p: Profile) -> dict:
        try:
            return json.loads(answers_file(p).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    @app.get("/api/p/{pid}/answers")
    def list_answers(pid: str):
        out = []
        for key, value in read_answers(get(pid)).items():
            question, _, rest = key.partition("##")
            ftype, _, opts = rest.partition("##")
            out.append({"key": key, "question": question, "type": ftype,
                        "options": [o for o in opts.split("|") if o], "answer": value})
        return sorted(out, key=lambda a: a["question"])

    # ------------------------------------- questions waiting for an answer
    def questions_file(p: Profile) -> Path:
        return answers_file(p).parent / "questions.json"

    def read_questions(p: Profile) -> dict:
        try:
            return json.loads(questions_file(p).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    @app.get("/api/p/{pid}/questions")
    def list_questions(pid: str):
        qs = read_questions(get(pid))
        out = [{"key": k, **{x: v.get(x) for x in ("question", "type", "options", "required", "times", "jobs", "last_seen")}}
               for k, v in qs.items()]
        return sorted(out, key=lambda q: (-(q["times"] or 0), q["question"] or ""))

    @app.post("/api/p/{pid}/questions")
    async def answer_question(pid: str, request: Request):
        """Body: {key, answer} saves it as a learned answer; {key, dismiss: true} drops it."""
        p = get(pid)
        body = await request.json()
        qs = read_questions(p)
        key = body.get("key")
        if key not in qs:
            raise HTTPException(404, "question not found")
        if not body.get("dismiss"):
            answer = str(body.get("answer", "")).strip()
            if not answer:
                raise HTTPException(400, "Type an answer first.")
            data = read_answers(p)
            data[key] = answer
            f = answers_file(p)
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        qs.pop(key)
        questions_file(p).write_text(json.dumps(qs, indent=1, ensure_ascii=False), encoding="utf-8")
        return {"ok": True}

    @app.post("/api/p/{pid}/answers")
    async def update_answer(pid: str, request: Request):
        p = get(pid)
        body = await request.json()
        data = read_answers(p)
        if body.get("key") not in data:
            raise HTTPException(404, "answer not found")
        if body.get("delete"):
            data.pop(body["key"])
        else:
            data[body["key"]] = str(body.get("answer", ""))
        f = answers_file(p)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        return {"ok": True}

    @app.get("/api/p/{pid}/state")
    def state(pid: str):
        return summary(get(pid))

    # ------------------------------------------------------------------- jobs
    @app.get("/api/p/{pid}/jobs")
    def jobs(pid: str, status: str = "", platform: str = "", q: str = "", limit: int = 500):
        sql, args = "SELECT * FROM jobs WHERE 1=1", []
        if status:
            sql += " AND status IN (%s)" % ",".join("?" for _ in status.split(","))
            args += status.split(",")
        if platform:
            sql += " AND platform=?"
            args.append(platform)
        if q:
            sql += " AND (title LIKE ? OR company LIKE ? OR reason LIKE ?)"
            args += [f"%{q}%"] * 3
        sql += " ORDER BY updated_at DESC LIMIT ?"
        args.append(limit)
        db = get(pid).db()
        try:
            return [dict(r) for r in db.conn.execute(sql, args).fetchall()]
        finally:
            db.conn.close()

    @app.post("/api/p/{pid}/jobs/status")
    async def set_status(pid: str, request: Request):
        body = await request.json()
        key, status = body.get("key"), body.get("status")
        if status not in STATUSES:
            raise HTTPException(400, "bad status")
        db = get(pid).db()
        try:
            row = db.conn.execute("SELECT platform FROM jobs WHERE key=?", (key,)).fetchone()
            if not row:
                raise HTTPException(404, "job not found")
            db.record(key, row["platform"], status, "updated from dashboard")
        finally:
            db.conn.close()
        return {"ok": True}

    @app.get("/api/p/{pid}/export")
    def export(pid: str):
        p = get(pid)
        out = p.config_path.parent / "applications.csv"
        db = p.db()
        try:
            db.export_csv(out)
        finally:
            db.conn.close()
        return FileResponse(out, filename=f"applications-{p.id}.csv", media_type="text/csv")

    # ----------------------------------------------------------------- config
    @app.get("/api/p/{pid}/config")
    def get_config(pid: str):
        return {"text": get(pid).config_path.read_text(encoding="utf-8")}

    @app.post("/api/p/{pid}/config")
    async def save_config(pid: str, request: Request):
        p = get(pid)
        text = (await request.json()).get("text", "")
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise HTTPException(400, f"YAML error: {exc}")
        if not isinstance(data, dict) or "profile" not in data:
            raise HTTPException(400, "The config must contain a 'profile' section.")
        p.config_path.write_text(text, encoding="utf-8")
        return {"ok": True}

    @app.post("/api/p/{pid}/resume")
    async def upload_resume(pid: str, request: Request):
        p = get(pid)
        data = await request.body()
        if not data:
            raise HTTPException(400, "empty file")
        if len(data) > 10 * 1024 * 1024:
            raise HTTPException(400, "resume is larger than 10 MB")
        target = p.resume_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return {"ok": True, "name": target.name, "size": len(data)}

    # ----------------------------------------------------------------- runner
    @app.post("/api/p/{pid}/run")
    async def run(pid: str, request: Request):
        p = get(pid)
        body = await request.json()
        platforms = [x for x in body.get("platforms", []) if x in ("linkedin", "naukri")]
        if not platforms:
            raise HTTPException(400, "Pick at least one platform.")
        if not p.resume_path().exists():
            raise HTTPException(400, "Upload this profile's resume first (Settings).")
        missing = profiles.missing_fields(p.cfg().get("profile") or {})
        if missing:
            raise HTTPException(400, "Fill these in Settings first: " + ", ".join(m.replace("_", " ") for m in missing))
        args = ["run", "-p", *platforms]
        if body.get("dry_run"):
            args.append("--dry-run")
        if body.get("max"):
            args += ["--max", str(int(body["max"]))]
        p.runner.start("run", args)
        return p.runner.state()

    @app.post("/api/p/{pid}/login")
    def login(pid: str):
        p = get(pid)
        p.runner.start("login", ["login"])
        return p.runner.state()

    @app.get("/api/p/{pid}/waiting")
    def waiting_tabs(pid: str):
        """Tabs the running bot left open for you (empty when it isn't running)."""
        p = get(pid)
        if not p.runner.state()["running"]:
            return []
        f = p.resolve((p.cfg().get("paths") or {}).get("answer_cache"), "data/answers.json").parent / "waiting.json"
        data = read_json(f)
        return data if isinstance(data, list) else []

    @app.post("/api/p/{pid}/check")
    def check(pid: str):
        p = get(pid)
        p.runner.start("check", ["check"])
        return p.runner.state()

    @app.post("/api/p/{pid}/stop")
    def stop(pid: str):
        p = get(pid)
        p.runner.stop()
        return p.runner.state()

    @app.post("/api/p/{pid}/respond")
    async def respond(pid: str, request: Request):
        p = get(pid)
        p.runner.respond((await request.json()).get("text", ""))
        return p.runner.state()

    @app.get("/api/p/{pid}/logs")
    def logs(pid: str, since: int = 0):
        p = get(pid)
        return {"lines": p.runner.logs(since), "runner": p.runner.state()}

    return app


def serve(base: Path, port: int = 8765, open_browser: bool = True) -> None:
    import uvicorn

    base = Path(base).resolve()
    base.mkdir(parents=True, exist_ok=True)
    app = create_app(base)
    url = f"http://127.0.0.1:{port}"
    print(f"Dashboard: {url}   (profiles in {base})   Ctrl+C to stop")
    if open_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
