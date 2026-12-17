# OptiCam Studio

**OptiCam Studio** is an interactive 2.5D and 3D retail CCTV planning tool that helps you design store layouts, place shelves and checkout counters, and automatically find the best camera positions with minimal blind spots.

Instead of guessing where to mount cameras, OptiCam checks what each camera can actually see—accounting for shelves, walls, ceiling mounts, and both **face height (`1.6 m`)** and **hand/shelf-reach height (`1.0 m`)**—so you get clear coverage where it matters most.

---

## Key Features

- **34 Ready-to-Use Store Templates + Custom Builder:** Start from 34 built-in retail templates (`28 m²` mini-marts up to `10,000 m²` hypermarkets, including 2-floor and 5-floor stores) via `PresetPickerModal`, or draw your own rectangular or custom polygon store (`3–150 m`, up to `10` floors) with interior walls.
- **2.5D & 3D Synchronized Editing:** Arrange 21 obstacle/fixture types (19 interior fixture subtypes plus POS counters and doors), rigged `.glb` shoppers/cashiers (up to `250` people per floor) and furniture directly in 2.5D or live 3D.
- **Walk, Freecam & Camera POV in 3D:** Walk through your store at eye level (`1.65 m`), fly freely in 6-DoF freecam, or preview the exact view from any camera lens across floors.
- **Smart Camera Optimization:** Automatically place a custom number of cameras (`1–100+`, up to `999`) or click **Minimize Cameras** to find the smallest camera count that meets coverage targets for checkout counters, entrances, and aisles.
- **Live Coverage Heatmaps:** See image-clarity zones (Identification, Recognition, Observation, Detection) in both 2.5D and 3D, plus diagonal hatch warnings where shelves block low-height (`1.0 m`) visibility.
- **Risk & Merchandise Prioritization:** Assign product categories to shelf tiers or paint priority zones on the floor plan so high-value items get the sharpest camera coverage.
- **Technical Camera Schedule & Exports:** Export a complete camera installation schedule (ID, model, wall/ceiling mount, `(X, Y, Z)` coordinates, `Pan°`/`Tilt°`, `FOV°`, resolution, range, and KPI summary) to **CSV / Excel**, save **PNG** snapshots, or export/import **JSON** project files.

---

## Quick Start

**Requirements:** Node.js `22.12+`, npm, and Python `3.10+`.

### One-Click Launch on Windows
Double-click **`start-web.bat`** in the project root. It automatically sets up the Python virtual environment (`backend/.venv`), installs dependencies if needed, starts both servers, and opens <http://localhost:3000> in your browser. Keep both terminal windows open while using the app; close them to stop.

### One-Click Launch on macOS
Double-click **`start-web.command`** in Finder. It prepares dependencies, starts both backend and frontend servers, and opens <http://localhost:3000>. Press **Control+C** in the Terminal window to stop.

### Manual Setup

Open two terminals in the project root:

**Terminal 1 — Backend (FastAPI)**
```powershell
Set-Location .\backend
python -m pip install -r requirements-dev.txt
python -m uvicorn main:app --reload --port 8000
```

**Terminal 2 — Frontend (Vite + React)**
```powershell
Set-Location .\frontend
npm.cmd ci
npm.cmd run dev
```

Open <http://localhost:3000> in your browser. Interactive API docs are available at <http://localhost:8000/docs> (health check: <http://localhost:8000/api/v1/health>).

---

## Running Tests

```powershell
# Frontend build & test suite
Set-Location .\frontend
npm.cmd run build
.\node_modules\.bin\vitest.cmd run
Set-Location ..

# Backend test suite
.\backend\.venv\Scripts\python.exe -m pytest backend\tests -q
```

---

## Project Structure

```text
frontend/                   React 18, Konva 2.5D editor, Three.js 3D viewer (.glb models), Web Worker optimizer
backend/                    FastAPI server, Python optimizer, CSV/XLSX schedule export
data_samples/               34 built-in store layout templates (28 m² to 10,000 m², single- & multi-floor)
docs/                       Feature reference, user guide, architecture, formulas, and API docs
paper_evaluation_2026-11-26/ Benchmark datasets and validation scripts
results/                    Generated experiment outputs
scripts/                    Sample layout generation utilities
```

---

## Documentation

- **[Complete Feature & Button Reference](docs/FEATURES.md)** — every feature, tool, button, shortcut, and export option explained.
- **[User Guide](docs/USER_GUIDE.md)** — step-by-step walkthrough of how to use OptiCam Studio.
- **[Glossary](GLOSSARY.md)** — plain-English explanations of terms like DORI, PPM, and CRAVED.
- **[Project Overview](PROJECT_OVERVIEW.md)** — technical overview and system summary.
- **[Architecture](docs/ARCHITECTURE.md)** | **[Formulas](docs/FORMULAS.md)** | **[API Contract](docs/API_CONTRACT.md)**
