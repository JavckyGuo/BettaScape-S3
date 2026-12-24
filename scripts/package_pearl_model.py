"""Package the rendered pearl reference model as an unpublished species draft."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import zlib

from PIL import Image, ImageDraw
from photo_blender_species import finalize_frames
from species_pack import encode_frames, species_draft_folder, validate_species_dir
from build_assets import HEADER, ASSET_PARTITION_BYTES, build_mask_block, validate_asset, validate_pack

ROOT=Path(__file__).resolve().parents[1]


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--image","--source",dest="source",type=Path,required=True)
    p.add_argument("--source-kind",choices=("photo","glb"),default="photo")
    p.add_argument("--species",required=True)
    p.add_argument("--name",required=True)
    a=p.parse_args()
    dest=species_draft_folder(a.species)
    if dest.exists() or (ROOT/"species-packs"/a.species).exists():
        raise FileExistsError(dest)
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.mkdir()
    finalize_frames(a.work/"raw",dest/"poses")
    shutil.copyfile(a.work/"anchors.json",dest/"anchors.json")
    files=("fish.blend","hero.png") if a.source_kind=="glb" else ("fish.blend","baked.png","hero.png")
    for file in files:
        shutil.copyfile(a.work/file,dest/file)
    size,digest=encode_frames(dest/"poses",dest/"anchors.json",dest/"fish.pack")
    validate_pack(dest/"fish.pack")
    source_hash=hashlib.sha256(a.source.read_bytes()).hexdigest()
    source=({"kind":"glb-model","modelSha256":source_hash} if a.source_kind=="glb" else
            {"kind":"reference-specific-loft-and-fin-model","imageSha256":source_hash,
             "imageFileCopied":False})
    method=("Imported GLB with procedural swim and turn animation" if a.source_kind=="glb"
            else "Lofted body and folded fin membrane with baked reference texture")
    meta={"schemaVersion":1,"slug":a.species,"displayName":a.name,
          "source":source,
          "animation":{"frameCount":168,"format":"bettascape-rgb565-strips-v1",
                       "method":method,
                       "canvas":[256,192],"origin":[128,96]},
          "files":{"animation":"fish.pack","poseFrames":"poses/"},
          "sha256":{"fishPack":digest}}
    (dest/"species.json").write_text(json.dumps(meta,ensure_ascii=False,indent=2)+"\n","utf-8")
    validate_species_dir(dest)
    pack=(dest/"fish.pack").read_bytes()
    masks=json.loads((ROOT/"themes.json").read_text("utf-8"))["masks"]
    block=build_mask_block(pack,masks)
    payload=pack+block
    asset=HEADER.pack(b"BSC3",3,1,HEADER.size+len(payload),HEADER.size,len(pack),
                      HEADER.size+len(pack),len(block),len(masks),zlib.crc32(payload))+payload
    validate_asset(asset)
    if len(asset)>ASSET_PARTITION_BYTES:
        raise ValueError("Device asset exceeds partition")
    (dest/"bettascape.bin").write_bytes(asset)
    frames=[]
    for i in range(168):
        with Image.open(dest/"poses"/f"{i:03d}.png") as im:
            bg=Image.new("RGB",im.size)
            bg.paste(im,mask=im.getchannel("A"))
            frames.append(bg)
    frames[0].save(dest/"preview.gif",save_all=True,append_images=frames[1:],duration=40,loop=0)
    selected=[0,6,12,36,48,60,72,84,120,132,144,167]
    sheet=Image.new("RGB",(768,4*214))
    draw=ImageDraw.Draw(sheet)
    for j,i in enumerate(selected):
        x,y=(j%3)*256,(j//3)*214
        sheet.paste(frames[i],(x,y+22))
        draw.text((x+6,y+4),f"Frame {i:03d}",fill="white")
    sheet.save(dest/"timeline.png")
    print(f"Draft {dest} | fish.pack {size:,} B | BSC3 {len(asset):,}/{ASSET_PARTITION_BYTES:,} B")

if __name__=="__main__":
    main()
