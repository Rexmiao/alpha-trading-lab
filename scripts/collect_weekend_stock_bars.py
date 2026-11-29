"""Bounded read-only 1m bar capture through the shared moomoo CLI (quote:read only).

For the weekend external-market study: per XNYS session, RTH-only 1m bars (extended 0) in
2-calendar-day chunks; per weekend, Friday pre/post (extended 1), Sunday overnight and
Monday overnight/pre/RTH (extended 2). The CLI returns at most 1000 bars per call starting
at --start and ignores --next-time for this endpoint, so calls are sized below that cap.

No account, order, watchlist, upload or scheduler call. Raw responses stay under
data/weekend-stocks/<stamp>/ with a manifest of SHA-256 hashes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/weekend-stocks"
CAL = ROOT / "data/premarket-history/20261127T194111274054Z/calendar.json"
ALLOWED = ("QQQ", "SPY", "DIA", "NVDA", "SNDK", "MU")
CAP = 1000
FUT_ROOTS = ("ES", "NQ", "YM")
# Quarterly expiries (third Friday). Front contract until 7 calendar days before expiry.
# Expired contracts return INVALID_SYMBOL from the CLI, so only the live Dec-2026 contract is used;
# before the September roll it was a thin back month and the study filters on actual traded minutes.
FUT_EXPIRIES = [("2612", date(2026, 12, 18)), ("2703", date(2027, 3, 19))]


def fut_contract(root: str, friday: date) -> str:
    for code, exp in FUT_EXPIRIES:
        if friday < exp - timedelta(days=7):
            return f"{root}{code}"
    raise ValueError("no contract")


def cli() -> str:
    found = shutil.which("moomoo")
    if found:
        return found
    p = Path.home() / "AppData/Local/MoomooCLI/bin/moomoo.exe"
    if p.exists():
        return str(p)
    raise SystemExit("moomoo CLI not found")


def fetch(exe, symbol, start: date, end: date, ext: int):
    args = [exe, "history-kline", f"US.{symbol}", "--start", start.isoformat(), "--end", end.isoformat(),
            "--ktype", "1", "--autype", "0", "--extended-time", str(ext), "--num", "370",
            "--format", "json", "--source", "skill"]
    p = subprocess.run(args, capture_output=True, timeout=60, stdin=subprocess.DEVNULL,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if p.returncode != 0:
        raise RuntimeError(f"cli_exit_{p.returncode}:{p.stderr[:300]!r}")
    data = json.loads(p.stdout)
    if "data" not in data and "pagination" in data:
        return p.stdout, []  # no bars in range (holiday/weekend); recorded as zero rows
    rows = data.get("data", {}).get("kline_list")
    if not isinstance(rows, list):
        raise RuntimeError("invalid_rows")
    return p.stdout, rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--symbols", nargs="*", default=[], choices=ALLOWED)
    ap.add_argument("--first", default="2026-04-01", help="first session for RTH chunks (trailing-20 warm-up)")
    ap.add_argument("--weekends-from", default="2026-05-04")
    ap.add_argument("--resume", type=Path)
    ap.add_argument("--futures", nargs="*", default=[], choices=FUT_ROOTS,
                    help="CME index futures roots; contract chosen per weekend (front quarter, roll 7d before expiry)")
    args = ap.parse_args(argv)
    sessions = sorted(json.loads(CAL.read_text(encoding="utf-8"))["sessions"])
    days = [date.fromisoformat(d) for d in sessions if d >= args.first]
    folder = args.resume.resolve() if args.resume else OUT / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if OUT.resolve() not in folder.parents:
        raise SystemExit("output_scope")
    folder.mkdir(parents=True, exist_ok=True)
    mpath = folder / "manifest.json"
    manifest = json.loads(mpath.read_text(encoding="utf-8")) if mpath.exists() else {
        "source": "moomoo_cli_history_kline", "scope": "quote:read", "ktype": 1, "autype": 0,
        "orders": 0, "account_requests": 0, "calls": {}, "errors": []}
    exe = cli()
    jobs = []
    for root in args.futures:
        for a, b in zip(days, days[1:]):
            if (b - a).days >= 2 and a.isoformat() >= args.weekends_from:
                c = fut_contract(root, a)
                jobs.append((c, "fut_fri", a, a + timedelta(days=1), 0))      # 00:00-~16:40 ET Friday
                jobs.append((c, "fut_eve", b - timedelta(days=1), b, 0))      # reopen 18:00 ET to midnight
    for s in args.symbols:
        # RTH chunks: [d, d+2) holds at most two sessions = 780 bars < CAP
        d = days[0]
        while d <= days[-1]:
            jobs.append((s, "rth", d, d + timedelta(days=2), 0))
            d += timedelta(days=2)
        for a, b in zip(days, days[1:]):
            if (b - a).days >= 2 and a.isoformat() >= args.weekends_from:
                jobs.append((s, "fri_ext1", a, a + timedelta(days=1), 1))          # 04:00-20:00 = 960 bars
                jobs.append((s, "eve_ext2", b - timedelta(days=1), b, 2))         # evening before next session
                jobs.append((s, "mon_ext2", b, b + timedelta(days=1), 2))         # overnight to 04:00 ET only
                jobs.append((s, "mon_ext1", b, b + timedelta(days=1), 1))         # 04:00-20:00 pre/RTH/post
    last = 0.0
    for s, kind, a, b, ext in jobs:
        key = f"{s}/{kind}/{a.isoformat()}"
        if key in manifest["calls"]:
            continue
        time.sleep(max(0.0, 0.35 - (time.monotonic() - last)))
        last = time.monotonic()
        try:
            raw, rows = fetch(exe, s, a, b, ext)
        except Exception as exc:  # noqa: BLE001 - record and stop, never fabricate
            manifest["errors"].append({"call": key, "error": str(exc)[:300]})
            break
        name = f"{s}-{kind}-{a.isoformat()}.json"
        (folder / name).write_bytes(raw)
        manifest["calls"][key] = {"file": name, "sha256": hashlib.sha256(raw).hexdigest(), "rows": len(rows),
                                  "start": a.isoformat(), "end": b.isoformat(), "extended_time": ext,
                                  "capped": len(rows) >= CAP}
        if len(manifest["calls"]) % 25 == 0:
            mpath.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
            print(len(manifest["calls"]), "/", len(jobs), key, flush=True)
    manifest["finished_at"] = datetime.now(timezone.utc).isoformat()
    manifest["complete"] = all(f"{s}/{k}/{a.isoformat()}" in manifest["calls"] for s, k, a, _, _ in jobs)
    mpath.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    print(json.dumps({"folder": str(folder), "complete": manifest["complete"], "errors": manifest["errors"],
                      "calls": len(manifest["calls"])}))
    return 0 if manifest["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
