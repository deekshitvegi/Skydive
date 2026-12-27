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
WHISPER = "https://huggingface.co/mobiuslabsgmbh/faster-whisper-large-v3-turbo/resolve/0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf/"
PIPER = "https://huggingface.co/rhasspy/piper-voices/resolve/6992629d6fdfcf57cbf19cae34e747a532a390f6/en/en_US/lessac/medium/"
LLAMA = "https://github.com/ggml-org/llama.cpp/releases/download/b13726/"
MODELS = [
    ("Qwen3.5-4B-Q4_K_M.gguf", QWEN, "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4"),
    ("mmproj-F16.gguf", QWEN, "cd88edcf8d031894960bb0c9c5b9b7e1fea6ebee02b9f7ce925a00d12891f864"),
    (
        "whisper-turbo/config.json",
        WHISPER,
        "b0253ea6c0d3bea6b1e19e91a02acfd3b53f4467362efcb5a3e6b16c9b3a9b7e",
    ),
    (
        "whisper-turbo/model.bin",
        WHISPER,
        "e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da",
    ),
    (
        "whisper-turbo/tokenizer.json",
        WHISPER,
        "297b13372ac43916285644fb9687add3cc62ee2a1adb60da3dc25cc94c1871fd",
    ),
    (
        "whisper-turbo/preprocessor_config.json",
        WHISPER,
        "7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711",
    ),
    (
        "whisper-turbo/vocabulary.json",
        WHISPER,
        "c69260f2ab26d659b7c398f9a2b2b48ed0df16c3b47d7326782fd9cba71690c1",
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
