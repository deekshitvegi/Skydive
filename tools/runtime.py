"""Install the selected workstation's local models from pinned upstream releases."""

import argparse
import hashlib
import shutil
import subprocess
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1] / ".runtime"
QWEN = "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/e87f176479d0855a907a41277aca2f8ee7a09523/"
WHISPER = "https://huggingface.co/Systran/faster-whisper-medium.en/resolve/a29b04bd15381511a9af671baec01072039215e3/"
PIPER = "https://huggingface.co/rhasspy/piper-voices/resolve/6992629d6fdfcf57cbf19cae34e747a532a390f6/en/en_US/lessac/medium/"
LLAMA = "https://github.com/ggml-org/llama.cpp/releases/download/b13726/"
MODELS = [
    ("Qwen3.5-4B-Q4_K_M.gguf", QWEN, "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4"),
    ("mmproj-F16.gguf", QWEN, "cd88edcf8d031894960bb0c9c5b9b7e1fea6ebee02b9f7ce925a00d12891f864"),
    ("whisper/config.json", WHISPER, "4a1848ebabe7938d9797c15a2e8e4ce1d36e6fd4a43d096ae5955257c67c7962"),
    ("whisper/model.bin", WHISPER, "11b220779aea4c6f3ce9d2549c8a95ea869ed84066864b999531ef53e594fe5b"),
    (
        "whisper/vocabulary.txt",
        WHISPER,
        "ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf",
    ),
    (
        "whisper/tokenizer.json",
        WHISPER,
        "929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df",
    ),
    (
        "en_US-lessac-medium.onnx",
        PIPER,
        "5efe09e69902187827af646e1a6e9d269dee769f9877d17b16b1b46eeaaf019f",
    ),
    (
        "en_US-lessac-medium.onnx.json",
        PIPER,
        "efe19c417bed055f2d69908248c6ba650fa135bc868b0e6abb3da181dab690a0",
    ),
]
VULKAN = (
    "runtime/llama-b13726-bin-win-vulkan-x64.zip",
    LLAMA,
    "a8850b42cdcea9f407c748c1dad116472f9f862d83491ec6a60a15cc4ca5cac5",
)
CUDA = [
    (
        "cuda/llama-b13726-bin-win-cuda-12.4-x64.zip",
        LLAMA,
        "cd9439caa2ff21064eea6804a6337fdd86ed92626435ba5e2627ce287311c473",
    ),
    (
        "cuda/cudart-llama-bin-win-cuda-12.4-x64.zip",
        LLAMA,
        "8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6",
    ),
]


def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fetch(row):
    name, url, sha = row
    p = ROOT / name
    p.parent.mkdir(exist_ok=True, parents=True)
    if p.exists() and digest(p) == sha:
        print("Verified", name, flush=True)
        return p
    temp = p.with_name(p.name + ".part")
    for attempt in range(4):
        try:
            print("Downloading", name, flush=True)
            n = temp.stat().st_size if temp.exists() else 0
            hdr = {"Range": f"bytes={n}-"} if n else {}
            with requests.get(url + p.name, stream=True, timeout=(10, 65), headers=hdr) as r:
                if r.status_code == 416:
                    temp.unlink(missing_ok=True)
                    continue
                r.raise_for_status()
                if r.status_code == 206 and not r.headers.get("Content-Range", "").startswith(
                    f"bytes {n}-"
                ):
                    raise IOError("Unexpected download offset")
                with temp.open("ab" if r.status_code == 206 else "wb") as out:
                    for chunk in r.iter_content(1024**2):
                        out.write(chunk)
            if digest(temp) != sha:
                temp.unlink(missing_ok=True)
                raise IOError(f"Checksum failed for {name}")
            temp.replace(p)
            return p
        except (requests.RequestException, IOError):
            if attempt == 3:
                raise
            time.sleep(1 + attempt)
    raise IOError(f"Couldn't install {name}")


def extract(p):
    with zipfile.ZipFile(p) as z:
        for item in z.infolist():
            f = Path(item.filename).name
            if f.endswith(".dll") or f == "llama-server.exe" or f.lower().startswith("license"):
                target = p.parent / f
                with z.open(item) as data, target.open("wb") as out:
                    shutil.copyfileobj(data, out)


def has_nvidia():
    if not shutil.which("nvidia-smi"):
        return False
    try:
        return "NVIDIA" in subprocess.check_output(["nvidia-smi", "-L"], timeout=5, text=True)
    except (OSError, subprocess.SubprocessError):
        return False


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto")
    parser.add_argument("--skip-cudnn", action="store_true")
    args = parser.parse_args()
    gpu = args.device == "cuda" or (args.device == "auto" and has_nvidia())
    if gpu and not args.skip_cudnn:
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--no-deps", "nvidia-cudnn-cu12==9.5.1.17"],
            check=True,
        )
    jobs = MODELS + [VULKAN] + (CUDA if gpu else [])
    with ThreadPoolExecutor(max_workers=3) as pool:
        for path in pool.map(fetch, jobs):
            if path.suffix == ".zip":
                extract(path)
    print("Ready. Run Kite.cmd to start.")
