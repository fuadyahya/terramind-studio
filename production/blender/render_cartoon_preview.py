"""Create a lightweight stylized 3D cartoon space preview in Blender.

Run from the project root:
  blender -b --python production/blender/render_cartoon_preview.py -- \
    --output outputs/blender_preview.mp4 --seconds 8 --preview

This is a reusable visual proof-of-concept, not a final scene-specific animation engine.
"""
from __future__ import annotations

import argparse
import math
import os
import sys

import bpy
from mathutils import Vector


def cli_args():
    args = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="outputs/blender_preview.mp4")
    parser.add_argument("--seconds", type=float, default=8)
    parser.add_argument("--preview", action="store_true")
    return parser.parse_args(args)


def material(name, color, metallic=0.0, roughness=0.45):
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*color, 1.0)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = (*color, 1.0)
        bsdf.inputs["Metallic"].default_value = metallic
        bsdf.inputs["Roughness"].default_value = roughness
    return mat


def add_uv_sphere(name, location, scale, mat, segments=24, rings=16):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=segments, ring_count=rings, location=location)
    obj = bpy.context.object
    obj.name = name
    obj.scale = scale
    bpy.ops.object.shade_smooth()
    if mat:
        obj.data.materials.append(mat)
    return obj


def add_cylinder_between(name, start, end, radius, mat):
    start_v, end_v = Vector(start), Vector(end)
    direction = end_v - start_v
    midpoint = (start_v + end_v) / 2
    bpy.ops.mesh.primitive_cylinder_add(vertices=16, radius=radius, depth=direction.length, location=midpoint)
    obj = bpy.context.object
    obj.name = name
    obj.rotation_mode = "QUATERNION"
    obj.rotation_quaternion = direction.to_track_quat("Z", "Y")
    if mat:
        obj.data.materials.append(mat)
    bpy.ops.object.shade_smooth()
    return obj


def point_camera(camera, target):
    camera.rotation_euler = (Vector(target) - camera.location).to_track_quat("-Z", "Y").to_euler()


def build_scene(seconds: float, preview: bool, output: str):
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)

    # Materials: simple, saturated cartoon palette.
    navy = material("Deep Space", (0.008, 0.018, 0.075), roughness=1.0)
    white = material("Astronaut Suit", (0.88, 0.92, 1.0), roughness=0.38)
    teal = material("Teal Visor", (0.015, 0.32, 0.48), metallic=0.35, roughness=0.2)
    orange = material("Orange Pack", (1.0, 0.24, 0.035), roughness=0.38)
    blue = material("Blue Planet", (0.02, 0.25, 0.8), roughness=0.55)
    gold = material("Warm Star", (1.0, 0.58, 0.08), metallic=0.1, roughness=0.35)
    dark = material("Dark Detail", (0.025, 0.04, 0.09), roughness=0.5)

    # World and starfield.
    world = bpy.data.worlds.new("Curiosity Lab Space") if not bpy.data.worlds else bpy.data.worlds[0]
    bpy.context.scene.world = world
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.003, 0.008, 0.035, 1)
    world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.25

    for i in range(42):
        angle = (i * 2.399963) % (2 * math.pi)
        radius = 3.0 + (i % 7) * 0.62
        z = -3.4 + (i % 11) * 0.68
        loc = (math.cos(angle) * radius, 1.4 + (i % 3) * 0.35, z)
        size = 0.025 + (i % 4) * 0.012
        add_uv_sphere(f"Star_{i:02d}", loc, (size, size, size), gold if i % 9 == 0 else white, 8, 6)

    # Planet on the right side of the composition.
    planet = add_uv_sphere("Blue Planet", (1.4, 1.0, 0.45), (1.15, 1.15, 1.15), blue, 32, 20)
    bpy.ops.mesh.primitive_torus_add(major_radius=1.55, minor_radius=0.045, major_segments=48, minor_segments=8, location=(1.4, 1.0, 0.45))
    ring = bpy.context.object
    ring.name = "Planet Ring"
    ring.rotation_euler = (math.radians(68), math.radians(12), math.radians(8))
    ring.data.materials.append(white)

    # Astronaut: grouped under an animated empty.
    bpy.ops.object.empty_add(type="PLAIN_AXES", location=(-0.85, -0.25, -0.05))
    mascot_root = bpy.context.object
    mascot_root.name = "Astronaut_Mascot_Root"

    body = add_uv_sphere("Astronaut Body", (0, 0, 0), (0.53, 0.34, 0.68), white)
    helmet = add_uv_sphere("Astronaut Helmet", (0, -0.02, 0.72), (0.58, 0.48, 0.58), white)
    visor = add_uv_sphere("Blue Visor", (0.07, -0.435, 0.73), (0.39, 0.075, 0.33), teal)
    pack = add_uv_sphere("Orange Backpack", (-0.55, 0.02, 0.0), (0.23, 0.3, 0.52), orange)
    left_arm = add_cylinder_between("Left Arm", (-0.35, 0, 0.25), (-0.72, -0.02, -0.05), 0.11, white)
    right_arm = add_cylinder_between("Right Arm", (0.35, 0, 0.25), (0.69, -0.02, -0.02), 0.11, white)
    left_leg = add_cylinder_between("Left Leg", (-0.2, 0.02, -0.45), (-0.3, -0.02, -0.88), 0.13, white)
    right_leg = add_cylinder_between("Right Leg", (0.2, 0.02, -0.45), (0.3, -0.02, -0.88), 0.13, white)
    boot_l = add_uv_sphere("Left Boot", (-0.32, -0.05, -0.9), (0.2, 0.26, 0.14), dark)
    boot_r = add_uv_sphere("Right Boot", (0.32, -0.05, -0.9), (0.2, 0.26, 0.14), dark)
    eye_l = add_uv_sphere("Left Eye", (-0.075, -0.505, 0.76), (0.035, 0.025, 0.05), white, 12, 8)
    eye_r = add_uv_sphere("Right Eye", (0.2, -0.505, 0.76), (0.035, 0.025, 0.05), white, 12, 8)

    mascot_parts = [body, helmet, visor, pack, left_arm, right_arm, left_leg, right_leg, boot_l, boot_r, eye_l, eye_r]
    for part in mascot_parts:
        part.parent = mascot_root

    # Title text in the safe upper region.
    font_curve = bpy.data.curves.new(type="FONT", name="Question Title")
    font_curve.body = "WHY IS SPACE SILENT?"
    font_curve.align_x = "CENTER"
    font_curve.size = 0.34 if preview else 0.42
    font_curve.extrude = 0.006
    title = bpy.data.objects.new("Question Title", font_curve)
    bpy.context.collection.objects.link(title)
    title.location = (0.0, -0.35, 2.25)
    title.rotation_euler = (math.radians(90), 0, 0)
    title.data.materials.append(white)

    # Lighting.
    bpy.ops.object.light_add(type="AREA", location=(-3.5, -4.5, 5.0))
    key = bpy.context.object
    key.name = "Key Light"
    key.data.energy = 480
    key.data.shape = "DISK"
    key.data.size = 5

    bpy.ops.object.light_add(type="AREA", location=(4.0, 1.0, 2.5))
    rim = bpy.context.object
    rim.name = "Rim Light"
    rim.data.energy = 320
    rim.data.color = (0.12, 0.45, 1.0)
    rim.data.size = 3

    # Camera and animation.
    bpy.ops.object.camera_add(location=(0.0, -10.5, 0.35))
    camera = bpy.context.object
    camera.name = "Vertical Shorts Camera"
    point_camera(camera, (0.0, 0.0, 0.25))
    bpy.context.scene.camera = camera
    camera.data.lens = 48

    scene = bpy.context.scene
    fps = 12 if preview else 24
    width, height = (360, 640) if preview else (720, 1280)
    scene.render.engine = "BLENDER_EEVEE_NEXT"
    scene.eevee.taa_render_samples = 16 if preview else 32
    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    scene.render.fps = fps
    scene.frame_start = 1
    scene.frame_end = max(2, int(seconds * fps))
    scene.render.image_settings.file_format = "FFMPEG"
    scene.render.ffmpeg.format = "MPEG4"
    scene.render.ffmpeg.codec = "H264"
    scene.render.ffmpeg.constant_rate_factor = "MEDIUM"
    scene.render.filepath = os.path.abspath(output)
    scene.render.film_transparent = False

    # Vertical framing; keep mascot in lower middle and planet visible to the right.
    camera.data.lens = 50
    mascot_root.location = (-0.85, -0.25, -0.05)
    mascot_root.keyframe_insert(data_path="location", frame=1)
    mascot_root.location.z = 0.18
    mascot_root.keyframe_insert(data_path="location", frame=scene.frame_end // 2)
    mascot_root.location.z = -0.05
    mascot_root.keyframe_insert(data_path="location", frame=scene.frame_end)
    planet.rotation_euler.z = 0
    planet.keyframe_insert(data_path="rotation_euler", frame=1)
    planet.rotation_euler.z = math.radians(26)
    planet.keyframe_insert(data_path="rotation_euler", frame=scene.frame_end)

    # Linear interpolation keeps the preview movement simple and predictable.
    for obj in [mascot_root, planet]:
        if obj.animation_data and obj.animation_data.action:
            for curve in obj.animation_data.action.fcurves:
                for keyframe in curve.keyframe_points:
                    keyframe.interpolation = "LINEAR"

    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "Medium High Contrast"
    scene.camera.data.dof.use_dof = False
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.filepath = os.path.abspath(output)
    os.makedirs(os.path.dirname(os.path.abspath(output)), exist_ok=True)

    # Eevee does not require CUDA/OptiX, but it still needs a compatible graphics driver/OpenGL context.
    scene.render.engine = "BLENDER_EEVEE_NEXT"
    bpy.ops.render.render(animation=True)


def main():
    args = cli_args()
    build_scene(args.seconds, args.preview, args.output)


if __name__ == "__main__":
    main()
