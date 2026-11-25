# V2.1 Creative Benchmark Specification (`V21_CREATIVE_BENCHMARK.md`)

**Authoritative Reference:** `/home/fuadyahya/terramind_recovery/v21_original/rebuild_B/selected/V2.1-Follow-the-Bolt.mp4`  
**SHA-256:** `3731aa0dc7abda37dd604fb0089a17ea9e8a78f12240a1989cce2657147b2a11` (immutable, verified untouched)  
**Visual Proof Sheet:** `scratch/phase1_v21_benchmark/v21_reference_6shot_benchmark.png`

---

## 1. Direct Measured Baseline (`ffprobe` + 6-Shot Frame Analysis)

- **Container & Delivery:** `720 × 1280` (9:16), `24/1` CFR, `h264 High (yuv420p)`, `color_space/transfer/primaries=bt709`, `color_range=tv`, `aac LC`, `48000 Hz`, `2 channels (stereo)`, `19.083s`.
- **Measured Visual Metrics Across 6 Representative Beats:**

| Timestamp | Visual Beat | Unique Colors (180×320) | Edge Density Mean | Vertical Band Luma `[Top, Mid, Bot]` | Band Spread | 0.6s Motion Energy |
|---:|---|---:|---:|---|---:|---:|
| `1.0s` | Opening two-bolt seabed anchor | `20,430` | `6.09` | `[73.8, 117.3, 62.7]` | `54.6` | `19.23` |
| `4.0s` | Opposing plates pulling bolts apart | `22,104` | `6.05` | `[120.3, 96.1, 54.6]` | `65.7` | `37.15` |
| `7.5s` | Top-down bathymetric ridge & seamounts | `10,797` | `14.77` | `[71.9, 70.9, 40.7]` | `31.2` | `13.36` |
| `11.0s` | Tracking Plate B toward trench | `11,884` | `7.54` | `[77.3, 62.1, 32.9]` | `44.4` | `9.30` |
| `14.5s` | Geological slab-pull cutaway | `8,349` | `5.75` | `[34.9, 78.1, 36.4]` | `43.2` | `8.80` |
| `18.0s` | Final synthesis & resolution | `5,504` | `5.59` | `[43.7, 58.7, 29.8]` | `28.9` | `8.58` |

---

## 2. Actionable Engineering Requirements Extracted from V2.1

| Dimension | V2.1 Creative Principle | Quantitative Automated Target | Human Review Criterion |
|---|---|---|---|
| **1. Illustration Complexity** | Textured, organic/editorial silhouettes — never flat untextured rectangles | `>= 6,000` unique colors (180×320 downscale) and `edge_mean >= 4.5` on focal shots | Objects immediately recognizable without reading labels |
| **2. Environment Design** | Full-bleed domain world (bathymetry, sky, strata, tissue, valley) with contour lines & atmospheric grain | Zero bare solid-color backgrounds; >= 3 environmental depth bands | Feels like an editorial science atlas, not a slide deck |
| **3. Depth & Layering** | Clear foreground/midground/background luminance separation & drop shadows | `band_spread >= 18.0` luma units; foreground/surround edge ratio `>= 1.25` | Clear visual hierarchy & depth perception |
| **4. Material Definition** | Specular highlights on metal/water, stippled grain on rock/soil, translucent membranes on biology | Procedural shading gradients + highlight/shadow bevels on every hero primitive | Materials visually distinct (metal vs. stone vs. water vs. tissue) |
| **5. Spatial Continuity** | Persistent hero object or connected environment carried across consecutive shots (macro -> meso -> cutaway -> synthesis) | `>= 60%` of adjacent shot pairs share a persistent world entity or camera-linked transition | Episode reads as one continuous evolving visual world |
| **6. Causal Animation** | Motion directly shows physical/logical causality (force -> response), never generic bobbing | `motion_0.6s` in `[3.0, 45.0]` during active explanation; zero static holds `>= 3.0s` | Viewer understands *how* the mechanism works from motion alone |
| **7. Camera Choreography** | Purposeful establish -> push-in -> track -> cutaway reveal -> pull-back synthesis | `>= 4` distinct camera modes per episode; zero consecutive identical camera moves | Camera guides attention to the spoken concept |
| **8. Editorial Typography** | Integrated upper-left editorial section header + crisp clamped callouts + clean lower-third 2-line subtitles | `0` margin-clipped title pixels, `<= 15` callout edge pixels, `0` HUD/internal label leaks | Legible on mobile 9:16; never obscures hero geometry |
| **9. Audio-Visual Sync** | Phrase-synced harmonic score + domain-relevant Foley anchored to causal events + 20ms look-ahead ducking | A/V sync `<= 0.05s`, `-16 ± 2 LUFS`, true peak `<= -1.5 dBFS`, voiced margin `>= 12 dB` | Narration crystal clear; sound reinforces visual beats |
| **10. Visual Identity** | Cohesive TerraMind editorial framing, palette discipline, and lighting harmony across all scenes | Domain-appropriate adaptive palette with <= 5 harmonious hues per episode | Distinct per domain yet unmistakably TerraMind |
