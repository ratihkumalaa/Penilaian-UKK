"""
HTML5 Game Preview Handler
==========================
Menerima file ZIP export HTML5 Construct 3, mengekstraknya ke folder
data/previews/<session_id>/ dan melayani file-filenya sebagai static content
melalui server yang sudah berjalan.

Alur kerja:
1. User upload file ZIP (hasil export HTML5 dari Construct 3)
2. Sistem ekstrak ke folder sementara yang unik
3. Dashboard membuka iframe ke /preview/<session_id>/
4. Playwright (jika tersedia) otomatis ambil screenshot + probe input

Construct 3 export ZIP biasanya berisi:
- index.html (atau game.html)
- c3runtime.js / sw.js / offline.js / main.js / workermain.js
- Folder: images/, sounds/, icons/, scripts/, files/
"""

from __future__ import annotations

import hashlib
import json
import shutil
import time
import zipfile
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PREVIEWS_DIR = PROJECT_ROOT / "data" / "previews"

# MIME types untuk static file serving
MIME_TYPES: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".htm":  "text/html; charset=utf-8",
    ".js":   "application/javascript",
    ".mjs":  "application/javascript",
    ".css":  "text/css",
    ".json": "application/json",
    ".png":  "image/png",
    ".jpg":  "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif":  "image/gif",
    ".svg":  "image/svg+xml",
    ".webp": "image/webp",
    ".ico":  "image/x-icon",
    ".webm": "audio/webm",
    ".ogg":  "audio/ogg",
    ".mp3":  "audio/mpeg",
    ".wav":  "audio/wav",
    ".aac":  "audio/aac",
    ".m4a":  "audio/mp4",
    ".wasm": "application/wasm",
    ".txt":  "text/plain; charset=utf-8",
    ".xml":  "application/xml",
    ".ttf":  "font/ttf",
    ".woff": "font/woff",
    ".woff2":"font/woff2",
}

# Nama file entry point yang dicari secara berurutan
ENTRY_CANDIDATES = [
    "index.html",
    "game.html",
    "index.htm",
    "game.htm",
]


def extract_html5_zip(
    zip_bytes: bytes,
    session_id: str,
    max_size_mb: float = 200.0,
) -> dict[str, Any]:
    """
    Ekstrak ZIP export HTML5 Construct 3 ke folder preview lokal.
    Mengembalikan info sesi: session_id, preview_url_path, entry_file, file_count, size_mb.
    """
    if not session_id:
        raise ValueError("session_id tidak boleh kosong.")

    size_mb = len(zip_bytes) / (1024 * 1024)
    if size_mb > max_size_mb:
        raise ValueError(f"File ZIP terlalu besar ({size_mb:.1f} MB > batas {max_size_mb} MB).")

    dest_dir = PREVIEWS_DIR / _safe_session(session_id)
    if dest_dir.exists():
        shutil.rmtree(dest_dir, ignore_errors=True)
    dest_dir.mkdir(parents=True, exist_ok=True)

    if not zipfile.is_zipfile(__import__("io").BytesIO(zip_bytes)):
        raise ValueError("File bukan ZIP yang valid. Pastikan Anda mengekspor game sebagai HTML5 dari Construct 3.")

    extracted_files: list[str] = []
    with zipfile.ZipFile(__import__("io").BytesIO(zip_bytes)) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            safe_name = _sanitize_path(info.filename)
            if not safe_name:
                continue
            out_path = dest_dir / safe_name
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(zf.read(info.filename))
            extracted_files.append(safe_name)

    if not extracted_files:
        raise ValueError("ZIP tidak berisi file yang dapat diekstrak.")

    # Cari entry point HTML
    entry_file = _find_entry_file(extracted_files)

    # Buat metadata sesi
    meta = {
        "session_id": session_id,
        "created_at": time.time(),
        "entry_file": entry_file,
        "file_count": len(extracted_files),
        "size_mb": round(size_mb, 2),
        "files": extracted_files[:200],
        "preview_url_path": f"/preview/{_safe_session(session_id)}/{entry_file}",
    }
    (dest_dir / "_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def get_preview_sessions() -> list[dict[str, Any]]:
    """Kembalikan daftar semua sesi preview HTML5 yang tersimpan."""
    PREVIEWS_DIR.mkdir(parents=True, exist_ok=True)
    sessions: list[dict[str, Any]] = []
    for meta_file in sorted(PREVIEWS_DIR.glob("*/_meta.json"), reverse=True):
        try:
            sessions.append(json.loads(meta_file.read_text(encoding="utf-8")))
        except Exception:
            continue
    return sessions


def get_session_file(session_id: str, rel_path: str) -> tuple[bytes, str] | None:
    """
    Kembalikan (content_bytes, mime_type) untuk file dalam sesi preview,
    atau None jika tidak ditemukan / path tidak aman.
    """
    safe_sess = _safe_session(session_id)
    safe_rel = _sanitize_path(rel_path)
    if not safe_sess or not safe_rel:
        return None

    target = PREVIEWS_DIR / safe_sess / safe_rel
    # Path traversal guard
    try:
        target.resolve().relative_to((PREVIEWS_DIR / safe_sess).resolve())
    except ValueError:
        return None

    if not target.is_file():
        return None

    suffix = target.suffix.lower()
    mime = MIME_TYPES.get(suffix, "application/octet-stream")
    return target.read_bytes(), mime


def delete_preview_session(session_id: str) -> bool:
    """Hapus folder sesi preview."""
    dest_dir = PREVIEWS_DIR / _safe_session(session_id)
    if dest_dir.exists():
        shutil.rmtree(dest_dir, ignore_errors=True)
        return True
    return False


def _find_entry_file(files: list[str]) -> str:
    """Temukan file entry point HTML dari daftar file dalam ZIP."""
    lower_map = {f.lower(): f for f in files}
    # Cari di root terlebih dahulu
    for candidate in ENTRY_CANDIDATES:
        if candidate in lower_map:
            return lower_map[candidate]
    # Cari satu level subdirektori
    for candidate in ENTRY_CANDIDATES:
        for key, original in lower_map.items():
            parts = key.split("/")
            if len(parts) == 2 and parts[1] == candidate:
                return original
    # Fallback: file HTML pertama yang ditemukan
    for f in files:
        if f.lower().endswith((".html", ".htm")):
            return f
    return files[0]


def _sanitize_path(raw: str) -> str:
    """
    Sanitasi path dari ZIP agar aman: buang karakter berbahaya dan
    cegah path traversal.
    """
    # Normalize separators
    cleaned = raw.replace("\\", "/").strip("/")
    # Buang komponen berbahaya
    parts = [p for p in cleaned.split("/") if p and p != ".." and p != "."]
    if not parts:
        return ""
    return "/".join(parts)


def _safe_session(session_id: str) -> str:
    return "".join(c for c in session_id if c.isalnum() or c in "-_")


def generate_session_id(zip_bytes: bytes, student_id: str = "") -> str:
    """Buat session ID unik berdasarkan hash ZIP + waktu."""
    digest = hashlib.sha256(zip_bytes[:4096]).hexdigest()[:8]
    ts = hex(int(time.time() * 1000))[-6:]
    slug = "".join(c for c in student_id if c.isalnum() or c in "-_")[:12]
    return f"{slug}-{digest}-{ts}" if slug else f"{digest}-{ts}"
