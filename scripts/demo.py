"""Run a reproducible, network-free retrieval and citation check in a temporary library."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from paper_triage.qa import GroundedQA

# Constructed inputs for the retrieval tests. These IDs are placeholders, not literature references.
SAMPLES = [
    ("Multi-agent planning", "A multi-agent team shares a task plan before coordinating its actions."),
    ("Reviewing multi-agent systems", "Multi-agent teams use a separate reviewer to check claims."),
    ("Agent evaluation", "A benchmark for a single agent checks tool use on fixed tasks."),
]


def main():
    papers = [
        {"id": f"9901.{i:05}", "published": "2099-01-01", "title": title, "abstract": text}
        for i, (title, text) in enumerate(SAMPLES, 1)
    ]

    def fixture_session(stats, progress):
        def reply(role, instructions, payload, **options):
            first = payload["evidence"][0]
            return {
                "claims": [
                    {"ref": 1, "text": "样例描述了多个智能体协作。", "quote": first["snippet"]},
                    {"ref": 2, "text": "准确率达 99%。", "quote": payload["evidence"][1]["snippet"]},
                ]
            }

        return reply

    with TemporaryDirectory() as folder:
        library = SimpleNamespace(root=Path(folder), library=lambda: papers, saved=list)
        assistant = GroundedQA(library, session=fixture_session)
        stats = assistant.refresh()
        result = assistant.query({"question": "多智能体", "ai": True})
        ids = [h["id"] for h in result["hits"]]
        follow = assistant.query({"previous": "多智能体", "previousIds": ids, "question": "第二篇"})
        if len(ids) != 2 or follow["hits"][0]["id"] != ids[1]:
            raise RuntimeError("Unexpected retrieval result")
        if not result["warning"] or not result["answer"] or "99" in result["answer"]:
            raise RuntimeError("Unexpected citation check result")
        print("合成数据 · 固定模型回复 · 全程离线")
        print(f"索引 {stats['papers']} 篇，命中 {len(ids)} 篇，按编号追问命中 1 篇")
        print(result["answer"], result["warning"])
        print("未通过的样例含原文不存在的 99% 数字。")


if __name__ == "__main__":
    main()
