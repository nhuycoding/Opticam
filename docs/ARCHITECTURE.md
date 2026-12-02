# Kiến trúc và cấu trúc dự án

> **Tóm tắt nhanh:** OptiCam chia làm **2 phần song song**: **Frontend** (React + Konva 2.5D + Three.js 3D + Web Worker chạy offline) và **Backend** (FastAPI Python). Cả hai dùng chung một mô hình toán học (`0.00e+00` sai số) — nếu Backend tắt hoặc quá 15 giây, trình duyệt tự động chạy tiếp trên Web Worker mà không gián đoạn người dùng.  
> *(Giải thích thuật ngữ kiến trúc & thuật toán xem tại [GLOSSARY.md](../GLOSSARY.md).)*

## Cây thư mục

```text
opticam/
├── backend/
│   ├── main.py                 # FastAPI, schema request/response, API routes
│   ├── greedy_optimizer.py     # Greedy + Local Search, 3D PPM/FOV/line-of-sight
│   ├── requirements.txt        # Runtime dependencies
│   ├── requirements-dev.txt    # Test dependencies
│   └── tests/test_api.py       # API và optimizer tests
├── data_samples/               # 34 layout mẫu (28 m² – 10.000 m², 1–5 tầng)
├── docs/                       # User guide, architecture, formula, API, research
├── frontend/
│   ├── experiments/run.ts       # E1/E2/E3 thực nghiệm tái lập
│   ├── public/models/           # Model GLB CC0 Quaternius: cashier, shopper-1..3, chair, couch, table-round
│   ├── src/
│   │   ├── App.tsx              # Trạng thái ứng dụng, TutorialModal, CustomLayoutModal, PresetPickerModal, vẽ tường & đa tầng
│   │   ├── components/          # Inspector, CameraSchedule, ShelfTierFolders, PresetPickerModal, SmoothLoadingOverlay, OptVisualizerHud, SpotlightOverlay, TutorialModal, CustomLayoutModal, StudioSelect, Scorecard, BomModal, canvas/, three/
│   │   ├── core/                # optics, optimizer, fixtures, craved, person, floors, geometry, footprint, eval.worker, asyncEval, IO, BOM, API
│   │   ├── data/presets.ts      # Đọc 34 preset JSON từ ../data_samples
│   │   └── types.ts             # Layout, Camera, Obstacle, Fixture, Person, RoomZone, ShelfTier, Score
│   ├── package.json
│   └── vite.config.ts           # Dev server :3000, proxy /api → :8000
├── legacy_pygame/               # Prototype cũ chỉ để tham khảo
├── results/                     # Kết quả CSV/Markdown của experiments
├── scripts/gen_samples.py       # Sinh lại JSON mẫu từ preset Pygame
└── README.md
```

`frontend/node_modules`, `frontend/dist`, Python virtualenv và cache test là file phát sinh;
được bỏ qua bởi `.gitignore`, không phải source để chỉnh tay.

## Trách nhiệm các module

### Frontend

- `App.tsx`: điều phối quy trình 2 bước (`Mặt bằng` → `Kết quả`), đa tầng (`1–10` tầng qua `core/floors.ts`), tour tương tác 6 bước (`TutorialModal` qua `?` / `opticam.tutorial.dismissed`), chọn 34 mẫu mặt bằng (`PresetPickerModal`), tạo layout tùy chỉnh (`CustomLayoutModal` + chế độ tự chấm đỉnh tường bao `polygon`), công cụ dựng vách ngăn `W` (`wall`), hộp thoại xác nhận trong ứng dụng (`pendingLayout`, `pendingConfirm`), chế độ đặt nội thất theo con trỏ (`PlacementDraft`), bố cục sidebar thiết lập `396 px` (`432 px` wide / `348 px` narrow) và so sánh trước/sau.
- `components/canvas/`: ghép các Konva layer (`OptiCamCanvas.tsx`, `BaseGridLayer.tsx`, `HeatmapLayer.tsx`, `ObstacleNode.tsx`, `FixtureArt.tsx`, `CameraNode.tsx`, `FovCone.tsx`, `PersonNode.tsx`); dùng `createHoverBus` (`useSyncExternalStore`) tách riêng `HoverCanvasLayer` & `HoverTooltipOverlay` để di chuột không render lại toàn `Stage`, giới hạn overscan canvas (`bufX <= 220`, `bufY <= 180`), cache `floorPolygon` cho `FovCone` và tính trước ô viền `boundarySubCells` kèm lọc AABB trong `HeatmapLayer`.
- `components/CameraSchedule.tsx`, `SmoothLoadingOverlay.tsx` & `OptVisualizerHud.tsx`: danh sách camera thu gọn (`190 px` ↔ `46 px`), overlay tiến trình 60fps tách state (`rAF` + GPU `scaleX`), và HUD minh họa quá trình tối ưu từng bước.
- `components/ShelfTierFolders.tsx`: giao diện folder xếp lớp theo từng tầng kệ (`zMin–zMax`), gán nhóm hàng từ `GOODS_CATALOG` và cảnh báo tầng `≤ 1.0 m`.
- `components/SpotlightOverlay.tsx`, `TutorialModal.tsx`, `PresetPickerModal.tsx` & `CustomLayoutModal.tsx`: overlay cắt vùng spotlight (`clip-path: polygon(evenodd, ...)`), thẻ hướng dẫn 6 bước (`01`–`06`), trình lọc & xem trước SVG 34 preset (`Nhỏ ≤80 m²`, `Vừa 81–999 m²`, `Đại siêu thị ≥1.000 m²`), và trình tạo mặt bằng mới (`Chữ nhật`, `Chữ L`, `Vát góc`, `Hình thang`, `Tự vẽ tường bao`, `Xoay 90°`) kèm tour 3 bước riêng.
- `components/StudioSelect.tsx`: dropdown popover & segmented-pills thay thế `<select>` hệ điều hành trong thanh dự án, Inspector, cài đặt tối ưu và 3D.
- `core/fixtures.ts`, `core/craved.ts`, `core/person.ts` & `core/floors.ts`: catalog **19 loại nội thất chuyên dụng** (`21` mục gồm `pos`/`entrance`), preset **S / M / L**, **16 nhóm hàng CRAVED** 6 trục tự động tổng hợp `riskCategory`/`riskWmax`, quy tắc đặt người (`MAX_PEOPLE = 250` người/tầng, hỗ trợ ghế ngồi `isSeatableFixture` và giữ `role: 'cashier' | 'shopper'` trong `core/io.ts`), và ghép tầng / cầu thang liên thông.
- `core/optics.ts`: phân vùng rủi ro, `dualPpmAt()` chia sẻ chung phép cắt 2D cho mặt (`1.6 m`) và tầm tay (`1.0 m`), mô hình phân bậc `DUAL_HEIGHT_SCORING` (`redFaceShare = 0.65`, `yellowFaceShare = 0.65`, lọc khe hẹp `< 0.56 m` / hốc kín `< 4 m²`), tính `handCoverage` (`>= 62.5 PPM`), `headOnlyCells`/`headOnlyPct`, DORI và Scorecard.
- `core/optimizer.ts`: sinh tập ứng viên tường/trần/lối đi (`aisleAnchors`) có giới hạn (`1.5M` cho `K < 4`, mở rộng `2.4M` kèm bucketing profile, checkerboard stagger và spatial dispersion cho `K >= 4..100+`), mặc định **`kpi_hybrid`** (Two-Stage KPI-Aware Greedy + Hinge Local Search với `lambdaHand = 0.85`, `lambdaHeadOnly = 0.35`), chế độ `dualHeight`, và `minimumCamerasForTargets()` giải độc lập theo từng `K` đáp ứng đồng thời `Đỏ ≥ 95%`, `Vàng ≥ 80%`, `Tầm tay ≥ 80%`.
- `core/asyncEval.ts`, `core/eval.worker.ts`, `core/localSolver.ts` và `core/optimizer.worker.ts`: tính heatmap DORI/rủi ro và chạy thuật toán tối ưu bất đồng bộ trên Web Worker.
- `components/PlanningSettings.tsx`, `NumberField.tsx` & `CameraCountOptimizer.tsx`: chọn nhanh cỡ mặt bằng (`5×12`, `8×8`, `10×6`, `12×8`), nút **`Xoay 90° (R↔D)`**, chỉnh kích thước phòng (`3–150 m`, `MAX_CELLS = 12,000`)/lưới/chiều cao trần, phạm vi lắp (`Tường + trần` / `Chỉ tường` / `Chỉ trần`), bật/tắt **`Chống khuất tầm tay (1.0 m)`** và ngân sách camera `K = 1..999`; `NumberField` commit giá trị trực tiếp khi đang nhập.
- `components/three/`: `Store3D.tsx`, `StoreScene.tsx`, `Fixtures3D.tsx` (kệ, tủ lạnh, cửa riêng tư + wall header tự động, gộp `FloorShelfPriceTags3D` toàn tầng, siết `castShadow`), `ShelfProducts3D.tsx` (`FloorShelfProducts3D` gộp 5 draw call/tầng + culling hàng sau + lọ `LatheGeometry`), `PersonGlbModel3D.tsx` + `PersonProps3D.tsx` + `PersonModel3D.tsx` (nhân vật `.glb` có xương ngón tay/tay cầm prop, cache grip & giảm nhịp frame ở xa `> 14 m`), `StaticGlbModel3D.tsx` (`chair`/`couch`/`table-round`), `renderPool.ts`, `visibilityEngine.ts` (LOD/frustum/occlusion culling, `high.maxAisleLights = 2`), `N8AO halfRes` + `Bloom` `levels={3}`, camera gắn tường/trần và kéo vật thể 3D.
- `three/CameraImageEffect.tsx`, `ObservationMaterials.ts` và `cameraVisibility.ts`:
  atlas độ sâu theo camera (tối đa `256` camera), kiểm tra bề mặt nhìn thấy gắn vào hình học, pixel theo PPM.
  Atlas cập nhật khi camera/nội thất/người/trần thay đổi, tái sử dụng khi xoay tổng thể.
  Trần hiện trong POV, ẩn tổng thể và vẫn hiện trong lượt dựng atlas.
- `core/api.ts`: chuyển layout/ma trận thành payload, gửi `POST /api/v1/optimize`,
  chuẩn hóa response/diagnostics; timeout 15 giây hoặc lỗi sẽ fallback sang optimizer client.
- `core/io.ts`: chuẩn hóa layout cũ/mới, tải file, export/parse bundle JSON.
- `core/bom.ts`: Bảng thông số lắp đặt camera (Technical Camera Schedule) và xuất CSV.
- `core/editor.ts`: thêm/xóa/resize vật cản, resize phòng, `rotateLayout90()` (tự động xoay 90° cùng chiều kim đồng hồ toàn bộ tường bao, đa giác, nội thất, camera, nét cọ, lối đi và người), `buildWallObstacle()` (dựng vách ngăn giữa 2 điểm) và `buildCustomLayout()` (sinh mặt bằng từ 4 dáng chuẩn + gói khởi tạo).

### Backend

- `main.py`: FastAPI app, validation Pydantic (`0 < widthM, heightM <= 150`, `cameraBudgetK >= 1`, `algorithm` mặc định `kpi_hybrid`, `dualHeight: bool = False`), route, lưu file, xuất BOM/bundle (chấp nhận trường `fixture`, `tiers`, `floors`, `people`).
- `greedy_optimizer.py`: biên dịch trước vật cản/lượng giác, lối tắt đa giác lồi, đánh giá thưa theo tuple `nz_dual`, hỗ trợ `greedy`/`hybrid`/`kpi_hybrid` (`lambda_hand`, `lambda_ho`, spatial spread) và chấm điểm phân bậc 2 cao độ `DUAL_HEIGHT_SCORING`.
- `tests/test_api.py`, `test_ceiling_optimizer.py`, `test_retail_layouts.py`: bộ test kiểm tra API, đối chứng parity TS–Python (gồm `kpi_hybrid` và `dual_height`), trần nhà và các mẫu bán lẻ.
- `storage/layouts/`: mặc định lưu layout qua API; thư mục được tạo khi có request Save.

## Luồng dữ liệu chính

```text
JSON mẫu ──> presets.ts ──> App/Layout ──> buildZones ──> evaluate ──> Canvas/Scorecard
                                  │
                                  ├── Auto-Optimize ──> toApiPayload ──> FastAPI Greedy/Hybrid
                                  │                           └── timeout/lỗi ──> Web Worker Greedy/Hybrid
                                  ├── Export JSON/PNG ──> tải về trên trình duyệt
                                  └── Bảng thông số lắp đặt ──> buildCameraSchedule ──> bảng / CSV trên trình duyệt
```

Backend cũng cung cấp Save/Load, Technical Camera Schedule JSON/CSV/XLSX và project bundle endpoints. Những route
này chưa được gọi từ các nút UI; xem [API_CONTRACT.md](API_CONTRACT.md) để biết request.

## Thành phần phụ thuộc và chạy

- Frontend: React, TypeScript, react-konva/Konva, Three.js/React Three Fiber, Vite, Vitest.
- Backend: FastAPI, Pydantic v1, Uvicorn, openpyxl, python-multipart.
- Vite chạy ở cổng 3000 và proxy `/api` sang `http://localhost:8000`.
- Lệnh chạy, build, test: [README.md](../README.md).


## Mô hình dùng chung và giới hạn

`Layout.ceilingHeight` mặc định 3,2 m, giới hạn 2,4–6 m. `Camera.mount` thiếu được hiểu
là `wall`; camera trần có `ceilingDrop` mặc định 0,15 m, phạm vi 0,15–1 m và cao độ
`ceilingHeight - ceilingDrop` (ít nhất 1,8 m). Camera tường chừa 0,3 m dưới trần.
`Layout.optimization` lưu `algorithm: greedy|hybrid|kpi_hybrid`, `mounts: wall|mixed|ceiling`
và `dualHeight: boolean`; project JSON, API và undo/redo giữ các thuộc tính này (cùng
`fixture` và `tiers` của kệ/nội thất).

Phân tích heatmap và tối ưu lấy mẫu mục tiêu trên một mặt phẳng độ cao, xét pan/tilt,
FOV ngang/dọc, khoảng cách 3D và vật cản dạng thể tích hộp. Người tĩnh và hàng hóa chi tiết
tham gia hình ảnh/che khuất shader 3D nhưng chưa tham gia hàm mục tiêu lưới. Hướng mặt,
ánh sáng và nén video chưa được mô hình hóa.

Greedy và Hybrid dùng cùng tập ứng viên hữu hạn; Hybrid chỉ nhận thay camera tăng điểm
DORI và giới hạn ba lượt. Giới hạn 1.500.000 giá trị ứng viên–ô trên các profile khác nhau
giữ mức tính toán hữu hạn, có thể làm lấy mẫu vị trí thưa hơn. Kết quả không kèm chứng
nhận tối ưu toàn cục. Bộ đo tám preset với K=3 lưu ở
[results/ceiling-optimization.csv](../results/ceiling-optimization.csv).
