#!/usr/bin/env python3
"""Build a one-species BettaScape asset image and its animated theme masks."""
from pathlib import Path
import argparse
import json
import struct
import zlib
from species_pack import load_species_pack

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
RECORD = struct.Struct("<IIhhBBbb")
HEADER = struct.Struct("<4sHHIIIIIII")
MASK_HEADER = struct.Struct("<4sHH")
MASK_RECORD = struct.Struct("<IIBB2x")
FRAME_COUNT = 168
INDEX_BYTES = FRAME_COUNT * RECORD.size
ASSET_PARTITION_BYTES = 0xCE0000


def validate_pack(path: Path | bytes) -> bytes:
    data = path if isinstance(path, bytes) else path.read_bytes()
    if len(data) < INDEX_BYTES:
        raise ValueError(f"{path.name}: shorter than the frame index")
    expected = INDEX_BYTES
    for frame, record in enumerate(RECORD.iter_unpack(data[:INDEX_BYTES])):
        offset, length, dx, dy, width, height, nx, ny = record
        if offset != expected or not width or not height or offset + length > len(data):
            raise ValueError(f"{path.name}: invalid frame index {frame}")
        cursor, end = offset, offset + length
        for top in range(0, height, 18):
            if cursor + 2 > end:
                raise ValueError(f"{path.name}: truncated strip header in frame {frame}")
            left, span = data[cursor], data[cursor + 1]
            rows = min(18, height - top)
            cursor += 2 + span * rows * 2
            if left + span > width or cursor > end:
                raise ValueError(f"{path.name}: invalid strip in frame {frame}")
        if cursor != end:
            raise ValueError(f"{path.name}: trailing bytes in frame {frame}")
        expected = end
    if expected != len(data):
        raise ValueError(f"{path.name}: unexpected trailing pack data")
    return data


def read_frame(data: bytes, frame: tuple) -> list[list[int]]:
    offset, length, _dx, _dy, width, height, _nx, _ny = frame
    pixels = [[0] * width for _ in range(height)]
    cursor, end = offset, offset + length
    for top in range(0, height, 18):
        left, span = data[cursor], data[cursor + 1]
        rows = min(18, height - top)
        cursor += 2
        for row in range(rows):
            for col in range(span):
                pixels[top + row][left + col] = struct.unpack_from("<H", data, cursor + (row * span + col) * 2)[0]
        cursor += span * rows * 2
    if cursor != end:
        raise ValueError("frame decode did not consume its complete record")
    return pixels


def pattern_mask(mask: dict, frame_no: int, pixels: list[list[int]]) -> bytes:
    height, width = len(pixels), len(pixels[0])
    bits = bytearray((width * height + 7) // 8)
    if mask["shape"] == "ellipses":
        regions = mask["regions"]
        for y, row in enumerate(pixels):
            for x, pixel in enumerate(row):
                if not pixel:
                    continue
                raw_u = x / max(1, width - 1)
                u = 1.0 - raw_u if frame_no < 84 else raw_u
                v = y / max(1, height - 1)
                if any(((u - cx) / rx) ** 2 + ((v - cy) / ry) ** 2 <= 1.0 for cx, cy, rx, ry in regions):
                    index = y * width + x
                    bits[index >> 3] |= 1 << (index & 7)
    elif mask["shape"] == "fin-edge":
        radius = int(mask["edgeRadius"])
        for y, row in enumerate(pixels):
            for x, pixel in enumerate(row):
                if not pixel:
                    continue
                raw_u = x / max(1, width - 1)
                u = 1.0 - raw_u if frame_no < 84 else raw_u
                v = y / max(1, height - 1)
                if u < float(mask["tailStart"]) or abs(v - 0.5) < 0.08:
                    continue
                edge = False
                for dy in range(-radius, radius + 1):
                    for dx in range(-radius, radius + 1):
                        if abs(dx) + abs(dy) > radius:
                            continue
                        nx, ny = x + dx, y + dy
                        if not (0 <= nx < width and 0 <= ny < height) or not pixels[ny][nx]:
                            edge = True
                            break
                    if edge:
                        break
                if edge:
                    index = y * width + x
                    bits[index >> 3] |= 1 << (index & 7)
    else:
        raise ValueError(f"unknown mask shape {mask['shape']}")
    return bytes(bits)


def build_mask_block(pack: bytes, masks: list[dict]) -> bytes:
    records = list(RECORD.iter_unpack(pack[:INDEX_BYTES]))
    blobs = []
    metadata = []
    for mask in masks:
        for frame_no, record in enumerate(records):
            pixels = read_frame(pack, record)
            blob = pattern_mask(mask, frame_no, pixels)
            metadata.append((len(blob), len(blob), record[4], record[5]))
            blobs.append(blob)
    data_start = MASK_HEADER.size + len(metadata) * MASK_RECORD.size
    table = bytearray()
    offset = data_start
    for (length, _unused, width, height), blob in zip(metadata, blobs):
        table.extend(MASK_RECORD.pack(offset, length, width, height))
        offset += len(blob)
    return MASK_HEADER.pack(b"MSK1", len(masks), FRAME_COUNT) + bytes(table) + b"".join(blobs)


def validate_asset(data: bytes) -> dict:
    if len(data) < HEADER.size:
        raise ValueError("resource package shorter than header")
    fields = HEADER.unpack_from(data)
    magic, version, fish_count, total, fish_off, fish_len, mask_off, mask_len, mask_count, crc = fields
    if (magic != b"BSC3" or version != 3 or fish_count != 1 or total != len(data) or
            fish_off != HEADER.size or mask_off != fish_off + fish_len or mask_off + mask_len != total):
        raise ValueError("invalid BSC3 resource header")
    if zlib.crc32(data[HEADER.size:]) != crc:
        raise ValueError("resource payload CRC mismatch")
    validate_pack(data[fish_off:fish_off + fish_len])
    block = data[mask_off:mask_off + mask_len]
    if len(block) < MASK_HEADER.size:
        raise ValueError("mask block is truncated")
    mask_magic, block_count, frames = MASK_HEADER.unpack_from(block)
    if mask_magic != b"MSK1" or block_count != mask_count or frames != FRAME_COUNT:
        raise ValueError("invalid mask block header")
    records_start = MASK_HEADER.size
    data_start = records_start + mask_count * FRAME_COUNT * MASK_RECORD.size
    if data_start > len(block):
        raise ValueError("mask index is truncated")
    for index, (offset, length, width, height) in enumerate(MASK_RECORD.iter_unpack(block[records_start:data_start])):
        if not width or not height or length < (width * height + 7) // 8 or offset < data_start or offset + length > len(block):
            raise ValueError(f"invalid mask record {index}")
    return {"fishBytes": fish_len, "maskBytes": mask_len, "maskCount": mask_count}


def build_asset(species: str, masks: list[dict]) -> tuple[bytes, dict]:
    metadata, raw_pack, _folder = load_species_pack(species)
    fish = validate_pack(raw_pack)
    if not masks or len(masks) > 16:
        raise ValueError("the asset format supports between 1 and 16 mask planes")
    mask_block = build_mask_block(fish, masks)
    fish_offset = HEADER.size
    mask_offset = fish_offset + len(fish)
    payload = fish + mask_block
    header = HEADER.pack(
        b"BSC3", 3, 1, HEADER.size + len(payload), fish_offset, len(fish), mask_offset,
        len(mask_block), len(masks), zlib.crc32(payload),
    )
    asset = header + payload
    info = validate_asset(asset)
    if len(asset) > ASSET_PARTITION_BYTES:
        raise ValueError(f"species asset {len(asset):,} bytes exceeds the 33867 betta partition of {ASSET_PARTITION_BYTES:,} bytes")
    info.update({"species": metadata["slug"], "displayName": metadata["displayName"]})
    return asset, info


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--species", default="betta-glow-base")
    parser.add_argument("--output", type=Path, default=ASSETS / "bettascape.bin")
    args = parser.parse_args()
    theme_data = json.loads((ROOT / "themes.json").read_text("utf-8"))
    asset, info = build_asset(args.species, theme_data["masks"])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(asset)
    print(f"validated one species pack and {info['maskCount']} animated masks")
    print(f"species: {info['displayName']} ({info['species']})")
    print(f"fish={info['fishBytes']:,} mask={info['maskBytes']:,} total={len(asset):,}/{ASSET_PARTITION_BYTES:,} bytes, CRC32 {zlib.crc32(asset[HEADER.size:]):08x}")
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
