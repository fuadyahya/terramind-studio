# Blender preview template

This is the first reusable 3D cartoon look-dev scene: an original astronaut mascot, a ringed planet,
starfield, vertical camera, simple floating animation, and a title card.

It is intentionally a preview template. It does not yet translate every storyboard instruction into a
unique shot. The next production milestone is to connect `05_storyboard.json` to scene-specific
objects, camera moves, and transitions.

From the project root, after Blender is installed:

```bash
blender -b --python production/blender/render_cartoon_preview.py -- \
  --output outputs/blender_preview.mp4 --seconds 8 --preview
```

For a slower final-quality proof at 720x1280 / 24 fps:

```bash
blender -b --python production/blender/render_cartoon_preview.py -- \
  --output outputs/blender_preview_final.mp4 --seconds 8
```

Do not render a full 45–60 second video on the laptop until the 8-second test has been reviewed.
