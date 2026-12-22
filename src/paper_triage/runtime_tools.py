import ast
import difflib
import json
from pathlib import Path

from mini_harness.tools.base import Tool, ToolRegistry
from pydantic import BaseModel, ConfigDict, Field

from .sandbox import verify
from .storage import digest, emit, write_json


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Empty(Args):
    pass


class Read(Args):
    path: str
    offset: int = Field(default=1, ge=1)
    limit: int = Field(default=150, ge=1, le=200)


class Search(Args):
    query: str = Field(min_length=1, max_length=120)


class Repair(Args):
    path: str
    content: str = Field(min_length=1, max_length=24000)
    diagnosis: str = Field(min_length=1, max_length=1500)


def build_registry(folder: Path, state, verifier=verify):
    work = folder / "workspace"
    allowed = {"collector.py", "CONTRACT.md", "run.log", "sample.json"}
    registry = ToolRegistry()

    def resolve(name):
        if name not in allowed:
            raise ValueError("仅可读取此样例的 collector.py、CONTRACT.md、run.log、sample.json")
        p = work / name
        if p.is_symlink() or p.resolve().parent != work.resolve():
            raise ValueError("文件路径越界")
        return p

    def read(args):
        rows = resolve(args.path).read_text(encoding="utf-8").splitlines()
        return "\n".join(
            f"{i + 1}: {line}"
            for i, line in enumerate(rows)
            if args.offset <= i + 1 < args.offset + args.limit
        )

    def search(args):
        hits = []
        for name in sorted(allowed):
            for i, line in enumerate(resolve(name).read_text(encoding="utf-8").splitlines(), 1):
                if args.query.casefold() in line.casefold():
                    hits.append(f"{name}:{i}: {line}")
        return "\n".join(hits)[:6000] or "无匹配"

    def test(_):
        before = digest(resolve("collector.py").read_text(encoding="utf-8"))
        result = verifier(work)
        state["tested_sha256"] = before
        state["last_test"] = result
        emit(folder, "verification", source="agent_tool", result=result)
        return json.dumps(result, ensure_ascii=False)

    def propose(args):
        if args.path != "collector.py":
            raise ValueError("只允许提出 collector.py 修改；测试与数据契约不可改")
        if not state.get("last_test") or state["last_test"].get("infrastructure_error"):
            raise ValueError("先运行固定验收复现问题；基础设施失败不能当成代码故障")
        # Text files are read with universal newlines on every platform.
        args.content = args.content.replace("\r\n", "\n").replace("\r", "\n")
        ast.parse(args.content)
        before = resolve(args.path).read_text(encoding="utf-8")
        if digest(before) != state.get("tested_sha256"):
            raise ValueError("当前文件缺少对应的验收记录，请重新执行 run_tests")
        if before == args.content:
            raise ValueError("修改内容与当前文件相同")
        proposal_id = digest(before + "\0" + args.content)[:20]
        proposal = {
            "id": proposal_id,
            "path": args.path,
            "base_sha256": digest(before),
            "content_sha256": digest(args.content),
            "content": args.content,
            "diagnosis": args.diagnosis,
            "diff": "".join(
                difflib.unified_diff(
                    before.splitlines(keepends=True),
                    args.content.splitlines(keepends=True),
                    fromfile="before/collector.py",
                    tofile="after/collector.py",
                )
            ),
        }
        write_json(folder / "proposals" / f"{proposal_id}.json", proposal)
        state["proposal_id"] = proposal_id
        state["status"] = "awaiting_approval"
        emit(
            folder,
            "proposal_created",
            proposal_id=proposal_id,
            base_sha256=proposal["base_sha256"],
            content_sha256=proposal["content_sha256"],
        )
        return json.dumps(
            {
                "status": "awaiting_approval",
                "proposal_id": proposal_id,
                "message": "仅生成差异，尚未修改工作文件。等待用户确认。",
            },
            ensure_ascii=False,
        )

    tools = [
        ("list_files", "列出可读取的脱敏样例文件", Empty, lambda _: "\n".join(sorted(allowed))),
        ("read_file", "读取工作文件，返回带行号的文本；测试与密钥不在可读范围", Read, read),
        ("search_text", "在允许读取的文件里进行普通文本检索，不执行正则或代码", Search, search),
        ("run_tests", "在无网络 Docker 容器执行当前任务的固定验收，不能修改测试", Empty, test),
        (
            "propose_repair",
            "提交 collector.py 的完整新代码和简短诊断；保存差异并暂停，绝不直接改文件",
            Repair,
            propose,
        ),
    ]
    for name, description, model, handler in tools:
        registry.register(
            Tool(
                name=name,
                description=description,
                parameters=model.model_json_schema(),
                args_model=model,
                handler=handler,
            )
        )
    return registry
