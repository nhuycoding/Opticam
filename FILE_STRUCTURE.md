# Cấu trúc file và bản đồ chức năng OptiCam

OptiCam gồm hai nhánh chạy song song: `frontend/` (React, TypeScript, Konva 2.5D, Three.js 3D và Web Worker chạy ngoại tuyến) và `backend/` (FastAPI Python xử lý tối ưu camera, nhập bản vẽ kiến trúc, tái tạo từ nhiều ảnh chụp và xuất hồ sơ). Hai bên dùng chung mô hình tính toán DORI, vùng rủi ro CRAVED và đánh giá hai cao độ (`1.6 m` mặt và `1.0 m` tầm tay).

---

## 1. Cấu trúc thư mục và file (File Structure)

*(Lược bỏ các thư mục phát sinh như `node_modules/`, `.git/`, `.pytest_cache/`, `__pycache__/`, `graphify-out/cache/`.)*

```text
opticam/
├── .agents/
│   ├── rules/graphify.md                 # Quy tắc ưu tiên tra đồ thị tri thức codebase
│   └── workflows/graphify.md             # Quy trình cập nhật graphify
├── .github/
│   └── PULL_REQUEST_TEMPLATE.md          # Mẫu mô tả Pull Request
├── .gitignore
├── GLOSSARY.md                           # Từ điển thuật ngữ kỹ thuật (DORI, PPM, CRAVED, AABB...)
├── PRESET_JSON_SPEC.md                   # Đặc tả schema JSON cho 34 preset và layout đa tầng
├── PROJECT_COMPLETE_GUIDE.md             # Tài liệu tổng hợp toàn dự án từ A-Z
├── PROJECT_OVERVIEW.md                   # Tóm tắt nhanh mục tiêu và luồng xử lý
├── README.md                             # Hướng dẫn cài đặt, chạy dev và kiểm thử
├── REFERENCES.md                         # Tài liệu tham khảo và tiêu chuẩn áp dụng
├── start-web.bat                         # Script khởi chạy nhanh Backend + Frontend trên Windows
├── start-web.command                     # Script khởi chạy nhanh Backend + Frontend trên macOS
│
├── backend/                              # FastAPI Python: API tối ưu, nhập bản vẽ/ảnh, xuất file
│   ├── __init__.py
│   ├── main.py                           # Khởi tạo FastAPI, schema Pydantic, 11 REST API endpoint
│   ├── greedy_optimizer.py               # Bộ giải OptiCamGreedy (greedy, hybrid, kpi_hybrid, dual-height)
│   ├── footprint.py                      # Hình học đa giác sàn, neo tường và kiểm tra polygon hợp lệ
│   ├── requirements.txt                  # Thư viện Python runtime
│   ├── requirements-dev.txt              # Thư viện Python cho kiểm thử
│   ├── importers/                        # 14 module nhập bản vẽ (DXF/PDF/SVG/ảnh) và ảnh chụp thực tế
│   │   ├── __init__.py
│   │   ├── blueprint.py                  # Mặt tiền điều phối nhập DXF, PDF, SVG và ảnh raster
│   │   ├── ingest.py                     # Giải mã ảnh, chọn/xem trước trang PDF, crop ROI, cân thẳng (deskew)
│   │   ├── dxf_parser.py                 # Đọc file DXF, gom cụm tỷ lệ, ghép tường đôi và khép đa giác
│   │   ├── vector_pdf.py                 # Đọc PDF vector/hybrid, tách nét tường, phát hiện cung cửa
│   │   ├── svg_parser.py                 # Đọc SVG an toàn, giải transform/path và tách ảnh nhúng
│   │   ├── raster.py                     # Xử lý bản vẽ raster bằng OpenCV, RapidOCR và CubiCasa5k
│   │   ├── dl_models.py                  # Nạp mô hình PyTorch/Transformers (CubiCasa5k tường, RT-DETRv2 cửa)
│   │   ├── wall_graph.py                 # Dựng đồ thị tường phẳng, tách phòng bằng Shapely polygonize
│   │   ├── vision.py                     # Gọi Gemini Vision 3 pass/enrichment gắn tọa độ, lọc nhiễu, kiểm scale
│   │   ├── scale.py                      # Ước lượng tỷ lệ mét/pixel bằng OCR, RANSAC, diện tích và calibration
│   │   ├── classify.py                   # Phân loại nhãn chữ, loại phòng, cửa và layer CAD (Việt/Anh)
│   │   ├── normalize.py                  # Chuẩn hóa layout về giới hạn 3..150 m, gridM và containment
│   │   └── photos.py                     # Tái tạo layout từ nhiều ảnh chụp cửa hàng (Cloud/Vision + fallback)
│   └── tests/                            # 5 bộ test pytest cho backend
│       ├── test_api.py                   # Test REST API, BOM CSV/JSON/XLSX và bundle
│       ├── test_blueprint_generalization.py # Test hồi quy nhập bản vẽ trên nhiều dạng mặt bằng
│       ├── test_ceiling_optimizer.py     # Test camera gắn trần và hàm tối ưu
│       ├── test_importers.py             # Test parser DXF, PDF, SVG, raster và ảnh chụp
│       └── test_retail_layouts.py        # Test đối chứng parity Python-TS trên các layout bán lẻ
│
├── frontend/                             # Ứng dụng Web Studio (React + TypeScript + Konva + Three.js)
│   ├── index.html                        # Trang HTML gốc
│   ├── package.json                      # Dependencies và scripts (dev, build, preview, test, experiments)
│   ├── package-lock.json
│   ├── tsconfig.json                     # Cấu hình TypeScript
│   ├── vite.config.ts                    # Dev server cổng 3000, proxy /api sang cổng 8000
│   ├── public/models/                    # 7 model 3D .glb (CC0 Quaternius)
│   │   ├── cashier.glb                   # Nhân vật thu ngân có xương khớp
│   │   ├── shopper-1.glb                 # Khách hàng mẫu 1
│   │   ├── shopper-2.glb                 # Khách hàng mẫu 2
│   │   ├── shopper-3.glb                 # Khách hàng mẫu 3
│   │   ├── chair.glb                     # Ghế ngồi tĩnh
│   │   ├── couch.glb                     # Ghế băng/sofa tĩnh
│   │   └── table-round.glb               # Bàn tròn tĩnh
│   ├── experiments/                      # Script thực nghiệm định lượng bằng TypeScript
│   │   ├── run.ts                        # Chạy thực nghiệm E1/E2/E3 so sánh Greedy và vét cạn
│   │   └── ceiling.ts                    # Thực nghiệm tối ưu camera gắn trần trên các preset
│   └── src/
│       ├── main.tsx                      # Mount React Root, styles và con trỏ quang học OptiCamCursor
│       ├── App.tsx                       # State trung tâm, quy trình 2 bước, đa tầng, toolbar, modal, autosave
│       ├── types.ts                      # Kiểu dữ liệu dùng chung: Layout, Camera, Obstacle, RoomZone, Score...
│       ├── styles.css                    # CSS chính toàn ứng dụng Studio
│       ├── App.test.tsx                  # Integration test cho App
│       ├── data/
│       │   └── presets.ts                # Nạp và chuẩn hóa 34 preset từ data_samples/
│       ├── core/                         # 22 module nghiệp vụ, toán học và worker (+ 16 file *.test.ts)
│       │   ├── api.ts                    # Giao tiếp backend API, tối ưu có fallback 15s, stream nhập bản vẽ
│       │   ├── asyncEval.ts              # Điều phối đánh giá heatmap qua Web Worker
│       │   ├── eval.worker.ts            # Web Worker tính DORI và Scorecard ngoài luồng UI
│       │   ├── optimizer.ts              # Sinh ứng viên tường/trần/lối đi, kpi_hybrid, Min-K, 4 góc, vét cạn
│       │   ├── localSolver.ts            # Wrapper chạy bộ tối ưu phía client
│       │   ├── optimizer.worker.ts       # Web Worker chạy tối ưu camera phía client
│       │   ├── optics.ts                 # Tính PPM, DORI, vùng rủi ro, dual-height (1.6 m / 1.0 m), ray-AABB
│       │   ├── camera.ts                 # Tham số chất lượng (2/4/8 MP), góc chiếu và chuẩn hóa camera
│       │   ├── cameraEditing.ts          # Ràng buộc đặt và kéo camera gắn tường/trần
│       │   ├── cameraFootprint.ts        # Tính đa giác vùng chiếu FOV camera trên mặt sàn
│       │   ├── kpiColor.ts               # Màu và nhãn phân loại mức đạt KPI vùng đỏ
│       │   ├── fixtures.ts               # Catalog 19 loại nội thất (21 mục gồm pos/entrance) và preset S/M/L
│       │   ├── craved.ts                 # 16 nhóm hàng CRAVED 6 trục, quản lý tầng kệ và tính riskWmax
│       │   ├── rooms.ts                  # Phân loại phòng (RoomKind), tính diện tích, chia/gộp đa giác phòng
│       │   ├── person.ts                 # Quy tắc đặt người kiểm tra (tối đa 250/tầng, ngồi ghế, thu ngân)
│       │   ├── editor.ts                 # Tạo layout tùy chỉnh, dựng vách ngăn, xoay 90 độ, sửa/xóa vật cản
│       │   ├── floors.ts                 # Quản lý đa tầng (1-10 tầng), offset 3D, phân bổ K và gộp điểm KPI
│       │   ├── footprint.ts              # Đa giác sàn, pointInFloor, khoảng cách mép và vùng đi lại
│       │   ├── geometry.ts               # Toán học 2D/3D: OBB/SAT va chạm, snap góc, neo tường, đa giác
│       │   ├── io.ts                     # Chuẩn hóa layout cũ/mới, export/parse bundle JSON, tải file
│       │   ├── bom.ts                    # Tạo bảng thông số lắp đặt camera và xuất CSV (UTF-8 BOM)
│       │   ├── floorplanExport.ts        # Vẽ và xuất bản vẽ mặt bằng trắng-đen PNG độ nét cao kèm bảng cam
│       │   └── *.test.ts                 # 16 bộ test cho core (api, optics, optimizer, floors, craved, rooms...)
│       └── components/                   # Giao diện React (+ 17 file test trong các thư mục con)
│           ├── BatchCameraSettings.tsx   # Cài đặt chất lượng, FOV, tầm xa mặc định và áp dụng hàng loạt
│           ├── BomModal.tsx              # Modal hiển thị Bảng thông số lắp đặt camera và tải CSV
│           ├── CameraCountOptimizer.tsx  # Chọn số camera K, kiểu lắp, bật/tắt chống khuất tầm tay 1.0 m
│           ├── CameraSchedule.tsx        # Danh sách camera thu gọn nổi trên canvas 2.5D
│           ├── CustomLayoutModal.tsx     # Modal tạo layout mới (4 dáng chuẩn, vẽ đa giác, nhập bản vẽ/ảnh)
│           ├── Inspector.tsx             # Bảng chỉnh sửa chi tiết đối tượng đang chọn (vật cản/phòng/cam)
│           ├── NumberField.tsx           # Ô nhập số commit trực tiếp theo bước nhảy
│           ├── OptVisualizerHud.tsx      # HUD trực quan hóa từng bước đặt/thay camera khi tối ưu
│           ├── PlanningSettings.tsx      # Thiết lập kích thước phòng, cao trần, độ mịn lưới, xoay 90 độ
│           ├── PresetPickerModal.tsx     # Modal chọn 34 cửa hàng mẫu kèm lọc cỡ và xem trước SVG
│           ├── PresetPickerModal.test.tsx
│           ├── Scorecard.tsx             # Bảng KPI Đỏ/Vàng/Tầm tay 1.0 m, Head-Only và so sánh 4 cột
│           ├── ShelfTierFolders.tsx      # Quản lý các tầng kệ (zMin-zMax) và gán hàng CRAVED
│           ├── SmoothLoadingOverlay.tsx  # Màn hình tiến trình 60fps tách state bằng rAF và pub-sub
│           ├── SpotlightOverlay.tsx      # Overlay khoét vùng sáng hướng dẫn tương tác
│           ├── StudioSelect.tsx          # Dropdown popover tùy biến thay thế <select> hệ điều hành
│           ├── TutorialModal.tsx         # Tour hướng dẫn sử dụng 6 bước
│           ├── canvas/                   # 13 file bản vẽ Konva 2.5D (+ 4 file test)
│           │   ├── OptiCamCanvas.tsx     # Stage 2.5D chính, hover bus tách render, công cụ vẽ/đo/cọ ưu tiên
│           │   ├── BaseGridLayer.tsx     # Layer nền tĩnh: ảnh nền, lưới mét, tường bao, vùng phòng, điểm neo
│           │   ├── HeatmapLayer.tsx      # Layer heatmap DORI, mức ưu tiên, gạch chéo Head-Only và biên vùng
│           │   ├── PlanAnnotationsLayer.tsx # Thước đo mét bao quanh, nhãn lối đi và đường chỉ dẫn walkway
│           │   ├── planDrawing.ts        # Hàm traceOutline vẽ viền đa giác dùng chung cho Konva
│           │   ├── ObstacleNode.tsx      # Hiển thị và kéo/xoay/resize vật cản trên bản vẽ 2.5D
│           │   ├── FixtureArt.tsx        # Vẽ chi tiết top-down cho từng loại nội thất và icon sản phẩm kệ
│           │   ├── CameraNode.tsx        # Điểm camera trên 2.5D kèm tay cầm xoay góc Pan
│           │   ├── FovCone.tsx           # Nón chiếu FOV cắt theo đa giác sàn
│           │   ├── PersonNode.tsx        # Hình người top-down (thu ngân/khách) kéo thả kiểm tra khuất tầm nhìn
│           │   ├── PersonInfo.tsx        # Thẻ pop-up đọc chỉ số DORI/PPM tại 4 vùng cơ thể (mặt/ngực/bụng/chân)
│           │   ├── RiskLegend.tsx        # Bộ lọc và chú giải mức ưu tiên Cao/Vừa/Thấp
│           │   ├── shared.ts             # Hằng số màu DORI, hàm màu ưu tiên, kiểu Tool/Selection/ViewMode
│           │   └── *.test.tsx            # 4 file test (blueprint-ui, drag, obstacle-controls, preview)
│           ├── motion/                   # 5 file đồ họa động và con trỏ quang học (+ 2 file test)
│           │   ├── OpticalGraphics.tsx   # Biểu đồ KPI vòng cung, radar quét, la bàn FOV, minh họa tutorial
│           │   ├── optical-graphics.css  # CSS hiệu ứng cho OpticalGraphics
│           │   ├── OptiCamCursor.tsx     # Bộ con trỏ quang học tùy chỉnh theo ngữ cảnh thao tác
│           │   ├── opticam-cursor.css    # CSS cho con trỏ OptiCam
│           │   ├── useSlidingIndicator.ts # Hook hiệu ứng chuyển tab mượt và số đếm rolling
│           │   └── *.test.tsx            # 2 file test (OpticalGraphics, OptiCamCursor)
│           └── three/                    # 21 file mô phỏng 3D Three.js / React Three Fiber (+ 10 file test)
│               ├── Store3D.tsx           # Khung viewport 3D, thanh công cụ chế độ xem/chỉnh sửa, WebGL monitor
│               ├── StoreScene.tsx        # Cảnh 3D chính: sàn đa tầng, lỗ cầu thang, tường tự ẩn, ánh sáng, N8AO/Bloom
│               ├── SceneInspector.tsx    # Panel chọn nhanh và chỉnh góc camera/nội thất ngay trong 3D
│               ├── SceneBoundary.tsx     # Error boundary bắt lỗi render WebGL/Three.js
│               ├── DraggableObject3D.tsx # Hỗ trợ kéo thả trực tiếp camera, nội thất và người trong 3D
│               ├── firstPersonNav.ts     # Điều khiển đi bộ 1.65 m (va chạm tường/kệ, leo cầu thang) và tự do 6-DoF
│               ├── Fixtures3D.tsx        # Dựng hình 3D cho 19 loại nội thất, cửa, gộp bảng giá FloorShelfPriceTags3D
│               ├── ShelfProducts3D.tsx   # Gộp hàng hóa trên kệ thành 5 instanced draw call/tầng + culling hàng sau
│               ├── CameraModel3D.tsx     # Mô hình 3D camera gắn tường/trần và nhãn số thứ tự
│               ├── PersonModel3D.tsx     # Điều phối nhân vật 3D (chọn ghế, quầy POS, lướt kệ, fallback hình khối)
│               ├── PersonGlbModel3D.tsx  # Nạp và điều khiển xương khớp nhân vật .glb, cache grip tay
│               ├── PersonProps3D.tsx     # Đạo cụ cầm tay 3D: giỏ hàng, túi xách, điện thoại, ly cà phê, máy quét
│               ├── StaticGlbModel3D.tsx  # Nạp cache các model tĩnh chair.glb, couch.glb, table-round.glb
│               ├── CameraImageEffect.tsx # Dựng atlas độ sâu tối đa 256 camera để chiếu vùng quan sát lên bề mặt 3D
│               ├── ObservationMaterials.ts # Custom shader đổ màu DORI/ưu tiên theo atlas quan sát
│               ├── cameraVisibility.ts   # Tính ma trận chiếu và uniform cho shader quan sát
│               ├── proceduralTextures.ts # Sinh texture gạch sàn, tường vữa, gỗ, trần, nhãn hộp sản phẩm
│               ├── renderPool.ts         # Dùng chung geometry/material và billboard impostor giảm tải GPU
│               ├── sceneGeometry.ts      # Tính đoạn tường 3D, hình học sàn và tư thế giá đỡ camera
│               ├── visibilityEngine.ts   # Culling theo frustum/khoảng cách/che khuất và cấu hình LOD
│               ├── three-editor.css      # CSS riêng cho thanh công cụ và HUD trong không gian 3D
│               └── *.test.{ts,tsx}       # 10 file test cho cảnh 3D, điều hướng, LOD, shader và kéo thả
│
├── data_samples/                         # 34 layout mẫu JSON (28 m2 đến 10.000 m2, gồm bản 2 tầng và 5 tầng)
├── docs/                                 # 9 tài liệu chuyên sâu
│   ├── API_CONTRACT.md                   # Đặc tả request/response các API backend
│   ├── ARCHITECTURE.md                   # Tổng quan kiến trúc hệ thống
│   ├── CEILING_CAMERA_REPORT.md          # Báo cáo thử nghiệm camera gắn trần
│   ├── FEATURES.md                       # Danh sách đầy đủ nút bấm và tính năng giao diện
│   ├── FORMULAS.md                       # Hệ thống công thức DORI, CRAVED, dual-height và ray-AABB
│   ├── FORMULAS_AND_DEFENSE_QA.md        # Công thức kèm giải trình bảo vệ khoa học
│   ├── QA_REPORT.md                      # Báo cáo kiểm thử tổng thể
│   ├── RESEARCH.md                       # Tài liệu nghiên cứu khoa học
│   └── USER_GUIDE.md                     # Hướng dẫn sử dụng chi tiết cho người dùng cuối
├── scripts/
│   └── gen_samples.py                    # Script sinh lại mẫu JSON từ bản Pygame cũ
├── results/                              # Kết quả CSV/JSON/Markdown từ frontend/experiments/
├── benchmark_2026-12-03/                 # Bộ benchmark 236 cửa hàng (so sánh HiGHS MILP, OR-Tools, 4 paper)
├── benchmark_paper_v3_le520m2/           # Bộ benchmark chuẩn hóa v3 trên 200 cửa hàng <= 520 m2
├── paper_evaluation_2026-11-26/          # Bộ kiểm chứng trọng số (5,3,1), ngưỡng 95%/80%, AHP và Sobol
├── legacy_pygame/                        # Bản prototype Pygame cũ dùng để tham khảo
└── graphify-out/                         # Đồ thị tri thức và báo cáo quan hệ mã nguồn (GRAPH_REPORT.md)
```

---

## 2. Mỗi chức năng nằm trong file nào

### 2.1 Khởi tạo, điều phối quy trình và lưu nháp

| Chức năng | File xử lý | Thành phần / hàm chính |
|---|---|---|
| Điểm vào ứng dụng, nạp CSS và con trỏ | `frontend/src/main.tsx` | `ReactDOM.createRoot`, `OptiCamCursor` |
| Quy trình 2 bước (`Mặt bằng` -> `Kết quả`), undo/redo, autosave `localStorage` | `frontend/src/App.tsx` | `App()`, `applyLayout`, `undo`, `redo` |
| Định nghĩa cấu trúc dữ liệu toàn hệ thống | `frontend/src/types.ts` | `Layout`, `Camera`, `Obstacle`, `RoomZone`, `WallWindow`, `ShelfTier`, `Score` |
| Giao diện và bố cục chung toàn Studio | `frontend/src/styles.css` | CSS biến màu, sidebar, toolbar, modal |

### 2.2 Chọn preset, tạo mặt bằng, xoay 90° và đa tầng

| Chức năng | File xử lý | Thành phần / hàm chính |
|---|---|---|
| Nạp 34 cửa hàng mẫu (`28-10.000 m²`, 1-5 tầng) | `frontend/src/data/presets.ts` | `PRESETS`, `withManualCams` |
| Chọn mẫu kèm bộ lọc diện tích và xem trước SVG | `frontend/src/components/PresetPickerModal.tsx` | `PresetPickerModal` |
| Chỉnh kích thước phòng, cao trần, lưới, xoay 90° | `frontend/src/components/PlanningSettings.tsx` | `PlanningSettings` |
| Tạo mặt bằng mới (4 dáng chuẩn hoặc tự vẽ tường bao) | `frontend/src/components/CustomLayoutModal.tsx` | `CustomLayoutModal`, `createContainedWizardWall` |
| Logic dựng layout tùy chỉnh, dựng vách, xoay 90° toàn bộ mặt bằng | `frontend/src/core/editor.ts` | `buildCustomLayout`, `rotateLayout90`, `resizeRoom`, `buildWallObstacle` |
| Quản lý đa tầng (1-10 tầng), ghép tọa độ 3D, phân bổ K, gộp KPI | `frontend/src/core/floors.ts` | `computeFloorOffsets`, `createNextFloorLayout`, `allocateCameraBudget`, `aggregateFloorScores` |
| Kiểm tra đa giác sàn và hình học vùng đi lại | `frontend/src/core/footprint.ts`, `frontend/src/core/geometry.ts`, `backend/footprint.py` | `floorOutline`, `pointInFloor`, `validateFloorPolygon`, `satCollide` |

### 2.3 Nhập bản vẽ kiến trúc (DXF, PDF, SVG, ảnh) và tái tạo từ nhiều ảnh chụp

| Chức năng | File xử lý | Thành phần / hàm chính |
|---|---|---|
| Giao diện upload, xem trước trang PDF, cắt ROI (`crop`), kẻ thước tỷ lệ | `frontend/src/components/CustomLayoutModal.tsx` | Luồng chọn file, calibration line, crop box |
| Gọi API xem trước, stream tiến trình SSE và nhận layout nhập về | `frontend/src/core/api.ts` | `previewBlueprintFile`, `importBlueprintStream`, `importBlueprintLayout`, `importPhotosLayout` |
| Tiếp nhận file upload và phát SSE tiến trình | `backend/main.py` | `/api/v1/import/blueprint/preview`, `/api/v1/import/blueprint`, `/api/v1/import/blueprint/stream`, `/api/v1/import/photos` |
| Điều phối bộ parser theo định dạng file | `backend/importers/blueprint.py` | `import_blueprint_bytes` |
| Giải mã ảnh, chọn trang PDF tốt nhất, crop ROI, cân thẳng nghiêng | `backend/importers/ingest.py` | `decode_raster_bgr`, `preview_blueprint_bytes`, `normalize_crop_box` |
| Nhập bản vẽ CAD `.dxf` | `backend/importers/dxf_parser.py` | `_parse_dxf`, `_extract_dxf_geometry` |
| Nhập `.pdf` vector / hybrid và nhận diện cung cửa | `backend/importers/vector_pdf.py` | `_parse_pdf` |
| Nhập `.svg` an toàn (chống XML bomb, transform, ảnh nhúng) | `backend/importers/svg_parser.py` | `_parse_svg` |
| Nhập ảnh bản vẽ `.png`/`.jpg` bằng OpenCV + RapidOCR | `backend/importers/raster.py` | `_parse_raster_image`, `_run_multi_angle_ocr`, `_extract_rooms_from_walls` |
| Nạp mô hình deep learning phân đoạn tường & cửa | `backend/importers/dl_models.py` | `_load_wall_model` (CubiCasa5k), RT-DETRv2 |
| Dựng đồ thị tường phẳng và tách phòng bằng Shapely | `backend/importers/wall_graph.py` | Skeletonize, polygonize, phân loại phòng thương mại |
| Vision AI gắn tọa độ chuẩn hóa, cửa sổ mặt tiền và kiểm tra tỷ lệ | `backend/importers/vision.py` | `extract_blueprint_vision_first`, `_try_cloud_vision_refine` |
| Ước lượng tỷ lệ mét/pixel và quy đổi đơn vị | `backend/importers/scale.py` | `resolve_dimensions`, `_estimate_scale_ransac` |
| Phân loại nhãn chữ, loại phòng và loại nội thất (Việt/Anh) | `backend/importers/classify.py` | `classify_label`, `classify_room_zone`, `ROOM_PROFILES` |
| Chuẩn hóa layout đầu ra đúng giới hạn OptiCam | `backend/importers/normalize.py` | `normalize_layout_draft` |
| Tái tạo mặt bằng từ nhiều ảnh chụp thực tế | `backend/importers/photos.py` | `import_photos_bytes` |

### 2.4 Biên tập mặt bằng 2.5D trên Konva Canvas

| Chức năng | File xử lý | Thành phần / hàm chính |
|---|---|---|
| Stage 2.5D, zoom/pan, hover bus tách render, vẽ vách/đa giác/thước đo/cọ | `frontend/src/components/canvas/OptiCamCanvas.tsx` | `OptiCamCanvas`, `createHoverBus` |
| Lớp nền tĩnh: ảnh nền, lưới mét, tường bao, vùng phòng, điểm neo | `frontend/src/components/canvas/BaseGridLayer.tsx` | `BaseGridLayer` |
| Heatmap DORI, màu ưu tiên, gạch chéo Head-Only và biên vùng | `frontend/src/components/canvas/HeatmapLayer.tsx` | `HeatmapLayer` |
| Thước đo bao quanh, nhãn chiều rộng lối đi và đường đi dự kiến | `frontend/src/components/canvas/PlanAnnotationsLayer.tsx` | `PlanAnnotationsLayer` |
| Kéo, xoay, đổi kích thước vật cản và vẽ đồ họa nội thất top-down | `frontend/src/components/canvas/ObstacleNode.tsx`, `frontend/src/components/canvas/FixtureArt.tsx` | `ObstacleNode`, `FixtureArt`, `ShelfItemGlyph` |
| Kéo camera, tay cầm xoay Pan và vùng chiếu FOV cắt theo tường | `frontend/src/components/canvas/CameraNode.tsx`, `frontend/src/components/canvas/FovCone.tsx` | `CameraNode`, `FovCone` |
| Kéo người kiểm tra và xem bảng chỉ số DORI 4 vùng cơ thể | `frontend/src/components/canvas/PersonNode.tsx`, `frontend/src/components/canvas/PersonInfo.tsx` | `PersonNode`, `PersonInfo` |
| Chú giải bộ lọc mức ưu tiên và hằng số màu/kiểu canvas | `frontend/src/components/canvas/RiskLegend.tsx`, `frontend/src/components/canvas/shared.ts`, `frontend/src/components/canvas/planDrawing.ts` | `RiskLegend`, `DORI_COLOR`, `traceOutline` |

### 2.5 Nội thất bán lẻ, tầng kệ CRAVED, phòng và người kiểm tra

| Chức năng | File xử lý | Thành phần / hàm chính |
|---|---|---|
| Danh mục 19 loại nội thất (+ `pos`/`entrance`), preset S/M/L | `frontend/src/core/fixtures.ts` | `FIXTURE_SPECS`, `FURNITURE_CATALOG`, `isMerchandisable` |
| Hệ thống 16 nhóm hàng CRAVED, tầng kệ và tự tính `riskWmax` | `frontend/src/core/craved.ts` | `GOODS_CATALOG`, `analyzeObstacleCraved`, `defaultTiersForObstacle` |
| Giao diện gán hàng hóa theo từng tầng kệ (`zMin-zMax`) | `frontend/src/components/ShelfTierFolders.tsx` | `ShelfTierFolders` |
| Phân loại 10 loại phòng, tính diện tích, chia đôi và gộp phòng | `frontend/src/core/rooms.ts` | `ROOM_KIND_SPECS`, `splitRoomPolygon`, `mergeRooms` |
| Đặt người kiểm tra (tối đa 250 người/tầng, ngồi ghế, thu ngân POS) | `frontend/src/core/person.ts` | `MAX_PEOPLE`, `canPlacePerson`, `findCashierSpot`, `isSeatableFixture` |
| Panel chỉnh sửa thuộc tính đối tượng đang chọn (vật cản/phòng/camera) | `frontend/src/components/Inspector.tsx` | `Inspector` |

### 2.6 Tính toán quang học 3D, DORI và đánh giá hai cao độ (`1.6 m` / `1.0 m`)

| Chức năng | File xử lý | Thành phần / hàm chính |
|---|---|---|
| Dựng lưới rủi ro `buildZones`, tính PPM 3D, ray-AABB và Scorecard | `frontend/src/core/optics.ts` | `buildZones`, `evaluate`, `dualPpmAt`, `DUAL_HEIGHT_SCORING`, `assessPersonAt` |
| Cấu hình độ phân giải camera, chất lượng và kiểm tra góc chiếu | `frontend/src/core/camera.ts`, `frontend/src/core/cameraEditing.ts`, `frontend/src/core/cameraFootprint.ts` | `CAMERA_QUALITY_PRESETS`, `placeEditedCamera`, `cameraFootprint` |
| Đánh giá DORI ngoài luồng UI bằng Web Worker | `frontend/src/core/asyncEval.ts`, `frontend/src/core/eval.worker.ts` | `evaluateInWorker` |
| Màu và nhãn trạng thái KPI vùng đỏ | `frontend/src/core/kpiColor.ts` | `redKpiColor`, `redKpiLabel` |

### 2.7 Thuật toán tối ưu camera và tìm số camera tối thiểu (`Min-K`)

| Chức năng | File xử lý | Thành phần / hàm chính |
|---|---|---|
| Thuật toán phía client: tập ứng viên tường/trần/lối đi, `kpi_hybrid`, `Min-K`, 4 góc, vét cạn | `frontend/src/core/optimizer.ts` | `optimizeCameras`, `minimumCamerasForTargets`, `greedyPlace`, `manualFourCorners`, `bruteForce` |
| Chạy tối ưu client qua Web Worker | `frontend/src/core/localSolver.ts`, `frontend/src/core/optimizer.worker.ts` | `solveLocally` |
| Gọi backend tối ưu và tự fallback sang client sau 15 giây | `frontend/src/core/api.ts`, `backend/main.py` | `requestOptimize`, `POST /api/v1/optimize` |
| Bộ giải tối ưu phía Python đồng bộ toán học với TypeScript | `backend/greedy_optimizer.py` | `OptiCamGreedy`, `risk_weight_at`, `dori_factor` |
| Chọn ngân sách `K`, ràng buộc lắp tường/trần, bật `dualHeight` và preset hàng loạt | `frontend/src/components/CameraCountOptimizer.tsx`, `frontend/src/components/BatchCameraSettings.tsx` | `CameraCountOptimizer`, `BatchCameraSettings` |
| Bảng KPI kết quả, so sánh 4 cột, danh sách cam thu gọn, HUD và màn hình loading | `frontend/src/components/Scorecard.tsx`, `frontend/src/components/CameraSchedule.tsx`, `frontend/src/components/OptVisualizerHud.tsx`, `frontend/src/components/SmoothLoadingOverlay.tsx` | `Scorecard`, `CameraSchedule`, `OptVisualizerHud`, `SmoothLoadingOverlay` |

### 2.8 Mô phỏng, điều hướng và chỉnh sửa trong không gian 3D

| Chức năng | File xử lý | Thành phần / hàm chính |
|---|---|---|
| Khung cảnh 3D, thanh chuyển chế độ nhìn/chỉnh sửa, theo dõi WebGL context | `frontend/src/components/three/Store3D.tsx`, `frontend/src/components/three/SceneBoundary.tsx` | `Store3D`, `SceneBoundary` |
| Cảnh 3D đầy đủ: sàn đa tầng, lỗ cầu thang, tường tự ẩn, ánh sáng, N8AO/Bloom | `frontend/src/components/three/StoreScene.tsx`, `frontend/src/components/three/sceneGeometry.ts` | `StoreScene`, `CameraController`, `wallSegments`, `punchStairHoles` |
| Điều hướng đi bộ (`1.65 m`), leo cầu thang và bay tự do 6-DoF | `frontend/src/components/three/firstPersonNav.ts` | `stepFirstPersonMovement`, `evaluateStairWalk`, `resolveWalkMove` |
| Chọn nhanh và kéo thả đối tượng trực tiếp trong 3D | `frontend/src/components/three/SceneInspector.tsx`, `frontend/src/components/three/DraggableObject3D.tsx` | `SceneInspector`, `DraggableObject3D` |
| Dựng 3D cho 19 loại nội thất, cửa, bảng giá và hàng hóa trên kệ | `frontend/src/components/three/Fixtures3D.tsx`, `frontend/src/components/three/ShelfProducts3D.tsx` | `Shelving`, `FloorShelfPriceTags3D`, `FloorShelfProducts3D` |
| Mô hình camera và nhân vật `.glb` có xương ngón tay + đạo cụ cầm tay | `frontend/src/components/three/CameraModel3D.tsx`, `frontend/src/components/three/PersonModel3D.tsx`, `frontend/src/components/three/PersonGlbModel3D.tsx`, `frontend/src/components/three/PersonProps3D.tsx`, `frontend/src/components/three/StaticGlbModel3D.tsx` | `PersonAnimator`, `buildRigHandle`, `useStaticGlb`, `frontend/public/models/*.glb` |
| Chiếu vùng quan sát tối đa 256 camera lên bề mặt 3D bằng depth atlas | `frontend/src/components/three/CameraImageEffect.tsx`, `frontend/src/components/three/ObservationMaterials.ts`, `frontend/src/components/three/cameraVisibility.ts` | `CameraImageEffect`, `createObservationMaterials`, `observationUniforms` |
| Tối ưu GPU: pool geometry/material, impostor, texture và culling LOD | `frontend/src/components/three/renderPool.ts`, `frontend/src/components/three/proceduralTextures.ts`, `frontend/src/components/three/visibilityEngine.ts`, `frontend/src/components/three/three-editor.css` | `getImpostorTexture`, `warmNextProceduralTexture`, `computeLodLevel`, `isOccluded2D` |

### 2.9 Xuất / nhập dự án, bản vẽ trắng-đen và bảng thông số lắp đặt (BOM)

| Chức năng | File xử lý | Thành phần / hàm chính |
|---|---|---|
| Chuẩn hóa, lưu và mở file dự án JSON / `opticam-bundle` | `frontend/src/core/io.ts` | `normalizeLayout`, `exportBundle`, `parseBundle`, `download` |
| Xuất bản vẽ mặt bằng trắng-đen PNG nét kiến trúc kèm khung tên và bảng camera | `frontend/src/core/floorplanExport.ts` | `exportBlackWhiteFloorplanPng`, `sanitizeExportFilename` |
| Tạo Bảng thông số lắp đặt camera và xuất CSV có UTF-8 BOM | `frontend/src/core/bom.ts`, `frontend/src/components/BomModal.tsx` | `buildCameraSchedule`, `scheduleToCsv`, `BomModal` |
| Lưu/tải layout và xuất BOM (JSON/CSV/XLSX), project bundle phía server | `backend/main.py` | `/api/v1/layouts/*`, `/api/v1/bom/export`, `/api/v1/project/*` |

### 2.10 Thành phần UI dùng chung, hướng dẫn tương tác và đồ họa động

| Chức năng | File xử lý | Thành phần / hàm chính |
|---|---|---|
| Ô nhập số và dropdown tùy biến cho Studio | `frontend/src/components/NumberField.tsx`, `frontend/src/components/StudioSelect.tsx` | `NumberField`, `StudioSelect` |
| Tour hướng dẫn 6 bước và overlay khoét spotlight | `frontend/src/components/TutorialModal.tsx`, `frontend/src/components/SpotlightOverlay.tsx` | `TutorialModal`, `SpotlightOverlay` |
| Đồ họa động SVG/CSS và con trỏ quang học theo ngữ cảnh | `frontend/src/components/motion/OpticalGraphics.tsx`, `frontend/src/components/motion/OptiCamCursor.tsx`, `frontend/src/components/motion/useSlidingIndicator.ts` | `KpiArcGauge`, `OpticalPipelineCard`, `OptiCamCursor`, `useSlidingIndicator` |

### 2.11 Khởi chạy nhanh, kiểm thử và thực nghiệm khoa học

| Chức năng | File xử lý | Thành phần / hàm chính |
|---|---|---|
| Script khởi động một chạm cho người dùng Windows / macOS | `start-web.bat`, `start-web.command` | Tự dựng venv Python, cài package và mở Vite + Uvicorn |
| Kiểm thử backend (5 file) | `backend/tests/test_api.py`, `backend/tests/test_blueprint_generalization.py`, `backend/tests/test_ceiling_optimizer.py`, `backend/tests/test_importers.py`, `backend/tests/test_retail_layouts.py` | Pytest kiểm tra API, parity toán học, trần và importer |
| Kiểm thử frontend (34 file) | `frontend/src/App.test.tsx`, `frontend/src/components/PresetPickerModal.test.tsx`, `frontend/src/core/*.test.ts`, `frontend/src/components/canvas/*.test.tsx`, `frontend/src/components/motion/*.test.tsx`, `frontend/src/components/three/*.test.*` | Vitest kiểm tra UI, hình học, tối ưu, 2.5D và 3D |
| Thực nghiệm tái lập bằng TypeScript | `frontend/experiments/run.ts`, `frontend/experiments/ceiling.ts`, `results/` | So sánh Greedy, vét cạn, trần nhà và xuất CSV/JSON |
| Bộ benchmark và kiểm chứng khoa học (Python) | `benchmark_2026-12-03/`, `benchmark_paper_v3_le520m2/`, `paper_evaluation_2026-11-26/` | So sánh HiGHS MILP, OR-Tools CP-SAT, AHP, Sobol và sinh biểu đồ |

---

## 3. Bảng tra cứu nhanh 11 REST API trong `backend/main.py`

| Method & Endpoint | Chức năng | Module phụ trợ chính |
|---|---|---|
| `GET /api/v1/health` | Kiểm tra trạng thái sống của backend | `backend/main.py` |
| `POST /api/v1/optimize` | Chạy tối ưu vị trí camera (`greedy`, `hybrid`, `kpi_hybrid`, `dualHeight`) | `backend/greedy_optimizer.py` |
| `POST /api/v1/layouts/save` | Lưu layout JSON xuống thư mục `storage/layouts/` | `backend/main.py` |
| `GET /api/v1/layouts/load` | Đọc lại layout JSON đã lưu theo tên | `backend/main.py` |
| `POST /api/v1/bom/export` | Xuất bảng thông số camera dạng JSON, CSV hoặc XLSX | `backend/main.py` |
| `POST /api/v1/project/export` | Xuất gói dự án `opticam-bundle` kèm điểm số và heatmap | `backend/main.py`, `backend/greedy_optimizer.py` |
| `POST /api/v1/project/import` | Nhập lại file `opticam-bundle` hoặc layout JSON | `backend/main.py` |
| `POST /api/v1/import/blueprint/preview` | Xem trước ảnh bản vẽ hoặc danh sách trang PDF trước khi cắt/đo tỷ lệ | `backend/importers/ingest.py` |
| `POST /api/v1/import/blueprint` | Chuyển đổi DXF, PDF, SVG hoặc ảnh bản vẽ sang Layout JSON | `backend/importers/blueprint.py` |
| `POST /api/v1/import/blueprint/stream` | Nhập bản vẽ kèm luồng SSE báo tiến trình từng bước | `backend/importers/blueprint.py`, `backend/importers/vision.py` |
| `POST /api/v1/import/photos` | Tái tạo Layout JSON từ nhiều ảnh chụp hiện trạng cửa hàng | `backend/importers/photos.py` |
