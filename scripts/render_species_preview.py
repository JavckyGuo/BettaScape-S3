#!/usr/bin/env python3
"""Render a black-background swim-and-feed preview for one species package."""
from pathlib import Path
import argparse
import json
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from species_pack import load_species_pack, species_draft_folder, validate_species_dir
import render_preview as renderer


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--species", required=True)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--palette", type=int, default=0)
    parser.add_argument("--draft", action="store_true", help="render an unconfirmed package from species-packs/.drafts")
    args = parser.parse_args()
    if args.draft:
        folder = species_draft_folder(args.species)
        metadata, _data = validate_species_dir(folder)
    else:
        metadata, _data, folder = load_species_pack(args.species)
    output = args.output_dir or folder / "preview"
    output.mkdir(parents=True, exist_ok=True)
    pack = renderer.Pack(folder / "fish.pack")
    masks = renderer.Masks(pack)
    fish = renderer.Fish()
    frames = []
    for frame_index in range(renderer.FRAMES):
        now = frame_index / renderer.FPS
        if abs(now - renderer.FEED_AT) < 0.5 / renderer.FPS:
            fish.feed(3)
        fish.step(1 / renderer.FPS, 100)
        pose = fish.pose(pack)
        fish.bite(pose[3], pose[4])
        frames.append(renderer.render(pack, pack, masks, fish, args.palette))
    still = output / "still.png"
    gif = output / "swim-feed.gif"
    video = output / "swim-feed.mp4"
    frames[0].save(still)
    gif_frames = [frame.convert("P", palette=renderer.Image.Palette.ADAPTIVE, colors=256) for frame in frames[::2]]
    gif_frames[0].save(gif, save_all=True, append_images=gif_frames[1:], duration=67, loop=0, disposal=2, optimize=True)
    with tempfile.TemporaryDirectory(prefix="bettascape-preview-", dir=output) as temp:
        frame_dir = Path(temp)
        for index, frame in enumerate(frames):
            frame.save(frame_dir / f"frame_{index:04d}.png")
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-framerate", str(renderer.FPS),
            "-i", str(frame_dir / "frame_%04d.png"), "-vf", "scale=720:720:flags=neighbor",
            "-c:v", "libx264", "-preset", "slow", "-crf", "18", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", str(video),
        ], check=True)
    contact_sheet = output / "timeline-contact-sheet.png"
    cell_w = cell_h = 240
    label_h = 24
    sheet = renderer.Image.new("RGB", (cell_w * 3, (cell_h + label_h) * 3), (8, 8, 12))
    draw = renderer.ImageDraw.Draw(sheet)
    for second in range(9):
        x = (second % 3) * cell_w
        y = (second // 3) * (cell_h + label_h)
        sheet.paste(frames[second * renderer.FPS], (x, y))
        draw.text((x + 8, y + cell_h + 3), f"{second}s", fill="white")
    sheet.save(contact_sheet)
    report = {
        "species": metadata["slug"],
        "displayName": metadata["displayName"],
        "fps": renderer.FPS,
        "durationSeconds": renderer.DURATION,
        "paletteIndex": args.palette,
        "feedingPreviewAtSeconds": renderer.FEED_AT,
        "requiresUserConfirmation": True,
        "files": {
            "still": still.name,
            "gif": gif.name,
            "video": video.name,
            "timelineContactSheet": contact_sheet.name,
        },
    }
    motion_contact_sheet = output / "motion-contact-sheet.png"
    if motion_contact_sheet.is_file():
        report["files"]["motionContactSheet"] = motion_contact_sheet.name
    (output / "preview.json").write_text(json.dumps(report, indent=2) + "\n", "utf-8")
    for path in (still, gif, video, contact_sheet):
        print(f"{path} ({path.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
