"""AI Rubric Grader (Gemini Multimodal API + Deterministic Heuristic Fallback)."""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from .models import (
    AssessmentResult,
    CriterionScore,
    PreviewReport,
    Rubric,
    RubricCriterion,
    StaticAnalysisReport,
)


# Maximum automated score on a 10-100 scale to prevent automatic 100s
# when projects reuse template code or assets. Teachers may still override higher.
AUTO_SCORE_CAP = 92.0


def grade_submission(
    student_name: str,
    student_id: str,
    rubric: Rubric,
    static_report: StaticAnalysisReport,
    preview_report: PreviewReport,
    api_key: str | None = None,
    model_name: str | None = None,
    force_heuristic: bool = False,
) -> AssessmentResult:
    """Grade a student's Construct 3 submission against the rubric."""
    resolved_key = (api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "")).strip()
    resolved_model = (model_name or os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")).strip()

    if resolved_key and not force_heuristic:
        try:
            return _grade_with_gemini(
                student_name=student_name,
                student_id=student_id,
                rubric=rubric,
                static_report=static_report,
                preview_report=preview_report,
                api_key=resolved_key,
                model_name=resolved_model,
            )
        except Exception as exc:
            result = _grade_with_heuristic(
                student_name=student_name,
                student_id=student_id,
                rubric=rubric,
                static_report=static_report,
                preview_report=preview_report,
            )
            result.weaknesses.append(
                f"Catatan sistem: Gemini API gagal dihubungi ({exc}); menggunakan mode heuristic."
            )
            return result

    return _grade_with_heuristic(
        student_name=student_name,
        student_id=student_id,
        rubric=rubric,
        static_report=static_report,
        preview_report=preview_report,
    )


def _grade_with_gemini(
    student_name: str,
    student_id: str,
    rubric: Rubric,
    static_report: StaticAnalysisReport,
    preview_report: PreviewReport,
    api_key: str,
    model_name: str,
) -> AssessmentResult:
    prompt_text = _build_grading_prompt(
        student_name=student_name,
        student_id=student_id,
        rubric=rubric,
        static_report=static_report,
        preview_report=preview_report,
    )

    parts: list[dict[str, Any]] = [{"text": prompt_text}]
    for shot in preview_report.screenshots[:4]:
        shot_path = Path(shot.get("path", ""))
        if shot_path.is_file():
            encoded = base64.b64encode(shot_path.read_bytes()).decode("ascii")
            parts.append({"text": f"Screenshot tahap '{shot.get('stage', 'unknown')}':"})
            parts.append({"inlineData": {"mimeType": "image/png", "data": encoded}})

    payload = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": 0.15,
            "responseMimeType": "application/json",
            "responseSchema": {
                "type": "OBJECT",
                "properties": {
                    "summary": {"type": "STRING"},
                    "strengths": {"type": "ARRAY", "items": {"type": "STRING"}},
                    "weaknesses": {"type": "ARRAY", "items": {"type": "STRING"}},
                    "integrity_flags": {"type": "ARRAY", "items": {"type": "STRING"}},
                    "criterion_scores": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "properties": {
                                "criterion_id": {"type": "STRING"},
                                "score": {"type": "NUMBER"},
                                "rationale": {"type": "STRING"},
                                "evidence_citations": {
                                    "type": "ARRAY",
                                    "items": {"type": "STRING"},
                                },
                                "improvement_suggestions": {
                                    "type": "ARRAY",
                                    "items": {"type": "STRING"},
                                },
                            },
                            "required": [
                                "criterion_id",
                                "score",
                                "rationale",
                                "evidence_citations",
                            ],
                        },
                    },
                },
                "required": [
                    "summary",
                    "strengths",
                    "weaknesses",
                    "criterion_scores",
                ],
            },
        },
    }

    endpoint = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model_name}:generateContent?key={api_key}"
    )
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        raw_resp = json.loads(resp.read().decode("utf-8"))

    text_out = (
        raw_resp["candidates"][0]["content"]["parts"][0]["text"]
    )
    parsed = json.loads(text_out)

    returned_by_id = {
        str(item.get("criterion_id")): item
        for item in parsed.get("criterion_scores", [])
    }

    criterion_scores: list[CriterionScore] = []
    for c in rubric.criteria:
        item = returned_by_id.get(c.id, {})
        raw_score = float(item.get("score", c.min_score))
        effective_cap = min(c.max_score, AUTO_SCORE_CAP) if c.max_score >= 50 else c.max_score
        clamped = round(max(c.min_score, min(effective_cap, raw_score)))
        if c.max_score <= 20:
            clamped = round(max(c.min_score, min(effective_cap, raw_score)), 2)
        criterion_scores.append(
            CriterionScore(
                criterion_id=c.id,
                criterion_name=c.name,
                score=float(clamped),
                min_score=c.min_score,
                max_score=c.max_score,
                rationale=str(item.get("rationale", "Tidak ada catatan AI.")),
                evidence_citations=[str(x) for x in item.get("evidence_citations", [])],
                improvement_suggestions=[
                    str(x) for x in item.get("improvement_suggestions", [])
                ],
            )
        )

    return _finalize_result(
        student_name=student_name,
        student_id=student_id,
        grader_mode="gemini_multimodal",
        model_name=model_name,
        rubric=rubric,
        summary=str(parsed.get("summary", "")),
        strengths=[str(x) for x in parsed.get("strengths", [])],
        weaknesses=[str(x) for x in parsed.get("weaknesses", [])],
        integrity_flags=[str(x) for x in parsed.get("integrity_flags", [])],
        criterion_scores=criterion_scores,
        static_report=static_report,
        preview_report=preview_report,
    )


def _build_grading_prompt(
    student_name: str,
    student_id: str,
    rubric: Rubric,
    static_report: StaticAnalysisReport,
    preview_report: PreviewReport,
) -> str:
    # Keep object/layout payloads compact for token efficiency
    static_dict = static_report.to_dict()
    static_dict["object_types"] = static_dict["object_types"][:40]

    return (
        "Anda adalah Asesor Resmi UKK (Uji Kompetensi Keahlian) bidang Pengembangan Game Construct 3.\n"
        "Tugas Anda: menilai karya peserta secara objektif, adil, akurat, dan 100% selaras dengan rubrik.\n"
        "ATURAN KETAT:\n"
        "1. Nilai SETIAP kriteria tepat pada rentang `min_score` sampai maksimal `92` (JANGAN PERNAH memberi nilai 100 secara otomatis, karena karya peserta berpotensi copy-paste kode/aset template; nilai >92 hanya melalui override manual guru).\n"
        "2. Bersikaplah ketat dan realistis: kurangi nilai jika layer belum dipisah (hanya 1 layer), masih ada nama objek default (Sprite/Text), audio hanya BGM tanpa SFX interaksi, variabel hanya 1 tipe, atau event/array/random masih minim.\n"
        "3. Pada field `rationale`, WAJIB sebutkan kategori level rubrik (mis. `[Kategori 75-84]`), bukti nyata, DAN tulis secara eksplisit `Alasan nilai berkurang: ...` yang menjelaskan kekurangan atau mengapa nilainya tidak lebih tinggi.\n"
        "4. Setiap nilai WAJIB disertai `evidence_citations` yang mengutip bukti spesifik "
        "(nama layout, layer, jumlah event/group/variable/tipe data, audio, array, random(), behavior, status preview, console error, atau detail visual screenshot).\n"
        "5. Jangan mengarang fitur yang tidak ada di data Static Analysis atau Preview/Screenshot. "
        "Jika game menggunakan satu jenis input (mis. Mouse/Touch saja pada game kuis) dengan kontrol jelas, tempatkan di kategori 75-84 sesuai rubrik P3.\n"
        "6. Gunakan Bahasa Indonesia yang jelas, konstruktif, dan profesional.\n\n"
        f"PESERTA: {student_name} (ID: {student_id})\n\n"
        f"RUBRIK UKK:\n{json.dumps(rubric.to_dict(), ensure_ascii=False, indent=2)}\n\n"
        f"HASIL STATIC ANALYZER (.c3p):\n{json.dumps(static_dict, ensure_ascii=False, indent=2)}\n\n"
        f"HASIL PREVIEW INSPECTOR (Link Game):\n{json.dumps(preview_report.to_dict(), ensure_ascii=False, indent=2)}\n"
    )


def _grade_with_heuristic(
    student_name: str,
    student_id: str,
    rubric: Rubric,
    static_report: StaticAnalysisReport,
    preview_report: PreviewReport,
) -> AssessmentResult:
    """Deterministic fallback grader when GEMINI_API_KEY is not configured."""
    criterion_scores: list[CriterionScore] = []
    strengths: list[str] = []
    weaknesses: list[str] = []
    integrity_flags: list[str] = []

    if static_report.warnings:
        integrity_flags.extend(static_report.warnings)
    if static_report.default_named_objects_ratio > 0.5 and static_report.object_type_count >= 4:
        integrity_flags.append(
            f"{int(static_report.default_named_objects_ratio * 100)}% objek masih memakai nama default."
        )

    for c in rubric.criteria:
        score, summary_note, citations, suggestions = _score_criterion_heuristic(
            c.id, c.min_score, c.max_score, static_report, preview_report
        )
        band_label, band_desc = _match_rubric_level(score, c.levels)
        rationale = (
            f"[Kategori {band_label}]: {band_desc} — {summary_note}"
            if band_label
            else summary_note
        )
        criterion_scores.append(
            CriterionScore(
                criterion_id=c.id,
                criterion_name=c.name,
                score=score,
                min_score=c.min_score,
                max_score=c.max_score,
                rationale=rationale,
                evidence_citations=citations,
                improvement_suggestions=suggestions,
            )
        )
        ratio = score / c.max_score if c.max_score else 0
        if ratio >= 0.8:
            strengths.append(f"{c.name}: sangat baik ({score}/{c.max_score}).")
        elif ratio < 0.6:
            weaknesses.append(f"{c.name}: perlu perbaikan ({score}/{c.max_score}).")

    summary = (
        f"Penilaian otomatis (Heuristic Fallback) untuk project '{static_report.project_name}' "
        f"milik {student_name}. Terdeteksi {static_report.layout_count} layout, "
        f"{static_report.event_block_count} event block, dan status preview '{preview_report.mode}'."
    )

    return _finalize_result(
        student_name=student_name,
        student_id=student_id,
        grader_mode="heuristic_fallback",
        model_name="deterministic-rule-engine-v1",
        rubric=rubric,
        summary=summary,
        strengths=strengths,
        weaknesses=weaknesses,
        integrity_flags=integrity_flags,
        criterion_scores=criterion_scores,
        static_report=static_report,
        preview_report=preview_report,
    )


def _match_rubric_level(score: float, levels: dict[str, str]) -> tuple[str, str]:
    """Find the rubric band (e.g. '85-100') and its description matching `score`."""
    if not levels:
        return "", ""
    for band, desc in levels.items():
        parts = [p.strip() for p in band.split("-")]
        if len(parts) == 2:
            try:
                lo, hi = float(parts[0]), float(parts[1])
                if lo <= score <= hi:
                    return band, desc
            except ValueError:
                continue
    # Fallback: closest band
    first_band, first_desc = next(iter(levels.items()))
    return first_band, first_desc


def _score_criterion_heuristic(
    cid: str,
    min_score: float,
    max_score: float,
    st: StaticAnalysisReport,
    pv: PreviewReport,
) -> tuple[float, str, list[str], list[str]]:
    cid_upper = cid.upper()

    def _to_target(pts: float, base_max: float = 10.0) -> float:
        return _scale(pts, base_max, min_score, max_score)

    if cid_upper.startswith("P1_") or "FITUR" in cid_upper:
        reasons: list[str] = []
        pts = 0.0
        pts += min(2.2, len(st.plugins_used) * 0.45)
        pts += min(2.3, len(st.behaviors_used) * 0.8)
        pts += min(2.0, st.event_sheet_count * 1.0)
        pts += min(2.0, (st.group_count + st.function_count) * 0.65)
        if pv.accessible and pv.canvas_detected:
            pts += 1.5
        elif st.event_block_count > 0:
            pts += 0.5
            reasons.append("preview playable belum terverifikasi")
        else:
            reasons.append("tidak ada event/preview yang aktif")
        if len(st.plugins_used) < 5:
            reasons.append(f"ragam plugin masih terbatas ({len(st.plugins_used)} plugin)")
        if not st.behaviors_used:
            reasons.append("belum memanfaatkan Behavior Construct")
        if st.group_count == 0 and st.function_count == 0:
            reasons.append("belum menggunakan Event Group atau Function")
        if not reasons:
            reasons.append("nilai otomatis dibatasi maksimal 92 (antisipasi kemiripan template/aset)")
        score = _to_target(pts)
        citations = [
            f"Plugins ({len(st.plugins_used)}): {', '.join(st.plugins_used[:8]) or '-'}",
            f"Behaviors ({len(st.behaviors_used)}): {', '.join(st.behaviors_used) or '-'}",
            f"Event sheets: {st.event_sheet_count}, Groups: {st.group_count}, Functions: {st.function_count}",
        ]
        suggestions = []
        if st.group_count == 0 and st.function_count == 0:
            suggestions.append("Gunakan Event Group atau Function agar struktur fitur Construct lebih rapi.")
        note = f"Alasan nilai: {'; '.join(reasons)}."
        return score, note, citations, suggestions

    if cid_upper.startswith("P2_") or "JENIS_KOMPONEN" in cid_upper:
        reasons = []
        pts = 0.0
        pts += min(3.8, st.object_type_count * 0.42)
        pts += min(3.7, len(st.plugins_used) * 0.74)
        pts += max(0.0, 2.5 * (1.0 - st.default_named_objects_ratio))
        if st.object_type_count < 8:
            reasons.append(f"jumlah objek masih sedikit ({st.object_type_count} objek)")
        if len(st.plugins_used) < 5:
            reasons.append(f"variasi jenis plugin masih minim ({len(st.plugins_used)} jenis)")
        if st.default_named_objects:
            reasons.append(
                f"masih ada {len(st.default_named_objects)} objek bernama default "
                f"({int(st.default_named_objects_ratio * 100)}%: {', '.join(st.default_named_objects[:4])})"
            )
        if not reasons:
            reasons.append("nilai otomatis dibatasi maksimal 92 (antisipasi kemiripan template/aset)")
        score = _to_target(pts)
        citations = [
            f"Total object types: {st.object_type_count}, jenis plugin: {len(st.plugins_used)}",
            f"Objek bernama default: {len(st.default_named_objects)} ({int(st.default_named_objects_ratio * 100)}%)",
        ]
        suggestions = []
        if st.default_named_objects:
            suggestions.append(f"Ganti nama objek default: {', '.join(st.default_named_objects[:4])}.")
        note = f"Alasan nilai: {'; '.join(reasons)}."
        return score, note, citations, suggestions

    if cid_upper.startswith("P3_") or "INPUT" in cid_upper:
        reasons = []
        both_inputs = st.has_keyboard_plugin and st.has_mouse_or_touch_plugin
        any_input = st.has_keyboard_plugin or st.has_mouse_or_touch_plugin
        if not any_input and st.input_event_count == 0:
            pts = 0.0
            reasons.append("tidak ada plugin Keyboard maupun Mouse/Touch")
        elif both_inputs and st.input_event_count >= 3:
            pts = 8.4 + min(0.8, (st.input_event_count - 3) * 0.25)
            if pv.mode == "playwright":
                if pv.visual_change_after_input:
                    pts += 0.8
                else:
                    reasons.append("belum terdeteksi perubahan visual setelah input pada preview")
            elif pv.accessible or pv.mode == "skipped":
                pts += 0.5
                reasons.append("respons input belum diuji langsung via Playwright")
        elif any_input and st.input_event_count >= 1:
            pts = 7.4 + min(0.9, st.input_event_count * 0.25)
            if not st.has_keyboard_plugin:
                reasons.append("hanya menggunakan Mouse/Touch (belum ada kontrol Keyboard)")
            elif not st.has_mouse_or_touch_plugin:
                reasons.append("hanya menggunakan Keyboard (belum ada interaksi Mouse/Touch)")
            if st.input_event_count < 3:
                reasons.append(f"event kontrol input masih sedikit ({st.input_event_count} event)")
        elif any_input:
            pts = 5.2
            reasons.append("plugin input sudah ada tetapi belum ada event kontrol di Event Sheet")
        else:
            pts = 4.0
            reasons.append("plugin input standar tidak terdeteksi")
        if not reasons:
            reasons.append("nilai otomatis dibatasi maksimal 92")
        score = _to_target(pts)
        citations = [
            f"Keyboard plugin: {st.has_keyboard_plugin}, Mouse/Touch plugin: {st.has_mouse_or_touch_plugin}",
            f"Jumlah event/aksi input: {st.input_event_count}, Respons preview: {pv.input_responsiveness}",
        ]
        suggestions = []
        if not st.has_keyboard_plugin:
            suggestions.append("Tambahkan plugin Keyboard untuk kontrol tombol.")
        if not st.has_mouse_or_touch_plugin:
            suggestions.append("Tambahkan plugin Mouse/Touch untuk interaksi klik tombol atau UI.")
        if st.input_event_count == 0:
            suggestions.append("Tambahkan event kontrol input di Event Sheet.")
        note = f"Alasan nilai: {'; '.join(reasons)}."
        return score, note, citations, suggestions

    if cid_upper.startswith("P4_") or "UKURAN" in cid_upper or "PROYEK" in cid_upper:
        reasons = []
        vp_w = int((st.viewport or {}).get("width", 0) or 0)
        vp_h = int((st.viewport or {}).get("height", 0) or 0)
        sized_layouts = sum(1 for l in st.layouts if (l.get("width") or 0) > 0 and (l.get("height") or 0) > 0)
        pts = 0.0
        if vp_w >= 320 and vp_h >= 240:
            pts += 4.0
        else:
            pts += 1.0
            reasons.append(f"ukuran viewport tidak standar ({vp_w}x{vp_h})")
        if st.layout_count > 0:
            pts += min(4.0, (sized_layouts / max(1, st.layout_count)) * 4.0)
            if sized_layouts < st.layout_count:
                reasons.append(f"ada {st.layout_count - sized_layouts} layout tanpa ukuran terdefinisi")
        else:
            reasons.append("tidak ada layout terdeteksi")
        if pv.canvas_detected:
            pts += 2.0
        elif pv.mode == "skipped":
            pts += 0.8
            reasons.append("ukuran canvas preview belum diverifikasi")
        else:
            reasons.append("canvas tidak terdeteksi pada preview")
        if not reasons:
            reasons.append("nilai otomatis dibatasi maksimal 92 (antisipasi kemiripan template/aset)")
        score = _to_target(pts)
        citations = [
            f"Viewport project: {vp_w}x{vp_h}",
            f"Layout dengan ukuran terdefinisi: {sized_layouts}/{st.layout_count}",
            f"Canvas preview: {pv.canvas_dimensions or ('terdeteksi' if pv.canvas_detected else 'belum terverifikasi')}",
        ]
        suggestions = []
        if vp_w == 0 or vp_h == 0:
            suggestions.append("Pastikan viewportWidth dan viewportHeight project terkonfigurasi.")
        note = f"Alasan nilai: {'; '.join(reasons)}."
        return score, note, citations, suggestions

    if cid_upper.startswith("P5_") or "LAYOUT" in cid_upper or "RAPI" in cid_upper:
        reasons = []
        max_layers = max((int(l.get("layer_count", 0) or 0) for l in st.layouts), default=0)
        has_multi_layer = st.hud_layer_present or max_layers >= 2
        if st.layout_count == 0:
            pts = 0.0
            reasons.append("tidak ada layout yang dibuat")
        else:
            pts = 0.0
            pts += min(3.2, st.layout_count * 1.1)
            if st.layout_count < 3:
                reasons.append(f"jumlah layout masih sedikit ({st.layout_count} layout)")
            if st.hud_layer_present:
                pts += 2.8
            elif max_layers >= 2:
                pts += 1.8
                reasons.append("sudah multi-layer namun belum ada nama layer khusus HUD/UI")
            else:
                pts += 0.5
                reasons.append("semua komponen menumpuk di 1 layer (belum ada pemisahan layer HUD/UI)")
            pts += max(0.0, 2.5 * (1.0 - st.default_named_objects_ratio))
            if st.default_named_objects:
                reasons.append(f"masih ada {int(st.default_named_objects_ratio * 100)}% objek bernama default")
            if pv.accessible and pv.canvas_detected:
                pts += 1.5
            else:
                pts += 0.6
                reasons.append("tampilan visual preview belum terverifikasi")
        if not reasons:
            reasons.append("nilai otomatis dibatasi maksimal 92 (antisipasi kemiripan template/aset)")
        score = _to_target(pts)
        citations = [
            f"Layouts ({st.layout_count}): {', '.join(l['name'] for l in st.layouts[:5])}",
            f"Maks layer per layout: {max_layers}, Layer HUD/UI terpisah: {st.hud_layer_present}, penamaan default: {len(st.default_named_objects)}",
        ]
        suggestions = []
        if st.layout_count < 2:
            suggestions.append("Pisahkan tampilan menjadi minimal Menu, Gameplay, dan Game Over.")
        if not has_multi_layer:
            suggestions.append("Buat layer khusus 'HUD' atau 'UI' agar komponen antarmuka tertata rapi.")
        note = f"Alasan nilai: {'; '.join(reasons)}."
        return score, note, citations, suggestions

    if cid_upper.startswith("P6_") or "VARIABEL" in cid_upper:
        reasons = []
        if st.variable_count == 0:
            pts = 0.0
            reasons.append("tidak ada variabel sama sekali")
        elif st.variable_count >= 3 and len(st.variable_types_used) >= 2 and st.comparison_condition_count > 0:
            pts = 9.0 + min(1.0, (st.variable_count - 3) * 0.3)
        elif st.variable_count >= 2 and len(st.variable_types_used) >= 2:
            pts = 8.4
            if st.comparison_condition_count == 0:
                reasons.append("variabel belum dipakai pada kondisi perbandingan")
            if st.variable_count < 3:
                reasons.append(f"jumlah variabel baru {st.variable_count}")
        elif st.variable_count >= 1 and st.comparison_condition_count > 0:
            pts = 7.4 + min(0.6, st.variable_count * 0.2)
            if len(st.variable_types_used) < 2:
                reasons.append(f"semua variabel hanya memakai 1 tipe data ({', '.join(st.variable_types_used)})")
        else:
            pts = 5.0 + min(1.0, st.variable_count * 0.3)
            reasons.append("variabel sudah dibuat namun belum dimanfaatkan pada kondisi logika")
        if not reasons:
            reasons.append("nilai otomatis dibatasi maksimal 92")
        score = _to_target(pts)
        var_preview = ", ".join(f"{v['name']}:{v['type']}" for v in st.variable_details[:6]) or "-"
        citations = [
            f"Total variabel (global/local/instance): {st.variable_count}",
            f"Tipe variabel terdeteksi: {', '.join(st.variable_types_used) or '-'} ({var_preview})",
        ]
        suggestions = []
        if st.variable_count == 0:
            suggestions.append("Tambahkan variabel (mis. Score: number, PlayerName: string, IsAlive: boolean).")
        elif len(st.variable_types_used) < 2:
            suggestions.append("Gunakan variasi tipe data variabel (number, string, atau boolean) sesuai kebutuhan.")
        note = f"Alasan nilai: {'; '.join(reasons)}."
        return score, note, citations, suggestions

    if cid_upper.startswith("P7_") or "KONDISI" in cid_upper:
        reasons = []
        pts = 0.0
        pts += min(3.8, st.event_block_count * 0.38)
        pts += min(3.5, st.condition_count * 0.35)
        pts += min(2.7, st.comparison_condition_count * 0.55)
        if st.event_block_count < 10:
            reasons.append(f"jumlah event block masih terbatas ({st.event_block_count} blok)")
        if st.condition_count < 10:
            reasons.append(f"jumlah kondisi masih sedikit ({st.condition_count} kondisi)")
        if st.comparison_condition_count < 4:
            reasons.append(f"pengecekan perbandingan/collision masih minim ({st.comparison_condition_count} kondisi)")
        if not reasons:
            reasons.append("nilai otomatis dibatasi maksimal 92 (antisipasi kemiripan kode)")
        score = _to_target(pts)
        citations = [
            f"Event blocks: {st.event_block_count}, total conditions: {st.condition_count}",
            f"Kondisi pengecekan/perbandingan/collision: {st.comparison_condition_count}",
        ]
        suggestions = []
        if st.comparison_condition_count == 0:
            suggestions.append("Tambahkan kondisi perbandingan variabel atau pengecekan collision/trigger.")
        note = f"Alasan nilai: {'; '.join(reasons)}."
        return score, note, citations, suggestions

    if cid_upper.startswith("P8_") or "SOUND" in cid_upper or "AUDIO" in cid_upper:
        reasons = []
        if st.has_audio_plugin and st.audio_asset_count >= 2 and st.audio_action_count >= 3:
            pts = 9.4 + min(0.6, (st.audio_asset_count - 2) * 0.2)
        elif st.has_audio_plugin and st.audio_asset_count >= 2 and st.audio_action_count >= 1:
            pts = 8.6
            reasons.append(f"pemanggilan Audio di event masih sedikit ({st.audio_action_count} aksi)")
        elif st.has_audio_plugin and st.audio_asset_count == 1 and st.audio_action_count >= 1:
            # Only 1 audio file (usually just BGM, no interactive SFX) -> 75-84 band
            pts = 8.0
            reasons.append("hanya ada 1 file audio (indikasi BGM saja, belum ada SFX interaksi seperti klik/menang/kalah)")
        elif st.has_audio_plugin and st.audio_action_count > 0:
            pts = 7.4
            reasons.append("file audio di folder Sounds/Music tidak terdeteksi lengkap")
        elif st.has_audio_plugin and st.audio_asset_count > 0:
            pts = 5.8
            reasons.append("aset audio sudah ada tetapi belum dipanggil melalui aksi Audio Play di Event Sheet")
        elif st.has_audio_plugin or st.audio_asset_count > 0:
            pts = 4.5
            reasons.append("hanya menambahkan plugin atau file audio tanpa implementasi lengkap")
        else:
            pts = 0.0
            reasons.append("tidak ada plugin Audio, aset suara, maupun aksi Play Audio")
        if not reasons:
            reasons.append("nilai otomatis dibatasi maksimal 92 (antisipasi aset bawaan/copy-paste)")
        score = _to_target(pts)
        citations = [
            f"Audio plugin: {st.has_audio_plugin}, berkas audio: {st.audio_asset_count}, aksi Audio di event: {st.audio_action_count}",
        ]
        suggestions = []
        if not st.has_audio_plugin:
            suggestions.append("Tambahkan objek plugin Audio ke project.")
        if st.audio_asset_count < 2:
            suggestions.append("Sediakan minimal musik latar + sound effect interaksi (klik/benar/salah).")
        if st.audio_action_count == 0:
            suggestions.append("Panggil aksi Audio -> Play pada event yang relevan.")
        note = f"Alasan nilai: {'; '.join(reasons)}."
        return score, note, citations, suggestions

    if cid_upper.startswith("P9_") or "ARRAY" in cid_upper or "DATA" in cid_upper:
        reasons = []
        if not st.has_array_plugin and st.array_event_count == 0:
            pts = 0.0
            reasons.append("tidak menggunakan komponen Data (Array)")
        elif st.has_array_plugin and st.array_event_count >= 3:
            pts = 9.2 + min(0.8, (st.array_event_count - 3) * 0.25)
        elif st.has_array_plugin and st.array_event_count >= 1:
            pts = 7.6 + min(0.8, (st.array_event_count - 1) * 0.4)
            reasons.append(f"penggunaan Array di Event Sheet masih minimal ({st.array_event_count} aksi/kondisi)")
        else:
            pts = 5.0
            reasons.append("objek Array ditambahkan tetapi belum pernah dipakai di Event Sheet")
        if not reasons:
            reasons.append("nilai otomatis dibatasi maksimal 92")
        score = _to_target(pts)
        citations = [
            f"Array plugin aktif: {st.has_array_plugin}, objek Array: {', '.join(st.array_objects) or '-'}",
            f"Penggunaan Array di Event Sheet: {st.array_event_count} kondisi/aksi",
        ]
        suggestions = []
        if not st.has_array_plugin:
            suggestions.append("Tambahkan komponen Data (Array) pada project Construct 3.")
        elif st.array_event_count == 0:
            suggestions.append("Gunakan objek Array di Event Sheet (Set at X, At, Push, atau For Each element).")
        note = f"Alasan nilai: {'; '.join(reasons)}."
        return score, note, citations, suggestions

    if cid_upper.startswith("P10_") or "RANDOM" in cid_upper:
        reasons = []
        if st.random_expression_count == 0:
            pts = 0.0
            reasons.append("tidak ditemukan penggunaan perintah random() atau choose()")
        elif st.random_expression_count >= 3:
            pts = 9.3 + min(0.7, (st.random_expression_count - 3) * 0.25)
        else:
            pts = 7.4 + (st.random_expression_count - 1) * 0.7
            reasons.append(f"perintah random()/choose() baru dipakai {st.random_expression_count} kali")
        if not reasons:
            reasons.append("nilai otomatis dibatasi maksimal 92")
        score = _to_target(pts)
        citations = [
            f"Ekspresi random()/choose()/Math.random ditemukan: {st.random_expression_count}",
            *(st.random_matches[:3]),
        ]
        suggestions = []
        if st.random_expression_count == 0:
            suggestions.append("Gunakan ekspresi random(...) atau choose(...) pada event (mis. acak posisi spawn atau soal).")
        note = f"Alasan nilai: {'; '.join(reasons)}."
        return score, note, citations, suggestions

    # Generic fallback for custom teacher-defined criteria
    base = 0.7 if (st.event_block_count > 0 and st.layout_count > 0) else 0.4
    score = _scale(base * 10.0, 10.0, min_score, max_score)
    return (
        score,
        "Penilaian generik berdasarkan kelengkapan project (disarankan memakai Gemini API untuk kriteria kustom).",
        [f"Layouts: {st.layout_count}, Events: {st.event_block_count}, Preview: {pv.mode}"],
        ["Aktifkan GEMINI_API_KEY untuk evaluasi semantik penuh pada kriteria kustom."],
    )


def _scale(points: float, base_max: float, target_min: float, target_max: float) -> float:
    ratio = max(0.0, min(1.0, points / base_max))
    effective_max = min(target_max, AUTO_SCORE_CAP) if target_max >= 50 else target_max
    val = target_min + ratio * (effective_max - target_min)
    if target_max >= 50:
        return float(round(val))
    return round(val, 2)


def _finalize_result(
    student_name: str,
    student_id: str,
    grader_mode: str,
    model_name: str,
    rubric: Rubric,
    summary: str,
    strengths: list[str],
    weaknesses: list[str],
    integrity_flags: list[str],
    criterion_scores: list[CriterionScore],
    static_report: StaticAnalysisReport,
    preview_report: PreviewReport,
) -> AssessmentResult:
    scores = [cs.score for cs in criterion_scores]
    if rubric.aggregation == "average" and scores:
        total_score = round(sum(scores) / len(scores), 2)
    else:
        total_score = round(sum(scores), 2)
    max_score = round(rubric.total_max_score, 2)
    percentage = round((total_score / max_score) * 100.0, 2) if max_score > 0 else 0.0
    passed = percentage >= rubric.passing_score

    return AssessmentResult(
        assessment_id=uuid4().hex[:12],
        student_name=student_name,
        student_id=student_id,
        evaluated_at=datetime.now(timezone.utc).isoformat(),
        grader_mode=grader_mode,
        model_name=model_name,
        rubric_id=rubric.rubric_id,
        rubric_title=rubric.title,
        passing_score=rubric.passing_score,
        aggregation=rubric.aggregation,
        total_score=total_score,
        max_score=max_score,
        percentage=percentage,
        passed=passed,
        summary=summary,
        strengths=strengths,
        weaknesses=weaknesses,
        integrity_flags=integrity_flags,
        criterion_scores=criterion_scores,
        static_report=static_report,
        preview_report=preview_report,
    )
