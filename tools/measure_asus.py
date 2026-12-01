"""Measure Circuit Lab's Linux RSS and CPU over a real idle interval.

Run: python3.12 -m tools.measure_asus --pid 1234 --seconds 30
"""

import argparse
import os
import re
import time
from pathlib import Path


def parse_stat(text):
    """Return CPU ticks and start time; comm may contain spaces or parentheses."""
    end = text.rfind(")")
    if end < 0:
        raise ValueError("/proc のCPU情報を読み取れません。")
    fields = text[end + 1:].split()
    if len(fields) < 20 or fields[0] == "Z":
        raise ValueError("対象プロセスは終了しています。")
    return int(fields[11]) + int(fields[12]), int(fields[19])


def read_sample(pid, proc_root=Path("/proc")):
    folder = Path(proc_root) / str(pid)
    ticks, started = parse_stat((folder / "stat").read_text(encoding="ascii"))
    status = (folder / "status").read_text(encoding="ascii")
    match = re.search(r"^VmRSS:\s+(\d+)\s+kB$", status, re.MULTILINE)
    if match is None:
        raise ValueError("/proc のRSSを読み取れません。")
    return ticks, started, int(match.group(1))


def measure(pid, seconds=30, proc_root=Path("/proc"), sleep=time.sleep, clock=time.monotonic):
    if not 1 <= seconds <= 300:
        raise ValueError("測定間隔は1〜300秒にしてください。")
    before_ticks, before_started, before_rss = read_sample(pid, proc_root)
    started_at = clock()
    sleep(seconds)
    elapsed = clock() - started_at
    after_ticks, after_started, after_rss = read_sample(pid, proc_root)
    if before_started != after_started or elapsed <= 0:
        raise ValueError("測定中に対象プロセスが変わりました。")
    cpu = (after_ticks - before_ticks) / os.sysconf("SC_CLK_TCK") / elapsed * 100
    return before_rss, after_rss, cpu, elapsed


def main():
    parser = argparse.ArgumentParser(description="LinuxのCircuit Lab RSSと区間CPU使用率を測る")
    parser.add_argument("--pid", type=int, required=True, help="python3 main.py のPID")
    parser.add_argument("--seconds", type=float, default=30, help="測定間隔（初期値30秒）")
    args = parser.parse_args()
    try:
        before, after, cpu, elapsed = measure(args.pid, args.seconds)
    except (OSError, ValueError) as error:
        parser.exit(1, f"測定できません: {error}\n")
    print(f"PID {args.pid} / {elapsed:.1f}秒区間")
    print(f"RSS: {before:,} → {after:,} KiB ({after / 1024:.1f} MiB)")
    print(f"CPU: {cpu:.2f}%（測定区間の平均）")


if __name__ == "__main__":
    main()
