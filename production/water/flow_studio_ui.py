"""TerraMind Cinematic Flow Studio — Guided 4-Step Localhost Wizard (/flow-studio).

Mounts cleanly onto the existing Screening Room Flask app (`production/water/site.py`)
at `http://127.0.0.1:8080/flow-studio` without altering any existing routes, QA gates,
database ledgers, or Human Approval controls.

Guided 4-Step Sequential Workflow (CPU-first, concurrency = 1):
  Step 1 · Ide, Naskah & Voiceover (1-klik via Gemini API .env + Pocket TTS lokal)
  Step 2 · Character Bible (Generate langsung via Gemini Image API atau Copy & Upload)
  Step 3 · Klip Adegan 9:16 (Copy & Buka Google Flow Pro + Drag & Drop Upload + BGM)
  Step 4 · Rakit Master MP4 & Human Review (FFmpeg 720x1280/1080x1920 24fps + Player)
"""
from __future__ import annotations

import json
import re
import subprocess
import threading
from pathlib import Path
from typing import Any

from flask import Blueprint, Response, jsonify, request, send_file

from production.water.cinematic_assembler import AssemblyConfig, assemble_cinematic_episode
from production.water.gemini_studio_api import (
    check_studio_connections,
    generate_episode_via_gemini,
    generate_reference_image_via_gemini,
    generate_voiceover_for_job,
)
from production.water.expressive_tts import detect_available_engines, synthesize_voiceover
from production.water.viral_topics import generate_fresh_viral_topics_via_gemini, get_curated_topics
from production.water.stock_fetcher import check_stock_providers, download_stock_to_scene, search_stock_media
from production.water.omni_flow_studio import (
    discover_imported_clips,
    export_flow_kit,
)

_SAFE_JOB_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv"}
_AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".ogg", ".flac"}
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def _safe_job_dir(jobs_root: Path, job_id: str) -> Path | None:
    if not job_id or not _SAFE_JOB_RE.match(job_id):
        return None
    candidate = (jobs_root / job_id).resolve()
    try:
        candidate.relative_to(jobs_root.resolve())
    except ValueError:
        return None
    return candidate if candidate.is_dir() else None


def _find_bgm_file(job_dir: Path) -> Path | None:
    audio_dir = job_dir / "flow_kit" / "audio"
    if audio_dir.is_dir():
        for p in sorted(audio_dir.iterdir()):
            if p.is_file() and p.suffix.lower() in _AUDIO_EXTS:
                return p
    return None


def _find_voiceover_file(job_dir: Path) -> Path | None:
    for name in ("voiceover.wav", "voiceover.mp3", "narration.wav", "narration.mp3"):
        p = job_dir / name
        if p.is_file():
            return p
    return None


def _probe_duration(path: Path | None) -> float | None:
    if not path or not path.is_file():
        return None
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        return None
    try:
        return round(float(proc.stdout.strip()), 2)
    except ValueError:
        return None



def _probe_video_duration_and_audio(video_path: Path) -> tuple[float, bool]:
    proc = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration:stream=codec_type",
            "-of", "json",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe gagal membaca video: {proc.stderr.strip()}")
    data = json.loads(proc.stdout or "{}")
    dur = float((data.get("format") or {}).get("duration") or 0.0)
    has_audio = any(s.get("codec_type") == "audio" for s in (data.get("streams") or []))
    if dur <= 0.2:
        raise RuntimeError("Durasi video terlalu pendek atau tidak terbaca.")
    return dur, has_audio


_PTS_TIME_RE = re.compile(r"\bpts_time:\s*([0-9]+(?:\.[0-9]+)?)")


def detect_natural_scene_cuts(
    video_path: Path,
    *,
    scene_threshold: float = 0.28,
    ffmpeg: str = "ffmpeg",
) -> list[float]:
    """Detect natural visual cut timestamps (seconds) via FFmpeg 4.4.2 `select='gt(scene,0.28)',showinfo`."""
    proc = subprocess.run(
        [
            ffmpeg, "-hide_banner", "-nostats",
            "-i", str(video_path),
            "-vf", f"select='gt(scene,{scene_threshold:.2f})',showinfo",
            "-an", "-f", "null", "-",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0 and not proc.stderr:
        return []
    raw_times = sorted(float(m.group(1)) for m in _PTS_TIME_RE.finditer(proc.stderr or ""))
    deduped: list[float] = []
    for t in raw_times:
        if t <= 0.15:
            continue
        if not deduped or (t - deduped[-1]) >= 0.20:
            deduped.append(round(t, 3))
    return deduped


def split_packed_video_into_scenes(
    packed_video: Path,
    clips_dir: Path,
    scene_numbers: list[int],
    scene_weights: list[float] | None = None,
    *,
    snap_tolerance_seconds: float = 1.2,
    scene_threshold: float = 0.28,
) -> list[dict[str, Any]]:
    """Slice 1 packed multi-shot video into scene_XX.mp4 clips, snapping to natural cuts (±1.2s) when present."""
    if not scene_numbers:
        raise ValueError("Daftar scene_numbers kosong.")
    total_dur, has_audio = _probe_video_duration_and_audio(packed_video)
    weights = [max(0.5, float(w)) for w in (scene_weights or [1.0] * len(scene_numbers))]
    if len(weights) != len(scene_numbers):
        weights = [1.0] * len(scene_numbers)
    w_sum = sum(weights)

    n_scenes = len(scene_numbers)
    natural_cuts = (
        detect_natural_scene_cuts(packed_video, scene_threshold=scene_threshold)
        if n_scenes > 1
        else []
    )

    # Compute cut boundaries [0.0, b_1, ..., b_{N-1}, total_dur], snapping internal boundaries
    # to the closest natural cut within ±snap_tolerance_seconds while preserving >=0.4s per clip.
    boundaries: list[float] = [0.0]
    snapped_flags: list[bool] = []
    used_cuts: set[float] = set()
    cum_w = 0.0
    for idx in range(n_scenes - 1):
        cum_w += weights[idx]
        ideal_t = total_dur * (cum_w / w_sum)
        min_allowed = boundaries[-1] + 0.4
        max_allowed = total_dur - 0.4 * (n_scenes - 1 - idx)
        candidates = [
            c for c in natural_cuts
            if c not in used_cuts
            and min_allowed <= c <= max_allowed
            and abs(c - ideal_t) <= snap_tolerance_seconds
        ]
        if candidates:
            chosen = min(candidates, key=lambda c: abs(c - ideal_t))
            used_cuts.add(chosen)
            boundaries.append(chosen)
            snapped_flags.append(True)
        else:
            fallback_t = max(min_allowed, min(max_allowed, ideal_t))
            boundaries.append(fallback_t)
            snapped_flags.append(False)
    boundaries.append(total_dur)

    clips_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []
    for idx, sc_num in enumerate(scene_numbers):
        t_cur = boundaries[idx]
        seg_dur = max(0.4, boundaries[idx + 1] - t_cur)
        out_path = clips_dir / f"scene_{int(sc_num):02d}.mp4"
        # Remove any stale image/video for this scene index so there is no ambiguity
        for old_ext in (".png", ".jpg", ".jpeg", ".webp", ".mov", ".webm", ".mkv"):
            stale = clips_dir / f"scene_{int(sc_num):02d}{old_ext}"
            if stale.exists():
                try:
                    stale.unlink()
                except OSError:
                    pass
        cmd = [
            "ffmpeg", "-y",
            "-ss", f"{t_cur:.3f}",
            "-i", str(packed_video),
            "-t", f"{seg_dur:.3f}",
            "-c:v", "libx264", "-preset", "fast", "-crf", "18",
            "-pix_fmt", "yuv420p",
        ]
        if has_audio:
            cmd.extend(["-c:a", "aac", "-b:a", "128k"])
        else:
            cmd.append("-an")
        cmd.append(str(out_path))
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0 or not out_path.is_file():
            raise RuntimeError(f"FFmpeg gagal memotong Scene {sc_num:02d}: {proc.stderr[-400:]}")
        snapped = (
            (idx > 0 and snapped_flags[idx - 1])
            or (idx < n_scenes - 1 and snapped_flags[idx])
        )
        results.append({
            "scene_number": int(sc_num),
            "filename": out_path.name,
            "start_seconds": round(t_cur, 2),
            "duration_seconds": round(seg_dur, 2),
            "cut_snapped": snapped,
        })
    return results


def create_flow_blueprint(jobs_root: Path) -> Blueprint:
    """Build an isolated Flask Blueprint for the Guided 4-Step Cinematic Flow Studio."""
    bp = Blueprint("flow_studio", __name__)
    root = Path(jobs_root)
    assembly_lock = threading.Lock()
    assembly_states: dict[str, dict[str, Any]] = {}

    def _job_summary(job_dir: Path) -> dict[str, Any] | None:
        ep_path = job_dir / "episode.json"
        if not ep_path.is_file():
            return None
        try:
            ep = json.loads(ep_path.read_text(encoding="utf-8"))
        except Exception:
            return None
        scenes = ep.get("scenes") if isinstance(ep.get("scenes"), list) else []
        kit_dir = job_dir / "flow_kit"
        refs_dir = kit_dir / "references"
        ref_files = (
            sorted(p.name for p in refs_dir.iterdir() if p.is_file() and p.suffix.lower() in _IMAGE_EXTS)
            if refs_dir.is_dir() else []
        )
        disc = discover_imported_clips(job_dir, len(scenes)) if scenes else {
            "found_count": 0, "expected_count": 0, "complete": False, "missing_scenes": [], "clips": {}
        }
        vo = _find_voiceover_file(job_dir)
        bgm = _find_bgm_file(job_dir)
        vo_dur = _probe_duration(vo)
        return {
            "job_id": job_dir.name,
            "topic": str(ep.get("topic") or ep.get("title") or job_dir.name),
            "scene_count": len(scenes),
            "target_duration_seconds": ep.get("target_duration_seconds"),
            "has_flow_kit": (kit_dir / "flow_prompts.json").is_file(),
            "has_voiceover": vo is not None,
            "voiceover_name": vo.name if vo else None,
            "voiceover_duration": vo_dur,
            "ref_images": ref_files,
            "has_bgm": bgm is not None,
            "bgm_name": bgm.name if bgm else None,
            "clips_found": disc["found_count"],
            "clips_expected": disc["expected_count"],
            "clips_complete": disc["complete"],
            "has_film": (job_dir / "film.mp4").is_file(),
            "assembly_state": assembly_states.get(job_dir.name, {"status": "idle"}),
        }

    @bp.route("/flow-studio")
    def flow_studio_page() -> Response:
        return Response(_FLOW_STUDIO_HTML, mimetype="text/html; charset=utf-8")

    @bp.route("/api/flow/topics")
    def api_list_topics():
        pillar = request.args.get("pillar", "all")
        return jsonify({"topics": get_curated_topics(pillar)})

    @bp.route("/api/flow/topics/generate", methods=["POST"])
    def api_generate_topics():
        body = request.get_json(silent=True) or {}
        count = max(3, min(10, int(body.get("count") or 6)))
        focus = str(body.get("focus") or "any")
        try:
            topics = generate_fresh_viral_topics_via_gemini(count=count, focus=focus)
            return jsonify({"topics": topics, "source": "gemini_api"})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    @bp.route("/api/flow/tts-engines")
    def api_tts_engines():
        return jsonify({"engines": detect_available_engines()})

    @bp.route("/api/flow/stock/search")
    def api_stock_search():
        q = request.args.get("q", "").strip()
        if not q:
            return jsonify({"results": [], "providers": check_stock_providers()})
        return jsonify({"results": search_stock_media(q, limit=6), "providers": check_stock_providers()})

    @bp.route("/api/flow/jobs/<job_id>/stock-pick", methods=["POST"])
    def api_stock_pick(job_id: str):
        jdir = _safe_job_dir(root, job_id)
        if not jdir:
            return jsonify({"error": "Job not found"}), 404
        body = request.get_json(silent=True) or {}
        url = str(body.get("download_url") or "").strip()
        sc_num = int(body.get("scene_number") or 1)
        ext = str(body.get("ext") or ".mp4").strip()
        if not url:
            return jsonify({"error": "URL unduhan kosong"}), 400
        try:
            dest = download_stock_to_scene(url, jdir, sc_num, ext=ext)
            ep = json.loads((jdir / "episode.json").read_text(encoding="utf-8"))
            disc = discover_imported_clips(jdir, len(ep.get("scenes") or []))
            return jsonify({"status": "STOCK_SAVED", "file": dest.name, "clips_status": disc})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    @bp.route("/api/flow/jobs/<job_id>/generate-scene-image", methods=["POST"])
    def api_generate_scene_image(job_id: str):
        jdir = _safe_job_dir(root, job_id)
        if not jdir:
            return jsonify({"error": "Job not found"}), 404
        body = request.get_json(silent=True) or {}
        sc_num = int(body.get("scene_number") or 1)
        prompt = str(body.get("prompt") or "").strip()
        if not prompt:
            return jsonify({"error": "Prompt adegan kosong"}), 400
        clips_dir = jdir / "flow_kit" / "clips"
        clips_dir.mkdir(parents=True, exist_ok=True)
        for old in clips_dir.glob(f"scene_{sc_num:02d}.*"):
            old.unlink(missing_ok=True)
        out_path = clips_dir / f"scene_{sc_num:02d}.png"
        try:
            res = generate_reference_image_via_gemini(prompt, out_path)
            ep = json.loads((jdir / "episode.json").read_text(encoding="utf-8"))
            disc = discover_imported_clips(jdir, len(ep.get("scenes") or []))
            return jsonify({"status": "SCENE_IMAGE_READY", "file": out_path.name, "clips_status": disc, **res})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    @bp.route("/api/flow/connections")
    def api_connections():
        return jsonify(check_studio_connections())

    @bp.route("/api/flow/jobs")
    def api_list_jobs():
        root.mkdir(parents=True, exist_ok=True)
        items: list[dict[str, Any]] = []
        for entry in sorted(root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if entry.is_dir():
                summary = _job_summary(entry)
                if summary is not None:
                    items.append(summary)
        return jsonify({"jobs": items, "jobs_root": str(root), "connections": check_studio_connections()})

    @bp.route("/api/flow/create-episode", methods=["POST"])
    def api_create_episode():
        body = request.get_json(silent=True) or {}
        topic = str(body.get("topic") or "").strip()
        pillar = str(body.get("pillar") or "history").strip()
        language = str(body.get("language") or "English").strip()
        provider = str(body.get("provider") or "auto").strip().lower()
        auto_tts = bool(body.get("auto_tts", True))
        if not topic:
            return jsonify({"error": "Masukkan topik terlebih dahulu."}), 400
        try:
            res = generate_episode_via_gemini(root, topic, pillar=pillar, language=language, provider=provider)
            tts_res = None
            tts_error = None
            if auto_tts:
                try:
                    tts_res = generate_voiceover_for_job(Path(res["job_dir"]))
                except Exception as exc:
                    tts_error = str(exc)
            return jsonify({
                "status": "EPISODE_CREATED",
                **res,
                "tts": tts_res,
                "tts_error": tts_error,
            }), 201
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    @bp.route("/api/flow/jobs/<job_id>")
    def api_job_detail(job_id: str):
        jdir = _safe_job_dir(root, job_id)
        if not jdir:
            return jsonify({"error": f"Job not found: {job_id}"}), 404
        summary = _job_summary(jdir)
        if summary is None:
            return jsonify({"error": f"episode.json missing in {job_id}"}), 404

        kit_dir = jdir / "flow_kit"
        bible = None
        prompts = None
        if (kit_dir / "character_bible.json").is_file():
            bible = json.loads((kit_dir / "character_bible.json").read_text(encoding="utf-8"))
        if (kit_dir / "flow_prompts.json").is_file():
            prompts = json.loads((kit_dir / "flow_prompts.json").read_text(encoding="utf-8"))

        disc = discover_imported_clips(jdir, summary["scene_count"])
        return jsonify({
            "summary": summary,
            "character_bible": bible,
            "flow_prompts": prompts,
            "clips_status": disc,
            "assembly_state": assembly_states.get(job_id, {"status": "idle"}),
        })

    @bp.route("/api/flow/jobs/<job_id>/tts", methods=["POST"])
    def api_generate_tts(job_id: str):
        jdir = _safe_job_dir(root, job_id)
        if not jdir:
            return jsonify({"error": f"Job not found: {job_id}"}), 404
        body = request.get_json(silent=True) or {}
        engine = str(body.get("engine") or "pocket_tts").strip()
        voice = str(body.get("voice") or "alba").strip()
        rate = str(body.get("rate") or "+4%").strip()
        try:
            txt_path = jdir / "narration_full.txt"
            if not txt_path.is_file():
                ep = json.loads((jdir / "episode.json").read_text(encoding="utf-8"))
                narr = str(ep.get("narration") or "").strip() or " ".join(
                    str(s.get("narration_segment") or "").strip() for s in (ep.get("scenes") or [])
                )
                txt_path.write_text(narr.strip() + "\n", encoding="utf-8")
            text = txt_path.read_text(encoding="utf-8").strip()
            res = synthesize_voiceover(text, jdir / "voiceover.wav", engine=engine, voice=voice, rate=rate)
            return jsonify({"status": "TTS_READY", **res})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    @bp.route("/api/flow/jobs/<job_id>/voiceover")
    def api_serve_voiceover(job_id: str):
        jdir = _safe_job_dir(root, job_id)
        if not jdir:
            return jsonify({"error": "Job not found"}), 404
        vo = _find_voiceover_file(jdir)
        if not vo:
            return jsonify({"error": "Voiceover belum ada"}), 404
        return send_file(vo, conditional=True)

    @bp.route("/api/flow/jobs/<job_id>/export", methods=["POST"])
    def api_export_kit(job_id: str):
        jdir = _safe_job_dir(root, job_id)
        if not jdir:
            return jsonify({"error": f"Job not found: {job_id}"}), 404
        ep_path = jdir / "episode.json"
        if not ep_path.is_file():
            return jsonify({"error": "episode.json missing"}), 404
        body = request.get_json(silent=True) or {}
        style = str(body.get("style") or "viral_history_25d")
        episode = json.loads(ep_path.read_text(encoding="utf-8"))
        kit = export_flow_kit(jdir, episode, style_preset=style)
        return jsonify({"status": "FLOW_KIT_EXPORTED", **kit})

    @bp.route("/api/flow/jobs/<job_id>/generate-ref", methods=["POST"])
    def api_generate_ref_image(job_id: str):
        jdir = _safe_job_dir(root, job_id)
        if not jdir:
            return jsonify({"error": f"Job not found: {job_id}"}), 404
        body = request.get_json(silent=True) or {}
        filename = re.sub(r"[^A-Za-z0-9._-]", "_", str(body.get("filename") or "ref_01_protagonist.png"))
        prompt = str(body.get("prompt") or "").strip()
        if not prompt:
            return jsonify({"error": "Prompt gambar kosong."}), 400
        out_path = jdir / "flow_kit" / "references" / filename
        try:
            res = generate_reference_image_via_gemini(prompt, out_path)
            return jsonify({"status": "REF_IMAGE_GENERATED", "filename": filename, **res})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    @bp.route("/api/flow/jobs/<job_id>/upload-ref", methods=["POST"])
    def api_upload_ref(job_id: str):
        jdir = _safe_job_dir(root, job_id)
        if not jdir:
            return jsonify({"error": "Job not found"}), 404
        fobj = request.files.get("file")
        if not fobj or not fobj.filename:
            return jsonify({"error": "File gambar tidak ditemukan"}), 400
        ext = Path(fobj.filename).suffix.lower()
        if ext not in _IMAGE_EXTS:
            return jsonify({"error": f"Format gambar tidak didukung: {ext}"}), 400
        target_name = re.sub(r"[^A-Za-z0-9._-]", "_", request.form.get("filename") or fobj.filename)
        refs_dir = jdir / "flow_kit" / "references"
        refs_dir.mkdir(parents=True, exist_ok=True)
        dest = refs_dir / target_name
        fobj.save(str(dest))
        return jsonify({"status": "REF_UPLOADED", "filename": target_name})

    @bp.route("/api/flow/jobs/<job_id>/ref/<filename>")
    def api_serve_ref(job_id: str, filename: str):
        jdir = _safe_job_dir(root, job_id)
        if not jdir or not _SAFE_JOB_RE.match(filename):
            return jsonify({"error": "Not found"}), 404
        p = jdir / "flow_kit" / "references" / filename
        if not p.is_file():
            return jsonify({"error": "Reference image not found"}), 404
        return send_file(p)

    @bp.route("/api/flow/jobs/<job_id>/clip/<filename>")
    def api_serve_clip(job_id: str, filename: str):
        jdir = _safe_job_dir(root, job_id)
        if not jdir or not _SAFE_JOB_RE.match(filename):
            return jsonify({"error": "Not found"}), 404
        clips_dir = (jdir / "flow_kit" / "clips").resolve()
        p = (clips_dir / filename).resolve()
        try:
            p.relative_to(clips_dir)
        except ValueError:
            return jsonify({"error": "Invalid clip path"}), 400
        if not p.is_file() or p.suffix.lower() not in (_VIDEO_EXTS | _IMAGE_EXTS):
            return jsonify({"error": "Clip asset not found"}), 404
        return send_file(p, conditional=True)

    @bp.route("/api/flow/jobs/<job_id>/upload-clip", methods=["POST"])
    def api_upload_clip(job_id: str):
        jdir = _safe_job_dir(root, job_id)
        if not jdir:
            return jsonify({"error": f"Job not found: {job_id}"}), 404
        clips_dir = jdir / "flow_kit" / "clips"
        clips_dir.mkdir(parents=True, exist_ok=True)

        uploaded = request.files.getlist("files") or request.files.getlist("file")
        if not uploaded:
            return jsonify({"error": "No video file uploaded"}), 400

        scene_override = request.form.get("scene_number", "").strip()
        saved: list[str] = []
        skipped: list[str] = []
        for fobj in uploaded:
            orig_name = Path(fobj.filename or "").name
            ext = Path(orig_name).suffix.lower()
            if ext not in (_VIDEO_EXTS | _IMAGE_EXTS):
                skipped.append(orig_name or "unnamed")
                continue
            if scene_override.isdigit() and len(uploaded) == 1:
                dest_name = f"scene_{int(scene_override):02d}{ext}"
            else:
                dest_name = re.sub(r"[^A-Za-z0-9._-]", "_", orig_name)
            dest = clips_dir / dest_name
            fobj.save(str(dest))
            saved.append(dest_name)

        ep = json.loads((jdir / "episode.json").read_text(encoding="utf-8"))
        scene_count = len(ep.get("scenes") or [])
        disc = discover_imported_clips(jdir, scene_count)
        return jsonify({"saved": saved, "skipped": skipped, "clips_status": disc})


    @bp.route("/api/flow/jobs/<job_id>/upload-packed", methods=["POST"])
    def api_upload_packed(job_id: str):
        jdir = _safe_job_dir(root, job_id)
        if not jdir:
            return jsonify({"error": f"Job not found: {job_id}"}), 404
        fobj = request.files.get("file")
        if not fobj or not fobj.filename:
            return jsonify({"error": "Pilih file MP4 hasil Packed Clip terlebih dahulu."}), 400
        ext = Path(fobj.filename).suffix.lower()
        if ext not in _VIDEO_EXTS:
            return jsonify({"error": f"Format tidak didukung ({ext}). Unggah file video MP4/MOV/WebM."}), 400

        pack_num_raw = str(request.form.get("pack_number") or "").strip()
        if not pack_num_raw.isdigit():
            return jsonify({"error": "pack_number tidak valid."}), 400
        pack_num = int(pack_num_raw)

        prompts_path = jdir / "flow_kit" / "flow_prompts.json"
        if not prompts_path.is_file():
            return jsonify({"error": "flow_prompts.json belum ada. Klik Perbarui Prompt ke v6.5 dulu."}), 404
        fp = json.loads(prompts_path.read_text(encoding="utf-8"))
        packs = fp.get("packed_clips") or []
        pack = next((p for p in packs if int(p.get("pack_number") or 0) == pack_num), None)
        if not pack:
            return jsonify({"error": f"Pack #{pack_num} tidak ditemukan di flow_prompts.json."}), 404

        scene_nums = [int(n) for n in (pack.get("scene_numbers") or [])]
        shots_by_num = {int(s["scene_number"]): s for s in (fp.get("shots") or [])}
        weights = [float((shots_by_num.get(n) or {}).get("target_duration_seconds") or 4.5) for n in scene_nums]

        tmp_dir = jdir / "flow_kit" / "_tmp_packed"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp_vid = tmp_dir / f"pack_{pack_num:02d}{ext}"
        try:
            fobj.save(str(tmp_vid))
            sliced = split_packed_video_into_scenes(tmp_vid, jdir / "flow_kit" / "clips", scene_nums, weights)
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500
        finally:
            try:
                if tmp_vid.exists():
                    tmp_vid.unlink()
            except OSError:
                pass

        ep = json.loads((jdir / "episode.json").read_text(encoding="utf-8"))
        disc = discover_imported_clips(jdir, len(ep.get("scenes") or []))
        return jsonify({
            "status": "PACKED_SPLIT_OK",
            "pack_number": pack_num,
            "sliced": sliced,
            "clips_status": disc,
        })

    @bp.route("/api/flow/jobs/<job_id>/upload-bgm", methods=["POST"])
    def api_upload_bgm(job_id: str):
        jdir = _safe_job_dir(root, job_id)
        if not jdir:
            return jsonify({"error": f"Job not found: {job_id}"}), 404
        fobj = request.files.get("file")
        if not fobj or not fobj.filename:
            return jsonify({"error": "No audio file uploaded"}), 400
        ext = Path(fobj.filename).suffix.lower()
        if ext not in _AUDIO_EXTS:
            return jsonify({"error": f"Unsupported audio format: {ext}"}), 400
        audio_dir = jdir / "flow_kit" / "audio"
        audio_dir.mkdir(parents=True, exist_ok=True)
        for old in audio_dir.iterdir():
            if old.is_file() and old.suffix.lower() in _AUDIO_EXTS:
                old.unlink(missing_ok=True)
        dest = audio_dir / f"bgm{ext}"
        fobj.save(str(dest))
        return jsonify({"status": "BGM_SAVED", "bgm_name": dest.name})

    @bp.route("/api/flow/jobs/<job_id>/assemble", methods=["POST"])
    def api_assemble(job_id: str):
        jdir = _safe_job_dir(root, job_id)
        if not jdir:
            return jsonify({"error": f"Job not found: {job_id}"}), 404
        if not assembly_lock.acquire(blocking=False):
            return jsonify({"error": "Proses render lain masih berjalan (aturan CPU-first concurrency = 1)."}), 409

        body = request.get_json(silent=True) or {}
        width = int(body.get("width") or 720)
        height = int(body.get("height") or 1280)
        prefer_whisper = bool(body.get("prefer_whisper", True))
        burn_captions = bool(body.get("burn_captions", True))
        use_bgm = bool(body.get("use_bgm", True))
        enable_auto_sfx = bool(body.get("enable_auto_sfx", True))

        vo = _find_voiceover_file(jdir)
        bgm = _find_bgm_file(jdir) if use_bgm else None
        assembly_states[job_id] = {
            "status": "running",
            "detail": f"Merakit {width}x{height} @ 24fps (FFmpeg CPU-first)...",
        }

        def _worker() -> None:
            try:
                res = assemble_cinematic_episode(
                    jdir,
                    bgm_path=bgm,
                    voiceover_path=vo,
                    config=AssemblyConfig(
                        width=width,
                        height=height,
                        fps=24,
                        prefer_whisper=prefer_whisper,
                        burn_captions=burn_captions,
                        enable_auto_sfx=enable_auto_sfx,
                    ),
                )
                assembly_states[job_id] = {"status": "done", "result": res}
            except Exception as exc:
                assembly_states[job_id] = {"status": "error", "error": str(exc)}
            finally:
                assembly_lock.release()

        threading.Thread(target=_worker, daemon=True, name=f"flow-asm-{job_id}").start()
        return jsonify({"status": "started", "job_id": job_id, "resolution": f"{width}x{height}"}), 202

    @bp.route("/api/flow/jobs/<job_id>/film.mp4")
    def api_serve_film(job_id: str):
        jdir = _safe_job_dir(root, job_id)
        if not jdir:
            return jsonify({"error": f"Job not found: {job_id}"}), 404
        film = jdir / "film.mp4"
        if not film.is_file():
            return jsonify({"error": "film.mp4 not assembled yet"}), 404
        return send_file(film, mimetype="video/mp4", conditional=True)

    return bp


_FLOW_STUDIO_HTML = """<!doctype html>
<html lang="id">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>TerraMind · Cinematic Flow Studio (4-Mode v6.6 Auto-Split)</title>
<style>
:root{
  --bg:#0b1117;--surface:#121a23;--surface-2:#17222d;--border:#243342;
  --text:#edf2f7;--text-2:#b6c6d6;--muted:#8096ab;
  --teal:#5eead4;--teal-dim:rgba(94,234,212,.12);
  --gold:#fbbf24;--gold-dim:rgba(251,191,36,.12);
  --green:#4ade80;--green-dim:rgba(74,222,128,.12);
  --red:#f87171;--red-dim:rgba(248,113,113,.13);
  --radius:12px;
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:14.5px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,sans-serif}
a{color:var(--teal);text-decoration:none}
a:hover{text-decoration:underline}
header{position:sticky;top:0;z-index:20;background:rgba(11,17,23,.94);backdrop-filter:blur(10px);border-bottom:1px solid var(--border);padding:14px 28px;display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap}
.brand{font-weight:700;font-size:17px;display:flex;align-items:center;gap:10px}
.conn-pills{display:flex;gap:8px;flex-wrap:wrap}
.badge{display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border-radius:999px;font-size:12px;font-weight:600}
.ok{background:var(--green-dim);color:var(--green)}
.warn{background:var(--gold-dim);color:var(--gold)}
.err{background:var(--red-dim);color:var(--red)}
.container{max-width:1180px;margin:0 auto;padding:24px 28px 72px}

/* Stepper */
.stepper{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:24px}
@media(max-width:780px){.stepper{grid-template-columns:1fr 1fr}}
.step-tab,.mode-btn{background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:12px 14px;cursor:pointer;text-align:left;color:var(--text-2);transition:.15s}
.step-tab:hover,.mode-btn:hover{border-color:var(--teal)}
.step-tab.active,.mode-btn.active{background:var(--surface-2);border-color:var(--teal);color:var(--text);box-shadow:0 0 0 1px var(--teal)}
.step-num{font-size:11px;text-transform:uppercase;letter-spacing:.08em;color:var(--muted);display:flex;justify-content:space-between}
.step-title{font-weight:700;font-size:14.5px;margin-top:4px}

.panel{display:none}
.panel.active{display:block}
.card{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);padding:22px;margin-bottom:18px}
.card h2{margin:0 0 8px;font-size:18px}
.card p.sub{margin:0 0 16px;color:var(--muted);font-size:13.5px}
.row{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
input[type=text],select{background:var(--surface-2);color:var(--text);border:1px solid var(--border);border-radius:8px;padding:10px 12px;font:inherit}
input[type=text]{flex:1;min-width:260px}
button{background:var(--surface-2);color:var(--text);border:1px solid var(--border);border-radius:8px;padding:10px 15px;cursor:pointer;font:inherit;font-weight:600;transition:.15s}
button:hover{border-color:var(--teal);color:var(--teal)}
button.primary{background:var(--teal);color:#06231f;border-color:var(--teal)}
button.primary:hover{filter:brightness(1.08);color:#06231f}
button.gold{background:var(--gold);color:#231804;border-color:var(--gold)}
button:disabled{opacity:.45;cursor:not-allowed}
.nav-footer{display:flex;justify-content:space-between;margin-top:18px;padding-top:16px;border-top:1px solid var(--border)}
.grid-2{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:16px}
.scene-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px;margin-top:14px}
.scene-card{background:#0d141c;border:1px solid var(--border);border-radius:10px;padding:14px;display:flex;flex-direction:column;gap:8px}
.scene-card.ready{border-color:rgba(74,222,128,.55)}
.prompt-text{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;color:var(--text-2);background:#090e14;border:1px solid var(--border);border-radius:8px;padding:10px;max-height:110px;overflow:auto;white-space:pre-wrap}
.dropzone{border:2px dashed var(--border);border-radius:10px;padding:22px;text-align:center;background:rgba(23,34,45,.45);transition:.15s}
.dropzone.drag{border-color:var(--teal);background:var(--teal-dim)}
.progress-bar{height:8px;background:#0b1117;border-radius:999px;overflow:hidden;border:1px solid var(--border);margin:10px 0 14px}
.progress-fill{height:100%;background:linear-gradient(90deg,var(--teal),var(--gold));transition:width .3s}
.ref-preview{width:100%;max-height:240px;object-fit:contain;background:#090e14;border-radius:8px;border:1px solid var(--border)}
.clip-thumb-wrap{display:flex;align-items:center;gap:10px;background:#090e14;border:1px solid var(--border);border-radius:8px;padding:6px 8px}
video.clip-thumb,img.clip-thumb{width:72px;height:128px;max-width:72px;object-fit:cover;border-radius:6px;border:1px solid var(--border);background:#000;flex-shrink:0;display:block}
video{width:100%;max-width:340px;background:#000;border-radius:12px;border:1px solid var(--border);display:block}
audio{width:100%;max-width:440px}
.muted{color:var(--muted);font-size:13px}
label.chk{display:inline-flex;align-items:center;gap:6px;font-size:13.5px;color:var(--text-2);cursor:pointer}
</style>
</head>
<body>
<header>
  <div class="brand">
    <span>TerraMind · Guided Flow Studio</span>
    <span class="pill ok" style="background:rgba(124,92,255,.18);color:#c4b5fd;border-color:rgba(124,92,255,.45)">v6.6 · Auto-Split</span>
    <div id="connPills" class="conn-pills"></div>
  </div>
  <div class="row">
    <a href="https://flow.google.com/" target="_blank" rel="noopener">Google Flow ↗</a>
    <a href="/" style="padding:6px 12px;border:1px solid var(--border);border-radius:8px">Screening Room (QA &amp; Approval)</a>
  </div>
</header>

<div class="container">
  <!-- Active Episode Bar -->
  <div class="row" style="justify-content:space-between;margin-bottom:16px">
    <div class="row">
      <strong>Episode Aktif:</strong>
      <select id="jobSelect" style="min-width:300px"></select>
      <button id="refreshBtn" type="button">Refresh</button>
    </div>
    <div id="topStatus" class="row"></div>
  </div>

  <!-- 4-Mode Production Selector -->
  <div class="card" style="padding:14px 18px;margin-bottom:16px">
    <div class="row" style="justify-content:space-between;margin-bottom:8px">
      <strong>Pilih Mode Produksi (Semua Strict 60–90 Detik &amp; Aman Monetisasi YT/FB):</strong>
      <span id="modeBadge" class="badge ok">Mode 4 · Google Flow / Hybrid</span>
    </div>
    <div class="stepper" style="margin-bottom:0">
      <button type="button" class="mode-btn" data-mode="comic25d"><div class="step-num"><span>Mode 1 · 0 Kredit</span></div><div class="step-title">2.5D Komik + Auto-SFX</div></button>
      <button type="button" class="mode-btn" data-mode="water2d"><div class="step-num"><span>Mode 2 · 0 Kredit</span></div><div class="step-title">Water 2D Science</div></button>
      <button type="button" class="mode-btn" data-mode="stock"><div class="step-num"><span>Mode 3 · 0 Kredit</span></div><div class="step-title">Stock Pexels &amp; NASA</div></button>
      <button type="button" class="mode-btn active" data-mode="flow"><div class="step-num"><span>Mode 4 · Flagship</span></div><div class="step-title">Google Flow / Hybrid</div></button>
    </div>
    <div id="modeGuideBox" style="margin-top:10px;padding:10px 12px;background:#090e14;border:1px solid var(--border);border-radius:8px;font-size:13px" class="muted">
      <strong>Mode 4 (Google Flow / Hybrid):</strong> Gunakan Google Flow hanya untuk 3–4 adegan klimaks (<code>.mp4</code>) dan gambar 0-kredit (<code>.png</code>) untuk sisanya agar hemat kredit.
    </div>
  </div>

  <!-- 4-Step Guided Wizard Stepper -->
  <div class="stepper">
    <button class="step-tab active" data-step="1">
      <div class="step-num"><span>Langkah 1</span><span id="st1"></span></div>
      <div class="step-title">Ide, Naskah &amp; Voiceover</div>
    </button>
    <button class="step-tab" data-step="2">
      <div class="step-num"><span>Langkah 2</span><span id="st2"></span></div>
      <div class="step-title">Character Bible (Referensi)</div>
    </button>
    <button class="step-tab" data-step="3">
      <div class="step-num"><span>Langkah 3</span><span id="st3"></span></div>
      <div class="step-title" id="step3Title">Klip 9:16 (Google Flow / Hybrid)</div>
    </button>
    <button class="step-tab" data-step="4">
      <div class="step-num"><span>Langkah 4</span><span id="st4"></span></div>
      <div class="step-title">Rakit MP4 &amp; Review</div>
    </button>
  </div>

  <!-- STEP 1 -->
  <section id="panel-1" class="panel active">
    <div class="card">
      <h2>Buat Episode Baru Otomatis (Gemini API + Pocket TTS)</h2>
      <p class="sub">Ketik 1 baris topik. Localhost langsung memanggil Gemini API dari <code>.env</code> untuk menyusun skrip 75 detik + 16 adegan + Flow Kit, lalu mencetak <code>voiceover.wav</code> otomatis.</p>
      <div class="row">
        <input id="newTopic" type="text" placeholder="Contoh: How a Peasant Woman Commanded 70,000 Pirates (Zheng Yi Sao)">
        <select id="newPillar">
          <option value="history">History</option>
          <option value="science">Science</option>
          <option value="phenomena">Phenomena</option>
          <option value="psychology">Psychology</option>
          <option value="technology">Technology</option>
        </select>
        <select id="newLang">
          <option value="English">English</option>
          <option value="Indonesian">Indonesian</option>
        </select>
        <select id="newProvider" title="Pilih mesin AI pembuat skrip">
          <option value="auto">Auto Fallback (Gemini → Groq → Ollama)</option>
          <option value="ollama">Ollama Lokal (0 Internet · qwen2.5:3b)</option>
          <option value="groq">Groq API (Gratis &amp; Cepat)</option>
          <option value="openrouter">OpenRouter (Free Tier)</option>
          <option value="deploy">DeepSeek Deploy</option>
          <option value="gemini">Gemini API Saja</option>
        </select>
        <button id="createEpBtn" class="primary" type="button">Buat Episode + Voiceover</button>
      </div>
      <div id="createMsg" class="muted" style="margin-top:10px"></div>
    </div>

    <div class="card">
      <div class="row" style="justify-content:space-between;margin-bottom:6px">
        <h2 style="margin:0">Suggested Viral Topics (Formula @ZelvaStudio)</h2>
        <div class="row">
          <select id="topicFilter">
            <option value="all">Semua Kategori</option>
            <option value="history">History</option>
            <option value="science">Science</option>
            <option value="phenomena">Phenomena &amp; Survival</option>
            <option value="psychology">Heist &amp; Psychology</option>
          </select>
          <button id="genTopicsBtn" type="button">Minta 6 Ide Baru (Gemini API)</button>
        </div>
      </div>
      <p class="sub">Topik siap produksi dengan hook detik ke-1, tokoh kontras, plot twist, dan payoff angka nyata. Klik <strong>Pakai Topik Ini</strong> untuk langsung mengisi kolom di atas.</p>
      <div id="topicGrid" class="scene-grid"></div>
      <div id="topicMsg" class="muted" style="margin-top:8px"></div>
    </div>

    <div class="card">
      <h2>Narator &amp; Audio Voiceover (Multi-Engine Ekspresif)</h2>
      <p class="sub">Pilih <strong>Edge-TTS Neural</strong> (paling ekspresif, 0% beban CPU) atau <strong>Kokoro-82M ONNX</strong> (offline CPU, Apache 2.0), atau <strong>Pocket TTS</strong> bawaan. Durasi wajib 60–90 detik (strict).</p>
      <div class="row" style="margin-bottom:10px">
        <select id="ttsEngineSel" style="min-width:260px"></select>
        <select id="ttsVoiceSel" style="min-width:260px"></select>
        <select id="ttsRateSel">
          <option value="+0%">Kecepatan Normal</option>
          <option value="+4%" selected>Agak Cepat (+4% · Ritme Shorts)</option>
          <option value="+8%">Cepat (+8% · Pacing Padat)</option>
        </select>
      </div>
      <div class="row">
        <button id="genTtsBtn" class="gold" type="button">Generate / Ulangi Voiceover</button>
        <span id="voDurBadge"></span>
      </div>
      <div id="voPlayerWrap" style="margin-top:14px;display:none">
        <audio id="voPlayer" controls></audio>
      </div>
      <div id="ttsMsg" class="muted" style="margin-top:8px"></div>
      <div class="nav-footer">
        <span class="muted">Sudah punya episode &amp; voiceover? Lanjut ke Langkah 2.</span>
        <button type="button" class="primary" onclick="goStep(2)">Lanjut: Character Bible →</button>
      </div>
    </div>
  </section>

  <!-- STEP 2 -->
  <section id="panel-2" class="panel">
    <div class="card">
      <h2>Kunci Gaya &amp; Wajah Karakter (Reference Ingredients)</h2>
      <p class="sub">Generate kedua gambar referensi langsung via <strong>Gemini Image API</strong> (pakai <code>GEMINI_API_KEY</code> di <code>.env</code>), atau salin prompt untuk Nano Banana lalu upload hasilnya ke sini agar wajah &amp; kostum konsisten di seluruh klip Google Flow.</p>
      <div class="row" style="margin-bottom:14px">
        <button id="exportBtn" type="button">Refresh Prompt Flow Kit</button>
      </div>
      <div id="bibleGrid" class="grid-2"></div>
      <div id="refMsg" class="muted" style="margin-top:10px"></div>
      <div class="nav-footer">
        <button type="button" onclick="goStep(1)">← Kembali</button>
        <button type="button" class="primary" onclick="goStep(3)">Lanjut: Generate &amp; Upload Video/Gambar →</button>
      </div>
    </div>
  </section>

  <!-- STEP 3 -->
  <section id="panel-3" class="panel">
    <div class="card">
      <h2 id="step3Heading">Klip Video 9:16 Google Flow / Hybrid</h2>
      <p id="step3Sub" class="sub">Gunakan Google Flow untuk 3–4 adegan klimaks (.mp4), dan pakai gambar 0-kredit (.png) untuk adegan lainnya.</p>
      <div class="row" style="justify-content:space-between">
        <strong id="clipCounter">0 / 0 Aset Siap</strong>
        <div class="row">
          <button id="reexportKitBtn" type="button" title="Perbarui prompt ke format 4-View Sheet + 3-Blok + Packed Clips">Perbarui Prompt ke v6.5</button>
          <a id="step3ActionLink" href="https://flow.google.com/" target="_blank" rel="noopener">Buka Tab Google Flow ↗</a>
        </div>
      </div>
      <div class="progress-bar"><div id="clipProgress" class="progress-fill" style="width:0%"></div></div>

      <div id="dropzone" class="dropzone">
        <strong>Seret &amp; lepas klip MP4 atau gambar 9:16 PNG/JPG ke sini (mode Hybrid Hemat Kredit)</strong><br>
        <span class="muted">Namai <code>scene_01.mp4</code> .. <code>scene_16.mp4</code> atau upload satu per satu di kartu adegan.</span><br>
        <input id="clipInput" type="file" accept="video/mp4,video/quicktime,video/webm,image/png,image/jpeg,image/webp" multiple style="margin-top:10px">
      </div>
      <div class="row" style="margin-top:14px">
        <span class="muted">Musik Latar Orkestra (Opsional, auto-ducking):</span>
        <input id="bgmInput" type="file" accept="audio/*">
        <button id="uploadBgmBtn" type="button">Upload BGM</button>
        <span id="bgmBadge"></span>
      </div>
      <div id="uploadMsg" class="muted" style="margin-top:8px"></div>

      <details id="packedClipsBox" style="margin-top:14px;padding:12px 14px;background:#090e14;border:1px solid var(--border);border-radius:10px">
        <summary style="cursor:pointer;font-weight:700;color:var(--teal)">Mode Hemat Kredit: Packed Multi-Shot Clips (Gabung 2–3 Shot per Klip Flow / MiniMax H3)</summary>
        <p class="muted" style="margin:6px 0 10px">Hemat 50–65% kredit video dengan merender 2–3 adegan pendek sekaligus dalam 1 klip 6–9 detik bertimestamp, lalu potong &amp; unggah sebagai <code>scene_XX.mp4</code>.</p>
        <div id="packedGrid" class="scene-grid" style="margin-top:8px"></div>
      </details>

      <div id="sceneGrid" class="scene-grid"></div>

      <div class="nav-footer">
        <button type="button" onclick="goStep(2)">← Kembali</button>
        <button type="button" class="primary" onclick="goStep(4)">Lanjut: Rakit Master MP4 →</button>
      </div>
    </div>
  </section>

  <!-- STEP 4 -->
  <section id="panel-4" class="panel">
    <div class="card">
      <h2>Rakit Master 24fps &amp; Human Review</h2>
      <p class="sub">Seluruh klip disatukan secara lokal di WSL memakai FFmpeg (CPU-first, concurrency = 1) dengan transisi <em>whip pan</em>, <em>auto-ducking</em> BGM ke -16 LUFS, dan subtitle viral kuning-putih di zona aman 18% bawah.</p>
      <div class="grid-2">
        <div>
          <div style="margin-bottom:12px">
            <label class="muted" style="display:block;margin-bottom:6px">Resolusi Master</label>
            <select id="resSelect" style="width:100%">
              <option value="720x1280" selected>720×1280 @ 24fps (Blueprint QA Default — Paling Ringan)</option>
              <option value="1080x1920">1080×1920 @ 24fps (Full HD Upload)</option>
            </select>
          </div>
          <div class="row" style="flex-direction:column;align-items:flex-start;gap:8px;margin-bottom:16px">
            <label class="chk"><input type="checkbox" id="chkWhisper" checked> Gunakan Whisper Word-Level Captions (otomatis fallback jika belum terpasang)</label>
            <label class="chk"><input type="checkbox" id="chkCaptions" checked> Bakar Subtitle Viral (.ass kuning-putih outline hitam)</label>
            <label class="chk"><input type="checkbox" id="chkBgm" checked> Aktifkan Auto-Ducking BGM Orkestra</label>
            <label class="chk"><input type="checkbox" id="chkAutoSfx" checked> Aktifkan Auto-SFX Foley Lokal (Swoosh/Impact saat tanpa suara Flow)</label>
          </div>
          <button id="assembleBtn" class="primary" style="width:100%;padding:13px" type="button">Rakit Master MP4 Sekarang</button>
          <div id="assembleMsg" class="muted" style="margin-top:12px"></div>
        </div>
        <div id="playerWrap" style="display:none">
          <video id="filmPlayer" controls playsinline></video>
          <div class="row" style="margin-top:12px">
            <a id="downloadLink" download="film.mp4" style="padding:8px 14px;border:1px solid var(--border);border-radius:8px">Unduh film.mp4</a>
            <a href="/" style="padding:8px 14px;background:var(--gold);color:#231804;border-radius:8px;font-weight:700">Lanjut Human Approval →</a>
          </div>
        </div>
      </div>
      <div class="nav-footer">
        <button type="button" onclick="goStep(3)">← Kembali ke Klip</button>
        <a href="/" class="muted">Publikasi otomatis tetap nonaktif (Human Approval wajib).</a>
      </div>
    </div>
  </section>
</div>

<script>
let currentJob = null;
let activeMode = "flow";
const modeMeta = {
  comic25d: {
    badge: "Mode 1 · 2.5D Komik + Auto-SFX (0 Kredit)",
    step3: "Gambar 2.5D (0 Kredit)",
    guide: "<strong>Mode 1 (2.5D Komik + Auto-SFX · 0 Kredit):</strong> Tidak memakai Google Flow. Di <b>Langkah 3</b>, scroll ke kartu adegan lalu klik <b>Buat Gambar 0-Kredit</b> (via Gemini Image API) atau <b>Copy Prompt</b> ke Gemini/Nano Banana gratis, lalu unggah PNG/JPG.",
    s3Heading: "Gambar 2.5D Komik (0 Kredit Flow — Auto-Zoom FFmpeg)",
    s3Sub: "Mode 1 <strong>tidak memakai Google Flow</strong>. Scroll ke kartu adegan di bawah, klik <strong>Buat Gambar 0-Kredit</strong> (otomatis via Gemini Image API), atau klik <strong>Copy Prompt</strong> → buat gambar 9:16 di Gemini/Nano Banana gratis → seret PNG/JPG ke kotak upload.",
    s3LinkText: "Buka Gemini / Nano Banana Gratis ↗",
    s3LinkHref: "https://gemini.google.com/"
  },
  water2d: {
    badge: "Mode 2 · Water 2D Science (0 Kredit)",
    step3: "Auto Water 2D (Screening Room)",
    guide: '<strong>Mode 2 (Water 2D Science · 0 Kredit):</strong> Pipeline 12-agen + infografis 2D prosedural <code>atlas_local</code> berjalan otomatis tanpa Google Flow. Buka <a href="/">Screening Room Utama</a> untuk menjalankan produksi otomatis.',
    s3Heading: "Water 2D Science (Otomatis di Screening Room · 0 Kredit)",
    s3Sub: "Mode 2 <strong>tidak memakai Google Flow</strong> maupun upload manual per adegan. Klik tautan di kanan untuk membuka <strong>Screening Room Utama (/)</strong> dan jalankan render infografis 2D otomatis.",
    s3LinkText: "Buka Screening Room Utama →",
    s3LinkHref: "/"
  },
  stock: {
    badge: "Mode 3 · Stock Pexels & NASA (0 Kredit)",
    step3: "Stock Pexels & NASA (0 Kredit)",
    guide: "<strong>Mode 3 (Stock Pexels &amp; NASA · 0 Kredit):</strong> Tidak memakai Google Flow. Di <b>Langkah 3</b>, scroll ke kartu adegan lalu klik <b>Cari Stock/NASA</b> untuk menarik footage vertikal 9:16 legal (gratis) langsung masuk ke slot adegan.",
    s3Heading: "Stock Footage Vertikal 9:16 (Pexels & NASA · 0 Kredit)",
    s3Sub: "Mode 3 <strong>tidak memakai Google Flow</strong>. Scroll ke kartu adegan di bawah lalu klik <strong>Cari Stock/NASA</strong> untuk menarik video/gambar 9:16 legal gratis langsung ke slot adegan.",
    s3LinkText: "Buka Pexels (Opsional) ↗",
    s3LinkHref: "https://www.pexels.com/videos/"
  },
  flow: {
    badge: "Mode 4 · Google Flow / Hybrid",
    step3: "Klip 9:16 (Google Flow / Hybrid)",
    guide: "<strong>Mode 4 (Google Flow / Hybrid):</strong> Gunakan Google Flow hanya untuk 3–4 adegan klimaks (<code>.mp4</code>) dan gambar 0-kredit (<code>.png</code>) untuk adegan sisanya di <b>Langkah 3</b> agar hemat kredit.",
    s3Heading: "Klip Video 9:16 Google Flow / Hybrid (Hemat Kredit)",
    s3Sub: "Gunakan Google Flow hanya untuk 3–4 adegan klimaks (<code>.mp4</code>), dan gunakan tombol <strong>Buat Gambar 0-Kredit</strong> (<code>.png</code>) di kartu adegan bawah untuk adegan sisanya agar hemat kredit.",
    s3LinkText: "Buka Tab Google Flow ↗",
    s3LinkHref: "https://flow.google.com/"
  }
};
function applyMode(mode) {
  if (!modeMeta[mode]) mode = "flow";
  activeMode = mode;
  document.querySelectorAll(".mode-btn").forEach(x => x.classList.toggle("active", x.dataset.mode === mode));
  const m = modeMeta[mode];
  const badgeEl = document.getElementById("modeBadge");
  if (badgeEl) badgeEl.textContent = m.badge;
  const guideEl = document.getElementById("modeGuideBox");
  if (guideEl) guideEl.innerHTML = m.guide;
  const s3El = document.getElementById("step3Title");
  if (s3El) s3El.textContent = m.step3;
  const hEl = document.getElementById("step3Heading");
  if (hEl) hEl.textContent = m.s3Heading;
  const subEl = document.getElementById("step3Sub");
  if (subEl) subEl.innerHTML = m.s3Sub;
  const lnkEl = document.getElementById("step3ActionLink");
  if (lnkEl) {
    lnkEl.textContent = m.s3LinkText;
    lnkEl.href = m.s3LinkHref;
    lnkEl.target = (m.s3LinkHref === "/") ? "_self" : "_blank";
  }
  if (currentJob) loadJobDetail(currentJob);
}
document.querySelectorAll(".mode-btn").forEach(b => {
  b.addEventListener("click", () => applyMode(b.dataset.mode));
});
let pollTimer = null;

function goStep(n) {
  if (!Number.isFinite(n)) return;
  document.querySelectorAll(".step-tab[data-step]").forEach(t => t.classList.toggle("active", Number(t.dataset.step) === n));
  document.querySelectorAll(".panel").forEach(p => p.classList.toggle("active", p.id === `panel-${n}`));
}
document.querySelectorAll(".step-tab[data-step]").forEach(t => {
  t.addEventListener("click", () => goStep(Number(t.dataset.step)));
});

async function copyAndMaybeOpen(text, btn, url) {
  await navigator.clipboard.writeText(text);
  const old = btn.textContent;
  btn.textContent = "Tersalin ✓";
  setTimeout(() => btn.textContent = old, 1400);
  if (url) window.open(url, "_blank", "noopener");
}

function renderConnections(c) {
  if (!c) return;
  document.getElementById("connPills").innerHTML = `
    <span class="badge ${c.gemini_api_connected ? 'ok' : 'err'}">Gemini API: ${c.gemini_api_connected ? 'Terhubung ✓' : 'Key Belum Ada'}</span>
    <span class="badge ${c.ollama_ready ? 'ok' : 'warn'}">Ollama Lokal: ${c.ollama_ready ? 'Aktif ✓' : 'Off'}</span>
    ${c.groq_connected ? '<span class="badge ok">Groq: Siap ✓</span>' : ''}
    ${c.openrouter_connected ? '<span class="badge ok">OpenRouter: Siap ✓</span>' : ''}
    ${c.deploy_connected ? '<span class="badge ok">Deploy: Siap ✓</span>' : ''}
    <span class="badge ${c.pocket_tts_ready ? 'ok' : 'warn'}">Pocket TTS: ${c.pocket_tts_ready ? 'Siap' : 'Cek .venv'}</span>
    <span class="badge ${c.ffmpeg_ready ? 'ok' : 'err'}">FFmpeg: ${c.ffmpeg_ready ? 'Siap' : 'Tidak Ada'}</span>
  `;
}

async function loadJobs(selectId) {
  const r = await fetch("/api/flow/jobs");
  const d = await r.json();
  renderConnections(d.connections);
  const sel = document.getElementById("jobSelect");
  sel.innerHTML = "";
  if (!d.jobs.length) {
    sel.innerHTML = '<option value="">Belum ada episode — buat di Langkah 1</option>';
    return;
  }
  for (const j of d.jobs) {
    const opt = document.createElement("option");
    opt.value = j.job_id;
    opt.textContent = `${j.job_id} (${j.clips_found}/${j.clips_expected} klip)`;
    sel.appendChild(opt);
  }
  currentJob = selectId || currentJob || d.jobs[0].job_id;
  sel.value = currentJob;
  await loadJobDetail(currentJob);
}

async function loadJobDetail(jobId) {
  if (!jobId) return;
  currentJob = jobId;
  const r = await fetch(`/api/flow/jobs/${encodeURIComponent(jobId)}`);
  const d = await r.json();
  if (d.error) return;

  const s = d.summary;
  const clips = (d.clips_status && d.clips_status.clips) || {};
  document.getElementById("st1").textContent = s.has_voiceover ? "✓" : "•";
  document.getElementById("st2").textContent = (s.ref_images && s.ref_images.length >= 2) ? "✓" : `${(s.ref_images||[]).length}/2`;
  document.getElementById("st3").textContent = s.clips_complete ? "✓" : `${s.clips_found}/${s.clips_expected}`;
  document.getElementById("st4").textContent = s.has_film ? "✓" : "•";

  document.getElementById("topStatus").innerHTML = `
    <span class="badge ${s.has_voiceover ? 'ok' : 'warn'}">VO: ${s.voiceover_duration ? s.voiceover_duration + 's' : (s.has_voiceover ? 'Ada' : 'Belum')}</span>
    <span class="badge ${s.clips_complete ? 'ok' : 'warn'}">Klip: ${s.clips_found}/${s.clips_expected}</span>
    <span class="badge ${s.has_film ? 'ok' : 'warn'}">Master: ${s.has_film ? 'Siap' : 'Belum'}</span>
  `;

  // Step 1 Voiceover
  const voWrap = document.getElementById("voPlayerWrap");
  const voBadge = document.getElementById("voDurBadge");
  if (s.has_voiceover) {
    voWrap.style.display = "block";
    document.getElementById("voPlayer").src = `/api/flow/jobs/${encodeURIComponent(jobId)}/voiceover?t=${Date.now()}`;
    const vd = Number(s.voiceover_duration || 0);
    const okDur = vd >= 60 && vd <= 90;
    const durLabel = !vd ? '(Belum ada)' : (vd < 60 ? '(Terlalu Pendek <60s — Buat Ulang!)' : (vd > 90 ? '(Melebihi 90s!)' : '(Aman 60–90s ✓)'));
    voBadge.innerHTML = `<span class="badge ${okDur ? 'ok' : 'err'}">Durasi: ${s.voiceover_duration || '?'} detik ${durLabel}</span>`;
  } else {
    voWrap.style.display = "none";
    voBadge.innerHTML = '<span class="badge warn">Belum ada voiceover.wav</span>';
  }

  // Step 2 Character Bible
  const bGrid = document.getElementById("bibleGrid");
  bGrid.innerHTML = "";
  const refs = (d.character_bible && d.character_bible.reference_assets) || [];
  const existingRefs = new Set(s.ref_images || []);
  for (const ref of refs) {
    const hasImg = existingRefs.has(ref.filename);
    const box = document.createElement("div");
    box.className = "scene-card" + (hasImg ? " ready" : "");
    box.innerHTML = `
      <div class="row" style="justify-content:space-between">
        <strong>${ref.filename}</strong>
        <span class="badge ${hasImg ? 'ok' : 'warn'}">${hasImg ? 'Siap ✓' : 'Belum dibuat'}</span>
      </div>
      <div class="muted">${ref.purpose}</div>
      ${hasImg ? `<img class="ref-preview" src="/api/flow/jobs/${encodeURIComponent(jobId)}/ref/${encodeURIComponent(ref.filename)}?t=${Date.now()}">` : ''}
      <div class="prompt-text"></div>
      <div class="row">
        <button type="button" class="primary gen-ref">Generate via Gemini API</button>
        <button type="button" class="copy-ref">Copy Prompt</button>
        <label style="cursor:pointer;font-size:12.5px;color:var(--teal)">Upload Manual<input type="file" accept="image/*" style="display:none" class="up-ref"></label>
      </div>
    `;
    box.querySelector(".prompt-text").textContent = ref.nano_banana_prompt;
    box.querySelector(".copy-ref").onclick = (e) => copyAndMaybeOpen(ref.nano_banana_prompt, e.target);
    box.querySelector(".gen-ref").onclick = async (e) => {
      e.target.disabled = true; e.target.textContent = "Generating...";
      document.getElementById("refMsg").textContent = `Memanggil Gemini Image API untuk ${ref.filename}...`;
      const resp = await fetch(`/api/flow/jobs/${encodeURIComponent(jobId)}/generate-ref`, {
        method:"POST", headers:{"Content-Type":"application/json"},
        body: JSON.stringify({filename: ref.filename, prompt: ref.nano_banana_prompt})
      });
      const out = await resp.json();
      document.getElementById("refMsg").textContent = out.error ? `API Error: ${out.error}` : `Berhasil membuat ${out.filename} (${out.model_used})`;
      await loadJobDetail(jobId);
    };
    box.querySelector(".up-ref").onchange = async (e) => {
      const f = e.target.files[0]; if (!f) return;
      const fd = new FormData(); fd.append("file", f); fd.append("filename", ref.filename);
      await fetch(`/api/flow/jobs/${encodeURIComponent(jobId)}/upload-ref`, {method:"POST", body:fd});
      await loadJobDetail(jobId);
    };
    bGrid.appendChild(box);
  }

  // Step 3 Clips
  const pct = s.clips_expected ? Math.round((s.clips_found / s.clips_expected) * 100) : 0;
  document.getElementById("clipCounter").textContent = `${s.clips_found} / ${s.clips_expected} Klip Siap (${pct}%)`;
  document.getElementById("clipProgress").style.width = `${pct}%`;
  document.getElementById("bgmBadge").innerHTML = s.has_bgm ? `<span class="badge ok">${s.bgm_name} ✓</span>` : '';

  const pGrid = document.getElementById("packedGrid");
  if (pGrid) {
    pGrid.innerHTML = "";
    const packs = (d.flow_prompts && d.flow_prompts.packed_clips) || [];
    if (!packs.length) {
      pGrid.innerHTML = '<div class="muted">Klik tombol <b>Perbarui Prompt ke v6.5</b> di atas untuk membuat paket Packed Clips dari episode ini.</div>';
    } else {
      const boxEl = document.getElementById("packedClipsBox");
      if (boxEl) boxEl.open = (activeMode === "flow");
      for (const pk of packs) {
        const allReady = (pk.scene_numbers || []).every(n => Boolean(clips[String(n)]));
        const pc = document.createElement("div");
        pc.className = "scene-card" + (allReady ? " ready" : "");
        const sFirst = String(pk.scene_numbers[0]).padStart(2, "0");
        const sLast = String(pk.scene_numbers[pk.scene_numbers.length - 1]).padStart(2, "0");
        pc.innerHTML = `
          <div class="row" style="justify-content:space-between">
            <strong>Pack #${pk.pack_number} · Scene ${sFirst}–${sLast}</strong>
            <span class="badge ${allReady ? 'ok' : 'warn'}">${allReady ? 'Terpotong ✓' : (pk.shot_count + ' Shot · ' + pk.recommended_clip_seconds + 's')}</span>
          </div>
          <div class="muted">Ref: ${(pk.reference_ingredients || []).join(", ")}</div>
          <div class="row" style="margin-top:auto">
            <button type="button" class="gold copy-pack">Copy Packed Prompt</button>
            <label class="primary" style="cursor:pointer;padding:6px 10px;border-radius:7px;font-size:12.5px;font-weight:600;background:var(--teal);color:#061217">Upload &amp; Auto-Potong MP4<input type="file" accept="video/mp4,video/quicktime,video/webm" style="display:none" class="up-pack"></label>
          </div>
        `;
        pc.querySelector(".copy-pack").onclick = (e) => copyAndMaybeOpen(pk.packed_prompt, e.target);
        pc.querySelector(".up-pack").onchange = async (e) => {
          const f = e.target.files[0]; if (!f) return;
          document.getElementById("uploadMsg").textContent = `Memotong Pack #${pk.pack_number} otomatis ke Scene ${sFirst}–${sLast} via FFmpeg...`;
          const fd = new FormData();
          fd.append("file", f);
          fd.append("pack_number", String(pk.pack_number));
          const resp = await fetch(`/api/flow/jobs/${encodeURIComponent(jobId)}/upload-packed`, {method:"POST", body:fd});
          const out = await resp.json();
          if (out.error) {
            document.getElementById("uploadMsg").textContent = `Auto-Potong gagal: ${out.error}`;
          } else {
            const names = (out.sliced || []).map(x => x.filename).join(", ");
            document.getElementById("uploadMsg").textContent = `Pack #${pk.pack_number} berhasil dipotong otomatis -> ${names} ✓`;
          }
          await loadJobDetail(jobId);
        };
        pGrid.appendChild(pc);
      }
    }
  }

  const sGrid = document.getElementById("sceneGrid");
  sGrid.innerHTML = "";
  const shots = (d.flow_prompts && d.flow_prompts.shots) || [];
  const previewTs = Date.now();
  for (const sh of shots) {
    const clipInfo = clips[String(sh.scene_number)] || null;
    const hasClip = Boolean(clipInfo);
    const clipFilename = clipInfo ? (clipInfo.filename || String(clipInfo.path || "").split("/").pop()) : "";
    const clipUrl = (hasClip && clipFilename)
      ? `/api/flow/jobs/${encodeURIComponent(jobId)}/clip/${encodeURIComponent(clipFilename)}?t=${previewTs}`
      : "";
    const previewHtml = clipUrl
      ? `<div class="clip-thumb-wrap">
          ${clipInfo.media_type === "image"
            ? `<img class="clip-thumb" loading="lazy" src="${clipUrl}" alt="Scene ${String(sh.scene_number).padStart(2,'0')}">`
            : `<video class="clip-thumb" preload="metadata" muted loop playsinline controls src="${clipUrl}"></video>`}
          <div class="muted" style="font-size:12px;line-height:1.4;word-break:break-all">
            <strong style="color:var(--text)">${clipFilename}</strong><br>
            ${clipInfo.width || "?"}×${clipInfo.height || "?"}${clipInfo.duration_seconds ? ` · ${clipInfo.duration_seconds}s` : " · Gambar 9:16"}
          </div>
        </div>`
      : "";
    const card = document.createElement("div");
    card.className = "scene-card" + (hasClip ? " ready" : "");
    card.innerHTML = `
      <div class="row" style="justify-content:space-between">
        <strong>Scene ${String(sh.scene_number).padStart(2,'0')} · ${sh.target_duration_seconds}s</strong>
        <span class="badge ${hasClip ? 'ok' : 'warn'}">${hasClip ? (clipInfo.media_type === 'image' ? 'Image 2.5D ✓' : 'Video ✓') : (sh.recommended_media === 'image_motion_0_credit' ? '0-Kredit PNG/MP4' : 'Hero MP4')}</span>
      </div>
      ${previewHtml}
      <div class="muted">"${sh.narration_segment}"</div>
      <div class="row" style="margin-top:auto">
        <button type="button" class="gold copy-flow">Copy Prompt</button>
        <button type="button" class="primary gen-img-btn" style="display:none">Buat Gambar 0-Kredit</button>
        <button type="button" class="primary find-stock-btn" style="display:none">Cari Stock/NASA</button>
        <label style="cursor:pointer;font-size:12.5px;color:var(--teal)">Upload Video/Gambar<input type="file" accept="video/*,image/*" style="display:none" class="up-one"></label>
      </div>
      <div class="stock-tray" style="display:none;margin-top:8px"></div>
    `;
    card.querySelector(".copy-flow").onclick = (e) => copyAndMaybeOpen(sh.flow_prompt, e.target);
    const imgBtn = card.querySelector(".gen-img-btn");
    const stkBtn = card.querySelector(".find-stock-btn");
    const tray = card.querySelector(".stock-tray");
    if (activeMode === "comic25d" || activeMode === "flow") imgBtn.style.display = "inline-block";
    if (activeMode === "stock") stkBtn.style.display = "inline-block";
    imgBtn.onclick = async () => {
      imgBtn.disabled = true; imgBtn.textContent = "Membuat...";
      const r = await fetch(`/api/flow/jobs/${encodeURIComponent(jobId)}/generate-scene-image`, {
        method:"POST", headers:{"Content-Type":"application/json"},
        body: JSON.stringify({scene_number: sh.scene_number, prompt: sh.image_prompt || sh.flow_prompt})
      });
      const out = await r.json();
      if (out.error) document.getElementById("uploadMsg").textContent = out.error;
      await loadJobs(jobId);
    };
    stkBtn.onclick = async () => {
      stkBtn.disabled = true; stkBtn.textContent = "Mencari...";
      const r = await fetch(`/api/flow/stock/search?q=${encodeURIComponent(sh.narration_segment || sh.flow_prompt)}`);
      const data = await r.json();
      tray.style.display = "grid";
      tray.style.gridTemplateColumns = "repeat(3, 1fr)";
      tray.style.gap = "6px";
      tray.innerHTML = "";
      for (const item of (data.results || [])) {
        const pick = document.createElement("button");
        pick.type = "button";
        pick.style.padding = "4px";
        pick.style.fontSize = "11px";
        pick.innerHTML = `<img src="${item.thumb_url}" style="width:100%;height:56px;object-fit:cover;border-radius:4px"><br>${item.media_type.toUpperCase()} · Pilih`;
        pick.onclick = async () => {
          pick.textContent = "Unduh...";
          await fetch(`/api/flow/jobs/${encodeURIComponent(jobId)}/stock-pick`, {
            method:"POST", headers:{"Content-Type":"application/json"},
            body: JSON.stringify({scene_number: sh.scene_number, download_url: item.download_url, ext: item.ext})
          });
          await loadJobs(jobId);
        };
        tray.appendChild(pick);
      }
      stkBtn.disabled = false; stkBtn.textContent = "Cari Stock/NASA";
    };
    card.querySelector(".up-one").onchange = async (e) => {
      const f = e.target.files[0]; if (!f) return;
      const fd = new FormData(); fd.append("file", f); fd.append("scene_number", String(sh.scene_number));
      await fetch(`/api/flow/jobs/${encodeURIComponent(jobId)}/upload-clip`, {method:"POST", body:fd});
      await loadJobs(jobId);
    };
    sGrid.appendChild(card);
  }

  // Step 4 Assembly
  const st = d.assembly_state || {status: "idle"};
  const msg = document.getElementById("assembleMsg");
  const btn = document.getElementById("assembleBtn");
  btn.disabled = (st.status === "running");
  if (st.status === "running") {
    msg.textContent = st.detail || "Merakit video...";
    if (!pollTimer) pollTimer = setInterval(() => loadJobDetail(currentJob), 2500);
  } else {
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
    if (st.status === "error") msg.innerHTML = `<span style="color:var(--red)">${st.error}</span>`;
    else if (st.status === "done") msg.innerHTML = `<span style="color:var(--green)">Selesai! ${st.result.duration_seconds}s (${st.result.resolution} @ ${st.result.fps}fps)</span>`;
    else msg.textContent = s.clips_complete ? "Semua klip lengkap — siap dirakit." : `Masih kurang ${s.clips_expected - s.clips_found} klip di Langkah 3.`;
  }

  const wrap = document.getElementById("playerWrap");
  if (s.has_film) {
    wrap.style.display = "block";
    const src = `/api/flow/jobs/${encodeURIComponent(jobId)}/film.mp4?t=${Date.now()}`;
    const vid = document.getElementById("filmPlayer");
    if (!vid.src || st.status === "done") vid.src = src;
    document.getElementById("downloadLink").href = src;
  } else {
    wrap.style.display = "none";
  }
}

document.getElementById("jobSelect").onchange = (e) => loadJobDetail(e.target.value);
document.getElementById("refreshBtn").onclick = () => loadJobs(currentJob);

document.getElementById("createEpBtn").onclick = async () => {
  const topic = document.getElementById("newTopic").value.trim();
  if (!topic) return;
  const btn = document.getElementById("createEpBtn");
  btn.disabled = true; btn.textContent = "Membuat via Gemini API...";
  document.getElementById("createMsg").textContent = "Menghasilkan skrip 75 detik, 16 adegan, Flow Kit, dan Voiceover...";
  try {
    const r = await fetch("/api/flow/create-episode", {
      method:"POST", headers:{"Content-Type":"application/json"},
      body: JSON.stringify({
        topic,
        pillar: document.getElementById("newPillar").value,
        language: document.getElementById("newLang").value,
        provider: document.getElementById("newProvider").value,
        auto_tts: true
      })
    });
    const d = await r.json();
    if (d.error) document.getElementById("createMsg").innerHTML = `<span style="color:var(--red)">${d.error}</span>`;
    else {
      document.getElementById("createMsg").innerHTML = `<span style="color:var(--green)">Berhasil! ${d.job_id} (${d.scene_count} adegan, ${d.word_count} kata, model ${d.model_used})${d.tts_error ? ' — catatan TTS: ' + d.tts_error : ''}</span>`;
      await loadJobs(d.job_id);
    }
  } finally {
    btn.disabled = false; btn.textContent = "Buat Episode + Voiceover";
  }
};

let ttsEnginesData = {};
async function loadTtsEngines() {
  const r = await fetch("/api/flow/tts-engines");
  const d = await r.json();
  ttsEnginesData = d.engines || {};
  const esel = document.getElementById("ttsEngineSel");
  esel.innerHTML = "";
  let defaultKey = "pocket_tts";
  for (const [k, meta] of Object.entries(ttsEnginesData)) {
    if (k === "edge_tts" && meta.installed) defaultKey = "edge_tts";
    else if (k === "kokoro_onnx" && meta.installed && defaultKey === "pocket_tts") defaultKey = "kokoro_onnx";
    const opt = document.createElement("option");
    opt.value = k;
    opt.textContent = `${meta.installed ? "✓ " : "(Install dulu) "}${meta.label}`;
    esel.appendChild(opt);
  }
  esel.value = defaultKey;
  populateVoices(defaultKey);
}
function populateVoices(engineKey) {
  const vsel = document.getElementById("ttsVoiceSel");
  vsel.innerHTML = "";
  const voices = (ttsEnginesData[engineKey] && ttsEnginesData[engineKey].voices) || [];
  for (const v of voices) {
    const opt = document.createElement("option");
    opt.value = v.id;
    opt.textContent = v.label;
    vsel.appendChild(opt);
  }
}
document.getElementById("ttsEngineSel").onchange = (e) => populateVoices(e.target.value);

function renderTopics(list) {
  const grid = document.getElementById("topicGrid");
  grid.innerHTML = "";
  for (const t of list) {
    const card = document.createElement("div");
    card.className = "scene-card";
    card.innerHTML = `
      <div class="row" style="justify-content:space-between">
        <span class="badge warn">${t.category || t.pillar}</span>
        <span class="muted">${t.pillar}</span>
      </div>
      <strong>${t.title}</strong>
      <div class="muted"><strong>Hook:</strong> ${t.hook_preview}</div>
      <div class="muted"><strong>Twist:</strong> ${t.twist}</div>
      <div class="row" style="margin-top:auto">
        <button type="button" class="primary use-topic">Pakai Topik Ini ↑</button>
      </div>
    `;
    card.querySelector(".use-topic").onclick = () => {
      document.getElementById("newTopic").value = t.title;
      document.getElementById("newPillar").value = t.pillar || "history";
      window.scrollTo({top: 0, behavior: "smooth"});
    };
    grid.appendChild(card);
  }
}
async function loadTopics(pillar = "all") {
  const r = await fetch(`/api/flow/topics?pillar=${encodeURIComponent(pillar)}`);
  const d = await r.json();
  renderTopics(d.topics || []);
}
document.getElementById("topicFilter").onchange = (e) => loadTopics(e.target.value);
document.getElementById("genTopicsBtn").onclick = async () => {
  const btn = document.getElementById("genTopicsBtn");
  btn.disabled = true; btn.textContent = "Mencari ide...";
  document.getElementById("topicMsg").textContent = "Meminta 6 ide viral baru ala @ZelvaStudio dari Gemini API...";
  try {
    const r = await fetch("/api/flow/topics/generate", {
      method:"POST", headers:{"Content-Type":"application/json"},
      body: JSON.stringify({count: 6, focus: document.getElementById("topicFilter").value})
    });
    const d = await r.json();
    if (d.error) document.getElementById("topicMsg").innerHTML = `<span style="color:var(--red)">${d.error}</span>`;
    else { renderTopics(d.topics || []); document.getElementById("topicMsg").textContent = "6 ide baru berhasil dibuat via Gemini API."; }
  } finally { btn.disabled = false; btn.textContent = "Minta 6 Ide Baru (Gemini API)"; }
};

document.getElementById("genTtsBtn").onclick = async () => {
  if (!currentJob) return;
  const btn = document.getElementById("genTtsBtn");
  const engine = document.getElementById("ttsEngineSel").value;
  const voice = document.getElementById("ttsVoiceSel").value;
  const rate = document.getElementById("ttsRateSel").value;
  btn.disabled = true; document.getElementById("ttsMsg").textContent = `Mencetak voiceover memakai ${engine} (${voice})...`;
  try {
    const r = await fetch(`/api/flow/jobs/${encodeURIComponent(currentJob)}/tts`, {
      method:"POST", headers:{"Content-Type":"application/json"},
      body: JSON.stringify({engine, voice, rate})
    });
    const d = await r.json();
    document.getElementById("ttsMsg").innerHTML = d.error
      ? `<span style="color:var(--red)">${d.error}</span>`
      : `<span style="color:var(--green)">Voiceover siap via ${d.engine} (${d.voice}, ${d.duration_seconds}s).</span>`;
    await loadJobDetail(currentJob);
  } finally { btn.disabled = false; }
};

document.getElementById("exportBtn").onclick = async () => {
  if (!currentJob) return;
  await fetch(`/api/flow/jobs/${encodeURIComponent(currentJob)}/export`, {
    method:"POST", headers:{"Content-Type":"application/json"},
    body: JSON.stringify({style:"viral_history_25d"})
  });
  await loadJobDetail(currentJob);
};

async function uploadClips(fileList) {
  if (!currentJob || !fileList.length) return;
  const fd = new FormData();
  for (const f of fileList) fd.append("files", f);
  document.getElementById("uploadMsg").textContent = `Mengunggah ${fileList.length} klip...`;
  const r = await fetch(`/api/flow/jobs/${encodeURIComponent(currentJob)}/upload-clip`, {method:"POST", body:fd});
  const d = await r.json();
  document.getElementById("uploadMsg").textContent = d.error ? d.error : `Tersimpan: ${(d.saved||[]).join(", ")}`;
  await loadJobs(currentJob);
}
document.getElementById("clipInput").onchange = (e) => uploadClips(e.target.files);
const dz = document.getElementById("dropzone");
dz.ondragover = (e) => { e.preventDefault(); dz.classList.add("drag"); };
dz.ondragleave = () => dz.classList.remove("drag");
dz.ondrop = (e) => { e.preventDefault(); dz.classList.remove("drag"); uploadClips(e.dataTransfer.files); };

document.getElementById("uploadBgmBtn").onclick = async () => {
  const f = document.getElementById("bgmInput").files[0];
  if (!currentJob || !f) return;
  const fd = new FormData(); fd.append("file", f);
  const r = await fetch(`/api/flow/jobs/${encodeURIComponent(currentJob)}/upload-bgm`, {method:"POST", body:fd});
  const d = await r.json();
  document.getElementById("uploadMsg").textContent = d.error ? d.error : `BGM tersimpan: ${d.bgm_name}`;
  await loadJobDetail(currentJob);
};

document.getElementById("assembleBtn").onclick = async () => {
  if (!currentJob) return;
  const [w, h] = document.getElementById("resSelect").value.split("x").map(Number);
  const r = await fetch(`/api/flow/jobs/${encodeURIComponent(currentJob)}/assemble`, {
    method:"POST", headers:{"Content-Type":"application/json"},
    body: JSON.stringify({
      width: w, height: h,
      prefer_whisper: document.getElementById("chkWhisper").checked,
      burn_captions: document.getElementById("chkCaptions").checked,
      use_bgm: document.getElementById("chkBgm").checked,
      enable_auto_sfx: document.getElementById("chkAutoSfx").checked,
    })
  });
  const d = await r.json();
  if (d.error) document.getElementById("assembleMsg").innerHTML = `<span style="color:var(--red)">${d.error}</span>`;
  else await loadJobDetail(currentJob);
};

loadTtsEngines();
loadTopics();
loadJobs();

const reexportBtn = document.getElementById("reexportKitBtn");
if (reexportBtn) {
  reexportBtn.addEventListener("click", async () => {
    if (!currentJob) return;
    reexportBtn.disabled = true;
    reexportBtn.textContent = "Memperbarui...";
    try {
      const r = await fetch(`/api/flow/jobs/${encodeURIComponent(currentJob)}/export`, {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({style: "viral_history_25d"})
      });
      const out = await r.json();
      document.getElementById("uploadMsg").textContent = out.error ? `Error: ${out.error}` : "Kit berhasil diperbarui ke format v6.5 (4-View Sheet + 3-Blok + Packed Clips) ✓";
      await loadJobDetail(currentJob);
    } finally {
      reexportBtn.disabled = false;
      reexportBtn.textContent = "Perbarui Prompt ke v6.5";
    }
  });
}

</script>
</body>
</html>
"""
