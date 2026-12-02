"""Built-in web server and REST API for the Teacher Assessment Dashboard."""

from __future__ import annotations

import base64
import json
import os
import shutil
import tempfile
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .html5_preview import (
    delete_preview_session,
    extract_html5_zip,
    generate_session_id,
    get_preview_sessions,
    get_session_file,
)
from .pipeline import (
    detect_duplicates,
    export_results_csv,
    export_sheets_matrix_csv,
    export_sheets_matrix_tsv,
    run_assessment,
    sync_to_google_sheets_webhook,
)
from .rubric import DEFAULT_RUBRIC_PATH, load_rubric, parse_rubric_dict

PROJECT_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = PROJECT_ROOT / "web"
SAMPLES_DIR = PROJECT_ROOT / "data" / "samples"
RUNS_DIR = PROJECT_ROOT / "data" / "runs"
APPS_SCRIPT_PATH = PROJECT_ROOT / "scripts" / "google_apps_script.gs"

# Server port — updated in serve_dashboard(); used to build local preview URLs.
_SERVER_PORT: int = 8787


class AssessmentRequestHandler(BaseHTTPRequestHandler):
    """Serves the Teacher Dashboard UI and JSON API endpoints."""

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        route = parsed.path

        if route in {"/", "/index.html"}:
            index_file = WEB_DIR / "index.html"
            if not index_file.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "web/index.html tidak ditemukan"})
                return
            self._send_bytes(
                HTTPStatus.OK,
                index_file.read_bytes(),
                "text/html; charset=utf-8",
            )
            return

        if route == "/api/rubric":
            rubric = load_rubric(DEFAULT_RUBRIC_PATH)
            self._send_json(HTTPStatus.OK, rubric.to_dict())
            return

        if route == "/api/samples":
            SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
            samples = [p.name for p in sorted(SAMPLES_DIR.glob("*.c3p"))]
            self._send_json(HTTPStatus.OK, {"samples": samples})
            return

        if route == "/api/runs":
            runs = _load_all_runs()
            self._send_json(HTTPStatus.OK, {"runs": runs, "duplicates": detect_duplicates(runs)})
            return

        if route == "/api/duplicates":
            runs = _load_all_runs()
            self._send_json(HTTPStatus.OK, {"duplicates": detect_duplicates(runs)})
            return

        if route == "/api/export.csv":
            runs = _load_all_runs()
            RUNS_DIR.mkdir(parents=True, exist_ok=True)
            csv_path = export_results_csv(runs, RUNS_DIR / "rekap_nilai.csv")
            self._send_bytes(
                HTTPStatus.OK,
                csv_path.read_bytes(),
                "text/csv; charset=utf-8",
                extra_headers={"Content-Disposition": 'attachment; filename="rekap_nilai_ukk.csv"'},
            )
            return

        if route == "/api/export_sheets.csv":
            runs = _load_all_runs()
            RUNS_DIR.mkdir(parents=True, exist_ok=True)
            csv_path = export_sheets_matrix_csv(runs, RUNS_DIR / "rekap_googlesheets.csv")
            self._send_bytes(
                HTTPStatus.OK,
                csv_path.read_bytes(),
                "text/csv; charset=utf-8",
                extra_headers={"Content-Disposition": 'attachment; filename="rekap_googlesheets_ukk.csv"'},
            )
            return

        if route == "/api/export_sheets.tsv":
            runs = _load_all_runs()
            tsv_text = export_sheets_matrix_tsv(runs, include_formulas=True)
            self._send_bytes(
                HTTPStatus.OK,
                tsv_text.encode("utf-8"),
                "text/plain; charset=utf-8",
            )
            return

        if route == "/api/apps_script":
            code = APPS_SCRIPT_PATH.read_text(encoding="utf-8") if APPS_SCRIPT_PATH.is_file() else ""
            self._send_json(HTTPStatus.OK, {"code": code})
            return

        # ── HTML5 ZIP preview static serving ─────────────────────────────────
        if route.startswith("/preview/"):
            parts = route.split("/", 3)  # ["", "preview", session_id, rel_path]
            if len(parts) >= 3:
                session_id = parts[2]
                rel_path = parts[3] if len(parts) > 3 else "index.html"
                file_result = get_session_file(session_id, rel_path or "index.html")
                if file_result:
                    content, mime = file_result
                    self._send_bytes(HTTPStatus.OK, content, mime)
                else:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "File tidak ditemukan"})
            else:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "URL preview tidak valid"})
            return

        if route == "/api/preview_sessions":
            self._send_json(HTTPStatus.OK, {"sessions": get_preview_sessions()})
            return

        if route == "/api/screenshot":
            qs = urllib.parse.parse_qs(parsed.query)
            raw_path = (qs.get("path") or [""])[0]
            if not raw_path:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Parameter path wajib diisi"})
                return
            try:
                resolved = Path(raw_path).resolve()
                runs_root = RUNS_DIR.resolve()
                if not resolved.is_relative_to(runs_root) or not resolved.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Screenshot tidak ditemukan"})
                    return
                self._send_bytes(HTTPStatus.OK, resolved.read_bytes(), "image/png")
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Endpoint tidak ditemukan: {route}"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        route = parsed.path

        try:
            body = self._read_json_body()
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if route == "/api/assess":
            self._handle_assess(body)
            return

        if route == "/api/override":
            self._handle_override(body)
            return

        if route == "/api/sync_sheets":
            self._handle_sync_sheets(body)
            return

        if route == "/api/upload_preview":
            self._handle_upload_preview(body)
            return

        if route == "/api/delete_preview":
            sess_id = str(body.get("session_id", "")).strip()
            ok = delete_preview_session(sess_id)
            self._send_json(HTTPStatus.OK, {"ok": ok})
            return

        if route == "/api/delete_run":
            self._handle_delete_run(body)
            return

        if route == "/api/clear_runs":
            self._handle_clear_runs(body)
            return

        if route == "/api/rubric":
            self._handle_save_rubric(body)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Endpoint tidak ditemukan: {route}"})

    def _handle_assess(self, body: dict[str, Any]) -> None:
        student_name = str(body.get("student_name", "")).strip() or "Peserta UKK"
        student_id = str(body.get("student_id", "")).strip()
        preview_url = str(body.get("preview_url", "")).strip()
        api_key = str(body.get("api_key", "")).strip() or None
        force_heuristic = bool(body.get("force_heuristic", False))

        # Auto-resolve local preview URL from session id (uploaded ZIP)
        if not preview_url and body.get("preview_session_id"):
            sess_id = str(body["preview_session_id"]).strip()
            sessions = {s["session_id"]: s for s in get_preview_sessions()}
            if sess_id in sessions:
                entry = sessions[sess_id].get("entry_file", "index.html")
                preview_url = f"http://127.0.0.1:{_SERVER_PORT}/preview/{sess_id}/{entry}"

        rubric_obj = None
        if body.get("rubric"):
            try:
                rubric_obj = parse_rubric_dict(body["rubric"])
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Rubrik tidak valid: {exc}"})
                return

        temp_file: Path | None = None
        try:
            if body.get("project_base64"):
                raw_b64 = str(body["project_base64"])
                if "," in raw_b64:
                    raw_b64 = raw_b64.split(",", 1)[1]
                data = base64.b64decode(raw_b64)
                suffix = Path(str(body.get("project_filename") or "project.c3p")).suffix or ".c3p"
                fd, tmp_name = tempfile.mkstemp(suffix=suffix)
                os.close(fd)
                temp_file = Path(tmp_name)
                temp_file.write_bytes(data)
                project_path = temp_file
            elif body.get("sample_file"):
                sample_name = Path(str(body["sample_file"])).name
                project_path = SAMPLES_DIR / sample_name
            else:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "Harap unggah file .c3p atau pilih file sampel."},
                )
                return

            result = run_assessment(
                student_name=student_name,
                student_id=student_id,
                project_path=project_path,
                preview_url=preview_url,
                rubric=rubric_obj,
                artifacts_dir=RUNS_DIR,
                api_key=api_key,
                force_heuristic=force_heuristic,
            )
            self._send_json(HTTPStatus.OK, result.to_dict())
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        finally:
            if temp_file and temp_file.exists():
                temp_file.unlink(missing_ok=True)

    def _handle_override(self, body: dict[str, Any]) -> None:
        assessment_id = str(body.get("assessment_id", "")).strip()
        overrides = body.get("overrides") or {}
        if not assessment_id:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "assessment_id wajib diisi"})
            return

        target_file = None
        for f in RUNS_DIR.rglob(f"assessment_{assessment_id}.json"):
            target_file = f
            break

        if not target_file or not target_file.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Laporan penilaian tidak ditemukan"})
            return

        data = json.loads(target_file.read_text(encoding="utf-8"))
        if "student_name" in body:
            name_val = str(body.get("student_name", "")).strip()
            if name_val:
                data["student_name"] = name_val
        if "student_id" in body:
            data["student_id"] = str(body.get("student_id", "")).strip()
        if "summary" in body:
            data["summary"] = str(body.get("summary", "")).strip()
        if "theory_score" in body:
            raw_theory = body.get("theory_score")
            if raw_theory is None or raw_theory == "":
                data["theory_score"] = None
            else:
                data["theory_score"] = round(max(0.0, min(100.0, float(raw_theory))), 2)

        effective_scores: list[float] = []
        for cs in data.get("criterion_scores", []):
            cid = cs.get("criterion_id")
            if cid in overrides:
                ov = overrides[cid]
                score_val = ov.get("score")
                min_s = float(cs.get("min_score", 0.0))
                max_s = float(cs.get("max_score", 100.0))
                if score_val is not None and score_val != "":
                    clamped = max(min_s, min(max_s, float(score_val)))
                    cs["teacher_override_score"] = round(clamped, 2)
                else:
                    cs["teacher_override_score"] = None
                if "note" in ov:
                    cs["teacher_note"] = str(ov.get("note", ""))
                if "rationale" in ov:
                    cs["rationale"] = str(ov.get("rationale", ""))
            effective = (
                cs["teacher_override_score"]
                if cs.get("teacher_override_score") is not None
                else cs["score"]
            )
            effective_scores.append(float(effective))

        aggregation = str(data.get("aggregation", "average"))
        practice_avg = (
            round(sum(effective_scores) / len(effective_scores), 2)
            if effective_scores
            else 0.0
        )
        effective_total = practice_avg if aggregation == "average" else round(sum(effective_scores), 2)
        data["practice_average"] = practice_avg
        data["effective_total_score"] = effective_total
        t_val = data.get("theory_score")
        data["overall_average"] = (
            round((practice_avg + float(t_val)) / 2.0, 2)
            if t_val is not None and t_val != ""
            else practice_avg
        )

        max_score = float(data.get("max_score", 100) or 100)
        data["percentage"] = round((effective_total / max_score) * 100.0, 2)
        data["passed"] = data["percentage"] >= float(data.get("passing_score", 75))

        target_file.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        self._send_json(HTTPStatus.OK, data)

    def _handle_sync_sheets(self, body: dict[str, Any]) -> None:
        webhook_url = str(body.get("webhook_url", "")).strip()
        sheet_name = str(body.get("sheet_name", "Rekap UKK")).strip() or "Rekap UKK"
        include_formulas = bool(body.get("include_formulas", True))
        runs = _load_all_runs()
        if not runs:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Belum ada data penilaian untuk dikirim."})
            return
        try:
            resp = sync_to_google_sheets_webhook(
                webhook_url=webhook_url,
                results=runs,
                sheet_name=sheet_name,
                include_formulas=include_formulas,
            )
            self._send_json(HTTPStatus.OK, resp)
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Gagal sinkron ke Google Sheets: {exc}"})

    def _handle_upload_preview(self, body: dict[str, Any]) -> None:
        """Handle /api/upload_preview — receive base64 ZIP, extract, return preview URL."""
        student_id = str(body.get("student_id", "")).strip()
        raw_b64 = str(body.get("zip_base64", "")).strip()
        if not raw_b64:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "zip_base64 wajib diisi."})
            return
        # Strip data-URI prefix if present (e.g. "data:application/zip;base64,...")
        if "," in raw_b64:
            raw_b64 = raw_b64.split(",", 1)[1]
        try:
            zip_bytes = base64.b64decode(raw_b64)
            session_id = generate_session_id(zip_bytes, student_id)
            meta = extract_html5_zip(zip_bytes, session_id)
            self._send_json(HTTPStatus.OK, {
                "ok": True,
                "session_id": session_id,
                "preview_url": meta["preview_url_path"],
                "entry_file": meta["entry_file"],
                "file_count": meta["file_count"],
                "size_mb": meta["size_mb"],
                "local_url": f"http://127.0.0.1:{_SERVER_PORT}{meta['preview_url_path']}",
            })
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    def _handle_delete_run(self, body: dict[str, Any]) -> None:
        assessment_id = str(body.get("assessment_id", "")).strip()
        if not assessment_id:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "assessment_id wajib diisi"})
            return
        deleted = False
        for f in list(RUNS_DIR.rglob(f"assessment_{assessment_id}.json")):
            f.unlink(missing_ok=True)
            deleted = True
            parent = f.parent
            if parent != RUNS_DIR and parent.is_dir() and not any(parent.iterdir()):
                parent.rmdir()
        self._send_json(HTTPStatus.OK, {"ok": deleted})

    def _handle_clear_runs(self, body: dict[str, Any]) -> None:
        include_previews = bool(body.get("include_previews", True))
        RUNS_DIR.mkdir(parents=True, exist_ok=True)
        for item in RUNS_DIR.iterdir():
            if item.is_dir():
                shutil.rmtree(item, ignore_errors=True)
            else:
                item.unlink(missing_ok=True)
        if include_previews:
            from .html5_preview import PREVIEWS_DIR
            if PREVIEWS_DIR.is_dir():
                for item in PREVIEWS_DIR.iterdir():
                    if item.is_dir():
                        shutil.rmtree(item, ignore_errors=True)
                    else:
                        item.unlink(missing_ok=True)
        self._send_json(HTTPStatus.OK, {"ok": True})

    def _handle_save_rubric(self, body: dict[str, Any]) -> None:
        try:
            rubric_obj = parse_rubric_dict(body)
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Rubrik tidak valid: {exc}"})
            return
        DEFAULT_RUBRIC_PATH.write_text(
            json.dumps(rubric_obj.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        self._send_json(HTTPStatus.OK, {"ok": True, "rubric": rubric_obj.to_dict()})

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise ValueError(f"Body JSON tidak valid: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ValueError("Body JSON harus berupa object.")
        return parsed

    def _send_json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, raw, "application/json; charset=utf-8")

    def _send_bytes(
        self,
        status: HTTPStatus,
        content: bytes,
        content_type: str,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(int(status))
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(content)


def _load_all_runs() -> list[dict[str, Any]]:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    runs: list[dict[str, Any]] = []
    for path in sorted(
        RUNS_DIR.rglob("assessment_*.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    ):
        try:
            runs.append(json.loads(path.read_text(encoding="utf-8")))
        except Exception:
            continue
    return runs


def serve_dashboard(host: str = "127.0.0.1", port: int = 8787) -> None:
    """Start the local Teacher Assessment Dashboard HTTP server."""
    global _SERVER_PORT
    _SERVER_PORT = port
    server = ThreadingHTTPServer((host, port), AssessmentRequestHandler)
    print(f"UKK AI Assessment Dashboard berjalan di http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer dihentikan.")
    finally:
        server.server_close()
