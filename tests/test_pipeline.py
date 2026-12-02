"""End-to-end tests for UKK AI Assessment System."""

from __future__ import annotations

import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ukk_assessor.c3p_analyzer import analyze_construct3_project
from ukk_assessor.cli import main as cli_main
from ukk_assessor.pipeline import (
    build_sheets_matrix,
    export_results_csv,
    export_sheets_matrix_csv,
    export_sheets_matrix_tsv,
    run_assessment,
)
from ukk_assessor.rubric import load_rubric
from ukk_assessor.sample_builder import create_sample_c3p
from ukk_assessor.server import AssessmentRequestHandler


class _FakeHTTPResponse:
    def __init__(self, html: str, status: int = 200) -> None:
        self._buf = html.encode("utf-8")
        self.status = status

    def read(self, n: int = -1) -> bytes:
        return self._buf if n < 0 else self._buf[:n]

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *args) -> None:
        return None


def _call_handler(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    """Invoke AssessmentRequestHandler without opening a TCP socket."""
    raw_body = json.dumps(body).encode("utf-8") if body is not None else b""
    headers = (
        f"{method} {path} HTTP/1.1\r\n"
        f"Host: localhost\r\n"
        f"Content-Type: application/json\r\n"
        f"Content-Length: {len(raw_body)}\r\n"
        f"\r\n"
    ).encode("ascii") + raw_body

    wfile = io.BytesIO()
    handler = AssessmentRequestHandler.__new__(AssessmentRequestHandler)
    handler.rfile = io.BytesIO(headers)
    handler.wfile = wfile
    handler.client_address = ("127.0.0.1", 0)
    handler.server = None
    handler.close_connection = True
    handler.requestline = ""
    handler.request_version = "HTTP/1.1"
    handler.handle_one_request()

    raw_resp = wfile.getvalue()
    head, _, payload = raw_resp.partition(b"\r\n\r\n")
    status_line = head.splitlines()[0].decode("ascii")
    status_code = int(status_line.split()[1])
    return status_code, json.loads(payload.decode("utf-8"))


class AssessmentSystemTests(unittest.TestCase):
    def test_static_analyzer_on_sample_c3p(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            c3p = create_sample_c3p(Path(tmp) / "sample.c3p")
            report = analyze_construct3_project(c3p)

            self.assertEqual(report.project_name, "Petualangan Nusantara UKK")
            self.assertEqual(report.layout_count, 3)
            self.assertEqual(report.event_sheet_count, 2)
            self.assertEqual(report.object_type_count, 10)
            self.assertEqual(report.group_count, 3)
            self.assertEqual(report.function_count, 1)
            self.assertEqual(report.variable_count, 4)
            self.assertEqual(report.variable_types_used, ["boolean", "number", "string"])
            self.assertEqual(report.comment_count, 2)
            self.assertEqual(report.event_block_count, 7)
            self.assertEqual(report.custom_script_count, 1)
            self.assertEqual(report.audio_asset_count, 1)
            self.assertTrue(report.has_audio_plugin)
            self.assertEqual(report.audio_action_count, 2)
            self.assertTrue(report.has_keyboard_plugin)
            self.assertTrue(report.has_mouse_or_touch_plugin)
            self.assertEqual(report.input_event_count, 3)
            self.assertTrue(report.has_array_plugin)
            self.assertEqual(report.array_objects, ["ItemArray"])
            self.assertGreaterEqual(report.array_event_count, 2)
            self.assertGreaterEqual(report.random_expression_count, 3)
            self.assertTrue(report.hud_layer_present)
            self.assertIn("Platform", report.behaviors_used)
            self.assertEqual(len(report.default_named_objects), 0)
            self.assertEqual(len(report.fingerprint_sha256), 64)

    def test_rubric_loads_and_sums_to_100(self) -> None:
        rubric = load_rubric()
        self.assertEqual(rubric.rubric_id, "ukk-construct3-10poin")
        self.assertEqual(rubric.total_max_score, 100.0)
        self.assertEqual(len(rubric.criteria), 10)

    def test_end_to_end_pipeline_with_mocked_preview_probe(self) -> None:
        fake_html = (
            "<!doctype html><html><head><title>Petualangan Nusantara</title></head>"
            "<body><canvas id='c3canvas' width='1280' height='720'></canvas>"
            "<script src='scripts/c3runtime.js'></script></body></html>"
        )
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            c3p = create_sample_c3p(tmp_dir / "peserta.c3p")
            with mock.patch(
                "ukk_assessor.preview_inspector.urllib.request.urlopen",
                return_value=_FakeHTTPResponse(fake_html),
            ):
                result = run_assessment(
                    student_name="Siti Aminah",
                    student_id="UKK-2026-01",
                    project_path=c3p,
                    preview_url="https://example.local/game/",
                    artifacts_dir=tmp_dir / "runs",
                    force_heuristic=True,
                )

            self.assertEqual(result.grader_mode, "heuristic_fallback")
            self.assertIsNotNone(result.preview_report)
            self.assertTrue(result.preview_report.accessible)
            self.assertTrue(result.preview_report.canvas_detected)
            self.assertGreater(result.total_score, 80.0)
            self.assertLess(result.total_score, 95.0)
            self.assertTrue(result.passed)

            for cs in result.criterion_scores:
                self.assertGreaterEqual(cs.score, 10.0)
                self.assertLess(cs.score, 100.0)
                self.assertIn("Alasan nilai:", cs.rationale)
                self.assertEqual(cs.min_score, 10.0)
                self.assertEqual(cs.max_score, 100.0)

            csv_file = export_results_csv([result.to_dict()], tmp_dir / "rekap.csv")
            self.assertTrue(csv_file.is_file())
            csv_text = csv_file.read_text(encoding="utf-8-sig")
            self.assertIn("Siti Aminah", csv_text)
            self.assertIn("P9_DATA_ARRAY", csv_text)
            self.assertIn("P10_PERINTAH_RANDOM", csv_text)

            matrix = build_sheets_matrix([result.to_dict()], include_formulas=False)
            self.assertEqual(matrix[0], ["No", "Keterangan", "Siti Aminah"])
            self.assertEqual(matrix[1][0], 1)
            self.assertEqual(matrix[11], [11, "Teori", ""])
            self.assertEqual(matrix[12][0:2], [12, "Rata - rata praktik"])
            self.assertEqual(matrix[13][0:2], ["", "Rata-rata"])
            self.assertEqual(matrix[14][0:2], ["", "Catatan"])
            self.assertTrue(bool(matrix[14][2]))

            sheets_csv = export_sheets_matrix_csv([result.to_dict()], tmp_dir / "sheets.csv")
            self.assertTrue(sheets_csv.is_file())
            tsv_text = export_sheets_matrix_tsv([result.to_dict()], include_formulas=True)
            self.assertIn("=AVERAGE(C2:C11)", tsv_text)

    def test_dashboard_http_api_assess_and_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            with mock.patch("ukk_assessor.server.RUNS_DIR", tmp_dir / "runs"):
                status, rubric_json = _call_handler("GET", "/api/rubric")
                self.assertEqual(status, 200)
                self.assertEqual(rubric_json["rubric_id"], "ukk-construct3-10poin")
                self.assertEqual(rubric_json["aggregation"], "average")

                c3p = create_sample_c3p(tmp_dir / "upload.c3p")
                b64 = base64.b64encode(c3p.read_bytes()).decode("ascii")
                status, assessed = _call_handler(
                    "POST",
                    "/api/assess",
                    {
                        "student_name": "Andi Wijaya",
                        "student_id": "UKK-999",
                        "project_filename": "upload.c3p",
                        "project_base64": b64,
                        "force_heuristic": True,
                    },
                )
                self.assertEqual(status, 200)
                aid = assessed["assessment_id"]
                self.assertEqual(assessed["student_name"], "Andi Wijaya")

                status, updated = _call_handler(
                    "POST",
                    "/api/override",
                    {
                        "assessment_id": aid,
                        "theory_score": 88,
                        "overrides": {
                            "P5_LAYOUT_DAN_KOMPONEN_RAPI": {
                                "score": 95,
                                "note": "Nilai sangat baik setelah verifikasi manual.",
                            }
                        },
                    },
                )
                self.assertEqual(status, 200)
                p5 = next(
                    c for c in updated["criterion_scores"] if c["criterion_id"] == "P5_LAYOUT_DAN_KOMPONEN_RAPI"
                )
                self.assertEqual(p5["teacher_override_score"], 95.0)
                self.assertEqual(p5["teacher_note"], "Nilai sangat baik setelah verifikasi manual.")
                self.assertEqual(updated["theory_score"], 88.0)
                self.assertGreater(updated["overall_average"], 75.0)

                status, script_payload = _call_handler("GET", "/api/apps_script")
                self.assertEqual(status, 200)
                self.assertIn("function doPost", script_payload["code"])

    def test_cli_assess_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            c3p = create_sample_c3p(tmp_dir / "cli_sample.c3p")
            out_json = tmp_dir / "out.json"
            exit_code = cli_main(
                [
                    "assess",
                    "--student-name",
                    "Rina Putri",
                    "--student-id",
                    "UKK-005",
                    "--project",
                    str(c3p),
                    "--artifacts-dir",
                    str(tmp_dir / "runs"),
                    "--heuristic",
                    "--json-out",
                    str(out_json),
                ]
            )
            self.assertEqual(exit_code, 0)
            self.assertTrue(out_json.is_file())
            data = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(data["student_name"], "Rina Putri")
            self.assertEqual(data["max_score"], 100.0)

    def test_automatic_duplicate_detection_on_submit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            c3p = create_sample_c3p(tmp_dir / "shared.c3p")
            runs_dir = tmp_dir / "runs"

            first = run_assessment(
                student_name="Siswa Pertama",
                student_id="UKK-101",
                project_path=c3p,
                artifacts_dir=runs_dir,
                force_heuristic=True,
            )
            self.assertEqual(first.integrity_flags, [])

            second = run_assessment(
                student_name="Siswa Kedua",
                student_id="UKK-102",
                project_path=c3p,
                artifacts_dir=runs_dir,
                force_heuristic=True,
            )
            self.assertTrue(any("DUPLIKAT TERDETEKSI" in f for f in second.integrity_flags))
            self.assertLess(second.total_score, first.total_score)
            self.assertIsNotNone(second.criterion_scores[0].teacher_override_score)


if __name__ == "__main__":
    unittest.main()
