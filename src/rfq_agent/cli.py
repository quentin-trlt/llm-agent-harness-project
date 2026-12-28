import argparse
import asyncio
import json
from datetime import date
from pathlib import Path

from .config import Settings
from .data_sources.agridata import build_market_prices
from .evaluation import evaluate, load_scenarios, summarize
from .harness.agent import Agent


def _print_state(state) -> None:
    print(json.dumps(state.public_result(), indent=2, ensure_ascii=False))
    print("\n" + state.response)


async def _run(args: argparse.Namespace) -> int:
    if args.command == "fetch-prices":
        years = list(range(args.from_year, args.to_year + 1))
        counts = build_market_prices(Settings.from_env().data_dir, years, offline=args.offline)
        print(json.dumps({"months_per_product": counts}, indent=2))
        return 0
    overrides = {"today": date.fromisoformat(args.today)} if getattr(args, "today", None) else {}
    agent = Agent(Settings.from_env(**overrides))
    if args.command == "run":
        _print_state(await agent.start(args.request))
        return 0
    if args.command == "resume":
        _print_state(await agent.resume(args.task_id, args.reply))
        return 0
    if args.command == "evaluate":
        scenarios = load_scenarios(Path(args.scenarios), args.split)
        record = Path(args.record) if args.record else None
        rows = await evaluate(agent, scenarios, with_baseline=not args.no_baseline, record_dir=record)
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"summary": summarize(rows), "rows": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(summarize(rows), indent=2))
        return 0
    return 2


def main() -> None:
    parser = argparse.ArgumentParser(prog="rfq-agent", description="RFQ preparation agent harness")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="start a task from a buyer request")
    run.add_argument("request")
    resume = sub.add_parser("resume", help="answer a paused task (clarification or approval)")
    resume.add_argument("task_id")
    resume.add_argument("reply")
    ev = sub.add_parser("evaluate", help="run the annotated scenarios against the harness and the baseline")
    ev.add_argument("--scenarios", default="scenarios/scenarios.jsonl")
    ev.add_argument("--split", default="dev", choices=["dev", "test", "all"])
    ev.add_argument("--today", default="2026-12-26", help="reference date the scenarios were annotated for")
    ev.add_argument("--out", default="artifacts/evaluation.json")
    ev.add_argument("--no-baseline", action="store_true")
    ev.add_argument("--record", help="save every model answer to this folder, one JSON file per scenario")
    fetch = sub.add_parser("fetch-prices", help="rebuild data/market_prices.csv from the EU Agri-food Data Portal")
    fetch.add_argument("--from-year", type=int, default=2025)
    fetch.add_argument("--to-year", type=int, default=date.today().year)
    fetch.add_argument("--offline", action="store_true", help="use only the cached raw answers")
    for p in (run, resume):
        p.add_argument("--today")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(_run(args)))


if __name__ == "__main__":
    main()
