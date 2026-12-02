"""End-to-end assessment pipeline orchestrator and Google Sheets exporters."""

from __future__ import annotations

import csv
import json
import urllib.request
from pathlib import Path
from typing import Any

from .ai_grader import grade_submission
from .c3p_analyzer import analyze_construct3_project
from .models import AssessmentResult, Rubric
from .preview_inspector import inspect_playable_preview
from .rubric import load_rubric


def run_assessment(
    student_name: str,
    student_id: str,
    project_path: str | Path,
    preview_url: str = "",
    rubric: Rubric | None = None,
    rubric_path: str | Path | None = None,
    artifacts_dir: str | Path = "data/runs",
    api_key: str | None = None,
    model_name: str | None = None,
    force_heuristic: bool = False,
    timeout_ms: int = 15000,
    auto_penalize_duplicates: bool = True,
) -> AssessmentResult:
    """Execute static analysis, preview inspection, and AI rubric grading."""
    resolved_rubric = rubric or load_rubric(rubric_path)
    static_report = analyze_construct3_project(project_path)

    run_folder = Path(artifacts_dir) / f"{_safe_slug(student_id or student_name)}"
    screenshot_dir = run_folder / "screenshots"
    preview_report = inspect_playable_preview(
        url=preview_url,
        screenshot_dir=screenshot_dir,
        timeout_ms=timeout_ms,
    )

    result = grade_submission(
        student_name=student_name,
        student_id=student_id,
        rubric=resolved_rubric,
        static_report=static_report,
        preview_report=preview_report,
        api_key=api_key,
        model_name=model_name,
        force_heuristic=force_heuristic,
    )

    _apply_duplicate_check_on_submit(
        result=result,
        artifacts_dir=Path(artifacts_dir),
        auto_penalize=auto_penalize_duplicates,
    )

    run_folder.mkdir(parents=True, exist_ok=True)
    report_path = run_folder / f"assessment_{result.assessment_id}.json"
    report_path.write_text(
        json.dumps(result.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return result


def build_sheets_matrix(
    results: list[dict[str, Any]],
    include_formulas: bool = False,
) -> list[list[Any]]:
    """Build a 2D Google Sheets matrix (criteria as rows, students as columns)."""
    ordered_runs = list(reversed(results))  # chronological left-to-right

    criteria_meta: list[tuple[str, str]] = []
    seen_cids: set[str] = set()
    for res in ordered_runs:
        for cs in res.get("criterion_scores", []):
            cid = str(cs.get("criterion_id", ""))
            cname = str(cs.get("criterion_name", cid))
            if cid and cid not in seen_cids:
                seen_cids.add(cid)
                criteria_meta.append((cid, cname))

    headers: list[Any] = ["No", "Keterangan"]
    for res in ordered_runs:
        headers.append(res.get("student_name") or res.get("student_id") or "Peserta")

    matrix: list[list[Any]] = [headers]

    for idx, (cid, cname) in enumerate(criteria_meta, start=1):
        row: list[Any] = [idx, cname]
        for res in ordered_runs:
            val: Any = ""
            for cs in res.get("criterion_scores", []):
                if cs.get("criterion_id") == cid:
                    eff = cs.get("teacher_override_score")
                    raw = eff if eff is not None else cs.get("score", "")
                    val = _format_score(raw)
                    break
            row.append(val)
        matrix.append(row)

    next_no = len(criteria_meta) + 1
    theory_row: list[Any] = [next_no, "Teori"]
    practice_row: list[Any] = [next_no + 1, "Rata - rata praktik"]
    overall_row: list[Any] = ["", "Rata-rata"]

    first_crit_row = 2
    last_crit_row = 1 + len(criteria_meta)
    theory_excel_row = last_crit_row + 1
    practice_excel_row = last_crit_row + 2

    for col_offset, res in enumerate(ordered_runs):
        col_letter = _col_idx_to_letter(3 + col_offset)
        t_score = res.get("theory_score")
        theory_row.append(_format_score(t_score) if t_score is not None else "")

        scores = []
        for cs in res.get("criterion_scores", []):
            eff = cs.get("teacher_override_score")
            scores.append(float(eff if eff is not None else cs.get("score", 0)))
        p_avg = round(sum(scores) / len(scores), 2) if scores else 0.0

        if include_formulas and criteria_meta:
            practice_row.append(f"=AVERAGE({col_letter}{first_crit_row}:{col_letter}{last_crit_row})")
            overall_row.append(
                f"=IF(ISBLANK({col_letter}{theory_excel_row}),{col_letter}{practice_excel_row},"
                f"AVERAGE({col_letter}{theory_excel_row},{col_letter}{practice_excel_row}))"
            )
        else:
            practice_row.append(_format_score(p_avg))
            if t_score is not None and t_score != "":
                o_avg = round((p_avg + float(t_score)) / 2.0, 2)
            else:
                o_avg = p_avg
            overall_row.append(_format_score(o_avg))

    matrix.append(theory_row)
    matrix.append(practice_row)
    matrix.append(overall_row)

    notes_row: list[Any] = ["", "Catatan"]
    for res in ordered_runs:
        notes_row.append(_compile_student_sheet_note(res))
    matrix.append(notes_row)
    return matrix


def export_sheets_matrix_csv(
    results: list[dict[str, Any]],
    csv_path: str | Path,
    include_formulas: bool = False,
) -> Path:
    """Export assessment results as a Google Sheets-compatible matrix CSV."""
    target = Path(csv_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    matrix = build_sheets_matrix(results, include_formulas=include_formulas)
    with target.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerows(matrix)
    return target


def export_sheets_matrix_tsv(
    results: list[dict[str, Any]],
    include_formulas: bool = True,
) -> str:
    """Export assessment results as TSV for direct paste into Google Sheets."""
    matrix = build_sheets_matrix(results, include_formulas=include_formulas)
    lines = [
        "\t".join(str(cell).replace("\t", " ").replace("\r", " ").replace("\n", " ") for cell in row)
        for row in matrix
    ]
    return "\n".join(lines)


def sync_to_google_sheets_webhook(
    webhook_url: str,
    results: list[dict[str, Any]],
    sheet_name: str = "Rekap UKK",
    include_formulas: bool = True,
) -> dict[str, Any]:
    """Send the formatted matrix to a Google Apps Script Web App URL."""
    clean_url = (webhook_url or "").strip()
    if not clean_url:
        raise ValueError("URL Google Apps Script Web App wajib diisi.")

    matrix = build_sheets_matrix(results, include_formulas=include_formulas)
    payload = json.dumps(
        {"sheet_name": sheet_name or "Rekap UKK", "matrix": matrix},
        ensure_ascii=False,
    ).encode("utf-8")

    req = urllib.request.Request(
        clean_url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    try:
        return json.loads(raw)
    except Exception:
        return {"ok": True, "raw_response": raw}


def export_results_csv(results: list[dict[str, Any]], csv_path: str | Path) -> Path:
    """Export a list of assessment result dicts into a flat teacher-ready CSV."""
    target = Path(csv_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    criteria_ids: list[str] = []
    for res in results:
        for cs in res.get("criterion_scores", []):
            cid = cs.get("criterion_id")
            if cid and cid not in criteria_ids:
                criteria_ids.append(cid)

    fieldnames = [
        "assessment_id",
        "student_id",
        "student_name",
        "project_name",
        "grader_mode",
        "total_score",
        "effective_total_score",
        "theory_score",
        "practice_average",
        "overall_average",
        "max_score",
        "percentage",
        "passed",
        "fingerprint_sha256",
        *criteria_ids,
    ]

    with target.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for res in results:
            row: dict[str, Any] = {
                "assessment_id": res.get("assessment_id", ""),
                "student_id": res.get("student_id", ""),
                "student_name": res.get("student_name", ""),
                "project_name": (res.get("static_report") or {}).get("project_name", ""),
                "grader_mode": res.get("grader_mode", ""),
                "total_score": res.get("total_score", 0),
                "effective_total_score": res.get("effective_total_score", res.get("total_score", 0)),
                "theory_score": res.get("theory_score", ""),
                "practice_average": res.get("practice_average", res.get("effective_total_score", 0)),
                "overall_average": res.get("overall_average", res.get("effective_total_score", 0)),
                "max_score": res.get("max_score", 0),
                "percentage": res.get("percentage", 0),
                "passed": res.get("passed", False),
                "fingerprint_sha256": (res.get("static_report") or {}).get("fingerprint_sha256", ""),
            }
            for cs in res.get("criterion_scores", []):
                cid = cs.get("criterion_id")
                if cid in criteria_ids:
                    override = cs.get("teacher_override_score")
                    row[cid] = override if override is not None else cs.get("score", 0)
            writer.writerow(row)
    return target


def _apply_duplicate_check_on_submit(
    result: AssessmentResult,
    artifacts_dir: Path,
    auto_penalize: bool = True,
    penalty_points: float = 15.0,
) -> None:
    """Automatically compare a newly submitted assessment against existing runs."""
    if not artifacts_dir.is_dir():
        return
    existing_runs: list[dict[str, Any]] = []
    for p in artifacts_dir.rglob("assessment_*.json"):
        try:
            existing_runs.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception:
            continue
    if not existing_runs:
        return

    current_dict = result.to_dict()
    matches = detect_duplicates([current_dict, *existing_runs])
    cross_matches = [
        m for m in matches
        if not m["same_student"]
        and (m["assessment_a"] == result.assessment_id or m["assessment_b"] == result.assessment_id)
    ]
    if not cross_matches:
        return

    seen_others: set[str] = set()
    for m in cross_matches:
        if m["assessment_a"] == result.assessment_id:
            other_name, other_proj = m["student_b"], m["project_b"]
        else:
            other_name, other_proj = m["student_a"], m["project_a"]
        key = f"{other_name}|{other_proj}"
        if key in seen_others:
            continue
        seen_others.add(key)
        flag = (
            f"DUPLIKAT TERDETEKSI ({m['similarity_pct']}%): Karya identik/mirip dengan milik "
            f"{other_name} (Project: {other_proj})."
        )
        if auto_penalize:
            flag += f" Pengurangan nilai otomatis (-{int(penalty_points)} poin/kriteria)."
        result.integrity_flags.append(flag)

    if auto_penalize:
        for cs in result.criterion_scores:
            base = cs.teacher_override_score if cs.teacher_override_score is not None else cs.score
            cs.teacher_override_score = round(max(float(cs.min_score), float(base) - penalty_points), 2)
            note = f"Penalti duplikat otomatis (-{int(penalty_points)})."
            cs.teacher_note = f"{cs.teacher_note} {note}".strip()

        effs = [cs.effective_score for cs in result.criterion_scores]
        if result.aggregation == "average" and effs:
            eff_total = round(sum(effs) / len(effs), 2)
        else:
            eff_total = round(sum(effs), 2)
        result.total_score = eff_total
        result.percentage = round((eff_total / result.max_score) * 100.0, 2) if result.max_score > 0 else 0.0
        result.passed = result.percentage >= result.passing_score


def detect_duplicates(
    runs: list[dict[str, Any]],
    similarity_threshold: float = 0.80,
) -> list[dict[str, Any]]:
    """Detect exact fingerprint duplicates and high structural similarity across runs."""
    findings: list[dict[str, Any]] = []
    for i in range(len(runs)):
        r1 = runs[i]
        st1 = r1.get("static_report") or {}
        fp1 = str(st1.get("fingerprint_sha256") or "")
        objs1 = {str(o.get("name", "")) for o in (st1.get("object_types") or []) if o.get("name")}
        vars1 = {str(v.get("name", "")) for v in (st1.get("variable_details") or []) if v.get("name")}
        aud1 = {str(a) for a in (st1.get("audio_assets") or [])}

        for j in range(i + 1, len(runs)):
            r2 = runs[j]
            st2 = r2.get("static_report") or {}
            fp2 = str(st2.get("fingerprint_sha256") or "")
            objs2 = {str(o.get("name", "")) for o in (st2.get("object_types") or []) if o.get("name")}
            vars2 = {str(v.get("name", "")) for v in (st2.get("variable_details") or []) if v.get("name")}
            aud2 = {str(a) for a in (st2.get("audio_assets") or [])}

            exact_fp = bool(fp1 and fp1 == fp2)
            obj_sim = len(objs1 & objs2) / len(objs1 | objs2) if (objs1 or objs2) else 0.0
            var_sim = len(vars1 & vars2) / len(vars1 | vars2) if (vars1 or vars2) else 0.0
            aud_sim = len(aud1 & aud2) / len(aud1 | aud2) if (aud1 or aud2) else 0.0

            if exact_fp or (obj_sim >= similarity_threshold and min(len(objs1), len(objs2)) >= 3):
                n1 = str(r1.get("student_name") or "").strip()
                n2 = str(r2.get("student_name") or "").strip()
                findings.append(
                    {
                        "type": "exact_fingerprint" if exact_fp else "structural_clone",
                        "same_student": n1.lower() == n2.lower(),
                        "similarity_pct": round(100.0 if exact_fp else obj_sim * 100.0, 1),
                        "variable_similarity_pct": round(var_sim * 100.0, 1),
                        "audio_similarity_pct": round(aud_sim * 100.0, 1),
                        "student_a": n1,
                        "assessment_a": r1.get("assessment_id"),
                        "project_a": st1.get("project_name", "-"),
                        "student_b": n2,
                        "assessment_b": r2.get("assessment_id"),
                        "project_b": st2.get("project_name", "-"),
                    }
                )
    return findings


def _compile_student_sheet_note(res: dict[str, Any]) -> str:
    """Compile integrity flags, teacher notes, and key deduction reasons for Sheets."""
    parts: list[str] = []
    flags = [str(f).strip() for f in (res.get("integrity_flags") or []) if str(f).strip()]
    if flags:
        parts.append("PERINGATAN: " + "; ".join(flags))

    teacher_notes: list[str] = []
    low_reasons: list[str] = []
    for idx, cs in enumerate(res.get("criterion_scores") or [], start=1):
        t_note = str(cs.get("teacher_note") or "").strip()
        if t_note:
            teacher_notes.append(f"P{idx}: {t_note}")
        else:
            eff = cs.get("teacher_override_score")
            score_val = float(eff if eff is not None else cs.get("score", 0))
            rationale = str(cs.get("rationale") or "").strip()
            if score_val < 85 and "Alasan nilai:" in rationale:
                reason = rationale.split("Alasan nilai:", 1)[1].strip()
                low_reasons.append(f"P{idx}: {reason}")

    if teacher_notes:
        parts.append("Catatan Asesor: " + " | ".join(teacher_notes))
    if low_reasons:
        parts.append("Kekurangan: " + " | ".join(low_reasons[:4]))

    if not parts:
        summary = str(res.get("summary") or "").strip()
        if summary:
            parts.append(summary)
    return " || ".join(parts)


def _format_score(val: Any) -> Any:
    if val is None or val == "":
        return ""
    num = float(val)
    return int(num) if num.is_integer() else round(num, 2)


def _col_idx_to_letter(idx: int) -> str:
    result = ""
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        result = chr(65 + rem) + result
    return result


def _safe_slug(value: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in value.strip())
    return cleaned or "peserta"
