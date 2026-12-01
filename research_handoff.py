"""Publish a compact, aggregate-only discovery handoff to the private repo.

No broker requests, daily price/return uploads, or holdout evaluation.
Use --publish explicitly to commit and push only the generated report.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import pandas as pd

FILES = ("folds.csv", "rank.csv", "statistics.csv", "candidates.json", "passive_weights.csv")
RANK = "id family median_sharpe mean_return worst_dd trades positive halts screen".split()
FOLDS = "id fold return_pct sharpe max_dd_pct trades profit_factor ending_equity".split()
STATS = "id benchmark block sessions hypotheses draws mean_daily_excess_bps ci_low_bps ci_high_bps p_raw p_holm degenerate".split()
WEIGHTS = "id fold weight cal_start cal_end evaluation_start strategy_vol matched_vol".split()
TARGET = Path("research_reports/latest.json")
REMOTE = "https://github.com/colecarroll819-dotcom/GirtPrime.git"
BRANCH = "integration/v0.6"


def records(frame, cols):
    return json.loads(frame[cols].to_json(orient="records", double_precision=10))


def build(run):
    run = Path(run)
    manifest = json.loads((run / "manifest.json").read_bytes())
    if (manifest.get("status") != "discovery_complete"
            or manifest.get("mode") != "UNVERIFIED_VENDOR_DISCOVERY"
            or manifest.get("holdout_evaluated") is not False
            or manifest.get("live_eligible") is not False):
        raise ValueError("Only completed real-data discovery runs are accepted")
    import io
    inputs = {}
    for name in FILES:
        data = (run / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != manifest["output_hashes"].get(name):
            raise ValueError("Hash mismatch: " + name)
        inputs[name] = data
    candidate = json.loads(inputs["candidates.json"])
    ids = candidate["ids"]
    if (candidate.get("approved") is not False or candidate.get("holdout_evaluated") is not False
            or len(ids) != manifest["candidate_count"] or len(set(ids)) != len(ids)):
        raise ValueError("Invalid candidate manifest")
    rank, folds, stats, weights = (pd.read_csv(io.BytesIO(inputs[f])) for f in
                                  ("rank.csv", "folds.csv", "statistics.csv", "passive_weights.csv"))
    config_ids = {c["id"] for c in manifest["configs"]}
    if (set(rank.id) != config_ids or rank.id.duplicated().any()
            or not set(ids) <= config_ids or not set(ids) <= set(rank[rank.screen == True].id)):
        raise ValueError("Rank/candidate mismatch")
    if (set(folds.id) != config_ids | {"SPY", "cash"} or folds.duplicated(["id", "fold"]).any()
            or len(folds) != (len(config_ids) + 2) * 3
            or set(weights.id) != config_ids or weights.duplicated(["id", "fold"]).any()
            or len(weights) != len(config_ids) * 3
            or set(stats.id) != config_ids or stats.duplicated(["id", "benchmark", "block"]).any()
            or len(stats) != len(config_ids) * 9
            or set(stats.benchmark) != {"cash", "spy", "matched"}
            or set(stats.block) != {5, 10, 20}):
        raise ValueError("Incomplete research tables")
    significant = stats[(stats.p_holm <= .05) & (stats.mean_daily_excess_bps > 0) & (stats.degenerate == False)]
    summary = []
    for (benchmark, block), group in stats.groupby(["benchmark", "block"]):
        matched = significant[(significant.benchmark == benchmark) & (significant.block == block)]
        summary.append(dict(benchmark=benchmark, block=int(block), positive_holm_005=len(matched),
                            ids=sorted(matched.id.tolist())))
    config_keys = ("id", "family", "lookback", "stop", "target", "risk", "ml")
    return dict(schema=1, mode="AGGREGATE_DISCOVERY_ONLY", holdout_evaluated=False, live_eligible=False,
                market_batch=manifest["market_batch"], market_sha256=manifest["market_sha256"],
                manifest_sha256=hashlib.sha256((run / "manifest.json").read_bytes()).hexdigest(),
                folds=manifest["folds"], holdout_sessions=manifest["holdout_sessions"],
                capital=manifest["capital"], bps=manifest["bps"],
                configuration_count=len(rank), screened_count=int((rank.screen == True).sum()),
                candidate_ids=ids, candidate_configs=[{k:c[k] for k in config_keys if k in c}
                    for c in manifest["configs"] if c["id"] in ids],
                family_counts={str(k):int(v) for k,v in rank.groupby("family").size().items()},
                candidate_ranks=records(rank[rank.id.isin(ids)], RANK),
                top_ranks=records(rank.head(12), RANK),
                fold_metrics=records(folds[folds.id.isin(ids + ["SPY", "cash"])], FOLDS),
                candidate_statistics=records(stats[stats.id.isin(ids)], STATS),
                passive_weights=records(weights[weights.id.isin(ids)], WEIGHTS),
                significance_summary=summary,
                limitations=["Exploratory adjusted-price simulation, not live or holdout performance.",
                             "Holm correction covers this experiment, not all historical research.",
                             "Only aggregate metrics are exported; raw prices and daily returns remain local."])


def git(*args, capture=False):
    return subprocess.run(["git", *args], check=True, text=True,
                          stdout=subprocess.PIPE if capture else None).stdout


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run")
    p.add_argument("--publish", action="store_true", help="Commit and push aggregate report to private GirtPrime repo")
    a = p.parse_args()
    report = build(a.run)
    payload = json.dumps(report, indent=2, allow_nan=False) + "\n"
    if not a.publish:
        print(payload)
        return
    if (git("rev-parse", "--show-prefix", capture=True).strip()
            or git("branch", "--show-current", capture=True).strip() != BRANCH
            or git("remote", "get-url", "origin", capture=True).strip() != REMOTE
            or git("remote", "get-url", "--push", "origin", capture=True).strip() != REMOTE
            or git("status", "--porcelain", capture=True).strip()):
        raise ValueError("Run from clean canonical repository root on integration/v0.6")
    TARGET.parent.mkdir(exist_ok=True)
    TARGET.write_text(payload, encoding="utf-8")
    git("add", "--", str(TARGET))
    if git("diff", "--cached", "--name-only", capture=True).strip():
        git("commit", "-m", "Publish aggregate discovery research handoff", "--", str(TARGET))
    git("push", "origin", BRANCH)
    print("Published research_reports/latest.json. No raw market data or credentials uploaded.")


if __name__ == "__main__":
    main()
