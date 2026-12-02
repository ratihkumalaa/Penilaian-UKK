"""CLI entry point for UKK AI Assessment System."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from .pipeline import export_results_csv, run_assessment
from .server import serve_dashboard


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ukk-assessor",
        description="UKK AI Assessment System untuk proyek Construct 3.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    assess = sub.add_parser("assess", help="Nilai satu karya peserta UKK.")
    assess.add_argument("--student-name", required=True, help="Nama lengkap peserta.")
    assess.add_argument("--student-id", default="", help="NIS/NIM/ID peserta.")
    assess.add_argument("--project", required=True, help="Path file .c3p atau folder project.")
    assess.add_argument("--url", default="", help="URL game yang bisa dimainkan (preview).")
    assess.add_argument("--rubric", default=None, help="Path file JSON rubrik kustom.")
    assess.add_argument("--artifacts-dir", default="data/runs", help="Folder output laporan.")
    assess.add_argument("--heuristic", action="store_true", help="Paksa mode heuristic tanpa LLM.")
    assess.add_argument("--json-out", default=None, help="Simpan ringkasan hasil ke file JSON.")

    batch = sub.add_parser("batch", help="Nilai banyak peserta dari file CSV.")
    batch.add_argument(
        "--manifest",
        required=True,
        help="CSV dengan kolom: student_id,student_name,project_path,preview_url",
    )
    batch.add_argument("--rubric", default=None, help="Path file JSON rubrik kustom.")
    batch.add_argument("--artifacts-dir", default="data/runs", help="Folder output laporan.")
    batch.add_argument("--csv-out", default="data/runs/rekap_nilai.csv", help="File CSV rekap.")
    batch.add_argument("--heuristic", action="store_true", help="Paksa mode heuristic tanpa LLM.")

    serve = sub.add_parser("serve", help="Jalankan dashboard web guru/asesor.")
    serve.add_argument("--host", default="127.0.0.1", help="Host bind server.")
    serve.add_argument("--port", type=int, default=8787, help="Port server.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "assess":
        result = run_assessment(
            student_name=args.student_name,
            student_id=args.student_id,
            project_path=args.project,
            preview_url=args.url,
            rubric_path=args.rubric,
            artifacts_dir=args.artifacts_dir,
            force_heuristic=args.heuristic,
        )
        payload = result.to_dict()
        if args.json_out:
            Path(args.json_out).write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        _print_summary(payload)
        return 0

    if args.command == "batch":
        manifest = Path(args.manifest)
        if not manifest.is_file():
            print(f"Manifest CSV tidak ditemukan: {manifest}", file=sys.stderr)
            return 1
        results = []
        with manifest.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                res = run_assessment(
                    student_name=row.get("student_name", "Tanpa Nama"),
                    student_id=row.get("student_id", ""),
                    project_path=row["project_path"],
                    preview_url=row.get("preview_url", ""),
                    rubric_path=args.rubric,
                    artifacts_dir=args.artifacts_dir,
                    force_heuristic=args.heuristic,
                )
                d = res.to_dict()
                results.append(d)
                _print_summary(d)

        # Duplicate fingerprint check across batch
        seen_fp: dict[str, str] = {}
        for d in results:
            fp = (d.get("static_report") or {}).get("fingerprint_sha256", "")
            sname = d.get("student_name", "")
            if fp and fp in seen_fp:
                print(
                    f"[PERINGATAN PLAGIARISME] Project '{sname}' memiliki fingerprint identik dengan '{seen_fp[fp]}'!"
                )
            elif fp:
                seen_fp[fp] = sname

        out_csv = export_results_csv(results, args.csv_out)
        print(f"\nRekap CSV tersimpan di: {out_csv}")
        return 0

    if args.command == "serve":
        serve_dashboard(host=args.host, port=args.port)
        return 0

    return 1


def _print_summary(payload: dict) -> None:
    status = "LULUS" if payload.get("passed") else "BELUM LULUS"
    print("=" * 64)
    print(f"Peserta : {payload.get('student_name')} ({payload.get('student_id') or '-'})")
    print(f"Project : {(payload.get('static_report') or {}).get('project_name')}")
    print(f"Mode AI : {payload.get('grader_mode')} ({payload.get('model_name')})")
    print(
        f"Nilai   : {payload.get('total_score')}/{payload.get('max_score')} "
        f"({payload.get('percentage')}%) -> {status}"
    )
    print("-" * 64)
    for cs in payload.get("criterion_scores", []):
        print(f"  - {cs['criterion_name']}: {cs['score']}/{cs['max_score']}")
        print(f"    Alasan: {cs['rationale']}")
    print("=" * 64)


if __name__ == "__main__":
    raise SystemExit(main())
