"""Curated model catalog, live mirror latency probe, online GGUF search & multi-threaded downloader."""

from __future__ import annotations

import concurrent.futures
import re
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

import httpx

USER_AGENT = "LLM-Station/0.1"

MIRROR_DEFS = [
    {"id": "modelscope", "name": "ModelScope 魔搭", "url": "https://modelscope.cn"},
    {"id": "hf-mirror", "name": "HF-Mirror 国内镜像", "url": "https://hf-mirror.com"},
    {"id": "huggingface", "name": "Hugging Face 官方", "url": "https://huggingface.co"},
]

MODEL_CATALOG: dict[str, list[dict[str, Any]]] = {
    "llm": [
        {
            "id": "qwen3.5-9b",
            "name": "Qwen3.5-9B",
            "vramGb": 6.4,
            "sizeGb": 5.56,
            "estTps": 75,
            "repo": "unsloth/Qwen3.5-9B-GGUF",
            "file": "Qwen3.5-9B-UD-Q4_K_XL.gguf",
        },
        {
            "id": "qwen3-14b",
            "name": "Qwen3-14B",
            "vramGb": 9.8,
            "sizeGb": 8.53,
            "estTps": 45,
            "repo": "unsloth/Qwen3-14B-GGUF",
            "file": "Qwen3-14B-UD-Q4_K_XL.gguf",
        },
        {
            "id": "qwen3.5-4b",
            "name": "Qwen3.5-4B",
            "vramGb": 3.4,
            "sizeGb": 2.71,
            "estTps": 118,
            "repo": "unsloth/Qwen3.5-4B-GGUF",
            "file": "Qwen3.5-4B-UD-Q4_K_XL.gguf",
        },
        {
            "id": "qwen3-8b",
            "name": "Qwen3-8B",
            "vramGb": 5.5,
            "sizeGb": 4.68,
            "estTps": 82,
            "repo": "Qwen/Qwen3-8B-GGUF",
            "file": "Qwen3-8B-Q4_K_M.gguf",
        },
        {
            "id": "qwen3-4b",
            "name": "Qwen3-4B",
            "vramGb": 3.0,
            "sizeGb": 2.33,
            "estTps": 122,
            "repo": "Qwen/Qwen3-4B-GGUF",
            "file": "Qwen3-4B-Q4_K_M.gguf",
        },
        {
            "id": "deepseek-r1-7b",
            "name": "DeepSeek-R1-Qwen-7B",
            "vramGb": 5.1,
            "sizeGb": 4.36,
            "estTps": 86,
            "repo": "unsloth/DeepSeek-R1-Distill-Qwen-7B-GGUF",
            "file": "DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf",
        },
        {
            "id": "deepseek-r1-14b",
            "name": "DeepSeek-R1-Qwen-14B",
            "vramGb": 9.6,
            "sizeGb": 8.37,
            "estTps": 46,
            "repo": "unsloth/DeepSeek-R1-Distill-Qwen-14B-GGUF",
            "file": "DeepSeek-R1-Distill-Qwen-14B-Q4_K_M.gguf",
        },
        {
            "id": "gemma-3-4b",
            "name": "Gemma 3 4B",
            "vramGb": 3.1,
            "sizeGb": 2.37,
            "estTps": 120,
            "repo": "unsloth/gemma-3-4b-it-GGUF",
            "file": "gemma-3-4b-it-UD-Q4_K_XL.gguf",
        },
        {
            "id": "gemma-3-12b",
            "name": "Gemma 3 12B",
            "vramGb": 7.9,
            "sizeGb": 6.92,
            "estTps": 55,
            "repo": "unsloth/gemma-3-12b-it-GGUF",
            "file": "gemma-3-12b-it-UD-Q4_K_XL.gguf",
        },
        {
            "id": "phi-4-mini",
            "name": "Phi-4 Mini",
            "vramGb": 3.0,
            "sizeGb": 2.32,
            "estTps": 124,
            "repo": "unsloth/Phi-4-mini-instruct-GGUF",
            "file": "Phi-4-mini-instruct-Q4_K_M.gguf",
        },
        {
            "id": "qwen3-30b-a3b",
            "name": "Qwen3-30B-A3B",
            "vramGb": 17.5,
            "sizeGb": 16.5,
            "estTps": 28,
            "repo": "unsloth/Qwen3-30B-A3B-GGUF",
            "file": "Qwen3-30B-A3B-UD-Q4_K_XL.gguf",
        },
        {
            "id": "qwen3.5-27b",
            "name": "Qwen3.5-27B",
            "vramGb": 17.4,
            "sizeGb": 16.41,
            "estTps": 20,
            "repo": "unsloth/Qwen3.5-27B-GGUF",
            "file": "Qwen3.5-27B-UD-Q4_K_XL.gguf",
        },
    ],
    "audio": [
        {"id": "cosyvoice-2", "name": "CosyVoice 2", "vramGb": 3.2, "estMetric": "Phase 2"},
        {"id": "fish-speech", "name": "Fish Speech 1.5", "vramGb": 3.8, "estMetric": "Phase 2"},
        {"id": "sensevoice", "name": "SenseVoice", "vramGb": 1.4, "estMetric": "Phase 2"},
        {"id": "faster-whisper", "name": "faster-whisper", "vramGb": 1.8, "estMetric": "Phase 2"},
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

_MIRROR_LATENCY: dict[str, int | None] = {m["id"]: None for m in MIRROR_DEFS}
_LATENCY_LOCK = threading.Lock()


def get_mirrors_with_latency() -> list[dict[str, Any]]:
    with _LATENCY_LOCK:
        return [
            {**m, "latencyMs": _MIRROR_LATENCY.get(m["id"])}
            for m in MIRROR_DEFS
        ]


def _ping_one(m: dict[str, str]) -> tuple[str, int]:
    t0 = time.perf_counter()
    try:
        with httpx.Client(timeout=5.0, follow_redirects=True) as client:
            r = client.head(m["url"], headers={"User-Agent": USER_AGENT})
            if r.status_code < 500:
                return m["id"], max(1, round((time.perf_counter() - t0) * 1000))
    except Exception:
        pass
    return m["id"], -1


def probe_all_mirrors() -> list[dict[str, Any]]:
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(MIRROR_DEFS)) as pool:
        results = list(pool.map(_ping_one, MIRROR_DEFS))
    with _LATENCY_LOCK:
        for mid, ms in results:
            _MIRROR_LATENCY[mid] = ms
    return get_mirrors_with_latency()


def probe_mirrors_async() -> None:
    threading.Thread(target=probe_all_mirrors, daemon=True).start()


def build_download_url(mirror_id: str, repo: str, filename: str) -> str:
    if mirror_id == "modelscope":
        return f"https://modelscope.cn/models/{repo}/resolve/master/{filename}"
    if mirror_id == "hf-mirror":
        return f"https://hf-mirror.com/{repo}/resolve/main/{filename}"
    return f"https://huggingface.co/{repo}/resolve/main/{filename}"


def _pick_best_gguf(files: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Pick optimal single-file Q4 GGUF (skip mmproj and split shards like 00001-of-00002)."""
    candidates = []
    for f in files:
        name = f.get("Name") or f.get("path") or ""
        size = int(f.get("Size") or f.get("size") or 0)
        low = name.lower()
        if not low.endswith(".gguf"):
            continue
        if "mmproj" in low or "-of-" in low or "/" in name:
            continue
        candidates.append({"name": name, "size": size})
    if not candidates:
        return None
    for pref in ("ud-q4_k_xl", "q4_k_m", "q4_k_s", "iq4_xs", "q5_k_m", "q4_0", "q6_k"):
        hit = next((c for c in candidates if pref in c["name"].lower()), None)
        if hit:
            return hit
    return sorted(candidates, key=lambda x: x["size"])[0]


def _est_tps_from_gb(size_gb: float) -> int:
    if size_gb <= 3.5:
        return 115
    if size_gb <= 6.2:
        return 75
    if size_gb <= 9.5:
        return 45
    return 25


def _inspect_repo_gguf(repo: str, mirror_id: str) -> dict[str, Any] | None:
    """Resolve the best single-file GGUF inside a repo via active mirror (with fallback)."""
    order = (
        ["modelscope", "hf-mirror", "huggingface"]
        if mirror_id == "modelscope"
        else ["hf-mirror", "huggingface", "modelscope"]
        if mirror_id == "hf-mirror"
        else ["huggingface", "hf-mirror", "modelscope"]
    )
    with httpx.Client(timeout=8.0, follow_redirects=True) as client:
        for src in order:
            try:
                if src == "modelscope":
                    r = client.get(
                        f"https://modelscope.cn/api/v1/models/{repo}/repo/files?Revision=master&Recursive=False"
                    )
                    if r.status_code != 200:
                        continue
                    files = r.json().get("Data", {}).get("Files") or []
                else:
                    base = "https://hf-mirror.com" if src == "hf-mirror" else "https://huggingface.co"
                    r = client.get(f"{base}/api/models/{repo}/tree/main")
                    if r.status_code != 200:
                        continue
                    files = r.json() if isinstance(r.json(), list) else []
                pick = _pick_best_gguf(files)
                if pick:
                    size_gb = round(pick["size"] / (1024**3), 2) if pick["size"] else 5.0
                    short_name = repo.split("/")[-1]
                    short_name = re.sub(r"[-_]?GGUF$", "", short_name, flags=re.IGNORECASE)
                    mid = re.sub(r"[^a-zA-Z0-9._-]+", "-", short_name).lower()
                    return {
                        "id": mid,
                        "name": short_name,
                        "repo": repo,
                        "file": pick["name"],
                        "sizeGb": size_gb,
                        "vramGb": round(size_gb + 0.85, 1),
                        "estTps": _est_tps_from_gb(size_gb),
                        "source": src,
                    }
            except Exception:
                continue
    return None


def search_gguf_models(query: str, mirror_id: str = "modelscope") -> list[dict[str, Any]]:
    q = (query or "").strip()
    if not q:
        return list(MODEL_CATALOG["llm"])

    # Direct owner/repo lookup
    if "/" in q and " " not in q:
        clean_repo = q.strip("/")
        if clean_repo.startswith("http"):
            parts = [p for p in clean_repo.split("/") if p]
            if len(parts) >= 2:
                clean_repo = f"{parts[-2]}/{parts[-1]}"
        res = _inspect_repo_gguf(clean_repo, mirror_id)
        return [res] if res else []

    # 1. Start with matching curated catalog items
    low_q = q.lower()
    results: list[dict[str, Any]] = [
        dict(item)
        for item in MODEL_CATALOG["llm"]
        if low_q in item["name"].lower() or low_q in item["repo"].lower() or low_q in item["id"].lower()
    ]
    seen_repos = {item["repo"].lower() for item in results}

    # 2. Live online search for GGUF repos (HF-Mirror / HuggingFace API)
    api_bases = (
        ["https://huggingface.co", "https://hf-mirror.com"]
        if mirror_id == "huggingface"
        else ["https://hf-mirror.com", "https://huggingface.co"]
    )
    candidate_repos: list[str] = []
    with httpx.Client(timeout=8.0, follow_redirects=True) as client:
        for base in api_bases:
            try:
                r = client.get(
                    f"{base}/api/models",
                    params={
                        "search": f"{q} GGUF",
                        "filter": "gguf",
                        "sort": "downloads",
                        "direction": "-1",
                        "limit": "8",
                    },
                )
                if r.status_code == 200 and isinstance(r.json(), list):
                    for row in r.json():
                        rid = row.get("id") or ""
                        if rid and rid.lower() not in seen_repos:
                            candidate_repos.append(rid)
                            seen_repos.add(rid.lower())
                    break
            except Exception:
                continue

    if candidate_repos:
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            futs = [pool.submit(_inspect_repo_gguf, rid, mirror_id) for rid in candidate_repos[:6]]
            for fut in futs:
                item = fut.result()
                if item:
                    results.append(item)

    return results[:12]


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

        # Build mirror fallback URL list so downloads succeed even if one mirror lacks the repo
        order = (
            ["modelscope", "hf-mirror", "huggingface"]
            if mirror_id == "modelscope"
            else ["hf-mirror", "huggingface", "modelscope"]
            if mirror_id == "hf-mirror"
            else ["huggingface", "hf-mirror", "modelscope"]
        )
        urls = [build_download_url(m, repo, filename) for m in order]
        dest = dest_dir / "gguf" / filename
        t = threading.Thread(
            target=self._run_download, args=(model_id, urls, dest), daemon=True
        )
        t.start()
        return dict(task)

    def _run_download(self, model_id: str, urls: list[str], dest: Path) -> None:
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            url = None
            total = 0
            supports_ranges = False
            last_err = None

            for cand_url in urls:
                try:
                    req = urllib.request.Request(
                        cand_url, headers={"User-Agent": USER_AGENT, "Range": "bytes=0-0"}
                    )
                    with urllib.request.urlopen(req, timeout=20) as resp:
                        cr = resp.headers.get("Content-Range") or ""
                        total = (
                            int(cr.split("/")[-1])
                            if "/" in cr
                            else int(resp.headers.get("Content-Length") or 0)
                        )
                        supports_ranges = resp.status == 206
                        url = cand_url
                        break
                except Exception as exc:
                    last_err = exc
                    continue

            if not url:
                raise RuntimeError(f"所有镜像源均无法访问该文件: {last_err}")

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
