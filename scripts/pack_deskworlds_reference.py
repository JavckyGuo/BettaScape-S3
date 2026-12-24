#!/usr/bin/env python3
"""Encode a complete reference render and compare it with the shipped reef.pack."""
import argparse
import json
import struct
import zlib
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from build_assets import (ASSET_PARTITION_BYTES, HEADER, build_mask_block,
                          validate_asset, validate_pack)

ROOT = Path(__file__).resolve().parents[1]
RECORD = struct.Struct("<IIhhBBbb")
COUNT = 168
W, H = 256, 192
OX, OY = 128, 96


def encode(directory, anchors):
    index = bytearray(COUNT * RECORD.size)
    payload = bytearray()
    for i in range(COUNT):
        rgb = np.asarray(Image.open(directory / "frames" / f"{i:03d}.png").convert("RGB"))
        if rgb.shape != (H, W, 3):
            raise ValueError(f"Unexpected image size at {i}")
        visible = rgb.max(axis=2) > 12
        ys, xs = np.nonzero(visible)
        if not len(xs):
            raise ValueError(f"Empty frame {i}")
        x0, y0, x1, y1 = int(xs.min())-2, int(ys.min())-2, int(xs.max())+3, int(ys.max())+3
        if x0 < 0 or y0 < 0 or x1 > W or y1 > H or x1-x0 > 255:
            raise ValueError(f"Frame {i} exceeds pack bounds")
        r, g, b = rgb.astype(np.uint16).transpose(2, 0, 1)
        pixels = ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)
        pixels[~visible] = 0
        image = pixels[y0:y1, x0:x1]
        block = bytearray()
        for top in range(0, y1-y0, 18):
            strip = image[top:top+18]
            occupied = np.flatnonzero(strip.any(axis=0))
            left, right = (int(occupied[0]), int(occupied[-1])+1) if len(occupied) else (0, 0)
            block.extend((left, right-left))
            block.extend(strip[:, left:right].astype("<u2").tobytes())
        mx, my = anchors["mouths"][i]
        RECORD.pack_into(index, i * RECORD.size, COUNT*RECORD.size+len(payload),
                         len(block), x0-OX, y0-OY, x1-x0, y1-y0, mx-OX, my-OY)
        payload.extend(block)
    return validate_pack(bytes(index + payload))


def decode(data):
    validate_pack(data)
    frames = []
    for i in range(COUNT):
        pos, length, dx, dy, w, h, _nx, _ny = RECORD.unpack_from(data, i*RECORD.size)
        end = pos + length
        crop = np.zeros((h, w), dtype=np.uint16)
        for top in range(0, h, 18):
            left, width = data[pos:pos+2]
            pos += 2
            rows = min(18, h-top)
            size = rows*width*2
            crop[top:top+rows, left:left+width] = np.frombuffer(data, "<u2", rows*width, pos).reshape(rows, width)
            pos += size
        if pos != end:
            raise ValueError(f"Invalid frame length {i}")
        canvas = np.zeros((H, W), dtype=np.uint16)
        x, y = OX+dx, OY+dy
        if x < 0 or y < 0 or x+w > W or y+h > H:
            raise ValueError(f"Frame {i} cannot be compared on the reference canvas")
        canvas[y:y+h, x:x+w] = crop
        frames.append(canvas)
    return np.stack(frames)


def rgb565(values):
    v = values.astype(np.uint32)
    return np.stack((((v >> 11) & 31)*255//31, ((v >> 5) & 63)*255//63,
                     (v & 31)*255//31), axis=-1).astype(np.uint8)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--render", type=Path, default=ROOT/"verification/deskworlds-reference")
    parser.add_argument("--baseline", type=Path, default=ROOT/"assets/reef.pack")
    parser.add_argument("--baseline-label", default="Existing reef.pack")
    parser.add_argument("--render-label", default="Deskworlds reference")
    parser.add_argument("--device-asset", action="store_true",
                        help="also assemble and validate a BSC3 asset in the render directory")
    args = parser.parse_args()
    anchors = json.loads((args.render/"anchors.json").read_text("utf-8"))
    if (anchors["canvas"] != [W, H] or anchors["origin"] != [OX, OY]
            or len(anchors["mouths"]) != COUNT or len(anchors["tails"]) != COUNT
            or anchors.get("frameIds", list(range(COUNT))) != list(range(COUNT))):
        raise ValueError("A complete 168-frame render is required")
    pack = encode(args.render, anchors)
    baseline_data = args.baseline.read_bytes()
    generated, baseline = decode(pack), decode(baseline_data)
    ga, ba = generated != 0, baseline != 0
    intersection = (ga & ba).sum(axis=(1, 2))
    union = (ga | ba).sum(axis=(1, 2))
    iou = intersection / np.maximum(union, 1)
    gr, br = rgb565(generated), rgb565(baseline)
    difference = np.abs(gr.astype(np.int16)-br.astype(np.int16))
    tail = np.array(anchors["tails"], dtype=float)
    tail_step = np.linalg.norm(np.diff(tail, axis=0), axis=1)
    def mouth_offsets(data):
        return np.array([RECORD.unpack_from(data, i*RECORD.size)[-2:]
                         for i in range(COUNT)], dtype=float)
    mouth_error = np.linalg.norm(mouth_offsets(pack)-mouth_offsets(baseline_data), axis=1)
    straight = np.r_[0:36, 84:120]
    turning = np.r_[36:84, 120:168]
    report = {
        "frames": COUNT, "packBytes": len(pack),
        "baseline": str(args.baseline),
        "silhouetteIoUMean": float(iou.mean()), "silhouetteIoUMin": float(iou.min()),
        "silhouetteIoUStraightMean": float(iou[straight].mean()),
        "silhouetteIoUTurnMean": float(iou[turning].mean()),
        "mouthAnchorMeanDifferencePx": float(mouth_error.mean()),
        "mouthAnchorMaxDifferencePx": float(mouth_error.max()),
        "rgbMeanAbsoluteErrorOnUnion": float(difference[ga | ba].mean()),
        "tailMaxAdjacentStepPx": float(tail_step.max()),
        "tailLoopStepPx": float(np.linalg.norm(tail[-1]-tail[0])),
        "note": "Pixel comparison uses the original fixed render canvas, before firmware movement and recoloring."
    }
    if args.device_asset:
        masks = json.loads((ROOT/"themes.json").read_text("utf-8"))["masks"]
        mask_block = build_mask_block(pack, masks)
        payload = pack+mask_block
        header = HEADER.pack(b"BSC3", 3, 1, HEADER.size+len(payload), HEADER.size,
                             len(pack), HEADER.size+len(pack), len(mask_block),
                             len(masks), zlib.crc32(payload))
        asset = header+payload
        validate_asset(asset)
        if len(asset) > ASSET_PARTITION_BYTES:
            raise ValueError("BSC3 asset exceeds the device partition")
        (args.render/"bettascape.bin").write_bytes(asset)
        report["deviceAssetBytes"] = len(asset)
        report["devicePartitionBytes"] = ASSET_PARTITION_BYTES
    (args.render/"fish.pack").write_bytes(pack)
    (args.render/"comparison.json").write_text(json.dumps(report, indent=2)+"\n", "utf-8")
    frames = []
    for i in range(COUNT):
        image = Image.new("RGB", (W*2, H+22), "black")
        image.paste(Image.fromarray(br[i]), (0, 22))
        image.paste(Image.fromarray(gr[i]), (W, 22))
        draw = ImageDraw.Draw(image)
        draw.text((6, 4), f"{args.baseline_label}  {i:03d}", fill="white")
        draw.text((W+6, 4), args.render_label, fill="white")
        frames.append(image)
    frames[0].save(args.render/"comparison.gif", save_all=True, append_images=frames[1:],
                   duration=40, loop=0, optimize=False)
    selected = [0, 18, 35, 36, 48, 60, 72, 83, 84, 119, 120, 167]
    sheet = Image.new("RGB", (W*2*2, (H+22)*6), "black")
    for j, i in enumerate(selected):
        sheet.paste(frames[i], ((j % 2)*W*2, (j//2)*(H+22)))
    sheet.save(args.render/"comparison.png")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
