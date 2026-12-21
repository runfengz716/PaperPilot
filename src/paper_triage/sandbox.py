import json
import os
import subprocess
import time
import uuid
from pathlib import Path

from .storage import digest

VERIFIER = Path(__file__).with_name("verifier.py")


def verify(work: Path, image: str | None = None, timeout: int = 25, *, collection=False):
    """No host execution fallback: candidate runs in a disposable offline container."""
    image = image or os.environ.get("PAPER_TRIAGE_IMAGE", "python:3.12-slim")
    script = VERIFIER.with_name("collection_verifier.py") if collection else VERIFIER
    size = 6 if collection else 8
    expected = digest(script.read_text(encoding="utf-8"))
    candidate_hash = digest((work / "collector.py").read_text(encoding="utf-8"))
    name = "paper-triage-" + uuid.uuid4().hex[:12]
    argv = [
        "docker",
        "run",
        "--rm",
        "--name",
        name,
        "--network",
        "none",
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--pids-limit",
        "64",
        "--memory",
        "128m",
        "--cpus",
        "1",
        "--user",
        "65534:65534",
        "--tmpfs",
        "/tmp:rw,noexec,size=16m",
        "--mount",
        f"type=bind,source={work.resolve()},target=/work,readonly",
        "--mount",
        f"type=bind,source={script.resolve()},target=/verifier.py,readonly",
        image,
        "python",
        "-I",
        "-B",
        "/verifier.py",
    ]
    start = time.monotonic()
    try:
        completed = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        lines = [line for line in completed.stdout.splitlines() if line.startswith("PAPER_TRIAGE_RESULT=")]
        if completed.returncode != 0 or len(lines) != 1:
            result = {
                "passed": False,
                "infrastructure_error": True,
                "error": "Docker 验收未返回有效结果；请检查 Docker Desktop 和镜像。",
                "detail": completed.stderr[-1000:],
            }
        else:
            result = json.loads(lines[0].split("=", 1)[1])
            if result.get("total") != size or len(result.get("tests", [])) != size:
                result = {"passed": False, "error": f"验收未完成全部 {size} 项检查", "detail": result}
            else:
                result["passed"] = all(t.get("passed") is True for t in result["tests"])
    except (ValueError, TypeError, AttributeError):
        result = {"passed": False, "error": "测试返回格式错误", "infrastructure_error": True}
    except (subprocess.TimeoutExpired, FileNotFoundError) as exc:
        result = {
            "passed": False,
            "infrastructure_error": True,
            "error": "隔离验收超时或 Docker 不可用",
            "type": type(exc).__name__,
        }
    finally:
        try:
            subprocess.run(
                ["docker", "rm", "-f", name],
                capture_output=True,
                timeout=8,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
    result["elapsed_seconds"] = round(time.monotonic() - start, 2)
    result["verifier_sha256"] = expected
    result["candidate_sha256"] = candidate_hash
    if digest((work / "collector.py").read_text(encoding="utf-8")) != candidate_hash:
        result = {"passed": False, "error": "测试期间候选文件发生变化，请重新验收"}
    if digest(script.read_text(encoding="utf-8")) != expected:
        result = {"passed": False, "error": "验收器完整性发生变化"}
    return result
