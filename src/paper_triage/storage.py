import hashlib
import json
import os
import re
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / ".local" / "runs"


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def load_run(run_id: str, root: Path = RUNS):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", run_id):
        raise ValueError("无效任务编号")
    folder = root / run_id
    return folder, json.loads((folder / "state.json").read_text(encoding="utf-8"))


def save_run(folder: Path, state):
    state["updated_at"] = time.time()
    write_json(folder / "state.json", state)


def emit(folder: Path, event: str, **fields):
    # Deliberately excludes model reasoning_content, credentials and raw HTTP errors.
    with (folder / "trace.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(
            json.dumps({"timestamp": time.time(), "event": event, **fields}, ensure_ascii=False) + "\n"
        )


@contextmanager
def run_lock(folder: Path):
    lock = folder / ".lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise RuntimeError("该任务正在执行；不要同时审批或恢复同一任务。") from exc
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        yield
    finally:
        lock.unlink(missing_ok=True)


def new_id():
    return time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
