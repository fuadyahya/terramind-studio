# TerraMind — Intel UHD 620 GPU Acceleration & Performance Audit

**Date:** 2026-11-23  
**Host Hardware:** Dell Latitude 7490 — Intel Core i7-8650U (4 cores / 8 threads @ 1.90 GHz base), Intel UHD Graphics 620 (integrated), 16 GB host RAM (`7.7 GiB` allocated to WSL2, `2.0 GiB` swap)  
**OS / Kernel:** Ubuntu 22.04 LTS on WSL2 (`Linux 6.6.87.2-microsoft-standard-WSL2 x86_64`)  
**Software Stack:** Python 3.10.12, Pillow 12.3.0, FFmpeg `4.4.2-0ubuntu0.22.04.1`

---

## 1. Read-Only Hardware & Driver Diagnostics

| Diagnostic Check | Observed Output | Interpretation |
|---|---|---|
| `lspci` | `6e43:00:00.0 3D controller: Microsoft Corporation Device 008e` | WSL2 exposes Microsoft's paravirtualized WDDM/DXG bridge, NOT raw PCI Intel UHD 620. |
| `/dev/dri` | `No such file or directory` | No Linux DRM render node (`/dev/dri/renderD128`) exists inside WSL2. |
| `/dev/dxg` | `crw-rw-rw- 1 root root 10, 125 /dev/dxg` | WSLg DirectX paravirtualization device is present; `/usr/lib/wsl/lib/libd3d12.so` loads cleanly via `ctypes`. |
| Installed VA-API packages | `libva2 2.14.0`, `libva-drm2 2.14.0`, `intel-media-va-driver 22.3.1`, `i965-va-driver 2.4.1`, `mesa-va-drivers 23.2.1` (`d3d12_drv_video.so`, `iHD_drv_video.so`) | Drivers exist on disk, but `vainfo` is not installed and DRM nodes are absent. |
| `ffmpeg -hwaccels` | `vdpau`, `cuda`, `vaapi`, `qsv`, `drm`, `opencl` | Compiled into Ubuntu's FFmpeg 4.4.2 binary (capability flags only, not live hardware proof). |
| `ffmpeg -encoders` | `libx264`, `h264_vaapi`, `h264_qsv`, `h264_nvenc` | Encoders compiled in. |

---

## 2. Live Hardware Encoder Tests (Verified)

| Test Path | Command Tested | Result | Exact Error / Verification |
|---|---|---|---|
| **A. VA-API via `/dev/dri/renderD128`** | `ffmpeg -vaapi_device /dev/dri/renderD128 ... -c:v h264_vaapi` | **UNAVAILABLE** | `No VA display found for device /dev/dri/renderD128. Device creation failed: -22.` |
| **B. VA-API via Mesa `d3d12` + `/dev/dxg`** | `LIBVA_DRIVER_NAME=d3d12 ffmpeg -init_hw_device vaapi=va:/dev/dxg ... -c:v h264_vaapi` | **UNAVAILABLE** | `libva: /usr/lib/x86_64-linux-gnu/dri/d3d12_drv_video.so init failed` (`resource allocation failed`, exit `-5`). |
| **B2. VA-API via `d3d12` + `/usr/lib/wsl/lib`** | `LD_LIBRARY_PATH=/usr/lib/wsl/lib LIBVA_DRIVER_NAME=d3d12 ffmpeg -init_hw_device vaapi=va ...` | **UNAVAILABLE** | `Device creation failed: -542398533 (Generic error in an external library)` — FFmpeg 4.4.2's `vaapi` device initializer requires a DRM fd (`/dev/dri/*`) rather than D3D12 Win32/DXG handle bridging. |
| **C. Intel Quick Sync (`h264_qsv`)** | `ffmpeg ... -c:v h264_qsv` | **UNAVAILABLE** | `Error initializing an internal MFX session: unsupported (-3)` — Intel Media SDK / oneVPL requires native Linux i915 DRM render node unavailable under WSL2. |
| **D. CPU Software `libx264` (CRF 18, `medium`)** | `ffmpeg ... -c:v libx264 -preset medium -crf 18 -maxrate 3500k -bufsize 7000k -pix_fmt yuv420p` | **VERIFIED & FAST** | **240 frames (720×1280 @ 24 fps) encoded in `2.14s` (`112.4 fps`)**, `4.65 MB`, FFprobe clean. |
| **D2. CPU Software `libx264` (CRF 18, `fast`)** | `ffmpeg ... -c:v libx264 -preset fast -crf 18 -maxrate 3500k -bufsize 7000k -pix_fmt yuv420p` | **VERIFIED** | `2.32s` (`103.7 fps`), `4.66 MB` — `medium` is equally fast with better compression efficiency! |

### Technical Conclusion on Intel UHD 620 in WSL2
On Ubuntu 22.04 under WSL2 (`Linux 6.6.87.2-microsoft-standard-WSL2`, `FFmpeg 4.4.2`, `libva2 2.14.0`), **no usable VA-API or Quick Sync hardware video encoding path is exposed to Linux processes** because WSL2 does not provide `/dev/dri/renderD128` and Ubuntu 22.04's FFmpeg 4.4.2 cannot initialize Mesa `d3d12_drv_video.so` without DRM device nodes (note: modifying Windows host GPU drivers or replacing OS system FFmpeg/kernel packages was intentionally avoided per Section 7.1 safety rules).

---

## 3. True Performance Bottleneck & Quality-First Optimization Plan

Comparing the V4 baseline (`~300s` total for ~2,400–2,800 frames) against the FFmpeg `libx264` benchmark reveals where CPU time actually goes:

| Pipeline Stage (120s / 2,880 frames @ 720×1280) | Baseline V4 Time | Share of Render Time |
|---|---|---|
| FFmpeg `libx264` CRF 18 (`medium`) encoding | `~25 s` (`112 fps`) | ~8% |
| Single-threaded Python/Pillow frame drawing + per-frame full-canvas `GaussianBlur(10)` subtitle scrim | `~275 s` (`~10 fps`) | **~92%** |

### Benchmarks of Quality-Preserving Optimizations Adopted in Water 4.0

1. **Per-Cue Subtitle Overlay Caching (Zero Quality Loss):**
   - Previously, `_apply_clean_overlays()` allocated a full `720×1280` RGBA image and ran a full-canvas `ImageFilter.GaussianBlur(radius=10)` on **every single frame** (2,880 blurs/episode) even though a subtitle cue stays identical for 40–90 consecutive frames!
   - Caching the pre-rendered subtitle overlay RGBA layer keyed by `(cue_index, lines, emphasis_word, palette)` cuts redundant blurs by **>96%** with **bit-for-bit identical visual output**.
2. **Multi-Core Parallel Scene-Chunk Rendering (`ProcessPoolExecutor`, up to 4 workers):**
   - Benchmark (96 frames of 720×1280 RGBA compositing on this i7-8650U 4C/8T CPU):
     - Sequential (1 worker): `0.81 s` (`118.6 fps`)
     - Parallel (4 workers): `0.30 s` (`320.4 fps`) → **`2.70×` speedup** with **zero loss** in resolution, FPS, visual density, or CRF 18 encoding quality!
   - Safe worker cap (`min(4, max(1, os.cpu_count() // 2))`) keeps RAM well within WSL2's `7.7 GiB` budget while cutting multi-scene 30-shot episode render time dramatically.
3. **Scene-Level MKV Render Cache Preserved:**
   - Resumable per-scene intra-frame MKV chunks in `render_cache/` remain active, avoiding redundant re-renders on interrupted jobs.
