#include "betta.h"
#include <algorithm>
#include <cmath>
#include <cstring>
#include <esp_system.h>

namespace stage {
namespace {
inline float clampf(float value,float lo,float hi){return value<lo?lo:value>hi?hi:value;}
inline float randomUnit(){return float(esp_random())/4294967295.0f;}
inline float randomRange(float lo,float hi){return lo+(hi-lo)*randomUnit();}
inline int randomInt(int lo,int hi){return lo+int(esp_random()%uint32_t(hi-lo+1));}
inline float steer(float value,float target,float maxStep){return value+clampf(target-value,-maxStep,maxStep);}
inline uint8_t clampByte(float v){return uint8_t(clampf(v,0,255)+.5f);}
inline uint16_t rgb565(uint8_t r,uint8_t g,uint8_t b){return uint16_t((r>>3)<<11|(g>>2)<<5|(b>>3));}
inline uint16_t read16(const uint8_t *p){return uint16_t(p[0])|(uint16_t(p[1])<<8);}
constexpr float stops[4]={0.f,.38f,.78f,1.f};
float ramp(const uint8_t colors[4][3],int channel,float value){
  int i=0;
  while(i<2&&value>stops[i+1])++i;
  const float t=clampf((value-stops[i])/(stops[i+1]-stops[i]),0,1);
  return colors[i][channel]+(colors[i+1][channel]-colors[i][channel])*t;
}
uint16_t recolor(uint16_t pixel,const PaletteStops &p){
  const float r=float((pixel>>11)&31)/31.f;
  const float g=float((pixel>>5)&63)/63.f;
  const float b=float(pixel&31)/31.f;
  const float value=std::max(r,std::max(g,b));
  const float weight=clampf(.5f+2.f*(r-b),0,1);
  float out[3];
  for(int c=0;c<3;c++){
    const float body=ramp(p.body,c,value),fins=ramp(p.fins,c,value);
    out[c]=body*weight+fins*(1-weight);
  }
  const float low=std::min(r,std::min(g,b));
  const float white=clampf((low-.36f)*1.45f,0,.85f);
  float pearl=clampf((g-.28f)*1.45f,0,1);
  const float lift=std::max(white,pearl*.30f);
  for(float &channel:out)channel+=(255.f-channel)*lift;
  const float brightness=std::min(1.f,value*4.f);
  return rgb565(clampByte(out[0]*brightness),clampByte(out[1]*brightness),clampByte(out[2]*brightness));
}
inline void dot(uint16_t *canvas,int x,int y,int radius,uint16_t color){
  for(int dy=-radius;dy<=radius;dy++)for(int dx=-radius;dx<=radius;dx++){
    if(dx*dx+dy*dy>radius*radius)continue;
    const int px=x+dx,py=y+dy;
    if(unsigned(px)<W&&unsigned(py)<H)canvas[py*W+px]=color;
  }
}
}

bool PackView::init(const uint8_t *bytes,uint32_t length){
  data=bytes;size=length;
  if(!data||size<uint32_t(PoseCount*sizeof(FrameRecord)))return false;
  uint32_t previous=PoseCount*sizeof(FrameRecord);
  for(int i=0;i<PoseCount;i++){
    memcpy(&frames[i],data+i*sizeof(FrameRecord),sizeof(FrameRecord));
    const auto &f=frames[i];
    if(f.offset!=previous||f.offset>size||f.length>size-f.offset||f.width==0||f.height==0||f.height>240)return false;
    uint32_t pos=f.offset,end=f.offset+f.length;
    for(int top=0;top<f.height;top+=18){
      if(pos+2>end)return false;
      const uint8_t left=data[pos++],width=data[pos++];
      const uint32_t rows=std::min(18,int(f.height)-top);
      if(unsigned(left)+width>f.width||pos+uint32_t(width)*rows*2>end)return false;
      pos+=uint32_t(width)*rows*2;
    }
    if(pos!=end)return false;
    previous=end;
  }
  return previous==size;
}
bool MaskFrameView::sample(int x,int y) const{
  if(!data||unsigned(x)>=width||unsigned(y)>=height)return false;
  const uint32_t bit=uint32_t(y)*width+uint32_t(x);
  return (data[bit>>3]&(1u<<(bit&7)))!=0;
}
bool MaskSet::init(const uint8_t *bytes,uint32_t length,const PackView &pack,uint32_t expectedCount){
  data=bytes;size=length;count=0;
  if(!data||length<8||memcmp(data,"MSK1",4))return false;
  const uint16_t maskCount=read16(data+4),frameCount=read16(data+6);
  if(maskCount!=expectedCount||maskCount>MaxPatternMasks||frameCount!=PoseCount)return false;
  const uint32_t tableStart=8,tableBytes=uint32_t(maskCount)*PoseCount*sizeof(MaskFrameRecord);
  const uint32_t dataStart=tableStart+tableBytes;
  if(dataStart>length)return false;
  for(uint32_t m=0;m<maskCount;m++)for(int i=0;i<PoseCount;i++){
    MaskFrameRecord record{};
    memcpy(&record,data+tableStart+(m*PoseCount+i)*sizeof(MaskFrameRecord),sizeof(record));
    const uint32_t required=(uint32_t(record.width)*record.height+7)/8;
    if(record.width!=pack.frames[i].width||record.height!=pack.frames[i].height||
       record.length<required||record.offset<dataStart||record.offset>length||record.length>length-record.offset)return false;
    frames[m][i]={data+record.offset,record.width,record.height};
  }
  count=maskCount;return true;
}
MaskFrameView MaskSet::frame(int mask,int pose) const{
  if(unsigned(mask)>=count||unsigned(pose)>=PoseCount)return {};
  return frames[mask][pose];
}

void Fish::reset(){*this=Fish{};x=108;y=105;vx=16;vy=0;dir=go=1;tx=214;ty=97;speed=37;untilTime=4;clock=0;nextFeed=0;bites=-1;}
bool Fish::feed(int amount,const char *source){
  if(foodCount>0||clock<nextFeed)return false;
  amount=std::max(1,std::min(8,amount));
  const int side=x<160?1:-1;
  const float first=float(randomInt(70,78));
  for(int i=0;i<amount;i++){
    const float pelletX=160+side*(first+8*i);
    food[i].x=pelletX;food[i].home=pelletX;food[i].y=4;
    food[i].born=clock+i*.095f;food[i].level=float(randomInt(62,85));food[i].side=side;
  }
  foodCount=amount;go=side;feeds++;nextFeed=clock+2.5f;
  if(source){strncpy(lastSource,source,sizeof(lastSource)-1);lastSource[sizeof(lastSource)-1]=0;}
  return true;
}
void Fish::step(float realDt,int speedPercent){
  const float dt=std::min(.066f,std::max(0.f,realDt)*speedPercent*.01f);
  clock+=dt;
  for(int i=0;i<foodCount;i++){
    Food &p=food[i];const float age=clock-p.born;
    if(age>=0){p.y=std::min(125.f,4+std::min(age,1.f)*(p.level-4)+std::max(0.f,age-1)*3.5f);p.x=p.home+2*std::sin(age*2.3f+p.home);}
  }
  Food *p=foodCount?&food[0]:nullptr;
  if(p)go=p->side;
  else if(phase<36&&go==dir&&(clock>untilTime||(std::fabs(tx-x)<6&&std::fabs(ty-y)<10))){
    int sign=dir;
    if(x>200)sign=-1;else if(x<120)sign=1;else if(randomUnit()<.54f)sign=-sign;
    go=sign;tx=clampf(x+sign*randomRange(38,136),89,231);ty=randomRange(70,140);speed=float(randomInt(24,54));untilTime=clock+randomRange(3.2f,6.3f);visits++;
  }
  const bool turning=phase>=36;
  const float rate=turning?(p?34.f:29.f):(p?33.f:25.f+4*std::sin(clock*1.3f));
  phase+=std::min(1.f,dt*rate);
  if(phase>=84){phase-=84;dir=-dir;turns++;if(!p)untilTime=clock+std::fabs(tx-x)/speed+1.3f;}
  else if(!turning&&phase>=36&&go==dir)phase-=36;
  frame=(dir==1?0:84)+int(phase);
  float targetX=tx,targetY=ty,limit=speed;
  if(p){targetX=p->x-p->side*65;targetY=std::max(61.f,p->y);limit=96;}
  else targetY+=4*std::sin(clock*1.85f);
  const float bank=std::max(0.f,(phase-36)/48.f);
  float targetVx=clampf((targetX-x)*(p?4.2f:1.8f),-limit,limit);
  if(bank>0){targetVx=std::cos(bank*3.14159265f)*dir*24;targetY=y-7*std::sin(bank*3.14159265f);}
  else if(dir!=go)targetVx=dir*5;
  const float targetVy=clampf((targetY-y)*(p?4.3f:1.65f),-limit,limit);
  vx=steer(vx,targetVx,dt*(p?285.f:95.f));vy=steer(vy,targetVy,dt*(p?270.f:78.f));
  x=clampf(x+vx*dt,84,236);y=clampf(y+vy*dt,55,149);
}
void Fish::bite(float mouthX,float mouthY){
  if(!foodCount||phase>=36||dir!=food[0].side||clock-bites<.23f)return;
  const float dx=food[0].x-mouthX,dy=food[0].y-mouthY;
  if(dx*dx+dy*dy>49)return;
  for(int i=1;i<foodCount;i++)food[i-1]=food[i];
  foodCount--;bites=clock;bx=mouthX;by=mouthY;eaten++;
  if(!foodCount){nextFeed=std::max(clock+1.4f,nextFeed);tx=x;ty=float(randomInt(90,125));untilTime=clock+.7f;}
}

const char *paletteName(int palette){
  return palette>=0&&palette<TotalPaletteCount?ThemePaletteNames[palette]:ThemePaletteNames[0];
}
const char *themeName(int theme){
  return theme>=0&&theme<ThemeCount?ThemeNames[theme]:ThemeNames[0];
}
bool makePose(const PackView &pack,const Fish &fish,FishPose &pose){
  if(fish.frame<0||fish.frame>=PoseCount)return false;
  const FrameRecord &f=pack.frames[fish.frame];
  int x=int(std::floor(fish.x+.88f*f.nx+.5f));
  int y=int(std::floor(fish.y+.5f));
  x=std::max(2-int(f.dx),std::min(318-int(f.width)-int(f.dx),x));
  y=std::max(2-int(f.dy),std::min(238-int(f.height)-int(f.dy),y));
  pose.frame=fish.frame;pose.x=x+f.dx;pose.y=y+f.dy;
  pose.mouthX=x+f.nx;pose.mouthY=y+f.ny;
  return true;
}
void buildPaletteLut(uint16_t *lut,int palette){
  if(palette<0||palette>=TotalPaletteCount)palette=0;
  const PaletteStops &p=PaletteMaps[palette];
  for(uint32_t i=0;i<65536;i++)lut[i]=recolor(uint16_t(i),p);
}
void renderFish(uint16_t *canvas,const PackView &pack,const Fish &fish,int palette,int sceneY,const uint16_t *lut,const MaskSet &masks){
  memset(canvas,0,N*sizeof(uint16_t));
  FishPose pose;if(!makePose(pack,fish,pose))return;
  const FrameRecord &f=pack.frames[pose.frame];
  uint32_t at=f.offset,end=f.offset+f.length;
  if(palette<0||palette>=TotalPaletteCount)palette=0;
  const bool butterfly=!strcmp(PalettePatterns[palette],"butterfly");
  const MaskFrameView edge=butterfly?masks.frame(0,pose.frame):MaskFrameView{};
  for(int top=0;top<f.height;top+=18){
    if(at+2>end)return;
    const int left=pack.data[at++],width=pack.data[at++];
    const int rows=std::min(18,int(f.height)-top);
    for(int row=0;row<rows;row++){
      const int srcY=pose.y+top+row;
      const int dstY=SceneTop+sceneY+(srcY*3)/4;
      const uint8_t *src=pack.data+at+row*width*2;
      if(unsigned(dstY)<H){
        for(int col=0;col<width;col++){
          const uint16_t source=read16(src+col*2);
          if(!source)continue;
          const int srcX=pose.x+left+col,dstX=(srcX*3)/4;
          if(unsigned(dstX)<W){
            uint16_t color=lut[source];
            const int maskX=left+col,maskY=top+row;
            if(butterfly&&edge.sample(maskX,maskY))color=rgb565(0xec,0xf7,0xff);
            canvas[dstY*W+dstX]=color;
          }
        }
      }
    }
    at+=uint32_t(width)*rows*2;
  }
  if(at!=end)return;
  for(int i=0;i<fish.foodCount;i++){
    const Food &p=fish.food[i];if(p.born>fish.clock)continue;
    const int x=int(p.x*.75f),y=SceneTop+sceneY+int(p.y*.75f);
    dot(canvas,x,y,3,rgb565(0xcc,0x70,0x41));dot(canvas,x-1,y-1,1,rgb565(0xff,0xdb,0x9b));
  }
  const float age=fish.clock-fish.bites;
  if(age<.21f){
    const float radius=age*37.5f;
    for(int j=1;j<=5;j++){
      const float angle=j*1.25663706f;
      dot(canvas,int(fish.bx*.75f+radius*std::cos(angle)),SceneTop+sceneY+int(fish.by*.75f+radius*std::sin(angle)),1,
          age<.12f?rgb565(0xff,0xdb,0x96):rgb565(0x92,0x57,0x34));
    }
  }
}
}
