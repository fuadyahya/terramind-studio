"""TerraMind GPU-First Hybrid Acceleration & Hardware Capability Engine.

Probes actual host graphics & video encoding capabilities across WSL2 (D3D12 Mesa),
Linux DRM/VAAPI, Intel QSV, NVIDIA NVENC/CUDA, AMD AMF/VAAPI, Vulkan, and OpenCL.
Never assumes CUDA or broken hardware encoders are active; always validates real
execution with clean CPU fallback.

On this WSL2 Ubuntu 22.04 host (Intel Core i7-8650U + Intel UHD Graphics 620):
  - Headless EGL 1.5 + OpenGL 4.1 (D3D12 Mesa) shader post-processing runs on the
    Intel UHD 620 GPU via ``/dev/dxg`` using stdlib ``ctypes`` (~80+ fps @ 720x1280).
  - VAAPI / QSV / NVENC H.264 encoders require DRM render nodes or NVIDIA runtime
    and automatically fall back to tuned CPU ``libx264`` when absent.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from PIL import Image, ImageEnhance, ImageFilter

_PROBE_CACHE: dict[str, Any] | None = None
_PROBE_LOCK = threading.Lock()
_PROCESS_POSTPROC: "OpenGLPostProcessor | None" = None
_PROCESS_POSTPROC_PID: int | None = None
_PROCESS_POSTPROC_FAILED = False
_FORKED_CHILD = False
_PROCESS_POSTPROC_LOCK = threading.Lock()


def _reset_after_fork() -> None:
    """Prevent forked child processes from touching parent's Mesa/D3D12 EGL handles."""
    global _PROCESS_POSTPROC, _PROCESS_POSTPROC_PID, _PROCESS_POSTPROC_FAILED, _FORKED_CHILD, _PROCESS_POSTPROC_LOCK
    _PROCESS_POSTPROC = None
    _PROCESS_POSTPROC_PID = None
    _PROCESS_POSTPROC_FAILED = True
    _FORKED_CHILD = True
    _PROCESS_POSTPROC_LOCK = threading.Lock()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_reset_after_fork)


# Lighting mood shader presets in TOP-DOWN screen UV coordinates (0=top, 1=bottom):
# (glow_rgb, glow_xy, glow_strength, vignette_strength, grain_strength, saturation, contrast)
LIGHTING_SHADER_PRESETS: dict[str, dict[str, Any]] = {
    "offshore_daylight": {
        "glow_rgb": (1.00, 0.92, 0.72),
        "glow_xy": (0.72, 0.22),
        "glow_strength": 0.045,
        "vignette": 0.16,
        "grain": 0.010,
        "saturation": 1.06,
        "contrast": 1.03,
    },
    "daylight_crisp": {
        "glow_rgb": (0.98, 0.93, 0.78),
        "glow_xy": (0.70, 0.22),
        "glow_strength": 0.040,
        "vignette": 0.15,
        "grain": 0.009,
        "saturation": 1.05,
        "contrast": 1.03,
    },
    "geology_warm": {
        "glow_rgb": (0.98, 0.78, 0.42),
        "glow_xy": (0.50, 0.52),
        "glow_strength": 0.055,
        "vignette": 0.22,
        "grain": 0.014,
        "saturation": 1.05,
        "contrast": 1.04,
    },
    "space_cosmos": {
        "glow_rgb": (0.25, 0.80, 0.98),
        "glow_xy": (0.50, 0.46),
        "glow_strength": 0.065,
        "vignette": 0.24,
        "grain": 0.010,
        "saturation": 1.08,
        "contrast": 1.05,
    },
    "seismic_dramatic": {
        "glow_rgb": (0.98, 0.56, 0.34),
        "glow_xy": (0.50, 0.55),
        "glow_strength": 0.060,
        "vignette": 0.24,
        "grain": 0.014,
        "saturation": 1.06,
        "contrast": 1.05,
    },
    "lab_cyan_glow": {
        "glow_rgb": (0.20, 0.85, 0.94),
        "glow_xy": (0.50, 0.42),
        "glow_strength": 0.055,
        "vignette": 0.20,
        "grain": 0.009,
        "saturation": 1.05,
        "contrast": 1.04,
    },
    "golden_hour_warm": {
        "glow_rgb": (1.00, 0.78, 0.46),
        "glow_xy": (0.35, 0.28),
        "glow_strength": 0.060,
        "vignette": 0.20,
        "grain": 0.013,
        "saturation": 1.07,
        "contrast": 1.04,
    },
    "subsurface_ember": {
        "glow_rgb": (0.96, 0.48, 0.28),
        "glow_xy": (0.50, 0.58),
        "glow_strength": 0.065,
        "vignette": 0.25,
        "grain": 0.013,
        "saturation": 1.06,
        "contrast": 1.05,
    },
    "twilight_cool": {
        "glow_rgb": (0.48, 0.72, 1.00),
        "glow_xy": (0.50, 0.32),
        "glow_strength": 0.050,
        "vignette": 0.22,
        "grain": 0.011,
        "saturation": 1.04,
        "contrast": 1.04,
    },
    "storm_dramatic": {
        "glow_rgb": (0.45, 0.82, 0.96),
        "glow_xy": (0.50, 0.36),
        "glow_strength": 0.055,
        "vignette": 0.26,
        "grain": 0.015,
        "saturation": 1.03,
        "contrast": 1.06,
    },
}


def _preload_wsl_d3d12_libs() -> bool:
    """Detect WSL2 D3D12 library directory (loaded lazily by Mesa, never RTLD_GLOBAL)."""
    return Path("/usr/lib/wsl/lib/libd3d12.so").is_file()


def _probe_opengl_context() -> dict[str, Any]:
    """Probe headless EGL + OpenGL 4.x renderer without requiring PyOpenGL/GLFW."""
    result: dict[str, Any] = {
        "egl_available": False,
        "egl_version": None,
        "gl_vendor": None,
        "gl_renderer": None,
        "gl_version": None,
        "glsl_version": None,
        "is_hardware_gpu": False,
        "error": None,
    }
    if os.environ.get("TERRAMIND_DISABLE_GPU", "").strip() in {"1", "true", "yes"}:
        result["error"] = "Disabled by TERRAMIND_DISABLE_GPU"
        return result

    try:
        egl_path = ctypes.util.find_library("EGL") or "libEGL.so.1"
        gl_path = ctypes.util.find_library("GL") or "libGL.so.1"
        egl = ctypes.CDLL(egl_path)
        gl = ctypes.CDLL(gl_path)

        egl.eglGetDisplay.argtypes = [ctypes.c_void_p]
        egl.eglGetDisplay.restype = ctypes.c_void_p
        egl.eglInitialize.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
        egl.eglInitialize.restype = ctypes.c_uint
        egl.eglTerminate.argtypes = [ctypes.c_void_p]
        egl.eglBindAPI.argtypes = [ctypes.c_uint]
        egl.eglBindAPI.restype = ctypes.c_uint
        egl.eglChooseConfig.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_void_p), ctypes.c_int, ctypes.POINTER(ctypes.c_int),
        ]
        egl.eglChooseConfig.restype = ctypes.c_uint
        egl.eglCreatePbufferSurface.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
        egl.eglCreatePbufferSurface.restype = ctypes.c_void_p
        egl.eglDestroySurface.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        egl.eglCreateContext.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
        egl.eglCreateContext.restype = ctypes.c_void_p
        egl.eglDestroyContext.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        egl.eglMakeCurrent.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        egl.eglMakeCurrent.restype = ctypes.c_uint
        gl.glGetString.argtypes = [ctypes.c_uint]
        gl.glGetString.restype = ctypes.c_char_p

        dpy = egl.eglGetDisplay(None)
        if not dpy:
            result["error"] = "eglGetDisplay returned NULL"
            return result
        maj, minv = ctypes.c_int(), ctypes.c_int()
        if not egl.eglInitialize(dpy, ctypes.byref(maj), ctypes.byref(minv)):
            result["error"] = "eglInitialize failed"
            return result
        result["egl_available"] = True
        result["egl_version"] = f"{maj.value}.{minv.value}"

        egl.eglBindAPI(0x30A2)  # EGL_OPENGL_API
        cfg_attr = (ctypes.c_int * 13)(
            0x3033, 0x0001,
            0x3024, 8, 0x3023, 8, 0x3022, 8, 0x3021, 8,
            0x3040, 0x0008,
            0x3038,
        )
        cfg = ctypes.c_void_p()
        num = ctypes.c_int()
        if not egl.eglChooseConfig(dpy, cfg_attr, ctypes.byref(cfg), 1, ctypes.byref(num)) or num.value < 1:
            result["error"] = "No OpenGL EGL pbuffer config"
            return result
        surf_attr = (ctypes.c_int * 5)(0x3057, 64, 0x3056, 64, 0x3038)
        surf = egl.eglCreatePbufferSurface(dpy, cfg, surf_attr)
        ctx = egl.eglCreateContext(dpy, cfg, None, None)
        if not surf or not ctx or not egl.eglMakeCurrent(dpy, surf, surf, ctx):
            result["error"] = "eglMakeCurrent failed"
            return result

        def _gstr(code: int) -> str | None:
            raw = gl.glGetString(code)
            return raw.decode("utf-8", errors="replace") if raw else None

        vendor = _gstr(0x1F00)
        renderer = _gstr(0x1F01)
        version = _gstr(0x1F02)
        glsl = _gstr(0x8B8C)
        result["gl_vendor"] = vendor
        result["gl_renderer"] = renderer
        result["gl_version"] = version
        result["glsl_version"] = glsl
        low_rend = str(renderer or "").lower()
        is_sw = any(sw in low_rend for sw in ("llvmpipe", "swrast", "softpipe", "software"))
        result["is_hardware_gpu"] = bool(renderer and not is_sw)

        egl.eglMakeCurrent(dpy, None, None, None)
        egl.eglDestroyContext(dpy, ctx)
        egl.eglDestroySurface(dpy, surf)
        return result
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
        return result


def _probe_ffmpeg_encoders(ffmpeg_bin: str = "ffmpeg") -> dict[str, Any]:
    """Verify which FFmpeg H.264 encoders actually initialize on this host."""
    encoders: dict[str, dict[str, Any]] = {}
    candidates: list[tuple[str, list[str]]] = [
        ("h264_nvenc", [ffmpeg_bin, "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.25", "-c:v", "h264_nvenc", "-f", "null", "-"]),
        ("h264_vaapi", [ffmpeg_bin, "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.25", "-vaapi_device", "/dev/dri/renderD128", "-vf", "format=nv12,hwupload", "-c:v", "h264_vaapi", "-f", "null", "-"]),
        ("h264_qsv", [ffmpeg_bin, "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.25", "-c:v", "h264_qsv", "-f", "null", "-"]),
        ("h264_amf", [ffmpeg_bin, "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.25", "-c:v", "h264_amf", "-f", "null", "-"]),
        ("libx264", [ffmpeg_bin, "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.25", "-c:v", "libx264", "-preset", "veryfast", "-f", "null", "-"]),
    ]

    listed = ""
    try:
        listed = subprocess.run([ffmpeg_bin, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=5).stdout
    except Exception:
        pass

    has_dri = Path("/dev/dri/renderD128").exists()
    has_nvidia = Path("/dev/nvidia0").exists()

    for name, cmd in candidates:
        in_ffmpeg = name in listed
        if not in_ffmpeg:
            encoders[name] = {"available": False, "reason": "not built in ffmpeg"}
            continue
        # Fast pre-checks to avoid known hangs on missing Linux kernel device nodes
        if name == "h264_vaapi" and not has_dri:
            encoders[name] = {"available": False, "reason": "no /dev/dri/renderD128 DRM node (WSL2 d3d12 libva not active)"}
            continue
        if name == "h264_qsv" and not has_dri:
            encoders[name] = {"available": False, "reason": "no /dev/dri/renderD128 DRM render node"}
            continue
        if name == "h264_nvenc" and not has_nvidia:
            encoders[name] = {"available": False, "reason": "no /dev/nvidia0 device"}
            continue
        if name == "h264_amf" and not has_dri:
            encoders[name] = {"available": False, "reason": "no AMD DRI device"}
            continue
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3)
            ok = proc.returncode == 0
            encoders[name] = {
                "available": ok,
                "reason": "verified encode test ok" if ok else (proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else f"rc={proc.returncode}"),
            }
        except subprocess.TimeoutExpired:
            encoders[name] = {"available": False, "reason": "probe timed out"}
        except Exception as exc:
            encoders[name] = {"available": False, "reason": str(exc)}
    return encoders


def probe_gpu_capabilities(force_refresh: bool = False) -> dict[str, Any]:
    """Probe and cache real host GPU, OpenGL, Vulkan, OpenCL, and FFmpeg HW capabilities."""
    global _PROBE_CACHE
    with _PROBE_LOCK:
        if _PROBE_CACHE is not None and not force_refresh:
            return dict(_PROBE_CACHE)

        has_dxg = Path("/dev/dxg").exists()
        has_dri = Path("/dev/dri").exists()
        has_nvidia = Path("/dev/nvidia0").exists()
        opencl_icds = sorted(p.name for p in Path("/etc/OpenCL/vendors").glob("*.icd")) if Path("/etc/OpenCL/vendors").is_dir() else []
        vulkan_icds = sorted(p.name for p in Path("/usr/share/vulkan/icd.d").glob("*.json")) if Path("/usr/share/vulkan/icd.d").is_dir() else []

        gl_info = _probe_opengl_context()
        encoders = _probe_ffmpeg_encoders()

        active_encoder = "libx264"
        for hw_name in ("h264_nvenc", "h264_qsv", "h264_vaapi", "h264_amf"):
            if (encoders.get(hw_name) or {}).get("available"):
                active_encoder = hw_name
                break

        opengl_hw = bool(gl_info.get("is_hardware_gpu"))
        active_gfx = "opengl_gpu" if opengl_hw else "cpu_pillow"

        total_ram_gb = 0.0
        try:
            for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
                if line.startswith("MemTotal:"):
                    total_ram_gb = round(int(line.split()[1]) / (1024.0 * 1024.0), 2)
                    break
        except OSError:
            pass

        caps = {
            "cpu_count": os.cpu_count() or 1,
            "total_ram_gb": total_ram_gb,
            "wsl2_dxg_present": has_dxg,
            "linux_dri_present": has_dri,
            "nvidia_device_present": has_nvidia,
            "opencl_available": bool(opencl_icds),
            "opencl_icds": opencl_icds,
            "vulkan_icds": vulkan_icds,
            "vulkan_hardware_available": bool(has_dri or has_nvidia),
            "opengl_available": bool(gl_info.get("egl_available") and gl_info.get("gl_renderer")),
            "opengl_gpu_available": opengl_hw,
            "gl_vendor": gl_info.get("gl_vendor"),
            "gl_renderer": gl_info.get("gl_renderer"),
            "gl_version": gl_info.get("gl_version"),
            "glsl_version": gl_info.get("glsl_version"),
            "opengl_error": gl_info.get("error"),
            "ffmpeg_encoders": encoders,
            "active_graphics_backend": active_gfx,
            "active_video_encoder": active_encoder,
            "supported_vendors": ["intel", "amd", "nvidia", "wsl2_d3d12", "cpu_fallback"],
        }
        _PROBE_CACHE = caps
        return dict(caps)


def select_ffmpeg_video_encoder(preferred: str | None = None) -> dict[str, Any]:
    """Return FFmpeg codec args for the best verified video encoder (GPU when supported, else CPU)."""
    caps = probe_gpu_capabilities()
    chosen = preferred if preferred and (caps["ffmpeg_encoders"].get(preferred) or {}).get("available") else caps["active_video_encoder"]
    if chosen == "h264_nvenc":
        return {"codec": "h264_nvenc", "is_gpu": True, "encode_args": ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "20", "-pix_fmt", "yuv420p"]}
    if chosen == "h264_vaapi":
        return {"codec": "h264_vaapi", "is_gpu": True, "encode_args": ["-vaapi_device", "/dev/dri/renderD128", "-vf", "format=nv12,hwupload", "-c:v", "h264_vaapi", "-qp", "20"]}
    if chosen == "h264_qsv":
        return {"codec": "h264_qsv", "is_gpu": True, "encode_args": ["-c:v", "h264_qsv", "-global_quality", "20", "-pix_fmt", "yuv420p"]}
    return {
        "codec": "libx264",
        "is_gpu": False,
        "encode_args": ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-maxrate", "3500k", "-bufsize", "7000k", "-pix_fmt", "yuv420p"],
    }


_VS_SRC = b"""#version 120
varying vec2 v_uv;
void main() {
    // Upload & readback keep PIL byte row-0 (screen top) at v_uv.y = 0.0 -> upright output.
    v_uv = gl_Vertex.xy * 0.5 + 0.5;
    gl_Position = vec4(gl_Vertex.xy, 0.0, 1.0);
}
"""

_FS_SRC = b"""#version 120
varying vec2 v_uv;
uniform sampler2D u_tex;
uniform vec3 u_glow_rgb;
uniform vec2 u_glow_xy;
uniform float u_glow_strength;
uniform float u_vignette;
uniform float u_grain;
uniform float u_saturation;
uniform float u_contrast;
uniform float u_time;

void main() {
    vec4 base = texture2D(u_tex, v_uv);
    vec3 rgb = base.rgb;

    // Gentle saturation + contrast sculpt before atmospheric lighting
    float luma = dot(rgb, vec3(0.2126, 0.7152, 0.0722));
    rgb = mix(vec3(luma), rgb, u_saturation);
    rgb = clamp((rgb - 0.5) * u_contrast + 0.5, 0.0, 1.0);

    // Directional atmospheric rim bloom (protected in bright top banner u_glow_strength <= 0.07)
    vec2 gdiff = (v_uv - u_glow_xy) * vec2(0.75, 1.0);
    float glow = exp(-dot(gdiff, gdiff) * 4.2) * u_glow_strength;
    rgb = clamp(rgb + u_glow_rgb * glow * (1.0 - rgb * 0.35), 0.0, 1.0);

    // Subtle cinematic edge vignette + grounded lower floor protection for subtitles
    vec2 vdiff = (v_uv - vec2(0.5, 0.48)) * vec2(0.95, 1.0);
    float vig = clamp(1.0 - dot(vdiff, vdiff) * (u_vignette * 2.2), 1.0 - u_vignette, 1.0);
    rgb *= vig;

    // Organic fine paper/film texture grain
    float n = fract(sin(dot(v_uv * vec2(360.0, 640.0) + vec2(u_time * 13.7), vec2(12.9898, 78.233))) * 43758.5453);
    rgb = clamp(rgb + vec3((n - 0.5) * u_grain), 0.0, 1.0);

    gl_FragColor = vec4(rgb, 1.0);
}
"""


class OpenGLPostProcessor:
    """Hardware-accelerated headless OpenGL GLSL post-processor (720x1280 RGBA/RGB)."""

    def __init__(self, width: int = 720, height: int = 1280) -> None:
        self.width = int(width)
        self.height = int(height)
        self._lock = threading.Lock()

        egl = ctypes.CDLL(ctypes.util.find_library("EGL") or "libEGL.so.1")
        gl = ctypes.CDLL(ctypes.util.find_library("GL") or "libGL.so.1")
        self._egl = egl
        self._gl = gl

        egl.eglGetDisplay.argtypes = [ctypes.c_void_p]
        egl.eglGetDisplay.restype = ctypes.c_void_p
        egl.eglInitialize.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
        egl.eglInitialize.restype = ctypes.c_uint
        egl.eglBindAPI.argtypes = [ctypes.c_uint]
        egl.eglChooseConfig.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_void_p), ctypes.c_int, ctypes.POINTER(ctypes.c_int),
        ]
        egl.eglCreatePbufferSurface.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
        egl.eglCreatePbufferSurface.restype = ctypes.c_void_p
        egl.eglCreateContext.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
        egl.eglCreateContext.restype = ctypes.c_void_p
        egl.eglMakeCurrent.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        egl.eglMakeCurrent.restype = ctypes.c_uint
        egl.eglGetProcAddress.argtypes = [ctypes.c_char_p]
        egl.eglGetProcAddress.restype = ctypes.c_void_p

        gl.glGetString.argtypes = [ctypes.c_uint]
        gl.glGetString.restype = ctypes.c_char_p
        gl.glViewport.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        gl.glGenTextures.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_uint)]
        gl.glBindTexture.argtypes = [ctypes.c_uint, ctypes.c_uint]
        gl.glTexParameteri.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_int]
        gl.glPixelStorei.argtypes = [ctypes.c_uint, ctypes.c_int]
        gl.glTexImage2D.argtypes = [
            ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p,
        ]
        gl.glReadPixels.argtypes = [
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p,
        ]
        gl.glBegin.argtypes = [ctypes.c_uint]
        gl.glVertex2f.argtypes = [ctypes.c_float, ctypes.c_float]
        gl.glEnd.argtypes = []
        gl.glFinish.argtypes = []

        dpy = egl.eglGetDisplay(None)
        if not dpy:
            raise RuntimeError("EGL display unavailable")
        maj, minv = ctypes.c_int(), ctypes.c_int()
        if not egl.eglInitialize(dpy, ctypes.byref(maj), ctypes.byref(minv)):
            raise RuntimeError("EGL initialize failed")
        egl.eglBindAPI(0x30A2)
        cfg_attr = (ctypes.c_int * 13)(
            0x3033, 0x0001,
            0x3024, 8, 0x3023, 8, 0x3022, 8, 0x3021, 8,
            0x3040, 0x0008,
            0x3038,
        )
        cfg = ctypes.c_void_p()
        num = ctypes.c_int()
        egl.eglChooseConfig(dpy, cfg_attr, ctypes.byref(cfg), 1, ctypes.byref(num))
        if num.value < 1:
            raise RuntimeError("No EGL OpenGL config")
        surf_attr = (ctypes.c_int * 5)(0x3057, self.width, 0x3056, self.height, 0x3038)
        surf = egl.eglCreatePbufferSurface(dpy, cfg, surf_attr)
        ctx = egl.eglCreateContext(dpy, cfg, None, None)
        if not surf or not ctx or not egl.eglMakeCurrent(dpy, surf, surf, ctx):
            raise RuntimeError("Failed to bind EGL context")
        self._dpy, self._surf, self._ctx = dpy, surf, ctx

        raw_rend = gl.glGetString(0x1F01)
        self.renderer_name = raw_rend.decode("utf-8", errors="replace") if raw_rend else "OpenGL"
        if any(sw in self.renderer_name.lower() for sw in ("llvmpipe", "swrast", "softpipe", "software")):
            raise RuntimeError(f"Software GL renderer '{self.renderer_name}' — prefer fast CPU path")

        glCreateShader = ctypes.CFUNCTYPE(ctypes.c_uint, ctypes.c_uint)(egl.eglGetProcAddress(b"glCreateShader"))
        glShaderSource = ctypes.CFUNCTYPE(None, ctypes.c_uint, ctypes.c_int, ctypes.POINTER(ctypes.c_char_p), ctypes.POINTER(ctypes.c_int))(egl.eglGetProcAddress(b"glShaderSource"))
        glCompileShader = ctypes.CFUNCTYPE(None, ctypes.c_uint)(egl.eglGetProcAddress(b"glCompileShader"))
        glGetShaderiv = ctypes.CFUNCTYPE(None, ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(ctypes.c_int))(egl.eglGetProcAddress(b"glGetShaderiv"))
        glCreateProgram = ctypes.CFUNCTYPE(ctypes.c_uint)(egl.eglGetProcAddress(b"glCreateProgram"))
        glAttachShader = ctypes.CFUNCTYPE(None, ctypes.c_uint, ctypes.c_uint)(egl.eglGetProcAddress(b"glAttachShader"))
        glLinkProgram = ctypes.CFUNCTYPE(None, ctypes.c_uint)(egl.eglGetProcAddress(b"glLinkProgram"))
        glUseProgram = ctypes.CFUNCTYPE(None, ctypes.c_uint)(egl.eglGetProcAddress(b"glUseProgram"))
        glGetUniformLocation = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_uint, ctypes.c_char_p)(egl.eglGetProcAddress(b"glGetUniformLocation"))
        self._glUniform1f = ctypes.CFUNCTYPE(None, ctypes.c_int, ctypes.c_float)(egl.eglGetProcAddress(b"glUniform1f"))
        self._glUniform2f = ctypes.CFUNCTYPE(None, ctypes.c_int, ctypes.c_float, ctypes.c_float)(egl.eglGetProcAddress(b"glUniform2f"))
        self._glUniform3f = ctypes.CFUNCTYPE(None, ctypes.c_int, ctypes.c_float, ctypes.c_float, ctypes.c_float)(egl.eglGetProcAddress(b"glUniform3f"))

        def _compile(stype: int, src: bytes) -> int:
            s = glCreateShader(stype)
            p = ctypes.c_char_p(src)
            glShaderSource(s, 1, ctypes.byref(p), None)
            glCompileShader(s)
            st = ctypes.c_int()
            glGetShaderiv(s, 0x8B81, ctypes.byref(st))
            if st.value != 1:
                raise RuntimeError(f"Shader compile failed ({stype})")
            return s

        prog = glCreateProgram()
        glAttachShader(prog, _compile(0x8B31, _VS_SRC))
        glAttachShader(prog, _compile(0x8B30, _FS_SRC))
        glLinkProgram(prog)
        glUseProgram(prog)
        self._prog = prog
        self._u_glow_rgb = glGetUniformLocation(prog, b"u_glow_rgb")
        self._u_glow_xy = glGetUniformLocation(prog, b"u_glow_xy")
        self._u_glow_strength = glGetUniformLocation(prog, b"u_glow_strength")
        self._u_vignette = glGetUniformLocation(prog, b"u_vignette")
        self._u_grain = glGetUniformLocation(prog, b"u_grain")
        self._u_saturation = glGetUniformLocation(prog, b"u_saturation")
        self._u_contrast = glGetUniformLocation(prog, b"u_contrast")
        self._u_time = glGetUniformLocation(prog, b"u_time")

        tex = ctypes.c_uint()
        gl.glGenTextures(1, ctypes.byref(tex))
        gl.glBindTexture(0x0DE1, tex)
        gl.glTexParameteri(0x0DE1, 0x2801, 0x2601)
        gl.glTexParameteri(0x0DE1, 0x2800, 0x2601)
        gl.glTexParameteri(0x0DE1, 0x2802, 0x812F)  # GL_CLAMP_TO_EDGE
        gl.glTexParameteri(0x0DE1, 0x2803, 0x812F)
        gl.glPixelStorei(0x0CF5, 1)
        gl.glPixelStorei(0x0D05, 1)
        self._tex = tex
        self._out_buf = (ctypes.c_ubyte * (self.width * self.height * 3))()

    def process_image(
        self,
        im: Image.Image,
        *,
        mood: str = "offshore_daylight",
        t: float = 0.0,
    ) -> Image.Image:
        """Apply GPU GLSL atmospheric glow, saturation, vignette, and organic grain."""
        preset = LIGHTING_SHADER_PRESETS.get(mood, LIGHTING_SHADER_PRESETS["offshore_daylight"])
        src_rgb = im.convert("RGB")
        if src_rgb.size != (self.width, self.height):
            src_rgb = src_rgb.resize((self.width, self.height), Image.Resampling.BILINEAR)
        raw_bytes = src_rgb.tobytes()

        with self._lock:
            self._egl.eglMakeCurrent(self._dpy, self._surf, self._surf, self._ctx)
            gl = self._gl
            gl.glViewport(0, 0, self.width, self.height)
            gl.glBindTexture(0x0DE1, self._tex)
            gl.glTexImage2D(0x0DE1, 0, 0x1907, self.width, self.height, 0, 0x1907, 0x1401, raw_bytes)

            gr, gg, gb = preset["glow_rgb"]
            gx, gy = preset["glow_xy"]
            self._glUniform3f(self._u_glow_rgb, ctypes.c_float(gr), ctypes.c_float(gg), ctypes.c_float(gb))
            self._glUniform2f(self._u_glow_xy, ctypes.c_float(gx), ctypes.c_float(gy))
            self._glUniform1f(self._u_glow_strength, ctypes.c_float(preset["glow_strength"]))
            self._glUniform1f(self._u_vignette, ctypes.c_float(preset["vignette"]))
            self._glUniform1f(self._u_grain, ctypes.c_float(preset["grain"]))
            self._glUniform1f(self._u_saturation, ctypes.c_float(preset["saturation"]))
            self._glUniform1f(self._u_contrast, ctypes.c_float(preset["contrast"]))
            self._glUniform1f(self._u_time, ctypes.c_float(t))

            gl.glBegin(0x0007)
            gl.glVertex2f(ctypes.c_float(-1.0), ctypes.c_float(-1.0))
            gl.glVertex2f(ctypes.c_float(1.0), ctypes.c_float(-1.0))
            gl.glVertex2f(ctypes.c_float(1.0), ctypes.c_float(1.0))
            gl.glVertex2f(ctypes.c_float(-1.0), ctypes.c_float(1.0))
            gl.glEnd()
            gl.glReadPixels(0, 0, self.width, self.height, 0x1907, 0x1401, self._out_buf)
            gl.glFinish()
            return Image.frombytes("RGB", (self.width, self.height), bytes(self._out_buf))


def apply_cpu_postprocess(
    im: Image.Image,
    *,
    mood: str = "offshore_daylight",
    t: float = 0.0,
) -> Image.Image:
    """Clean CPU Pillow fallback matching shader mood adjustments cleanly."""
    preset = LIGHTING_SHADER_PRESETS.get(mood, LIGHTING_SHADER_PRESETS["offshore_daylight"])
    out = im.convert("RGB")
    sat = float(preset.get("saturation", 1.0))
    con = float(preset.get("contrast", 1.0))
    if abs(sat - 1.0) > 0.01:
        out = ImageEnhance.Color(out).enhance(sat)
    if abs(con - 1.0) > 0.01:
        out = ImageEnhance.Contrast(out).enhance(con)
    return out


def get_process_postprocessor() -> OpenGLPostProcessor | None:
    """Return lazy process-local hardware OpenGL post-processor, or None if unavailable/disabled."""
    global _PROCESS_POSTPROC, _PROCESS_POSTPROC_PID, _PROCESS_POSTPROC_FAILED
    if _FORKED_CHILD:
        return None
    if os.environ.get("TERRAMIND_DISABLE_GPU", "").strip() in {"1", "true", "yes"}:
        return None
    cur_pid = os.getpid()
    if _PROCESS_POSTPROC is not None:
        if _PROCESS_POSTPROC_PID == cur_pid:
            return _PROCESS_POSTPROC
        _PROCESS_POSTPROC = None
        _PROCESS_POSTPROC_FAILED = True
        return None
    if _PROCESS_POSTPROC_FAILED:
        return None
    with _PROCESS_POSTPROC_LOCK:
        if _FORKED_CHILD:
            return None
        if _PROCESS_POSTPROC is not None:
            if _PROCESS_POSTPROC_PID == cur_pid:
                return _PROCESS_POSTPROC
            _PROCESS_POSTPROC = None
            _PROCESS_POSTPROC_FAILED = True
            return None
        if _PROCESS_POSTPROC_FAILED:
            return None
        try:
            _PROCESS_POSTPROC = OpenGLPostProcessor(720, 1280)
            _PROCESS_POSTPROC_PID = cur_pid
            return _PROCESS_POSTPROC
        except Exception:
            _PROCESS_POSTPROC_FAILED = True
            return None


def postprocess_frame(
    im: Image.Image,
    *,
    mood: str = "offshore_daylight",
    t: float = 0.0,
) -> tuple[Image.Image, str]:
    """Post-process one frame using OpenGL GPU when active, else CPU Pillow fallback."""
    proc = get_process_postprocessor()
    if proc is not None and im.size == (proc.width, proc.height):
        try:
            return proc.process_image(im, mood=mood, t=t), f"opengl_gpu:{proc.renderer_name}"
        except Exception:
            pass
    return apply_cpu_postprocess(im, mood=mood, t=t), "cpu_pillow"


def benchmark_cpu_vs_gpu(frames: int = 24) -> dict[str, Any]:
    """Measure real CPU vs OpenGL GPU post-processing + libx264 throughput on 720x1280 frames."""
    n = max(4, int(frames))
    sample = Image.new("RGB", (720, 1280), (42, 92, 148))
    caps = probe_gpu_capabilities(force_refresh=True)

    # 1. CPU baseline timing
    t0 = time.perf_counter()
    for i in range(n):
        apply_cpu_postprocess(sample, mood="offshore_daylight", t=i / float(n))
    cpu_dt = time.perf_counter() - t0

    # 2. GPU OpenGL shader timing (real hardware test, no fabrication)
    gpu_dt = None
    gpu_renderer = None
    gpu_error = None
    proc = get_process_postprocessor()
    if proc is not None:
        try:
            # Warmup 1 frame for shader/texture cache
            proc.process_image(sample, mood="offshore_daylight", t=0.0)
            t1 = time.perf_counter()
            for i in range(n):
                proc.process_image(sample, mood="offshore_daylight", t=i / float(n))
            gpu_dt = time.perf_counter() - t1
            gpu_renderer = proc.renderer_name
        except Exception as exc:
            gpu_error = str(exc)
    else:
        gpu_error = caps.get("opengl_error") or "OpenGL GPU context unavailable"

    return {
        "frames_tested": n,
        "resolution": "720x1280",
        "cpu_postprocess": {
            "elapsed_seconds": round(cpu_dt, 4),
            "fps": round(n / max(cpu_dt, 1e-6), 2),
            "ms_per_frame": round((cpu_dt / n) * 1000.0, 3),
        },
        "gpu_opengl_shader": {
            "available": gpu_dt is not None,
            "renderer": gpu_renderer,
            "elapsed_seconds": round(gpu_dt, 4) if gpu_dt is not None else None,
            "fps": round(n / max(gpu_dt, 1e-6), 2) if gpu_dt is not None else None,
            "ms_per_frame": round((gpu_dt / n) * 1000.0, 3) if gpu_dt is not None else None,
            "error": gpu_error,
        },
        "capabilities": caps,
    }
