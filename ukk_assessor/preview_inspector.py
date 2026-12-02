"""Playable game preview inspector using Playwright (with HTTP probe fallback)."""

from __future__ import annotations

import hashlib
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

from .models import PreviewReport

TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def inspect_playable_preview(
    url: str,
    screenshot_dir: str | Path,
    timeout_ms: int = 15000,
) -> PreviewReport:
    """Inspect a playable Construct 3 game URL via headless Chromium or HTTP fallback."""
    clean_url = (url or "").strip()
    if not clean_url:
        return PreviewReport(
            url="",
            mode="skipped",
            notes=["Link game preview tidak disediakan; aspek preview dinilai minimal."],
        )

    out_dir = Path(screenshot_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except ImportError:
        return _http_probe_fallback(
            clean_url,
            timeout_ms=timeout_ms,
            extra_note=(
                "Playwright belum terpasang. Jalankan 'pip install playwright && "
                "playwright install chromium' untuk screenshot & auto-playtest."
            ),
        )

    console_errors: list[str] = []
    page_errors: list[str] = []
    network_failures: list[str] = []
    screenshots: list[dict[str, str]] = []
    notes: list[str] = []

    start_ts = time.monotonic()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                headless=True,
                args=["--use-gl=angle", "--use-angle=swiftshader"],
            )
            context = browser.new_context(viewport={"width": 1280, "height": 720})
            page = context.new_page()

            page.on(
                "console",
                lambda msg: console_errors.append(msg.text)
                if msg.type == "error"
                else None,
            )
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.on(
                "requestfailed",
                lambda req: network_failures.append(
                    f"{req.method} {req.url} ({req.failure})"
                ),
            )

            resp = page.goto(clean_url, wait_until="domcontentloaded", timeout=timeout_ms)
            http_status = resp.status if resp else None
            page.wait_for_timeout(2200)
            load_time_ms = int((time.monotonic() - start_ts) * 1000)
            page_title = page.title()

            canvas_info = page.evaluate(
                """() => {
                    const c = document.querySelector('canvas');
                    if (!c) return { found: false, width: 0, height: 0 };
                    const rect = c.getBoundingClientRect();
                    return {
                        found: rect.width > 0 && rect.height > 0,
                        width: Math.round(rect.width),
                        height: Math.round(rect.height),
                    };
                }"""
            )

            shot_hashes: list[str] = []

            def _snap(stage: str, filename: str) -> None:
                target = out_dir / filename
                page.screenshot(path=str(target))
                digest = hashlib.sha256(target.read_bytes()).hexdigest()
                shot_hashes.append(digest)
                screenshots.append({"stage": stage, "path": str(target)})

            _snap("initial", "01_initial.png")

            # Stage 2: Start interaction (click center + Enter/Space)
            vp = page.viewport_size or {"width": 1280, "height": 720}
            page.mouse.click(vp["width"] / 2, vp["height"] / 2)
            page.keyboard.press("Enter")
            page.wait_for_timeout(400)
            page.keyboard.press("Space")
            page.wait_for_timeout(1200)
            _snap("after_start", "02_after_start.png")

            # Stage 3: Gameplay movement & action probe
            page.keyboard.down("ArrowRight")
            page.wait_for_timeout(450)
            page.keyboard.up("ArrowRight")
            page.keyboard.press("Space")
            page.wait_for_timeout(250)
            page.keyboard.down("ArrowLeft")
            page.wait_for_timeout(300)
            page.keyboard.up("ArrowLeft")
            page.wait_for_timeout(500)
            _snap("gameplay", "03_gameplay.png")

            visual_changed = len(set(shot_hashes)) > 1
            responsiveness = (
                "responsive"
                if visual_changed
                else ("static" if canvas_info.get("found") else "unknown")
            )

            context.close()
            browser.close()

            return PreviewReport(
                url=clean_url,
                mode="playwright",
                accessible=bool(http_status is None or http_status < 400),
                http_status=http_status,
                page_title=page_title,
                load_time_ms=load_time_ms,
                canvas_detected=bool(canvas_info.get("found")),
                canvas_dimensions={
                    "width": int(canvas_info.get("width", 0)),
                    "height": int(canvas_info.get("height", 0)),
                },
                console_errors=console_errors[:25],
                page_errors=page_errors[:25],
                network_failures=network_failures[:25],
                input_responsiveness=responsiveness,
                visual_change_after_input=visual_changed,
                screenshots=screenshots,
                notes=notes,
            )
    except Exception as exc:
        return PreviewReport(
            url=clean_url,
            mode="error",
            accessible=False,
            console_errors=console_errors[:25],
            page_errors=page_errors[:25],
            network_failures=network_failures[:25],
            screenshots=screenshots,
            notes=[f"Playwright gagal memuat preview: {exc}"],
        )


def _http_probe_fallback(
    url: str, timeout_ms: int, extra_note: str = ""
) -> PreviewReport:
    start_ts = time.monotonic()
    notes = [extra_note] if extra_note else []
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "UKK-Assessor/0.1"},
        )
        with urllib.request.urlopen(req, timeout=max(3.0, timeout_ms / 1000.0)) as resp:
            status = getattr(resp, "status", 200)
            html = resp.read(200_000).decode("utf-8", errors="ignore")
            elapsed_ms = int((time.monotonic() - start_ts) * 1000)

        title_match = TITLE_RE.search(html)
        title = title_match.group(1).strip() if title_match else ""
        has_c3_markers = any(
            marker in html
            for marker in ("c3runtime", "construct", "<canvas", "workermain.js", "main.js")
        )
        if has_c3_markers:
            notes.append("Terdeteksi penanda runtime Construct 3/HTML5 pada HTML.")
        else:
            notes.append("HTML dapat diakses namun penanda canvas/Construct 3 tidak terlihat di HTML awal.")

        return PreviewReport(
            url=url,
            mode="http_probe",
            accessible=status < 400,
            http_status=status,
            page_title=title,
            load_time_ms=elapsed_ms,
            canvas_detected=has_c3_markers,
            input_responsiveness="unknown",
            notes=notes,
        )
    except (urllib.error.URLError, ValueError, TimeoutError) as exc:
        notes.append(f"HTTP probe gagal mengakses URL preview: {exc}")
        return PreviewReport(
            url=url,
            mode="http_probe",
            accessible=False,
            notes=notes,
        )
