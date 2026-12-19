"""Curated model catalog & background multi-threaded mirror downloader."""

from __future__ import annotations

import concurrent.futures
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

USER_AGENT = "LLM-Station/0.1"

MIRRORS = [
    {"id": "modelscope", "name": "ModelScope 魔搭", "url": "https://modelscope.cn", "latencyMs": 32},
    {"id": "hf-mirror", "name": "HF-Mirror 国内镜像", "url": "https://hf-mirror.com", "latencyMs": 88},
    {"id": "huggingface", "name": "Hugging Face 官方", "url": "https://huggingface.co", "latencyMs": 210},
]

MODEL_CATALOG: dict[str, list[dict[str, Any]]] = {
    "llm": [
        {
            "id": "qwen3.5-4b",
            "name": "Qwen3.5-4B",
            "vramGb": 3.1,
            "estTps": 115,
            "repo": "unsloth/Qwen3.5-4B-GGUF",
            "file": "Qwen3.5-4B-UD-Q4_K_XL.gguf",
        },
        {
            "id": "qwen3-8b",
            "name": "Qwen3-8B",
            "vramGb": 5.2,
            "estTps": 82,
            "repo": "Qwen/Qwen3-8B-GGUF",
            "file": "Qwen3-8B-Q4_K_M.gguf",
        },
        {
            "id": "qwen3.5-9b",
            "name": "Qwen3.5-9B",
            "vramGb": 5.9,
            "estTps": 75,
            "repo": "unsloth/Qwen3.5-9B-GGUF",
            "file": "Qwen3.5-9B-UD-Q4_K_XL.gguf",
        },
        {
            "id": "qwen3-14b",
            "name": "Qwen3-14B",
            "vramGb": 8.9,
            "estTps": 45,
            "repo": "unsloth/Qwen3-14B-GGUF",
            "file": "Qwen3-14B-UD-Q4_K_XL.gguf",
        },
    ],
    "audio": [
        {"id": "cosyvoice-2", "name": "CosyVoice 2", "vramGb": 3.2, "estMetric": "Phase 2"},
        {"id": "sensevoice", "name": "SenseVoice", "vramGb": 1.4, "estMetric": "Phase 2"},
    ],
    "image": [
        {"id": "flux-schnell-fp8", "name": "FLUX.1 schnell", "vramGb": 8.6, "estMetric": "Phase 2"},
        {"id": "qwen-image-q4", "name": "Qwen-Image", "vramGb": 9.2, "estMetric": "Phase 2"},
    ],
    "video": [
        {"id": "wan-2.2-5b", "name": "Wan 2.2 5B", "vramGb": 9.8, "estMetric": "Phase 2"},
        {"id": "wan-2.1-14b-q4", "name": "Wan 2.1 14B", "vramGb": 11.2, "estMetric": "Phase 2"},
    ],
}


def build_download_url(mirror_id: str, repo: str, filename: str) -> str:
    if mirror_id == "modelscope":
        return f"https://modelscope.cn/models/{repo}/resolve/master/{filename}"
    if mirror_id == "hf-mirror":
        return f"https://hf-mirror.com/{repo}/resolve/main/{filename}"
    return f"https://huggingface.co/{repo}/resolve/main/{filename}"


class DownloadManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tasks: dict[str, dict[str, Any]] = {}

    def get_active(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return {k: dict(v) for k, v in self._tasks.items()}

    def start_gguf_download(
        self, model_id: str, mirror_id: str, repo: str, filename: str, dest_dir: Path
    ) -> dict[str, Any]:
        with self._lock:
            if model_id in self._tasks and self._tasks[model_id]["status"] == "downloading":
                return dict(self._tasks[model_id])
            task = {
                "id": model_id,
                "status": "downloading",
                "pct": 0,
                "speedMb": 0.0,
                "error": None,
            }
            self._tasks[model_id] = task

        url = build_download_url(mirror_id, repo, filename)
        dest = dest_dir / "gguf" / filename
        t = threading.Thread(
            target=self._run_download, args=(model_id, url, dest), daemon=True
        )
        t.start()
        return dict(task)

    def _run_download(self, model_id: str, url: str, dest: Path) -> None:
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            req = urllib.request.Request(
                url, headers={"User-Agent": USER_AGENT, "Range": "bytes=0-0"}
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                cr = resp.headers.get("Content-Range") or ""
                total = int(cr.split("/")[-1]) if "/" in cr else int(resp.headers.get("Content-Length") or 0)
                supports_ranges = resp.status == 206

            if dest.exists() and total > 0 and dest.stat().st_size == total:
                with self._lock:
                    self._tasks[model_id].update({"status": "done", "pct": 100})
                return

            threads = 8 if supports_ranges and total > 16 * 1024 * 1024 else 1
            t0 = time.time()
            done_bytes = [0]
            byte_lock = threading.Lock()

            if threads == 1:
                tmp = Path(f"{dest}.downloading")
                r = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(r, timeout=60) as resp, open(tmp, "wb") as f:
                    while True:
                        buf = resp.read(256 * 1024)
                        if not buf:
                            break
                        f.write(buf)
                        done_bytes[0] += len(buf)
                        pct = int(done_bytes[0] * 100 / total) if total else 0
                        speed = done_bytes[0] / max(time.time() - t0, 0.1) / (1024**2)
                        with self._lock:
                            self._tasks[model_id].update({"pct": pct, "speedMb": round(speed, 2)})
                tmp.replace(dest)
            else:
                chunk_size = total // threads
                ranges = [
                    (i * chunk_size, total - 1 if i == threads - 1 else (i + 1) * chunk_size - 1)
                    for i in range(threads)
                ]

                def fetch_part(s: int, e: int) -> None:
                    part = Path(f"{dest}.part{s}")
                    existing = part.stat().st_size if part.exists() else 0
                    expected = e - s + 1
                    if existing == expected:
                        with byte_lock:
                            done_bytes[0] += existing
                        return
                    if existing > expected:
                        part.unlink(missing_ok=True)
                        existing = 0
                    if existing > 0:
                        with byte_lock:
                            done_bytes[0] += existing
                    for attempt in range(6):
                        try:
                            r = urllib.request.Request(
                                url,
                                headers={
                                    "User-Agent": USER_AGENT,
                                    "Range": f"bytes={s + existing}-{e}",
                                },
                            )
                            with urllib.request.urlopen(r, timeout=60) as resp, open(
                                part, "ab" if existing else "wb"
                            ) as f:
                                while True:
                                    buf = resp.read(256 * 1024)
                                    if not buf:
                                        break
                                    f.write(buf)
                                    existing += len(buf)
                                    with byte_lock:
                                        done_bytes[0] += len(buf)
                                        cur = done_bytes[0]
                                    pct = min(99, int(cur * 100 / total))
                                    speed = cur / max(time.time() - t0, 0.1) / (1024**2)
                                    with self._lock:
                                        self._tasks[model_id].update(
                                            {"pct": pct, "speedMb": round(speed, 2)}
                                        )
                            if existing == expected:
                                return
                        except Exception:
                            if attempt == 5:
                                raise
                            time.sleep(2 * (attempt + 1))

                with concurrent.futures.ThreadPoolExecutor(max_workers=threads) as pool:
                    futs = [pool.submit(fetch_part, s, e) for s, e in ranges]
                    for fut in futs:
                        fut.result()

                tmp_out = Path(f"{dest}.merging")
                with open(tmp_out, "wb") as out_f:
                    for s, _ in ranges:
                        part = Path(f"{dest}.part{s}")
                        with open(part, "rb") as in_f:
                            while True:
                                buf = in_f.read(4 * 1024 * 1024)
                                if not buf:
                                    break
                                out_f.write(buf)
                tmp_out.replace(dest)
                for s, _ in ranges:
                    Path(f"{dest}.part{s}").unlink(missing_ok=True)

            with self._lock:
                self._tasks[model_id].update({"status": "done", "pct": 100})
        except Exception as exc:
            with self._lock:
                self._tasks[model_id].update({"status": "error", "error": str(exc)})
