#!/usr/bin/env python3
"""Validate and create portable 168-pose BettaScape fish resource packs."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPECIES_ROOT = ROOT / "species-packs"
DRAFT_ROOT = SPECIES_ROOT / ".drafts"
FRAME_COUNT = 168
INDEX = struct.Struct("<IIhhBBbb")
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def validate_species_dir(directory: Path) -> tuple[dict, bytes]:
    folder = directory.resolve()
    meta_path = folder / "species.json"
    if not meta_path.is_file():
        raise ValueError(f"missing {meta_path}")
    meta = json.loads(meta_path.read_text("utf-8"))
    slug = meta.get("slug")
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug) or slug != folder.name:
        raise ValueError("species slug must be lowercase, path-safe, and match its folder")
    if meta.get("schemaVersion") != 1:
        raise ValueError("unsupported species schemaVersion")
    if not isinstance(meta.get("displayName"), str) or not meta["displayName"].strip():
        raise ValueError("species displayName is required")
    animation = meta.get("animation")
    if not isinstance(animation, dict) or animation.get("frameCount") != FRAME_COUNT or animation.get("format") != "bettascape-rgb565-strips-v1":
        raise ValueError("animation must declare 168 bettascape-rgb565-strips-v1 frames")
    files = meta.get("files")
    if not isinstance(files, dict):
        raise ValueError("files must name the encoded animation")
    filename = files.get("animation", "fish.pack")
    if filename != "fish.pack":
        raise ValueError("encoded animation must be stored as fish.pack")
    pack_path = folder / filename
    if not pack_path.is_file():
        raise ValueError(f"missing encoded animation {pack_path}")
    data = pack_path.read_bytes()
    hashes = meta.get("sha256", {})
    expected_hash = hashes.get("fishPack") if isinstance(hashes, dict) else None
    if expected_hash and expected_hash != sha256(data):
        raise ValueError("fish.pack SHA-256 does not match species.json")
    return meta, data


def load_species_pack(slug: str) -> tuple[dict, bytes, Path]:
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
        raise ValueError("species id must contain lowercase letters, digits, and hyphens")
    folder = (SPECIES_ROOT / slug).resolve()
    if not folder.is_relative_to(SPECIES_ROOT.resolve()):
        raise ValueError("species path escapes species-packs")
    meta, data = validate_species_dir(folder)
    return meta, data, folder


def species_draft_folder(slug: str) -> Path:
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
        raise ValueError("species id must contain lowercase letters, digits, and hyphens")
    folder = (DRAFT_ROOT / slug).resolve()
    if not folder.is_relative_to(DRAFT_ROOT.resolve()):
        raise ValueError("species path escapes species-packs/.drafts")
    return folder


def register_existing_pack(source: Path, slug: str, display_name: str) -> Path:
    if not SLUG_RE.fullmatch(slug):
        raise ValueError("species id must contain lowercase letters, digits, and hyphens")
    destination = SPECIES_ROOT / slug
    if destination.exists():
        raise FileExistsError(f"refusing to overwrite existing species pack: {destination}")
    data = source.read_bytes()
    if len(data) < FRAME_COUNT * INDEX.size:
        raise ValueError("source pack is shorter than its 168-frame index")
    destination.mkdir(parents=True)
    (destination / "fish.pack").write_bytes(data)
    metadata = {
        "schemaVersion": 1,
        "slug": slug,
        "displayName": display_name,
        "animation": {"frameCount": FRAME_COUNT, "format": "bettascape-rgb565-strips-v1"},
        "source": {"kind": "imported-existing-pack", "file": source.name},
        "files": {"animation": "fish.pack"},
        "sha256": {"fishPack": sha256(data)},
    }
    (destination / "species.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", "utf-8")
    return destination


def register_draft(metadata_path: Path) -> Path:
    metadata = json.loads(metadata_path.read_text("utf-8"))
    slug = metadata.get("slug")
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
        raise ValueError("draft metadata requires a path-safe lowercase slug")
    destination = DRAFT_ROOT / slug
    if destination.exists():
        raise FileExistsError(f"refusing to overwrite existing species package: {destination}")
    destination.mkdir(parents=True)
    (destination / "species.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", "utf-8")
    return destination


def publish_draft(slug: str) -> Path:
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
        raise ValueError("species id must contain lowercase letters, digits, and hyphens")
    source = species_draft_folder(slug)
    destination = (SPECIES_ROOT / slug).resolve()
    if not source.is_relative_to(DRAFT_ROOT.resolve()):
        raise ValueError("draft path escapes the draft directory")
    if destination.exists():
        raise FileExistsError(f"refusing to overwrite existing species package: {destination}")
    _metadata, data = validate_species_dir(source)
    from build_assets import validate_pack
    validate_pack(data)
    source.rename(destination)
    return destination


def encode_frames(frame_dir: Path, anchors_path: Path, destination: Path) -> tuple[int, str]:
    """Encode 168 transparent PNG poses using a shared local pivot and mouth anchors."""
    from PIL import Image

    anchors = json.loads(anchors_path.read_text("utf-8"))
    origin = anchors.get("origin")
    mouths = anchors.get("mouths")
    if not (isinstance(origin, list) and len(origin) == 2 and
            all(isinstance(value, int) for value in origin)):
        raise ValueError("anchors origin must be [integer x, integer y]")
    if not isinstance(mouths, list) or len(mouths) != FRAME_COUNT:
        raise ValueError(f"anchors mouths must contain {FRAME_COUNT} [x, y] points")
    images = [frame_dir / f"{number:03d}.png" for number in range(FRAME_COUNT)]
    missing = [path.name for path in images if not path.is_file()]
    if missing:
        raise ValueError("missing pose frames: " + ", ".join(missing[:8]))
    payload = bytearray(FRAME_COUNT * INDEX.size)
    records = []
    for frame_no, path in enumerate(images):
        with Image.open(path) as source:
            image = source.convert("RGBA")
        if frame_no == 0:
            canvas_size = image.size
        elif image.size != canvas_size:
            raise ValueError(f"{path.name}: all pose images must have the same canvas size")
        bbox = image.getchannel("A").getbbox()
        if bbox is None:
            raise ValueError(f"{path.name}: pose is fully transparent")
        x0, y0, x1, y1 = bbox
        width, height = x1 - x0, y1 - y0
        dx, dy = x0 - origin[0], y0 - origin[1]
        mouth = mouths[frame_no]
        if not (isinstance(mouth, list) and len(mouth) == 2 and all(isinstance(value, int) for value in mouth)):
            raise ValueError(f"mouths[{frame_no}] must be [integer x, integer y]")
        nx, ny = mouth[0] - origin[0], mouth[1] - origin[1]
        if not (1 <= width <= 255 and 1 <= height <= 255 and -32768 <= dx <= 32767 and
                -32768 <= dy <= 32767 and -128 <= nx <= 127 and -128 <= ny <= 127):
            raise ValueError(f"{path.name}: pose or mouth anchor exceeds frame-record limits")
        pixels = image.load()
        frame = bytearray()
        for top in range(y0, y1, 18):
            bottom = min(y1, top + 18)
            occupied = [x for y in range(top, bottom) for x in range(x0, x1) if pixels[x, y][3] > 0]
            if occupied:
                left, right = min(occupied) - x0, max(occupied) - x0 + 1
            else:
                left = right = 0
            span = right - left
            frame.extend((left, span))
            for y in range(top, bottom):
                for x in range(x0 + left, x0 + right):
                    r, g, b, alpha = pixels[x, y]
                    if alpha == 0:
                        frame.extend(b"\0\0")
                    else:
                        rgb565 = ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)
                        if rgb565 == 0:
                            rgb565 = 1
                        frame.extend(struct.pack("<H", rgb565))
        offset = len(payload)
        payload.extend(frame)
        records.append((offset, len(frame), dx, dy, width, height, nx, ny))
    destination.parent.mkdir(parents=True, exist_ok=True)
    for number, record in enumerate(records):
        INDEX.pack_into(payload, number * INDEX.size, *record)
    destination.write_bytes(payload)
    return len(payload), sha256(bytes(payload))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("import-pack", help="copy an existing 168-frame pack into a species folder")
    init.add_argument("--slug", required=True)
    init.add_argument("--display-name", required=True)
    init.add_argument("--input-pack", type=Path, required=True)
    draft = sub.add_parser("draft", help="create a species folder from image-derived animation metadata")
    draft.add_argument("--metadata", type=Path, required=True)
    publish = sub.add_parser("publish", help="publish a preview-confirmed draft for firmware selection")
    publish.add_argument("--species", required=True)
    encode = sub.add_parser("encode-frames", help="encode 168 transparent PNG poses into fish.pack")
    encode.add_argument("--species", required=True)
    encode.add_argument("--frames", type=Path, required=True)
    encode.add_argument("--anchors", type=Path, required=True)
    validate = sub.add_parser("validate", help="validate one species package")
    validate.add_argument("--species", required=True)
    validate.add_argument("--draft", action="store_true", help="validate a package from species-packs/.drafts")
    args = parser.parse_args()
    if args.command == "import-pack":
        folder = register_existing_pack(args.input_pack.resolve(), args.slug, args.display_name)
        print(f"Imported {args.input_pack} into {folder}")
    elif args.command == "draft":
        folder = register_draft(args.metadata.resolve())
        print(f"Created species draft {folder}")
    elif args.command == "publish":
        folder = publish_draft(args.species)
        print(f"Published confirmed species package {folder}")
    elif args.command == "encode-frames":
        _meta, _data, folder = load_species_pack(args.species)
        size, digest = encode_frames(args.frames, args.anchors, folder / "fish.pack")
        metadata_path = folder / "species.json"
        metadata = json.loads(metadata_path.read_text("utf-8"))
        metadata.setdefault("sha256", {})["fishPack"] = digest
        metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", "utf-8")
        print(f"Encoded {FRAME_COUNT} poses, {size:,} bytes, SHA-256 {digest}")
    else:
        if args.draft:
            folder = species_draft_folder(args.species)
            metadata, data = validate_species_dir(folder)
        else:
            metadata, data, folder = load_species_pack(args.species)
        from build_assets import validate_pack
        validate_pack(data)
        print(f"Valid species package {metadata['slug']} ({metadata['displayName']}), {len(data):,} bytes")
        print(f"Folder: {folder}")


if __name__ == "__main__":
    main()
