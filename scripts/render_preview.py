#!/usr/bin/env python3
"""Render a deterministic screen preview from BettaScape-S3 firmware assets and motion logic."""
from dataclasses import dataclass
from pathlib import Path
import json, math, random, struct, subprocess, tempfile
from PIL import Image, ImageDraw, ImageFont
from build_assets import MASK_HEADER, MASK_RECORD, build_mask_block

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'assets'
OUT = ROOT / 'preview'
W = H = 240
SCENE_TOP = 30
FPS = 30
DURATION = 9.0
FRAMES = int(FPS * DURATION)
FEED_AT = 4.0
PACK_INDEX = struct.Struct('<IIhhBBbb')
THEMES = json.loads((ROOT/'themes.json').read_text('utf-8'))
PALETTES = [palette for theme in THEMES['themes'] for palette in theme['palettes']]
PALETTE_NAMES = [palette['name'] for palette in PALETTES]
STOPS = (0.0, 0.38, 0.78, 1.0)
def parse_stops(colors): return [[int(color[i:i+2],16) for i in (1,3,5)] for color in colors]
MAPS = [(parse_stops(item['body']),parse_stops(item['fins'])) for item in PALETTES]
def clamp(value, low, high): return max(low, min(high, value))
def rgb565(r,g,b): return ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)
def to_rgb(pixel): return (((pixel >> 11) & 31) * 255 // 31, ((pixel >> 5) & 63) * 255 // 63, (pixel & 31) * 255 // 31)
def channel_ramp(colors, channel, value):
    index = 0
    while index < 2 and value > STOPS[index + 1]: index += 1
    t = clamp((value - STOPS[index]) / (STOPS[index + 1] - STOPS[index]), 0.0, 1.0)
    return colors[index][channel] + (colors[index + 1][channel] - colors[index][channel]) * t
def recolor(pixel, palette):
    body, fins = MAPS[palette]
    r = ((pixel >> 11) & 31) / 31.0; g = ((pixel >> 5) & 63) / 63.0; b = (pixel & 31) / 31.0
    value = max(r,g,b); weight = clamp(0.5 + 2.0 * (r-b), 0.0, 1.0)
    out = [channel_ramp(body,c,value)*weight + channel_ramp(fins,c,value)*(1-weight) for c in range(3)]
    low = min(r,g,b); white = clamp((low-0.36)*1.45,0.0,0.85); pearl = clamp((g-0.28)*1.45,0.0,1.0)
    lift = max(white, pearl*0.30)
    out = [v + (255-v)*lift for v in out]
    brightness = min(1.0, value*4.0)
    return rgb565(*(int(clamp(v*brightness,0.0,255.0)+0.5) for v in out))
@dataclass
class Frame:
    offset:int; length:int; dx:int; dy:int; width:int; height:int; nx:int; ny:int
class Pack:
    def __init__(self, path):
        self.data = path.read_bytes()
        self.frames = [Frame(*PACK_INDEX.unpack_from(self.data, i*PACK_INDEX.size)) for i in range(168)]
    def draw(self, canvas, pose, palette, masks):
        frame = self.frames[pose[0]]; at = frame.offset; out = canvas.load()
        pattern = PALETTES[palette].get('pattern')
        for top in range(0, frame.height, 18):
            left, width = self.data[at], self.data[at+1]; at += 2
            rows = min(18, frame.height-top)
            for row in range(rows):
                src = at + row*width*2; src_y = pose[2] + top + row
                dst_y = SCENE_TOP + (src_y*3)//4
                if not 0 <= dst_y < H: continue
                for col in range(width):
                    pixel = struct.unpack_from('<H', self.data, src+col*2)[0]
                    if not pixel: continue
                    src_x = pose[1] + left + col; dst_x = (src_x*3)//4
                    if 0 <= dst_x < W:
                        color = recolor(pixel,palette)
                        mask_x, mask_y = left+col, top+row
                        if pattern == 'butterfly' and masks.sample(0,pose[0],mask_x,mask_y): color = rgb565(0xec,0xf7,0xff)
                        out[dst_x,dst_y] = to_rgb(color)
            at += width*rows*2

class Masks:
    def __init__(self, pack):
        block = build_mask_block(pack.data, THEMES['masks'])
        _magic, count, frames = MASK_HEADER.unpack_from(block)
        start = MASK_HEADER.size
        self.records = [[None]*frames for _ in range(count)]
        for index, record in enumerate(MASK_RECORD.iter_unpack(block[start:start+count*frames*MASK_RECORD.size])):
            self.records[index//frames][index%frames] = record
        self.data = block
    def sample(self, mask, frame, x, y):
        if mask >= len(self.records): return False
        offset,length,width,height = self.records[mask][frame]
        if x >= width or y >= height: return False
        bit = y*width+x
        return bool(self.data[offset+(bit>>3)] & (1 << (bit&7)))
@dataclass
class Food:
    x:float; home:float; y:float; born:float; level:float; side:int
class Fish:
    def __init__(self, seed=33867):
        self.rng=random.Random(seed); self.x=108.0; self.y=105.0; self.vx=16.0; self.vy=0.0
        self.dir=1; self.go=1; self.frame=0; self.phase=0.0; self.tx=214.0; self.ty=97.0; self.speed=37.0; self.until=4.0
        self.clock=0.0; self.next_feed=0.0; self.bites=-1.0; self.bx=0.0; self.by=0.0; self.food=[]
    def feed(self, amount=3):
        if self.food or self.clock < self.next_feed: return False
        side=1 if self.x<160 else -1; first=self.rng.randint(70,78)
        self.food=[Food(160+side*(first+8*i),160+side*(first+8*i),4.0,self.clock+i*0.095,self.rng.randint(62,85),side) for i in range(amount)]
        self.go=side; self.next_feed=self.clock+2.5; return True
    def step(self, real_dt, speed=100):
        dt=min(0.066,max(0.0,real_dt)*speed*0.01); self.clock+=dt
        for pellet in self.food:
            age=self.clock-pellet.born
            if age>=0:
                pellet.y=min(125.0,4+min(age,1)*(pellet.level-4)+max(0,age-1)*3.5)
                pellet.x=pellet.home+2*math.sin(age*2.3+pellet.home)
        pellet=self.food[0] if self.food else None
        if pellet: self.go=pellet.side
        elif self.phase<36 and self.go==self.dir and (self.clock>self.until or (abs(self.tx-self.x)<6 and abs(self.ty-self.y)<10)):
            sign=self.dir
            if self.x>200: sign=-1
            elif self.x<120: sign=1
            elif self.rng.random()<0.54: sign=-sign
            self.go=sign; self.tx=clamp(self.x+sign*self.rng.uniform(38,136),89,231); self.ty=self.rng.uniform(70,140)
            self.speed=self.rng.randint(24,54); self.until=self.clock+self.rng.uniform(3.2,6.3)
        turning=self.phase>=36
        rate=(34 if pellet else 29) if turning else (33 if pellet else 25+4*math.sin(self.clock*1.3))
        self.phase+=min(1.0,dt*rate)
        if self.phase>=84:
            self.phase-=84; self.dir=-self.dir
            if not pellet: self.until=self.clock+abs(self.tx-self.x)/self.speed+1.3
        elif not turning and self.phase>=36 and self.go==self.dir: self.phase-=36
        self.frame=(0 if self.dir==1 else 84)+int(self.phase)
        target_x=self.tx; target_y=self.ty; limit=self.speed
        if pellet:
            target_x=pellet.x-pellet.side*65; target_y=max(61,pellet.y); limit=96
        else: target_y+=4*math.sin(self.clock*1.85)
        bank=max(0,(self.phase-36)/48); target_vx=clamp((target_x-self.x)*(4.2 if pellet else 1.8),-limit,limit)
        if bank>0:
            target_vx=math.cos(bank*math.pi)*self.dir*24; target_y=self.y-7*math.sin(bank*math.pi)
        elif self.dir!=self.go: target_vx=self.dir*5
        target_vy=clamp((target_y-self.y)*(4.3 if pellet else 1.65),-limit,limit)
        self.vx+=clamp(target_vx-self.vx,-dt*(285 if pellet else 95),dt*(285 if pellet else 95))
        self.vy+=clamp(target_vy-self.vy,-dt*(270 if pellet else 78),dt*(270 if pellet else 78))
        self.x=clamp(self.x+self.vx*dt,84,236); self.y=clamp(self.y+self.vy*dt,55,149)
    def pose(self, pack):
        f=pack.frames[self.frame]
        x=math.floor(self.x+0.88*f.nx+0.5); y=math.floor(self.y+0.5)
        x=max(2-f.dx,min(318-f.width-f.dx,x)); y=max(2-f.dy,min(238-f.height-f.dy,y))
        return (self.frame,x+f.dx,y+f.dy,x+f.nx,y+f.ny)
    def bite(self, mouth_x, mouth_y):
        if not self.food or self.phase>=36 or self.dir!=self.food[0].side or self.clock-self.bites<0.23: return
        pellet=self.food[0]; dx=pellet.x-mouth_x; dy=pellet.y-mouth_y
        if dx*dx+dy*dy>49: return
        self.food.pop(0); self.bites=self.clock; self.bx=mouth_x; self.by=mouth_y
        if not self.food:
            self.next_feed=max(self.clock+1.4,self.next_feed); self.tx=self.x; self.ty=self.rng.randint(90,125); self.until=self.clock+0.7
def draw_dot(image,x,y,radius,color):
    pix=image.load()
    for dy in range(-radius,radius+1):
        for dx in range(-radius,radius+1):
            if dx*dx+dy*dy<=radius*radius and 0<=x+dx<W and 0<=y+dy<H: pix[x+dx,y+dy]=color
def render(pack_reef, pack_pink, masks, fish, palette, scene_y=0):
    pack=pack_reef
    image=Image.new('RGB',(W,H),(0,0,0)); pose=fish.pose(pack); pack.draw(image,pose,palette,masks)
    for pellet in fish.food:
        if pellet.born>fish.clock: continue
        x=int(pellet.x*0.75); y=SCENE_TOP+scene_y+int(pellet.y*0.75)
        draw_dot(image,x,y,3,to_rgb(rgb565(0xcc,0x70,0x41)))
        draw_dot(image,x-1,y-1,1,to_rgb(rgb565(0xff,0xdb,0x9b)))
    age=fish.clock-fish.bites
    if age<0.21:
        radius=age*37.5
        for j in range(1,6):
            angle=j*1.25663706
            c=(0xff,0xdb,0x96) if age<0.12 else (0x92,0x57,0x34)
            draw_dot(image,int(fish.bx*0.75+radius*math.cos(angle)),SCENE_TOP+scene_y+int(fish.by*0.75+radius*math.sin(angle)),1,c)
    return image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
def main():
    OUT.mkdir(parents=True,exist_ok=True)
    reef=Pack(ASSETS/'reef.pack'); pink=Pack(ASSETS/'pink.pack'); masks=Masks(reef); fish=Fish()
    frames=[]; still_reef=None
    for frame_index in range(FRAMES):
        now=frame_index/FPS
        if abs(now-FEED_AT)<0.5/FPS: fish.feed(3)
        palette=min(len(PALETTES)-1,int(now/0.75))
        fish.step(1/FPS,100)
        pose_pack=reef
        pose=fish.pose(pose_pack); fish.bite(pose[3],pose[4])
        image=render(reef,pink,masks,fish,palette)
        if frame_index==0: still_reef=image.copy()
        frames.append(image)
    still_reef.save(OUT/'BettaScape-S3-preview-reef.png')
    gif_frames=[frame.convert('P',palette=Image.Palette.ADAPTIVE,colors=256) for frame in frames[::2]]
    gif_frames[0].save(OUT/'BettaScape-S3-preview.gif',save_all=True,append_images=gif_frames[1:],duration=67,loop=0,disposal=2,optimize=True)
    with tempfile.TemporaryDirectory(prefix='bettascape-frames-',dir=OUT) as temp:
        folder=Path(temp)
        for i,frame in enumerate(frames): frame.save(folder/f'frame_{i:04d}.png')
        subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y','-framerate',str(FPS),'-i',str(folder/'frame_%04d.png'),'-vf','scale=720:720:flags=neighbor','-c:v','libx264','-preset','slow','-crf','18','-pix_fmt','yuv420p','-movflags','+faststart',str(OUT/'BettaScape-S3-preview.mp4')],check=True)
    font_path=Path('C:/Windows/Fonts/msyh.ttc')
    font=ImageFont.truetype(str(font_path),20) if font_path.exists() else ImageFont.load_default()
    small=ImageFont.truetype(str(font_path),16) if font_path.exists() else ImageFont.load_default()
    sheet=Image.new('RGB',(4*280+32,3*300+86),(9,13,21)); draw=ImageDraw.Draw(sheet)
    draw.text((24,18),'BettaScape-S3  ·  双主题十二款配色',font=font,fill=(226,236,250))
    # Use a common representative pose for a direct color comparison.
    demo=Fish()
    for _ in range(40): demo.step(1/FPS,100)
    for i,name in enumerate(PALETTE_NAMES):
        row,col=divmod(i,4); x=16+col*280; y=66+row*300
        tile=render(reef,pink,masks,demo,i)
        sheet.paste(tile,(x+20,y+2))
        draw.text((x+20,y+250),name,font=small,fill=(203,218,239))
    sheet.save(OUT/'BettaScape-S3-palette-sheet.png')
    thai_sheet=Image.new('RGB',(3*280+32,2*300+86),(9,13,21)); thai_draw=ImageDraw.Draw(thai_sheet)
    thai_draw.text((24,18),'BettaScape-S3  ·  泰国观赏主题六款配色',font=font,fill=(226,236,250))
    for i,name in enumerate(PALETTE_NAMES[6:12]):
        row,col=divmod(i,3); x=16+col*280; y=66+row*300
        tile=render(reef,pink,masks,demo,i+6)
        thai_sheet.paste(tile,(x+20,y+2))
        thai_draw.text((x+20,y+250),name,font=small,fill=(203,218,239))
    thai_sheet.save(OUT/'BettaScape-S3-thai-theme-v3.png')
    for path in sorted(OUT.glob('BettaScape-S3-*')): print(path.name, f'{path.stat().st_size:,} bytes')
if __name__=='__main__': main()

