"""End-to-end evaluation on disposable synthetic fixtures, never on user projects."""

import argparse
import json
import time

from paper_triage.engine import approve, create_run, diagnose
from paper_triage.fixtures import CASES
from paper_triage.storage import ROOT

p = argparse.ArgumentParser()
p.add_argument("--mode", choices=["offline", "live"], default="offline")
p.add_argument("--cases", nargs="+", choices=list(CASES), default=list(CASES))
p.add_argument("--approve-fixtures", action="store_true")
args = p.parse_args()
rows = []
for case in args.cases:
    start = time.monotonic()
    run_id = create_run(case, args.mode)
    state = diagnose(run_id)
    if state["status"] == "awaiting_approval" and args.approve_fixtures:
        state = approve(run_id, state["proposal_id"])
    rows.append(
        {
            "case": case,
            "run_id": run_id,
            "mode": args.mode,
            "status": state["status"],
            "steps": state["steps"],
            "tokens": state["usage"].get("total_tokens", 0),
            "seconds": round(time.monotonic() - start, 2),
            "tests_passed": state.get("last_test", {}).get("passed_count", 0),
            "tests_total": 8,
        }
    )
    print(json.dumps(rows[-1], ensure_ascii=False), flush=True)
folder = ROOT / "reports"
folder.mkdir(exist_ok=True)
file = folder / (time.strftime("%Y%m%d-%H%M%S") + "-" + args.mode + ".json")
file.write_text(
    json.dumps(
        {
            "mode": args.mode,
            "synthetic": True,
            "auto_approved_disposable_fixtures": args.approve_fixtures,
            "model_performance_evidence": args.mode == "live",
            "cases": rows,
        },
        ensure_ascii=False,
        indent=2,
    ),
    encoding="utf-8",
)
print(str(file))
