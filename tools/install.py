"""Install model data locally. Never fetch assets inside the running assistant."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent / ".runtime"


def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def get(item, verify):
    target = ROOT / item["file"]
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file() and digest(target) == item["sha256"]:
        print("Verified", target.name, flush=True)
        return target
    if verify:
        raise ValueError("Missing or invalid file " + str(target))
    partial = target.with_suffix(target.suffix + ".part")
    for attempt in range(4):
        offset = partial.stat().st_size if partial.is_file() else 0
        print(f"Fetching {target.name}, starting at {offset // 1048576} MiB", flush=True)
        try:
            with requests.get(
                item["source"],
                stream=True,
                timeout=(15, 70),
                headers={"Range": f"bytes={offset}-"} if offset else {},
            ) as resp:
                if resp.status_code == 416:
                    partial.unlink(missing_ok=True)
                    continue
                resp.raise_for_status()
                if resp.status_code == 206 and not resp.headers.get("Content-Range", "").startswith(
                    f"bytes {offset}-"
                ):
                    raise ValueError("Unexpected range from server.")
                with partial.open("ab" if resp.status_code == 206 else "wb") as f:
                    for chunk in resp.iter_content(1024 * 1024):
                        f.write(chunk)
            if digest(partial) == item["sha256"]:
                partial.replace(target)
                return target
            partial.unlink(missing_ok=True)
        except requests.RequestException:
            if attempt == 3:
                raise
    raise RuntimeError(f"Download did not verify: {target.name}")


def install(archive):
    with zipfile.ZipFile(archive) as z:
        for member in z.infolist():
            f = Path(member.filename).name
            if f == "llama-server.exe" or f.endswith(".dll") or f.lower().startswith("license"):
                target = archive.parent / f
                temp = target.with_suffix(target.suffix + ".installing")
                with z.open(member) as origin, temp.open("wb") as out:
                    shutil.copyfileobj(origin, out)
                temp.replace(target)


def cuda_runtime(verify):
    """Share the same NVIDIA runtime between CTranslate2 and llama.cpp."""
    if not verify:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "nvidia-cudnn-cu12==9.5.1.17",
                "nvidia-cublas-cu12==12.4.5.8",
                "nvidia-cuda-runtime-cu12==12.4.127",
            ],
            check=True,
        )
    root = Path(sys.prefix) / "Lib/site-packages/nvidia"
    if not (root / "cudnn/bin/cudnn64_9.dll").is_file():
        raise ValueError("Missing NVIDIA cuDNN runtime.")
    folder = ROOT / "cuda"
    folder.mkdir(parents=True, exist_ok=True)
    for package, name in (
        ("cublas", "cublas64_12.dll"),
        ("cublas", "cublasLt64_12.dll"),
        ("cuda_runtime", "cudart64_12.dll"),
    ):
        source = root / package / "bin" / name
        target = folder / name
        if target.is_file() and (source.samefile(target) or digest(source) == digest(target)):
            continue
        if verify:
            raise ValueError("Missing or incorrect " + name)
        temp = target.with_suffix(".installing")
        temp.unlink(missing_ok=True)
        try:
            os.link(source, temp)
        except OSError:
            shutil.copyfile(source, temp)
        temp.replace(target)


def selected_files(manifest, use_gpu, vision):
    for item in manifest:
        path = item["file"]
        if path.startswith("cuda/") and not use_gpu:
            continue
        if not vision and path.endswith((".gguf", ".zip")):
            continue
        yield item


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--verify", action="store_true")
    ap.add_argument(
        "--no-vision",
        action="store_true",
        help="Skip the optional vision model and model server downloads.",
    )
    ap.add_argument("--device", choices=("cpu", "auto", "cuda"), default="auto")
    args = ap.parse_args()
    use_gpu = args.device == "cuda" or (
        args.device == "auto" and shutil.which("nvidia-smi") is not None
    )
    if use_gpu:
        cuda_runtime(args.verify)
    manifest = json.loads((HERE / "files.json").read_text(encoding="utf8"))
    selected = list(selected_files(manifest, use_gpu, not args.no_vision))
    with ThreadPoolExecutor(3) as pool:
        for path in pool.map(lambda item: get(item, args.verify), selected):
            if not args.verify and path.suffix == ".zip":
                install(path)
            if path.suffix == ".zip" and not (path.parent / "llama-server.exe").is_file():
                raise ValueError("Missing model server. Run Setup.cmd again.")
    print("Kite files verified.")


if __name__ == "__main__":
    main()
