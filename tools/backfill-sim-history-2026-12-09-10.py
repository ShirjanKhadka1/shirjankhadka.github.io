#!/usr/bin/env python3
"""Backfill simulator-history rows for 2026-12-09 and 2026-12-10.

Run inside a full shirjankhadka.github.io checkout. Source of truth:
  * validated-close live.json snapshots in git history:
      2026-12-09  56e871ae (PR #814)
      2026-12-10  58d945dd (PR #824)
    for high, low, close (ltp), volume and turnover;
  * nepse-chart/data/daily-ohlc/{SYM}.json for the open already published
    by the daily-OHLC lane (open_src=prev_close for both sessions).
The script refuses to overwrite a differing existing history row, verifies
daily/live OHLCV agreement, inserts only the two missing sessions, keeps
rows sorted, and leaves `updated` at the newest row's session date.
"""
import argparse
import json
import os
import subprocess
import sys

SESSIONS = {
    "2026-12-09": "56e871ae",
    "2026-12-10": "58d945dd",
}
EXPECTED_COUNTS = {"2026-12-09": 364, "2026-12-10": 361}


def load_json(path):
    with open(path) as f:
        return json.load(f)


def git_show(repo, rev, path):
    out = subprocess.check_output(
        ["git", "-C", repo, "show", f"{rev}:{path}"], text=True
    )
    return json.loads(out)


def num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"not numeric: {v!r}")
    return v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo-dir", default=".")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    repo = os.path.abspath(args.repo_dir)
    hist_dir = os.path.join(repo, "nepse-chart/data/history")
    daily_dir = os.path.join(repo, "nepse-chart/data/daily-ohlc")

    # Build and validate every insertion before writing anything.
    pending = {}  # path -> (doc, inserted_count)
    for session, rev in SESSIONS.items():
        ymd = int(session.replace("-", ""))
        live = git_show(repo, rev, "nepse-chart/data/live.json")
        if live.get("session_date") != session:
            raise SystemExit(
                f"FATAL: {rev} live.json session_date={live.get('session_date')!r}, "
                f"expected {session!r}"
            )
        quotes = live.get("quotes") or []
        if len(quotes) != EXPECTED_COUNTS[session]:
            raise SystemExit(
                f"FATAL: {session} quote count {len(quotes)}, "
                f"expected {EXPECTED_COUNTS[session]}"
            )
        for q in quotes:
            sym = q["symbol"]
            file_sym = sym.replace("/", "-")
            daily_path = os.path.join(daily_dir, file_sym + ".json")
            hist_path = os.path.join(hist_dir, file_sym + ".json")
            daily = load_json(daily_path)
            daily_rows = {r[0]: r for r in daily.get("rows") or []}
            if ymd not in daily_rows:
                raise SystemExit(f"FATAL: {sym} has no daily-ohlc row for {session}")
            d = daily_rows[ymd]
            row = [
                ymd,
                num(d[1]),                 # published daily open
                num(q["high"]),
                num(q["low"]),
                num(q["ltp"]),             # close
                int(round(num(q["volume"]))),
                round(num(q["turnover"]) * 100) / 100,
            ]
            # Daily lane and validated snapshot must agree on H/L/C/V.
            if [d[2], d[3], d[4], d[5]] != [row[2], row[3], row[4], row[5]]:
                raise SystemExit(
                    f"FATAL: {sym} {session} daily/live mismatch: "
                    f"daily={d!r} reconstructed={row!r}"
                )
            if hist_path in pending:
                doc, inserted = pending[hist_path]
            else:
                doc = load_json(hist_path)
                inserted = 0
            # History files store slash symbols in dash form (GBILD86-87)
            # while live quotes use the slash form (GBILD86/87); accept both.
            if doc.get("symbol") not in (sym, sym.replace("/", "-")):
                raise SystemExit(
                    f"FATAL: {hist_path} symbol={doc.get('symbol')!r}, "
                    f"expected {sym!r} or {sym.replace('/', '-')!r}"
                )
            rows = {r[0]: r for r in doc.get("data") or []}
            if ymd in rows:
                if rows[ymd] != row:
                    raise SystemExit(
                        f"FATAL: {sym} {session} existing history row differs: "
                        f"existing={rows[ymd]!r} reconstructed={row!r}"
                    )
                continue
            rows[ymd] = row
            doc["data"] = [rows[k] for k in sorted(rows)]
            newest = doc["data"][-1][0]
            doc["updated"] = (
                f"{newest // 10000:04d}-{(newest // 100) % 100:02d}-{newest % 100:02d}"
            )
            pending[hist_path] = (doc, inserted + 1)

    total_inserted = sum(n for _, n in pending.values())
    print(f"files to write: {len(pending)}; rows to insert: {total_inserted}")
    if args.dry_run:
        print("dry-run: nothing written")
        return
    for path, (doc, _) in sorted(pending.items()):
        with open(path, "w") as f:
            f.write(json.dumps(doc, separators=(",", ":")))
    print("done")


if __name__ == "__main__":
    main()
