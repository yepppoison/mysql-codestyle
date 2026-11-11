"""Build the browser bundle: web/public/{pyodide,wheels,config,manifest.json}.

Everything comes from pinned versions (scripts/bundle-lock.json) and is
verified by sha256. Nothing in the bundle is loaded from the network at runtime.

Usage:
  python scripts/build_bundle.py                       # download what is missing into .cache/
  python scripts/build_bundle.py --pyodide-archive PATH --wheels-dir DIR   # offline / internal mirror

Without internet access put into .cache/ (or pass the options):
  .cache/pyodide-314.0.7.tar.bz2   (GitHub release of Pyodide)
  .cache/wheels/<every wheel from bundle-lock.json>
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCK = json.loads((ROOT / "scripts" / "bundle-lock.json").read_text(encoding="utf-8"))
PUBLIC = ROOT / "web" / "public"
CACHE = ROOT / ".cache"
CORE_FILES = ("pyodide.mjs", "pyodide.asm.js", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip",
              "pyodide-lock.json", "pyodide.js")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url: str, target: Path) -> None:
    print(f"download {url}")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".part")
    if not url.startswith("https://"):
        sys.exit(f"refusing to download over an insecure scheme: {url}")
    with urllib.request.urlopen(url, timeout=120) as resp, open(tmp, "wb") as out:  # noqa: S310 - pinned URL
        shutil.copyfileobj(resp, out)
    tmp.replace(target)


def get_archive(arg: str | None) -> Path:
    if arg:
        p = Path(arg)
        if not p.exists():
            sys.exit(f"--pyodide-archive not found: {p}")
        return p
    p = CACHE / LOCK["pyodide"]["archive"]
    if not p.exists():
        try:
            download(LOCK["pyodide"]["url"], p)
        except OSError as exc:
            sys.exit(f"Cannot download Pyodide ({exc}). Put {p.name} into {CACHE} or use --pyodide-archive")
    return p


def check_archive(p: Path) -> Path:
    digest = sha256(p)
    if digest != LOCK["pyodide"]["sha256"]:
        sys.exit(f"sha256 of {p.name} is {digest}, expected {LOCK['pyodide']['sha256']}")
    return p


def resolve_packages(lock: dict, names: list[str]) -> list[str]:
    pkgs = lock["packages"]
    seen: list[str] = []

    def add(n: str) -> None:
        n = n.lower()
        if n in seen:
            return
        if n not in pkgs:
            sys.exit(f"package {n} not in pyodide-lock.json")
        seen.append(n)
        for d in pkgs[n].get("depends", []):
            add(d)

    for n in names:
        add(n)
    return seen


def extract_pyodide(archive: Path, dest: Path) -> list[str]:
    dest.mkdir(parents=True, exist_ok=True)
    print(f"extract {archive.name}")
    with tarfile.open(archive, "r:bz2") as tar:
        members = {m.name.split("/", 1)[1]: m for m in tar.getmembers() if "/" in m.name and m.isfile()}
        lock_member = members.get("pyodide-lock.json")
        if lock_member is None:
            sys.exit("pyodide-lock.json not found in archive")
        lock = json.load(tar.extractfile(lock_member))
        if lock["info"].get("python") != LOCK["pyodide"]["python"]:
            sys.exit(f"archive has Python {lock['info'].get('python')}, expected {LOCK['pyodide']['python']}")
        names = resolve_packages(lock, LOCK["pyodide"]["packages"])
        wanted = [f for f in CORE_FILES if f in members]
        for n in names:
            info = lock["packages"][n]
            wanted.append(info["file_name"])
        for name in wanted:
            data = tar.extractfile(members[name]).read()
            (dest / name).write_bytes(data)
        for n in names:  # verify package hashes from pyodide-lock.json
            info = lock["packages"][n]
            if sha256(dest / info["file_name"]) != info["sha256"]:
                sys.exit(f"sha256 mismatch for {info['file_name']}")
    print(f"pyodide packages: {', '.join(names)}")
    return names


def get_wheels(wheels_dir: str | None, dest: Path) -> list[str]:
    src = Path(wheels_dir) if wheels_dir else CACHE / "wheels"
    src.mkdir(parents=True, exist_ok=True)
    missing = [w for w in LOCK["wheels"] if not (src / w).exists()]
    if missing and not wheels_dir:
        specs = [w.split("-")[0].replace("_", "-") + "==" + w.split("-")[1] for w in missing]
        cmd = [sys.executable, "-m", "pip", "download", "--no-deps", "--only-binary=:all:", "--platform", "any",
               "--python-version", "3.14", "--implementation", "py", "--abi", "none", "-d", str(src), *specs]
        print("pip download", " ".join(specs))
        if subprocess.run(cmd).returncode != 0:
            sys.exit(f"Cannot download wheels. Put them into {src} (see bundle-lock.json)")
    dest.mkdir(parents=True, exist_ok=True)
    out = []
    for name, digest in LOCK["wheels"].items():
        p = src / name
        if not p.exists():
            sys.exit(f"wheel not found: {p}")
        if sha256(p) != digest:
            sys.exit(f"sha256 mismatch: {p}")
        shutil.copy2(p, dest / name)
        out.append(name)
    return out


def build_plugin_wheel(dest: Path, *, offline: bool) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        cmd = [sys.executable, "-m", "pip", "wheel", "--no-deps", "--no-build-isolation", "-w", tmp,
               str(ROOT / "plugin")]
        result = subprocess.run(cmd, capture_output=True)
        if result.returncode != 0:
            if offline:
                sys.stderr.buffer.write(result.stderr)
                sys.exit("Для сборки --rules-only нужны локальные setuptools и wheel. Текущий бандл сохранён.")
            cmd.remove("--no-build-isolation")
            subprocess.run(cmd, check=True)
        whl = next(Path(tmp).glob("sqlfluff_dbsp-*.whl"))
        shutil.copy2(whl, dest / whl.name)
        return whl.name


def plugin_version() -> str:
    text = (ROOT / "plugin" / "src" / "sqlfluff_dbsp" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.M)
    if not m:
        sys.exit("__version__ not found in plugin/src/sqlfluff_dbsp/__init__.py")
    toml = (ROOT / "plugin" / "pyproject.toml").read_text(encoding="utf-8")
    m2 = re.search(r'^version\s*=\s*"([^"]+)"', toml, re.M)
    if not m2 or m2.group(1) != m.group(1):
        sys.exit(f"plugin version mismatch: __init__.py {m.group(1)} vs pyproject.toml {m2.group(1) if m2 else '?'}")
    return m.group(1)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pyodide-archive", help="path to pyodide-314.0.7.tar.bz2 (local file or mirror copy)")
    ap.add_argument("--wheels-dir", help="directory with pinned wheels (no download)")
    ap.add_argument("--rules-only", action="store_true",
                    help="keep web/public/pyodide and pinned wheels, rebuild only the plugin wheel, config and "
                         "manifest (after changing config/.sqlfluff or plugin/; needs an existing bundle, no network)")
    args = ap.parse_args()
    version = plugin_version()

    if args.rules_only:
        old = json.loads((PUBLIC / "manifest.json").read_text(encoding="utf-8"))
        names = old["pyodide_packages"]
        wheels = [w for w in old["wheels"] if not w.startswith("sqlfluff_dbsp-")]
        for w in wheels:
            if sha256(PUBLIC / "wheels" / w) != LOCK["wheels"][w]:
                sys.exit(f"sha256 mismatch: wheels/{w}")
    else:
        for sub in ("pyodide", "wheels", "config"):
            shutil.rmtree(PUBLIC / sub, ignore_errors=True)
        names = extract_pyodide(check_archive(get_archive(args.pyodide_archive)), PUBLIC / "pyodide")
        wheels = get_wheels(args.wheels_dir, PUBLIC / "wheels")
    plugin_whl = build_plugin_wheel(PUBLIC / "wheels", offline=args.rules_only)
    for old_wheel in (PUBLIC / "wheels").glob("sqlfluff_dbsp-*.whl"):
        if old_wheel.name != plugin_whl:
            old_wheel.unlink()
    (PUBLIC / "config").mkdir(parents=True, exist_ok=True)
    # served as sqlfluff.cfg: many static servers hide dotfiles (.sqlfluff)
    shutil.copy2(ROOT / "config" / ".sqlfluff", PUBLIC / "config" / "sqlfluff.cfg")

    files = {}
    for p in sorted(PUBLIC.rglob("*")):
        if p.is_file() and p.name != "manifest.json" and p.relative_to(PUBLIC).parts[0] in ("pyodide", "wheels",
                                                                                              "config"):
            files[p.relative_to(PUBLIC).as_posix()] = {"sha256": sha256(p), "size": p.stat().st_size}
    manifest = {
        "build_date": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "pyodide": LOCK["pyodide"]["version"],
        "pyodide_packages": names,
        "sqlfluff": "4.5.0",
        "plugin": {"name": "sqlfluff-dbsp", "version": version, "wheel": plugin_whl},
        "config": {"path": "config/sqlfluff.cfg", "sha256": sha256(ROOT / "config" / ".sqlfluff")},
        "wheels": wheels + [plugin_whl],
        "files": files,
    }
    (PUBLIC / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")
    total = sum(f["size"] for f in files.values())
    print(f"bundle: {len(files)} files, {total / 1e6:.1f} MB -> {PUBLIC}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
