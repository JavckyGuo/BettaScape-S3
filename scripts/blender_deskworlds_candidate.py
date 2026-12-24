"""Headless Blender prototype inspired by the Deskworlds halfmoon fish.

Run with Blender: -b -t 4 -P scripts/blender_deskworlds_candidate.py -- --out <empty-dir>
Optional --frames 0,35,36,60,83,84 renders a small review set.
The model and animation are procedural approximations, not the upstream GLSL.
"""
import argparse
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector


def smooth(a, b, x):
    t = np.clip((x-a)/(b-a), 0, 1)
    return t*t*(3-2*t)


def profile(t):
    h = .162 + (.098-.162)*smooth(.42, 1, t)
    close = max(float(np.clip((1.03-t)/.19, 0, 1))**.8, .04)
    back = (1+.12*math.exp(-((t-.42)/.22)**2))*(1-.25*smooth(.93, 1.03, t))
    belly = (1+.16*math.exp(-((t-.30)/.19)**2))*(1-.25*smooth(.93, 1.03, t))
    xc = np.clip(t/.014, 0, 1)
    snout = math.sqrt(xc*(2-xc))*(1-.08*math.exp(-((t-.036)/.011)**2))*(.7+.3*smooth(.015,.065,t))
    brow = .24+.76*(1-(1-np.clip(t/.46,0,1))**2)
    chin = .34+.66*(1-(1-np.clip(t/.34,0,1))**1.8)
    cheek = .42+.58*(1-(1-np.clip(t/.30,0,1))**2)
    return (h*.92*back*brow*snout, h*belly*chin*snout,
            h*(.54-.14*smooth(.15,1,t))*cheek*snout*close,
            -.030*(1-smooth(0,.55,t))-.006)


def disc(theta):
    sn, cs = math.sin(theta), math.cos(theta)
    n = 2 if sn > 0 else 2.6
    radius = ((abs(cs)/.80)**n+(abs(sn)/(.57 if sn>0 else .79))**n)**(-1/n)
    radius += .012*math.sin(theta*13+1)+.007*math.sin(theta*23)
    return np.array([-.46-radius*cs, -.03+radius*sn])


def material(name, roughness, metallic, vertex=False):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = metallic
    if vertex:
        color = mat.node_tree.nodes.new("ShaderNodeVertexColor")
        color.layer_name = "FishColor"
        mat.node_tree.links.new(color.outputs["Color"], bsdf.inputs["Base Color"])
    return mat


def mesh_object(name, vertices, faces, colors, mat):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    mesh.materials.append(mat)
    for poly in mesh.polygons:
        poly.use_smooth = True
    attr = mesh.color_attributes.new(name="FishColor", type="FLOAT_COLOR", domain="POINT")
    attr.data.foreach_set("color", np.asarray(colors, dtype=np.float32).ravel())
    return obj, np.array(vertices, dtype=np.float64)


def grid_faces(n, m):
    return [(i*(m+1)+j, (i+1)*(m+1)+j, (i+1)*(m+1)+j+1, i*(m+1)+j+1)
            for i in range(n) for j in range(m)]


def body(mat):
    vertices, colors = [], []
    n, m = 170, 96
    for i in range(n+1):
        t = 1.025*i/n
        hu, hl, width, yc = profile(t)
        for j in range(m+1):
            phi = 2*math.pi*j/m
            c, s = -math.cos(phi), math.sin(phi)
            vertices.append((.5-t, s*width, yc+c*(hu if c>0 else hl)))
            # Staggered, overlapping scale edges, with a warm head and cool flank.
            row = phi/(2*math.pi)*34
            col = t*39 + .5*(int(math.floor(row)) % 2)
            fx, fy = col % 1-.5, row % 1-.5
            rim = math.exp(-((fx+.36-.55*fy*fy)/.12)**2)
            fleck = .5+.5*math.sin(math.floor(col)*17.1+math.floor(row)*31.7)
            scale = (1-.24*rim)*(.92+.08*fleck)
            warm = float(1-smooth(.10,.27,t)) * float(smooth(-.60,.35,c))
            cool = np.array([.012,.15+.05*fleck,.43+.12*fleck])
            red = np.array([.65,.035,.022])
            color = (cool*(1-warm)+red*warm)*scale
            if t<.20:
                pearl = .32*float(smooth(-.1,-.8,c))
                color = color*(1-pearl)+np.array([.42,.55,.62])*pearl
            colors.append((*color,1))
    return mesh_object("Body", vertices, grid_faces(n,m), colors, mat)


def median_fin(kind, mat):
    vertices, colors = [], []
    n, m = (40, 160) if kind == "caudal" else (36, 112)
    for i in range(n+1):
        s = i/n
        for j in range(m+1):
            a = j/m
            if kind == "caudal":
                v = 2*a-1
                theta = 1.50*v-.06-.06*max(0,-v)
                base = np.array([-.41,v*.08])
                tip = disc(theta)
                bow = .30*v
                phase = v*math.pi*6.4 + .8*math.sin(v*7) + s*.7
            elif kind == "dorsal":
                x = .03-.47*a
                hu, _hl, _w, yc = profile(.5-x)
                base = np.array([x,yc+hu-.04])
                tip = disc(2.25+( .80-2.25)*a**.9)
                tip = base+(tip-base)*(1-.55*(1-min(a/.45,1))**2)
                hang = smooth(.74,1,a)
                tip = tip*(1-hang*hang)+(base+[-.50,.14])*hang*hang
                bow = -.13-.10*hang
                phase = a*math.pi*10 + .8*s+math.sin(a*13)
            else:
                x = .17-.70*a
                _hu, hl, _w, yc = profile(.5-x)
                base = np.array([x,yc-hl+.04])
                tip = disc(-(2.25+(1.10-2.25)*a**.8))
                tip = base+(tip-base)*(1-.62*(1-min(a/.60,1))**2)
                hang = smooth(.70,1,a)
                tip = tip*(1-.85*hang*hang)+(base+[-.50,.02])*.85*hang*hang
                bow = .12+.05*hang
                phase = a*math.pi*11 + .8*s+math.sin(a*13)
            chord = tip-base
            normal = np.array([-chord[1],chord[0]])
            xy = base+s*chord+2*s*(1-s)*normal*bow
            fold = math.sin(phase)+.3*math.sin(2*phase+1.1)
            depth = .045*s**1.1*fold + .025*s*s*math.sin(a*3+1)
            vertices.append((xy[0],depth,xy[1]))
            ray = (.5+.5*math.cos(phase*3.1+s*.8))**10
            stripe = .5+.5*math.sin(phase*.53+1.2)
            red = np.array([.75,.035,.018])
            blue = np.array([.018,.19,.65])
            mix = float(smooth(.28,.82,stripe)) * (1-.55*float(smooth(.35,.80,s)))
            color = red*(1-mix)+blue*mix
            color = color*(.77+.23*(.5+.5*fold/1.3)) + np.array([.08,.25,.35])*ray
            edge = .55*float(smooth(.88,1,s))
            color = color*(1-edge)+np.array([.40,.70,.80])*edge
            colors.append((*np.clip(color,0,1),1))
    return mesh_object(kind, vertices, grid_faces(n,m), colors, mat)


def pectoral(side, mat):
    vertices, colors = [], []
    n, m = 28, 36
    for i in range(n+1):
        s = i/n
        for j in range(m+1):
            a = j/m
            length = .29*(.65+.35*math.sin(a*math.pi))
            vertices.append((.23-s*length*(.55+.40*a), side*(.075+s*length*.65),
                             -.045+s*length*(a-.65)))
            ray = .5+.5*math.cos(a*math.pi*22)
            colors.append((.20+.12*ray,.32+.16*ray,.44+.18*ray,1))
    return mesh_object("Pectoral"+str(side),vertices,grid_faces(n,m),colors,mat)


def deform(rest, tick):
    side = int(tick//84)
    local = tick-side*84
    u = max(0., (local-36)/48)
    arc = float(smooth(0,1,min(1,u*1.11)))
    phase = ((48*u-12*float(smooth(0,1,u)))/36 if u else local/36)*2*math.pi
    bend = math.sin(math.pi*arc)
    yaw = math.pi*(side+arc)+.12*math.sin(phase)
    x, y, z = rest.T
    tail = np.clip((.32-x)/1.15,0,1.6)
    offset = (.045*np.sin(phase-3.4*tail)*tail**2 + .15*bend*tail**2)
    slope = (.045*(2*tail*np.sin(phase-3.4*tail)-3.4*tail**2*np.cos(phase-3.4*tail))
             + .30*bend*tail)*(-1/1.15)
    norm = np.sqrt(1+slope*slope)
    xx = x-y*slope/norm-.06
    yy = offset+y/norm
    c, s = math.cos(yaw), math.sin(yaw)
    return np.column_stack((.06+c*xx-s*yy, s*xx+c*yy,
                            z+.012*math.sin(phase)+.025*bend*tail))


def transfer_spine(rest, skeleton, median=False):
    """Evaluate the upstream GLSL spineFrame/skin in Blender coordinates."""
    local = np.column_stack((rest[:,0],rest[:,2],-rest[:,1]))
    x = local[:,0]
    xa = x+(-.46-x)*.45*smooth(-.40,-.56,x) if median else x
    s = (.53-xa)/.058
    sc = np.clip(s,0,31-.0001)
    i = sc.astype(int)
    f = (sc-i)[:,None]
    p = np.asarray(skeleton["uSP"],dtype=float)
    t = np.asarray(skeleton["uST"],dtype=float)
    u = np.asarray(skeleton["uSU"],dtype=float)
    p0,p1,p2,p3 = p[np.maximum(i-1,0)],p[i],p[np.minimum(i+1,31)],p[np.minimum(i+2,31)]
    f2,f3 = f*f,f*f*f
    center = .5*(2*p1+(-p0+p2)*f+(2*p0-5*p1+4*p2-p3)*f2+(-p0+3*p1-3*p2+p3)*f3)
    tangent = t[i]*(1-f)+t[np.minimum(i+1,31)]*f
    tangent /= np.maximum(np.linalg.norm(tangent,axis=1,keepdims=True),1e-9)
    up = u[i]*(1-f)+u[np.minimum(i+1,31)]*f
    up -= tangent*np.sum(up*tangent,axis=1,keepdims=True)
    up /= np.maximum(np.linalg.norm(up,axis=1,keepdims=True),1e-9)
    center -= tangent*((s-sc)*.058)[:,None]
    world = (center+tangent*(x-xa)[:,None]+up*local[:,1,None]
             +np.cross(tangent,up)*local[:,2,None])
    return np.column_stack((world[:,0],-world[:,2],world[:,1]))


def project_reference_colors(parts, image_path, tick, skeleton=None):
    """Project the reference side onto both flanks as a look-development aid."""
    image = bpy.data.images.load(str(image_path.resolve()), check_existing=False)
    width, height = image.size
    if (width,height) != (256,192):
        raise ValueError("Reference texture must be 256x192")
    raw = np.empty(width*height*4, dtype=np.float32)
    image.pixels.foreach_get(raw)
    pixels = raw.reshape(height,width,4)[::-1,:,:3]
    # PNG pixel buffers may be exposed as display-referred values by bpy.
    pixels = np.where(pixels <= .04045, pixels/12.92, ((pixels+.055)/1.055)**2.4)
    focal = 96/math.tan(math.radians(15))
    for obj, rest in parts:
        world = (transfer_spine(rest,skeleton,obj.name in ("caudal","dorsal","anal"))
                 if skeleton else deform(rest,tick))
        depth = 4.75-np.abs(world[:,1])
        px = 128+focal*world[:,0]/depth
        py = 96-focal*world[:,2]/depth
        x, y = np.rint(px).astype(int), np.rint(py).astype(int)
        colors = np.empty(len(rest)*4, dtype=np.float32)
        attr = obj.data.color_attributes["FishColor"]
        attr.data.foreach_get("color",colors)
        colors = colors.reshape(-1,4)
        # Fill edges from the closest visible reference pixel within three pixels.
        best = np.full(len(rest),np.inf)
        for dy in range(-3,4):
            for dx in range(-3,4):
                xx, yy = x+dx, y+dy
                valid = (xx>=0)&(xx<width)&(yy>=0)&(yy<height)
                ix, iy = np.clip(xx,0,width-1), np.clip(yy,0,height-1)
                sample = pixels[iy,ix]
                distance = (xx-px)**2+(yy-py)**2
                take = valid & (sample.max(axis=1)>.006) & (distance<best)
                colors[take,:3] = sample[take]
                best[take] = distance[take]
        attr.data.foreach_set("color",colors.ravel())
    bpy.data.images.remove(image)


def reference_material(mat):
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    color = next(n for n in nodes if n.bl_idname=="ShaderNodeVertexColor")
    emission = nodes.new("ShaderNodeEmission")
    links.new(color.outputs["Color"],emission.inputs["Color"])
    mix = nodes.new("ShaderNodeMixShader")
    mix.inputs[0].default_value=.72
    links.new(nodes.get("Principled BSDF").outputs[0],mix.inputs[1])
    links.new(emission.outputs[0],mix.inputs[2])
    links.new(mix.outputs[0],nodes.get("Material Output").inputs["Surface"])


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--frames", default="all")
    p.add_argument("--ticks", type=Path, help="anchors.json from the reference render for identical sampling")
    p.add_argument("--spine", type=Path, help="spine.json from the Deskworlds reference render")
    p.add_argument("--reference-texture", type=Path, help="project a side-view reference PNG onto the model")
    args = p.parse_args(sys.argv[sys.argv.index("--")+1:])
    out = args.out.resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError("Output directory must be empty")
    (out/"frames").mkdir(parents=True, exist_ok=True)
    ticks = json.loads(args.ticks.read_text("utf-8"))["ticks"] if args.ticks else list(range(168))
    spine = json.loads(args.spine.read_text("utf-8")) if args.spine else None
    if len(ticks)!=168 or (spine is not None and len(spine)!=168):
        raise ValueError("Reference data must contain 168 frames")
    ids = list(range(168)) if args.frames=="all" else [int(x) for x in args.frames.split(",")]
    if any(i<0 or i>=168 for i in ids) or len(set(ids)) != len(ids):
        raise ValueError("Invalid frame numbers")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    skin = material("Iridescent scales", .30, .38, True)
    fin = material("Fin rays", .39, .17, True)
    parts = [body(skin)] + [median_fin(k,fin) for k in ("caudal","dorsal","anal")]
    membrane = material("Translucent pectoral fins", .38, .10, True)
    nodes = membrane.node_tree.nodes
    links = membrane.node_tree.links
    transparent = nodes.new("ShaderNodeBsdfTransparent")
    mix = nodes.new("ShaderNodeMixShader")
    mix.inputs[0].default_value = .22
    links.new(transparent.outputs[0], mix.inputs[1])
    links.new(nodes.get("Principled BSDF").outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], nodes.get("Material Output").inputs["Surface"])
    parts += [pectoral(side,membrane) for side in (-1,1)]
    if args.reference_texture:
        project_reference_colors(parts, args.reference_texture, ticks[0], spine[0] if spine else None)
        reference_material(skin)
        reference_material(fin)
    eye_mat = material("Obsidian eyes", .13, .35)
    eye_mat.node_tree.nodes.get("Principled BSDF").inputs["Base Color"].default_value = (.008,.012,.018,1)
    eyes = []
    for side in (-1,1):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=16, radius=.037)
        obj = bpy.context.object
        obj.name = "Eye"
        obj.data.materials.append(eye_mat)
        for face in obj.data.polygons:
            face.use_smooth=True
        eyes.append((obj,np.array([[.37,side*.070,.024]])))
    camera = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    bpy.context.collection.objects.link(camera)
    camera.location=(0,-4.75,0)
    camera.rotation_euler=(Vector((0,0,0))-camera.location).to_track_quat("-Z","Y").to_euler()
    camera.data.type="PERSP"
    camera.data.sensor_fit="VERTICAL"
    camera.data.sensor_height=32
    camera.data.lens=32/(2*math.tan(math.radians(15)))
    scene.camera=camera
    for name, pos, energy, size, color in [
        ("Key",(1,-3,3),420,3,(1,.91,.82)),
        ("Fill",(-2,-2,.5),180,2,(.55,.75,1)),
        ("Rim",(-1,2,2),350,2,(.55,.75,1))]:
        light=bpy.data.objects.new(name,bpy.data.lights.new(name,"AREA"))
        bpy.context.collection.objects.link(light)
        light.location=pos
        light.rotation_euler=(-light.location).to_track_quat("-Z","Y").to_euler()
        light.data.energy=energy
        light.data.size=size
        light.data.color=color
        if hasattr(light.data, "use_shadow"):
            light.data.use_shadow=False
    scene.world=bpy.data.worlds.new("Black")
    scene.world.use_nodes=True
    scene.world.node_tree.nodes["Background"].inputs["Strength"].default_value=0
    scene.render.engine="BLENDER_EEVEE"
    scene.render.resolution_x,scene.render.resolution_y=256,192
    scene.render.resolution_percentage=100
    scene.render.image_settings.file_format="PNG"
    scene.render.image_settings.color_mode="RGB"
    scene.view_settings.view_transform="Standard"
    scene.view_settings.exposure=0 if args.reference_texture else -.6
    anchors={"canvas":[256,192],"origin":[128,96],"mouths":[],"tails":[],"ticks":[]}
    for i in ids:
        tick=ticks[i]
        for obj, rest in parts:
            coords=(transfer_spine(rest,spine[i],obj.name in ("caudal","dorsal","anal"))
                    if spine else deform(rest,tick)).astype(np.float32)
            obj.data.vertices.foreach_set("co",coords.ravel())
            obj.data.update()
        for obj, rest in eyes:
            obj.location=Vector((transfer_spine(rest,spine[i]) if spine else deform(rest,tick))[0])
        bpy.context.view_layer.update()
        mouth_rest=np.array([[.49,0,-.034]])
        tail_rest=np.array([[-1.26,0,-.03]])
        mouth=(transfer_spine(mouth_rest,spine[i]) if spine else deform(mouth_rest,tick))[0]
        tail=(transfer_spine(tail_rest,spine[i],True) if spine else deform(tail_rest,tick))[0]
        def project(point):
            v=world_to_camera_view(scene,camera,Vector(point))
            return [round(v.x*256),round((1-v.y)*192)]
        anchors["mouths"].append(project(mouth))
        tx,ty=project(tail)
        anchors["tails"].append([tx-128,ty-96])
        anchors["ticks"].append(tick)
        scene.render.filepath=str(out/"frames"/f"{i:03d}.png")
        bpy.ops.render.render(write_still=True)
        print("Rendered candidate",i,flush=True)
    anchors["frameIds"]=ids
    (out/"anchors.json").write_text(json.dumps(anchors,indent=2)+"\n","utf-8")


if __name__ == "__main__":
    main()
