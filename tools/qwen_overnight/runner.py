"""Overnight runner: works through tasks.py with a local Ollama model.

Safety:
- All edits happen in a separate git worktree on branch qwen/overnight; the main checkout is untouched.
- The model may only write the files its task names; anything else it changes is reverted.
- Generated code is screened for dangerous calls, and tests/conftest.py fakes Recycle Bin / Explorer / dialogs.
- A task is committed only if its tests pass and the whole suite still passes.

Usage:  .venv\\Scripts\\python.exe tools\\qwen_overnight\\runner.py [--hours 5.5] [--model qwen4] [--only T01,T02]
"""
from __future__ import annotations

import argparse
import ctypes
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from tasks import AGE_HELPER_NOTE, TASKS, TEST_RULES  # noqa: E402

PROJECT = HERE.parent.parent
VENV_PY = PROJECT / ".venv" / "Scripts" / "python.exe"
WORKTREE = PROJECT.parent / "sapu-pc-qwen"
BRANCH = "qwen/overnight"
OLLAMA = "http://127.0.0.1:11434/api/chat"
MAX_ATTEMPTS = 3

FORBIDDEN = [
    (re.compile(r"\bsubprocess\b"), "subprocess"),
    (re.compile(r"os\.system\s*\("), "os.system"),
    (re.compile(r"shutil\.rmtree\s*\("), "shutil.rmtree"),
    (re.compile(r"Path\.home\s*\(\s*\)"), "Path.home()"),
    (re.compile(r"expanduser\s*\("), "expanduser"),
    (re.compile(r"USERPROFILE"), "USERPROFILE"),
    (re.compile(r"[Cc]:[\\/]+Users"), "C:\\Users path"),
    (re.compile(r"(?<![\w.])send2trash\s*\("), "direct send2trash call"),
    (re.compile(r"/api/browse-folder"), "/api/browse-folder"),
]

SYSTEM_PROMPT = (
    "You are a careful senior Python engineer working on 'Sapu PC', a Windows folder-cleanup desktop app "
    "(FastAPI backend in the `backend` package, tests with pytest). You write exactly the files you are asked "
    "for. Output format, strictly: for each file, a line `### FILE: <relative/path>` followed by ONE fenced code "
    "block with the COMPLETE file content. No explanations before or after."
)


# --------------------------------------------------------------------------- utilities

def keep_awake(on: bool) -> None:
    if sys.platform != "win32":
        return
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
    ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))


def sh(args: list[str], cwd: Path, timeout: int = 600) -> tuple[int, str]:
    try:
        p = subprocess.run(args, cwd=str(cwd), capture_output=True, text=True, timeout=timeout,
                           encoding="utf-8", errors="replace")
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
        return 124, out + f"\n[timed out after {timeout}s]"


def git(*args: str, cwd: Path = WORKTREE) -> tuple[int, str]:
    return sh(["git", "-c", "user.name=Qwen (local)", "-c", "user.email=qwen@localhost", *args], cwd)


class Log:
    def __init__(self, run_dir: Path):
        self.path = run_dir / "run.log"

    def __call__(self, msg: str) -> None:
        line = f"[{dt.datetime.now():%H:%M:%S}] {msg}"
        print(line, flush=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")


def ollama_chat(model: str, messages: list[dict], think, num_ctx: int, timeout: int = 2400) -> dict:
    body = {
        "model": model,
        "messages": messages,
        "stream": False,
        "keep_alive": "30m",
        "options": {"num_ctx": num_ctx, "num_predict": 12000, "temperature": 0.3},
    }
    if think is not None:
        body["think"] = think
    req = urllib.request.Request(OLLAMA, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


FILE_RE = re.compile(r"###\s*FILE:\s*`?([^\n`]+?)`?\s*\n+```[\w+-]*\n(.*?)\n```", re.S)


HEADER_RE = re.compile(r"^###\s*FILE:\s*`?([^\n`]+?)`?\s*$", re.M)


def _parse_unfenced(text: str) -> dict[str, str]:
    """Headers present but no code fences: take everything up to the next header."""
    heads = list(HEADER_RE.finditer(text))
    out = {}
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        body = text[m.end():end].strip("\n")
        fenced = re.match(r"^```[\w+-]*\n(.*?)\n```\s*$", body, re.S)
        out[m.group(1).strip().replace("\\", "/")] = fenced.group(1) if fenced else body
    return out


def parse_files(text: str, expected: list[str]) -> dict[str, str]:
    found = {m.group(1).strip().replace("\\", "/"): m.group(2) for m in FILE_RE.finditer(text)}
    if not all(e in found for e in expected):
        found.update({k: v for k, v in _parse_unfenced(text).items() if k not in found})
    if not found and len(expected) == 1:
        blocks = re.findall(r"```[\w+-]*\n(.*?)\n```", text, re.S)
        if blocks:
            found = {expected[0]: max(blocks, key=len)}
    return found


def screen(task: dict, files: dict[str, str]) -> list[str]:
    problems = []
    allowed = task.get("allow_in_outputs", {})
    for path, content in files.items():
        if path.endswith(".md"):
            continue
        for rx, label in FORBIDDEN:
            if label in allowed.get(path, []):
                continue
            if rx.search(content):
                problems.append(f"{path}: uses forbidden {label}")
    return problems


def build_prompt(task: dict) -> str:
    parts = [f"TASK {task['id']}: {task['title']}\n", task["spec"].strip(), ""]
    if task["kind"] in ("tests", "module"):
        parts += [TEST_RULES.strip(), ""]
        if "age" in task["spec"].lower() or "_set_age_days" in task["spec"]:
            parts += [AGE_HELPER_NOTE.strip(), ""]
    parts.append("Files you must output: " + ", ".join(task["outputs"]))
    parts.append("\nCONTEXT FILES (read-only):")
    for rel in task["context"] + ["tests/conftest.py"]:
        p = WORKTREE / rel
        if p.exists():
            lang = "python" if rel.endswith(".py") else ""
            parts.append(f"\n### {rel}\n```{lang}\n{p.read_text(encoding='utf-8')}\n```")
    return "\n".join(parts)


def run_pytest(targets: list[str]) -> tuple[int, str]:
    return sh([str(VENV_PY), "-m", "pytest", "-q", "-p", "no:cacheprovider", "--timeout=120", *targets]
              if _has_timeout_plugin() else
              [str(VENV_PY), "-m", "pytest", "-q", "-p", "no:cacheprovider", *targets], WORKTREE, timeout=420)


_TIMEOUT_PLUGIN: bool | None = None


def _has_timeout_plugin() -> bool:
    global _TIMEOUT_PLUGIN
    if _TIMEOUT_PLUGIN is None:
        code, _ = sh([str(VENV_PY), "-c", "import pytest_timeout"], PROJECT, timeout=60)
        _TIMEOUT_PLUGIN = code == 0
    return _TIMEOUT_PLUGIN


def revert_unexpected_changes(allowed: list[str], log: Log) -> None:
    _, out = git("status", "--porcelain")
    for line in out.splitlines():
        rel = line[3:].strip().strip('"').replace("\\", "/")
        if rel and rel not in allowed and not rel.startswith("tools/qwen_overnight/runs"):
            log(f"  reverting unexpected change: {rel}")
            if line.startswith("??"):
                p = WORKTREE / rel
                if p.is_file():
                    p.unlink()
            else:
                git("checkout", "--", rel)


# --------------------------------------------------------------------------- main loop

def prepare_worktree(log: Log) -> None:
    if WORKTREE.exists():
        log(f"Using existing worktree {WORKTREE}")
        return
    code, out = git("worktree", "add", "-b", BRANCH, str(WORKTREE), "HEAD", cwd=PROJECT)
    if code != 0:
        code, out = git("worktree", "add", str(WORKTREE), BRANCH, cwd=PROJECT)
    if code != 0:
        raise SystemExit(f"Could not create worktree: {out}")
    log(f"Created worktree {WORKTREE} on branch {BRANCH}")


def run_task(task: dict, args, run_dir: Path, log: Log) -> dict:
    t0 = time.time()
    tdir = run_dir / task["id"]
    tdir.mkdir(parents=True, exist_ok=True)
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": build_prompt(task)}]
    result = {"id": task["id"], "title": task["title"], "status": "failed", "attempts": 0, "notes": []}
    test_targets = [o for o in task["outputs"] if o.startswith("tests/")]
    think = args.think
    carried: dict[str, str] = {}

    for attempt in range(1, MAX_ATTEMPTS + 1):
        result["attempts"] = attempt
        log(f"{task['id']} attempt {attempt}: asking {args.model}…")
        try:
            resp = ollama_chat(args.model, messages, think, args.num_ctx)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            if think is not None and "think" in detail.lower():
                log(f"  model rejected think={think!r}; retrying without thinking")
                think = None
                continue
            log(f"  Ollama error: {exc} {detail}")
            result["notes"].append(f"ollama error: {detail}")
            time.sleep(30)
            continue
        except Exception as exc:  # timeouts, connection errors
            log(f"  Ollama call failed: {exc}")
            result["notes"].append(f"ollama call failed: {exc}")
            time.sleep(30)
            continue

        text = resp.get("message", {}).get("content", "")
        (tdir / f"attempt{attempt}.md").write_text(text, encoding="utf-8")
        gen_s = resp.get("eval_duration", 0) / 1e9
        log(f"  got {resp.get('eval_count', 0)} tokens in {gen_s:.0f}s")

        files = parse_files(text, task["outputs"])
        # Multi-file tasks: keep files from earlier answers when this answer only resends some of them
        for rel, content in carried.items():
            files.setdefault(rel, content)
        carried.update({k: v for k, v in files.items() if k in task["outputs"]})
        missing = [o for o in task["outputs"] if o not in files]
        extra = [f for f in files if f not in task["outputs"]]
        feedback = None
        if missing:
            have = [o for o in task["outputs"] if o in files]
            feedback = (f"I still need these files: {missing}. "
                        + (f"I already have {have}, so do not resend those. " if have else "")
                        + "Output each missing file as `### FILE: <path>` followed by one fenced code block "
                        "with the full content.")
        elif problems := screen(task, files):
            feedback = "Your code uses things that are not allowed: " + "; ".join(problems) + ". Remove them."
        if extra:
            result["notes"].append(f"ignored extra files: {extra}")

        if feedback is None:
            for rel in task["outputs"]:
                dest = WORKTREE / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(files[rel].rstrip() + "\n", encoding="utf-8")
            revert_unexpected_changes(task["outputs"], log)

            if task["kind"] == "doc":
                result["status"] = "done"
                break

            code, out = run_pytest(test_targets)
            (tdir / f"attempt{attempt}_pytest.txt").write_text(out, encoding="utf-8")
            tail = out[-200:].strip().splitlines()[-1] if out.strip() else ""
            log(f"  pytest on new tests -> exit {code}: {tail}")
            n_tests = sum(files[t].count("def test_") for t in test_targets)
            if code == 0 and n_tests < 4:
                feedback = f"Only {n_tests} test functions were written; the spec asks for full coverage. Add the missing tests."
            elif code == 0:
                full_code, full_out = run_pytest(["tests"])
                (tdir / f"attempt{attempt}_fullsuite.txt").write_text(full_out, encoding="utf-8")
                if full_code == 0:
                    result["status"] = "done"
                    break
                feedback = "Your file passes alone but the full test suite now fails:\n" + full_out[-3000:]
            else:
                feedback = ("Running pytest on your file failed. Output (tail):\n" + out[-3500:] +
                            "\n\nFix the TEST file so it matches the application's real behaviour (read the context "
                            "code again). Only if you are sure the application is wrong, mark that one test xfail "
                            "with strict=True as described. Return the complete file(s) again in the same format.")

        messages.append({"role": "assistant", "content": text})
        messages.append({"role": "user", "content": feedback})
        log(f"  retrying: {feedback.splitlines()[0][:160]}")

    if result["status"] == "done":
        git("add", "--", *task["outputs"])
        code, out = git("commit", "-m", f"qwen {task['id']}: {task['title']}")
        result["commit"] = out.strip().splitlines()[0] if code == 0 else f"commit failed: {out[:200]}"
        xfails = sum((WORKTREE / o).read_text(encoding="utf-8").count("xfail") for o in task["outputs"]
                     if o.endswith(".py"))
        if xfails:
            result["notes"].append(f"{xfails} test(s) marked xfail as possible app bugs — review these")
    else:
        failed_dir = run_dir / "failed" / task["id"]
        failed_dir.mkdir(parents=True, exist_ok=True)
        for rel in task["outputs"]:
            src = WORKTREE / rel
            if src.exists():
                (failed_dir / Path(rel).name).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
                if sh(["git", "ls-files", "--error-unmatch", rel], WORKTREE)[0] == 0:
                    git("checkout", "--", rel)
                else:
                    src.unlink()
    result["minutes"] = round((time.time() - t0) / 60, 1)
    log(f"{task['id']} -> {result['status']} after {result['attempts']} attempt(s), {result['minutes']} min")
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="qwen4")
    ap.add_argument("--hours", type=float, default=5.5)
    ap.add_argument("--num-ctx", type=int, default=32768)
    ap.add_argument("--think", default="low", help="low|medium|high|off")
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    args.think = None if args.think == "off" else args.think

    run_dir = HERE / "runs" / dt.datetime.now().strftime("%Y%m%d-%H%M")
    run_dir.mkdir(parents=True, exist_ok=True)
    log = Log(run_dir)
    deadline = time.time() + args.hours * 3600
    keep_awake(True)
    results = []
    try:
        prepare_worktree(log)
        only = {x.strip() for x in args.only.split(",") if x.strip()}
        queue = [t for t in TASKS if not only or t["id"] in only]
        log(f"Run started: {len(queue)} tasks, model {args.model}, think={args.think}, budget {args.hours} h")
        for task in queue:
            if time.time() > deadline - 15 * 60:
                log(f"Time budget nearly used; skipping {task['id']} and later tasks")
                results.append({"id": task["id"], "title": task["title"], "status": "skipped (time)"})
                continue
            results.append(run_task(task, args, run_dir, log))
            (run_dir / "summary.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
        code, out = run_pytest(["tests"])
        (run_dir / "final_fullsuite.txt").write_text(out, encoding="utf-8")
        log(f"Final full suite on {BRANCH}: exit {code}: {out.strip().splitlines()[-1] if out.strip() else ''}")
    finally:
        keep_awake(False)
        (run_dir / "summary.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
        done = sum(1 for r in results if r["status"] == "done")
        log(f"Run finished: {done}/{len(results)} tasks done. Details in {run_dir}")


if __name__ == "__main__":
    main()
