"""Install model data locally. Never fetch assets inside the running assistant."""

import argparse
import hashlib
import json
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
                with z.open(member) as origin, (archive.parent / f).open("wb") as out:
                    shutil.copyfileobj(origin, out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--device", choices=("cpu", "auto", "cuda"), default="auto")
    args = ap.parse_args()
    use_gpu = args.device == "cuda" or (
        args.device == "auto" and shutil.which("nvidia-smi") is not None
    )
    if use_gpu and not args.verify:
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--no-deps", "nvidia-cudnn-cu12==9.5.1.17"],
            check=True,
        )
    manifest = json.loads((HERE / "files.json").read_text(encoding="utf8"))
    selected = [x for x in manifest if use_gpu or not x["file"].startswith("cuda/")]
    with ThreadPoolExecutor(3) as pool:
        for path in pool.map(lambda item: get(item, args.verify), selected):
            if not args.verify and path.suffix == ".zip":
                install(path)
    print("Kite files verified.")


if __name__ == "__main__":
    main()
