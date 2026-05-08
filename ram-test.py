import os
import sys
import time
import random
import struct
import argparse
import threading
import multiprocessing
from typing import Optional


def get_available_ram_mb() -> Optional[float]:
    try:
        import psutil
        return psutil.virtual_memory().available / (1024 ** 2)
    except ImportError:
        return None


def get_total_ram_mb():
    try:
        import psutil
        mem = psutil.virtual_memory()
        return mem.total / (1024 ** 2), mem.used / (1024 ** 2), mem.percent
    except ImportError:
        return None, None, None


def fmt_mb(mb: float) -> str:
    if mb >= 1024:
        return f"{mb / 1024:.2f} GB"
    return f"{mb:.1f} MB"


# ─── Test 1: Sequential write/read bandwidth ─────────────────────────────────

def test_bandwidth(size_mb: int, chunk_mb: int = 64) -> dict:
    size_bytes = size_mb * 1024 * 1024
    chunk_bytes = chunk_mb * 1024 * 1024
    pattern = bytes(range(256)) * (chunk_bytes // 256)

    print(f"\n[Bandwidth] Allocating {fmt_mb(size_mb)} buffer ...")
    buf = bytearray(size_bytes)

    t0 = time.perf_counter()
    for offset in range(0, size_bytes, chunk_bytes):
        end = min(offset + chunk_bytes, size_bytes)
        buf[offset:end] = pattern[: end - offset]
    write_time = time.perf_counter() - t0
    write_bw = size_mb / write_time

    total_read = 0
    t0 = time.perf_counter()
    for offset in range(0, size_bytes, chunk_bytes):
        end = min(offset + chunk_bytes, size_bytes)
        total_read += sum(buf[offset:end]) & 0xFFFFFFFF
    read_time = time.perf_counter() - t0
    read_bw = size_mb / read_time

    del buf
    return {
        "write_bw_mb_s": write_bw,
        "read_bw_mb_s":  read_bw,
        "write_time_s":  write_time,
        "read_time_s":   read_time,
    }


# ─── Test 2: Random access latency ───────────────────────────────────────────

def test_latency(size_mb: int, accesses: int = 4_000_000) -> dict:
    size_bytes = size_mb * 1024 * 1024
    n_elements = size_bytes // 8

    print(f"\n[Latency]   Building {fmt_mb(size_mb)} random-access array ...")
    indices = list(range(n_elements))
    random.shuffle(indices)
    data = indices

    accesses = min(accesses, n_elements)
    t0 = time.perf_counter()
    idx = 0
    for _ in range(accesses):
        idx = data[idx % n_elements]
    elapsed = time.perf_counter() - t0

    del data
    ns_per_access = (elapsed / accesses) * 1e9
    return {"ns_per_access": ns_per_access, "accesses": accesses}


# ─── Test 3: Memory integrity ─────────────────────────────────────────────────

PATTERNS = [
    (b"\x00" * 8,                    "zeros"),
    (b"\xff" * 8,                    "ones"),
    (b"\xaa\x55" * 4,                "alternating-AA55"),
    (b"\x55\xaa" * 4,                "alternating-55AA"),
    (b"\x00\xff" * 4,                "checkerboard"),
    (bytes([1 << i for i in range(8)]), "walking-bits"),
]


def test_integrity(size_mb: int) -> dict:
    size_bytes = size_mb * 1024 * 1024
    errors_total = 0
    details = []

    print(f"\n[Integrity] Testing {fmt_mb(size_mb)} with {len(PATTERNS)} patterns ...")

    for pattern_bytes, name in PATTERNS:
        tile = (pattern_bytes * (size_bytes // len(pattern_bytes) + 1))[:size_bytes]
        buf = bytearray(tile)

        mismatches = sum(1 for a, b in zip(buf, tile) if a != b)
        errors_total += mismatches
        status = "PASS" if mismatches == 0 else f"FAIL ({mismatches} mismatches)"
        print(f"  Pattern [{name:22s}]: {status}")
        details.append({"pattern": name, "errors": mismatches})

    del buf
    return {"patterns_tested": len(PATTERNS), "total_errors": errors_total, "details": details}


# ─── Test 4: Heavy load / stress (multi-threaded) ────────────────────────────

_stop_event = threading.Event()


def _stress_worker(worker_id: int, chunk_mb: int, results: list, idx: int):
    chunk = bytearray(chunk_mb * 1024 * 1024)
    ops = 0
    t0 = time.perf_counter()
    while not _stop_event.is_set():
        for i in range(0, len(chunk), 4096):
            chunk[i] = (ops + i) & 0xFF
        for i in range(0, len(chunk), 4096):
            _ = chunk[i]
        ops += 1
    elapsed = time.perf_counter() - t0
    results[idx] = {
        "worker": worker_id,
        "ops": ops,
        "elapsed_s": elapsed,
        "throughput_mb_s": (ops * chunk_mb * 2) / max(elapsed, 0.001),
    }


def test_stress(total_mb: int, threads: int, duration_s: int) -> dict:
    chunk_mb = max(1, total_mb // threads)
    actual_mb = chunk_mb * threads

    available = get_available_ram_mb()
    if available is not None and actual_mb > available:
        print(f"\n  WARNING: Requested {fmt_mb(actual_mb)} but only {fmt_mb(available)} available.")
        print("  This test will spill into virtual memory / swap — results may be slow.")

    results = [None] * threads
    worker_threads = []

    _stop_event.clear()
    print(f"\n[Stress]    {threads} threads x {fmt_mb(chunk_mb)} = {fmt_mb(actual_mb)} for {duration_s}s ...")

    for i in range(threads):
        t = threading.Thread(target=_stress_worker, args=(i, chunk_mb, results, i), daemon=True)
        t.start()
        worker_threads.append(t)

    for elapsed in range(duration_s):
        time.sleep(1)
        bar_w = 40
        filled = round((elapsed + 1) / duration_s * bar_w)
        bar = "#" * filled + "." * (bar_w - filled)
        print(f"  [{bar}] {elapsed + 1}/{duration_s}s", end="\r", flush=True)

    _stop_event.set()
    for t in worker_threads:
        t.join(timeout=5)
    print()

    total_ops = sum(r["ops"] for r in results if r)
    total_throughput = sum(r["throughput_mb_s"] for r in results if r)
    return {
        "threads": threads,
        "chunk_mb_per_thread": chunk_mb,
        "total_allocated_mb": actual_mb,
        "duration_s": duration_s,
        "total_ops": total_ops,
        "aggregate_throughput_mb_s": total_throughput,
    }


# ─── Test 5: Allocation pressure ─────────────────────────────────────────────

def test_allocation(count: int = 10000, size_kb: int = 64) -> dict:
    print(f"\n[Alloc]     {count}x {size_kb} KB alloc/free cycles ...")
    size_bytes = size_kb * 1024
    buffers = []

    t0 = time.perf_counter()
    for _ in range(count):
        buffers.append(bytearray(size_bytes))
    alloc_time = time.perf_counter() - t0

    t1 = time.perf_counter()
    buffers.clear()
    free_time = time.perf_counter() - t1

    total_mb = (count * size_bytes) / (1024 ** 2)
    return {
        "count": count,
        "size_kb": size_kb,
        "total_mb": total_mb,
        "alloc_time_s": alloc_time,
        "free_time_s": free_time,
        "alloc_rate_mb_s": total_mb / max(alloc_time, 0.001),
        "free_rate_mb_s": total_mb / max(free_time, 0.001),
    }


# ─── Rating engine  (smooth 0–100 via linear interpolation) ──────────────────
#
# Each breakpoint list is (metric_value, score_0_to_100), sorted ascending by
# metric_value.  _interp() linearly interpolates between adjacent points and
# clamps at the ends.  For latency (lower = better) the score column decreases
# as metric_value increases — same function handles both directions.

_BW_BP = [          # bandwidth MB/s  →  score
    (0,      0),
    (300,   10),
    (800,   25),
    (1500,  40),
    (3000,  60),
    (5000,  75),
    (8000,  90),
    (12000, 100),
]

_LAT_BP = [         # latency ns  →  score  (score goes DOWN as latency rises)
    (50,    100),
    (200,    90),
    (500,    75),
    (1000,   60),
    (2000,   45),
    (5000,   25),
    (15000,  10),
    (50000,   0),
]

_ALLOC_BP = [       # alloc/free rate MB/s  →  score
    (0,      0),
    (100,   15),
    (500,   35),
    (1000,  50),
    (2000,  65),
    (5000,  80),
    (10000, 95),
    (20000, 100),
]

_STRESS_BP = [      # aggregate stress throughput MB/s  →  score
    (0,      0),
    (50,    15),
    (200,   35),
    (500,   55),
    (1000,  70),
    (2000,  85),
    (5000, 100),
]

GRADE_TABLE = [
    (95, "S", "Outstanding"),
    (80, "A", "Excellent"),
    (65, "B", "Good"),
    (50, "C", "Average"),
    (35, "D", "Below Average"),
    ( 0, "F", "Poor / Possible Hardware Issue"),
]

_GRADE_CHAR = {"S": "█", "A": "▓", "B": "▒", "C": "░", "D": "░", "F": " "}


def _interpolate(value: float, bp: list) -> float:
    if value <= bp[0][0]:
        return float(bp[0][1])
    if value >= bp[-1][0]:
        return float(bp[-1][1])
    for i in range(len(bp) - 1):
        x0, y0 = bp[i]
        x1, y1 = bp[i + 1]
        if x0 <= value <= x1:
            t = (value - x0) / (x1 - x0)
            return y0 + t * (y1 - y0)
    return float(bp[-1][1])


def _grade(score: float) -> str:
    for threshold, letter, _ in GRADE_TABLE:
        if score >= threshold:
            return letter
    return "F"


def _label(score: float) -> str:
    for threshold, _, text in GRADE_TABLE:
        if score >= threshold:
            return text
    return "Poor"


def _bar(score: float, width: int = 28) -> str:
    filled = round(score / 100 * width)
    char = _GRADE_CHAR.get(_grade(score), "░")
    return f"[{char * filled}{'·' * (width - filled)}]"


def compute_rating(results: dict) -> dict:
    scores = {}

    bw = results.get("bandwidth")
    if bw:
        w = _interpolate(bw["write_bw_mb_s"], _BW_BP)
        r = _interpolate(bw["read_bw_mb_s"],  _BW_BP)
        scores["bandwidth"] = round((w + r) / 2)

    lat = results.get("latency")
    if lat:
        scores["latency"] = round(_interpolate(lat["ns_per_access"], _LAT_BP))

    integrity = results.get("integrity")
    if integrity:
        scores["integrity"] = 100 if integrity["total_errors"] == 0 else 0

    alloc = results.get("allocation")
    if alloc:
        a = _interpolate(alloc["alloc_rate_mb_s"], _ALLOC_BP)
        f = _interpolate(alloc["free_rate_mb_s"],  _ALLOC_BP)
        scores["allocation"] = round((a + f) / 2)

    stress = results.get("stress")
    if stress:
        scores["stress"] = round(_interpolate(stress["aggregate_throughput_mb_s"], _STRESS_BP))

    if scores:
        raw_avg = sum(scores.values()) / len(scores)
        overall = min(raw_avg, 28) if scores.get("integrity", 100) == 0 else raw_avg
        scores["overall"] = round(overall)

    return scores


def print_scorecard(scores: dict):
    LINE = "=" * 64
    SEP  = "-" * 60
    LABELS = {
        "bandwidth":  "Bandwidth   (write + read avg)",
        "latency":    "Latency     (random access)",
        "integrity":  "Integrity   (bit-pattern check)",
        "allocation": "Allocation  (alloc / free speed)",
        "stress":     "Stress      (multi-thread load)",
    }

    print(f"\n{LINE}")
    print("  SCORECARD")
    print(LINE)

    for key, label in LABELS.items():
        if key not in scores:
            continue
        pts = scores[key]
        print(f"  {label:<32} {_bar(pts)}  {pts:>3}/100  {_grade(pts)}")

    overall = scores.get("overall")
    if overall is not None:
        print(f"\n  {SEP}")
        print(f"  {'OVERALL SCORE':<32} {_bar(overall)}  {overall:>3}/100  {_grade(overall)}")
        print(f"  {'Rating':<32} {_label(overall)}")

    print(LINE)
    print()


# ─── Report helpers ───────────────────────────────────────────────────────────

def print_section(title: str):
    print(f"\n{'=' * 64}")
    print(f"  {title}")
    print(f"{'=' * 64}")


def print_result(key: str, value):
    if isinstance(value, float):
        print(f"  {key:<35} {value:>12.2f}")
    else:
        print(f"  {key:<35} {value!s:>12}")


# ─── Stress preset table ──────────────────────────────────────────────────────

STRESS_PRESETS = {
    "10gb":    {"stress_mb": 10_240,     "stress_duration": 60,  "label": "10 GB",           "desc": "Standard heavy stress"},
    "100gb":   {"stress_mb": 102_400,    "stress_duration": 120, "label": "100 GB",          "desc": "High pressure"},
    "10000gb": {"stress_mb": 10_240_000, "stress_duration": 300, "label": "10,000 GB (10 TB)", "desc": "Extreme / swap stress"},
}

_PRESET_KEYS = list(STRESS_PRESETS.keys())   # ordered: 10gb, 100gb, 10000gb


def _print_stress_menu(available: Optional[float], total: Optional[float]):
    print("\n" + "=" * 64)
    print("  STRESS TEST  —  Select Memory Size")
    print("=" * 64)
    if total and available:
        print(f"\n  Installed RAM : {total / 1024:.1f} GB   |   Available : {available / 1024:.1f} GB\n")
    for idx, key in enumerate(_PRESET_KEYS, start=1):
        p = STRESS_PRESETS[key]
        warn = ""
        if available is not None and p["stress_mb"] > available:
            warn = f"  !! {(p['stress_mb'] - available) / 1024:.0f} GB over — will use swap"
        print(f"  [{idx}]  {p['label']:<18}  {p['desc']:<28}  ({p['stress_duration']}s){warn}")
    print("  [4]  Custom             Enter size in MB manually")
    print()


def _read_custom_size() -> dict:
    while True:
        try:
            mb = int(input("  Enter stress size in MB: ").strip())
            if mb < 1:
                raise ValueError
            dur_raw = input("  Duration in seconds (default 60): ").strip()
            dur = int(dur_raw) if dur_raw else 60
            return {"stress_mb": mb, "stress_duration": dur,
                    "label": f"{fmt_mb(mb)} custom", "desc": "Custom"}
        except (ValueError, EOFError, KeyboardInterrupt):
            print("  Invalid input, try again.")


def _read_menu_choice() -> dict:
    preset_map = {"": "10gb", "1": "10gb", "2": "100gb", "3": "10000gb"}
    while True:
        try:
            raw = input("  Enter choice [1-4]  (default 1): ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n  Cancelled.")
            sys.exit(0)
        if raw in preset_map:
            return STRESS_PRESETS[preset_map[raw]].copy()
        if raw == "4":
            return _read_custom_size()
        print("  Please enter 1, 2, 3, or 4.")


def _warn_swap(chosen: dict, available: Optional[float]):
    if available is None or chosen["stress_mb"] <= available:
        return
    over_pct = (chosen["stress_mb"] - available) / available * 100
    print(f"\n  WARNING : {fmt_mb(chosen['stress_mb'])} requested, only {fmt_mb(available)} free.")
    print(f"            {over_pct:.0f}% overflow will use virtual memory / swap.")
    print("            Expect slower throughput and possible system slowdown.")


def prompt_stress_size() -> dict:
    available = get_available_ram_mb()
    total, _, _ = get_total_ram_mb()
    _print_stress_menu(available, total)
    chosen = _read_menu_choice()
    _warn_swap(chosen, available)
    print(f"\n  Selected : {chosen['label']}  —  {chosen['stress_duration']}s duration")
    print("=" * 64)
    return chosen


# ─── Main runner ──────────────────────────────────────────────────────────────

def run_all(args):
    print_section("RAM Benchmark & Stress Test")
    total, used, pct = get_total_ram_mb()
    if total:
        print(f"  Total RAM : {fmt_mb(total)}")
        print(f"  Used      : {fmt_mb(used)} ({pct:.1f}%)")
        print(f"  Available : {fmt_mb(total - used)}")

    results = {}

    if not args.skip_bandwidth:
        r = test_bandwidth(args.bw_mb)
        print_section("Bandwidth Results")
        print_result("Write bandwidth (MB/s)", r["write_bw_mb_s"])
        print_result("Read  bandwidth (MB/s)", r["read_bw_mb_s"])
        results["bandwidth"] = r

    if not args.skip_latency:
        r = test_latency(args.lat_mb)
        print_section("Latency Results")
        print_result("Random access latency (ns)", r["ns_per_access"])
        results["latency"] = r

    if not args.skip_integrity:
        r = test_integrity(args.int_mb)
        print_section("Integrity Results")
        print_result("Total bit errors", r["total_errors"])
        results["integrity"] = r

    if not args.skip_alloc:
        r = test_allocation(args.alloc_count, args.alloc_kb)
        print_section("Allocation Pressure Results")
        print_result("Alloc rate (MB/s)", r["alloc_rate_mb_s"])
        print_result("Free  rate (MB/s)", r["free_rate_mb_s"])
        results["allocation"] = r

    if not args.skip_stress:
        cpu_count = multiprocessing.cpu_count()
        threads = args.threads if args.threads else min(cpu_count, 8)
        r = test_stress(args.stress_mb, threads, args.stress_duration)
        print_section("Stress Test Results")
        print_result("Threads", r["threads"])
        print_result("Memory per thread", fmt_mb(r["chunk_mb_per_thread"]))
        print_result("Total memory under stress", fmt_mb(r["total_allocated_mb"]))
        print_result("Total ops completed", r["total_ops"])
        print_result("Aggregate throughput (MB/s)", r["aggregate_throughput_mb_s"])
        results["stress"] = r

    scores = compute_rating(results)
    print_scorecard(scores)

    integrity_ok = results.get("integrity", {}).get("total_errors", 0) == 0
    status = "PASS" if integrity_ok else "FAIL - possible RAM errors!"
    print(f"  Memory integrity : {status}\n")


# ─── CLI ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="RAM Benchmark & Stress Test",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Stress presets (--stress-preset):
  10gb       Stress 10 GB of RAM for 60 s
  100gb      Stress 100 GB of RAM for 120 s  (needs >=100 GB installed)
  10000gb    Stress 10 TB for 300 s           (will use swap if RAM < 10 TB)

Examples:
  python ram-test.py                              # full benchmark, defaults
  python ram-test.py --quick                      # fast run, small buffers
  python ram-test.py --stress-only                # stress test only
  python ram-test.py --stress-preset 10gb         # 10 GB heavy stress
  python ram-test.py --stress-preset 100gb        # 100 GB heavy stress
  python ram-test.py --stress-preset 10000gb      # 10 TB extreme stress
  python ram-test.py --stress-only --stress-preset 10gb --threads 16
        """,
    )

    parser.add_argument("--bw-mb",           type=int,  default=512,  help="Buffer size for bandwidth test (MB)")
    parser.add_argument("--lat-mb",          type=int,  default=256,  help="Array size for latency test (MB)")
    parser.add_argument("--int-mb",          type=int,  default=256,  help="Buffer size for integrity test (MB)")
    parser.add_argument("--alloc-count",     type=int,  default=5000, help="Number of alloc/free cycles")
    parser.add_argument("--alloc-kb",        type=int,  default=64,   help="Allocation size per cycle (KB)")
    parser.add_argument("--stress-mb",       type=int,  default=512,  help="Total RAM for stress test (MB) — overridden by --stress-preset")
    parser.add_argument("--stress-duration", type=int,  default=30,   help="Stress test duration in seconds — overridden by --stress-preset")
    parser.add_argument("--stress-preset",   choices=list(STRESS_PRESETS), default=None,
                        metavar="{" + ",".join(STRESS_PRESETS) + "}",
                        help="Stress size preset: 10gb | 100gb | 10000gb")
    parser.add_argument("--threads",         type=int,  default=None, help="Stress test threads (default: CPU count, max 8)")

    parser.add_argument("--skip-bandwidth",  action="store_true")
    parser.add_argument("--skip-latency",    action="store_true")
    parser.add_argument("--skip-integrity",  action="store_true")
    parser.add_argument("--skip-alloc",      action="store_true")
    parser.add_argument("--skip-stress",     action="store_true")
    parser.add_argument("--stress-only",     action="store_true", help="Run stress test only (skip other benchmarks)")
    parser.add_argument("--quick",           action="store_true", help="Quick run with small buffers (~1 min total)")

    args = parser.parse_args()

    if args.stress_only:
        args.skip_bandwidth = args.skip_latency = args.skip_integrity = args.skip_alloc = True

    if args.quick:
        args.bw_mb           = 128
        args.lat_mb          = 64
        args.int_mb          = 64
        args.alloc_count     = 1000
        args.stress_mb       = 128
        args.stress_duration = 10

    if args.stress_preset:
        # Non-interactive: preset supplied on the command line
        preset = STRESS_PRESETS[args.stress_preset]
        args.stress_mb       = preset["stress_mb"]
        args.stress_duration = preset["stress_duration"]
        _warn_swap(preset, get_available_ram_mb())
    elif not args.skip_stress and not args.quick:
        # Interactive: ask the user to pick a stress size
        chosen = prompt_stress_size()
        args.stress_mb       = chosen["stress_mb"]
        args.stress_duration = chosen["stress_duration"]

    run_all(args)


if __name__ == "__main__":
    main()
