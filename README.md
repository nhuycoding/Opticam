# OptiCam-Retail

[![Engine](https://img.shields.io/badge/Solver-kpi__hybrid%20(TS%20%2B%20Python%200.00e%2B00%20parity)-1f6feb)](#-abstract-for-quick-understanding)
[![Scale](https://img.shields.io/badge/Scale-50%E2%80%932%2C000%20m%C2%B2%20%7C%20K%3D1..100%2B%20cams-2ea043)](#-abstract-for-quick-understanding)
[![MILP Gap](https://img.shields.io/badge/MILP%20Optimality-99.19%25%20Dev%20%7C%2098.82%25%20Held--Out-8957e5)](paper_evaluation_2026-11-26/APPLIED_ENGINEERING_PAPER.md)

## Executive Abstract (Quick Understanding)

**OptiCam-Retail** is an applied-engineering 2.5D/3D CAD studio and combinatorial optimization engine for **minimum-Capex, occlusion-aware retail CCTV placement**. Standard academic camera solvers treat floor space as uniformly flat `2D` polygons (`0 m`), ignore waist-high (`1.0–1.45 m`) gondola self-occlusion of merchandise, and fail strict point-of-sale (**POS**) Pixel-Per-Meter (**PPM**) targets under tight camera budgets.

OptiCam-Retail resolves all three failures through a deterministic **Two-Stage KPI-Aware Greedy + Hinge Local Search (`kpi_hybrid`)** paired with **Shared-XY Dual-Height Ray-AABB projection** (`1.6 m` face identification + `1.0 m` merchandise reachability), **6-axis CRAVED theft-risk modeling**, and **`K >= 4` spatial dispersion + optical-class bucketing** scaling from **`50 m²` single-room kiosks (`3–4` cameras)** up to **`2,000 m²` supermarkets (`100+` cameras)**.

```mermaid
flowchart LR
    A["Floor Plan & Fixtures<br/>(24 Templates, 3-80 m, 16 CRAVED Goods)"] --> B["Continuous Risk Field<br/>W in [1, 5] + Tier Aggregation"]
    B --> C["Bounded Ray-AABB Pool<br/>1.6m Face + 1.0m Hand Shared-XY"]
    C --> D["Two-Stage kpi_hybrid + Swap<br/>K >= 4 Spread + 3 Compulsory KPI Gates"]
    D --> E["Live Studio Output<br/>DORI Heatmap, 3D Walk/Freecam, Camera Schedule"]
```

| Core Verified Result | Benchmark Cohort | Measured Outcome |
|---|---|---|
| **Exact MILP Optimality** | `51` HiGHS MILP instances (`Dev-7`, `Held-Out-15`) | **`99.19%`** (`Dev`) & **`98.82%`** (`Held-Out`) of exact global bounds (**`399–672x` faster**) |
| **Literature Dominance** | `N = 50` unseen stores vs `[2, 4, 5, 6]` | **`50–0–0` sweep** over `Erdem-06`, `Kim-19`, `Aziz-24`, `Wang-13` ($p_{\text{Holm}} < 10^{-6}$, $r = 1.0$) |
| **3-Gate KPI Pass Rate (`v2`)** | `23` unique built-in layouts (`Red >= 95%`, `Yel >= 80%`, `Hand >= 80%`) | **`91.3%` (`21/23`) All-3-KPI** (`95.7%` RY, **`-65.1%` Head-Only blind gaps** vs face-only) |
| **Multi-Scale Unseen Validation** | `5 × 50 = 250` unseen (`50–2,240 m²`) + `5 × 24 = 120` perturbed | `Hand` **`+1.79 pp` / `+2.28 pp`** ($p_{\text{Holm}} < 10^{-6}$); **`100% (30/30)`** on `600–2,240 m²` mega-stores |
| **High-`K` Supermarket Stress Test** | `EXP 24` (`56 × 40 m`, `2,000 m²`, `K = 100` cams) | **`100` unique cams** (`80` ceiling + `20` wall, `min pair = 2.11 m`, `98.8%` Red) in **`1,059 ms`** |

> **Tóm tắt tiếng Việt:** **OptiCam-Retail** là ứng dụng web dựng mặt bằng cửa hàng 2.5D/3D (React / Konva / Three.js) và bộ tối ưu CCTV `kpi_hybrid` (TypeScript Web Worker + FastAPI Python đồng bộ `0.00e+00`) theo chuẩn **IEC 62676-4 (PPM / DORI)** và mô hình rủi ro trộm cắp **CRAVED**. Phiên bản `v2` mở rộng lên **24 mẫu cửa hàng** (tới `2,000 m²`), ngân sách **không giới hạn `K = 1..100+` camera**, ngưỡng KPI **bắt buộc `Tầm tay 1.0 m ≥ 80%`**, chế độ **Đi bộ (`Walk`) / `Freecam` 3D**, và bộ chứng minh khoa học cấp bài báo tại [APPLIED_ENGINEERING_PAPER.md](paper_evaluation_2026-11-26/APPLIED_ENGINEERING_PAPER.md).  
> *(Xem nhanh giải thích mọi thuật ngữ kỹ thuật tại [GLOSSARY.md](GLOSSARY.md).)*

---

## Bắt đầu nhanh

Yêu cầu: Node.js 22.12+ (Vite 8), npm và Python 3.10+.

### Chạy bằng cách nhấp đúp trên macOS

Mở thư mục dự án trong **Finder**, nhấp đúp **`start-web.command`**. File tự chuẩn bị thư viện, chạy backend/frontend và mở <http://localhost:3000> khi cả hai đã sẵn sàng. Lần đầu cần Internet để tải thư viện. Giữ cửa sổ Terminal vừa mở khi sử dụng; nhấn **Control+C** trong cửa sổ đó để dừng cả hai server.

### Chạy bằng một cú nhấp trên Windows

Nhấp đúp **`start-web.bat`** tại thư mục gốc dự án. File tự tạo môi trường Python riêng trong `backend/.venv`, cài thư viện backend, cài thư viện frontend nếu chưa có, khởi động cả hai server và tự mở <http://localhost:3000> trong trình duyệt. Giữ hai cửa sổ **OptiCam - Backend** và **OptiCam - Frontend** mở khi sử dụng; đóng cả hai để dừng web.

### Chạy thủ công

Mở hai terminal PowerShell tại thư mục gốc dự án (chứa `backend`, `frontend` và `data_samples`).

**Terminal 1 — backend**
```powershell
Set-Location .\backend
python -m pip install -r requirements-dev.txt
python -m uvicorn main:app --reload --port 8000
```

**Terminal 2 — frontend**
```powershell
Set-Location .\frontend
npm.cmd ci
npm.cmd run dev
```

Mở giao diện tại <http://localhost:3000>. Tài liệu API tương tác ở <http://localhost:8000/docs>; kiểm tra backend tại <http://localhost:8000/api/v1/health>. Hướng dẫn thao tác đầy đủ: [docs/USER_GUIDE.md](docs/USER_GUIDE.md).

---

## Kiểm thử & Tái lập khoa học

```powershell
# Build & Core Verification Suites
cd .\frontend
npm.cmd run build
.\node_modules\.bin\vitest.cmd run src/core/retail-layouts.test.ts src/core/optics.test.ts src/core/robustness.test.ts src/App.test.tsx src/core/optimizer.test.ts
cd ..
.\backend\.venv\Scripts\python.exe -m pytest backend\tests -q

# Reproducible v2 Paper Benchmark & Coarse-to-Fine Threshold Proofs
.\backend\.venv\Scripts\python.exe paper_evaluation_2026-11-26\scripts\run_v2_comprehensive_validation.py
.\backend\.venv\Scripts\python.exe paper_evaluation_2026-11-26\scripts\run_v2_coarse_to_fine_thresholds.py
```

---

## Tài liệu

- **[Bài báo Kỹ thuật Ứng dụng hoàn chỉnh (`v2`)](paper_evaluation_2026-11-26/APPLIED_ENGINEERING_PAPER.md)** — tài liệu tổng hợp cấp bài báo khoa học: định nghĩa bài toán, công thức toán học, kiến trúc song song WebGL/TS/Python, chứng minh ngưỡng `0→10→…→100%` + `1%`, HiGHS MILP, Roache GCI, Sobol, đối chứng 5 bài báo (`N=50`), thử nghiệm `5×24` + `5×50` tới `2,240 m²` / `K=100` và toàn bộ trích dẫn `[1]–[15]`.
- [Tổng quan toàn dự án (Project Overview)](PROJECT_OVERVIEW.md) — kiến trúc `v2`, `kpi_hybrid` + `DUAL_HEIGHT_SCORING`, `13` loại nội thất CRAVED, danh sách **24 mặt bằng mẫu (`23` kiến trúc)** và tóm tắt thực nghiệm.
- [Báo cáo Nghiên cứu Phase 1–5 (`v2`)](paper_evaluation_2026-11-26/COMPREHENSIVE_EVALUATION_OVERVIEW.md) — số liệu chi tiết toàn bộ Phase 1–5 (`2026-11-26` → `2026-11-30`).
- [Tóm tắt trình bày (Khách hàng / Giảng viên)](paper_evaluation_2026-11-26/PRESENTATION_ABSTRACT.md) — bản giải thích [cho khách hàng](paper_evaluation_2026-11-26/ABSTRACT_CUSTOMER.md) và [cho giảng viên hướng dẫn](paper_evaluation_2026-11-26/ABSTRACT_PROFESSOR.md).
- [Từ điển thuật ngữ kỹ thuật (Glossary)](GLOSSARY.md) — giải thích dễ hiểu mọi thuật ngữ (`PPM`, `DORI`, `CRAVED`, `Ray-AABB`, `kpi_hybrid`, `MILP`, `TOST`, `Kneedle`).
- [Tài liệu trích dẫn (References)](REFERENCES.md) — chuẩn IEC 62676-4 và danh mục 15 tài liệu học thuật / ngành bán lẻ.
- [Hướng dẫn người dùng](docs/USER_GUIDE.md) | [Kiến trúc dự án](docs/ARCHITECTURE.md) | [Mô hình & công thức](docs/FORMULAS.md) | [Hợp đồng API](docs/API_CONTRACT.md)

---

## Cấu trúc cấp cao

```text
backend/                    FastAPI, pure Python kpi_hybrid optimizer (0.00e+00 parity with TS)
data_samples/               24 store layout JSON templates (23 unique geometries: 50 m² to 2,000 m² EXP 24)
docs/                       User guide, architecture, mathematical formulas, API contract, research notes
frontend/                   React 18 / Konva 2.5D, Three.js 3D (Orbit/Walk/Freecam/POV), Vitest suites
legacy_pygame/              Legacy Pygame prototype (reference only)
paper_evaluation_2026-11-26/ Complete Phase 1-5 scientific evaluation, HiGHS MILP, v2 proofs & APPLIED_ENGINEERING_PAPER.md
results/                    Generated experiment CSV outputs
scripts/                    Sample layout generation utilities
```

---

## Trạng thái và giới hạn (`v2`)

- **Quy trình 2 bước (`Mặt bằng` → `Kết quả`) & Studio mở rộng (`3–80 m`, `K >= 1..100+`):**
  - **24 mẫu cửa hàng tích hợp (`23` kiến trúc riêng biệt):** gồm `3` mẫu cơ sở quốc tế (`50–75 m²`), `VN 01–VN 15` (`60–108 m²`), `VN 19` (`96.4 m²`), `CS 20–21` (`223.3 m²` & `105.7 m²`), `TT 22` (`50.1 m²`), `CS 23` (`58.5 m²`) và **`EXP 24 · Đại Siêu Thị 2,000 m²` (`56 × 40 m`, `133` vật thể, `22` người, `20–100` camera)**.
  - **Tự tạo mặt bằng, vẽ tường bao & dựng vách ngăn:** `CustomLayoutModal` (`Chữ nhật`, `Chữ L`, `Vát góc`, `Hình thang` hoặc chấm đỉnh đa giác), `rotateLayout90()`, công cụ **Dựng vách (`W`)**, và kích thước phòng mở rộng **`3–80 m`** (`MAX_CELLS = 12,000` cảnh báo mật độ lưới).
  - **13 loại nội thất chuyên dụng & 16 nhóm hàng CRAVED xếp lớp (`ShelfTierFolders`):** `wall-shelf`, `gondola`, `endcap`, `promo-island`, `checkout-rack`, `locked-cabinet`, `locker`, `fridge`, `freezer`, `food-counter`, `seating`, `partition`, `column` cùng ghost preview, S/M/L, và **16 danh mục hàng CRAVED** (`R² = 0.9941` so với 6 trục `(C, R, A, V, E, D)`).
- **Thuật toán `kpi_hybrid` (`v2`), Ngưỡng tầm tay bắt buộc & Quy mô `100+` camera:**
  - **Loại bỏ giới hạn 20 camera:** Cho phép nhập **bất kỳ số camera nguyên `K >= 1`**; đối với `K >= 4`, kích hoạt **gom nhóm quang học (`fov/30°`, `range/5 m`)**, **sàn pool `min(2000, max(240, 5K))`**, **ngân sách `2,400,000` ô-ứng-viên**, **bước góc lệch pha bàn cờ** và **phân tán không gian** chống chồng lấn góc phòng.
  - **Kiểm tra 2 cao độ `v2` (`DUAL_HEIGHT_SCORING`) + Khóa chuẩn `Tầm tay ≥ 80%`:** Sử dụng chia sẻ trọng số đối xứng `redFaceShare = 0.65`, `yellowFaceShare = 0.65`, `lambdaHand = 0.85`, `lambdaHeadOnly = 0.35`, `lambdaRed = 2.0`, `lambdaYel = 1.0`, và `aisleAnchors` trên lối kệ khi bật `dualHeight`. Chế độ giảm số camera (`minimumCamerasForTargets`) **bắt buộc đạt đồng thời 3 cổng KPI** (`Đỏ ≥ 95%`, `Vàng ≥ 80%`, `Tầm tay 1.0 m ≥ 80%`).
- **Chế độ 3D (`Orbit` / `Walk` / `Freecam` / `POV` & Shader `DataTexture` `256` camera):**
  - Hỗ trợ chế độ **Đi bộ (`Walk`, cao độ mắt `1.65 m`, trượt tường & kệ)**, **`Freecam`**, và **Vùng quan sát 3D** dùng `DataTexture` 10 cột (hỗ trợ tối đa `256` camera) trên bản đồ độ sâu WebGL HDR.
- **Giới hạn đã biết:** Chưa mô phỏng méo thấu kính phi tuyến, thiếu sáng/ngược sáng, nén video H.264/H.265, góc quay đầu người hay người di chuyển động; người tĩnh tham gia che khuất trong atlas 3D nhưng chưa làm vật cản cứng trong hàm mục tiêu 2D. Chi tiết xem [APPLIED_ENGINEERING_PAPER.md](paper_evaluation_2026-11-26/APPLIED_ENGINEERING_PAPER.md).
