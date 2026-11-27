"""Render an episode master from its measured voice takes, never a canned movie.

Two input modes share ONE timing/encoding/QA implementation (preserved from
the TerraMind Water v1.0.0 acceptance master):

- Fixture mode ``build(dest)``: the Water editorial master — the bundled
  ``story.json`` and its five approved English takes. Output is unchanged
  from Water v1.0.0 (labels, atlas art, motion, framing, QA contract).
- Dynamic mode ``build(dest, episode)``: generated episode data produced by
  the screening-room pipeline (topic/source/scenes plus one measured voice
  take per scene). Visuals are procedural field-journal motifs classified
  from the episode's own text; timing, encoding, ffprobe contract and the
  audio audit are identical to the fixture path.

Episode contract (validated by episode.validate_episode before rendering):
    {
      "topic": str, "source": str, "research": str,
      "series_label": str, "footer_label": str,
      "scenes": [{"title","subtitle","tag","narration"} ...],
      "takes": [path per scene ...],
      "qa_extra": {provenance merged into qa.json}   # optional
    }
"""
import concurrent.futures, hashlib, json, math, os, subprocess, tempfile, time, wave
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from core.utils import write_json
from agents.editor import VideoEditor
from production.water import assets as asset_manager

RENDERER_VERSION = 'water-5.4-illustrated-atlas-bt709-stereo'

# --- Delivery contract (BT.709 limited-range video, stereo AAC-LC 48 kHz) ---
COLOR_TAG_ARGS = [
    '-colorspace', 'bt709', '-color_primaries', 'bt709',
    '-color_trc', 'bt709', '-color_range', 'tv',
]
RGB_TO_BT709_VF = 'scale=in_range=full:out_color_matrix=bt709:out_range=tv,format=yuv420p'
STEREO_DELIVERY_PAN = 'pan=stereo|c0=0.7071067811865476*c0|c1=0.7071067811865476*c0'

ASSETS = Path(__file__).resolve().parent
STORY = json.loads((ASSETS/'story.json').read_text())
FPS = 24
INK, TEAL, CREAM, GOLD = '#09282f','#80d5c9','#f6ebcd','#ffc96d'
PANEL, LINE = '#123840','#31545b'
ART_ORIGIN, ART_SIZE = (50,300), (620,620)


# ---------------------------------------------------------------------------
# Scene normalization (fixture 4-lists and dynamic dicts share one shape)
# ---------------------------------------------------------------------------

def _scene_tuple(scene):
    """(title, subtitle, tag, narration) from a fixture list or episode dict."""
    if isinstance(scene, dict):
        return (str(scene.get('title','')), str(scene.get('subtitle','')),
                str(scene.get('tag','')), str(scene.get('narration','')))
    return str(scene[0]), str(scene[1]), str(scene[2]), str(scene[3])


# ---------------------------------------------------------------------------
# Procedural motif art for dynamic episodes (fixture episodes keep atlas.png)
# ---------------------------------------------------------------------------

MOTIF_KEYWORDS = (
    ('water', ('water','puddle','rain','ocean','river','lake','sea','ice','steam',
               'cloud','drop','droplet','flood','humid','vapor','vapour','tide',
               'aquifer','glacier','dew','mist','fog','hydro')),
    ('sky',   ('sky','space','star','planet','moon','sun','orbit','galaxy','cosmos',
               'astronaut','rocket','meteor','eclipse','night','dark','light',
               'telescope','mars','venus','saturn','jupiter','gravity','vacuum',
               'satellite','comet','asteroid','universe','nebula','astronomy',
               'milky','constellation','launch',
               # observed phenomena of the upper atmosphere: without these an
               # aurora episode fell back to 'abstract' and failed V2.1
               # art direction + informational motion.
               'aurora','auroras','auroral','borealis','australis','ionosphere',
               'magnetosphere','solar wind','charged particle','airglow',
               'nightglow','halo','sunspot','solstice','equinox','twilight')),
    ('heat',  ('fire','heat','hot','lava','volcano','magma','burn','flame',
               'thermal','warm','boil','melt','eruption','geyser','steam vent',
               'overheat','overheating','cooling','temperature','friction',
               'combustion','wildfire','heatwave')),
    ('earth', ('earth','soil','rock','stone','mountain','geolog','fossil','strata',
               'crust','tectonic','earthquake','canyon','desert','island',
               'continent','mineral','erosion','sediment','cave','volcanic ash',
               'landslide','core','mantle')),
    ('life',  ('life','cell','animal','plant','biolog','body','dna',
               'species','evolution','forest','tree','leaf','insect','bird',
               'fish','microbe','bacteria','ecosystem','photosynthesis','blood',
               'bone','muscle','seed','flower','bee','organ','nerve','genome',
               'glow','glows','glowing',
               'firefly','fireflies','bioluminescence','luciferase','glowworm',
               'plankton','coral','reef','fungus','fungi','mushroom','turtle',
               'octopus','migration','hibernat','predator','camouflage')),
    ('human', ('history','ancient','empire','city','ruin','war','king','queen',
               'civilization','civilisation','rome','roman','egypt','greek',
               'castle','pyramid','invention','machine','engine','industry',
               'trade','coin','writing','language','culture','temple','pharaoh',
               'knight','sailor','explorer','compass','dynasty','revolution',
               'archaeolog','monument','silk road','colosseum',
               # print, records and exchange: the material culture of history
               # topics. Deliberately no bare 'press'/'print'/'prints' —
               # those are substrings of 'pressure' and 'footprint', which
               # belong to the air and climate subjects.
               'printing','printing press','movable type','typesetting',
               'gutenberg','presses','ink','book','books','manuscript',
               'manuscripts','scroll','scrolls','parchment','vellum','scribe',
               'scriptorium','alphabet','letters','literacy','scholar',
               'scholars','university','archive','archives','newspaper',
               'pamphlet','pamphlets','library of alexandria','ancient library',
               'great library','cartograph','mapmaker','trade route','market',
               'merchant','merchants','money','currency','coinage','barter',
               'treaty','renaissance','enlightenment','reformation',
               'monastery','feudal','viking','ottoman','byzantine','aztec',
               'maya','inca','mesopotamia','babylon','coloniz','conquest',
               'siege','battle','monarchy','kingdom',
               'road','roads','aqueduct','masonry','paving','legion','arch',
               'concrete','bridge','highway','caravan',
               'letter','parcel','envelope','postage','post office','harbor',
               'coastal','village','neighbor','neighbour','rivalry','forgiveness',
               'reconcil','doorstep','porch','lantern','folklore','parable',
               'fable','drama','story','watchmaker','clockmaker','pier')),
    ('air',   ('wind','air','atmosphere','breath','sound','storm','weather',
               'oxygen','pressure','breeze','hurricane','tornado','climate',
               'cloud formation','jet stream','monsoon',
               'lightning','thunder','thunderstorm','mirage','haze','rainbow',
               'refraction','dispersion','dust','smoke','echo','static',
               'acoustic','vibration','vibrations','wave','waves','wavelength',
               'decibel','compression','rarefaction','molecule','molecules',
               'rayleigh','scattering','spectrum','photon','prism','discharge',
               'thunderbolt')),
    # Psychology and technology used to fall back to the generic 'abstract'
    # panel, so half of every mind/machine episode looked identical. Each now
    # has its own vocabulary and its own procedural art (V2.1 art direction).
    ('mind',  ('mind','dream','dreams','memory','memories','thought','think',
               'thinking','emotion','emotions','fear','sleep','habit','habits',
               'attention','behaviour','behavior','conscious','consciousness',
               'mood','desire','psycholog','neuron','cognition','cognitive',
               'perception','learning','forget','forgets','forgetting',
               'amnesia','stress','anxiety','depression','addiction',
               'personality','decision','decisions','bias','empathy',
               'loneliness','boredom','motivation','confidence','trauma',
               'mental','curiosity','brain',
               # expressive and social behaviour: psychology topics are often
               # about a visible act (yawning, laughing, blushing) rather than
               # the word 'mind', and must not fall back to the abstract panel.
               # 'cry' is <=4 chars so it matches on word boundaries only —
               # 'encryption' and 'crystal' stay with their own families.
               'yawn','yawns','yawning','sigh','sighs','laugh','laughs',
               'laughter','cry','cries','tears','blush','blushing','smile',
               'facial','mirror neuron','imitation','contagious','social',
               'habit loop','reward','dopamine','serotonin','amygdala',
               'hippocampus','circadian','melatonin','insomnia','nap',
               'rem sleep','cortex','synapse','synapses','subconscious',
               'deja vu','déjà vu','familiarity','temporal lobe','neural',
               'nightmare','recall')),
    ('machine', ('machine','computer','software','hardware','internet',
                 'algorithm','robot','robotic','chip','semiconductor',
                 'circuit','processor','battery','batteries','screen',
                 'device','smartphone','encryption','network','data',
                 'program','sensor','drone','automation','motor','gear',
                 'wire','signal','technology','technological','antenna',
                 'quantum computing','solar panel','turbine',
                 'microchip','microchips','transistor','transistors',
                 'silicon','binary','voltage','capacitor','flash memory',
                 'logic gate','anode','cathode','lithium','electrode',
                 'clockwork','clock','escapement','pendulum','cogwheel')),
)

# Motion per motif family. Every family except the 'abstract' fallback maps to
# a movement that *explains* something (propagation, orbit, convection,
# transport) rather than merely holding attention: 'life' and 'mind' ripple
# because biological and neural processes propagate, 'machine' drifts because
# signals and material travel along a trace. 'pulse' (a breathing ring) is
# reserved for scenes with no content-derived motif.
MOTIF_MOTION = {
    'water':'ripple', 'sky':'orbit', 'heat':'rise', 'earth':'drift',
    'life':'ripple', 'human':'drift', 'air':'drift', 'mind':'ripple',
    'machine':'drift', 'abstract':'pulse',
}

# Camera intent by narrative position (V2.1 dimension 3: camera must support
# the story, not be arbitrary). The opening scene establishes with a wide
# sweep; the closing scene lifts into the resolution; the scenes in between
# carry their subject's own motion.
OPENING_MOTION = 'orbit'
CLOSING_MOTION = 'rise'

import re as _re

# Short keywords (<=4 chars) match on word boundaries only, so 'war' never
# fires inside 'toward' and 'ice' never inside 'space'. Longer keywords and
# stems ('geolog', 'biolog', 'civilization') match as substrings.
_MOTIF_PATTERNS = tuple(
    (family, tuple(
        _re.compile(r'\b'+_re.escape(kw)+r'\b') if len(kw) <= 4
        else _re.compile(_re.escape(kw))
        for kw in keywords
    ))
    for family, keywords in MOTIF_KEYWORDS
)


def classify_motif(scene, fallback='abstract'):
    """Deterministic motif family from the scene's own generated text."""
    if isinstance(scene, dict):
        explicit = scene.get('motif_family')
        if isinstance(explicit, str) and explicit in MOTIF_DRAW:
            return explicit
    text = ' '.join(_scene_tuple(scene)).lower()
    best, best_hits = fallback, 0
    for family, patterns in _MOTIF_PATTERNS:
        hits = sum(1 for pattern in patterns if pattern.search(text))
        if hits > best_hits:
            best, best_hits = family, hits
    return best


def _hash01(i, j, k=0):
    """Deterministic pseudo-random in [0,1) — no RNG state, reproducible art."""
    v = (i*374761393 + j*668265263 + k*1274126177) % 2147483647
    v = (v ^ (v >> 13)) * 1274126177 % 2147483647
    return (v % 100000) / 100000.0


def _panel():
    """Field-journal art panel matching the atlas footprint."""
    art = Image.new('RGB', ART_SIZE, INK)
    d = ImageDraw.Draw(art)
    d.rectangle((0,0,ART_SIZE[0]-1,ART_SIZE[1]-1), outline=LINE, width=2)
    return art, d


def _motif_water(i, d):
    w,h = ART_SIZE
    sun_r = 34
    d.ellipse((w-150-sun_r, 70-sun_r, w-150+sun_r, 70+sun_r), outline=GOLD, width=3)
    for layer,(amp,phase,y,color,width) in enumerate([
            (10,0.0,300,TEAL,3),(14,2.1,360,CREAM,2),(9,4.2,420,TEAL,2)]):
        pts = [(x, y+amp*math.sin(x/70+phase+i)) for x in range(20,w-20,8)]
        d.line(pts, fill=color, width=width)
    # the puddle the story follows, centered on the ripple marker anchor
    # (full-frame 236,790 -> art-local 186,490)
    d.ellipse((186-130, 490-40, 186+130, 490+40), outline=CREAM, width=3)
    for j in range(7):
        x = 60+int(_hash01(i,j)*480); y = 470+int(_hash01(i,j,1)*110)
        r = 5+int(_hash01(i,j,2)*9)
        d.ellipse((x-r,y-r,x+r,y+r), outline=TEAL, width=2)
        d.line((x,y-r-6,x,y+r+6), fill=TEAL, width=1)


def _motif_sky(i, d):
    w,h = ART_SIZE
    for y in range(0, h, 8):  # depth gradient toward the horizon
        shade = 9 + int(30*(y/h))
        d.line((0,y,w,y), fill=(shade, 40+shade, 47+shade))
    for j in range(46):
        x = int(_hash01(i,j)*w); y = int(_hash01(i,j,1)*(h-120))
        r = 1+int(_hash01(i,j,2)*2.4)
        d.ellipse((x-r,y-r,x+r,y+r), fill=CREAM if j%3 else TEAL)
    px,py,pr = 407, 172, 74  # planet on the orbit anchor (457,472 -> art-local)
    d.ellipse((px-pr,py-pr,px+pr,py+pr), fill='#1d5a63', outline=GOLD, width=3)
    d.arc((px-pr,py-pr,px+pr,py+pr), 200, 340, fill=CREAM, width=2)
    d.ellipse((px-pr-46,py-16,px+pr+46,py+16), outline=TEAL, width=2)
    d.ellipse((px-pr-46,py-16,px+pr+46,py+16), outline=PANEL, width=1)
    for j in range(3):
        rr = 150+j*58
        d.ellipse((px-rr,py-rr*0.55,px+rr,py+rr*0.55), outline=LINE, width=1)


def _motif_heat(i, d):
    w,h = ART_SIZE
    d.line((0,h-90,w,h-90), fill=LINE, width=2)
    vx, vy = 170, 446  # vent on the rise anchor (220,746 -> art-local)
    d.polygon([(vx-190,h-90),(vx,vy-120),(vx+190,h-90)], fill='#20454d', outline=CREAM)
    d.polygon([(vx-34,vy-104),(vx,vy-150),(vx+34,vy-104)], fill=GOLD)
    for j in range(9):
        x = vx-26+int(_hash01(i,j)*52); y = vy-170-int(_hash01(i,j,1)*190)
        r = 4+int(_hash01(i,j,2)*10)
        d.ellipse((x-r,y-r,x+r,y+r), outline=GOLD if j%2 else TEAL, width=2)
    sx,sy = w-120, 110
    d.ellipse((sx-40,sy-40,sx+40,sy+40), outline=GOLD, width=3)
    for j in range(10):
        a = j*math.pi/5
        d.line((sx+52*math.cos(a),sy+52*math.sin(a),sx+70*math.cos(a),sy+70*math.sin(a)),
               fill=GOLD, width=2)
    for j in range(5):
        x0 = 40+int(_hash01(i,j,3)*(w-160)); y0 = h-70+int(_hash01(i,j,4)*40)
        d.line((x0,y0,x0+70,y0), fill='#a3552f' if j%2 else LINE, width=3)


def _motif_earth(i, d):
    w,h = ART_SIZE
    bands = [CREAM, GOLD, LINE, '#3f6f68', TEAL]
    y = 150
    for k,color in enumerate(bands):
        y2 = y + 88 + int(_hash01(i,k)*26)
        pts_top = [(x, y+12*math.sin(x/90+k*1.7+i)) for x in range(0,w,10)]
        pts_bot = [(x, y2+12*math.sin(x/90+k*1.7+i)) for x in range(w,0,-10)]
        d.polygon(pts_top+pts_bot, fill=color if k%2 else PANEL, outline=color)
        y = y2
    cx,cy = 300, 300
    for t in range(0, 3*360, 6):  # fossil spiral on the strata
        a = math.radians(t); r = 6+a*7.5
        x,y = cx+r*math.cos(a)*0.9, cy+r*math.sin(a)*0.55
        d.ellipse((x-1.5,y-1.5,x+1.5,y+1.5), fill=CREAM)
    for j in range(6):
        x = 40+int(_hash01(i,j,1)*(w-100)); yy = 40+int(_hash01(i,j,2)*80)
        rr = 6+int(_hash01(i,j,3)*10)
        d.ellipse((x-rr,yy-rr*0.6,x+rr,yy+rr*0.6), outline=TEAL, width=2)


def _motif_life(i, d):
    w,h = ART_SIZE
    cx,cy,r = 310, 330, 170
    d.ellipse((cx-r,cy-r,cx+r,cy+r), outline=CREAM, width=3)
    d.ellipse((cx-r+18,cy-r+18,cx+r-18,cy+r-18), outline=LINE, width=1)
    d.ellipse((cx-52,cy-52,cx+52,cy+52), fill='#1d5a63', outline=GOLD, width=3)
    d.ellipse((cx-16,cy-16,cx+16,cy+16), fill=GOLD)
    for j in range(8):  # dendrites / veins
        a = j*math.pi/4 + 0.3
        x1,y1 = cx+60*math.cos(a), cy+60*math.sin(a)
        x2,y2 = cx+(r-24)*math.cos(a), cy+(r-24)*math.sin(a)
        d.line((x1,y1,x2,y2), fill=TEAL, width=2)
        for s in (-1,1):
            d.line((x2,y2, x2+s*26*math.cos(a+1.2), y2+s*26*math.sin(a+1.2)),
                   fill=TEAL, width=2)
    for j in range(10):
        a = _hash01(i,j)*2*math.pi; rr = 80+_hash01(i,j,1)*70
        x,y = cx+rr*math.cos(a), cy+rr*math.sin(a)
        d.ellipse((x-5,y-5,x+5,y+5), outline=CREAM, width=2)
    for j,((sx,sy,sr)) in enumerate([(90,520,44),(520,140,34),(540,520,26)]):
        d.ellipse((sx-sr,sy-sr,sx+sr,sy+sr), outline=TEAL, width=2)
        d.ellipse((sx-6,sy-6,sx+6,sy+6), fill=GOLD)


def _motif_human(i, d):
    w,h = ART_SIZE
    d.line((0,h-80,w,h-80), fill=CREAM, width=2)
    d.line((0,h-64,w,h-64), fill=LINE, width=2)
    sx,sy = 470, 140
    d.ellipse((sx-46,sy-46,sx+46,sy+46), outline=GOLD, width=3)
    cols = 4
    for j in range(cols):
        x = 70 + j*(w-190)//max(1,cols-1)
        d.rectangle((x-16, 170, x+16, h-96), fill=PANEL, outline=CREAM)
        d.rectangle((x-26, 156, x+26, 170), fill=CREAM)
        d.rectangle((x-26, h-96, x+26, h-80), fill=CREAM)
        for k in range(5):
            d.line((x-12+k*6, 176, x-12+k*6, h-100), fill=LINE, width=1)
    d.rectangle((40, 120, w-40, 156), fill=PANEL, outline=GOLD)
    d.polygon([(w//2-70, 120),(w//2, 60),(w//2+70, 120)], outline=CREAM)
    for j in range(7):
        x = 30+int(_hash01(i,j)*(w-60)); y = h-58+int(_hash01(i,j,1)*40)
        d.ellipse((x-4,y-4,x+4,y+4), outline=LINE, width=1)


def _motif_air(i, d):
    w,h = ART_SIZE
    for k in range(6):
        y0 = 90 + k*88
        amp = 14+int(_hash01(i,k)*20); phase = _hash01(i,k,1)*6.28
        pts = [(x, y0+amp*math.sin(x/80+phase)) for x in range(20,w-20,8)]
        d.line(pts, fill=TEAL if k%2 else CREAM, width=2 if k%2 else 1)
    cx,cy = 300, 330
    for t in range(0, 4*360, 8):  # swirl
        a = math.radians(t); r = 10+a*8.2
        x,y = cx+r*math.cos(a)*0.35+ (a*7 % 120), cy+r*math.sin(a)*0.35
        if x < w-10:
            d.point((x,y), fill=GOLD)
    for j in range(4):
        x = 80+int(_hash01(i,j,2)*(w-180)); y = 60+int(_hash01(i,j,3)*(h-200))
        d.line((x,y,x+14,y-9,x+28,y), fill=CREAM, width=2)
    d.ellipse((cx-6,cy-6,cx+6,cy+6), outline=GOLD, width=2)


def _motif_abstract(i, d):
    w,h = ART_SIZE
    cx,cy = w//2, h//2
    for k in range(7):
        r = 60+k*40
        color = (TEAL, GOLD, CREAM)[k%3]
        d.rounded_rectangle((cx-r,cy-int(r*0.8),cx+r,cy+int(r*0.8)),
                            radius=28, outline=color, width=2 if k%2 else 3)
    for j in range(30):
        x = int(_hash01(i,j)*w); y = int(_hash01(i,j,1)*h)
        d.ellipse((x-2,y-2,x+2,y+2), fill=LINE)
    d.ellipse((cx-16,cy-16,cx+16,cy+16), fill=GOLD)


def _motif_mind(i, d):
    """Head in profile with a memory graph; the ripple anchor (art-local
    186,490) sits inside the skull so propagation reads as thought."""
    w,h = ART_SIZE
    cx,cy = 300, 300
    d.ellipse((cx-210,cy-230,cx+190,cy+210), outline=CREAM, width=3)
    d.ellipse((cx-192,cy-212,cx+172,cy+192), outline=LINE, width=1)
    # brain folds
    for k,(ox,oy,rr) in enumerate([(cx-70,cy-110,86),(cx+40,cy-120,74),
                                   (cx-90,cy-10,80),(cx+30,cy+10,66)]):
        d.arc((ox-rr,oy-rr,ox+rr,oy+rr), 200+k*18, 340+k*18,
              fill=TEAL if k%2 else GOLD, width=3)
        d.arc((ox-rr+22,oy-rr+22,ox+rr-22,oy+rr-22), 20+k*24, 160+k*24,
              fill=LINE, width=2)
    # brain stem + neck
    d.line((cx-20,cy+150,cx-20,cy+250), fill=CREAM, width=3)
    d.line((cx-70,cy+250,cx+60,cy+250), fill=LINE, width=2)
    # memory graph around the ripple focus (186,490 art-local)
    fx,fy = 186, 490
    nodes = [(fx,fy)]
    for j in range(7):
        a = _hash01(i,j)*2*math.pi; rr = 60+_hash01(i,j,1)*120
        nodes.append((fx+rr*math.cos(a)*1.1, fy+rr*math.sin(a)*0.7))
    for j,(x,y) in enumerate(nodes[1:], start=1):
        d.line((nodes[0][0],nodes[0][1],x,y), fill=TEAL, width=2)
        d.ellipse((x-9,y-9,x+9,y+9), outline=CREAM, width=2)
        d.ellipse((x-3,y-3,x+3,y+3), fill=GOLD)
        if j > 1:
            px,py = nodes[j-1]
            d.line((px,py,x,y), fill=LINE, width=1)
    d.ellipse((fx-26,fy-26,fx+26,fy+26), outline=GOLD, width=3)
    d.ellipse((fx-8,fy-8,fx+8,fy+8), fill=GOLD)
    # sleep/wake arc above the head
    d.arc((cx-150,cy-260,cx+150,cy+40), 200, 340, fill=LINE, width=2)
    for j in range(5):
        x = cx-120+j*60; y = cy-236+int(_hash01(i,j,3)*16)
        d.ellipse((x-3,y-3,x+3,y+3), fill=TEAL)


def _motif_machine(i, d):
    """Circuit panel: the drift markers travel the highlighted trace from
    art-local (418,315) down-left to (278,445)."""
    w,h = ART_SIZE
    for k in range(0, w, 62):            # board grid
        d.line((k,20,k,h-20), fill=LINE, width=1)
    for k in range(0, h, 62):
        d.line((20,k,w-20,k), fill=LINE, width=1)
    # chips with pins
    for (bx,by,bw,bh) in [(70,90,150,110),(400,420,160,120)]:
        d.rounded_rectangle((bx,by,bx+bw,by+bh), radius=10, fill=PANEL,
                            outline=CREAM, width=2)
        for k in range(5):
            x = bx+18+k*(bw-36)//4
            d.line((x,by-14,x,by), fill=TEAL, width=2)
            d.line((x,by+bh,x,by+bh+14), fill=TEAL, width=2)
        d.ellipse((bx+18,by+18,bx+30,by+30), fill=GOLD)
    # the signal trace the drift markers follow
    x0,y0,x1,y1 = 418, 315, 278, 445
    d.line((x0,y0,x0-70,y0,x0-70,y0+70,x1,y1), fill=CREAM, width=3)
    d.line((x1,y1,x1-60,y1,x1-60,y1+60), fill=CREAM, width=3)
    for (px,py) in [(x0,y0),(x0-70,y0),(x0-70,y0+70),(x1,y1),(x1-60,y1+60)]:
        d.rectangle((px-8,py-8,px+8,py+8), outline=GOLD, width=2)
        d.rectangle((px-3,py-3,px+3,py+3), fill=GOLD)
    # secondary traces + pads
    for j in range(6):
        sx = 40+int(_hash01(i,j)*(w-120)); sy = 250+int(_hash01(i,j,1)*240)
        d.line((sx,sy,sx+70,sy,sx+70,sy-46), fill=TEAL, width=2)
        d.ellipse((sx-5,sy-5,sx+5,sy+5), outline=TEAL, width=2)
    # waveform / clock along the bottom
    pts = [(x, h-70+16*math.sin(x/34+i)) for x in range(40, w-40, 10)]
    d.line(pts, fill=GOLD, width=2)
    d.rectangle((w-150, 60, w-60, 130), outline=TEAL, width=2)
    d.line((w-140,95,w-110,95,w-104,74,w-96,116,w-88,95,w-70,95), fill=CREAM, width=2)


MOTIF_DRAW = {
    'water':_motif_water, 'sky':_motif_sky, 'heat':_motif_heat,
    'earth':_motif_earth, 'life':_motif_life, 'human':_motif_human,
    'air':_motif_air, 'mind':_motif_mind, 'machine':_motif_machine,
    'abstract':_motif_abstract,
}


def motif_art(i, scene):
    """Deterministic procedural illustration for one generated scene."""
    family = classify_motif(scene)
    art, d = _panel()
    MOTIF_DRAW[family](i, d)
    return art, family


# ---------------------------------------------------------------------------
# Plates and animation
# ---------------------------------------------------------------------------

def _font(face, size):
    return ImageFont.truetype('DejaVu'+face+'.ttf', size)


def _fit_text(d, text, font, max_width, max_lines):
    """Deterministic word wrap + ellipsis so generated text never overflows."""
    words = str(text).split()
    lines, current = [], ''
    for word in words:
        trial = f'{current} {word}'.strip()
        if d.textlength(trial, font=font) <= max_width or not current:
            current = trial
        else:
            lines.append(current); current = word
    if current:
        lines.append(current)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        while lines[-1] and d.textlength(lines[-1]+'…', font=font) > max_width:
            lines[-1] = lines[-1][:-1]
        lines[-1] = lines[-1].rstrip()+'…'
    return lines


def plate(i, scene, episode=None):
    title, subtitle, tag, _ = _scene_tuple(scene)
    im = Image.new('RGB',(720,1280), INK)
    d = ImageDraw.Draw(im)
    def label(x,y,text,size,color=CREAM,face='SansMono'):
        font=_font(face,size)
        d.text((x,y),text,font=font,fill=color)
    label(48,54,'TERRA MIND   /   FIELD JOURNAL',21,TEAL)
    d.line((48,105,672,105),fill=TEAL)
    if episode is None:
        # Water v1.0.0 fixture plate — unchanged.
        label(48,146,f'WATER STUDIES     FIG. 0{i+1}',22,GOLD)
        label(44,199,title,62,face='Serif')
        atlas=Image.open(ASSETS/'atlas.png').convert('RGBA')
        im.paste(atlas,(50,300),atlas)
        label(48,974,tag.upper(),22,TEAL)
        label(44,1022,subtitle,48,face='Serif')
        label(48,1200,'HYDROLOGY   /   SERIES 01',18,TEAL)
        return im
    series = str(episode.get('series_label') or 'FIELD STUDIES').upper()
    footer = str(episode.get('footer_label') or 'TERRA MIND   /   FIELD JOURNAL')
    label(48,146,f'{series}     FIG. {i+1:02d}',22,GOLD)
    # Metric-safe title layout strictly inside TEXT_BANDS["title"] = (175, 300)
    # so 2-line descenders (g, p, q, y) never touch ART_BOX (y=300) or STATIC_CONTROL_BOX (y=175).
    title_font_1l = _font('Serif', 60)
    title_lines = _fit_text(d, title, title_font_1l, 632, 2)
    if len(title_lines) <= 1:
        title_font = title_font_1l
        ty, t_step = 194, 60
    else:
        title_font = _font('Serif', 48)
        title_lines = _fit_text(d, title, title_font, 632, 2)
        ty, t_step = 178, 50
    for line in title_lines:
        d.text((44, ty), line, font=title_font, fill=CREAM)
        ty += t_step
    art,_family = motif_art(i, scene)
    im.paste(art,ART_ORIGIN)
    label(48,974,tag.upper()[:46],22,TEAL)
    # Metric-safe subtitle layout strictly inside TEXT_BANDS["subtitle"] = (1010, 1130)
    sub_font = _font('Serif', 46)
    sub_lines = _fit_text(d, subtitle, sub_font, 632, 2)
    sy = 1030 if len(sub_lines) <= 1 else 1012
    for line in sub_lines:
        d.text((44, sy), line, font=sub_font, fill=CREAM)
        sy += 50
    label(48,1200,footer[:60],18,TEAL)
    return im


def motion_for(i, scene, episode=None):
    """Motion directive for one generated scene: subject motion, shaped by
    narrative position (establish -> explain -> resolve).

    Public so the creative validator inspects exactly what the renderer does
    instead of re-deriving it. Returns None for the Water v1.0.0 fixture path,
    which keeps its original per-index motion.
    """
    if episode is None:
        return None            # fixture: original per-index motion
    family = classify_motif(scene)
    motion = MOTIF_MOTION.get(family, 'pulse')
    scenes = episode.get('scenes') if isinstance(episode, dict) else None
    total = len(scenes) if isinstance(scenes, list) else 0
    if total >= 3:
        if i == 0:
            motion = OPENING_MOTION
        elif i == total - 1:
            motion = CLOSING_MOTION
    return motion


def _motion_for(i, scene, episode):
    return motion_for(i, scene, episode)


# ---------------------------------------------------------------------------
# 3D Low-Poly / Isometric Projection & Scientific Motion Graphics (Phase 2)
# ---------------------------------------------------------------------------

_HEX_CACHE = {}


def _hex_rgb(code):
    rgb = _HEX_CACHE.get(code)
    if rgb is None:
        h = code.lstrip('#')
        rgb = (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
        _HEX_CACHE[code] = rgb
    return rgb


def _shade_rgb(base_hex, intensity):
    r, g, b = _hex_rgb(base_hex)
    k = max(0.28, min(1.35, float(intensity)))
    return (min(255, int(r * k)), min(255, int(g * k)), min(255, int(b * k)))


def _rot3(pt, rx, ry, rz=0.0):
    x, y, z = pt
    cy, sy = math.cos(ry), math.sin(ry)
    x, z = x * cy + z * sy, -x * sy + z * cy
    cx, sx = math.cos(rx), math.sin(rx)
    y, z = y * cx - z * sx, y * sx + z * cx
    if rz:
        cz, sz = math.cos(rz), math.sin(rz)
        x, y = x * cz - y * sz, x * sz + y * cz
    return (x, y, z)


def _draw_3d_mesh(d, verts, faces, cx, cy, scale, rx, ry, rz=0.0,
                  base_color='#1d6b75', wire_color=TEAL):
    """Project and flat-shade a low-poly 3D mesh with painter's depth sorting."""
    transformed = [_rot3(v, rx, ry, rz) for v in verts]
    fov = 4.2
    projected = []
    for x, y, z in transformed:
        persp = fov / (fov + z + 2.4)
        projected.append((cx + x * scale * persp, cy - y * scale * persp, z))

    light = (0.45, 0.70, -0.55)
    draw_list = []
    for face in faces:
        p0, p1, p2 = transformed[face[0]], transformed[face[1]], transformed[face[2]]
        ux, uy, uz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
        vx, vy, vz = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        nlen = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
        nx, ny, nz = nx / nlen, ny / nlen, nz / nlen
        # Back-face cull for closed convex solids; keep double-sided when flat
        avg_z = sum(transformed[idx][2] for idx in face) / len(face)
        dot = abs(nx * light[0] + ny * light[1] + nz * light[2])
        pts_2d = [(projected[idx][0], projected[idx][1]) for idx in face]
        draw_list.append((avg_z, dot, pts_2d))

    draw_list.sort(key=lambda item: item[0], reverse=True)
    for _z, dot, pts_2d in draw_list:
        fill = _shade_rgb(base_color, 0.45 + 0.85 * dot)
        d.polygon(pts_2d, fill=fill, outline=wire_color)


# Canonical low-poly 3D meshes (unit-scale)
_OCTA_V = [(0, 1.15, 0), (0, -1.15, 0), (1, 0, 0), (-1, 0, 0), (0, 0, 1), (0, 0, -1)]
_OCTA_F = [
    (0, 2, 4), (0, 4, 3), (0, 3, 5), (0, 5, 2),
    (1, 4, 2), (1, 3, 4), (1, 5, 3), (1, 2, 5),
]
_CUBE_V = [
    (-1, -0.7, -1), (1, -0.7, -1), (1, 0.7, -1), (-1, 0.7, -1),
    (-1, -0.7, 1), (1, -0.7, 1), (1, 0.7, 1), (-1, 0.7, 1),
]
_CUBE_F = [
    (0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4),
    (2, 3, 7, 6), (1, 2, 6, 5), (0, 3, 7, 4),
]
_PYR_V = [(0, 1.25, 0), (-1, -0.8, -1), (1, -0.8, -1), (1, -0.8, 1), (-1, -0.8, 1)]
_PYR_F = [(0, 1, 2), (0, 2, 3), (0, 3, 4), (0, 4, 1), (1, 2, 3, 4)]


def _draw_narrative_infographic(d, purpose, i, t):
    """Scene-differentiating 2D infographic layer aligned to narrative purpose."""
    ax0, ay0 = ART_ORIGIN
    aw, ah = ART_SIZE
    p = str(purpose or 'explain').lower()
    if p == 'hook':
        # Concentric discovery reticle in upper-left quadrant
        rx, ry = ax0 + 148, ay0 + 178
        for k in range(3):
            rad = 32 + k * 24 + int(8 * math.sin(t * 2 * math.pi + k))
            d.ellipse((rx - rad, ry - rad, rx + rad, ry + rad),
                      outline=GOLD if k == 0 else TEAL, width=2 if k == 0 else 1)
        d.line((rx - 86, ry, rx + 86, ry), fill=LINE, width=1)
        d.line((rx, ry - 86, rx, ry + 86), fill=LINE, width=1)
    elif p == 'setup':
        # Field-journal calibration scale ruler along left edge of ART_BOX
        sx = ax0 + 26
        d.line((sx, ay0 + 78, sx, ay0 + ah - 84), fill=TEAL, width=2)
        for step in range(9):
            yy = ay0 + 90 + step * 52
            tick = 18 if step % 2 == 0 else 10
            d.line((sx, yy, sx + tick, yy), fill=GOLD if step % 4 == 0 else TEAL, width=2)
        cursor_y = ay0 + 90 + int(t * 416)
        d.polygon([(sx + 20, cursor_y), (sx + 34, cursor_y - 7), (sx + 34, cursor_y + 7)], fill=GOLD)
    elif p == 'mechanism':
        # Animated directional process-flow vector arrows across mid-panel
        y_mid = ay0 + 468
        d.line((ax0 + 46, y_mid, ax0 + aw - 46, y_mid), fill=LINE, width=2)
        for k in range(4):
            u = (t * 1.4 + k * 0.25) % 1.0
            px = ax0 + 56 + int(u * (aw - 130))
            d.polygon([(px + 16, y_mid), (px, y_mid - 8), (px, y_mid + 8)], fill=GOLD if k % 2 == 0 else TEAL)
        for node_x in (ax0 + 92, ax0 + 310, ax0 + 528):
            d.ellipse((node_x - 10, y_mid - 10, node_x + 10, y_mid + 10), fill=PANEL, outline=CREAM, width=2)
    elif p == 'evidence':
        # Comparative data bar-chart graphic in lower-left quadrant
        bx0, by0 = ax0 + 36, ay0 + 510
        d.line((bx0, by0, bx0 + 210, by0), fill=CREAM, width=2)
        heights = [54, 96, 134, 82, 118]
        for k, h_val in enumerate(heights):
            grow = min(1.0, max(0.15, t * 1.6 - k * 0.12))
            bh = int(h_val * grow)
            x1 = bx0 + 14 + k * 38
            col = GOLD if k == 2 else (TEAL if k % 2 else '#2f6d78')
            d.rectangle((x1, by0 - bh, x1 + 24, by0 - 1), fill=col, outline=CREAM)
    elif p == 'implication':
        # Cause -> effect dual-node propagation arc
        x1, y1 = ax0 + 120, ay0 + 470
        x2, y2 = ax0 + 490, ay0 + 430
        d.line((x1, y1, x2, y2), fill=LINE, width=2)
        d.ellipse((x1 - 18, y1 - 18, x1 + 18, y1 + 18), fill=PANEL, outline=TEAL, width=2)
        d.ellipse((x2 - 22, y2 - 22, x2 + 22, y2 + 22), fill=PANEL, outline=GOLD, width=2)
        px = x1 + (x2 - x1) * ((t * 1.5) % 1.0)
        py = y1 + (y2 - y1) * ((t * 1.5) % 1.0)
        d.ellipse((px - 7, py - 7, px + 7, py + 7), fill=GOLD, outline=CREAM)
    elif p == 'resolution':
        # Ascending synthesis arcs framing the closing payoff
        cx, cy = ax0 + aw // 2, ay0 + 490
        for k in range(3):
            rad = 90 + k * 42 + int(10 * t)
            d.arc((cx - rad, cy - rad, cx + rad, cy + rad), 200, 340,
                  fill=GOLD if k == 0 else TEAL, width=2)


def _draw_3d_accent(d, family, i, t, purpose='explain'):
    """Render a topic-matched 3D low-poly visual accent (~30% of art panel)
    with scene-index and narrative-purpose spatial differentiation."""
    ax0, ay0 = ART_ORIGIN
    # Scene-dependent spatial offset so consecutive scenes in the same motif
    # family never share identical 3D framing.
    shift_x = ((i % 3) - 1) * 52
    shift_y = ((i % 2) * 34) - 14
    scale_mod = 0.92 + 0.12 * (i % 3)
    # Keep 3D focal anchor balanced inside ART_BOX without covering text bands
    if family == 'sky':
        cx = max(ax0 + 140, min(ax0 + 490, ax0 + 420 + shift_x))
        cy = max(ay0 + 145, min(ay0 + 360, ay0 + 195 + shift_y))
        mesh_v, mesh_f = (_PYR_V, _PYR_F) if purpose in ('evidence', 'resolution') else (_OCTA_V, _OCTA_F)
        _draw_3d_mesh(d, mesh_v, mesh_f, cx, cy, int(72 * scale_mod), 0.45 + 0.1 * i, t * 2.8 + i, 0.15,
                      base_color='#216c78', wire_color=GOLD)
        # Tilted 3D orbital ring segments
        ring_pts = []
        for s in range(28):
            ang = s * 2 * math.pi / 28 + t * 1.4
            rx3, ry3, rz3 = _rot3((1.65 * math.cos(ang), 0.0, 1.65 * math.sin(ang)), 0.55, 0.35 + 0.2 * i)
            p = 4.2 / (4.2 + rz3 + 2.4)
            ring_pts.append((cx + rx3 * 76 * p, cy - ry3 * 76 * p))
        if len(ring_pts) > 2:
            d.line(ring_pts + [ring_pts[0]], fill=TEAL, width=2)
    elif family == 'air':
        # 3D acoustic/pressure longitudinal wave lattice (real compression/rarefaction)
        cx, cy = ax0 + 310, ay0 + 285
        cols, rows = 9, 5
        for r in range(rows):
            for c in range(cols):
                nx = (c / (cols - 1) - 0.5) * 2.4
                ny = (r / (rows - 1) - 0.5) * 1.3
                phase = (c * 0.85) - (t * 2 * math.pi * 2.2) + i * 0.6
                disp = 0.18 * math.sin(phase)
                density = math.cos(phase)
                vx, vy, vz = _rot3((nx + disp, ny, 0.25 * math.sin(phase + r * 0.4)), 0.28, -0.25 + 0.18 * t)
                p = 4.2 / (4.2 + vz + 2.4)
                sx, sy = cx + vx * 165 * p, cy - vy * 165 * p
                rad = max(4, int((6.5 + 2.8 * density) * p))
                col = GOLD if density > 0.35 else (TEAL if density > -0.25 else '#357480')
                d.ellipse((sx - rad, sy - rad, sx + rad, sy + rad), fill=col, outline=CREAM)
        # Compact 3D vibrating source prism on the left
        _draw_3d_mesh(d, _CUBE_V, _CUBE_F, ax0 + 88, ay0 + 285, 36, 0.4, 0.6 + 0.25 * math.sin(t * 18),
                      base_color='#b58336', wire_color=GOLD)
    elif family == 'water':
        _draw_3d_mesh(d, _CUBE_V, _CUBE_F, ax0 + 445 + shift_x // 2, ay0 + 220 + shift_y, int(62 * scale_mod),
                      0.52, t * 1.9 + i, base_color='#1f707d', wire_color=TEAL)
    elif family == 'heat':
        _draw_3d_mesh(d, _PYR_V, _PYR_F, ax0 + 440 + shift_x // 2, ay0 + 245 + shift_y, int(72 * scale_mod),
                      0.32, t * 2.1 + i, base_color='#a3552f', wire_color=GOLD)
    elif family == 'earth':
        # Layered isometric geological cutaway prism
        _draw_3d_mesh(d, _CUBE_V, _CUBE_F, ax0 + 445 + shift_x // 2, ay0 + 215 + shift_y, int(68 * scale_mod),
                      0.58, 0.78 + t * 1.2 + i * 0.4, base_color='#4d6c5d', wire_color=CREAM)
    elif family in ('life', 'mind'):
        mesh_v, mesh_f = (_CUBE_V, _CUBE_F) if i % 2 else (_OCTA_V, _OCTA_F)
        _draw_3d_mesh(d, mesh_v, mesh_f, ax0 + 455 + shift_x // 2, ay0 + 195 + shift_y, int(62 * scale_mod),
                      0.4 + t * 1.4, t * 2.4 + i, base_color='#276975',
                      wire_color=TEAL if family == 'life' else GOLD)
    elif family in ('human', 'machine'):
        mesh_v, mesh_f = (_PYR_V, _PYR_F) if (family == 'human' and i % 2) else (_CUBE_V, _CUBE_F)
        _draw_3d_mesh(d, mesh_v, mesh_f, ax0 + 455 + shift_x // 2, ay0 + 205 + shift_y, int(62 * scale_mod),
                      0.52, 0.65 + t * 1.6 + i * 0.5, base_color='#2a5a66', wire_color=GOLD)
    else:
        _draw_3d_mesh(d, _OCTA_V, _OCTA_F, ax0 + 455 + shift_x // 2, ay0 + 195 + shift_y, int(64 * scale_mod),
                      0.35 + t, t * 2.2 + i, base_color='#1e5f6b', wire_color=GOLD)


def _draw_infographic_hud(d, scene, i, total, t):
    """Draw narrative role badge + synchronized clause callout inside ART_BOX."""
    ax0, ay0 = ART_ORIGIN
    aw, ah = ART_SIZE
    purpose = str(scene.get('narrative_purpose') or ('hook' if i == 0 else ('resolution' if i == total - 1 else 'explain'))).upper()
    badge_font = _font('SansMono', 15)
    badge_text = f"{i + 1:02d}/{total:02d}  {purpose}"
    bw = int(d.textlength(badge_text, font=badge_font)) + 20
    d.rounded_rectangle((ax0 + 14, ay0 + 14, ax0 + 14 + bw, ay0 + 44),
                        radius=6, fill=PANEL, outline=TEAL, width=1)
    d.text((ax0 + 24, ay0 + 20), badge_text, font=badge_font, fill=GOLD)

    # Synchronized spoken-clause / emphasis indicator along bottom edge of ART_BOX
    timing = scene.get('timing') if isinstance(scene, dict) else None
    sync_events = (timing or {}).get('sync_events') if isinstance(timing, dict) else None
    overlays = scene.get('text_overlays') if isinstance(scene, dict) else None
    active_text = ""
    active_kw = ""
    if isinstance(sync_events, list) and sync_events:
        idx = min(len(sync_events) - 1, int(t * len(sync_events)))
        ev = sync_events[idx]
        active_text = str(ev.get('text') or '')
        active_kw = str(ev.get('emphasis_word') or '')
    elif isinstance(overlays, dict):
        clauses = overlays.get('clauses') or []
        if clauses:
            active_text = str(clauses[min(len(clauses) - 1, int(t * len(clauses)))])
        kws = overlays.get('emphasis_keywords') or []
        if kws:
            active_kw = str(kws[min(len(kws) - 1, int(t * len(kws)))])

    if active_text:
        bar_y0, bar_y1 = ay0 + ah - 58, ay0 + ah - 12
        d.rounded_rectangle((ax0 + 14, bar_y0, ax0 + aw - 14, bar_y1),
                            radius=8, fill='#0b2229', outline=LINE, width=1)
        # Kinetic scene progress indicator inside the callout bar
        fill_w = int((aw - 32) * max(0.02, min(1.0, t)))
        d.rectangle((ax0 + 16, bar_y1 - 4, ax0 + 16 + fill_w, bar_y1 - 1), fill=TEAL)
        cap_font = _font('Sans', 17)
        prefix = f"[{active_kw}]  " if active_kw else ""
        lines = _fit_text(d, prefix + active_text, cap_font, aw - 52, 1)
        if lines:
            d.text((ax0 + 26, bar_y0 + 12), lines[0], font=cap_font, fill=CREAM)


def animate(base, i, t, motion=None, total=5, scene=None, family=None, progress=None):
    im = base.copy()
    d = ImageDraw.Draw(im)
    # Fixture mode (motion is None) stays bit-identical to Water v1.0.0.
    if motion is None:
        for j in range(14):
            u = (t * (2 if i == 0 else 4) + j / 14) % 1
            if i == 0:
                x, y = 236, 790
                r = 4 + u * 89
                d.ellipse((x - r, y - r / 5, x + r, y + r / 5), outline=TEAL, width=2)
                continue
            if i == 1:
                x, y = 220 + 26 * math.sin(j + 5 * u), 746 - 230 * u
            elif i == 2:
                x, y = 457 + math.cos(j * 2) * (100 - 65 * u), 472 + math.sin(j * 2) * (100 - 65 * u)
            elif i == 3:
                x, y = 402 + (j * 19) % 100, 518 + 155 * u
            else:
                x, y = 468 - 140 * u, 615 + 130 * u
            r = 2 + int(4 * u)
            d.ellipse((x - r, y - r, x + r, y + r), fill=GOLD if i == 1 else TEAL)
        d.rectangle((48, 1154, 672, 1158), fill=LINE)
        d.rectangle((48, 1154, 48 + 624 * (i + t) / total, 1158), fill=GOLD)
        return im

    # --- Dynamic 2D Motion Graphics + 3D Low-Poly Accents (Phase 2) ---
    ax0, ay0 = ART_ORIGIN
    aw, ah = ART_SIZE

    # Subtle parallax camera depth grid inside ART_BOX (never touches STATIC_CONTROL_BOX)
    drift_px = int((t - 0.5) * 28)
    for gx in range(ax0 + 40 + (drift_px % 60), ax0 + aw - 20, 60):
        d.line((gx, ay0 + 2, gx, ay0 + ah - 2), fill='#13363e', width=1)

    # 3D low-poly visual element (~30% focal accent) + narrative-purpose 2D infographic layer
    active_family = family or (classify_motif(scene) if isinstance(scene, dict) else 'abstract')
    purpose = (
        str(scene.get('narrative_purpose') or '')
        if isinstance(scene, dict) else ''
    ) or ('hook' if i == 0 else ('resolution' if i == total - 1 else 'explain'))
    _draw_narrative_infographic(d, purpose, i, t)
    _draw_3d_accent(d, active_family, i, t, purpose=purpose)

    # Explanatory 2D motion markers anchored to physical process
    for j in range(16):
        speed = 2 if motion == 'ripple' else 4
        u = (t * speed + j / 16) % 1
        if motion == 'ripple':
            x, y = 236, 790
            r = 6 + u * 96
            d.ellipse((x - r, y - r / 4.2, x + r, y + r / 4.2), outline=TEAL if j % 2 else GOLD, width=2)
            continue
        if motion == 'rise':
            x, y = 220 + 30 * math.sin(j + 5 * u), 746 - 240 * u
        elif motion == 'orbit':
            x, y = 457 + math.cos(j * 2 + t * 2.5) * (106 - 62 * u), 472 + math.sin(j * 2 + t * 2.5) * (106 - 62 * u)
        elif motion == 'fall':
            x, y = 402 + (j * 19) % 110, 518 + 165 * u
        elif motion == 'drift':
            x, y = 468 - 160 * u, 615 + 125 * u
        else:  # pulse
            a = j * (2 * math.pi / 16) + 6.283 * u
            rr = 72 + 54 * math.sin(6.283 * u)
            x, y = 360 + rr * math.cos(a) * 0.9, 620 + rr * math.sin(a) * 0.6
        r = 2 + int(4.5 * u)
        d.ellipse((x - r, y - r, x + r, y + r), fill=GOLD if motion == 'rise' else TEAL)

    # Scene narrative badge + synchronized spoken clause overlay inside ART_BOX
    if isinstance(scene, dict):
        _draw_infographic_hud(d, scene, i, total, t)

    # Kinetic typography emphasis underline beneath the tag band (outside STATIC_CONTROL_BOX)
    tag_sweep = int(220 * max(0.05, min(1.0, t)))
    d.rectangle((48, 1002, 48 + tag_sweep, 1005), fill=GOLD)

    # Global episode progress bar (exact V2.1 geometry; tracks true elapsed time when provided)
    frac = max(0.0, min(1.0, (i + t) / total if progress is None else float(progress)))
    d.rectangle((48, 1154, 672, 1158), fill=LINE)
    d.rectangle((48, 1154, 48 + 624 * frac, 1158), fill=GOLD)
    return im


def ff(*args):
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y', *map(str, args)], check=True)


def _scene_cache_hash(scene_dict, motion, frames, total, series_label, footer_label,
                      start_frame=0, total_frames=0):
    payload = {
        'v': RENDERER_VERSION,
        'scene': scene_dict,
        'motion': motion,
        'frames': frames,
        'total': total,
        'start_frame': start_frame,
        'total_frames': total_frames,
        'series': series_label,
        'footer': footer_label,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()[:16]


def _render_scene_chunk(chunk_path, base, i, n, motion, total, raw_scene, family,
                        prev_art_crop=None, start_frame=0, total_frames=0):
    """Render one scene's frames to a resumable intra-frame H.264 chunk."""
    chunk_path = Path(chunk_path)
    chunk_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_chunk = chunk_path.with_name(f".{chunk_path.stem}.tmp.mkv")
    cmd = [
        'ffmpeg', '-nostdin', '-v', 'error', '-y',
        '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', '720x1280', '-r', str(FPS),
        '-i', 'pipe:0',
        # Real RGB->YCbCr conversion with the BT.709 matrix + limited range
        # (swscale's untagged default is BT.601), then tag the intermediate
        # so signalling matches the actual pixel math.
        '-vf', RGB_TO_BT709_VF, *COLOR_TAG_ARGS,
        '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '14', '-g', '1',
        '-pix_fmt', 'yuv420p', '-f', 'matroska',
        str(tmp_chunk),
    ]
    dissolve_frames = 6 if (prev_art_crop is not None and n > 12) else 0
    ax0, ay0 = ART_ORIGIN
    aw, ah = ART_SIZE
    art_box = (ax0, ay0, ax0 + aw, ay0 + ah)
    last_art = None
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as enc:
        try:
            for k in range(n):
                t = k / max(1, n - 1)
                prog = (
                    (start_frame + k) / max(1, total_frames - 1)
                    if total_frames > 1 else None
                )
                fr = animate(base, i, t, motion, total, scene=raw_scene, family=family, progress=prog)
                if k < dissolve_frames and prev_art_crop is not None:
                    alpha = (k + 1) / (dissolve_frames + 1)
                    cur_art = fr.crop(art_box)
                    blended = Image.blend(prev_art_crop, cur_art, alpha)
                    fr.paste(blended, ART_ORIGIN)
                if k == n - 1:
                    last_art = fr.crop(art_box)
                enc.stdin.write(fr.tobytes())
        finally:
            enc.stdin.close()
        if enc.wait():
            raise RuntimeError(f'Scene {i + 1} chunk encoder failed')
    tmp_chunk.replace(chunk_path)
    return last_art


# ---------------------------------------------------------------------------
# Universal Full-Screen 2D Visual Storytelling Engine (water-3.0-story-2d)
# ---------------------------------------------------------------------------

_FONT_CACHE: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def _story_font(name: str, size: int):
    key = (name, size)
    fn = _FONT_CACHE.get(key)
    if fn is None:
        try:
            fn = ImageFont.truetype(name, size)
        except OSError:
            fn = _font('Sans', size)
        _FONT_CACHE[key] = fn
    return fn


from production.water.motion_primitives import (
    clamp01 as _clamp01,
    ease_in_out_cubic as _ease_in_out,
    ease_out_back as _ease_out_back,
    ease_out_cubic as _ease_out_cubic,
    ease_out_expo as _ease_expo_out,
    ease_power3_in as _ease_power3_in,
    lerp as _lerp,
    resolve_easing as _resolve_easing,
    spring_damped as _ease_spring,
    timeline_segment as _tl_seg,
)


def _eval_path_with_tangent(pts: list[tuple[float, float]], progress: float) -> tuple[float, float, float]:
    """Evaluate position + tangent angle along a polyline (GSAP MotionPath autoRotate)."""
    progress = _clamp01(progress)
    if not pts:
        return (0.0, 0.0, 0.0)
    if len(pts) == 1:
        return (pts[0][0], pts[0][1], 0.0)
    segs = []
    total_len = 0.0
    for k in range(len(pts) - 1):
        dx = pts[k + 1][0] - pts[k][0]
        dy = pts[k + 1][1] - pts[k][1]
        L = math.hypot(dx, dy)
        segs.append((pts[k], pts[k + 1], L, math.atan2(dy, dx)))
        total_len += L
    if total_len <= 1e-4:
        return (pts[0][0], pts[0][1], 0.0)
    target = total_len * progress
    acc = 0.0
    for p0, p1, L, ang in segs:
        if acc + L >= target or L <= 1e-4:
            frac = _clamp01((target - acc) / max(1e-4, L))
            return (_lerp(p0[0], p1[0], frac), _lerp(p0[1], p1[1], frac), ang)
        acc += L
    p0, p1, _, ang = segs[-1]
    return (p1[0], p1[1], ang)


# Stylized recognizable 2D world continent silhouettes normalized to [0..1, 0..1]
_WORLD_CONTINENTS: tuple[tuple[tuple[float, float], ...], ...] = (
    # North America
    ((0.05, 0.24), (0.14, 0.15), (0.28, 0.18), (0.33, 0.28), (0.27, 0.38),
     (0.22, 0.44), (0.24, 0.50), (0.19, 0.50), (0.13, 0.39), (0.07, 0.33)),
    # Greenland
    ((0.32, 0.10), (0.40, 0.08), (0.42, 0.18), (0.35, 0.20)),
    # South America
    ((0.23, 0.53), (0.32, 0.55), (0.37, 0.64), (0.33, 0.77), (0.27, 0.88),
     (0.24, 0.85), (0.24, 0.70), (0.20, 0.60)),
    # Europe
    ((0.44, 0.24), (0.52, 0.17), (0.61, 0.18), (0.62, 0.28), (0.55, 0.35),
     (0.47, 0.36), (0.44, 0.31)),
    # Africa
    ((0.44, 0.39), (0.55, 0.38), (0.63, 0.47), (0.60, 0.62), (0.55, 0.78),
     (0.50, 0.77), (0.47, 0.62), (0.41, 0.51)),
    # Asia
    ((0.60, 0.17), (0.76, 0.14), (0.92, 0.21), (0.93, 0.35), (0.85, 0.48),
     (0.77, 0.54), (0.72, 0.47), (0.68, 0.51), (0.62, 0.42), (0.59, 0.31)),
    # Australia
    ((0.77, 0.66), (0.89, 0.64), (0.94, 0.73), (0.89, 0.81), (0.79, 0.79), (0.76, 0.73)),
)


def _draw_world_map(d: ImageDraw.ImageDraw, pal: dict, box: tuple[int, int, int, int], alpha: int = 225):
    """Draw stylized recognizable 2D world continents inside `box` with clean coastal strokes."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    for gx in range(1, 6):
        xx = x0 + w * gx / 6.0
        d.line((xx, y0, xx, y1), fill=_rgba(pal["grid"], 65), width=1)
    for gy in range(1, 5):
        yy = y0 + h * gy / 5.0
        d.line((x0, yy, x1, yy), fill=_rgba(pal["grid"], 65), width=1)
    for cont in _WORLD_CONTINENTS:
        pts = [(x0 + px * w, y0 + py * h) for px, py in cont]
        d.polygon(pts, fill=_rgba(pal["surface"], alpha), outline=_rgba(pal["primary"], min(255, alpha)))
        d.line(pts + [pts[0]], fill=_rgba(pal["primary"], int(alpha * 0.85)), width=2)


def _draw_human_figure(d: ImageDraw.ImageDraw, cx: float, foot_y: float, scale: float,
                       fill_hex: str, accent_hex: str, arm_lift: float = 0.0, alpha: int = 235):
    """Draw a clean editorial 2D human silhouette when human presence strengthens the scene."""
    s = scale
    hr = 14 * s
    hy = foot_y - 96 * s
    d.ellipse((cx - hr, hy - hr, cx + hr, hy + hr), fill=_rgba(fill_hex, alpha))
    torso = [
        (cx - 17 * s, foot_y - 78 * s),
        (cx + 17 * s, foot_y - 78 * s),
        (cx + 14 * s, foot_y - 38 * s),
        (cx - 14 * s, foot_y - 38 * s),
    ]
    d.polygon(torso, fill=_rgba(accent_hex, alpha))
    d.line((cx - 7 * s, foot_y - 40 * s, cx - 10 * s, foot_y), fill=_rgba(fill_hex, alpha), width=max(3, int(9 * s)))
    d.line((cx + 7 * s, foot_y - 40 * s, cx + 10 * s, foot_y), fill=_rgba(fill_hex, alpha), width=max(3, int(9 * s)))
    d.line((cx - 15 * s, foot_y - 74 * s, cx - 26 * s, foot_y - 48 * s), fill=_rgba(fill_hex, alpha), width=max(2, int(7 * s)))
    d.line((cx + 15 * s, foot_y - 74 * s, cx + 28 * s, foot_y - (52 + 26 * arm_lift) * s),
           fill=_rgba(fill_hex, alpha), width=max(2, int(7 * s)))


def _draw_wind_turbine(d: ImageDraw.ImageDraw, bx: float, by: float, h: float,
                       angle_rad: float, pal: dict, alpha: int = 240):
    """Draw a sleek illustrated 3-blade wind turbine with smoothly rotating blades."""
    hub_y = by - h
    d.polygon([
        (bx - h * 0.045, by), (bx + h * 0.045, by),
        (bx + h * 0.018, hub_y), (bx - h * 0.018, hub_y),
    ], fill=_rgba(pal["ink"], int(alpha * 0.92)), outline=_rgba(pal["primary"], int(alpha * 0.7)))
    d.rounded_rectangle((bx - h * 0.04, hub_y - h * 0.03, bx + h * 0.055, hub_y + h * 0.03),
                        radius=4, fill=_rgba(pal["surface"], alpha), outline=_rgba(pal["ink"], alpha), width=2)
    blade_len = h * 0.52
    for b_i in range(3):
        a = angle_rad + b_i * (2.0 * math.pi / 3.0)
        ca, sa = math.cos(a), math.sin(a)
        px, py = -sa, ca
        tip_x, tip_y = bx + ca * blade_len, hub_y + sa * blade_len
        mid_x, mid_y = bx + ca * blade_len * 0.32, hub_y + sa * blade_len * 0.32
        w_b = max(3.5, h * 0.042)
        d.polygon([
            (bx + px * 2, hub_y + py * 2),
            (mid_x + px * w_b, mid_y + py * w_b),
            (tip_x, tip_y),
            (mid_x - px * (w_b * 0.45), mid_y - py * (w_b * 0.45)),
            (bx - px * 2, hub_y - py * 2),
        ], fill=_rgba(pal["ink"], alpha), outline=_rgba(pal["primary"], int(alpha * 0.8)))
    hr = max(4.0, h * 0.035)
    d.ellipse((bx - hr, hub_y - hr, bx + hr, hub_y + hr), fill=_rgba(pal["primary"], alpha), outline=_rgba(pal["ink"], alpha))


def _draw_pumpjack(d: ImageDraw.ImageDraw, bx: float, by: float, scale: float,
                   phase: float, pal: dict, alpha: int = 235):
    """Draw a recognizable animated oil pumpjack rocking smoothly over an oil wellhead."""
    s = scale
    d.rectangle((bx - 64 * s, by - 8 * s, bx + 64 * s, by + 4 * s), fill=_rgba(pal["muted"], alpha))
    piv_x, piv_y = bx, by - 78 * s
    d.line((bx - 28 * s, by - 8 * s, piv_x, piv_y), fill=_rgba(pal["ink"], alpha), width=max(3, int(6 * s)))
    d.line((bx + 28 * s, by - 8 * s, piv_x, piv_y), fill=_rgba(pal["ink"], alpha), width=max(3, int(6 * s)))
    tilt = 0.28 * math.sin(phase)
    beam_l, beam_r = 56 * s, 52 * s
    lx, ly = piv_x - beam_l * math.cos(tilt), piv_y - beam_l * math.sin(tilt)
    rx, ry = piv_x + beam_r * math.cos(tilt), piv_y + beam_r * math.sin(tilt)
    d.line((lx, ly, rx, ry), fill=_rgba(pal["secondary"], alpha), width=max(4, int(9 * s)))
    d.polygon([
        (lx - 10 * s, ly - 18 * s),
        (lx + 10 * s, ly - 8 * s),
        (lx + 8 * s, ly + 22 * s),
        (lx - 12 * s, ly + 14 * s),
    ], fill=_rgba(pal["accent"], alpha), outline=_rgba(pal["ink"], alpha))
    d.line((lx - 8 * s, ly + 10 * s, lx - 8 * s, by), fill=_rgba(pal["ink"], alpha), width=max(2, int(4 * s)))
    crank_x, crank_y = bx + 44 * s, by - 28 * s
    cr = 18 * s
    d.ellipse((crank_x - cr, crank_y - cr, crank_x + cr, crank_y + cr),
              fill=_rgba(pal["surface"], alpha), outline=_rgba(pal["secondary"], alpha), width=3)
    wx = crank_x + cr * 0.8 * math.cos(phase)
    wy = crank_y + cr * 0.8 * math.sin(phase)
    d.line((rx, ry, wx, wy), fill=_rgba(pal["muted"], alpha), width=max(2, int(4 * s)))


def _seg(t: float, a: float, b: float) -> float:
    if b <= a:
        return 1.0 if t >= b else 0.0
    return _clamp01((t - a) / (b - a))


def _lerp_rgb(c1, c2, u: float) -> tuple[int, int, int]:
    u = _clamp01(u)
    return (
        int(c1[0] + (c2[0] - c1[0]) * u),
        int(c1[1] + (c2[1] - c1[1]) * u),
        int(c1[2] + (c2[2] - c1[2]) * u),
    )


def _rgba(hex_or_rgb, alpha: int = 255) -> tuple[int, int, int, int]:
    rgb = _hex_rgb(hex_or_rgb) if isinstance(hex_or_rgb, str) else tuple(hex_or_rgb[:3])
    return (int(rgb[0]), int(rgb[1]), int(rgb[2]), max(0, min(255, int(alpha))))


def _default_palette() -> dict[str, str]:
    return {
        "name": "terramind_motion_navy",
        "bg_top": "#070E20",
        "bg_bot": "#101E3A",
        "surface": "#16294D",
        "grid": "#213B6B",
        "primary": "#22D3EE",
        "secondary": "#F5B942",
        "accent": "#9D7BFF",
        "purple": "#9D7BFF",
        "gold": "#F5B942",
        "muted": "#8FA8CC",
        "ink": "#F8FAFC",
    }


def _build_story_backdrop(palette: dict, composition: str, variant: str, seed: int) -> Image.Image:
    """Pre-render a rich 900x1600 dark-navy world-space textured backdrop once per scene."""
    W, H = 900, 1600
    c_top = _hex_rgb(palette.get("bg_top", "#070E20"))
    c_bot = _hex_rgb(palette.get("bg_bot", "#101E3A"))
    c_grid = _hex_rgb(palette.get("grid", "#213B6B"))
    c_prim = _hex_rgb(palette.get("primary", "#22D3EE"))
    c_sec = _hex_rgb(palette.get("gold") or palette.get("secondary", "#F5B942"))
    c_purp = _hex_rgb(palette.get("purple") or palette.get("accent", "#9D7BFF"))

    im = Image.new("RGB", (W, H), c_top)
    d = ImageDraw.Draw(im)
    # Smooth vertical atmospheric gradient
    for y in range(0, H, 4):
        col = _lerp_rgb(c_top, c_bot, y / H)
        d.rectangle((0, y, W, y + 4), fill=col)

    # Subtle tri-tone ambient radial light bloom (Cyan + Purple + subtle Gold depth)
    bloom = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bloom)
    bx = int(W * (0.28 + 0.44 * _hash01(seed, 1)))
    by = int(H * (0.24 + 0.24 * _hash01(seed, 2)))
    bd.ellipse((bx - 330, by - 330, bx + 330, by + 330), fill=(*c_prim, 34))
    bx2 = int(W * (0.72 - 0.44 * _hash01(seed, 3)))
    by2 = int(H * (0.52 + 0.22 * _hash01(seed, 4)))
    bd.ellipse((bx2 - 290, by2 - 290, bx2 + 290, by2 + 290), fill=(*c_purp, 30))
    bx3 = int(W * (0.50 + 0.25 * (_hash01(seed, 5) - 0.5)))
    by3 = int(H * (0.38 + 0.20 * _hash01(seed, 6)))
    bd.ellipse((bx3 - 210, by3 - 210, bx3 + 210, by3 + 210), fill=(*c_sec, 16))
    bloom = bloom.filter(ImageFilter.GaussianBlur(radius=75))
    im = Image.alpha_composite(im.convert("RGBA"), bloom).convert("RGB")
    d = ImageDraw.Draw(im)

    # Subject-matched environmental background texture (never one flat color)
    if composition in ("chip_circuit_zoom", "crystal_lattice_doping", "mosfet_cross_section", "battery_electrochem"):
        # Clean technical blueprint grid + subtle circuit margin ticks
        for gx in range(0, W, 60):
            d.line((gx, 0, gx, H), fill=_lerp_rgb(c_top, c_grid, 0.35), width=1)
        for gy in range(0, H, 60):
            d.line((0, gy, W, gy), fill=_lerp_rgb(c_top, c_grid, 0.35), width=1)
    elif composition in ("geographic_route_map", "global_resource_map", "tectonic_subduction_slab", "seismic_earthquake_fault", "layered_road_engineering"):
        # Organic topographic contour curves (Reference A & B aesthetic!)
        for k in range(18):
            y0 = 80 + k * 84
            pts = [
                (x, y0 + 26 * math.sin(x / 115.0 + k * 0.55 + seed) + 12 * math.cos(x / 52.0 - k))
                for x in range(0, W + 20, 20)
            ]
            d.line(pts, fill=_lerp_rgb(c_bot, c_grid, 0.45 if k % 3 == 0 else 0.25), width=1)
    else:
        # Atmospheric depth arcs & fine star/dust texture
        for k in range(12):
            y0 = 120 + k * 120
            pts = [(x, y0 + 20 * math.sin(x / 140.0 + k * 0.8 + seed)) for x in range(0, W + 24, 24)]
            d.line(pts, fill=_lerp_rgb(c_bot, c_grid, 0.30), width=1)
        for j in range(55):
            sx = int(_hash01(seed, j, 7) * W)
            sy = int(_hash01(seed, j, 8) * H)
            sr = 1 + int(_hash01(seed, j, 9) * 2.2)
            d.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=_lerp_rgb(c_grid, c_prim, 0.45))

    return im


def _camera_view(backdrop: Image.Image, cam_plan: dict, t: float, *, depth_ratio: float = 1.0) -> Image.Image:
    """Apply smooth eased 2D camera zoom + pan on the 900x1600 world canvas -> 720x1280."""
    from production.water import camera_engine
    return camera_engine.render_camera_backdrop(backdrop, cam_plan, t, depth_ratio=depth_ratio)


def _draw_arrow(d: ImageDraw.ImageDraw, x0: float, y0: float, x1: float, y1: float,
                color, width: int = 4, head: float = 14.0):
    d.line((x0, y0, x1, y1), fill=color, width=width)
    ang = math.atan2(y1 - y0, x1 - x0)
    a1 = ang + math.pi * 0.80
    a2 = ang - math.pi * 0.80
    d.polygon([
        (x1, y1),
        (x1 + head * math.cos(a1), y1 + head * math.sin(a1)),
        (x1 + head * math.cos(a2), y1 + head * math.sin(a2)),
    ], fill=color)


def _draw_polyline_progress(d: ImageDraw.ImageDraw, pts: list[tuple[float, float]],
                            progress: float, color, width: int = 4, arrow: bool = False):
    progress = _clamp01(progress)
    if len(pts) < 2 or progress <= 0.001:
        return None
    segs = []
    total_len = 0.0
    for k in range(len(pts) - 1):
        dx = pts[k + 1][0] - pts[k][0]
        dy = pts[k + 1][1] - pts[k][1]
        L = math.hypot(dx, dy)
        segs.append((pts[k], pts[k + 1], L))
        total_len += L
    if total_len <= 1e-4:
        return pts[0]
    target = total_len * progress
    drawn = [pts[0]]
    acc = 0.0
    last_dir = (1.0, 0.0)
    for p0, p1, L in segs:
        if acc + L <= target:
            drawn.append(p1)
            last_dir = (p1[0] - p0[0], p1[1] - p0[1])
            acc += L
        else:
            frac = (target - acc) / max(1e-4, L)
            tip = (p0[0] + (p1[0] - p0[0]) * frac, p0[1] + (p1[1] - p0[1]) * frac)
            drawn.append(tip)
            last_dir = (p1[0] - p0[0], p1[1] - p0[1])
            break
    if len(drawn) >= 2:
        d.line(drawn, fill=color, width=width, joint="curve")
    tip = drawn[-1]
    if arrow and (abs(last_dir[0]) + abs(last_dir[1])) > 1e-3:
        ang = math.atan2(last_dir[1], last_dir[0])
        head = max(10.0, width * 2.8)
        d.polygon([
            tip,
            (tip[0] + head * math.cos(ang + 2.55), tip[1] + head * math.sin(ang + 2.55)),
            (tip[0] + head * math.cos(ang - 2.55), tip[1] + head * math.sin(ang - 2.55)),
        ], fill=color)
    return tip


def _draw_glow_dot(d: ImageDraw.ImageDraw, x: float, y: float, r: float, color_hex: str, core_hex: str = "#ffffff"):
    c = _hex_rgb(color_hex)
    d.ellipse((x - r * 2.1, y - r * 2.1, x + r * 2.1, y + r * 2.1), fill=(*c, 48))
    d.ellipse((x - r * 1.4, y - r * 1.4, x + r * 1.4, y + r * 1.4), fill=(*c, 110))
    d.ellipse((x - r, y - r, x + r, y + r), fill=(*c, 240))
    cr = max(2.0, r * 0.42)
    d.ellipse((x - cr, y - cr, x + cr, y + cr), fill=_rgba(core_hex, 235))


def _draw_diagram_tag(d: ImageDraw.ImageDraw, cx: float, cy: float, text: str,
                      palette: dict, alpha: int = 230, accent: bool = False):
    """Minimal inline scientific element label (e.g. 'GATE', 'Si', 'CORTISOL') — never a production heading."""
    if alpha <= 8 or not text:
        return
    f = _story_font("DejaVuSans-Bold.ttf", 17)
    tw = d.textlength(text, font=f)
    pad_x, pad_y = 12, 6
    box = (cx - tw / 2 - pad_x, cy - 11 - pad_y, cx + tw / 2 + pad_x, cy + 11 + pad_y)
    bg = palette["secondary"] if accent else palette["surface"]
    fg = palette["bg_top"] if accent else palette["ink"]
    ol = palette["secondary"] if accent else palette["primary"]
    d.rounded_rectangle(box, radius=6, fill=_rgba(bg, int(alpha * 0.88)),
                        outline=_rgba(ol, alpha), width=2)
    d.text((cx - tw / 2, cy - 10), text, font=f, fill=_rgba(fg, alpha))


# ---------------------------------------------------------------------------
# 16 Universal Full-Screen 2D Animated Visual Compositions
# ---------------------------------------------------------------------------

def _comp_chip_circuit(d, pal, t, variant, idx):
    """Semiconductor microchip: glowing traces illuminating, signal packets, IC zoom/pullback."""
    cx, cy = 360, 560
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    if variant == "ic_pullback":
        scale = _lerp(1.42, 0.72, _ease_in_out(t))
        grid_n = 5
    else:
        scale = _lerp(0.84, 1.18, _ease_in_out(t))
        grid_n = 3

    # Progressive outer Manhattan PCB traces radiating from die
    traces = []
    for side in range(4):
        for k in range(-3, 4):
            off = k * 34 * scale
            r0 = 138 * scale
            r1 = 230 * scale
            r2 = 340 * scale
            if side == 0:
                pts = [(cx + off, cy - r0), (cx + off, cy - r1), (cx + off * 1.45, cy - r2)]
            elif side == 1:
                pts = [(cx + off, cy + r0), (cx + off, cy + r1), (cx + off * 1.45, cy + r2)]
            elif side == 2:
                pts = [(cx - r0, cy + off), (cx - r1, cy + off), (cx - r2, cy + off * 1.45)]
            else:
                pts = [(cx + r0, cy + off), (cx + r1, cy + off), (cx + r2, cy + off * 1.45)]
            traces.append(pts)

    trace_prog = _ease_out_cubic(_seg(t, 0.0, 0.55))
    for ti, pts in enumerate(traces):
        col = _rgba(prim if ti % 3 else sec, 175)
        _draw_polyline_progress(d, pts, trace_prog, col, width=3)
        if trace_prog > 0.45:
            # Animated electron/data pulse racing along each trace
            u = (t * 1.65 + ti * 0.17) % 1.0
            tip = _draw_polyline_progress(d, pts, u, _rgba(prim, 0), width=1)
            if tip:
                _draw_glow_dot(d, tip[0], tip[1], 4.5, sec if ti % 2 else prim)

    # Central semiconductor package & glowing silicon die
    die = 138 * scale
    d.rounded_rectangle((cx - die, cy - die, cx + die, cy + die), radius=18,
                        fill=_rgba(surf, 235), outline=_rgba(prim, 240), width=3)
    inner = 104 * scale
    d.rounded_rectangle((cx - inner, cy - inner, cx + inner, cy + inner), radius=10,
                        fill=_rgba(pal["bg_top"], 230), outline=_rgba(sec, 220), width=2)

    # Progressive internal transistor array illuminating inside the die
    cell_step = (inner * 1.72) / grid_n
    start_x = cx - (cell_step * (grid_n - 1)) / 2
    start_y = cy - (cell_step * (grid_n - 1)) / 2
    reveal_n = int(_ease_in_out(_seg(t, 0.12, 0.82)) * (grid_n * grid_n))
    for r in range(grid_n):
        for c in range(grid_n):
            k_idx = r * grid_n + c
            bx = start_x + c * cell_step
            by = start_y + r * cell_step
            bs = cell_step * 0.34
            active = k_idx <= reveal_n
            pulse = 0.5 + 0.5 * math.sin(t * 9.0 + k_idx * 0.9)
            fill_c = _rgba(prim if (k_idx % 2 == 0) else sec, int(90 + 130 * pulse)) if active else _rgba(surf, 110)
            d.rounded_rectangle((bx - bs, by - bs, bx + bs, by + bs), radius=5,
                                fill=fill_c, outline=_rgba(ink, 190 if active else 70), width=2)
            if c < grid_n - 1 and active:
                d.line((bx + bs, by, bx + cell_step - bs, by), fill=_rgba(sec, 190), width=2)
            if r < grid_n - 1 and active:
                d.line((bx, by + bs, bx, by + cell_step - bs), fill=_rgba(prim, 190), width=2)

    if t > 0.35 and variant == "ic_pullback":
        _draw_diagram_tag(d, cx, cy + die + 48, "INTEGRATED CIRCUIT", pal, alpha=int(230 * _seg(t, 0.35, 0.55)))


def _comp_crystal_lattice(d, pal, t, variant, idx):
    """Silicon crystal lattice with covalent bonds, dopant insertion, free electrons & holes."""
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    cols, rows = 4, 4
    spacing = 128
    pan_x = _lerp(-24, 24, _ease_in_out(t))
    ox = 360 - (cols - 1) * spacing / 2 + pan_x
    oy = 560 - (rows - 1) * spacing / 2

    bond_prog = _ease_out_cubic(_seg(t, 0.0, 0.32))
    # Covalent bonds connecting neighboring silicon atoms
    for r in range(rows):
        for c in range(cols):
            x, y = ox + c * spacing, oy + r * spacing
            if c < cols - 1:
                x2 = x + spacing * bond_prog
                d.line((x, y - 5, x2, y - 5), fill=_rgba(prim, 155), width=3)
                d.line((x, y + 5, x2, y + 5), fill=_rgba(prim, 155), width=3)
            if r < rows - 1:
                y2 = y + spacing * bond_prog
                d.line((x - 5, y, x - 5, y2), fill=_rgba(prim, 155), width=3)
                d.line((x + 5, y, x + 5, y2), fill=_rgba(prim, 155), width=3)

    # Silicon atoms + shared valence electrons + donor (P) & acceptor (B) dopants
    f_atom = _story_font("DejaVuSans-Bold.ttf", 22)
    donor_rc = (1, 2)
    acceptor_rc = (2, 1)
    dopant_enter = _tl_seg(t, 0.22, 0.28, _ease_spring) if variant == "doping_carriers" else 0.0
    acceptor_enter = _tl_seg(t, 0.34, 0.28, _ease_spring) if variant == "doping_carriers" else 0.0
    for r in range(rows):
        for c in range(cols):
            x, y = ox + c * spacing, oy + r * spacing
            is_donor = (variant == "doping_carriers" and (r, c) == donor_rc and dopant_enter > 0.05)
            is_acceptor = (variant == "doping_carriers" and (r, c) == acceptor_rc and acceptor_enter > 0.05)
            atom_r = 28 * _tl_seg(t, 0.02 * (r + c), 0.22, _ease_expo_out)
            if atom_r < 3:
                continue
            if is_donor:
                dx = _lerp(x + 220, x, _clamp01(dopant_enter))
                dy = _lerp(y - 120, y, _clamp01(dopant_enter))
                d.ellipse((dx - 34, dy - 34, dx + 34, dy + 34),
                          fill=_rgba(sec, 240), outline=_rgba(ink, 245), width=3)
                d.text((dx - 8, dy - 13), "P", font=f_atom, fill=_rgba(pal["bg_top"], 255))
            elif is_acceptor:
                dx = _lerp(x - 220, x, _clamp01(acceptor_enter))
                dy = _lerp(y + 110, y, _clamp01(acceptor_enter))
                d.ellipse((dx - 34, dy - 34, dx + 34, dy + 34),
                          fill=_rgba(acc, 235), outline=_rgba(ink, 245), width=3)
                d.text((dx - 8, dy - 13), "B", font=f_atom, fill=_rgba(pal["bg_top"], 255))
            else:
                d.ellipse((x - atom_r, y - atom_r, x + atom_r, y + atom_r),
                          fill=_rgba(surf, 240), outline=_rgba(prim, 235), width=3)
                d.text((x - 11, y - 13), "Si", font=f_atom, fill=_rgba(ink, 240))
            if bond_prog > 0.7 and c < cols - 1:
                ex = x + spacing * (0.35 + 0.30 * (0.5 + 0.5 * math.sin(t * 7.0 + r + c)))
                d.ellipse((ex - 5, y - 10, ex + 5, y), fill=_rgba(sec, 220))

    if variant == "doping_carriers" and t > 0.45:
        u = _ease_in_out(_seg(t, 0.45, 0.96))
        fx = ox + 2 * spacing + _lerp(0, 175, u)
        fy = oy + 1 * spacing + 22 * math.sin(u * math.pi * 3)
        _draw_glow_dot(d, fx, fy, 10, sec)
        _draw_diagram_tag(d, fx, fy - 34, "N-TYPE FREE e-", pal, alpha=230, accent=True)
        hx = ox + 1 * spacing - _lerp(0, 115, u)
        hy = oy + 2 * spacing - 16 * math.sin(u * math.pi * 2)
        d.ellipse((hx - 14, hy - 14, hx + 14, hy + 14), outline=_rgba(acc, 245), width=4)
        _draw_diagram_tag(d, hx, hy + 36, "P-TYPE HOLE (+)", pal, alpha=225)
        _draw_arrow(d, 150, 270, 570, 270, _rgba(prim, 215), width=4, head=14)
        _draw_diagram_tag(d, 360, 236, "ELECTRIC FIELD", pal, alpha=215)
    else:
        _draw_diagram_tag(d, 360, 275, "SILICON CRYSTAL LATTICE", pal, alpha=int(220 * _seg(t, 0.20, 0.45)))


def _comp_mosfet(d, pal, t, variant, idx):
    """Educational 2D n-channel MOSFET cross-section: layer construction + gate voltage channel switch."""
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    x0, x1 = 76, 644
    sub_top, sub_bot = 520, 860

    if variant == "construct_layers":
        p_sub = _ease_out_cubic(_seg(t, 0.0, 0.25))
        p_wells = _ease_out_cubic(_seg(t, 0.22, 0.48))
        p_ox = _ease_out_cubic(_seg(t, 0.46, 0.68))
        p_gate = _ease_out_cubic(_seg(t, 0.66, 0.88))
        gate_on = 0.25 * _seg(t, 0.82, 1.0)
    else:
        p_sub = p_wells = p_ox = p_gate = 1.0
        # Gate turns ON smoothly, drives strong current, then switches OFF cleanly at end!
        if t < 0.72:
            gate_on = _ease_in_out(_seg(t, 0.08, 0.34))
        else:
            gate_on = 1.0 - _ease_in_out(_seg(t, 0.72, 0.94))

    # 1. p-type Silicon Substrate rising into place
    sy = min(sub_bot - 16, _lerp(sub_bot, sub_top, p_sub))
    d.rounded_rectangle((x0, sy, x1, sub_bot), radius=14,
                        fill=_rgba(surf, 235), outline=_rgba(prim, 210), width=3)
    if p_sub > 0.7:
        _draw_diagram_tag(d, 360, 775, "P-TYPE SILICON SUBSTRATE", pal, alpha=int(220 * p_sub))

    # 2. n+ Source (left) & n+ Drain (right) wells
    if p_wells > 0.08:
        wh = max(12, int(128 * p_wells))
        d.rounded_rectangle((x0 + 26, sub_top, x0 + 186, sub_top + wh), radius=10,
                            fill=_rgba(prim, 180), outline=_rgba(ink, 235), width=3)
        d.rounded_rectangle((x1 - 186, sub_top, x1 - 26, sub_top + wh), radius=10,
                            fill=_rgba(prim, 180), outline=_rgba(ink, 235), width=3)
        if p_wells > 0.75:
            _draw_diagram_tag(d, x0 + 106, sub_top + 64, "SOURCE (N+)", pal, alpha=230)
            _draw_diagram_tag(d, x1 - 106, sub_top + 64, "DRAIN (N+)", pal, alpha=230)

    # 3. Insulating Oxide layer (SiO2)
    if p_ox > 0.05:
        ow = int(172 * p_ox)
        d.rectangle((360 - ow, sub_top - 42, 360 + ow, sub_top),
                    fill=_rgba(pal["muted"], 210), outline=_rgba(ink, 210), width=2)
        if p_ox > 0.7:
            _draw_diagram_tag(d, 360, sub_top - 21, "OXIDE INSULATOR", pal, alpha=210)

    # 4. Metallic Gate Electrode descending from top
    if p_gate > 0.05:
        gy = _lerp(310, sub_top - 102, p_gate)
        gate_col = _lerp_rgb(_hex_rgb(surf), _hex_rgb(sec), gate_on)
        d.rounded_rectangle((220, gy, 500, gy + 58), radius=8,
                            fill=(*gate_col, 240), outline=_rgba(sec if gate_on > 0.3 else ink, 245), width=3)
        # Gate voltage stem
        d.line((360, gy - 90, 360, gy), fill=_rgba(sec if gate_on > 0.3 else pal["muted"], 235), width=5)
        _draw_diagram_tag(d, 360, gy + 29, "GATE", pal, alpha=240, accent=gate_on > 0.4)

    # 5. Conductive inversion channel + carrier stream Source -> Drain!
    if gate_on > 0.05:
        ch_h = int(46 * gate_on)
        d.rectangle((x0 + 186, sub_top + 2, x1 - 186, sub_top + 2 + ch_h),
                    fill=_rgba(sec, int(190 * gate_on)), outline=_rgba(ink, int(220 * gate_on)), width=2)
        # Downward electric field arrows from Gate into channel
        for fx in (280, 360, 440):
            _draw_arrow(d, fx, sub_top - 40, fx, sub_top + 14 + ch_h * 0.4,
                        _rgba(sec, int(230 * gate_on)), width=3, head=10)
        # Animated electrons streaming Source -> Drain!
        for k in range(9):
            u = (t * 2.2 + k / 9.0) % 1.0
            ex = _lerp(x0 + 130, x1 - 130, u)
            ey = sub_top + 22 + 8 * math.sin(u * math.pi * 4 + k)
            _draw_glow_dot(d, ex, ey, 6.0 * gate_on + 2.0, sec)
        # Current flow direction arrow
        _draw_arrow(d, x0 + 170, sub_top + 96, x1 - 170, sub_top + 96,
                    _rgba(sec, int(240 * gate_on)), width=5, head=15)

    # Clean Gate Voltage state readout at top
    if variant == "gate_channel_switch":
        state_lbl = "GATE: ON  —  CHANNEL OPEN" if gate_on > 0.45 else "GATE: OFF  —  CURRENT BLOCKED"
        _draw_diagram_tag(d, 360, 290, state_lbl, pal, alpha=235, accent=gate_on > 0.45)


def _comp_battery_electrochem(d, pal, t, variant, idx):
    """Electrochemical battery cross-section: Li+ ion shuttle, thermal stress, SEI buildup, capacity gauge."""
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    bx0, by0, bx1, by1 = 88, 340, 632, 770
    # Outer battery housing + positive terminal
    d.rounded_rectangle((300, by0 - 30, 420, by0 + 4), radius=8,
                        fill=_rgba(sec, 230), outline=_rgba(ink, 230), width=3)
    d.rounded_rectangle((bx0, by0, bx1, by1), radius=20,
                        fill=_rgba(surf, 230), outline=_rgba(ink, 235), width=4)

    # Anode (left) & Cathode (right) electrodes
    d.rounded_rectangle((bx0 + 18, by0 + 24, bx0 + 146, by1 - 24), radius=10,
                        fill=_rgba(pal["bg_top"], 235), outline=_rgba(prim, 230), width=3)
    d.rounded_rectangle((bx1 - 146, by0 + 24, bx1 - 18, by1 - 24), radius=10,
                        fill=_rgba(pal["bg_top"], 235), outline=_rgba(sec, 230), width=3)
    # Porous separator membrane down the center
    for sy in range(by0 + 28, by1 - 28, 22):
        d.line((360, sy, 360, sy + 12), fill=_rgba(ink, 175), width=3)

    _draw_diagram_tag(d, bx0 + 82, by0 + 62, "ANODE", pal, alpha=220)
    _draw_diagram_tag(d, bx1 - 82, by0 + 62, "CATHODE", pal, alpha=220)

    # Thermal stress shimmer if variant == thermal_stress
    if variant == "thermal_stress":
        heat_u = _ease_in_out(_seg(t, 0.1, 0.9))
        for k in range(5):
            hy = by1 - 40 - k * 75
            pts = [(x, hy + 12 * math.sin(x / 40.0 + t * 8 + k)) for x in range(bx0 + 150, bx1 - 150, 12)]
            d.line(pts, fill=_rgba(acc, int(90 + 130 * heat_u)), width=3)

    # Progressive SEI / crystal dendrite buildup on anode wall when degrading
    if variant in ("thermal_stress", "capacity_fade"):
        grow = _ease_in_out(_seg(t, 0.15, 0.88))
        for k in range(7):
            yy = by0 + 95 + k * 46
            spike = int((22 + 34 * _hash01(idx, k)) * grow)
            d.polygon([
                (bx0 + 146, yy - 12),
                (bx0 + 146 + spike, yy),
                (bx0 + 146, yy + 12),
            ], fill=_rgba(acc, 225), outline=_rgba(sec, 220))

    # Animated Li+ ions shuttling between electrodes
    ion_count = 10 if variant != "capacity_fade" else 7
    for k in range(ion_count):
        u = (t * 1.15 + k / ion_count) % 1.0
        trapped = (variant == "capacity_fade" and k < 3)
        ix = bx0 + 156 + 10 * math.sin(t * 6 + k) if trapped else _lerp(bx0 + 165, bx1 - 165, _ease_in_out(u))
        iy = by0 + 105 + (k % 5) * 62 + 12 * math.sin(u * math.pi * 2 + k)
        _draw_glow_dot(d, ix, iy, 7.5, acc if trapped else prim)

    # Live animated Capacity Indicator bar below the cutaway
    cap_y0, cap_y1 = 830, 876
    cap_x0, cap_x1 = 120, 600
    if variant == "capacity_fade":
        cap = _lerp(0.96, 0.58, _ease_in_out(t))
    elif variant == "thermal_stress":
        cap = _lerp(0.88, 0.68, _ease_in_out(t))
    elif variant == "solid_state_compare":
        cap = _lerp(0.65, 0.95, _ease_in_out(t))
    else:
        cap = 0.92 - 0.08 * math.sin(t * math.pi)
    d.rounded_rectangle((cap_x0, cap_y0, cap_x1, cap_y1), radius=12,
                        fill=_rgba(pal["bg_top"], 230), outline=_rgba(ink, 210), width=3)
    fill_col = prim if cap > 0.78 else (sec if cap > 0.65 else acc)
    fw = int((cap_x1 - cap_x0 - 12) * cap)
    d.rounded_rectangle((cap_x0 + 6, cap_y0 + 6, cap_x0 + 6 + fw, cap_y1 - 6), radius=8,
                        fill=_rgba(fill_col, 235))
    _draw_diagram_tag(d, 360, cap_y1 + 36, f"CAPACITY  {int(cap * 100)}%", pal, alpha=235, accent=cap < 0.70)


def _comp_brain_sleep(d, pal, t, variant, idx):
    """Layered 2D cerebral & sleep-regulation visualization (distinct per beat & variant)."""
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    cx, cy = 360, 520

    if variant == "sunrise_resilience":
        # Pull-back to calm glowing dawn horizon with rising neural constellation
        hor_y = 690
        glow_u = _ease_out_cubic(t)
        for r_idx in range(4):
            rr = int((110 + r_idx * 70) * (0.75 + 0.35 * glow_u))
            d.arc((cx - rr, hor_y - rr, cx + rr, hor_y + rr), 180, 360,
                  fill=_rgba(sec if r_idx < 2 else prim, 190 - r_idx * 35), width=4)
        d.line((40, hor_y, 680, hor_y), fill=_rgba(sec, 220), width=3)
        # Rising synchronized calm waves below horizon
        for w_i in range(4):
            wy = hor_y + 38 + w_i * 44
            pts = [(x, wy + 14 * math.sin(x / 75.0 - t * 4.5 + w_i)) for x in range(50, 670, 12)]
            d.line(pts, fill=_rgba(prim if w_i % 2 == 0 else sec, 195), width=3)
        # Interconnected peaceful constellation nodes ascending above horizon
        nodes = [
            (210, 450), (310, 370), (430, 390), (520, 470),
            (270, 540), (370, 490), (465, 555), (360, 305),
        ]
        for a_i in range(len(nodes)):
            for b_i in range(a_i + 1, len(nodes)):
                if math.hypot(nodes[a_i][0] - nodes[b_i][0], nodes[a_i][1] - nodes[b_i][1]) < 165:
                    _draw_polyline_progress(d, [nodes[a_i], nodes[b_i]], _seg(t, 0.1, 0.7), _rgba(prim, 145), width=2)
        for ni, (nx, ny) in enumerate(nodes):
            ny_anim = ny - 18 * _ease_out_cubic(t) + 6 * math.sin(t * 5 + ni)
            _draw_glow_dot(d, nx, ny_anim, 8.5, sec if ni % 2 == 0 else prim)
        return

    # Rich anatomical 2D brain silhouette (two hemispheres / layered cortical silhouette)
    scale = _lerp(0.94, 1.08, _ease_in_out(t))
    lobe_specs = [
        (-85, -55, 130, 115),  # frontal lobe
        (78, -60, 126, 112),   # parietal lobe
        (-102, 48, 108, 92),   # temporal front
        (95, 42, 112, 96),     # occipital lobe
        (0, -82, 118, 96),     # superior cortex
        (0, 30, 122, 95),      # central core
    ]
    for ox, oy, rx, ry in lobe_specs:
        x0, y0 = cx + (ox - rx) * scale, cy + (oy - ry) * scale
        x1, y1 = cx + (ox + rx) * scale, cy + (oy + ry) * scale
        d.ellipse((x0, y0, x1, y1), fill=_rgba(surf, 210), outline=_rgba(prim, 195), width=3)

    # Cortical sulci curves (smooth organic folds, NOT a bare circle)
    fold_prog = _ease_out_cubic(_seg(t, 0.0, 0.35))
    folds = [
        [(cx - 140, cy - 40), (cx - 75, cy - 85), (cx - 10, cy - 48)],
        [(cx + 15, cy - 68), (cx + 85, cy - 92), (cx + 148, cy - 35)],
        [(cx - 125, cy + 38), (cx - 50, cy + 5), (cx + 25, cy + 36)],
        [(cx + 30, cy + 12), (cx + 98, cy + 48), (cx + 155, cy + 16)],
    ]
    for pts in folds:
        _draw_polyline_progress(d, pts, fold_prog, _rgba(prim, 175), width=3)

    # Limbic / emotional core (amygdala + hippocampus)
    amyg = (cx - 48, cy + 42)
    hippo = (cx + 52, cy + 28)
    pfc = (cx - 105, cy - 58)
    if variant == "emotion_balance":
        # Intense amber/red emotional spikes visibly calming into smooth teal regulation!
        calm = _ease_in_out(_seg(t, 0.25, 0.85))
        core_col = _lerp_rgb(_hex_rgb(acc), _hex_rgb(prim), calm)
        d.ellipse((amyg[0] - 32, amyg[1] - 32, amyg[0] + 32, amyg[1] + 32),
                  fill=(*core_col, 215), outline=_rgba(ink, 230), width=3)
        # Bidirectional regulation pathways between Prefrontal Cortex and Amygdala
        _draw_arrow(d, pfc[0] + 18, pfc[1] + 22, amyg[0] - 10, amyg[1] - 24, _rgba(prim, 230), width=4, head=13)
        _draw_arrow(d, amyg[0] + 28, amyg[1] - 4, hippo[0] - 24, hippo[1] + 4, _rgba(sec, 225), width=4, head=13)
        _draw_glow_dot(d, pfc[0], pfc[1], 11, prim)
        _draw_glow_dot(d, hippo[0], hippo[1], 10, sec)
        # Emotional volatility waveform calming over time along lower canvas
        wy = 825
        pts = []
        for x in range(70, 650, 8):
            xf = (x - 70) / 580.0
            amp = _lerp(66.0, 14.0, _clamp01(xf * 1.15 - (1.0 - calm) * 0.45))
            freq = _lerp(18.0, 55.0, xf)
            pts.append((x, wy + amp * math.sin(x / freq - t * 6.0)))
        d.line(pts, fill=(*core_col, 240), width=4)
        _draw_diagram_tag(d, 360, 910, "EMOTIONAL REGULATION", pal, alpha=int(225 * _seg(t, 0.2, 0.45)))
    elif variant == "memory_consolidation":
        # Daytime memory fragments streaming up from hippocampus into ordered cortical archive!
        _draw_glow_dot(d, hippo[0], hippo[1], 13, sec)
        targets = [(cx - 115, cy - 72), (cx - 35, cy - 108), (cx + 55, cy - 102), (cx + 125, cy - 58)]
        for k, (tx, ty) in enumerate(targets):
            prog = _ease_out_cubic(_seg(t, 0.12 + k * 0.12, 0.65 + k * 0.08))
            _draw_polyline_progress(d, [hippo, ((hippo[0] + tx) / 2, (hippo[1] + ty) / 2 - 22), (tx, ty)],
                                    prog, _rgba(sec if k % 2 == 0 else prim, 215), width=3, arrow=True)
            if prog > 0.3:
                _draw_glow_dot(d, _lerp(hippo[0], tx, prog), _lerp(hippo[1], ty, prog), 7.5, sec)
            if prog > 0.85:
                d.rounded_rectangle((tx - 18, ty - 14, tx + 18, ty + 14), radius=4,
                                    fill=_rgba(prim, 200), outline=_rgba(ink, 230), width=2)
        # Progressive memory sorting bars below
        for b in range(5):
            bx = 140 + b * 95
            bh = int((35 + b * 18) * _ease_out_cubic(_seg(t, 0.25 + b * 0.08, 0.78)))
            if bh >= 6:
                d.rounded_rectangle((bx, 865 - bh, bx + 54, 865), radius=6,
                                    fill=_rgba(prim if b % 2 else sec, 215), outline=_rgba(ink, 190), width=2)
        _draw_diagram_tag(d, 360, 905, "MEMORY CONSOLIDATION", pal, alpha=220)
    else:
        # sleep_onset: crescent moon glow + REM sleep-stage wave ribbons across lower canvas
        mx, my = 560, 270
        d.ellipse((mx - 40, my - 40, mx + 40, my + 40), fill=_rgba(sec, 230))
        d.ellipse((mx - 22, my - 46, mx + 52, my + 32), fill=_rgba(pal["bg_top"], 255))
        # Pulsing neural activity nodes inside sleeping brain
        for k in range(8):
            ang = k * math.pi / 4 + t * 0.55
            nx = cx + 108 * math.cos(ang)
            ny = cy + 72 * math.sin(ang)
            _draw_glow_dot(d, nx, ny, 6.5 + 2.5 * math.sin(t * 7 + k), sec if k % 2 else prim)
            d.line((cx, cy, nx, ny), fill=_rgba(prim, 110), width=2)
        _draw_glow_dot(d, cx, cy, 12, sec)
        # Smooth multi-band REM wave ribbons
        for w_i in range(3):
            wy = 795 + w_i * 42
            amp = 22 - w_i * 4
            pts = [(x, wy + amp * math.sin(x / (44 + w_i * 14) - t * (5.5 - w_i))) for x in range(60, 660, 10)]
            d.line(pts, fill=_rgba(prim if w_i != 1 else sec, 215), width=3)


def _comp_stress_hormone(d, pal, t, variant, idx):
    """Animated scientific study & physiological regulation visualization (curves + comparative bars)."""
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    # Upper panel: Stress Hormone / Reactivity Curve dropping cleanly over time
    gx0, gy0, gx1, gy1 = 84, 290, 636, 560
    d.line((gx0, gy1, gx1, gy1), fill=_rgba(ink, 210), width=3)
    d.line((gx0, gy0, gx0, gy1), fill=_rgba(ink, 210), width=3)
    for k in range(1, 4):
        yy = gy0 + k * (gy1 - gy0) // 4
        d.line((gx0, yy, gx1, yy), fill=_rgba(pal["grid"], 140), width=1)

    curve_prog = _ease_out_cubic(_seg(t, 0.05, 0.72))
    curve_pts = []
    for s in range(42):
        u = s / 41.0
        px = _lerp(gx0 + 10, gx1 - 12, u)
        # High cortisol spike smoothly regulated downward
        val = 0.86 * math.exp(-2.2 * u) + 0.14 + 0.05 * math.sin(u * 18.0) * (1.0 - u)
        py = _lerp(gy1 - 14, gy0 + 18, val)
        curve_pts.append((px, py))
    tip = _draw_polyline_progress(d, curve_pts, curve_prog, _rgba(acc, 240), width=5, arrow=True)
    if tip:
        _draw_glow_dot(d, tip[0], tip[1], 8.5, sec)
    # Downward regulation vector arrow
    if t > 0.35:
        a_u = _ease_out_cubic(_seg(t, 0.35, 0.65))
        _draw_arrow(d, 520, 320, 520, _lerp(335, 480, a_u), _rgba(prim, 235), width=5, head=15)
    _draw_diagram_tag(d, 260, 262, "STRESS RESPONSE OVER TIME", pal, alpha=225)

    # Lower comparative study bars (Before vs After / Control vs Regulated)
    by = 870
    d.line((96, by, 624, by), fill=_rgba(ink, 210), width=3)
    bars = [
        ("BASELINE", 0.85, acc, 150),
        ("DURING", 0.60, sec, 290),
        ("AFTER", 0.34, prim, 430),
        ("RECOVERY", 0.24, prim, 550),
    ]
    for bi, (lbl, h_frac, col, bx) in enumerate(bars):
        bu = _ease_out_cubic(_seg(t, 0.28 + bi * 0.11, 0.72 + bi * 0.07))
        bh = int(215 * h_frac * bu)
        if bh >= 8:
            d.rounded_rectangle((bx - 36, by - bh, bx + 36, by - 2), radius=8,
                                fill=_rgba(col, 225), outline=_rgba(ink, 210), width=2)
        if bu > 0.6:
            f_sm = _story_font("DejaVuSans-Bold.ttf", 14)
            tw = d.textlength(lbl, font=f_sm)
            d.text((bx - tw / 2, by + 12), lbl, font=f_sm, fill=_rgba(ink, 210))


def _comp_memory_conflict(d, pal, t, variant, idx):
    """Dual neural pathway: live sensory perception vs memory recall & conflict detection."""
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    top_node = (360, 295)
    left_path = [top_node, (200, 440), (190, 620), (360, 740)]
    right_path = [top_node, (520, 440), (530, 620), (360, 740)]
    check_node = (360, 740)

    p_draw = _ease_out_cubic(_seg(t, 0.0, 0.35))
    _draw_polyline_progress(d, left_path, p_draw, _rgba(prim, 220), width=5, arrow=True)
    _draw_polyline_progress(d, right_path, p_draw, _rgba(sec, 220), width=5, arrow=True)

    # Nodes
    for pt, col, lbl in [
        (top_node, ink, "SENSORY INPUT"),
        ((195, 530), prim, "PERCEPTION"),
        ((525, 530), sec, "MEMORY"),
        (check_node, acc if 0.45 < t < 0.78 else prim, "CONFLICT CHECK"),
    ]:
        d.ellipse((pt[0] - 32, pt[1] - 32, pt[0] + 32, pt[1] + 32),
                  fill=_rgba(surf, 240), outline=_rgba(col, 245), width=4)
        _draw_diagram_tag(d, pt[0], pt[1] + (52 if pt[1] > 600 else -50), lbl, pal, alpha=225)

    # Dual pulses racing down the two pathways with deliberate temporal offset (mismatch!)
    u1 = (t * 1.45) % 1.0
    u2 = ((t * 1.45) + 0.24) % 1.0
    p1 = _draw_polyline_progress(d, left_path, u1, _rgba(prim, 0), width=1)
    p2 = _draw_polyline_progress(d, right_path, u2, _rgba(sec, 0), width=1)
    if p1:
        _draw_glow_dot(d, p1[0], p1[1], 10, prim)
    if p2:
        _draw_glow_dot(d, p2[0], p2[1], 10, sec)

    # Conflict ripple rings expanding when mismatch hits prefrontal check node
    if t > 0.35:
        for k in range(3):
            ru = (t * 1.8 + k * 0.33) % 1.0
            rr = 36 + ru * 115
            d.ellipse((check_node[0] - rr, check_node[1] - rr, check_node[0] + rr, check_node[1] + rr),
                      outline=_rgba(acc if t < 0.78 else prim, int(220 * (1.0 - ru))), width=3)


def _comp_layered_road(d, pal, t, variant, idx):
    """Progressive architectural cutaway of layered Roman road engineering + crowned drainage."""
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    x0, x1 = 70, 650
    layers = [
        ("BEDROCK & STATUMEN", 760, 865, "#42372e", 0.00, 0.22),
        ("RUDUS CRUSHED STONE", 665, 760, "#5c4c3d", 0.18, 0.42),
        ("NUCLEUS VOLCANIC MORTAR", 580, 665, "#7d644c", 0.38, 0.62),
        ("SUMMA CRUSTA PAVING", 500, 580, "#b89668", 0.58, 0.80),
    ]
    for li, (name, y_top, y_bot, fill_hex, ta, tb) in enumerate(layers):
        u = _ease_out_cubic(_seg(t, ta, tb))
        if u <= 0.01:
            continue
        dy = (1.0 - u) * 70
        if li == 3:
            # Crowned arched paving surface (higher in middle for rain drainage!)
            pts = [
                (x0, y_bot + dy),
                (x0, y_top + 22 + dy),
                (360, y_top - 14 + dy),
                (x1, y_top + 22 + dy),
                (x1, y_bot + dy),
            ]
            d.polygon(pts, fill=_rgba(fill_hex, 240), outline=_rgba(ink, 230))
            # Fitted polygonal paving joints
            for px in range(x0 + 55, x1 - 40, 64):
                d.line((px, y_top + 4 + dy, px - 8, y_bot + dy), fill=_rgba(pal["bg_top"], 190), width=3)
        else:
            d.rounded_rectangle((x0, y_top + dy, x1, y_bot + dy), radius=6,
                                fill=_rgba(fill_hex, 235), outline=_rgba(ink, 175), width=2)
            # Stone aggregate texture inside lower strata
            for s in range(10):
                sx = x0 + 30 + int(_hash01(li, s) * (x1 - x0 - 60))
                sy = y_top + 18 + int(_hash01(li, s, 2) * (y_bot - y_top - 36)) + dy
                sr = 10 - li * 2
                d.ellipse((sx - sr, sy - sr * 0.65, sx + sr, sy + sr * 0.65),
                          outline=_rgba(ink, 110), width=2)
        if u > 0.75:
            _draw_diagram_tag(d, 360, (y_top + y_bot) / 2 + dy, name, pal, alpha=int(215 * u))

    # Side drainage ditches + animated rain runoff arrows flowing off the crowned road!
    if variant in ("paving_drainage", "legacy_cross_section") or t > 0.68:
        ru = _seg(t, 0.55 if variant == "paving_drainage" else 0.72, 1.0)
        if ru > 0.05:
            # Drainage ditches left & right
            d.polygon([(30, 522), (70, 522), (55, 590), (30, 590)], fill=_rgba(sec, 160), outline=_rgba(sec, 230))
            d.polygon([(650, 522), (690, 522), (690, 590), (665, 590)], fill=_rgba(sec, 160), outline=_rgba(sec, 230))
            # Crown runoff arrows left & right
            _draw_arrow(d, 340, 472, 110, 514, _rgba(sec, int(240 * ru)), width=5, head=14)
            _draw_arrow(d, 380, 472, 610, 514, _rgba(sec, int(240 * ru)), width=5, head=14)
            # Animated rain drops falling from above
            for k in range(14):
                du = (t * 2.4 + k / 14.0) % 1.0
                rx = 110 + (k * 39) % 500
                ry = _lerp(240, 480, du)
                d.line((rx, ry, rx - 5, ry + 18), fill=_rgba(sec, 195), width=3)


def _comp_geographic_map(d, pal, t, variant, idx):
    """Geographic storytelling map with recognizable 2D world continents & tangent-aligned moving vehicle."""
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    map_box = (24, 245, 696, 865)
    _draw_world_map(d, pal, map_box, alpha=220)

    # Waypoints anchored to recognizable regions (Mediterranean/Europe hub or trans-polar flight)
    if variant == "polar_flight_route":
        hub = (190, 420)
        main_route = [(150, 445), (260, 325), (395, 290), (520, 355), (600, 445)]
        dests = [
            [(150, 445), (310, 460), (490, 425)],
            [(150, 445), (220, 580), (265, 680)],
        ]
    else:
        # Mediterranean / Eurasian radiating road & commerce network
        hub = (375, 425)
        main_route = [(200, 440), (310, 415), (375, 425), (470, 410), (575, 445)]
        dests = [
            [(375, 425), (335, 350), (315, 315)],
            [(375, 425), (415, 360), (485, 330)],
            [(375, 425), (385, 515), (405, 600)],
        ]

    net_prog = _tl_seg(t, 0.14, 0.72, _ease_expo_out)
    for rp in dests:
        _draw_polyline_progress(d, rp, net_prog, _rgba(prim, 185), width=3, arrow=True)

    hero_prog = _ease_in_out(_seg(t, 0.05, 0.92))
    _draw_polyline_progress(d, main_route, hero_prog, _rgba(sec, 245), width=6)

    for pt in (main_route[0], hub, main_route[-1]):
        _draw_glow_dot(d, pt[0], pt[1], 7.5, prim)
        d.ellipse((pt[0] - 16, pt[1] - 16, pt[0] + 16, pt[1] + 16), outline=_rgba(ink, 195), width=2)

    # Tangent-aligned moving aircraft / expedition marker along the path (GSAP MotionPath autoRotate)
    vx, vy, ang = _eval_path_with_tangent(main_route, hero_prog)
    d.polygon([
        (vx + 22 * math.cos(ang), vy + 22 * math.sin(ang)),
        (vx + 16 * math.cos(ang + 2.35), vy + 16 * math.sin(ang + 2.35)),
        (vx + 6 * math.cos(ang + math.pi), vy + 6 * math.sin(ang + math.pi)),
        (vx + 16 * math.cos(ang - 2.35), vy + 16 * math.sin(ang - 2.35)),
    ], fill=_rgba(ink, 250), outline=_rgba(sec, 250))


def _comp_tectonic_slab(d, pal, t, variant, idx):
    """Reference-A-inspired sinking tectonic slab cross-section with gravity force vectors."""
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    # Ocean layer + mantle convection backdrop
    d.rectangle((0, 320, 720, 460), fill=_rgba("#124259", 185))
    d.line((0, 320, 720, 320), fill=_rgba(prim, 210), width=3)
    # Continental wedge on upper right
    d.polygon([(470, 415), (720, 340), (720, 560), (540, 520)], fill=_rgba(surf, 235), outline=_rgba(ink, 195))

    # Bending oceanic slab visibly sinking deeper downward over t!
    sink = _ease_in_out(t)
    slab_top = []
    slab_bot = []
    for k in range(28):
        u = k / 27.0
        x = _lerp(20, 610, u)
        if u < 0.55:
            y = 460 + 8 * math.sin(u * 5)
        else:
            bend = (u - 0.55) / 0.45
            y = 460 + (bend ** 1.75) * _lerp(210, 385, sink)
        slab_top.append((x, y))
        slab_bot.append((x - 16 * max(0.0, u - 0.5), y + 48))
    d.polygon(slab_top + list(reversed(slab_bot)), fill=_rgba(prim, 205), outline=_rgba(ink, 235))

    # Surface witness bolt marker sliding horizontally along the plate!
    bx = _lerp(140, 355, sink)
    by = 446
    d.rounded_rectangle((bx - 18, by - 14, bx + 18, by + 14), radius=6,
                        fill=_rgba(ink, 240), outline=_rgba(sec, 245), width=3)
    _draw_arrow(d, bx + 28, by + 24, bx + 115, by + 24, _rgba(sec, 240), width=5, head=14)

    # Strong downward gravity / slab-pull force vector
    if t > 0.20:
        gu = _ease_out_cubic(_seg(t, 0.20, 0.65))
        _draw_arrow(d, 495, 535, 495, _lerp(560, 775, gu), _rgba(acc, 245), width=6, head=18)
        _draw_diagram_tag(d, 415, 650, "GRAVITY", pal, alpha=int(235 * gu), accent=True)


def _comp_optical_refraction(d, pal, t, variant, idx):
    """Full-screen atmospheric refraction ray-tracing: heat layers, curving light rays & virtual mirage image."""
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    ground_y = 770
    # Layered cool-air to hot-sand refractive index bands
    for b in range(6):
        y0 = 390 + b * 64
        col = _lerp_rgb(_hex_rgb(pal["bg_top"]), _hex_rgb(acc), (b / 5.0) * 0.45)
        d.rectangle((0, y0, 720, y0 + 64), fill=(*col, 145))
        # Subtle heat shimmer wave boundary
        pts = [(x, y0 + (4 + b * 1.4) * math.sin(x / 52.0 + t * 6.0 + b)) for x in range(0, 740, 16)]
        d.line(pts, fill=_rgba(prim if b > 2 else sec, 95), width=2)

    # Hot desert floor
    d.rectangle((0, ground_y, 720, 960), fill=_rgba("#4a3823", 235))
    d.line((0, ground_y, 720, ground_y), fill=_rgba(prim, 220), width=3)

    # Glowing Sun / Sky source (top-left) and Observer Eye (right)
    sun = (115, 310)
    eye = (605, 510)
    _draw_glow_dot(d, sun[0], sun[1], 24, prim)
    # Clean stylized observer eye
    d.arc((eye[0] - 34, eye[1] - 20, eye[0] + 34, eye[1] + 20), 180, 360, fill=_rgba(ink, 240), width=4)
    d.arc((eye[0] - 34, eye[1] - 20, eye[0] + 34, eye[1] + 20), 0, 180, fill=_rgba(ink, 240), width=4)
    d.ellipse((eye[0] - 11, eye[1] - 11, eye[0] + 11, eye[1] + 11), fill=_rgba(sec, 240))

    # Progressive smoothly curving refracted light rays (parabolic upward bend above hot air!)
    ray_prog = _ease_out_cubic(_seg(t, 0.06, 0.65))
    for r_idx in range(3):
        pts = []
        dip = 742 - r_idx * 34
        for s in range(36):
            u = s / 35.0
            rx = _lerp(sun[0] + 20, eye[0] - 30, u)
            # Quadratic Bézier bending down near hot sand then curving up into eye
            p0y, p1y, p2y = sun[1] + r_idx * 18, dip + 190, eye[1] + (r_idx - 1) * 8
            ry = (1 - u) ** 2 * p0y + 2 * (1 - u) * u * p1y + u * u * p2y
            pts.append((rx, ry))
        tip = _draw_polyline_progress(d, pts, ray_prog, _rgba(prim if r_idx == 0 else sec, 240), width=5 if r_idx == 0 else 3, arrow=True)
        if tip and ray_prog < 0.98:
            _draw_glow_dot(d, tip[0], tip[1], 7, prim)

    # Dashed straight-line virtual ray projection revealing perceived shimmering water puddle!
    if t > 0.52:
        vu = _ease_out_cubic(_seg(t, 0.52, 0.90))
        vx1, vy1 = _lerp(eye[0] - 30, 290, vu), _lerp(eye[1] + 8, ground_y + 12, vu)
        for seg_i in range(12):
            a = seg_i / 12.0
            b = min(1.0, a + 0.045)
            d.line((_lerp(eye[0] - 30, vx1, a), _lerp(eye[1] + 8, vy1, a),
                    _lerp(eye[0] - 30, vx1, b), _lerp(eye[1] + 8, vy1, b)),
                   fill=_rgba(sec, 225), width=3)
        if vu > 0.65:
            # Shimmering virtual puddle illusion on sand
            pw = int(115 * vu)
            d.ellipse((290 - pw, ground_y - 12, 290 + pw, ground_y + 26),
                      fill=_rgba(sec, 130), outline=_rgba(ink, 215), width=2)
            _draw_diagram_tag(d, 290, ground_y + 56, "VIRTUAL IMAGE", pal, alpha=int(230 * vu))

    _draw_diagram_tag(d, 155, 430, "COOL AIR", pal, alpha=205)
    _draw_diagram_tag(d, 155, 730, "HOT AIR LAYER", pal, alpha=220, accent=True)


def _comp_rayleigh_scattering(d, pal, t, variant, idx):
    """Sun -> Earth atmospheric limb: short blue wavelengths scatter radially while long red pass through."""
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    # Earth limb arc along bottom + glowing blue atmospheric dome
    d.ellipse((-220, 740, 940, 1540), fill=_rgba("#0d2a3d", 240), outline=_rgba(prim, 220), width=4)
    d.arc((-280, 620, 1000, 1520), 205, 335, fill=_rgba(prim, 145), width=42)

    # Sun source on upper-left (or low horizon for sunset variant)
    sun = (96, 610) if variant == "sunset_long_path" else (110, 295)
    _draw_glow_dot(d, sun[0], sun[1], 34, sec)

    beam_u = _ease_out_cubic(_seg(t, 0.0, 0.55))
    # Long red wavelength passing straight through
    red_pts = []
    for s in range(44):
        u = s / 43.0
        rx = _lerp(sun[0] + 35, 640, u)
        ry = _lerp(sun[1], 560 if variant == "sunset_long_path" else 480, u) + 18 * math.sin(u * 16.0 - t * 8.0)
        red_pts.append((rx, ry))
    _draw_polyline_progress(d, red_pts, beam_u, _rgba(acc, 230), width=4, arrow=True)

    # Short blue wavelength entering molecules & scattering radially!
    scatter_pt = (340, 445 if variant != "sunset_long_path" else 565)
    blue_in = []
    for s in range(28):
        u = s / 27.0
        bx = _lerp(sun[0] + 35, scatter_pt[0], u)
        by = _lerp(sun[1] - 10, scatter_pt[1], u) + 10 * math.sin(u * 30.0 - t * 12.0)
        blue_in.append((bx, by))
    _draw_polyline_progress(d, blue_in, _seg(t, 0.0, 0.42), _rgba(prim, 245), width=4)

    # Atmospheric nitrogen/oxygen scattering molecules
    mols = [scatter_pt, (440, 380), (495, 495), (275, 535), (565, 425)]
    sc_u = _ease_out_cubic(_seg(t, 0.35, 0.90))
    for mi, (mx, my) in enumerate(mols):
        d.ellipse((mx - 12, my - 12, mx + 12, my + 12), fill=_rgba(surf, 240), outline=_rgba(ink, 230), width=2)
        if sc_u > 0.05:
            # Radial blue scattered rays bursting outward from molecule!
            for r_k in range(8):
                ang = r_k * math.pi / 4 + mi * 0.4 + t * 0.35
                L = (55 + 42 * (mi == 0)) * sc_u
                _draw_arrow(d, mx + 14 * math.cos(ang), my + 14 * math.sin(ang),
                            mx + L * math.cos(ang), my + L * math.sin(ang),
                            _rgba(prim, int(225 * sc_u)), width=3, head=8)

    if variant == "wavelength_split":
        _draw_diagram_tag(d, 520, 325, "SHORT BLUE SCATTERS", pal, alpha=225)
        _draw_diagram_tag(d, 520, 625, "LONG RED PASSES", pal, alpha=220, accent=True)


def _comp_acoustic_wave(d, pal, t, variant, idx):
    """Longitudinal compression/rarefaction acoustic wave in air terminating at space vacuum."""
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    split_x = 465
    # Left medium (air) vs right medium (space vacuum)
    d.rectangle((0, 260, split_x, 880), fill=_rgba(surf, 110))
    d.line((split_x, 260, split_x, 880), fill=_rgba(sec, 200), width=3)
    _draw_diagram_tag(d, 230, 295, "AIR MOLECULES", pal, alpha=215)
    _draw_diagram_tag(d, 590, 295, "VACUUM OF SPACE", pal, alpha=215, accent=True)

    # Vibrating acoustic source on left
    vib = 14 * math.sin(t * 26.0)
    d.rounded_rectangle((46 + vib, 455, 86 + vib, 685), radius=10,
                        fill=_rgba(sec, 235), outline=_rgba(ink, 240), width=3)

    # Dense air molecules oscillating longitudinally (real compression/rarefaction!)
    for r in range(7):
        for c in range(11):
            bx = 122 + c * 31
            by = 375 + r * 68
            phase = c * 0.72 - t * 14.0
            dx = 12 * math.sin(phase)
            dens = math.cos(phase)
            col = sec if dens > 0.35 else prim
            rad = 6.5 + 2.5 * dens
            d.ellipse((bx + dx - rad, by - rad, bx + dx + rad, by + rad),
                      fill=_rgba(col, 225), outline=_rgba(ink, 175))

    # Sparse motionless particles in vacuum on right
    for k in range(12):
        sx = split_x + 30 + int(_hash01(idx, k) * 200)
        sy = 340 + int(_hash01(idx, k, 2) * 480)
        d.ellipse((sx - 3, sy - 3, sx + 3, sy + 3), fill=_rgba(pal["muted"], 140))


def _comp_magnetosphere_aurora(d, pal, t, variant, idx):
    """Adaptive polar aurora & magnetosphere: Arctic observer landscape, solar wind shield & emission bands."""
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    if variant == "polar_curtain_observer":
        # Full-screen illustrated Arctic night sky with billowing emerald/violet curtains + human stargazer
        for ribbon in range(6):
            pts = []
            base_y = 290 + ribbon * 48
            for x in range(20, 705, 14):
                wave = 44 * math.sin(x / 78.0 + t * 4.2 + ribbon * 0.85) + 16 * math.cos(x / 42.0 - t * 2.5)
                pts.append((x, base_y + wave))
            col = prim if ribbon < 3 else (sec if ribbon == 3 else acc)
            # Soft vertical light rays rising off each curtain
            for px, py in pts[::3]:
                ray_h = 85 + 35 * math.sin(px * 0.04 + t * 5.0 + ribbon)
                d.line((px, py, px, py - ray_h), fill=_rgba(col, 55), width=6)
            d.line(pts, fill=_rgba(col, 215 - ribbon * 18), width=14 - ribbon)
        # Snowy polar mountain range silhouette
        mtn_back = [(0, 810), (140, 675), (275, 750), (430, 645), (585, 735), (720, 670), (720, 960), (0, 960)]
        d.polygon(mtn_back, fill=_rgba(surf, 235), outline=_rgba(prim, 120))
        mtn_front = [(0, 845), (190, 785), (360, 835), (560, 775), (720, 825), (720, 960), (0, 960)]
        d.polygon(mtn_front, fill=_rgba(pal["bg_top"], 248))
        # Pine tree silhouettes along ridge
        for tx, th in ((85, 62), (130, 76), (595, 70), (645, 58)):
            ty = 825
            d.polygon([(tx, ty - th), (tx - th * 0.34, ty), (tx + th * 0.34, ty)], fill=_rgba("#081520", 245))
        # Stylized human observer standing on foreground ridge looking up at the aurora
        _draw_human_figure(d, 355, 842, 0.88, ink, sec, arm_lift=0.35 + 0.12 * math.sin(t * 2.5), alpha=240)
    elif variant == "atmospheric_glow_bands":
        # Altitude cross-section showing excited Oxygen (green/crimson) & Nitrogen (violet/blue) collisions
        bands = [
            (280, 440, acc, "250+ KM  ·  OXYGEN RED"),
            (440, 620, prim, "100–250 KM  ·  OXYGEN GREEN"),
            (620, 780, sec, "80–100 KM  ·  NITROGEN VIOLET"),
        ]
        for bi, (y0, y1, col, lbl) in enumerate(bands):
            u = _tl_seg(t, bi * 0.12, 0.45, _ease_expo_out)
            d.rectangle((48, y0, 672, y1), fill=_rgba(col, int(52 * u)), outline=_rgba(col, int(170 * u)), width=2)
            # Animated electron collisions sparking photons inside each altitude band
            for k in range(5):
                cu = (t * 1.3 + k * 0.21 + bi * 0.17) % 1.0
                px = 120 + k * 120 + 22 * math.sin(cu * 6.28)
                py = _lerp(y0 + 18, y1 - 18, cu)
                _draw_glow_dot(d, px, py, 6.5, col)
                if 0.35 < cu < 0.78:
                    r_ring = (cu - 0.35) * 65
                    d.ellipse((px - r_ring, py - r_ring, px + r_ring, py + r_ring), outline=_rgba(ink, 150), width=2)
            _draw_diagram_tag(d, 360, y0 + 28, lbl, pal, alpha=int(230 * u), accent=(bi == 1))
        # Earth curve at bottom
        d.ellipse((-120, 815, 840, 1260), fill=_rgba(surf, 245), outline=_rgba(prim, 220), width=4)
    else:
        # Sun -> Solar Wind -> Earth Dipole Magnetosphere funneling into polar cusps
        _draw_glow_dot(d, 92, 315, 34, "#ffbe55")
        d.ellipse((195, 595, 525, 925), fill=_rgba(surf, 242), outline=_rgba(sec, 235), width=4)
        # Dipolar magnetic field arches curving into polar cusp
        for k in range(1, 5):
            rx = 95 + k * 58
            ry = 125 + k * 50
            d.arc((360 - rx, 645 - ry, 360 + rx, 645 + ry), 185, 355, fill=_rgba(sec, 145), width=3)
        # Glowing solar wind particle stream curving down into polar cusp
        for k in range(18):
            u = (t * 1.45 + k / 18.0) % 1.0
            px = _lerp(95 + (k % 4) * 28, 360 + (k % 3 - 1) * 38, _ease_in_out(u))
            py = _lerp(305 + (k % 5) * 24, 595, u * u)
            _draw_glow_dot(d, px, py, 5.5, sec if k % 2 else prim)
        # Shimmering polar auroral halo crown
        for ribbon in range(4):
            pts = [(x, 345 + ribbon * 36 + 26 * math.sin(x / 72.0 + t * 4.5 + ribbon)) for x in range(120, 605, 14)]
            d.line(pts, fill=_rgba(prim if ribbon < 2 else acc, 210 - ribbon * 25), width=12 - ribbon * 2)
        _draw_diagram_tag(d, 170, 245, "SOLAR WIND", pal, alpha=215, accent=True)
        _draw_diagram_tag(d, 540, 560, "MAGNETOSPHERE", pal, alpha=215)


def _comp_hydrologic_cycle(d, pal, t, variant, idx):
    """Coastal hydrologic cross-section: rising vapor, condensing clouds, falling rain & river runoff."""
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    # Sun + mountain slope + ocean
    _draw_glow_dot(d, 130, 290, 32, sec)
    d.polygon([(0, 740), (260, 740), (470, 560), (720, 480), (720, 920), (0, 920)],
              fill=_rgba(surf, 235), outline=_rgba(ink, 180))
    d.rectangle((0, 740, 340, 920), fill=_rgba("#134b63", 235))
    # Shimmering ocean waves
    for k in range(3):
        wy = 760 + k * 34
        pts = [(x, wy + 7 * math.sin(x / 35.0 + t * 5 + k)) for x in range(0, 340, 12)]
        d.line(pts, fill=_rgba(prim, 210), width=3)
    # Rising evaporation arrows
    for k in range(4):
        u = (t * 1.1 + k * 0.25) % 1.0
        vx = 85 + k * 58
        vy = _lerp(725, 425, u)
        _draw_arrow(d, vx, vy + 45, vx + 10 * math.sin(u * 6), vy, _rgba(sec, 220), width=4, head=11)
    # Expanding cumulus cloud layer
    cx_c = _lerp(240, 475, _ease_in_out(t))
    for ox, oy, r in [(-70, 12, 48), (-15, -14, 62), (50, -6, 56), (95, 16, 42)]:
        d.ellipse((cx_c + ox - r, 370 + oy - r, cx_c + ox + r, 370 + oy + r),
                  fill=_rgba(ink, 215), outline=_rgba(prim, 180), width=2)
    # Falling rain over mountain slope
    for k in range(12):
        ru = (t * 2.2 + k / 12.0) % 1.0
        rx = cx_c - 65 + (k * 23) % 175
        ry = _lerp(425, 620, ru)
        d.line((rx, ry, rx - 4, ry + 18), fill=_rgba(prim, 220), width=3)


def _comp_fossil_underground(d, pal, t, variant, idx):
    """Fossil fuel underground cutaway: human flipping light switch -> depleting coal seam & oil reservoir,
    animated pumpjack extraction, or finite-vs-renewable horizon."""
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    if variant == "light_switch_to_earth":
        # Upper half: stylized human character reaching up to flip a glowing wall light switch + lamp
        wall_y = 490
        d.rectangle((0, 210, 720, wall_y), fill=_rgba(surf, 130))
        d.line((0, wall_y, 720, wall_y), fill=_rgba(prim, 210), width=4)
        flip_u = _tl_seg(t, 0.08, 0.20, _ease_spring)
        lamp_on = _clamp01((t - 0.16) / 0.14)
        # Overhead pendant lamp lighting up warm gold when switched ON
        d.line((520, 210, 520, 290), fill=_rgba(ink, 220), width=3)
        d.polygon([(475, 322), (565, 322), (545, 290), (495, 290)], fill=_rgba(surf, 240), outline=_rgba(ink, 230))
        if lamp_on > 0.05:
            # Soft warm light cone illuminating room
            d.polygon([(480, 322), (560, 322), (630, wall_y), (410, wall_y)], fill=_rgba(sec, int(48 * lamp_on)))
            _draw_glow_dot(d, 520, 326, 14 * lamp_on + 4, sec)
        # Wall light switch plate
        sw_x, sw_y = 265, 370
        d.rounded_rectangle((sw_x - 24, sw_y - 34, sw_x + 24, sw_y + 34), radius=6,
                            fill=_rgba(ink, 235), outline=_rgba(prim, 220), width=2)
        toggle_y = _lerp(sw_y + 10, sw_y - 12, flip_u)
        d.rounded_rectangle((sw_x - 10, toggle_y - 9, sw_x + 10, toggle_y + 9), radius=3,
                            fill=_rgba(sec if lamp_on > 0.5 else pal["muted"], 245))
        # Human character standing beside wall switch lifting arm to flip it
        _draw_human_figure(d, 190, wall_y, 1.18, ink, prim, arm_lift=0.2 + 0.75 * flip_u, alpha=240)

        # Lower half: geological cutaway showing underground coal seam & oil pocket visibly draining!
        strata = [
            (490, 585, "#23322c", None),
            (585, 695, "#2d2824", "COAL SEAM"),
            (695, 840, "#1c1f29", "OIL RESERVOIR"),
            (840, 930, "#151822", None),
        ]
        for y0, y1, col_h, lbl in strata:
            d.rectangle((0, y0, 720, y1), fill=_rgba(col_h, 235))
            d.line((0, y0, 720, y0), fill=_rgba(pal["muted"], 95), width=2)
        # Glowing electrical supply cable tracing down from wall switch into the underground reservoir
        wire_pts = [(sw_x + 24, sw_y), (355, sw_y), (355, 540), (420, 620), (420, 755)]
        wire_u = _tl_seg(t, 0.18, 0.45, _ease_expo_out)
        _draw_polyline_progress(d, wire_pts, wire_u, _rgba(sec, 240), width=5)
        for pk in range(5):
            pu = (t * 1.6 + pk * 0.2) % 1.0
            px, py, _ = _eval_path_with_tangent(list(reversed(wire_pts)), pu)
            if t > 0.22:
                _draw_glow_dot(d, px, py, 5.5, sec)
        # Shrinking dark coal seam & crude oil pool as supply depletes over t
        deplete = _ease_in_out(_seg(t, 0.25, 0.95))
        coal_w = max(80, int(_lerp(520, 210, deplete)))
        d.rounded_rectangle((360 - coal_w // 2, 608, 360 + coal_w // 2, 672), radius=14,
                            fill=_rgba("#0d0f12", 245), outline=_rgba(acc, 220), width=3)
        oil_w = max(90, int(_lerp(460, 165, deplete)))
        oil_h = max(24, int(_lerp(96, 38, deplete)))
        d.ellipse((360 - oil_w // 2, 795 - oil_h, 360 + oil_w // 2, 815),
                  fill=_rgba("#12141a", 248), outline=_rgba(sec, 225), width=3)
        _draw_diagram_tag(d, 175, 640, "COAL SEAM", pal, alpha=220)
        _draw_diagram_tag(d, 175, 765, "FINITE OIL", pal, alpha=225, accent=True)
        # Clean depletion meter bar on right
        rem = int(_lerp(94, 24, deplete))
        bar_x0, bar_x1, bar_y = 470, 668, 868
        d.rounded_rectangle((bar_x0, bar_y, bar_x1, bar_y + 20), radius=8,
                            fill=_rgba(pal["bg_top"], 230), outline=_rgba(ink, 190), width=2)
        fw = max(14, int((bar_x1 - bar_x0 - 6) * (rem / 100.0)))
        d.rounded_rectangle((bar_x0 + 3, bar_y + 3, bar_x0 + 3 + fw, bar_y + 17), radius=6,
                            fill=_rgba(acc if rem < 45 else sec, 235))
        _draw_diagram_tag(d, 569, bar_y + 42, f"RESERVE {rem}%", pal, alpha=220, accent=(rem < 45))

    elif variant == "extraction_pumpjack":
        ground_y = 530
        d.rectangle((0, ground_y, 720, 940), fill=_rgba("#241f1c", 240))
        d.line((0, ground_y, 720, ground_y), fill=_rgba(sec, 220), width=4)
        # Two animated rocking oil pumpjacks on surface
        _draw_pumpjack(d, 220, ground_y, 1.15, t * 8.0, pal, alpha=245)
        _draw_pumpjack(d, 520, ground_y, 0.85, t * 8.0 + 1.8, pal, alpha=225)
        # Vertical drill pipes plunging into underground reservoir
        d.rectangle((146, ground_y, 162, 790), fill=_rgba(pal["muted"], 220))
        d.rectangle((464, ground_y, 476, 770), fill=_rgba(pal["muted"], 200))
        # Animated oil slugs rising inside drill shaft
        for k in range(6):
            ou = (t * 2.1 + k / 6.0) % 1.0
            oy = _lerp(775, ground_y + 10, ou)
            d.ellipse((148, oy - 7, 160, oy + 7), fill=_rgba(sec, 240))
            d.ellipse((465, oy - 5, 475, oy + 5), fill=_rgba(sec, 210))
        # Subterranean reservoir draining downward
        drain = _ease_in_out(_seg(t, 0.1, 0.95))
        pool_top = _lerp(665, 760, drain)
        d.rounded_rectangle((70, pool_top, 650, 845), radius=34,
                            fill=_rgba("#0d1016", 248), outline=_rgba(acc, 230), width=3)
        _draw_diagram_tag(d, 360, 875, "MILLIONS OF YEARS TO FORM", pal, alpha=230, accent=True)
    else:
        # Finite fossil side (left) vs replenishing renewable horizon (right)
        split_x = 360
        horizon_y = 665
        d.rectangle((0, horizon_y, split_x, 930), fill=_rgba("#251f1c", 235))
        d.rectangle((split_x, horizon_y, 720, 930), fill=_rgba("#123638", 235))
        d.line((split_x, 250, split_x, 930), fill=_rgba(ink, 110), width=2)
        # Left: rocking pumpjack + shrinking underground pocket
        _draw_pumpjack(d, 180, horizon_y, 0.92, t * 7.5, pal, alpha=235)
        shrink = _ease_in_out(_seg(t, 0.1, 0.9))
        rw = max(55, int(_lerp(240, 85, shrink)))
        d.ellipse((180 - rw // 2, 740, 180 + rw // 2, 815), fill=_rgba("#0c0e13", 245), outline=_rgba(acc, 230), width=3)
        _draw_diagram_tag(d, 180, 860, "FINITE SUPPLY", pal, alpha=225, accent=True)
        # Right: glowing sun + spinning wind turbines + solar panel + clean pulse
        _draw_glow_dot(d, 610, 325, 28, sec)
        _draw_wind_turbine(d, 465, horizon_y, 175, t * 6.5, pal)
        _draw_wind_turbine(d, 595, horizon_y, 130, t * 7.8 + 1.2, pal)
        # Tilted solar panel array on right
        d.polygon([(465, 760), (630, 725), (655, 780), (490, 815)],
                  fill=_rgba("#143f59", 240), outline=_rgba(prim, 240))
        _draw_diagram_tag(d, 540, 860, "NATURALLY REPLENISHED", pal, alpha=225)


def _comp_renewable_wind_solar(d, pal, t, variant, idx):
    """Full-screen rolling landscape with spinning 3-blade wind turbines, wind streamlines,
    solar arrays, power pylons, and comparative emissions drop (-20% to -40%)."""
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    if variant == "wind_turbine_emissions":
        # Rolling emerald/teal hills in lower half
        hill_y = 700
        d.polygon([(0, hill_y + 20), (180, hill_y - 38), (410, hill_y + 10), (600, hill_y - 30),
                   (720, hill_y + 8), (720, 940), (0, 940)], fill=_rgba(surf, 235), outline=_rgba(prim, 170))
        # Animated curved wind streamlines sweeping left -> right through turbines
        for wi in range(5):
            wy = 345 + wi * 56
            pts = [(x, wy + 18 * math.sin(x / 85.0 - t * 6.0 + wi)) for x in range(30, 690, 18)]
            seg_prog = (t * 1.15 + wi * 0.17) % 1.0
            start_i = max(0, int((seg_prog - 0.45) * len(pts)))
            end_i = min(len(pts), int(seg_prog * len(pts)) + 4)
            if end_i - start_i >= 2:
                d.line(pts[start_i:end_i], fill=_rgba(prim, 145), width=3)
        # Three smoothly rotating wind turbines across the hills (depth-scaled)
        _draw_wind_turbine(d, 155, hill_y - 26, 205, t * 7.2, pal)
        _draw_wind_turbine(d, 325, hill_y - 4, 165, t * 7.8 + 1.1, pal)
        _draw_wind_turbine(d, 465, hill_y - 16, 130, t * 8.4 + 2.3, pal)
        # Power transmission pylon on right carrying glowing energy pulses
        px = 605
        d.line((px - 18, hill_y - 10, px, hill_y - 125), fill=_rgba(ink, 210), width=3)
        d.line((px + 18, hill_y - 10, px, hill_y - 125), fill=_rgba(ink, 210), width=3)
        d.line((px - 32, hill_y - 98, px + 32, hill_y - 98), fill=_rgba(ink, 210), width=3)
        wire = [(155, hill_y - 28), (325, hill_y - 16), (465, hill_y - 22), (px, hill_y - 98), (720, hill_y - 90)]
        d.line(wire, fill=_rgba(sec, 175), width=2)
        for pk in range(4):
            ux, uy, _ = _eval_path_with_tangent(wire, (t * 1.5 + pk * 0.25) % 1.0)
            _draw_glow_dot(d, ux, uy, 5.5, sec)
        # Lower foreground cutaway: Gas Turbine vs Wind Turbine emissions comparison (-20% to -40%)
        em_u = _tl_seg(t, 0.25, 0.48, _ease_expo_out)
        by = 880
        gas_h = int(115 * em_u)
        wind_h = int(72 * em_u)
        if gas_h >= 12:
            d.rounded_rectangle((115, by - gas_h, 255, by), radius=8, fill=_rgba(acc, 215), outline=_rgba(ink, 210), width=2)
            _draw_diagram_tag(d, 185, by + 26, "GAS TURBINE", pal, alpha=int(220 * em_u))
        if wind_h >= 12:
            d.rounded_rectangle((445, by - wind_h, 585, by), radius=8, fill=_rgba(prim, 225), outline=_rgba(ink, 220), width=2)
            _draw_diagram_tag(d, 515, by + 26, "WIND ENERGY", pal, alpha=int(220 * em_u))
        if em_u > 0.6:
            _draw_arrow(d, 275, by - gas_h + 15, 425, by - wind_h + 10, _rgba(sec, 240), width=5, head=14)
            _draw_diagram_tag(d, 355, by - gas_h - 14, "-20% TO -40% CO2", pal, alpha=int(235 * em_u), accent=True)
    elif variant == "clean_energy_transition":
        # Progressive dual transition curves integrated above a clean energy skyline
        ax0, ax1, ay0, ay1 = 84, 636, 285, 625
        d.line((ax0, ay1, ax1, ay1), fill=_rgba(ink, 175), width=3)
        d.line((ax0, ay0, ax0, ay1), fill=_rgba(ink, 175), width=3)
        prog = _tl_seg(t, 0.06, 0.72, _ease_expo_out)
        fossil_pts = [(ax0 + (ax1 - ax0) * (k / 24.0), _lerp(ay0 + 55, ay1 - 55, (k / 24.0) ** 1.15)) for k in range(25)]
        renew_pts = [(ax0 + (ax1 - ax0) * (k / 24.0), _lerp(ay1 - 45, ay0 + 40, (k / 24.0) ** 1.25)) for k in range(25)]
        ftip = _draw_polyline_progress(d, fossil_pts, prog, _rgba(acc, 235), width=5, arrow=True)
        rtip = _draw_polyline_progress(d, renew_pts, prog, _rgba(prim, 245), width=6, arrow=True)
        if ftip:
            _draw_glow_dot(d, ftip[0], ftip[1], 7, acc)
        if rtip:
            _draw_glow_dot(d, rtip[0], rtip[1], 8, prim)
        if prog > 0.45:
            _draw_diagram_tag(d, 515, ay0 + 38, "RENEWABLES ↑", pal, alpha=int(230 * prog))
            _draw_diagram_tag(d, 515, ay1 - 36, "FOSSIL FUELS ↓", pal, alpha=int(225 * prog), accent=True)
        # Illustrated wind + solar ground strip beneath curves
        d.rectangle((0, 745, 720, 930), fill=_rgba(surf, 230))
        _draw_wind_turbine(d, 165, 755, 130, t * 7.5, pal)
        _draw_wind_turbine(d, 280, 755, 105, t * 8.2 + 1.0, pal)
        for sx in (410, 540):
            d.polygon([(sx, 770), (sx + 100, 748), (sx + 118, 798), (sx + 18, 820)],
                      fill=_rgba("#124159", 240), outline=_rgba(prim, 235))
        _draw_glow_dot(d, 610, 665, 22, sec)
    else:
        # Solar + Wind hybrid power feeding a warm glowing community skyline
        ground_y = 740
        _draw_glow_dot(d, 135, 305, 34, sec)
        # Sunbeams hitting solar panels
        for k in range(3):
            bu = _tl_seg(t, 0.08 + k * 0.08, 0.40, _ease_expo_out)
            tx = 160 + k * 65
            d.line((135, 335, _lerp(135, tx, bu), _lerp(335, 650, bu)), fill=_rgba(sec, 145), width=4)
        d.polygon([(0, ground_y), (720, ground_y - 25), (720, 935), (0, 935)], fill=_rgba(surf, 235))
        # Tilted solar arrays
        for sx in (95, 235):
            d.polygon([(sx, 675), (sx + 115, 650), (sx + 132, 710), (sx + 17, 735)],
                      fill=_rgba("#13425c", 245), outline=_rgba(prim, 240))
        # Spinning turbines behind right side
        _draw_wind_turbine(d, 445, ground_y - 12, 215, t * 7.4, pal)
        _draw_wind_turbine(d, 580, ground_y - 18, 160, t * 8.1 + 1.4, pal)
        # Warm lit homes along lower-right horizon
        for hx, hw, hh in ((495, 42, 48), (555, 52, 62), (625, 46, 54)):
            hy = ground_y + 18
            d.rectangle((hx, hy - hh, hx + hw, hy), fill=_rgba("#172d3a", 245), outline=_rgba(ink, 195), width=2)
            d.rectangle((hx + 10, hy - hh + 12, hx + 22, hy - hh + 24), fill=_rgba(sec, 235))


def _comp_global_resource_map(d, pal, t, variant, idx):
    """Recognizable stylized 2D world continent map showing oil/coal producer hotspots,
    supply routes, and distributional inequality rings."""
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    map_box = (24, 245, 696, 760)
    _draw_world_map(d, pal, map_box, alpha=228)

    # Major global energy reserve regions mapped cleanly onto world continents
    hotspots = [
        (145, 390, "N. AMERICA", sec, 1.0),
        (225, 595, "S. AMERICA", acc, 0.72),
        (435, 435, "MIDDLE EAST", acc, 1.15),
        (515, 360, "EURASIA", sec, 1.05),
        (385, 525, "AFRICA", prim, 0.80),
        (585, 615, "AUSTRALIA", prim, 0.75),
    ]
    for hi, (hx, hy, lbl, col, sz) in enumerate(hotspots):
        u = _tl_seg(t, 0.08 + hi * 0.09, 0.35, _ease_spring)
        if u > 0.05:
            ring_r = (16 + 18 * sz) * (0.7 + 0.3 * math.sin(t * 5.0 + hi)) * u
            d.ellipse((hx - ring_r, hy - ring_r, hx + ring_r, hy + ring_r),
                      outline=_rgba(col, int(195 * u)), width=3)
            _draw_glow_dot(d, hx, hy, 7.5 * u, col)
    # Animated supply arcs showing unequal global distribution
    arcs = [
        [(435, 435), (365, 375), (330, 360)],
        [(435, 435), (515, 430), (580, 420)],
        [(145, 390), (260, 355), (345, 365)],
    ]
    arc_u = _tl_seg(t, 0.25, 0.62, _ease_expo_out)
    for rp in arcs:
        _draw_polyline_progress(d, rp, arc_u, _rgba(sec, 225), width=3, arrow=True)

    # Clean bottom comparative bar highlighting distributional disparity
    du = _tl_seg(t, 0.42, 0.45, _ease_expo_out)
    if du > 0.05:
        d.rounded_rectangle((74, 800, 646, 895), radius=12, fill=_rgba(pal["bg_top"], 205), outline=_rgba(prim, 170), width=2)
        _draw_diagram_tag(d, 200, 828, "RESERVE CONCENTRATION", pal, alpha=int(225 * du), accent=True)
        d.rounded_rectangle((96, 852, 96 + max(24, int(340 * du)), 874), radius=6, fill=_rgba(acc, 230))
        _draw_diagram_tag(d, 520, 828, "ENERGY SECURITY", pal, alpha=int(225 * du))
        d.rounded_rectangle((436, 852, 436 + max(24, int(175 * du)), 874), radius=6, fill=_rgba(prim, 225))


def _comp_human_development(d, pal, t, variant, idx):
    """Editorial 2D human figures & recognizable icons for Human Development Index (Education, Health,
    Employment) or University/Industry R&D patent diffusion."""
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    if variant == "research_patents_diffusion":
        # Left: University Dome; Right: Industry R&D Lab; Center: Patent Blueprint & Diffusion Pathways
        u_build = _tl_seg(t, 0.05, 0.35, _ease_expo_out)
        # University classical dome (left)
        ux, uy = 170, 520
        d.arc((ux - 64, uy - 125, ux + 64, uy - 5), 180, 360, fill=_rgba(prim, int(225 * u_build)), width=4)
        d.chord((ux - 62, uy - 122, ux + 62, uy - 6), 180, 360, fill=_rgba(surf, int(235 * u_build)))
        for cx_c in (-42, -14, 14, 42):
            d.rectangle((ux + cx_c - 6, uy - 62, ux + cx_c + 6, uy), fill=_rgba(ink, int(225 * u_build)))
        d.rectangle((ux - 74, uy, ux + 74, uy + 14), fill=_rgba(prim, int(235 * u_build)))
        _draw_diagram_tag(d, ux, uy + 42, "UNIVERSITIES", pal, alpha=int(230 * u_build))

        # Industry Lab building (right)
        ix, iy = 550, 520
        d.rounded_rectangle((ix - 66, iy - 108, ix + 66, iy + 14), radius=8,
                            fill=_rgba(surf, int(235 * u_build)), outline=_rgba(sec, int(230 * u_build)), width=3)
        for wy in (iy - 88, iy - 52):
            for wx in (ix - 44, ix - 8, ix + 28):
                d.rectangle((wx, wy, wx + 22, wy + 22), fill=_rgba(sec, int(195 * u_build)))
        _draw_diagram_tag(d, ix, iy + 42, "INDUSTRY FIRMS", pal, alpha=int(230 * u_build), accent=True)

        # Animated joint-patent documents passing along bridge + glowing energy diffusion grid below
        p_u = _tl_seg(t, 0.25, 0.55, _ease_expo_out)
        _draw_polyline_progress(d, [(244, 465), (360, 425), (476, 465)], p_u, _rgba(sec, 235), width=4, arrow=True)
        # Patent scroll badge in center
        d.rounded_rectangle((322, 378, 398, 456), radius=8, fill=_rgba(ink, int(235 * p_u)), outline=_rgba(sec, 240), width=3)
        for ly in (398, 414, 430):
            d.line((336, ly, 384, ly), fill=_rgba(surf, int(220 * p_u)), width=3)
        # Clean energy diffusion horizon below (turbines + solar powered by open innovation)
        diff_u = _tl_seg(t, 0.45, 0.48, _ease_expo_out)
        _draw_arrow(d, 360, 465, 360, _lerp(495, 650, diff_u), _rgba(prim, int(235 * diff_u)), width=5, head=14)
        d.rectangle((0, 775, 720, 925), fill=_rgba(surf, 225))
        _draw_wind_turbine(d, 210, 780, 145, t * 7.2, pal, alpha=int(240 * diff_u))
        _draw_wind_turbine(d, 510, 780, 145, t * 7.6 + 1.2, pal, alpha=int(240 * diff_u))
        _draw_diagram_tag(d, 360, 845, "CLEAN ENERGY DIFFUSION", pal, alpha=int(230 * diff_u))
    else:
        # Human Development Index: 3 recognizable human pillars (Education, Health, Employment)
        pillars = [
            (155, "EDUCATION", prim),
            (360, "HEALTH", sec),
            (565, "EMPLOYMENT", prim),
        ]
        platform_y = 605
        tilt = 0.06 * math.sin(t * 3.2)
        # Fulcrum & balance beam showing multi-factor HDI sensitivity
        d.polygon([(360, 755), (315, 835), (405, 835)], fill=_rgba(surf, 240), outline=_rgba(prim, 225))
        lx, ly = 95, 745 - 24 * math.sin(t * 2.5)
        rx, ry = 625, 745 + 24 * math.sin(t * 2.5)
        d.line((lx, ly, rx, ry), fill=_rgba(sec, 240), width=8)
        for pi, (px, lbl, col) in enumerate(pillars):
            pu = _tl_seg(t, 0.06 + pi * 0.14, 0.36, _ease_spring)
            if pu > 0.05:
                foot_y = _lerp(platform_y + 60, platform_y, _clamp01(pu))
                _draw_human_figure(d, px, foot_y, 1.05, ink, col, arm_lift=0.35 + 0.15 * math.sin(t * 3.0 + pi), alpha=int(240 * pu))
                # Clean editorial icon above each human pillar
                iy = foot_y - 155
                if pi == 0:
                    # Graduation cap silhouette
                    d.polygon([(px, iy - 16), (px + 32, iy), (px, iy + 14), (px - 32, iy)], fill=_rgba(sec, 235), outline=_rgba(ink, 230))
                elif pi == 1:
                    # Animated heartbeat ECG pulse line
                    ecg = [(px - 36, iy), (px - 16, iy), (px - 8, iy - 22), (px + 2, iy + 18), (px + 12, iy - 10), (px + 36, iy)]
                    _draw_polyline_progress(d, ecg, _seg(t, 0.2, 0.85), _rgba(acc, 245), width=4)
                else:
                    # Briefcase icon
                    d.rounded_rectangle((px - 26, iy - 14, px + 26, iy + 18), radius=5, fill=_rgba(prim, 225), outline=_rgba(ink, 230), width=2)
                _draw_diagram_tag(d, px, foot_y + 28, lbl, pal, alpha=int(230 * pu))
        _draw_diagram_tag(d, 360, 872, "HUMAN DEVELOPMENT INDEX", pal, alpha=230, accent=True)


def _comp_seismic_earthquake(d, pal, t, variant, idx):
    """2.5D earthquake fault cutaway: tectonic stress buildup, sudden fault rupture launching P & S waves,
    P-vs-S wave mechanics, and animated seismograph triangulation."""
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    if variant == "p_vs_s_wave_mechanics":
        # Top band: P-WAVE (longitudinal compressions); Bottom band: S-WAVE (transverse shear)
        _draw_diagram_tag(d, 360, 278, "P-WAVE  ·  FAST COMPRESSIONAL", pal, alpha=235)
        for r in range(4):
            for c in range(11):
                bx = 105 + c * 51
                by = 345 + r * 42
                dx = 14 * math.sin(c * 0.85 - t * 14.0)
                col = sec if math.cos(c * 0.85 - t * 14.0) > 0.35 else prim
                d.ellipse((bx + dx - 7, by - 7, bx + dx + 7, by + 7), fill=_rgba(col, 235), outline=_rgba(ink, 170))
        _draw_arrow(d, 130, 520, 590, 520, _rgba(prim, 230), width=4, head=13)

        _draw_diagram_tag(d, 360, 595, "S-WAVE  ·  TRANSVERSE SHEAR", pal, alpha=235, accent=True)
        for r in range(4):
            for c in range(11):
                bx = 105 + c * 51
                by = 665 + r * 44
                dy = 22 * math.sin(c * 0.72 - t * 9.0)
                d.ellipse((bx - 7, by + dy - 7, bx + 7, by + dy + 7), fill=_rgba(acc, 235), outline=_rgba(ink, 180))
        _draw_arrow(d, 130, 855, 590, 855, _rgba(acc, 230), width=4, head=13)

    elif variant == "seismograph_epicenter":
        # Top: live rotating seismograph paper drum tracing P-wave onset -> large S-wave spike
        d.rounded_rectangle((66, 265, 654, 490), radius=14, fill=_rgba(pal["bg_top"], 235), outline=_rgba(prim, 210), width=3)
        d.line((88, 378, 632, 378), fill=_rgba(pal["grid"], 140), width=2)
        pts = []
        n_pts = 90
        for k in range(n_pts):
            u = k / float(n_pts - 1)
            x = _lerp(92, 628, u)
            if u < 0.22:
                amp = 3.0
            elif u < 0.50:
                amp = 22.0 * math.exp(-((u - 0.30) * 4.5) ** 2) + 8.0
            else:
                amp = 74.0 * math.exp(-max(0.0, u - 0.56) * 3.8)
            y = 378 + amp * math.sin(u * 95.0)
            pts.append((x, y))
        tip = _draw_polyline_progress(d, pts, _seg(t, 0.04, 0.92), _rgba(sec, 245), width=3)
        if tip:
            _draw_glow_dot(d, tip[0], tip[1], 7, acc)
        _draw_diagram_tag(d, 255, 305, "P-ARRIVAL", pal, alpha=220)
        _draw_diagram_tag(d, 465, 305, "S-ARRIVAL", pal, alpha=230, accent=True)

        # Bottom: Triangulation circles locking onto epicenter over stylized map
        _draw_world_map(d, pal, (56, 540, 664, 895), alpha=185)
        epi = (370, 710)
        stations = [(215, 645), (510, 630), (355, 835)]
        tri_u = _tl_seg(t, 0.22, 0.62, _ease_expo_out)
        for st in stations:
            rad = math.hypot(epi[0] - st[0], epi[1] - st[1]) * tri_u
            d.ellipse((st[0] - rad, st[1] - rad, st[0] + rad, st[1] + rad), outline=_rgba(prim, 195), width=3)
            _draw_glow_dot(d, st[0], st[1], 6, prim)
        if tri_u > 0.78:
            _draw_glow_dot(d, epi[0], epi[1], 12, acc)
            _draw_diagram_tag(d, epi[0], epi[1] - 34, "EPICENTER", pal, alpha=240, accent=True)
    else:
        # 2.5D Tectonic Fault Cutaway with surface buildings, locked plates, elastic snap & radiating P/S waves!
        surface_y = 485
        rupture = _tl_seg(t, 0.28, 0.22, _ease_spring) if variant == "fault_rupture_waves" else 0.0
        slip = 26 * rupture
        shake = 14 * math.sin(t * 36.0) * math.exp(-max(0.0, t - 0.35) * 4.2) if (variant == "fault_rupture_waves" and t > 0.30) else 0.0
        # Left rock block (hanging wall) & Right rock block (footwall) separated by angled fault plane
        left_poly = [(0, surface_y - slip * 0.4), (395, surface_y - slip * 0.4), (275, 910), (0, 910)]
        right_poly = [(395, surface_y + slip * 0.4), (720, surface_y + slip * 0.4), (720, 910), (275, 910)]
        d.polygon(left_poly, fill=_rgba(surf, 238), outline=_rgba(prim, 195))
        d.polygon(right_poly, fill=_rgba("#2a2228", 242), outline=_rgba(sec, 195))
        # Glowing angled fault fracture line
        d.line((395, surface_y - slip * 0.4, 275, 910), fill=_rgba(acc, 245), width=6)
        # Opposing tectonic stress arrows pushing along fault
        _draw_arrow(d, 120, 675, 255, 675, _rgba(acc, 235), width=6, head=15)
        _draw_arrow(d, 600, 675, 465, 675, _rgba(acc, 235), width=6, head=15)
        # Surface town buildings visibly oscillating when seismic waves hit!
        for bx, bw, bh in ((130, 56, 95), (215, 64, 125), (465, 58, 110), (545, 52, 85)):
            by_b = surface_y + (-slip * 0.4 if bx < 360 else slip * 0.4)
            sway = shake * (bh / 110.0)
            d.polygon([
                (bx, by_b), (bx + bw, by_b),
                (bx + bw + sway, by_b - bh), (bx + sway, by_b - bh),
            ], fill=_rgba("#1a2430", 245), outline=_rgba(ink, 210))
            d.rectangle((bx + 14 + sway * 0.5, by_b - bh + 20, bx + 28 + sway * 0.5, by_b - bh + 36), fill=_rgba(sec, 225))
        # Hypocenter rupture & expanding P-wave (fast cyan) + S-wave (larger coral) rings!
        hypo = (338, 690)
        _draw_glow_dot(d, hypo[0], hypo[1], 14, acc)
        if variant == "fault_rupture_waves" and t > 0.26:
            wu = _seg(t, 0.26, 0.98)
            for ring_k in range(3):
                pr = ((wu * 1.45 + ring_k * 0.24) % 1.0) * 410
                d.ellipse((hypo[0] - pr, hypo[1] - pr, hypo[0] + pr, hypo[1] + pr),
                          outline=_rgba(prim, int(225 * (1.0 - pr / 420.0))), width=4)
            sr = max(10.0, wu * 290)
            d.ellipse((hypo[0] - sr, hypo[1] - sr, hypo[0] + sr, hypo[1] + sr),
                      outline=_rgba(acc, int(235 * (1.0 - wu * 0.5))), width=7)
            _draw_diagram_tag(d, 165, 315, "P-WAVES (FAST)", pal, alpha=225)
            _draw_diagram_tag(d, 555, 315, "S-WAVES (SHEAR)", pal, alpha=230, accent=True)
        else:
            _draw_diagram_tag(d, 360, 315, "LOCKED TECTONIC FAULT", pal, alpha=230, accent=True)


def _comp_universal_concept(d, pal, t, variant, idx):
    """Adaptive 5-variant editorial fallback for unseen subjects — NEVER repeats one diamond of circles."""
    prim, sec, acc, surf, ink = pal["primary"], pal["secondary"], pal["accent"], pal["surface"], pal["ink"]
    if variant == "human_context_scene":
        # Grounded editorial scene: human observer beside animated focal mechanism frame
        ground_y = 775
        d.rectangle((0, ground_y, 720, 930), fill=_rgba(surf, 210))
        d.line((0, ground_y, 720, ground_y), fill=_rgba(prim, 210), width=3)
        _draw_human_figure(d, 175, ground_y, 1.15, ink, prim, arm_lift=0.35 + 0.15 * math.sin(t * 3.0))
        # Animated subject spotlight lens & rising vector bars on right
        su = _tl_seg(t, 0.10, 0.55, _ease_expo_out)
        d.rounded_rectangle((310, 340, 645, 710), radius=18, fill=_rgba(pal["bg_top"], 200), outline=_rgba(sec, int(225 * su)), width=3)
        for bi in range(4):
            bu = _tl_seg(t, 0.16 + bi * 0.12, 0.35, _ease_spring)
            bh = max(16, int((90 + bi * 55) * bu))
            bx = 355 + bi * 66
            d.rounded_rectangle((bx, 665 - bh, bx + 42, 665), radius=8,
                                fill=_rgba(prim if bi % 2 == 0 else sec, 225))
    elif variant == "before_after_split":
        # Animated left-vs-right transformation split
        split_x = int(_lerp(280, 360, _ease_in_out(t)))
        d.rectangle((48, 285, split_x - 10, 820), fill=_rgba(surf, 195), outline=_rgba(acc, 200), width=3)
        d.rectangle((split_x + 10, 285, 672, 820), fill=_rgba(pal["bg_bot"], 215), outline=_rgba(prim, 220), width=3)
        # Left declining waveform vs Right rising ordered trajectory
        l_pts = [(80 + k * 22, 540 + 48 * math.sin(k * 0.9 + t * 5.0)) for k in range(11)]
        r_pts = [(split_x + 35 + k * 24, _lerp(700, 390, k / 10.0)) for k in range(11)]
        d.line(l_pts, fill=_rgba(acc, 230), width=4)
        _draw_polyline_progress(d, r_pts, _tl_seg(t, 0.12, 0.72, _ease_expo_out), _rgba(prim, 245), width=5, arrow=True)
    elif variant == "timeline_evolution":
        # Horizontal-to-vertical editorial milestone ribbon progressing smoothly
        spine = [(140, 310), (560, 465), (170, 635), (565, 800)]
        prog = _tl_seg(t, 0.05, 0.85, _ease_expo_out)
        tip = _draw_polyline_progress(d, spine, prog, _rgba(prim, 235), width=6, arrow=True)
        for mi, (mx, my) in enumerate(spine):
            mu = _tl_seg(t, mi * 0.18, 0.28, _ease_spring)
            if mu > 0.05:
                r = 22 * mu
                d.ellipse((mx - r, my - r, mx + r, my + r), fill=_rgba(surf, 240), outline=_rgba(sec, 240), width=4)
                _draw_glow_dot(d, mx, my, 7 * mu, sec)
        if tip:
            _draw_glow_dot(d, tip[0], tip[1], 8, sec)
    elif variant == "scale_zoom_synthesis":
        # Concentric nested scale cutaway zooming smoothly outward/inward
        cx, cy = 360, 560
        for ki in range(4):
            ku = _tl_seg(t, ki * 0.12, 0.45, _ease_expo_out)
            rad = (68 + ki * 72) * (0.85 + 0.18 * ku)
            d.ellipse((cx - rad, cy - rad, cx + rad, cy + rad),
                      outline=_rgba(prim if ki % 2 == 0 else sec, int(215 - ki * 30)), width=4)
        _draw_glow_dot(d, cx, cy, 18, sec)
    else:
        # Layered cause-effect vertical flow cutaway (3 progressive stacked chambers)
        for ci in range(3):
            cu = _tl_seg(t, ci * 0.18, 0.38, _ease_spring)
            y0 = 285 + ci * 195
            w = max(80, int(520 * cu))
            d.rounded_rectangle((360 - w // 2, y0, 360 + w // 2, y0 + 125), radius=16,
                                fill=_rgba(surf, 225), outline=_rgba(prim if ci != 1 else sec, 235), width=3)
            if ci < 2 and cu > 0.5:
                _draw_arrow(d, 360, y0 + 128, 360, y0 + 188, _rgba(sec, 235), width=5, head=13)


def _make_scientific_compositor(obj_id: str):
    """Wrap an animated scientific_visuals module as a full-screen Water compositor."""
    def _comp(d: ImageDraw.ImageDraw, pal: dict, t: float, variant: str, idx: int):
        from production.water import scientific_visuals
        scientific_visuals.draw_extended_scientific_object(d, obj_id, 360, 540, 1.32, pal, t)
    return _comp


def _make_illustrated_compositor(obj_id: str, env_id: str):
    """Wrap a rich illustrated asset + environment pair for Water legacy/story fallback paths."""
    def _comp(d: ImageDraw.ImageDraw, pal: dict, t: float, variant: str, idx: int):
        from production.water import illustrated_assets
        illustrated_assets.draw_illustrated_environment(d, env_id, pal, 560, t)
        if not illustrated_assets.draw_illustrated_industrial_object(d, obj_id, pal, t, variant):
            illustrated_assets.draw_illustrated_scientific_object(d, obj_id, pal, t, variant)
    return _comp


_STORY_COMPOSITORS = {
    "offshore_platform": _make_illustrated_compositor("offshore_platform", "offshore_ocean_day"),
    "drilling_rig_operation": _make_illustrated_compositor("drilling_rig_operation", "subsurface_geology_cutaway"),
    "fpso_vessel": _make_illustrated_compositor("fpso_vessel", "offshore_ocean_day"),
    "subsea_wellhead_tree": _make_illustrated_compositor("subsea_wellhead_tree", "offshore_ocean_day"),
    "subsea_pipeline_flow": _make_illustrated_compositor("subsea_pipeline_flow", "offshore_ocean_day"),
    "oil_gas_separator": _make_illustrated_compositor("oil_gas_separator", "onshore_facility_day"),
    "petroleum_reservoir_cutaway": _make_illustrated_compositor("petroleum_reservoir_cutaway", "subsurface_geology_cutaway"),
    "reservoir_porous_rock_macro": _make_illustrated_compositor("reservoir_porous_rock_macro", "subsurface_geology_cutaway"),
    "illustrated_earth_satellite_orbit": _make_illustrated_compositor("illustrated_earth_satellite_orbit", "deep_space_earth_horizon"),
    "satellite_closeup_hardware": _make_illustrated_compositor("satellite_closeup_hardware", "deep_space_earth_horizon"),
    "orbital_swing_physics_analogy": _make_illustrated_compositor("orbital_swing_physics_analogy", "deep_space_earth_horizon"),
    "fossil_underground_reserves": _comp_fossil_underground,
    "renewable_wind_solar_grid": _comp_renewable_wind_solar,
    "global_resource_map": _comp_global_resource_map,
    "human_development_index": _comp_human_development,
    "seismic_earthquake_fault": _comp_seismic_earthquake,
    "chip_circuit_zoom": _comp_chip_circuit,
    "crystal_lattice_doping": _comp_crystal_lattice,
    "mosfet_cross_section": _comp_mosfet,
    "battery_electrochem": _comp_battery_electrochem,
    "brain_sleep_architecture": _comp_brain_sleep,
    "stress_hormone_regulation": _comp_stress_hormone,
    "memory_conflict_graph": _comp_memory_conflict,
    "layered_road_engineering": _comp_layered_road,
    "geographic_route_map": _comp_geographic_map,
    "tectonic_subduction_slab": _comp_tectonic_slab,
    "optical_refraction_rays": _comp_optical_refraction,
    "rayleigh_scattering_atmosphere": _comp_rayleigh_scattering,
    "acoustic_wave_medium": _comp_acoustic_wave,
    "magnetosphere_aurora": _comp_magnetosphere_aurora,
    "hydrologic_cycle_flow": _comp_hydrologic_cycle,
    "orbital_planetary_system": _make_scientific_compositor("orbital_planetary_system"),
    "gravity_spacetime_well": _make_scientific_compositor("gravity_spacetime_well"),
    "black_hole_accretion": _make_scientific_compositor("black_hole_accretion"),
    "force_vector_dynamics": _make_scientific_compositor("force_vector_dynamics"),
    "electromagnetic_wave_field": _make_scientific_compositor("electromagnetic_wave_field"),
    "energy_flow_grid": _make_scientific_compositor("energy_flow_grid"),
    "dna_double_helix": _make_scientific_compositor("dna_double_helix"),
    "cellular_mitosis_membrane": _make_scientific_compositor("cellular_mitosis_membrane"),
    "molecular_reaction_chain": _make_scientific_compositor("molecular_reaction_chain"),
    "cinematic_era_timeline": _make_scientific_compositor("cinematic_era_timeline"),
    "optical_fiber_waveguide": _make_scientific_compositor("optical_fiber_waveguide"),
    "feedback_loop_equilibrium": _make_scientific_compositor("feedback_loop_equilibrium"),
    "universal_concept_flow": _comp_universal_concept,
}


_SUBTITLE_OVERLAY_CACHE: dict[tuple[tuple[str, ...], str, str], Image.Image] = {}
_WORDMARK_CACHE: dict[str, Image.Image] = {}


def _get_wordmark_overlay(ink_hex: str) -> Image.Image:
    key = str(ink_hex or "#f5efe1")
    cached = _WORDMARK_CACHE.get(key)
    if cached is not None:
        return cached
    ov = Image.new("RGBA", (720, 1280), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    wm_font = _story_font("DejaVuSans-Bold.ttf", 14)
    d.text((34, 34), "TERRAMIND", font=wm_font, fill=_rgba(key, 84))
    if len(_WORDMARK_CACHE) > 32:
        _WORDMARK_CACHE.clear()
    _WORDMARK_CACHE[key] = ov
    return ov


def _get_subtitle_overlay(
    safe_lines: list[str],
    emph_target: str,
    secondary_hex: str,
) -> Image.Image:
    """Render & cache one subtitle cue (soft Gaussian feathered scrim + crisp accented text).

    Eliminates ~96% of redundant full-frame GaussianBlur(10) calls across 24 fps frames
    while producing 100% pixel-identical output to per-frame rendering.
    """
    key = (tuple(safe_lines), emph_target, str(secondary_hex or "#ffc96d"))
    cached = _SUBTITLE_OVERLAY_CACHE.get(key)
    if cached is not None:
        return cached

    ov = Image.new("RGBA", (720, 1280), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    s_font = _story_font("DejaVuSans-Bold.ttf", 31)
    accent_col = _rgba(secondary_hex or "#ffc96d", 252)
    ink_col = (248, 250, 252, 252)

    max_w = max(d.textlength(ln, font=s_font) for ln in safe_lines)
    line_h = 42
    total_h = len(safe_lines) * line_h
    box_cy = 1118
    scrim = Image.new("RGBA", (720, 1280), (0, 0, 0, 0))
    sd = ImageDraw.Draw(scrim)
    sd.rounded_rectangle(
        (
            max(28, int(360 - max_w / 2 - 28)),
            int(box_cy - total_h / 2 - 14),
            min(692, int(360 + max_w / 2 + 28)),
            int(box_cy + total_h / 2 + 14),
        ),
        radius=22,
        fill=(4, 10, 16, 86),
    )
    scrim = scrim.filter(ImageFilter.GaussianBlur(radius=10))
    ov = Image.alpha_composite(ov, scrim)
    d = ImageDraw.Draw(ov)

    sy = int(box_cy - total_h / 2) + 2
    highlighted = False
    for ln in safe_lines:
        lw = d.textlength(ln, font=s_font)
        cx_w = (720 - lw) / 2
        words = ln.split(" ")
        for wi, word in enumerate(words):
            token = word if wi == len(words) - 1 else (word + " ")
            clean_w = word.strip(".,!?;:\"'()[]{}").lower()
            is_emph = (not highlighted and bool(emph_target) and clean_w == emph_target)
            if is_emph:
                highlighted = True
            for ox, oy in ((-1, 2), (2, 2), (0, 3)):
                d.text((cx_w + ox, sy + oy), token, font=s_font, fill=(2, 6, 12, 205))
            d.text((cx_w, sy), token, font=s_font, fill=accent_col if is_emph else ink_col)
            cx_w += d.textlength(token, font=s_font)
        sy += line_h

    if len(_SUBTITLE_OVERLAY_CACHE) >= 256:
        _SUBTITLE_OVERLAY_CACHE.clear()
    _SUBTITLE_OVERLAY_CACHE[key] = ov
    return ov


def _apply_clean_overlays(
    im: Image.Image,
    episode: dict,
    scene: dict,
    scene_idx: int,
    local_s: float,
    global_s: float,
    palette: dict,
    *,
    shot: dict | None = None,
    shot_t: float = 0.5,
) -> Image.Image:
    """Enforce the strict Clean MP4 Presentation Contract with Kinetic Typography:
    1. Subtle unobtrusive TerraMind wordmark (top-left, low opacity).
    2. Kinetic opening topic title ONLY during opening (~0.15s - 2.75s of scene 1):
       staggered word expo.out arrival, Cyan->Gold accent rule, clean power3.in exit.
    3. Subtle narration-anchored kinetic callout (animated count-up metric or key term)
       strictly in upper safe zone (y: 92-172), suppressed during opening title.
    4. Clean, mobile-readable 2-line narration-synchronized subtitles in lower safe zone
       with soft feathered shadow scrim (cached per cue, lossless) + selective word accent.
    ZERO forbidden production labels, cards, HUDs, progress bars, headers, or footers.
    """
    from production.water import kinetic_text
    base_rgba = im.convert("RGBA")
    # 1. Subtle unobtrusive TerraMind wordmark (cached)
    out = Image.alpha_composite(base_rgba, _get_wordmark_overlay(palette.get("ink", "#F8FAFC")))

    # 2. Kinetic Opening Title ONLY at the beginning of Scene 1 (disappears cleanly after 2.75s)
    if scene_idx == 0 and 0.15 <= local_s <= 2.75:
        from production.water.episode import format_opening_title
        raw_title = str(episode.get("topic") or episode.get("script_title") or "").strip()
        topic_title = format_opening_title(raw_title)
        out = kinetic_text.render_kinetic_opening_title(out, topic_title, local_s, palette)

    # 3. Subtle kinetic scientific callout / metric count-up (suppressed during opening title
    #    and on full-bleed Illustrated Atlas shots that already carry bespoke editorial typography)
    if isinstance(shot, dict):
        _rname_ov = str(shot.get("shot_renderer") or "")
        _is_atlas_editorial = _rname_ov.startswith(("bolt_", "wc_", "sat_0", "atlas_universal", "semantic:"))
        if not _is_atlas_editorial:
            out = kinetic_text.render_kinetic_shot_callout(
                out,
                shot,
                shot_t,
                palette,
                suppress_opening=(scene_idx == 0 and local_s < 2.95),
            )

    # 4. Clean narration-synchronized subtitles in lower safe zone (cached per cue, zero quality loss)
    cues = ((scene.get("timing") or {}).get("subtitle_cues")) if isinstance(scene, dict) else None
    active_cue = None
    if isinstance(cues, list) and cues:
        for cue in cues:
            if float(cue.get("start_seconds", 0)) <= global_s <= float(cue.get("end_seconds", 0)):
                active_cue = cue
                break
        if active_cue is None:
            for cue in cues:
                if global_s <= float(cue.get("end_seconds", 0)) + 0.12:
                    active_cue = cue
                    break
    if isinstance(active_cue, dict) and active_cue.get("lines"):
        safe_lines = [str(ln).strip() for ln in active_cue["lines"][:2] if str(ln).strip()]
        if safe_lines:
            emph_target = str(active_cue.get("emphasis_word") or "").strip().lower()
            sub_ov = _get_subtitle_overlay(safe_lines, emph_target, palette.get("gold") or palette.get("secondary", "#F5B942"))
            # Shift caption overlay slightly left when bottom-right presenter is visible so
            # wide 2-line captions never crowd or overlap presenter Aria.
            _has_pres = isinstance(shot, dict) and bool(
                ((shot.get("scene_graph") or {}).get("presenter") or {}).get("visible")
            )
            if _has_pres:
                shifted = Image.new("RGBA", sub_ov.size, (0, 0, 0, 0))
                shifted.paste(sub_ov, (-44, 0))
                out = Image.alpha_composite(out, shifted)
            else:
                out = Image.alpha_composite(out, sub_ov)

    return out.convert("RGB")


def _blend_transition(prev_im: Image.Image, cur_im: Image.Image, alpha: float,
                      kind: str, accent_hex: str, *, palette: dict | None = None) -> Image.Image:
    """Narrative-driven visual transitions via unified transition_engine."""
    from production.water import transition_engine
    pal = palette if isinstance(palette, dict) else {}
    return transition_engine.render_transition_frame(
        prev_im,
        cur_im,
        alpha,
        kind,
        accent_hex=str(accent_hex or pal.get("primary") or "#22D3EE"),
        purple_hex=str(pal.get("purple") or pal.get("accent") or "#9D7BFF"),
        gold_hex=str(pal.get("gold") or pal.get("secondary") or "#F5B942"),
        dark_hex=str(pal.get("bg_top") or "#070E20"),
    )


def _resolve_shot_at_local_frame(shots: list[dict], k: int) -> tuple[int, dict, int, int]:
    """Map local scene frame index `k` -> `(shot_idx, shot_dict, shot_local_k, shot_frames)`."""
    acc = 0
    for idx, sh in enumerate(shots):
        sf = max(1, int(sh.get("frames") or 24))
        if k < acc + sf or idx == len(shots) - 1:
            return idx, sh, max(0, min(sf - 1, k - acc)), sf
        acc += sf
    last = shots[-1]
    sf = max(1, int(last.get("frames") or 24))
    return len(shots) - 1, last, sf - 1, sf


def _draw_midground_parallax_plane(
    d: ImageDraw.ImageDraw,
    palette: dict,
    t: float,
    seed: int,
    *,
    shot: dict | None = None,
) -> None:
    """Plane 1: Subject-aware midground depth accents (atmospheric motes on illustrated scenes;
    calibration reticle ONLY on explicit scientific diagram HUD scenes)."""
    cyan = palette.get("primary", "#22D3EE")
    purple = palette.get("purple") or palette.get("accent", "#9D7BFF")
    gold = palette.get("gold") or palette.get("secondary", "#F5B942")
    ink = palette.get("ink", "#F8FAFC")

    backend_info = (shot or {}).get("render_backend") if isinstance(shot, dict) else None
    active_backend = str((backend_info or {}).get("active_backend") or "")
    rname = str((shot or {}).get("shot_renderer") or "")
    is_atlas_fullbleed = (
        active_backend == "illustrated_atlas_2d"
        or rname.startswith(("bolt_", "wc_", "sat_0", "atlas_universal"))
    )
    if is_atlas_fullbleed:
        # Full-bleed Illustrated Atlas scenes own their complete bathymetric/atmospheric
        # composition (matching V2.1-Follow-the-Bolt); never stamp CAD rings or dots on top.
        return

    is_illustrated = (
        active_backend in ("illustrated_cartoon_2d", "rough_sketch_2d")
        or rname.startswith(("offshore_", "res_", "sat_", "eq_", "rome_", "semi_", "composed:"))
    )

    if is_illustrated:
        # Subtle midground depth motes/stardust — never impose dark CAD rings onto cartoon illustrations
        for k in range(10):
            px = 68.0 + _hash01(seed, k, 21) * 584.0
            py = 240.0 + ((_hash01(seed, k, 22) * 680.0 - t * 24.0) % 680.0)
            pr = 2.0 + _hash01(seed, k, 23) * 2.2
            col = cyan if k % 3 == 0 else (gold if k % 3 == 1 else ink)
            d.ellipse((px - pr, py - pr, px + pr, py + pr), fill=_rgba(col, 85))
        return

    cx, cy = 360.0, 560.0
    # Architectural vertical calibration rails & rhythmic scientific tick marks (diagram-only mode)
    d.line((58, 250, 58, 890), fill=_rgba(cyan, 118), width=2)
    d.line((662, 250, 662, 890), fill=_rgba(purple, 118), width=2)
    for idx_t, ty in enumerate(range(270, 885, 48)):
        tlen = 16 if idx_t % 2 == 0 else 9
        d.line((58, ty, 58 + tlen, ty), fill=_rgba(cyan if idx_t % 2 == 0 else ink, 145), width=2)
        d.line((662 - tlen, ty, 662, ty), fill=_rgba(purple if idx_t % 2 == 0 else ink, 145), width=2)
    for idx, rad in enumerate((175, 265, 355)):
        col = cyan if idx % 2 == 0 else purple
        d.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), outline=_rgba(col, 110 if idx < 2 else 82), width=2)
    for rx, ry in ((112, 330), (608, 330), (112, 845), (608, 845)):
        d.line((rx - 10, ry, rx + 10, ry), fill=_rgba(gold, 150), width=2)
        d.line((rx, ry - 10, rx, ry + 10), fill=_rgba(gold, 150), width=2)
    for k in range(14):
        px = 78.0 + _hash01(seed, k, 21) * 564.0
        py = 260.0 + ((_hash01(seed, k, 22) * 620.0 - t * 32.0) % 620.0)
        pr = 2.6 + _hash01(seed, k, 23) * 2.8
        col = cyan if k % 3 == 0 else (purple if k % 3 == 1 else gold)
        d.ellipse((px - pr, py - pr, px + pr, py + pr), fill=_rgba(col, 155))


def _render_cinematic_shot_frame(
    backdrop: Image.Image,
    episode: dict,
    scene: dict,
    scene_idx: int,
    shot: dict,
    shot_t: float,
    local_s: float,
    global_s: float,
) -> Image.Image:
    """Render one Water 5.0 3-Plane + GPU-Postprocessed Rich Illustrated frame."""
    from production.water import camera_engine, cinematic_2d, gpu_backend

    palette = episode.get("palette") or _default_palette()
    vp = (scene.get("visual_plan") or {}) if isinstance(scene, dict) else {}
    cam_plan = shot.get("camera") or vp.get("camera") or {
        "zoom_start": 1.02, "zoom_end": 1.14, "pan_x_start": 0.0, "pan_x_end": 0.0,
        "easing": "ease_in_out_quart",
    }
    st = _clamp01(shot_t)
    z_cam, px_cam, py_cam = camera_engine.sample_camera(cam_plan, st)

    # Plane 0: Far adaptive atmospheric backdrop (0.46x parallax depth)
    frame = _camera_view(backdrop, cam_plan, st, depth_ratio=0.46).convert("RGBA")

    # Plane 1 + Plane 2: Vector-transformed midground & crisp focal illustrated layer
    fg = Image.new("RGBA", frame.size, (0, 0, 0, 0))
    raw_fd = ImageDraw.Draw(fg)
    W, H = fg.size

    z_mid = 1.0 + (z_cam - 1.0) * 0.24
    mid_draw = camera_engine.CameraVectorDraw(
        raw_fd,
        zoom=z_mid,
        dx=-px_cam * W * 0.14,
        dy=-py_cam * H * 0.09,
    )
    shot_seed = max(1, int(shot.get("global_shot_number", scene_idx + 1)))

    z_fg = 1.0 + (z_cam - 1.0) * 0.36
    # Ensure slight overscan zoom >= 1.045 when camera pans horizontally/vertically so full-bleed
    # illustrated scenes never reveal a 1px edge border on pan!
    if abs(px_cam) > 0.005 or abs(py_cam) > 0.005:
        z_fg = max(z_fg, 1.06)
    # Purposeful composition-type camera framing for Atlas-native shots (reduces visual
    # monotony across consecutive sub-shots without moving stationary objects).
    _comp_t = str((shot.get("scene_graph") or {}).get("composition_type") or "")
    _comp_zoom_mult, _comp_dx_off, _comp_dy_off = {
        "wide_establishing": (1.00, 0.0, 0.0),
        "environmental_perspective": (1.06, -18.0, 8.0),
        "medium_subject": (1.14, 16.0, -10.0),
        "macro_detail": (1.24, -22.0, -18.0),
        "cross_sectional_cutaway": (1.16, 0.0, 22.0),
        "structural_detail": (1.20, 24.0, -8.0),
        "side_view": (1.10, -26.0 * (st - 0.5), 0.0),
        "tracking_shot": (1.14, 0.0, -28.0 * (st - 0.5)),
        "overhead_view": (1.08, 0.0, -16.0),
        "full_scene_synthesis": (1.00, 0.0, 0.0),
    }.get(_comp_t, (1.00, 0.0, 0.0))
    vec_fd = camera_engine.CameraVectorDraw(
        raw_fd,
        zoom=z_fg * _comp_zoom_mult,
        dx=-px_cam * W * 0.22 + _comp_dx_off,
        dy=-py_cam * H * 0.12 + _comp_dy_off,
    )

    rname = str(shot.get("shot_renderer") or "")
    if rname.startswith("semantic:") and isinstance(shot.get("scene_graph"), dict):
        from production.water.semantic import pipeline_bridge as _sem_bridge
        # Opening episode title owns the upper header safe zone during Scene 1 opening window
        _opening_owns_header = (scene_idx == 0 and local_s < 4.5)
        sem_im = _sem_bridge.render_scene_graph_dict(
            shot["scene_graph"],
            palette,
            st,
            width=W,
            height=H,
            shot_idx=max(0, shot_seed - 1),
            suppress_editorial_header=_opening_owns_header,
        )
        fg.alpha_composite(sem_im)
    elif rname.startswith("legacy:"):
        parts = rname.split(":")
        comp_name = str(
            shot.get("legacy_composition")
            or (parts[1] if len(parts) > 1 else "")
            or vp.get("composition")
            or "universal_concept_flow"
        )
        var_name = str(
            shot.get("legacy_variant")
            or (parts[2] if len(parts) > 2 else "")
            or vp.get("variant")
            or "establishing"
        )
        comp_fn = _STORY_COMPOSITORS.get(comp_name, _comp_universal_concept)
        comp_fn(vec_fd, palette, st, var_name, max(0, shot_seed - 1))
        _draw_midground_parallax_plane(mid_draw, palette, st, shot_seed, shot=shot)
    else:
        cinematic_2d.render_cinematic_shot(
            vec_fd, shot, palette, st, max(0, shot_seed - 1),
        )
        _draw_midground_parallax_plane(mid_draw, palette, st, shot_seed, shot=shot)

    composed = Image.alpha_composite(frame, fg).convert("RGB")
    lighting_mood = str(shot.get("lighting_preset") or palette.get("lighting_mood") or "offshore_daylight")
    composed, _gfx_backend = gpu_backend.postprocess_frame(composed, mood=lighting_mood, t=st)
    # Plane 3: Clean Crisp Kinetic Typography & Cached Subtitles Overlay (applied AFTER GPU lighting)
    return _apply_clean_overlays(
        composed, episode, scene, scene_idx, local_s, global_s, palette,
        shot=shot, shot_t=st,
    )


def _render_story_frame(
    backdrop: Image.Image,
    episode: dict,
    scene: dict,
    scene_idx: int,
    t: float,
    local_s: float,
    global_s: float,
    *,
    local_frame: int | None = None,
    total_scene_frames: int | None = None,
) -> Image.Image:
    """Render one clean full-screen 720x1280 2D storytelling frame (Water 4.0 multi-shot or 3.5 fallback)."""
    vp = (scene.get("visual_plan") or {}) if isinstance(scene, dict) else {}
    shots = vp.get("shots")
    if isinstance(shots, list) and shots:
        tot_f = total_scene_frames or sum(max(1, int(s.get("frames") or 24)) for s in shots)
        k = local_frame if local_frame is not None else int(round(_clamp01(t) * max(1, tot_f - 1)))
        _sh_i, shot, sh_k, sh_f = _resolve_shot_at_local_frame(shots, k)
        return _render_cinematic_shot_frame(
            backdrop, episode, scene, scene_idx, shot, sh_k / max(1, sh_f - 1), local_s, global_s,
        )

    from production.water import camera_engine
    palette = episode.get("palette") or _default_palette()
    composition = str(vp.get("composition") or "universal_concept_flow")
    variant = str(vp.get("variant") or "establishing")
    cam_plan = vp.get("camera") or {"zoom_start": 1.02, "zoom_end": 1.14, "pan_x_start": 0.0, "pan_x_end": 0.0}

    z_cam, px_cam, py_cam = camera_engine.sample_camera(cam_plan, t)
    frame = _camera_view(backdrop, cam_plan, t, depth_ratio=0.50).convert("RGBA")
    fg = Image.new("RGBA", frame.size, (0, 0, 0, 0))
    raw_fd = ImageDraw.Draw(fg)
    W, H = fg.size
    z_fg = 1.0 + (z_cam - 1.0) * 0.36
    vec_fd = camera_engine.CameraVectorDraw(
        raw_fd,
        zoom=z_fg,
        dx=-px_cam * W * 0.24,
        dy=-py_cam * H * 0.14,
    )
    comp_fn = _STORY_COMPOSITORS.get(composition, _comp_universal_concept)
    comp_fn(vec_fd, palette, _clamp01(t), variant, scene_idx)

    composed = Image.alpha_composite(frame, fg).convert("RGB")
    return _apply_clean_overlays(composed, episode, scene, scene_idx, local_s, global_s, palette)


def _decode_veo_clip_frames(veo_clip: Path, target_frames: int) -> list[Image.Image]:
    """Decode & time-conform an approved official Veo clip to exact 720x1280 @ 24fps (zero static holds)."""
    raw_probe = subprocess.check_output(
        ['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=noprint_wrappers=1:nokey=1', str(veo_clip)],
        timeout=30,
    ).decode('utf-8').strip()
    src_dur = max(0.5, float(raw_probe or 8.0))
    tgt_dur = max(0.5, target_frames / float(FPS))
    # Smoothly time-conform clip via setpts (bounded to [0.5x, 2.0x] speed) or seamless loop if longer scene
    ratio = tgt_dur / src_dur
    vf_parts = []
    if 0.5 <= ratio <= 2.0:
        vf_parts.append(f'setpts={ratio:.5f}*PTS')
    vf_parts.extend([
        'scale=720:1280:force_original_aspect_ratio=increase',
        'crop=720:1280',
        f'fps={FPS}',
    ])
    cmd = ['ffmpeg', '-nostdin', '-v', 'error']
    if ratio > 2.0:
        cmd.extend(['-stream_loop', '-1'])
    cmd.extend([
        '-i', str(veo_clip),
        '-vf', ','.join(vf_parts),
        '-frames:v', str(target_frames),
        '-f', 'rawvideo', '-pix_fmt', 'rgb24', 'pipe:1',
    ])
    raw_bytes = subprocess.check_output(cmd, timeout=180)
    frame_size = 720 * 1280 * 3
    frames: list[Image.Image] = []
    for off in range(0, len(raw_bytes) - frame_size + 1, frame_size):
        frames.append(Image.frombytes('RGB', (720, 1280), raw_bytes[off:off + frame_size]))
    if not frames:
        raise RuntimeError(f'Failed to decode frames from approved Veo clip: {veo_clip}')
    while len(frames) < target_frames:
        frames.append(frames[len(frames) % max(1, len(frames) - 1)])
    return frames[:target_frames]


def _render_story_scene_chunk(
    chunk_path,
    backdrop: Image.Image,
    episode: dict,
    scene: dict,
    scene_idx: int,
    n: int,
    start_frame: int,
    prev_frame: Image.Image | None = None,
) -> Image.Image:
    """Render one full-screen 2D Illustrated Atlas or approved Veo-clip scene chunk to intra-frame MKV."""
    chunk_path = Path(chunk_path)
    chunk_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_chunk = chunk_path.with_name(f".{chunk_path.stem}.tmp.mkv")
    cmd = [
        'ffmpeg', '-nostdin', '-v', 'error', '-y',
        '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', '720x1280', '-r', str(FPS),
        '-i', 'pipe:0',
        # Real RGB->YCbCr conversion with the BT.709 matrix + limited range
        # (swscale's untagged default is BT.601), then tag the intermediate
        # so signalling matches the actual pixel math.
        '-vf', RGB_TO_BT709_VF, *COLOR_TAG_ARGS,
        '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '14', '-g', '1',
        '-pix_fmt', 'yuv420p', '-f', 'matroska',
        str(tmp_chunk),
    ]
    vp = (scene.get("visual_plan") or {}) if isinstance(scene, dict) else {}
    shots = vp.get("shots") if isinstance(vp.get("shots"), list) and vp.get("shots") else None
    tr_kind = str(vp.get("transition_in") or "morph_dissolve")
    tr_frames = 8 if (prev_frame is not None and n > 20 and scene_idx > 0) else 0
    palette = episode.get("palette") or _default_palette()
    accent = palette.get("primary", "#74d6c8")
    last_frame = None
    prev_shot_idx = 0
    prev_shot_frame = None
    intra_tr_frames = 6

    # Hybrid Veo-First Compositing: when an approved official Veo MP4 clip exists for this scene,
    # use clean generated footage as visual base and apply deterministic TerraMind titles & subtitles!
    veo_frames: list[Image.Image] | None = None
    veo_raw = str(scene.get("veo_clip_path") or "").strip() if isinstance(scene, dict) else ""
    if veo_raw and Path(veo_raw).is_file():
        veo_frames = _decode_veo_clip_frames(Path(veo_raw), n)

    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as enc:
        try:
            for k in range(n):
                t = k / max(1, n - 1)
                local_s = k / float(FPS)
                global_s = (start_frame + k) / float(FPS)
                if veo_frames is not None:
                    base_fr = veo_frames[k]
                    fr = _apply_clean_overlays(
                        base_fr, episode, scene, scene_idx, local_s, global_s, palette,
                        shot=(shots[0] if shots else None), shot_t=t,
                    )
                elif shots:
                    sh_idx, shot, sh_k, sh_f = _resolve_shot_at_local_frame(shots, k)
                    if sh_idx != prev_shot_idx:
                        prev_shot_frame = last_frame
                        prev_shot_idx = sh_idx
                    fr = _render_cinematic_shot_frame(
                        backdrop, episode, scene, scene_idx, shot,
                        sh_k / max(1, sh_f - 1), local_s, global_s,
                    )
                    if sh_idx > 0 and sh_k < intra_tr_frames and prev_shot_frame is not None and sh_f > 14:
                        alpha = (sh_k + 1) / float(intra_tr_frames + 1)
                        fr = _blend_transition(
                            prev_shot_frame, fr, alpha,
                            str(shot.get("transition_in") or "zoom_through"), accent,
                            palette=palette,
                        )
                else:
                    fr = _render_story_frame(backdrop, episode, scene, scene_idx, t, local_s, global_s)
                if k < tr_frames and prev_frame is not None:
                    alpha = (k + 1) / float(tr_frames + 1)
                    fr = _blend_transition(prev_frame, fr, alpha, tr_kind, accent, palette=palette)
                last_frame = fr
                enc.stdin.write(fr.tobytes())
        finally:
            enc.stdin.close()
        if enc.wait():
            raise RuntimeError(f'Scene {scene_idx + 1} chunk encoder failed')
    tmp_chunk.replace(chunk_path)
    return last_frame


def _render_scene_chunk_worker(task: tuple) -> int:
    """Top-level picklable worker for safe multi-core parallel scene-chunk rendering."""
    (chunk_path_str, palette, comp_name, var_name, episode, raw_scene, scene_idx, n, s_start, prev_rgb) = task
    backdrop = _build_story_backdrop(palette, comp_name, var_name, scene_idx + 1)
    prev_im = Image.frombytes("RGB", (720, 1280), prev_rgb) if prev_rgb else None
    _render_story_scene_chunk(
        Path(chunk_path_str), backdrop, episode, raw_scene, scene_idx, n, s_start, prev_frame=prev_im,
    )
    return scene_idx


# ---------------------------------------------------------------------------
# Master build — one timing/encoding/QA implementation for both modes
# ---------------------------------------------------------------------------

def build(dest, episode=None):
    render_t0 = time.monotonic()
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    story = STORY if episode is None else episode
    raw_scenes = story['scenes']
    if episode is None:
        takes = [ASSETS / f'take{i + 1}.mp3' for i in range(len(raw_scenes))]
    else:
        takes = [Path(p) for p in episode['takes']]
        if len(takes) != len(raw_scenes):
            raise ValueError('Episode take count does not match scene count')
        for p in takes:
            if not p.is_file() or p.stat().st_size == 0:
                raise ValueError(f'Episode take is missing or empty: {p}')
    total = len(raw_scenes)
    parallel_workers_used = 1
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        tmp = Path(tmp)
        scenes = []
        frame = 0
        motions = []
        with wave.open(str(tmp / 'master.wav'), 'wb') as master:
            master.setparams((1, 2, 48000, 0, 'NONE', 'not compressed'))
            for i, raw_scene in enumerate(raw_scenes):
                scene_t = _scene_tuple(raw_scene)
                ff('-i', takes[i], '-ac', '1', '-ar', '48000', tmp / 'take.wav')
                with wave.open(str(tmp / 'take.wav'), 'rb') as wav:
                    pcm = wav.readframes(wav.getnframes())
                n = math.ceil(len(pcm) / 4000) + 8  # 2000 mono samples per video frame
                master.writeframes(pcm.ljust(n * 4000, b'\0'))
                scenes.append(dict(
                    scene_number=i + 1,
                    title=scene_t[0],
                    start_frame=frame,
                    frames=n,
                    duration_seconds=n / FPS,
                ))
                frame += n
                motions.append(_motion_for(i, raw_scene, episode))
        edit = VideoEditor._normalize_timeline({'timeline': []}, {'storyboard': {'scenes': scenes}})
        pre_dur = frame / FPS
        if episode is None:
            # Immutable bundled Water v1.0.0 SHA-256 fixture path only (never used for new production).
            pre_ok = pre_dur > 0.0
        else:
            from core.duration_policy import (
                HARD_DURATION_LIMIT_SECONDS as _HARD_MAX_S,
                MIN_DELIVERY_DURATION_SECONDS as _HARD_MIN_S,
            )
            dur_policy = episode.get('duration_policy') if isinstance(episode.get('duration_policy'), dict) else {}
            d_min = float(dur_policy.get('window_min_seconds', _HARD_MIN_S))
            d_max = float(dur_policy.get('hard_limit_seconds', _HARD_MAX_S))
            pre_ok = d_min <= pre_dur <= d_max
        if not pre_ok:
            raise ValueError(f'Narration outside delivery window ({pre_dur:.2f}s; must be within [{d_min if episode is not None else 60.0:.2f}s, {d_max if episode is not None else 90.0:.2f}s])')

        reused_scenes = []
        rendered_scenes = []

        if episode is None:
            # Water v1.0.0 fixture path — unchanged single-pipe encode.
            cmd = [
                'ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
                '-s', '720x1280', '-r', '24', '-i', 'pipe:0', '-i', str(tmp / 'master.wav'),
                '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p',
                '-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart', str(tmp / 'film.mp4'),
            ]
            with subprocess.Popen(cmd, stdin=subprocess.PIPE) as enc:
                try:
                    for i, raw_scene in enumerate(raw_scenes):
                        s = scenes[i]
                        n = s['frames']
                        base = plate(i, raw_scene, episode)
                        for k in range(n):
                            enc.stdin.write(animate(base, i, k / (n - 1), motions[i], total).tobytes())
                finally:
                    enc.stdin.close()
                if enc.wait():
                    raise RuntimeError('Encoder failed')
        else:
            # Enrich episode scenes with measured timing, sync events, subtitles & Storytelling 2.0 shots
            from production.water import episode as ep_mod
            ep_mod.attach_measured_timing(episode, scenes)
            if not isinstance(episode.get('palette'), dict):
                episode['palette'] = ep_mod.select_topic_palette(
                    str(episode.get('topic') or ''), str(episode.get('pillar') or '')
                )
            used_comps: dict[str, int] = {}
            for idx_s, rs in enumerate(raw_scenes, start=1):
                if isinstance(rs, dict) and not isinstance(rs.get('visual_plan'), dict):
                    comp, var = ep_mod._pick_composition_and_variant(
                        str(rs.get('narration') or ''), str(rs.get('visual_description') or ''),
                        str(rs.get('character_action') or ''), str(rs.get('motion') or ''),
                        str(episode.get('topic') or ''), idx_s, total, used_comps,
                    )
                    rs['visual_plan'] = {
                        'composition': comp,
                        'variant': var,
                        'camera': ep_mod._resolve_camera_plan(str(rs.get('camera') or ''), idx_s, total),
                        'transition_in': ep_mod._resolve_transition(str(rs.get('transition') or ''), idx_s, total),
                        'beats': ep_mod._build_visual_beats(str(rs.get('narration') or ''), comp, var, str(rs.get('motion') or '')),
                        'beat_count': 3,
                    }
            # Ensure Storytelling 2.0 multi-shot storyboard is always built & persisted atomically
            if not isinstance(episode.get('cinematic_storyboard'), dict):
                from production.water import cinematic_2d
                cinematic_2d.build_cinematic_shotlist(episode, scene_timing=scenes)

            # Universal Semantic Visual Production System: run semantic analysis, alignment,
            # negative-compatibility guard, and SceneGraph planning BEFORE rendering.
            from production.water.semantic import pipeline_bridge as _sem_bridge
            _sem_bridge.attach_semantic_plan_to_episode(episode, dest_dir=dest)

            # Frame-level Visual Uniqueness Engine audit & automatic redesign BEFORE encoding chunks
            uniqueness_audit = None
            if isinstance(episode.get('cinematic_storyboard'), dict) and episode['cinematic_storyboard'].get('shots'):
                from production.water import uniqueness as uniq_mod
                scene_backdrops: dict[int, Image.Image] = {}
                for si_idx, rs_obj in enumerate(raw_scenes):
                    vp_s = (rs_obj.get('visual_plan') or {}) if isinstance(rs_obj, dict) else {}
                    scene_backdrops[si_idx] = _build_story_backdrop(
                        episode['palette'],
                        str(vp_s.get('composition') or 'universal_concept_flow'),
                        str(vp_s.get('variant') or 'establishing'),
                        si_idx + 1,
                    )

                def _preview_shot(sh_dict: dict) -> Image.Image:
                    s_num = int(sh_dict.get('parent_scene_number') or sh_dict.get('scene_number') or 1)
                    s_idx = max(0, min(len(raw_scenes) - 1, s_num - 1))
                    bd = scene_backdrops[s_idx]
                    rs_ref = raw_scenes[s_idx]
                    sc_start_s = scenes[s_idx]['start_frame'] / float(FPS)
                    g_s = float(sh_dict.get('start_seconds') or sc_start_s) + float(sh_dict.get('duration_seconds') or 3.0) * 0.5
                    loc_s = max(0.0, g_s - sc_start_s)
                    return _render_cinematic_shot_frame(bd, episode, rs_ref, s_idx, sh_dict, 0.5, loc_s, g_s)

                # Preserve semantic-planned declarative shots so uniqueness redesign can NEVER
                # overwrite a validated `semantic:` SceneGraph with an unrelated generic archetype!
                _pre_semantic_shots = {
                    str(sh.get('shot_id') or ''): (
                        sh.get('shot_renderer'), sh.get('scene_graph'), sh.get('semantic_alignment'),
                        sh.get('generation_method'), sh.get('environment'), sh.get('main_subject'),
                    )
                    for sh in (episode['cinematic_storyboard'].get('shots') or [])
                    if isinstance(sh, dict) and str(sh.get('shot_renderer') or '').startswith('semantic:')
                }
                uniqueness_audit = uniq_mod.enforce_episode_uniqueness(
                    episode, render_shot_preview=_preview_shot, max_passes=3,
                )
                for sh in (episode['cinematic_storyboard'].get('shots') or []):
                    sid = str(sh.get('shot_id') or '') if isinstance(sh, dict) else ''
                    if sid in _pre_semantic_shots:
                        r_orig, sg_orig, al_orig, gm_orig, env_orig, subj_orig = _pre_semantic_shots[sid]
                        sh['shot_renderer'] = r_orig
                        sh['scene_graph'] = sg_orig
                        sh['semantic_alignment'] = al_orig
                        sh['generation_method'] = gm_orig
                        sh['environment'] = env_orig
                        sh['main_subject'] = subj_orig
                # Sync any redesigned shots back into per-scene visual_plan lists (handles deserialized episodes)
                by_shot_id = {
                    str(sh.get('shot_id') or ''): sh
                    for sh in (episode['cinematic_storyboard'].get('shots') or [])
                    if isinstance(sh, dict)
                }
                for rs_obj in raw_scenes:
                    if isinstance(rs_obj, dict) and isinstance((rs_obj.get('visual_plan') or {}).get('shots'), list):
                        rs_obj['visual_plan']['shots'] = [
                            by_shot_id.get(str(sh.get('shot_id') or ''), sh)
                            for sh in rs_obj['visual_plan']['shots']
                        ]
                write_json(dest / 'visual_uniqueness_audit.json', uniqueness_audit)

            if isinstance(episode.get('cinematic_storyboard'), dict):
                write_json(dest / 'cinematic_storyboard.json', episode['cinematic_storyboard'])
            if (dest / 'episode.json').is_file():
                write_json(dest / 'episode.json', episode)

            cache_dir = dest / 'render_cache'
            cache_dir.mkdir(parents=True, exist_ok=True)
            assets_dir = dest / asset_manager.ASSETS_DIRNAME
            assets_dir.mkdir(parents=True, exist_ok=True)

            asset_records = []
            chunk_paths = []
            series_lbl = str(episode.get('series_label') or '')
            footer_lbl = str(episode.get('footer_label') or '')
            palette = episode['palette']
            ax0, ay0 = ART_ORIGIN
            aw, ah = ART_SIZE
            art_box = (ax0, ay0, ax0 + aw, ay0 + ah)
            compositions_used = []
            transitions_used = []
            pending_tasks = []
            prev_end_rgb: bytes | None = None

            for i, raw_scene in enumerate(raw_scenes):
                s = scenes[i]
                n = s['frames']
                s_start = int(s['start_frame'])
                family = classify_motif(raw_scene)
                vp = (raw_scene.get('visual_plan') or {}) if isinstance(raw_scene, dict) else {}
                comp_name = str(vp.get('composition') or 'universal_concept_flow')
                var_name = str(vp.get('variant') or 'establishing')
                tr_name = str(vp.get('transition_in') or 'morph_dissolve')
                compositions_used.append(f'{comp_name}:{var_name}')
                transitions_used.append(tr_name)

                backdrop = _build_story_backdrop(palette, comp_name, var_name, i + 1)
                mid_k = n // 2
                mid_local_s = mid_k / float(FPS)
                mid_global_s = (s_start + mid_k) / float(FPS)
                mid_frame = _render_story_frame(
                    backdrop, episode, raw_scene, i, 0.5, mid_local_s, mid_global_s,
                    local_frame=mid_k, total_scene_frames=n,
                )

                # Persist verified per-scene visual assets atomically
                scene_id = str(raw_scene.get('scene_id') or f'scene_{i + 1:02d}')
                plate_path = asset_manager.save_image_atomic(mid_frame, assets_dir / f'{scene_id}_plate.png')
                art_path = asset_manager.save_image_atomic(mid_frame.crop(art_box), assets_dir / f'{scene_id}_art.png')
                accent_3d = f'{comp_name}:{var_name}'
                asset_records.append({
                    'asset_id': f'{scene_id}_plate',
                    'scene_id': scene_id,
                    'scene_number': i + 1,
                    'role': 'plate',
                    'abs_path': plate_path,
                    'motif_family': family,
                    'motion_directive': motions[i],
                    'accent_3d': accent_3d,
                })
                asset_records.append({
                    'asset_id': f'{scene_id}_art',
                    'scene_id': scene_id,
                    'scene_number': i + 1,
                    'role': 'art_panel',
                    'abs_path': art_path,
                    'motif_family': family,
                    'motion_directive': motions[i],
                    'accent_3d': accent_3d,
                })

                # Resumable scene-level render cache
                c_hash = _scene_cache_hash(
                    raw_scene, motions[i], n, total, series_lbl, footer_lbl,
                    start_frame=s_start, total_frames=frame,
                )
                chunk_path = cache_dir / f'{scene_id}_{c_hash}.mkv'
                reused = False
                if chunk_path.is_file() and chunk_path.stat().st_size > 0:
                    try:
                        cprobe = json.loads(subprocess.check_output(
                            ['ffprobe', '-v', 'error', '-select_streams', 'v:0',
                             '-count_frames', '-show_entries', 'stream=nb_read_frames',
                             '-of', 'json', str(chunk_path)],
                            timeout=30,
                        ))
                        cframes = int((cprobe.get('streams') or [{}])[0].get('nb_read_frames') or 0)
                        if cframes == n:
                            reused = True
                    except Exception:
                        reused = False

                if reused:
                    reused_scenes.append(i + 1)
                else:
                    rendered_scenes.append(i + 1)
                    pending_tasks.append((
                        str(chunk_path), palette, comp_name, var_name,
                        episode, raw_scene, i, n, s_start, prev_end_rgb,
                    ))

                # Deterministically precompute scene i's final frame (1 frame, ~25ms) so scene i+1
                # can render its seamless inter-scene transition in parallel with zero quality loss!
                if i < total - 1:
                    end_im = _render_story_frame(
                        backdrop, episode, raw_scene, i, 1.0,
                        (n - 1) / float(FPS), (s_start + n - 1) / float(FPS),
                        local_frame=n - 1, total_scene_frames=n,
                    )
                    prev_end_rgb = end_im.tobytes()
                chunk_paths.append(chunk_path)

            # Render uncached scene chunks across up to 4 spawned workers (safe per-process OpenGL D3D12 contexts)
            max_w = max(1, min(4, (os.cpu_count() or 2) // 2, len(pending_tasks)))
            if len(pending_tasks) >= 2 and max_w >= 2:
                try:
                    import multiprocessing
                    parallel_workers_used = max_w
                    mp_ctx = multiprocessing.get_context("spawn")
                    with concurrent.futures.ProcessPoolExecutor(max_workers=max_w, mp_context=mp_ctx) as pool:
                        list(pool.map(_render_scene_chunk_worker, pending_tasks))
                except Exception:
                    parallel_workers_used = 1
                    for t_item in pending_tasks:
                        if not Path(t_item[0]).is_file():
                            _render_scene_chunk_worker(t_item)
            else:
                for t_item in pending_tasks:
                    _render_scene_chunk_worker(t_item)

            asset_manager.register_scene_assets(
                dest,
                topic=story.get('topic', ''),
                renderer_version=RENDERER_VERSION,
                scene_records=asset_records,
            )
            try:
                from production.water import atlas_assets as _atlas_ref
                _atlas_ref.export_hero_reference_images(dest, episode)
            except Exception:
                pass

            concat_list = tmp / 'concat.txt'
            concat_list.write_text(
                '\n'.join(f"file '{p.resolve().as_posix()}'" for p in chunk_paths) + '\n',
                encoding='utf-8',
            )
            from production.water import gpu_backend
            enc_spec = gpu_backend.select_ffmpeg_video_encoder()
            audio_input_wav = tmp / 'master.wav'
            audio_af = 'alimiter=limit=0.8128:attack=5:release=50:level=false,' + STEREO_DELIVERY_PAN
            audio_mix_report = None
            if episode.get('enable_audio_storytelling', True):
                try:
                    from production.water.semantic import pipeline_bridge as _sem_audio
                    mixed_wav, audio_mix_report = _sem_audio.apply_audio_storytelling_to_master(
                        tmp / 'master.wav', episode, dest,
                    )
                    if mixed_wav != audio_input_wav and mixed_wav.is_file():
                        audio_input_wav = mixed_wav
                        audio_af = 'alimiter=limit=0.8128:attack=5:release=50:level=false'
                except Exception:
                    audio_mix_report = None
            from production.water.semantic.design_tokens import RENDER_PROFILES as _RPROFILES
            _rprof_name = str((episode or {}).get('render_profile') or 'preview_720p24')
            _rprof = _RPROFILES.get(_rprof_name, _RPROFILES['preview_720p24'])
            _out_w = int(_rprof['width'])
            _out_h = int(_rprof['height'])
            _out_fps = int(_rprof['fps'])
            _vf_args = (
                ['-vf', f'scale={_out_w}:{_out_h}:flags=lanczos,fps={_out_fps}']
                if (_out_w, _out_h, _out_fps) != (720, 1280, FPS)
                else []
            )
            if _rprof_name == 'production_1080p30':
                audio_af = f'{audio_af},loudnorm=I=-14:TP=-1.0:LRA=7'
            cmd = [
                'ffmpeg', '-nostdin', '-v', 'error', '-y',
                '-f', 'concat', '-safe', '0', '-i', str(concat_list),
                '-i', str(audio_input_wav),
                *_vf_args,
                *enc_spec['encode_args'],
                # Chunks are already BT.709/limited YUV420p; this only signals it
                # (no second pixel conversion happens yuv420p -> yuv420p).
                *COLOR_TAG_ARGS,
                '-r', str(_out_fps),
                '-af', audio_af,
                '-ar', '48000', '-ac', '2',
                '-c:a', 'aac', '-b:a', '160k', '-movflags', '+faststart',
                str(tmp / 'film.mp4'),
            ]
            subprocess.run(cmd, check=True)

        movie = tmp / 'film.mp4'
        probe = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_format', '-show_streams', '-of', 'json', movie]))
        v = [s for s in probe['streams'] if s['codec_type'] == 'video'][0]
        a = [s for s in probe['streams'] if s['codec_type'] == 'audio'][0]
        duration = float(probe['format']['duration'])
        audio_dur = float(a['duration'])
        if episode is None:
            # Immutable bundled Water v1.0.0 SHA-256 fixture path only (never used for new production).
            dur_ok = duration > 0.0 and audio_dur > 0.0
            exp_w, exp_h, exp_fps = 720, 1280, 24
            frames_ok = int(v['nb_frames']) == frame
        else:
            from core.duration_policy import HARD_DURATION_LIMIT_SECONDS as _HARD_MAX_S
            from production.water.semantic.design_tokens import RENDER_PROFILES as _RPROFILES2
            _rp2 = _RPROFILES2.get(str(episode.get('render_profile') or 'preview_720p24'), _RPROFILES2['preview_720p24'])
            exp_w, exp_h, exp_fps = int(_rp2['width']), int(_rp2['height']), int(_rp2['fps'])
            dur_policy = episode.get('duration_policy') if isinstance(episode.get('duration_policy'), dict) else {}
            d_min = float(dur_policy.get('window_min_seconds', 55.0))
            d_max = float(dur_policy.get('hard_limit_seconds', _HARD_MAX_S))
            dur_ok = (d_min <= duration <= d_max) and (audio_dur <= d_max)
            exp_frames = int(round((frame / float(FPS)) * exp_fps))
            frames_ok = abs(int(v['nb_frames']) - exp_frames) <= 2
        if not (v['codec_name'] == 'h264' and a['codec_name'] == 'aac' and (v['width'], v['height'], v['avg_frame_rate']) == (exp_w, exp_h, f'{exp_fps}/1') and frames_ok and abs(audio_dur - frame / FPS) < .10 and dur_ok):
            raise ValueError(f'Delivery contract failed (profile={exp_w}x{exp_h}@{exp_fps}, got={v["width"]}x{v["height"]}@{v["avg_frame_rate"]}, duration={duration:.3f}s, audio={audio_dur:.3f}s)')
        # Decode both final streams; reject long silent passages in the encoded master.
        audit = subprocess.run(['ffmpeg', '-hide_banner', '-i', movie, '-af', 'silencedetect=n=-45dB:d=4,volumedetect', '-f', 'null', '-'], capture_output=True, text=True, check=True).stderr
        if 'silence_start:' in audit or 'mean_volume:' not in audit:
            raise ValueError('Audio verification failed')
        qa = dict(probe=probe, scenes=scenes, edit=edit, audio=[l for l in audit.splitlines() if 'volume:' in l], source=story.get('source', ''))
        if episode is not None:
            csb = episode.get('cinematic_storyboard') or {}
            qa['topic'] = story.get('topic', '')
            qa['renderer'] = RENDERER_VERSION
            qa['presentation_mode'] = 'clean_fullscreen_2d'
            qa['palette'] = (episode.get('palette') or {}).get('name')
            qa['compositions'] = compositions_used
            qa['transitions'] = transitions_used
            qa['motifs'] = [classify_motif(s) for s in raw_scenes]
            qa['render_cache'] = {
                'reused_scenes': reused_scenes,
                'rendered_scenes': rendered_scenes,
            }
            gpu_caps = gpu_backend.probe_gpu_capabilities()
            qa['render_performance'] = {
                'elapsed_seconds': round(time.monotonic() - render_t0, 2),
                'parallel_workers': parallel_workers_used,
                'subtitle_overlay_cache': True,
                'graphics_backend': gpu_caps.get('active_graphics_backend'),
                'gpu_renderer': gpu_caps.get('gl_renderer'),
                'opengl_gpu_available': bool(gpu_caps.get('opengl_gpu_available')),
                'video_encoder': enc_spec.get('codec'),
                'video_encoder_gpu': bool(enc_spec.get('is_gpu')),
                'encoder': f"{enc_spec.get('codec')} ({'GPU' if enc_spec.get('is_gpu') else 'CPU'}, CRF 18, preset medium)",
            }
            if csb:
                qa['cinematic_storyboard'] = {
                    'version': csb.get('version'),
                    'creative_direction': csb.get('creative_direction'),
                    'domain_family': csb.get('domain_family'),
                    'total_shots': csb.get('total_shots'),
                    'total_beats': csb.get('total_beats'),
                    'distinct_shot_visuals': csb.get('distinct_shot_visuals'),
                    'unique_shot_renderers': csb.get('unique_shot_renderers'),
                    'within_episode_composition_uniqueness': csb.get('within_episode_composition_uniqueness'),
                    'repetition_ratio': csb.get('repetition_ratio'),
                    'generic_fallback_ratio': csb.get('generic_fallback_ratio'),
                    'avg_shot_duration_seconds': csb.get('avg_shot_duration_seconds'),
                    'character_presence_ratio': csb.get('character_presence_ratio'),
                    'characters_used': csb.get('characters_used') or [],
                }
            if isinstance(uniqueness_audit, dict):
                qa['visual_uniqueness_audit'] = {
                    'audit_status': uniqueness_audit.get('audit_status'),
                    'within_episode_composition_uniqueness': uniqueness_audit.get('within_episode_composition_uniqueness'),
                    'unique_compositions': uniqueness_audit.get('unique_compositions'),
                    'total_shots': uniqueness_audit.get('total_shots'),
                    'scene_repetition_count': uniqueness_audit.get('scene_repetition_count'),
                    'regeneration_passes': uniqueness_audit.get('regeneration_passes'),
                    'regenerated_shot_ids': uniqueness_audit.get('regenerated_shot_ids') or [],
                    'requires_human_review': bool(uniqueness_audit.get('requires_human_review')),
                }
            extra = episode.get('qa_extra')
            if isinstance(extra, dict):
                qa['production'] = extra
        write_json(dest / 'qa.json', qa)
        movie.replace(dest / 'film.mp4')
        asset_manager.cleanup_temp_artifacts(dest)
    return scenes
