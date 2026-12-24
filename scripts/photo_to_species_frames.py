#!/usr/bin/env python3
"""Turn one local fish photo into a transparent, animated 168-pose sprite pack.

Background removal and deformation run locally. The source photograph is hashed for
traceability but is not copied into the species package.
"""
from pathlib import Path
import argparse
import hashlib
import json
import shutil
import os
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
# Keep pymatting from trying to persist Numba cache files in a user profile.
# The non-JIT path is fast enough for these single-fish images and avoids a
# platform-specific cache-write failure in restricted Windows environments.
os.environ["NUMBA_DISABLE_JIT"] = "1"

import cv2
import numpy as np
from PIL import Image
from rembg import new_session, remove

sys.path.insert(0, str(ROOT / "scripts"))
from species_pack import encode_frames, load_species_pack, species_draft_folder, validate_species_dir
import render_preview as motion_renderer
from build_assets import validate_pack

CANVAS_W, CANVAS_H = 256, 180
POSES_PER_DIRECTION = 84


def foreground_cutout(path: Path, model: str) -> Image.Image:
    session = new_session(model)
    cutout = remove(path.read_bytes(), session=session)
    from io import BytesIO
    return Image.open(BytesIO(cutout)).convert("RGBA")


def clean_mask(image: Image.Image) -> Image.Image:
    rgba = np.asarray(image.convert("RGBA")).copy()
    alpha = rgba[:, :, 3]
    mask = (alpha >= 20).astype(np.uint8)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    count, labels, stats, _centroids = cv2.connectedComponentsWithStats(mask, 8)
    if count <= 1:
        raise ValueError("background removal did not find a fish silhouette")
    areas = stats[1:, cv2.CC_STAT_AREA]
    largest = int(areas.max())
    keep = [index + 1 for index, area in enumerate(areas) if area >= max(30, largest * 0.004)]
    merged = np.isin(labels, keep).astype(np.uint8) * 255
    if int(merged.sum()) < 255 * 500:
        raise ValueError("fish silhouette is too small; provide a closer or clearer fish photo")
    rgba[:, :, 3] = np.minimum(rgba[:, :, 3], merged)
    return Image.fromarray(rgba, "RGBA")


def normalize_photo(image: Image.Image, head: str, angle: float) -> tuple[Image.Image, tuple[int, int, int, int]]:
    rgba = np.asarray(image.convert("RGBA"))
    height, width = rgba.shape[:2]
    if abs(angle) > 0.001:
        matrix = cv2.getRotationMatrix2D((width * 0.5, height * 0.5), angle, 1.0)
        rgba = cv2.warpAffine(rgba, matrix, (width, height), flags=cv2.INTER_LINEAR,
                              borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
    if head == "left":
        rgba = cv2.flip(rgba, 1)
    alpha = rgba[:, :, 3]
    points = cv2.findNonZero((alpha >= 8).astype(np.uint8))
    if points is None:
        raise ValueError("fish foreground became empty after orientation correction")
    x, y, w, h = cv2.boundingRect(points)
    cut = Image.fromarray(rgba[y:y + h, x:x + w], "RGBA")
    scale = min(220 / w, 150 / h)
    target = (max(1, round(w * scale)), max(1, round(h * scale)))
    resized = cut.resize(target, Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    left = (CANVAS_W - target[0]) // 2
    top = (CANVAS_H - target[1]) // 2
    canvas.alpha_composite(resized, (left, top))
    return canvas, (left, top, target[0], target[1])


def template_frame_points(pack, frame_index: int) -> tuple[np.ndarray, np.ndarray]:
    """Return opaque template pixels and the template mouth in pivot coordinates."""
    frame = pack.frames[frame_index]
    at = frame.offset
    chunks = []
    for top in range(0, frame.height, 18):
        strip_left, strip_width = pack.data[at], pack.data[at + 1]
        at += 2
        rows = min(18, frame.height - top)
        pixels = np.frombuffer(pack.data, dtype="<u2", count=rows * strip_width, offset=at).reshape(rows, strip_width)
        ys, xs = np.nonzero(pixels)
        if xs.size:
            chunks.append(np.column_stack((frame.dx + strip_left + xs, frame.dy + top + ys)))
        at += rows * strip_width * 2
    if not chunks:
        raise ValueError(f"motion template frame {frame_index} is empty")
    return np.concatenate(chunks).astype(np.float32), np.array([frame.nx, frame.ny], dtype=np.float32)


def motion_template_stats(pack) -> list[dict]:
    stats = []
    for frame_index in range(POSES_PER_DIRECTION * 2):
        points, mouth = template_frame_points(pack, frame_index)
        center = points.mean(axis=0)
        head = mouth - center
        norm = float(np.linalg.norm(head))
        if norm < 1.0:
            raise ValueError(f"motion template frame {frame_index} has an invalid mouth direction")
        head /= norm
        normal = np.array([-head[1], head[0]], dtype=np.float32)
        relative = points - center
        along = relative @ head
        across = relative @ normal
        low, high = float(along.min()), float(along.max())
        tail_limit = low + 0.35 * (high - low)
        tail_points = points[along <= tail_limit]
        stats.append({
            "mouth": mouth,
            "head": head,
            "normal": normal,
            "varHead": max(1e-3, float(np.mean(along * along))),
            "varNormal": max(1e-3, float(np.mean(across * across))),
            "length": max(1.0, high - low),
            "tail": tail_points.mean(axis=0),
        })
    return stats


def create_template_pose(image: Image.Image, source_mouth: tuple[int, int],
                         source_head: np.ndarray, source_length: float,
                         template: list[dict], frame_index: int) -> tuple[Image.Image, tuple[int, int]]:
    """Transfer the default fish pack's turn, body scale, tail motion, and mouth path."""
    source = np.asarray(image.convert("RGBA"))
    source_mouth_v = np.asarray(source_mouth, dtype=np.float32)
    src_axis = source_head.astype(np.float32)
    src_normal = np.array([-src_axis[1], src_axis[0]], dtype=np.float32)
    src_basis = np.column_stack((src_axis, src_normal))

    base = template[0]
    current = template[frame_index]
    scale_head = float(np.sqrt(current["varHead"] / base["varHead"]))
    scale_normal = float(np.sqrt(current["varNormal"] / base["varNormal"]))
    scale_head = float(np.clip(scale_head, 0.38, 1.85))
    scale_normal = float(np.clip(scale_normal, 0.55, 1.65))
    target_basis = np.column_stack((current["head"], current["normal"]))
    base_scale = base["length"] / max(1.0, source_length)
    base_scale = float(np.clip(base_scale, 0.40, 1.35))
    matrix = target_basis @ np.diag([base_scale * scale_head, base_scale * scale_normal]) @ src_basis.T
    inverse = np.linalg.inv(matrix)

    template_base_basis = np.column_stack((base["head"], base["normal"]))
    template_relative = np.array([scale_head, scale_normal], dtype=np.float32)
    template_matrix = target_basis @ np.diag(template_relative) @ template_base_basis.T
    tail_delta = (current["tail"] - current["mouth"] - template_matrix @ (base["tail"] - base["mouth"]))

    target_mouth = np.array([128.0 + current["mouth"][0], 90.0 + current["mouth"][1]], dtype=np.float32)
    yy, xx = np.mgrid[0:CANVAS_H, 0:CANVAS_W].astype(np.float32)
    destination_relative = np.stack((xx - target_mouth[0], yy - target_mouth[1]), axis=-1)
    source_xy = destination_relative @ inverse.T + source_mouth_v
    transition_start = source_length * 0.20
    transition_end = source_length * 0.68
    for _ in range(4):
        projection = np.sum((source_xy - source_mouth_v) * src_axis, axis=-1)
        weight = np.clip((-projection - transition_start) / max(1.0, transition_end - transition_start), 0.0, 1.0)
        weight = weight * weight * (3.0 - 2.0 * weight)
        source_xy = (destination_relative - weight[..., None] * tail_delta) @ inverse.T + source_mouth_v

    # OpenCV's remap requires both maps to be float32. Matrix inversion promotes
    # the coordinates to float64, which otherwise fails at runtime.
    source_xy = source_xy.astype(np.float32)
    remapped = cv2.remap(source, source_xy[:, :, 0], source_xy[:, :, 1], cv2.INTER_LINEAR,
                         borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
    remapped[remapped[:, :, 3] < 3] = (0, 0, 0, 0)
    return Image.fromarray(remapped, "RGBA"), (int(round(target_mouth[0])), int(round(target_mouth[1])))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--species", required=True)
    parser.add_argument("--head", choices=("left", "right"), default="right")
    parser.add_argument("--mouth", type=float, nargs=2, metavar=("U", "V"), default=(0.96, 0.50),
                        help="mouth position normalized within the cropped fish image")
    parser.add_argument("--rotate", type=float, default=0.0, help="rotate the fish to level its body axis")
    parser.add_argument("--model", default="u2net", help="local rembg model, default u2net")
    parser.add_argument("--motion-template", default="betta-glow-base", help="existing species pack whose default actions are transferred")
    parser.add_argument("--overwrite-poses", action="store_true")
    args = parser.parse_args()
    if any(not 0.0 <= value <= 1.0 for value in args.mouth):
        parser.error("mouth U and V must be between 0 and 1")
    draft_folder = species_draft_folder(args.species)
    metadata_path = draft_folder / "species.json"
    if not metadata_path.is_file():
        raise ValueError(f"create a species draft first, missing {metadata_path}")
    poses = draft_folder / "poses"
    if poses.exists() and not args.overwrite_poses:
        raise FileExistsError(f"refusing to overwrite existing pose frames: {poses}")
    source_path = args.image.resolve()
    source_hash = hashlib.sha256(source_path.read_bytes()).hexdigest()
    cutout = clean_mask(foreground_cutout(source_path, args.model))
    normalized, bounds = normalize_photo(cutout, args.head, args.rotate)
    mouth_u, mouth_v = args.mouth
    if args.head == "left":
        mouth_u = 1.0 - mouth_u
    left, top, width, height = bounds
    mouth_x = left + round((width - 1) * mouth_u)
    mouth_y = top + round((height - 1) * mouth_v)
    source_alpha = np.asarray(normalized.getchannel("A"))
    source_y, source_x = np.nonzero(source_alpha >= 20)
    source_points = np.column_stack((source_x, source_y)).astype(np.float32)
    source_center = source_points.mean(axis=0)
    source_head = np.array([mouth_x, mouth_y], dtype=np.float32) - source_center
    source_head_length = float(np.linalg.norm(source_head))
    if source_head_length < 2.0:
        raise ValueError("estimated mouth point is too close to the fish center")
    source_head /= source_head_length
    source_projection = (source_points - source_center) @ source_head
    source_length = float(source_projection.max() - source_projection.min())
    if source_length < 16.0:
        raise ValueError("fish silhouette is too short for motion-template transfer")
    _template_metadata, _template_data, template_folder = load_species_pack(args.motion_template)
    template_pack = motion_renderer.Pack(template_folder / "fish.pack")
    template_stats = motion_template_stats(template_pack)
    template_hash = hashlib.sha256(template_pack.data).hexdigest()
    with tempfile.TemporaryDirectory(prefix="fish-poses-", dir=draft_folder) as temporary:
        frame_dir = Path(temporary)
        anchor_points = []
        for frame in range(POSES_PER_DIRECTION * 2):
            pose, mouth_point = create_template_pose(normalized, (mouth_x, mouth_y), source_head,
                                                     source_length, template_stats, frame)
            pose.save(frame_dir / f"{frame:03d}.png")
            anchor_points.append([mouth_point[0], mouth_point[1]])
        anchors = frame_dir / "anchors.json"
        anchors.write_text(json.dumps({"canvas": [CANVAS_W, CANVAS_H], "origin": [128, 90],
                                       "mouths": anchor_points}, indent=2) + "\n", "utf-8")
        poses.mkdir(exist_ok=True)
        for frame in range(POSES_PER_DIRECTION * 2):
            shutil.copyfile(frame_dir / f"{frame:03d}.png", poses / f"{frame:03d}.png")
        size, digest = encode_frames(frame_dir, anchors, draft_folder / "fish.pack")
    metadata = json.loads(metadata_path.read_text("utf-8"))
    # Species identification and habit research are outside this image-to-pack
    # workflow. Drop legacy fields from an existing draft when regenerating it.
    metadata.pop("classification", None)
    metadata.pop("habits", None)
    animation_metadata = metadata.get("animation", {})
    if isinstance(animation_metadata, dict):
        animation_metadata.pop("tailWaveAmplitudePx", None)
    metadata["animation"] = {
        **metadata.get("animation", {}),
        "frameCount": POSES_PER_DIRECTION * 2,
        "format": "bettascape-rgb565-strips-v1",
        "sourceModel": "single-photo U2-Net cutout transferred to the default fish-pack action sequence",
        "segmentation": f"rembg-{args.model}",
        "canvas": [CANVAS_W, CANVAS_H],
        "origin": [128, 90],
        "directionRanges": {"turnRightToLeft": [0, 83], "turnLeftToRight": [84, 167]},
        "motionTemplate": args.motion_template,
        "motionTemplateSha256": template_hash,
        "motionTransfer": "default action poses transferred to the source image with head-axis rotation, body scaling, tail deformation, and mouth anchors",
        "mouthAnchorSource": "default motion-template path aligned to the image mouth point",
    }
    metadata.setdefault("source", {})["kind"] = "local-photo-derived"
    metadata["source"]["imageSha256"] = source_hash
    metadata["source"]["imageFileCopied"] = False
    metadata["files"] = {"animation": "fish.pack", "poseFrames": "poses/"}
    metadata["sha256"] = {"fishPack": digest}
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", "utf-8")
    validate_species_dir(draft_folder)
    validate_pack(draft_folder / "fish.pack")
    print(f"Created {draft_folder / 'fish.pack'} ({size:,} bytes, SHA-256 {digest})")
    print(f"Saved 168 transparent poses to {poses}")
    print("Next: run scripts/render_species_preview.py and wait for explicit preview confirmation.")


if __name__ == "__main__":
    main()
