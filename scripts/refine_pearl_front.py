"""Refine the forward-facing head surface of the pearl reference model."""
import argparse
from pathlib import Path
import sys

import bpy


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--preview",action="store_true")
    a=p.parse_args(sys.argv[sys.argv.index("--")+1:])
    work=a.work.resolve()
    work.mkdir(parents=True,exist_ok=True)
    scene=bpy.context.scene
    body=bpy.data.objects["SM_Fish_body"]
    mat=body.data.materials[0].copy()
    mat.name="Pearl body with forward color"
    body.data.materials[0]=mat
    ns,ls=mat.node_tree.nodes,mat.node_tree.links
    emit=next(n for n in ns if n.type=="EMISSION")
    original=emit.inputs["Color"].links[0].from_socket
    geo=ns.new("ShaderNodeNewGeometry")
    transform=ns.new("ShaderNodeVectorTransform")
    transform.vector_type="NORMAL"; transform.convert_from="WORLD"; transform.convert_to="OBJECT"
    ls.new(geo.outputs["Normal"],transform.inputs[0])
    normal=ns.new("ShaderNodeSeparateXYZ")
    ls.new(transform.outputs[0],normal.inputs[0])
    forward=ns.new("ShaderNodeMapRange")
    forward.interpolation_type="SMOOTHSTEP"; forward.clamp=True
    forward.inputs["From Min"].default_value=.12
    forward.inputs["From Max"].default_value=.48
    ls.new(normal.outputs["X"],forward.inputs["Value"])
    coord=ns.new("ShaderNodeTexCoord")
    pos=ns.new("ShaderNodeSeparateXYZ")
    ls.new(coord.outputs["Generated"],pos.inputs[0])
    head=ns.new("ShaderNodeMapRange")
    head.interpolation_type="SMOOTHSTEP"; head.clamp=True
    head.inputs["From Min"].default_value=.68
    head.inputs["From Max"].default_value=.86
    ls.new(pos.outputs["X"],head.inputs["Value"])
    factor=ns.new("ShaderNodeMath"); factor.operation="MULTIPLY"
    ls.new(head.outputs[0],factor.inputs[0]); ls.new(forward.outputs[0],factor.inputs[1])
    mix=ns.new("ShaderNodeMixRGB")
    ls.new(factor.outputs[0],mix.inputs[0])
    ls.new(original,mix.inputs[1])
    mix.inputs[2].default_value=(.72,.57,.40,1)
    ls.new(mix.outputs[0],emit.inputs["Color"])
    # The photographed jaw edge belongs to the body. Suppress the narrow
    # residual fin strip there so it cannot cross the face in a turn.
    fins=bpy.data.objects["SM_Fish_fins"]
    finmat=fins.data.materials[0].copy()
    finmat.name="Fin with clear head area"
    fins.data.materials[0]=finmat
    ns,ls=finmat.node_tree.nodes,finmat.node_tree.links
    shader=next(n for n in ns if n.type=="MIX_SHADER")
    alpha=shader.inputs[0].links[0].from_socket
    coord=ns.new("ShaderNodeTexCoord")
    pos=ns.new("ShaderNodeSeparateXYZ")
    ls.new(coord.outputs["Object"],pos.inputs[0])
    def ramp(socket,lo,hi):
        n=ns.new("ShaderNodeMapRange"); n.interpolation_type="SMOOTHSTEP"; n.clamp=True
        n.inputs["From Min"].default_value=lo; n.inputs["From Max"].default_value=hi
        ls.new(socket,n.inputs["Value"])
        return n.outputs[0]
    x=ramp(pos.outputs["X"],1.28,1.36)
    z=ramp(pos.outputs["Z"],.08,.14)
    cut=ns.new("ShaderNodeMath"); cut.operation="MULTIPLY"
    ls.new(x,cut.inputs[0]); ls.new(z,cut.inputs[1])
    keep=ns.new("ShaderNodeMath"); keep.operation="SUBTRACT"; keep.inputs[0].default_value=1
    ls.new(cut.outputs[0],keep.inputs[1])
    opacity=ns.new("ShaderNodeMath"); opacity.operation="MULTIPLY"
    ls.new(alpha,opacity.inputs[0]); ls.new(keep.outputs[0],opacity.inputs[1])
    ls.new(opacity.outputs[0],shader.inputs[0])
    if a.preview:
        scene.frame_set(145)
        scene.render.resolution_x=600; scene.render.resolution_y=600
        scene.camera.data.ortho_scale=4.15
        scene.render.filepath=str(work/"turn-check.png")
        bpy.ops.render.render(write_still=True)
        scene.frame_set(1)
        scene.render.filepath=str(work/"side-check.png")
        bpy.ops.render.render(write_still=True)
        return
    scene.frame_set(1)
    bpy.ops.wm.save_as_mainfile(filepath=str(work/"fish.blend"))
    scene.render.resolution_x=1200; scene.render.resolution_y=1200
    scene.camera.data.ortho_scale=4.15
    scene.render.filepath=str(work/"hero.png")
    bpy.ops.render.render(write_still=True)
    scene.render.resolution_x=256; scene.render.resolution_y=192
    scene.camera.data.ortho_scale=256/50
    (work/"raw").mkdir(exist_ok=True)
    for i in range(168):
        scene.frame_set(i+1)
        scene.render.filepath=str(work/"raw"/f"{i:03d}.png")
        bpy.ops.render.render(write_still=True)

if __name__=="__main__":
    main()
