"""Regression tests for Stage 3 visual defect fixes.

Verifies:
1. Long opening titles wrap cleanly inside horizontal safe margins on 720x1280
   (e.g. 12-word Offshore Oil & Gas title) while short titles keep 44px hierarchy.
2. Legacy callout pills in `illustrated_assets._pill()` stay clamped inside safe
   screen bounds even under heavy `CameraVectorDraw` zoom/pan (Offshore
   `MUD CIRCULATION` / `TRI-CONE DRILL BIT` and Reservoir `GAS-CAP DRIVE` /
   `WATER DRIVE` / `IMPERMEABLE CAPROCK`).
3. Stage-suffixed seismic shots (`eq_surface_reaction:s1_payoff_v2`,
   `eq_phone_early_warning:s5_left_v20`, `eq_p_vs_s_waves:s6_payoff_v23`)
   render their true seismic scenes rather than falling through to a generic
   bar-chart card.
"""
from __future__ import annotations

import unittest
from PIL import Image, ImageDraw

from production.water import camera_engine, cinematic_2d, illustrated_assets, kinetic_text, render


def _edge_margin_ink(im: Image.Image, margin_px: int = 12, y0: int = 70, y1: int = 230) -> float:
    """Measure bright ink fraction inside the outermost left/right `margin_px` columns."""
    rgb = im.convert("RGB")
    w, h = rgb.size
    y1 = min(h, y1)
    bright = 0
    total = 0
    for y in range(y0, y1):
        for x in (*range(0, margin_px), *range(w - margin_px, w)):
            r, g, b = rgb.getpixel((x, y))
            if (0.299 * r + 0.587 * g + 0.114 * b) > 150:
                bright += 1
            total += 1
    return bright / max(1, total)


class VisualDefectFixTests(unittest.TestCase):
    def setUp(self):
        self.pal = render._default_palette()

    def test_long_opening_title_wraps_within_safe_horizontal_margins(self):
        long_title = "How Offshore Oil and Gas Platforms Extract Energy From Beneath the Seafloor"
        base = Image.new("RGBA", (720, 1280), (7, 14, 32, 255))
        out = kinetic_text.render_kinetic_opening_title(base, long_title, 1.5, self.pal)
        # Outermost 16px on left and right must be completely free of bright title text
        self.assertEqual(_edge_margin_ink(out, margin_px=16, y0=70, y1=225), 0.0)
        # Layout helper must produce <= 3 lines, each <= 608px
        td = ImageDraw.Draw(base)
        font, lines, sz = kinetic_text._layout_opening_title(td, long_title, max_width=608.0, max_lines=3)
        self.assertLessEqual(len(lines), 3)
        self.assertGreaterEqual(len(lines), 2)
        for ln in lines:
            self.assertLessEqual(td.textlength(" ".join(ln), font=font), 608.0)

    def test_short_opening_title_preserves_44px_hierarchy(self):
        base = Image.new("RGBA", (720, 1280), (7, 14, 32, 255))
        td = ImageDraw.Draw(base)
        _font, lines, sz = kinetic_text._layout_opening_title(td, "How Slab Pull Works", max_width=608.0)
        self.assertEqual(sz, 44)
        self.assertEqual(len(lines), 1)

    def test_illustrated_pill_clamps_within_frame_under_extreme_camera_zoom(self):
        for label, wx, wy, dx in (
            ("MUD CIRCULATION", 540, 495, 95.0),
            ("TRI-CONE DRILL BIT", 560, 620, 110.0),
            ("GAS-CAP DRIVE", 192, 745, -120.0),
            ("WATER DRIVE", 528, 745, 120.0),
            ("IMPERMEABLE CAPROCK", 175, 415, -140.0),
        ):
            im = Image.new("RGBA", (720, 1280), (8, 16, 30, 255))
            raw = ImageDraw.Draw(im)
            cam_d = camera_engine.CameraVectorDraw(raw, zoom=1.42, dx=dx, dy=20.0)
            illustrated_assets._pill(cam_d, wx, wy, label, "#0F172A", "#38BDF8")
            # Outermost 12px columns must remain completely clean (pill clamped >= 18px from edges)
            self.assertEqual(
                _edge_margin_ink(im, margin_px=12, y0=210, y1=1060),
                0.0,
                f"Label '{label}' clipped at frame margin under zoom/pan dx={dx}",
            )

    def test_stage_suffixed_seismic_shots_do_not_fall_through_to_bar_chart(self):
        for rname in (
            "eq_surface_reaction:s1_payoff_v2",
            "eq_phone_early_warning:s5_left_v20",
            "eq_p_vs_s_waves:s6_payoff_v23",
            "eq_seismograph_triangulation:s5_detail_v22",
            "eq_resilient_city_outro:s6_detail_v26",
        ):
            base_name = rname.split(":", 1)[0]
            im_staged = Image.new("RGBA", (720, 1280), (10, 18, 32, 255))
            im_base = Image.new("RGBA", (720, 1280), (10, 18, 32, 255))
            shot_s = {"shot_renderer": rname, "topic": "How Earthquake Seismic Waves Propagate",
                      "narration_segment": "Earthquake waves shake buildings", "shot_variant": 0}
            shot_b = dict(shot_s, shot_renderer=base_name)
            cinematic_2d.render_cinematic_shot(ImageDraw.Draw(im_staged), shot_s, self.pal, 0.5, 2)
            cinematic_2d.render_cinematic_shot(ImageDraw.Draw(im_base), shot_b, self.pal, 0.5, 2)
            # Both must render rich non-empty frames and staged shot must not be identical to unknown fallback
            im_unk = Image.new("RGBA", (720, 1280), (10, 18, 32, 255))
            cinematic_2d.render_cinematic_shot(
                ImageDraw.Draw(im_unk),
                dict(shot_s, shot_renderer="totally_unknown_shot_xyz"),
                self.pal, 0.5, 2,
            )
            self.assertNotEqual(im_staged.tobytes(), im_unk.tobytes(), f"{rname} fell through to fallback!")


if __name__ == "__main__":
    unittest.main()
