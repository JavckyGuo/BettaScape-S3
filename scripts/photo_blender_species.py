#!/usr/bin/env python3
"""Build a draft fish pack from one photo using a reconstructed Blender mesh."""
import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import cv2
import numpy as np
from PIL import Image

from species_pack import encode_frames, species_draft_folder, validate_species_dir
from build_assets import validate_pack

ROOT = Path(__file__).resolve().parents[1]
W, H = 256, 192


def prepare_image(path, head, rotate, mouth, model):
    with Image.open(path) as im:
        rgba = im.convert("RGBA")
        has_alpha = np.asarray(rgba.getchannel("A")).min() < 250
    if not has_alpha:
        from photo_to_species_frames import foreground_cutout, clean_mask
        rgba = clean_mask(foreground_cutout(path, model))
    a = np.asarray(rgba).copy()
    h, w = a.shape[:2]
    if rotate:
        mat = cv2.getRotationMatrix2D((w/2, h/2), rotate, 1)
        a = cv2.warpAffine(a, mat, (w, h), flags=cv2.INTER_LINEAR)
    if head == "left":
        a = cv2.flip(a, 1)
    points = cv2.findNonZero((a[:, :, 3] >= 20).astype(np.uint8))
    if points is None:
        raise ValueError("No foreground found")
    x, y, w, h = cv2.boundingRect(points)
    if w < 16 or h < 8:
        raise ValueError("Fish silhouette is too small")
    crop = Image.fromarray(a[y:y+h, x:x+w], "RGBA")
    scale = min(220/w, 150/h)
    size = (max(1, round(w*scale)), max(1, round(h*scale)))
    left, top = (W-size[0])//2, (H-size[1])//2
    canvas = Image.new("RGBA", (W, H))
    canvas.paste(crop.resize(size, Image.Resampling.LANCZOS), (left, top))
    # Mouth coordinates are relative to the oriented, cropped fish.
    u, v = mouth
    if head == "left":
        u = 1-u
    return canvas, (left+u*(size[0]-1), top+v*(size[1]-1))


def reconstruct(image, mouth, step=2):
    alpha = np.asarray(image.getchannel("A"))
    distance = cv2.distanceTransform((alpha >= 20).astype(np.uint8), cv2.DIST_L2, 5)
    cells = []
    for y in range(0, H, step):
        for x in range(0, W, step):
            if alpha[y:y+step, x:x+step].max() >= 20:
                cells.append(((x,y),(x,y+step),(x+step,y+step),(x+step,y)))
    if not cells:
        raise ValueError("Empty silhouette")
    edges = Counter(tuple(sorted((a,b))) for cell in cells
                    for a,b in zip(cell, cell[1:]+cell[:1]))
    boundary = [(a,b) for cell in cells for a,b in zip(cell, cell[1:]+cell[:1])
                if edges[tuple(sorted((a,b)))] == 1]
    coords = sorted({p for cell in cells for p in cell})
    lookup = {p:i for i,p in enumerate(coords)}
    n = len(coords)
    vertices = []
    for side in (-1, 1):
        for x,y in coords:
            # The body is thickest near the silhouette interior. Thin fins
            # retain a small thickness. This is a single-view depth estimate.
            d = float(distance[min(H-1,y), min(W-1,x)])
            depth = 0.008 + min(0.42, math.sqrt(max(0, d)/45)*0.42)
            vertices.append([(x-128)/50, side*depth, (96-y)/50])
    faces, source_uv, bake_uv = [], [], []
    def uv(p, side):
        x,y = p
        return [x/W, 1-y/H], [(.015 if side == 0 else .515)+.47*x/W, .04+.945*(1-y/H)]
    def add(indices, source, bake):
        faces.append(indices)
        source_uv.extend(source)
        bake_uv.extend(bake)
    for side in (0,1):
        for cell in cells:
            points = cell if side == 0 else tuple(reversed(cell))
            pairs = [uv(p,side) for p in points]
            add([lookup[p]+side*n for p in points], [v[0] for v in pairs], [v[1] for v in pairs])
    for i,(a,b) in enumerate(boundary):
        # Allocate a narrow, unique strip for each edge on the atlas.
        l, r = .01+.98*i/len(boundary), .01+.98*(i+1)/len(boundary)
        sa, _ = uv(a,0)
        sb, _ = uv(b,0)
        add([lookup[b],lookup[a],lookup[a]+n,lookup[b]+n],
            [sb,sa,sa,sb], [[r,.005],[l,.005],[l,.025],[r,.025]])
    return dict(vertices=vertices, faces=faces, sourceUV=source_uv, bakeUV=bake_uv,
                mouth=[(mouth[0]-128)/50, 0, (96-mouth[1])/50])


def finalize_frames(raw, dest):
    dest.mkdir()
    for i in range(168):
        with Image.open(raw / f"{i:03d}.png") as im:
            frame = im.convert("RGBA")
            if frame.size != (256,192):
                # Pillow resamples RGBA in premultiplied space, avoiding
                # dark fringes around supersampled fin rays.
                frame = frame.resize((256,192), Image.Resampling.LANCZOS)
            rgba = np.asarray(frame).astype(np.float32)
        rgb = np.rint(rgba[:,:,:3]*(rgba[:,:,3:4]/255)).astype(np.uint8)
        visible = rgb.max(axis=2) > 12
        out = np.dstack((rgb, visible.astype(np.uint8)*255))
        Image.fromarray(out, "RGBA").save(dest / f"{i:03d}.png")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--image", type=Path, required=True)
    p.add_argument("--species", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--head", choices=("left","right"), default="right")
    p.add_argument("--mouth", type=float, nargs=2, default=(.96,.5))
    p.add_argument("--rotate", type=float, default=0)
    p.add_argument("--model", default="u2net")
    p.add_argument("--blender", default=shutil.which("blender") or
                   r"C:\Program Files\Blender Foundation\Blender 5.3\blender.exe")
    args = p.parse_args()
    if not all(0 <= v <= 1 for v in args.mouth) or not args.name.strip():
        p.error("Mouth coordinates must be in [0,1] and name must be nonempty")
    draft = species_draft_folder(args.species)
    if draft.exists() or (ROOT/"species-packs"/args.species).exists():
        raise FileExistsError("Species already exists")
    draft.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(args.image.read_bytes()).hexdigest()
    with tempfile.TemporaryDirectory(prefix="photo-blender-", dir=draft.parent) as tmp:
        work = Path(tmp)
        image, mouth = prepare_image(args.image, args.head, args.rotate, args.mouth, args.model)
        image.save(work/"source.png")
        (work/"mesh.json").write_text(json.dumps(reconstruct(image, mouth)), "utf-8")
        subprocess.run([args.blender, "-b", "-t", "4", "--python-exit-code", "1",
                        "-P", str(ROOT/"scripts"/"blender_photo_fish.py"), "--",
                        "--work", str(work.resolve())], check=True)
        result = work/"result"
        result.mkdir()
        finalize_frames(work/"raw", result/"poses")
        shutil.copyfile(work/"anchors.json", result/"anchors.json")
        shutil.copyfile(work/"baked.png", result/"baked.png")
        shutil.copyfile(work/"fish.blend", result/"fish.blend")
        size, pack_hash = encode_frames(result/"poses", result/"anchors.json", result/"fish.pack")
        validate_pack(result/"fish.pack")
        meta = {"schemaVersion":1, "slug":args.species, "displayName":args.name,
                "source":{"kind":"single-photo-depth-estimate","imageSha256":digest,
                          "imageFileCopied":False},
                "animation":{"frameCount":168,"format":"bettascape-rgb565-strips-v1",
                             "method":"Blender reconstructed surface, baked texture and procedural swim",
                             "canvas":[W,H],"origin":[128,96]},
                "files":{"animation":"fish.pack","poseFrames":"poses/"},
                "sha256":{"fishPack":pack_hash}}
        (result/"species.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2)+"\n", "utf-8")
        # Validation requires the directory name to match the slug.
        result.rename(work/args.species)
        result = work/args.species
        validate_species_dir(result)
        previews = []
        for i in range(168):
            with Image.open(result/"poses"/f"{i:03d}.png") as im:
                bg = Image.new("RGB", (W,H))
                bg.paste(im, mask=im.getchannel("A"))
                previews.append(bg)
        previews[0].save(result/"preview.gif", save_all=True, append_images=previews[1:],
                         duration=40, loop=0)
        previews[0].save(result/"preview.png")
        result.rename(draft)
    print(f"Draft: {draft} ({size:,} bytes)")


if __name__ == "__main__":
    main()
