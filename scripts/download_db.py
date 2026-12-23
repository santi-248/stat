"""Descarga y verifica data/stat.db desde un GitHub Release fijo (por defecto data-latest)."""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

import requests

ROOT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_REPO = "santi-248/stat"
DEFAULT_TAG = "data-latest"
DEFAULT_ASSET = "stat.db"
DEFAULT_SHA_ASSET = "stat.db.sha256"
DEFAULT_OUT = ROOT_DIR / "data" / "stat.db"
HTTP_TIMEOUT = 60


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest().lower()


def _headers() -> dict[str, str]:
    headers = {"Accept": "application/octet-stream", "User-Agent": "stat-db-downloader"}
    token = os.getenv("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _download_asset(repo: str, tag: str, asset_name: str, dest: Path) -> None:
    url = f"https://github.com/{repo}/releases/download/{tag}/{asset_name}"
    try:
        resp = requests.get(url, headers=_headers(), timeout=HTTP_TIMEOUT, stream=True)
    except requests.RequestException as exc:
        raise RuntimeError(f"Error de red al descargar {asset_name}: {type(exc).__name__}") from exc
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code} al descargar {asset_name} desde release {tag}")
    with dest.open("wb") as fh:
        for chunk in resp.iter_content(chunk_size=65536):
            if chunk:
                fh.write(chunk)


def _check_sqlite(path: Path) -> None:
    conn = sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True)
    try:
        result = conn.execute("PRAGMA integrity_check;").fetchone()
        if not result or result[0] != "ok":
            raise RuntimeError(f"PRAGMA integrity_check fallo: {result}")
        fk_errors = conn.execute("PRAGMA foreign_key_check;").fetchall()
        if fk_errors:
            raise RuntimeError(f"PRAGMA foreign_key_check encontro {len(fk_errors)} errores")
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Descarga y verifica stat.db desde GitHub Releases")
    parser.add_argument("--repo", default=os.getenv("GITHUB_REPOSITORY", DEFAULT_REPO))
    parser.add_argument("--tag", default=DEFAULT_TAG)
    parser.add_argument("--asset", default=DEFAULT_ASSET)
    parser.add_argument("--sha-asset", default=DEFAULT_SHA_ASSET)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--skip-sha", action="store_true", help="Omitir verificacion de archivo .sha256")
    args = parser.parse_args()

    out_path = args.out.resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="stat_db_dl_") as tmpdir:
        tmp = Path(tmpdir)
        db_tmp = tmp / args.asset
        print(f"[INFO] Descargando {args.asset} desde {args.repo} (release {args.tag})...")
        _download_asset(args.repo, args.tag, args.asset, db_tmp)
        actual_sha = _sha256_file(db_tmp)

        if not args.skip_sha:
            sha_tmp = tmp / args.sha_asset
            _download_asset(args.repo, args.tag, args.sha_asset, sha_tmp)
            expected_raw = sha_tmp.read_text(encoding="utf-8", errors="replace").strip().split()
            if not expected_raw:
                raise RuntimeError(f"{args.sha_asset} esta vacio")
            expected_sha = expected_raw[0].lower()
            if actual_sha != expected_sha:
                raise RuntimeError(
                    f"SHA-256 no coincide para {args.asset}: esperado {expected_sha}, real {actual_sha}"
                )
            print(f"[OK] SHA-256 verificado: {actual_sha}")
        else:
            print(f"[INFO] SHA-256 calculado (sin archivo remoto): {actual_sha}")

        _check_sqlite(db_tmp)
        print("[OK] Integridad SQLite y claves foraneas verificadas")

        shutil.move(str(db_tmp), str(out_path))
        print(f"[OK] Base instalada en {out_path} ({out_path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"[ERR] {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
