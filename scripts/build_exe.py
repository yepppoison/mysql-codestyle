"""Build release/mysql-codestyle.exe: one file with the whole web/dist embedded + a tiny local web server.

Needs only Windows (csc.exe from .NET Framework 4.x is part of the OS) and a built web/dist.
    python scripts/build_exe.py
"""
from __future__ import annotations

import gzip
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "web" / "dist"
SRC = ROOT / "launcher" / "Launcher.cs"
OBJ = ROOT / "launcher" / "obj"
EXE = ROOT / "release" / "mysql-codestyle.exe"
ICON = ROOT / "launcher" / "app.ico"

# Text and wasm compress well; .whl/.zip are already compressed and are embedded as is.
COMPRESSIBLE = {".html", ".js", ".mjs", ".css", ".json", ".wasm", ".cfg", ".svg", ".txt", ".sql"}


def find_csc() -> Path:
    windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    for fw in ("Framework64", "Framework"):
        p = windir / "Microsoft.NET" / fw / "v4.0.30319" / "csc.exe"
        if p.exists():
            return p
    sys.exit("Не найден csc.exe из .NET Framework 4.x.")


def main() -> None:
    index = DIST / "index.html"
    if not index.exists():
        sys.exit("Папка web/dist не найдена. Соберите страницу по инструкции в README.md.")
    version = json.loads((ROOT / "web" / "package.json").read_text(encoding="utf-8"))["version"]
    match = re.fullmatch(r"(\d+\.\d+\.\d+)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?", version)
    if match is None:
        sys.exit("В web/package.json указана неверная версия приложения.")
    if f'name="application-version" content="{version}"' not in index.read_text(encoding="utf-8"):
        sys.exit(f"Версия в web/dist не совпадает с {version}. Сначала пересоберите страницу.")
    csc = find_csc()
    if OBJ.resolve() != OBJ:
        sys.exit("Временный каталог сборки должен находиться внутри launcher/obj.")
    shutil.rmtree(OBJ, ignore_errors=True)
    OBJ.mkdir(parents=True)
    EXE.parent.mkdir(parents=True, exist_ok=True)
    version_src = OBJ / "Version.cs"
    windows_version = match[1] + ".0"
    version_src.write_text(
        "using System.Reflection;\n"
        f'[assembly: AssemblyVersion("{windows_version}")]\n'
        f'[assembly: AssemblyFileVersion("{windows_version}")]\n'
        f'[assembly: AssemblyInformationalVersion("{version}")]\n',
        encoding="ascii",
    )

    res_args = []
    for i, f in enumerate(sorted(p for p in DIST.rglob("*") if p.is_file())):
        rel = f.relative_to(DIST).as_posix()
        if "," in rel:
            sys.exit(f"Запятая в имени файла не поддерживается: {rel}")
        if f.suffix.lower() in COMPRESSIBLE:
            gz = OBJ / f"res{i}.gz"
            gz.write_bytes(gzip.compress(f.read_bytes(), compresslevel=9, mtime=0))
            res_args.append(f"/resource:{gz},gz/{rel}")
        else:
            res_args.append(f"/resource:{f},raw/{rel}")

    icon = [f"/win32icon:{ICON}"] if ICON.exists() else []  # regenerate: scripts/make_icon.py
    temporary_exe = OBJ / EXE.name
    cmd = [str(csc), "/nologo", "/target:exe", "/optimize+", "/platform:anycpu", "/codepage:65001",
           "/reference:System.Drawing.dll",
           *icon, f"/out:{temporary_exe}", str(SRC), str(version_src), *res_args]
    try:
        r = subprocess.run(cmd)
        if r.returncode != 0:
            sys.exit(f"Сборка exe завершилась с ошибкой ({r.returncode}).")
        temporary_exe.replace(EXE)
    finally:
        shutil.rmtree(OBJ, ignore_errors=True)
    print(f"Собрано: {EXE} · {version} ({EXE.stat().st_size / 2**20:.1f} МБ)")


if __name__ == "__main__":
    main()
