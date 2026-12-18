#!/usr/bin/env python3
"""Multi-threaded resumable downloader for LLM_local runtimes and GGUF models."""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

USER_AGENT = "LLM-Local-Downloader/0.1"
OPENER = urllib.request.build_opener()


def configure_proxy(no_proxy: bool) -> None:
    global OPENER
    if no_proxy:
        OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    else:
        OPENER = urllib.request.build_opener()


def probe_url(url: str, timeout: int = 20) -> tuple[int, bool]:
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
    try:
        with OPENER.open(req, timeout=timeout) as resp:
            size = int(resp.headers.get("Content-Length") or 0)
            accept_ranges = "bytes" in (resp.headers.get("Accept-Ranges") or "").lower()
            if size > 0:
                return size, accept_ranges
    except Exception:
        pass

    req = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Range": "bytes=0-0"}
    )
    with OPENER.open(req, timeout=timeout) as resp:
        cr = resp.headers.get("Content-Range") or ""
        if "/" in cr:
            total = int(cr.split("/")[-1])
            return total, resp.status == 206
        size = int(resp.headers.get("Content-Length") or 0)
        return size, resp.status == 206


def download_chunk(
    url: str,
    dest: Path,
    start: int,
    end: int,
    progress: dict,
    lock: threading.Lock,
    retries: int = 8,
) -> None:
    part_path = Path(f"{dest}.part{start}")
    existing = part_path.stat().st_size if part_path.exists() else 0
    expected = end - start + 1
    if existing == expected:
        with lock:
            progress["done"] += existing
        return
    if existing > expected:
        part_path.unlink(missing_ok=True)
        existing = 0
    if existing > 0:
        with lock:
            progress["done"] += existing

    for attempt in range(1, retries + 1):
        cur_start = start + existing
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Range": f"bytes={cur_start}-{end}",
            },
        )
        try:
            with OPENER.open(req, timeout=60) as resp:
                if resp.status not in (200, 206):
                    raise RuntimeError(f"HTTP {resp.status}")
                mode = "ab" if existing > 0 else "wb"
                with open(part_path, mode) as f:
                    while True:
                        buf = resp.read(1024 * 256)
                        if not buf:
                            break
                        f.write(buf)
                        existing += len(buf)
                        with lock:
                            progress["done"] += len(buf)
            if existing == expected:
                return
            raise RuntimeError(f"Incomplete chunk {existing}/{expected}")
        except Exception as exc:
            if attempt == retries:
                raise RuntimeError(f"Chunk {start}-{end} failed: {exc}") from exc
            time.sleep(min(2 * attempt, 10))


def download_single(url: str, dest: Path, total: int) -> None:
    tmp = Path(f"{dest}.downloading")
    existing = tmp.stat().st_size if tmp.exists() else 0
    headers = {"User-Agent": USER_AGENT}
    if existing > 0:
        headers["Range"] = f"bytes={existing}-"
    req = urllib.request.Request(url, headers=headers)
    t0 = time.time()
    done = existing
    with OPENER.open(req, timeout=60) as resp:
        mode = "ab" if existing > 0 and resp.status == 206 else "wb"
        if mode == "wb":
            done = 0
        with open(tmp, mode) as f:
            last_print = 0.0
            while True:
                buf = resp.read(1024 * 256)
                if not buf:
                    break
                f.write(buf)
                done += len(buf)
                now = time.time()
                if now - last_print >= 5.0:
                    elapsed = max(now - t0, 0.01)
                    mb_s = (done - existing) / elapsed / (1024 * 1024)
                    pct = (done / total * 100) if total else 0
                    print(
                        f"[{dest.name}] {done/(1024**2):.1f}/{total/(1024**2):.1f} MB ({pct:.1f}%) @ {mb_s:.2f} MB/s",
                        flush=True,
                    )
                    last_print = now
    tmp.replace(dest)


def download_file(url: str, dest: Path, threads: int = 8) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    total, supports_ranges = probe_url(url)
    if dest.exists() and total > 0 and dest.stat().st_size == total:
        print(f"[SKIP] {dest.name} already complete ({total/(1024**2):.1f} MB)", flush=True)
        return

    print(
        f"[START] {dest.name} | size={total/(1024**2):.1f} MB | ranges={supports_ranges} | threads={threads}",
        flush=True,
    )
    if not supports_ranges or total < 16 * 1024 * 1024 or threads <= 1:
        download_single(url, dest, total)
        print(f"[DONE] {dest}", flush=True)
        return

    chunk_size = total // threads
    ranges = []
    for i in range(threads):
        s = i * chunk_size
        e = total - 1 if i == threads - 1 else (i + 1) * chunk_size - 1
        ranges.append((s, e))

    progress = {"done": 0}
    lock = threading.Lock()
    stop_evt = threading.Event()
    t0 = time.time()
    initial_done = 0
    for s, e in ranges:
        p = Path(f"{dest}.part{s}")
        if p.exists():
            initial_done += min(p.stat().st_size, e - s + 1)

    def reporter() -> None:
        while not stop_evt.wait(8.0):
            with lock:
                cur = progress["done"]
            elapsed = max(time.time() - t0, 0.01)
            mb_s = max(cur - initial_done, 0) / elapsed / (1024 * 1024)
            pct = cur / total * 100
            print(
                f"[{dest.name}] {cur/(1024**2):.1f}/{total/(1024**2):.1f} MB ({pct:.1f}%) @ {mb_s:.2f} MB/s",
                flush=True,
            )

    rep_thread = threading.Thread(target=reporter, daemon=True)
    rep_thread.start()
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=threads) as pool:
            futs = [
                pool.submit(download_chunk, url, dest, s, e, progress, lock)
                for s, e in ranges
            ]
            for fut in futs:
                fut.result()
    finally:
        stop_evt.set()
        rep_thread.join(timeout=1.0)

    print(f"[MERGE] Merging {len(ranges)} chunks into {dest.name}...", flush=True)
    tmp_out = Path(f"{dest}.merging")
    with open(tmp_out, "wb") as out_f:
        for s, _ in ranges:
            part_path = Path(f"{dest}.part{s}")
            with open(part_path, "rb") as in_f:
                while True:
                    buf = in_f.read(4 * 1024 * 1024)
                    if not buf:
                        break
                    out_f.write(buf)
    tmp_out.replace(dest)
    for s, _ in ranges:
        Path(f"{dest}.part{s}").unlink(missing_ok=True)

    elapsed = max(time.time() - t0, 0.01)
    avg_mb_s = max(total - initial_done, 0) / elapsed / (1024 * 1024)
    print(
        f"[DONE] {dest} ({total/(1024**2):.1f} MB, avg {avg_mb_s:.2f} MB/s, {elapsed:.1f}s)",
        flush=True,
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--threads", type=int, default=8)
    parser.add_argument("--no-proxy", action="store_true")
    args = parser.parse_args()
    configure_proxy(args.no_proxy)
    try:
        download_file(args.url, Path(args.out), threads=args.threads)
        return 0
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
