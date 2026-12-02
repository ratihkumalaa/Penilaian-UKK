# UKK AI Assessment System — Construct 3

Prototipe sistem penilaian otomatis Uji Kompetensi Keahlian (UKK) untuk game berbasis **Construct 3**, menggabungkan:
1. **Static Analyzer (`.c3p` / folder project)** — membaca `project.c3proj`, `layouts/*.json`, `eventSheets/*.json`, `objectTypes/*.json`, `scripts/`, dan aset audio.
2. **Playable Preview Inspector** — membuka link game HTML5 dengan **Playwright** (headless Chromium) untuk cek error konsol, rendering `<canvas>`, simulasi input, serta mengambil screenshot multi-tahap (dengan fallback HTTP probe jika Playwright belum terpasang).
3. **Multimodal AI Grader (Gemini API + Heuristic Fallback)** — menilai tiap kriteria pada rubrik UKK dengan kutipan bukti spesifik, plus dukungan *Teacher Override* (Human-in-the-Loop) dan export CSV.

## Cara Menjalankan (Langsung Tanpa Install Library Tambahan)

### 1. Jalankan Web Dashboard Asesor
```powershell
python -m ukk_assessor.cli serve --port 8787
```
Lalu buka `http://127.0.0.1:8787` di browser.

### 2. Penilaian Lewat CLI (Single & Batch)
```powershell
# Single project (mode heuristic offline)
python -m ukk_assessor.cli assess `
  --student-name "Budi Santoso" `
  --student-id "UKK-001" `
  --project data/samples/sample_platformer.c3p `
  --heuristic

# Dengan Gemini Multimodal API
$env:GEMINI_API_KEY="AIza..."
python -m ukk_assessor.cli assess `
  --student-name "Budi Santoso" `
  --student-id "UKK-001" `
  --project data/samples/sample_platformer.c3p `
  --url "https://link-game-peserta.example"
```

## Opsional: Aktifkan Full Browser Preview (Playwright)
```powershell
pip install -r requirements.txt
playwright install chromium
```

## Menjalankan Pengujian
```powershell
python -m unittest discover -s tests -v
```
