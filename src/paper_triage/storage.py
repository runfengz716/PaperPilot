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


def replace_text(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    # A shared .tmp can be renamed by another writer before this write finishes.
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        for attempt in range(6):
            try:
                os.replace(tmp, path)
                break
            except PermissionError as exc:
                # On Windows a reader or a simultaneous rename can briefly
                # deny FILE_SHARE_DELETE. Never truncate the destination.
                if getattr(exc, "winerror", None) not in (5, 32) or attempt == 5:
                    raise
                time.sleep(0.01 * 2**attempt)
    finally:
        tmp.unlink(missing_ok=True)


def write_json(path: Path, data):
    replace_text(path, json.dumps(data, ensure_ascii=False, indent=2))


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
    # Kernel ownership survives concurrent opens but ends even on abrupt exit.
    # Never unlink the lock file: two handles could then lock different inodes.
    with (folder / ".lock").open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("该任务正在执行；不要同时审批或恢复同一任务。") from exc
        yield


def new_id():
    return time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
