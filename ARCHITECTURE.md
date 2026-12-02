# Arsitektur UKK AI Assessment System (Construct 3)

Dokumen ini merangkum arsitektur, rekomendasi tools, dan metode penilaian otomatis untuk Uji Kompetensi Keahlian (UKK) berbasis **Construct 3** dengan input berupa **Rubrik UKK**, **Link Game (Playable Preview)**, dan **File Project (`.c3p` / folder source)**.

---

## 1. Mengapa Pendekatan Hybrid (Static + Dynamic + Multimodal AI)?

Menilai game Construct 3 hanya dengan LLM dari screenshot atau hanya dengan membaca file project memiliki kelemahan masing-masing:
- **Hanya dari Preview (Screenshot/Playtest)**: Tidak bisa melihat apakah logika di Event Sheet rapi (pakai Group, Function, Global Variable, komentar) atau hasil *hardcode*/template.
- **Hanya dari `.c3p` (Static Code)**: Tidak bisa menjamin game benar-benar bisa dijalankan (*playable*), bebas *runtime error*, memiliki tampilan visual yang proporsional, atau tombol UI-nya berfungsi.
- **Hybrid Assessment Pipeline**: Menggabungkan **3 lapisan bukti** (*evidence-based grading*) sehingga AI menilai berdasarkan fakta terverifikasi, bukan tebakan.

```
+-----------------------+      +-----------------------+      +-----------------------+
|   File Project (.c3p) |      | Link Game (Playable)  |      |   Rubrik UKK (.json)  |
+-----------+-----------+      +-----------+-----------+      +-----------+-----------+
            |                              |                              |
            v                              v                              |
+-----------------------+      +-----------------------+                  |
| 1. Static C3 Analyzer |      | 2. Preview Inspector  |                  |
|  - Ekstrak ZIP .c3p   |      |  - Headless Browser   |                  |
|  - Parse project.c3proj      |    (Playwright)       |                  |
|  - Event Sheets, Vars |      |  - Console/JS Errors  |                  |
|  - Objects & Behaviors|      |  - Canvas & FPS Probe |                  |
|  - Layouts & Scripts  |      |  - Auto-Input Test    |                  |
+-----------+-----------+      |  - Multi Screenshots  |                  |
            |                  +-----------+-----------+                  |
            |                              |                              |
            +--------------+---------------+------------------------------+
                           |
                           v
            +-----------------------------+
            | 3. Multimodal AI Grader     |
            |  - Gemini API (Vision+JSON) |
            |  - Grounded per Kriteria    |
            |  - Evidence Citation        |
            |  - Heuristic Fallback Mode  |
            +--------------+--------------+
                           |
                           v
            +-----------------------------+
            | 4. Teacher Review Dashboard |
            |  - Skor & Alasan per Butir  |
            |  - Bukti Screenshot & Kode  |
            |  - Override Nilai (HITL)    |
            |  - Export JSON / CSV        |
            +-----------------------------+
```

---

## 2. Rekomendasi Tools & Tech Stack

| Komponen | Tools yang Direkomendasikan | Alasan Pemilihan |
|---|---|---|
| **Static Analyzer** | Python `zipfile` + `json` (atau Node `jszip`) | File `.c3p` Construct 3 adalah arsip ZIP berisi file JSON (`project.c3proj`, `eventSheets/*.json`, `layouts/*.json`, `objectTypes/*.json`, `scripts/*.js`). |
| **Dynamic Preview** | **Playwright** (Chromium Headless) | Mendukung WebGL/Canvas 2D Construct 3, mampu menangkap `console.error`, `pageerror`, mengukur waktu muat, mengirim input keyboard/mouse otomatis, dan mengambil screenshot multi-tahap. |
| **AI Grader (Multimodal)** | **Gemini 2.5 Flash / Pro** (Structured Output JSON) | Dapat membaca gambar screenshot game sekaligus metrik JSON terstruktur & rubrik, lalu mengeluarkan nilai per aspek dalam skema JSON yang konsisten. |
| **Batch / Queue (Skala Sekolah)** | Python / Node Worker + Redis / SQLite | Untuk menilai 30–100+ karya peserta UKK secara paralel tanpa memblokir browser/API. |
| **Human-in-the-Loop UI** | Web Dashboard (HTML/JS + REST API) | Guru/Asesor tetap memegang kendali akhir: melihat bukti kode + screenshot, menyesuaikan skor jika perlu, lalu export rekap nilai. |

---

## 3. Metode Penilaian yang Direkomendasikan

### A. Rubric-Grounded Scoring (Skoring Berbasis Rubrik)
Rubrik UKK dipecah menjadi kriteria atomik dengan:
- `id`, `name`, `category` (`static`, `preview`, `hybrid`)
- `max_score` dan `weight`
- `levels`: deskripsi jelas untuk tiap rentang skor (mis. Kurang / Cukup / Baik / Sangat Baik)
- `required_signals`: indikator teknis yang dicek otomatis (mis. minimal 2 layout, adanya behavior `Platform`/`8Direction`, penggunaan `Function` atau `Group`, tidak ada `console.error`).

### B. Multi-Stage Gameplay Probe (Untuk Link Preview)
Saat Playwright membuka link game:
1. **Boot Check (0–3s)**: Cek status HTTP, apakah `<canvas>` ter-render (`width > 0`, `height > 0`), catat error konsol/network. Ambil `screenshot_01_start.png`.
2. **Start Interaction**: Klik tengah layar / tombol Start dan tekan `Enter` / `Space`. Tunggu 1.5s, ambil `screenshot_02_after_start.png`.
3. **Movement & Action Probe**: Simulasikan `ArrowRight`, `ArrowLeft`, `Space` (lompat/tembak) dalam interval singkat, lalu bandingkan frame (`canvas` pixel diff / visual change) untuk memastikan game merespons input. Ambil `screenshot_03_gameplay.png`.

### C. Deterministic + AI Hybrid (Mengurangi Halusinasi AI)
- Aspek yang **objektif** (jumlah layout, ada/tidaknya error JS, adanya audio/font/behavior, jumlah event/group) dihitung secara deterministik oleh **Static Analyzer** & **Preview Inspector**.
- AI menerima **ringkasan bukti terstruktur + screenshot** dan diminta memberikan skor + justifikasi yang **wajib mengutip bukti spesifik** (nama Event Sheet, nama Layout, jumlah error, atau kondisi visual pada screenshot).
- Jika API AI tidak tersedia, sistem menyediakan **Heuristic Fallback Grader** berbasis aturan rubrik.

### D. Pemeriksaan Integritas (Anti-Plagiarisme Dasar)
- Menghitung *fingerprint* struktur project (daftar object types, event sheet names, script hash, `project.c3proj` unique ID / author metadata) untuk mendeteksi jika dua peserta mengumpulkan file `.c3p` yang identik.
