# TerraMind screening room · water editorial master 1.0

From the repository root (or the extracted release root) on Ubuntu / WSL2:

```sh
sudo apt update && sudo apt install -y python3-venv ffmpeg fonts-dejavu-core
python3 -m venv .venv
. .venv/bin/activate
pip install -r production/water/requirements.txt
python -m production.water.site
```

Open http://localhost:8080 in Windows. Select **Produce episode**. The route starts a real encoder and rejects overlapping jobs. Keep the process running; preview and QA appear when the render succeeds. The release includes the acceptance master for immediate playback. Local trusted use only; no publishing or upload endpoint.

## Editorial and implementation evidence

The base CLI plans content with agents; the editor explicitly does not render an MP4. The base has no local web UI. This website is an offline, curated production path for **one researched topic**, not arbitrary-topic agent generation. `story.json` preserves the USGS source, research note, approved script and shot order. Five selected English voice takes are bundled so rerendering does not require model credentials. Changes to narration require matching new takes. `cycle.svg` is the project's own water-cycle illustration from `e492a50b:spikes/hyperframes-poc/composition/assets/cycle-scene.svg`; `atlas.png` is its rasterization. Procedural overlays visualize surface ripples, particles escaping, condensation, falling drops and runoff.

Render decodes each take to mono PCM, rounds up to whole frames with an eight-frame breath, and uses those same frame counts for animation, master audio and the existing VideoEditor timeline normalizer. FFprobe checks encoded streams, actual frame count, dimensions, duration and sync. FFmpeg decodes the master and measures volume and prolonged silence before replacing the last playable MP4. `delivery/qa.json` records the exact cut points. This technical QA does not certify editorial equivalence to the separately stored v2.1 review kit.

Acceptance reproduction: `curl -X POST http://localhost:8080/produce`; inspect `/status`, `/qa.json` and `/film.mp4`. From an extracted release use `sha256sum -c SHA256SUMS`. The workspace regression run covered the existing editor timeline and audio duration range tests.
