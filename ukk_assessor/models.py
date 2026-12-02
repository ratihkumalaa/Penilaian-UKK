"""Data models for the UKK AI Assessment System."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class RubricCriterion:
    id: str
    name: str
    category: str  # "static" | "preview" | "hybrid"
    max_score: float
    description: str
    min_score: float = 0.0
    levels: dict[str, str] = field(default_factory=dict)
    signals: list[str] = field(default_factory=list)


@dataclass
class Rubric:
    rubric_id: str
    title: str
    version: str
    passing_score: float
    criteria: list[RubricCriterion]
    aggregation: str = "average"  # "average" | "sum"

    @property
    def total_max_score(self) -> float:
        if self.aggregation == "average" and self.criteria:
            return round(sum(c.max_score for c in self.criteria) / len(self.criteria), 2)
        return sum(c.max_score for c in self.criteria)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class StaticAnalysisReport:
    project_name: str
    source_path: str
    source_type: str  # "c3p" | "folder"
    unique_id: str = ""
    author: str = ""
    version: str = ""
    viewport: dict[str, int] = field(default_factory=dict)
    layout_count: int = 0
    layouts: list[dict[str, Any]] = field(default_factory=list)
    event_sheet_count: int = 0
    event_sheets: list[dict[str, Any]] = field(default_factory=list)
    object_type_count: int = 0
    object_types: list[dict[str, Any]] = field(default_factory=list)
    default_named_objects: list[str] = field(default_factory=list)
    default_named_objects_ratio: float = 0.0
    plugins_used: list[str] = field(default_factory=list)
    behaviors_used: list[str] = field(default_factory=list)
    event_block_count: int = 0
    group_count: int = 0
    function_count: int = 0
    variable_count: int = 0
    comment_count: int = 0
    condition_count: int = 0
    action_count: int = 0
    custom_script_count: int = 0
    custom_scripts: list[str] = field(default_factory=list)
    audio_asset_count: int = 0
    audio_assets: list[str] = field(default_factory=list)
    hud_layer_present: bool = False
    has_keyboard_plugin: bool = False
    has_mouse_or_touch_plugin: bool = False
    input_event_count: int = 0
    has_audio_plugin: bool = False
    audio_action_count: int = 0
    has_array_plugin: bool = False
    array_objects: list[str] = field(default_factory=list)
    array_event_count: int = 0
    variable_details: list[dict[str, str]] = field(default_factory=list)
    variable_types_used: list[str] = field(default_factory=list)
    comparison_condition_count: int = 0
    random_expression_count: int = 0
    random_matches: list[str] = field(default_factory=list)
    fingerprint_sha256: str = ""
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PreviewReport:
    url: str
    mode: str  # "playwright" | "http_probe" | "skipped" | "error"
    accessible: bool = False
    http_status: int | None = None
    page_title: str = ""
    load_time_ms: int | None = None
    canvas_detected: bool = False
    canvas_dimensions: dict[str, int] = field(default_factory=dict)
    console_errors: list[str] = field(default_factory=list)
    page_errors: list[str] = field(default_factory=list)
    network_failures: list[str] = field(default_factory=list)
    input_responsiveness: str = "unknown"  # "responsive" | "static" | "unknown"
    visual_change_after_input: bool = False
    screenshots: list[dict[str, str]] = field(default_factory=list)  # [{stage, path}]
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CriterionScore:
    criterion_id: str
    criterion_name: str
    score: float
    max_score: float
    rationale: str
    min_score: float = 0.0
    evidence_citations: list[str] = field(default_factory=list)
    improvement_suggestions: list[str] = field(default_factory=list)
    teacher_override_score: float | None = None
    teacher_note: str = ""

    @property
    def effective_score(self) -> float:
        return self.teacher_override_score if self.teacher_override_score is not None else self.score


@dataclass
class AssessmentResult:
    assessment_id: str
    student_name: str
    student_id: str
    evaluated_at: str
    grader_mode: str  # "gemini_multimodal" | "heuristic_fallback"
    model_name: str
    rubric_id: str
    rubric_title: str
    passing_score: float
    total_score: float
    max_score: float
    percentage: float
    passed: bool
    summary: str
    aggregation: str = "average"
    theory_score: float | None = None
    strengths: list[str] = field(default_factory=list)
    weaknesses: list[str] = field(default_factory=list)
    integrity_flags: list[str] = field(default_factory=list)
    criterion_scores: list[CriterionScore] = field(default_factory=list)
    static_report: StaticAnalysisReport | None = None
    preview_report: PreviewReport | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        scores = [cs.effective_score for cs in self.criterion_scores]
        if self.aggregation == "average" and scores:
            eff_practice = round(sum(scores) / len(scores), 2)
        else:
            eff_practice = round(sum(scores), 2)
        data["effective_total_score"] = eff_practice
        data["practice_average"] = round(sum(scores) / len(scores), 2) if scores else 0.0
        if self.theory_score is not None:
            data["overall_average"] = round((data["practice_average"] + float(self.theory_score)) / 2.0, 2)
        else:
            data["overall_average"] = data["practice_average"]
        return data
