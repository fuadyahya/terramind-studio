# TerraMind Studio — Cinematic 2.5D / Google Flow & Gemini Omni Upgrade

Paket upgrade ini menambahkan jalur produksi **Hybrid Cloud + Lokal WSL** ke `terramind-studio` tanpa merusak 12 agen, `Technical QA`, `Creative QA`, maupun Flask *Screening Room*.

## File Baru & Perubahan
- `production/water/omni_flow_studio.py` — Ekspor **Character Bible** (untuk Nano Banana / *Reference Ingredients*) dan **Google Flow Shot Sheet** (`9:16`, 24 fps, gaya `viral_history_25d`), serta validasi impor klip via `ffprobe`.
- `production/water/cinematic_assembler.py` — Perakitan MP4 **1080×1920 @ 24 fps** (H.264 High / BT.709 / AAC 192k) dengan normalisasi durasi otomatis dan transisi FFmpeg `xfade` (*whip pan*, *zoom*, *wipe*, *dip to dark*).
- `production/water/viral_captions.py` — Subtitle viral `.ass` per kata (sorotan kuning `#FFD84D` di atas teks putih, outline hitam tebal, 2–3 kata per blok, margin aman 18% bawah) memakai `faster-whisper` atau fallback sinkronisasi deterministik.
- `production/water/audio_mixer.py` — Mixing narasi + musik latar orkestra dengan **FFmpeg `sidechaincompress` (auto-ducking)** dan normalisasi **EBU R128 (-16 LUFS)**.
- `integrations/veo_provider.py` — Menambahkan registrasi model `gemini-omni-1.2-flash` (3–15 detik, multi-reference images, 24 fps).
- `config/settings.json` & `studio.py` — Menambahkan konfigurasi `cinematic_assembly` serta subperintah CLI `flow-export` dan `flow-assemble`.
- `tests/test_cinematic_flow_upgrade.py` — Unit test & uji render FFmpeg end-to-end.

## Cara Pasang & Push ke GitHub (WSL)
```bash
cd ~/terramind-studio
git checkout -b upgrade/cinematic-flow-pipeline

# Ekstrak paket upgrade menimpa file yang diperbarui
unzip -o /path/to/terramind-cinematic-upgrade.zip -d .

# Jalankan verifikasi tes (termasuk render FFmpeg 1080x1920 24fps)
python3 -m unittest tests/test_cinematic_flow_upgrade.py -v

# Commit & push ke GitHub Anda
git add studio.py config/settings.json integrations/veo_provider.py \
        production/water/omni_flow_studio.py production/water/cinematic_assembler.py \
        production/water/viral_captions.py production/water/audio_mixer.py \
        tests/test_cinematic_flow_upgrade.py UPGRADE_CINEMATIC_FLOW.md
git commit -m "feat: add Google Flow/Omni 2.5D hybrid kit, FFmpeg whip-pan assembler, auto-ducking & viral ASS captions"
git push -u origin upgrade/cinematic-flow-pipeline
```

## Cara Pakai untuk Produksi Episode
1. **Jalankan pipeline agen seperti biasa** hingga `episode.json` dan `take1..takeN` terbentuk di `delivery/jobs/<job_id>`.
2. **Ekspor Character Bible & Shot Sheet Google Flow:**
   ```bash
   python3 studio.py flow-export --job delivery/jobs/<job_id> --style viral_history_25d
   ```
3. **Generate di Cloud (Google AI Pro — 1.000 Kredit Flow):**
   - Buat gambar referensi karakter & latar dari `flow_kit/character_bible_prompts.md` di Nano Banana.
   - Generate klip 9:16 dari `flow_kit/flow_shot_sheet.md` di Google Flow sambil melampirkan *Reference Ingredients*, lalu simpan ke `flow_kit/clips/scene_01.mp4` ... `scene_NN.mp4`.
4. **Rakit Master 1080×1920 24fps di WSL (Ringan di CPU):**
   ```bash
   python3 studio.py flow-assemble \
     --job delivery/jobs/<job_id> \
     --bgm assets/orchestral_tension.mp3 \
     --width 1080 --height 1920
   ```
   *(Tambahkan `--no-whisper` jika belum menginstal `faster-whisper`.)*
