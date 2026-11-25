"""Regression tests for seismic semantic visual mapping (building sway vs coffee cup)."""
from __future__ import annotations

import pytest
from PIL import Image, ImageChops, ImageDraw, ImageStat

from production.water import cinematic_2d


def _sample_seismic_episode() -> dict:
    """Representative 6-scene seismic P-wave/S-wave episode matching production structure."""
    return {
        "topic": "How Earthquake Seismic P-Waves and S-Waves Travel Through Earth",
        "pillar": "science",
        "scenes": [
            {
                "scene_number": 1,
                "duration_estimate_seconds": 13.17,
                "narration": (
                    "How can a hidden earthquake rupture kilometers underground shake towering "
                    "buildings across an entire valley in mere seconds? Deep beneath calm city "
                    "streets, locked tectonic faults quietly accumulate immense elastic strain."
                ),
            },
            {
                "scene_number": 2,
                "duration_estimate_seconds": 13.83,
                "narration": (
                    "When centuries of friction finally give way at the deep hypocenter, massive "
                    "displaced rock layers snap violently past each other, releasing stored elastic "
                    "energy as concentric seismic waves racing outward through solid crust in every direction."
                ),
            },
            {
                "scene_number": 3,
                "duration_estimate_seconds": 13.75,
                "narration": (
                    "Primary P-waves race ahead first at high velocity by pushing and pulling rock "
                    "particles back and forth in longitudinal compression, while slower secondary "
                    "S-waves follow closely behind, shearing solid rock sideways and up and down."
                ),
            },
            {
                "scene_number": 4,
                "duration_estimate_seconds": 13.33,
                "narration": (
                    "Because secondary S-waves carry far stronger sideways shearing force than "
                    "primary waves, tall buildings begin swaying violently across the valley floor "
                    "only moments after the faster P-waves deliver the very first sharp vertical jolt."
                ),
            },
            {
                "scene_number": 5,
                "duration_estimate_seconds": 14.54,
                "narration": (
                    "Sensitive borehole sensors buried at hillside seismic monitoring stations "
                    "detect that early P-wave arrival almost instantaneously, recording both the "
                    "swift initial spike and the much larger S-wave surge cleanly onto live seismograph drums."
                ),
            },
            {
                "scene_number": 6,
                "duration_estimate_seconds": 13.96,
                "narration": (
                    "Measuring the exact time gap between fast P-waves and slower S-waves across "
                    "multiple stations lets seismologists pinpoint the epicenter rapidly and "
                    "broadcast early earthquake alerts precious seconds before heavy ground shaking reaches nearby communities."
                ),
            },
        ],
    }


def test_building_sway_shot_maps_to_urban_sway_asset_not_coffee_cup() -> None:
    """Building-sway narration must map to an urban building-sway asset, never eq_coffee_ripple."""
    shots = cinematic_2d.build_cinematic_shotlist(_sample_seismic_episode())
    assert len(shots) >= 22

    # Zero shots in the entire seismic episode may select eq_coffee_ripple
    coffee_shots = [
        s["shot_id"]
        for s in shots
        if str(s.get("shot_renderer") or "").partition(":")[0] == "eq_coffee_ripple"
    ]
    assert coffee_shots == [], f"Unexpected coffee-cup shots selected: {coffee_shots}"

    # Locate the exact shot carrying the building-sway narration/caption
    sway_shots = [
        s for s in shots
        if "tall buildings begin swaying" in str(s.get("narration_segment") or "").lower()
    ]
    assert len(sway_shots) == 1, f"Expected 1 building-sway shot, found {len(sway_shots)}"
    sway_shot = sway_shots[0]

    base_renderer = str(sway_shot.get("shot_renderer") or "").partition(":")[0]
    assert base_renderer in ("eq_valley_buildings_sway", "eq_surface_reaction"), (
        f"Building-sway shot {sway_shot['shot_id']} mapped to wrong renderer: {sway_shot['shot_renderer']}"
    )
    assert sway_shot["shot_id"] == "S04_02"
    assert "building" in str(sway_shot.get("main_subject") or "").lower()
    assert sway_shot.get("environment") in ("valley_skyline_tremor", "city_tremor_street")


def test_valley_buildings_sway_stage_suffix_dispatch_and_oscillation() -> None:
    """Stage-suffixed eq_valley_buildings_sway must dispatch cleanly and animate building oscillation."""
    pal = {
        "bg_top": "#0f1722",
        "bg_bot": "#1a2433",
        "surface": "#263447",
        "primary": "#58a6c8",
        "secondary": "#e6b450",
        "accent": "#e06c4d",
        "ink": "#eef3f8",
        "muted": "#8fa2b8",
        "grid": "#33475b",
    }

    frames = []
    for rname in ("eq_valley_buildings_sway", "eq_valley_buildings_sway:s4_mid"):
        f0 = Image.new("RGBA", (720, 1280), (15, 23, 34, 255))
        f1 = Image.new("RGBA", (720, 1280), (15, 23, 34, 255))
        cinematic_2d.render_cinematic_shot(ImageDraw.Draw(f0, "RGBA"), {"shot_renderer": rname}, pal, 0.12, 13)
        cinematic_2d.render_cinematic_shot(ImageDraw.Draw(f1, "RGBA"), {"shot_renderer": rname}, pal, 0.38, 13)
        # Measure pixel change specifically in the urban skyline band (y=320..690)
        sky0 = f0.crop((20, 320, 700, 690)).convert("RGB")
        sky1 = f1.crop((20, 320, 700, 690)).convert("RGB")
        diff_mean = sum(ImageStat.Stat(ImageChops.difference(sky0, sky1)).mean) / 3.0
        assert diff_mean > 1.5, f"Expected visible building oscillation for {rname}, got diff={diff_mean:.3f}"
        frames.append((f0, f1))

    assert len(frames) == 2


@pytest.mark.parametrize(
    "renderer_name",
    [
        "eq_city_morning",
        "eq_valley_buildings_sway",
        "eq_fault_rupture_snap",
        "eq_p_vs_s_waves",
        "eq_surface_reaction",
        "eq_surface_reaction:s1_payoff_v2",
        "eq_surface_rolling_waves",
        "eq_seismograph_triangulation",
        "eq_phone_early_warning",
        "eq_resilient_city_outro",
    ],
)
def test_existing_seismic_renderers_continue_working(renderer_name: str) -> None:
    """All core seismic renderers (with and without stage suffixes) render non-blank RGB content."""
    pal = {
        "bg_top": "#0f1722",
        "bg_bot": "#1a2433",
        "surface": "#263447",
        "primary": "#58a6c8",
        "secondary": "#e6b450",
        "accent": "#e06c4d",
        "ink": "#eef3f8",
        "muted": "#8fa2b8",
        "grid": "#33475b",
    }
    canvas = Image.new("RGBA", (720, 1280), (15, 23, 34, 255))
    cinematic_2d.render_cinematic_shot(ImageDraw.Draw(canvas, "RGBA"), {"shot_renderer": renderer_name}, pal, 0.45, 5)
    rgb = canvas.crop((0, 220, 720, 940)).convert("RGB")
    extrema = rgb.getextrema()
    assert any(hi > lo + 25 for lo, hi in extrema), f"Renderer {renderer_name} produced blank frame"
