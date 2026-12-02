"""Static analyzer for Construct 3 projects (.c3p ZIP or extracted folder)."""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from pathlib import Path
from typing import Any, Callable

from .models import StaticAnalysisReport

DEFAULT_OBJECT_NAME_RE = re.compile(
    r"^(Sprite|Text|TiledBackground|NinePatch|Particles|Button|List|TextInput|ProgressBar|SliderBar)\d*$",
    re.IGNORECASE,
)
HUD_LAYER_RE = re.compile(r"(hud|ui|gui|interface|overlay|score|menu)", re.IGNORECASE)
RANDOM_EXPR_RE = re.compile(r"\b(?:random|choose|Math\.random)\s*\(", re.IGNORECASE)
COMPARISON_COND_RE = re.compile(
    r"(compare|equal|greater|less|collision|overlap|is-|else|every|trigger)",
    re.IGNORECASE,
)
AUDIO_EXTENSIONS = {".webm", ".ogg", ".wav", ".mp3", ".m4a", ".aac"}
SCRIPT_EXTENSIONS = {".js", ".ts"}


def analyze_construct3_project(source_path: str | Path) -> StaticAnalysisReport:
    """Analyze a Construct 3 .c3p archive or an extracted project folder."""
    path = Path(source_path)
    if not path.exists():
        raise FileNotFoundError(f"File/folder project Construct 3 tidak ditemukan: {path}")

    if path.is_dir():
        return _analyze_with_reader(
            source_path=str(path),
            source_type="folder",
            list_files=lambda: [
                p.relative_to(path).as_posix()
                for p in path.rglob("*")
                if p.is_file()
            ],
            read_bytes=lambda rel: (path / rel).read_bytes(),
        )

    if not zipfile.is_zipfile(path):
        raise ValueError(f"File bukan arsip .c3p (ZIP) yang valid: {path}")

    with zipfile.ZipFile(path, "r") as zf:
        names = [info.filename for info in zf.infolist() if not info.is_dir()]
        return _analyze_with_reader(
            source_path=str(path),
            source_type="c3p",
            list_files=lambda: names,
            read_bytes=lambda rel: zf.read(rel),
        )


def _analyze_with_reader(
    source_path: str,
    source_type: str,
    list_files: Callable[[], list[str]],
    read_bytes: Callable[[str], bytes],
) -> StaticAnalysisReport:
    all_files = sorted(list_files())
    warnings: list[str] = []

    c3proj_rel = _find_project_file(all_files)
    c3proj_data: dict[str, Any] = {}
    root_prefix = ""
    if c3proj_rel:
        if "/" in c3proj_rel:
            root_prefix = c3proj_rel.rsplit("/", 1)[0] + "/"
        try:
            c3proj_data = json.loads(read_bytes(c3proj_rel).decode("utf-8-sig"))
        except Exception as exc:
            warnings.append(f"Gagal membaca {c3proj_rel}: {exc}")
    else:
        warnings.append("File project.c3proj tidak ditemukan di dalam arsip.")

    project_name = str(c3proj_data.get("name") or Path(source_path).stem)
    unique_id = str(c3proj_data.get("uniqueId", ""))
    author = str(c3proj_data.get("author", ""))
    version = str(c3proj_data.get("version", ""))

    viewport = {}
    if "viewportWidth" in c3proj_data or "viewportHeight" in c3proj_data:
        viewport = {
            "width": int(c3proj_data.get("viewportWidth", 0) or 0),
            "height": int(c3proj_data.get("viewportHeight", 0) or 0),
        }

    plugins_used: set[str] = set()
    for p in c3proj_data.get("usedPlugins", []) or []:
        if isinstance(p, dict) and p.get("id"):
            plugins_used.add(str(p["id"]))
        elif isinstance(p, str):
            plugins_used.add(p)

    behaviors_used: set[str] = set()
    for b in c3proj_data.get("usedBehaviors", []) or []:
        if isinstance(b, dict) and b.get("id"):
            behaviors_used.add(str(b["id"]))
        elif isinstance(b, str):
            behaviors_used.add(b)

    # 1. Analyze objectTypes first so event sheet walker recognizes object plugin roles
    objects_summary: list[dict[str, Any]] = []
    default_named_objects: list[str] = []
    variable_details: list[dict[str, str]] = []
    array_objects: list[str] = []
    keyboard_objects: set[str] = {"Keyboard"}
    mouse_objects: set[str] = {"Mouse", "Touch"}
    audio_objects: set[str] = {"Audio"}

    for rel in _filter_section_json(all_files, root_prefix, "objectTypes/"):
        data = _safe_read_json(read_bytes, rel, warnings)
        if not data:
            continue
        obj_name = str(data.get("name") or Path(rel).stem)
        plugin_id = str(data.get("plugin-id") or data.get("pluginId") or "")
        if plugin_id:
            plugins_used.add(plugin_id)

        pid_lower = plugin_id.lower()
        if pid_lower in {"arr", "array"}:
            array_objects.append(obj_name)
        elif pid_lower == "keyboard":
            keyboard_objects.add(obj_name)
        elif pid_lower in {"mouse", "touch"}:
            mouse_objects.add(obj_name)
        elif pid_lower == "audio":
            audio_objects.add(obj_name)

        obj_behaviors: list[str] = []
        for beh in data.get("behaviorTypes", []) or []:
            if isinstance(beh, dict):
                bid = str(beh.get("behaviorId") or beh.get("id") or beh.get("name") or "")
                if bid:
                    obj_behaviors.append(bid)
                    behaviors_used.add(bid)

        inst_vars = data.get("instanceVariables", []) or []
        for iv in inst_vars:
            if isinstance(iv, dict):
                variable_details.append(
                    {
                        "name": str(iv.get("name", "")),
                        "type": str(iv.get("type", "unknown")),
                        "scope": f"instance:{obj_name}",
                    }
                )

        if DEFAULT_OBJECT_NAME_RE.match(obj_name):
            default_named_objects.append(obj_name)

        objects_summary.append(
            {
                "name": obj_name,
                "plugin_id": plugin_id,
                "is_global": bool(data.get("isGlobal", False)),
                "behaviors": obj_behaviors,
                "instance_variable_count": len(inst_vars),
            }
        )

    # 2. Analyze layouts
    layouts_summary: list[dict[str, Any]] = []
    hud_layer_present = False
    for rel in _filter_section_json(all_files, root_prefix, "layouts/"):
        if rel.lower().endswith((".uistate.json", ".instancesbar.json")):
            continue
        data = _safe_read_json(read_bytes, rel, warnings)
        if not data:
            continue
        layers = data.get("layers", []) or []
        layer_names = [str(l.get("name", "")) for l in layers if isinstance(l, dict)]
        if any(HUD_LAYER_RE.search(lname) for lname in layer_names):
            hud_layer_present = True
        instance_count = sum(
            len(l.get("instances", []) or []) for l in layers if isinstance(l, dict)
        )
        layouts_summary.append(
            {
                "name": str(data.get("name") or Path(rel).stem),
                "event_sheet": str(data.get("eventSheet", "")),
                "layer_count": len(layers),
                "layers": layer_names,
                "instance_count": instance_count,
                "width": data.get("width"),
                "height": data.get("height"),
            }
        )

    # 3. Analyze eventSheets
    event_sheets_summary: list[dict[str, Any]] = []
    total_blocks = 0
    total_groups = 0
    total_functions = 0
    total_event_variables = 0
    total_comments = 0
    total_conditions = 0
    total_actions = 0
    input_event_count = 0
    audio_action_count = 0
    array_event_count = 0
    comparison_condition_count = 0
    random_matches: list[str] = []

    array_obj_set = set(array_objects) | {"Array", "Arr"}

    for rel in _filter_section_json(all_files, root_prefix, "eventSheets/"):
        data = _safe_read_json(read_bytes, rel, warnings)
        if not data:
            continue
        sheet_name = str(data.get("name") or Path(rel).stem)
        counts = {
            "blocks": 0,
            "groups": 0,
            "functions": 0,
            "variables": 0,
            "comments": 0,
            "conditions": 0,
            "actions": 0,
            "input_events": 0,
            "audio_actions": 0,
            "array_events": 0,
            "comparison_conditions": 0,
        }
        _walk_events(
            events=data.get("events", []) or [],
            sheet_name=sheet_name,
            counts=counts,
            variable_details=variable_details,
            random_matches=random_matches,
            keyboard_objects=keyboard_objects,
            mouse_objects=mouse_objects,
            audio_objects=audio_objects,
            array_objects=array_obj_set,
        )
        total_blocks += counts["blocks"]
        total_groups += counts["groups"]
        total_functions += counts["functions"]
        total_event_variables += counts["variables"]
        total_comments += counts["comments"]
        total_conditions += counts["conditions"]
        total_actions += counts["actions"]
        input_event_count += counts["input_events"]
        audio_action_count += counts["audio_actions"]
        array_event_count += counts["array_events"]
        comparison_condition_count += counts["comparison_conditions"]

        event_sheets_summary.append({"name": sheet_name, **counts})

    # 4. Scan custom scripts for random() & list scripts/audio
    custom_scripts = [
        f
        for f in all_files
        if f.startswith(root_prefix + "scripts/")
        and Path(f).suffix.lower() in SCRIPT_EXTENSIONS
    ]
    for script_rel in custom_scripts:
        try:
            text = read_bytes(script_rel).decode("utf-8", errors="ignore")
            for m in RANDOM_EXPR_RE.finditer(text):
                snippet = text[m.start() : m.start() + 40].splitlines()[0]
                random_matches.append(f"{script_rel}: {snippet}")
        except Exception:
            continue

    audio_assets = [
        f
        for f in all_files
        if Path(f).suffix.lower() in AUDIO_EXTENSIONS
    ]

    layout_count = len(layouts_summary) or _count_c3proj_items(c3proj_data.get("layouts"))
    event_sheet_count = len(event_sheets_summary) or _count_c3proj_items(
        c3proj_data.get("eventSheets")
    )
    object_type_count = len(objects_summary) or _count_c3proj_items(
        c3proj_data.get("objectTypes")
    )

    default_ratio = (
        round(len(default_named_objects) / len(objects_summary), 3)
        if objects_summary
        else 0.0
    )

    plugins_lower = {p.lower() for p in plugins_used}
    has_keyboard_plugin = "keyboard" in plugins_lower
    has_mouse_or_touch_plugin = bool(plugins_lower & {"mouse", "touch"})
    has_audio_plugin = "audio" in plugins_lower
    has_array_plugin = bool(plugins_lower & {"arr", "array"}) or bool(array_objects)

    total_variables = total_event_variables + sum(
        1 for v in variable_details if v["scope"].startswith("instance:")
    )
    variable_types_used = sorted(
        {v["type"] for v in variable_details if v.get("type")}
    )

    fingerprint_payload = json.dumps(
        {
            "layouts": [l["name"] for l in layouts_summary],
            "event_sheets": event_sheets_summary,
            "objects": [o["name"] for o in objects_summary],
            "behaviors": sorted(behaviors_used),
            "scripts": custom_scripts,
        },
        sort_keys=True,
    )
    fingerprint_sha256 = hashlib.sha256(fingerprint_payload.encode("utf-8")).hexdigest()

    return StaticAnalysisReport(
        project_name=project_name,
        source_path=source_path,
        source_type=source_type,
        unique_id=unique_id,
        author=author,
        version=version,
        viewport=viewport,
        layout_count=layout_count,
        layouts=layouts_summary,
        event_sheet_count=event_sheet_count,
        event_sheets=event_sheets_summary,
        object_type_count=object_type_count,
        object_types=objects_summary,
        default_named_objects=default_named_objects,
        default_named_objects_ratio=default_ratio,
        plugins_used=sorted(plugins_used),
        behaviors_used=sorted(behaviors_used),
        event_block_count=total_blocks,
        group_count=total_groups,
        function_count=total_functions,
        variable_count=total_variables,
        comment_count=total_comments,
        condition_count=total_conditions,
        action_count=total_actions,
        custom_script_count=len(custom_scripts),
        custom_scripts=custom_scripts,
        audio_asset_count=len(audio_assets),
        audio_assets=audio_assets,
        hud_layer_present=hud_layer_present,
        has_keyboard_plugin=has_keyboard_plugin,
        has_mouse_or_touch_plugin=has_mouse_or_touch_plugin,
        input_event_count=input_event_count,
        has_audio_plugin=has_audio_plugin,
        audio_action_count=audio_action_count,
        has_array_plugin=has_array_plugin,
        array_objects=array_objects,
        array_event_count=array_event_count,
        variable_details=variable_details,
        variable_types_used=variable_types_used,
        comparison_condition_count=comparison_condition_count,
        random_expression_count=len(random_matches),
        random_matches=random_matches[:20],
        fingerprint_sha256=fingerprint_sha256,
        warnings=warnings,
    )


def _find_project_file(files: list[str]) -> str | None:
    for f in files:
        if f.lower().endswith("project.c3proj"):
            return f
    return None


def _filter_section_json(files: list[str], root_prefix: str, section: str) -> list[str]:
    prefix = (root_prefix + section).lower()
    return [
        f
        for f in files
        if f.lower().startswith(prefix) and f.lower().endswith(".json")
    ]


def _safe_read_json(
    read_bytes: Callable[[str], bytes], rel: str, warnings: list[str]
) -> dict[str, Any] | None:
    try:
        data = json.loads(read_bytes(rel).decode("utf-8-sig"))
        return data if isinstance(data, dict) else None
    except Exception as exc:
        warnings.append(f"Gagal parse JSON {rel}: {exc}")
        return None


def _count_c3proj_items(section: Any) -> int:
    if not isinstance(section, dict):
        return 0
    total = len(section.get("items", []) or [])
    for sub in section.get("subfolders", []) or []:
        total += _count_c3proj_items(sub)
    return total


def _walk_events(
    events: list[Any],
    sheet_name: str,
    counts: dict[str, int],
    variable_details: list[dict[str, str]],
    random_matches: list[str],
    keyboard_objects: set[str],
    mouse_objects: set[str],
    audio_objects: set[str],
    array_objects: set[str],
) -> None:
    input_objs = keyboard_objects | mouse_objects

    for ev in events:
        if not isinstance(ev, dict):
            continue
        etype = str(ev.get("eventType", "")).lower()

        if etype == "block":
            counts["blocks"] += 1
            conditions = ev.get("conditions", []) or []
            actions = ev.get("actions", []) or []
            counts["conditions"] += len(conditions)
            counts["actions"] += len(actions)

            if ev.get("isElse"):
                counts["comparison_conditions"] += 1

            for cond in conditions:
                if not isinstance(cond, dict):
                    continue
                obj_cls = str(cond.get("objectClass", ""))
                cid = str(cond.get("id", ""))
                if obj_cls in input_objs:
                    counts["input_events"] += 1
                if obj_cls in array_objects:
                    counts["array_events"] += 1
                if COMPARISON_COND_RE.search(cid):
                    counts["comparison_conditions"] += 1
                _scan_random_in_node(cond, sheet_name, random_matches)

            for act in actions:
                if not isinstance(act, dict):
                    continue
                obj_cls = str(act.get("objectClass", ""))
                if obj_cls in audio_objects:
                    counts["audio_actions"] += 1
                if obj_cls in array_objects:
                    counts["array_events"] += 1
                if obj_cls in input_objs:
                    counts["input_events"] += 1
                _scan_random_in_node(act, sheet_name, random_matches)

        elif etype == "group":
            counts["groups"] += 1
        elif etype in {"function-block", "function"}:
            counts["functions"] += 1
            actions = ev.get("actions", []) or []
            counts["actions"] += len(actions)
            for act in actions:
                if isinstance(act, dict):
                    obj_cls = str(act.get("objectClass", ""))
                    if obj_cls in audio_objects:
                        counts["audio_actions"] += 1
                    if obj_cls in array_objects:
                        counts["array_events"] += 1
                    _scan_random_in_node(act, sheet_name, random_matches)
        elif etype == "variable":
            counts["variables"] += 1
            variable_details.append(
                {
                    "name": str(ev.get("name", "")),
                    "type": str(ev.get("type", "unknown")),
                    "scope": f"event:{sheet_name}",
                }
            )
            _scan_random_in_node(ev.get("initialValue"), sheet_name, random_matches)
        elif etype == "comment":
            counts["comments"] += 1

        children = ev.get("children")
        if isinstance(children, list) and children:
            _walk_events(
                events=children,
                sheet_name=sheet_name,
                counts=counts,
                variable_details=variable_details,
                random_matches=random_matches,
                keyboard_objects=keyboard_objects,
                mouse_objects=mouse_objects,
                audio_objects=audio_objects,
                array_objects=array_objects,
            )


def _scan_random_in_node(node: Any, sheet_name: str, matches: list[str]) -> None:
    if isinstance(node, str):
        if RANDOM_EXPR_RE.search(node):
            matches.append(f"{sheet_name}: {node.strip()[:80]}")
    elif isinstance(node, dict):
        for v in node.values():
            _scan_random_in_node(v, sheet_name, matches)
    elif isinstance(node, list):
        for item in node:
            _scan_random_in_node(item, sheet_name, matches)
