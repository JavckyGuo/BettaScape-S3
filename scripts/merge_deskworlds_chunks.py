#!/usr/bin/env python3
"""Merge deterministic, consecutive shader-capture chunks into one sequence."""
import argparse
import json
import shutil
from pathlib import Path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("chunks",type=Path,nargs="+")
    args=parser.parse_args()
    out=args.out.resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError("Output directory must be empty")
    records=[]
    for folder in args.chunks:
        meta=json.loads((folder/"geometry.json").read_text("utf-8"))
        anchors=json.loads((folder/"anchors.json").read_text("utf-8"))
        spine=json.loads((folder/"spine.json").read_text("utf-8"))
        if len(spine)!=meta["frames"] or any(len(anchors[k])!=meta["frames"] for k in ("mouths","tails","ticks")):
            raise ValueError(f"Inconsistent metadata in {folder}")
        if (folder/"geometry.bin").stat().st_size!=meta["frames"]*meta["frameBytes"]:
            raise ValueError(f"Invalid geometry length in {folder}")
        records.append((meta["startFrame"],folder,meta,anchors,spine))
    records.sort(key=lambda row:row[0])
    template=records[0][2]
    expected=0
    for start,folder,meta,_,_ in records:
        if start!=expected or any(meta[k]!=template[k] for k in ("format","frameBytes","parts","atlas")):
            raise ValueError(f"Gap, overlap or incompatible layout at {folder}")
        expected+=meta["frames"]
    if expected!=168:
        raise ValueError("Chunks must cover frames 0 through 167")
    (out/"frames").mkdir(parents=True,exist_ok=True)
    (out/"atlas").mkdir()
    anchors={"canvas":[256,192],"origin":[128,96],"mouths":[],"tails":[],"ticks":[]}
    spine=[]
    with (out/"geometry.bin").open("xb") as dest:
        for start,folder,meta,a,s in records:
            with (folder/"geometry.bin").open("rb") as src:
                shutil.copyfileobj(src,dest)
            for i in range(start,start+meta["frames"]):
                name=f"{i:03d}.png"
                for kind in ("frames","atlas"):
                    shutil.copyfile(folder/kind/name,out/kind/name)
            for key in ("mouths","tails","ticks"):
                anchors[key].extend(a[key])
            spine.extend(s)
    meta={**template,"startFrame":0,"frames":168}
    for name,value in (("geometry.json",meta),("anchors.json",anchors),("spine.json",spine)):
        (out/name).write_text(json.dumps(value,separators=(",",":"))+"\n","utf-8")
    print(f"Merged 168 frames into {out}")


if __name__=="__main__":
    main()
