#pragma once
#include "stage.h"
#include "theme_data.h"
#include <stdint.h>

namespace stage {
constexpr int PoseCount=168;
constexpr int MaxPatternMasks=16;
constexpr int SceneWidth=320;
constexpr int SceneHeight=240;
constexpr int SceneTop=30;

#pragma pack(push,1)
struct FrameRecord {
  uint32_t offset,length;
  int16_t dx,dy;
  uint8_t width,height;
  int8_t nx,ny;
};
struct AssetHeader {
  char magic[4];
  uint16_t version,fishCount;
  uint32_t totalBytes,fishOffset,fishBytes,maskOffset,maskBytes,maskCount,payloadCrc;
};
struct MaskFrameRecord {
  uint32_t offset,length;
  uint8_t width,height;
  uint8_t reserved[2];
};
#pragma pack(pop)
static_assert(sizeof(FrameRecord)==16,"Betta Glow frame index layout");
static_assert(sizeof(AssetHeader)==36,"BettaScape BSC3 asset header layout");
static_assert(sizeof(MaskFrameRecord)==12,"BettaScape mask record layout");

struct PackView {
  const uint8_t *data=nullptr;
  uint32_t size=0;
  FrameRecord frames[PoseCount]{};
  bool init(const uint8_t *bytes,uint32_t length);
};
struct MaskFrameView {
  const uint8_t *data=nullptr;
  uint8_t width=0,height=0;
  MaskFrameView()=default;
  MaskFrameView(const uint8_t *bytes,uint8_t w,uint8_t h):data(bytes),width(w),height(h){}
  bool sample(int x,int y) const;
};
struct MaskSet {
  const uint8_t *data=nullptr;
  uint32_t size=0;
  uint16_t count=0;
  MaskFrameView frames[MaxPatternMasks][PoseCount]{};
  bool init(const uint8_t *bytes,uint32_t length,const PackView &pack,uint32_t expectedCount);
  MaskFrameView frame(int mask,int pose) const;
};

struct Food {
  float x=0,home=0,y=0,born=0,level=0;
  int side=0;
};
struct Fish {
  float x=108,y=105,vx=16,vy=0;
  int dir=1,go=1,frame=0;
  float phase=0,tx=214,ty=97,speed=37,untilTime=4;
  float clock=0,nextFeed=0,bites=-1,bx=0,by=0;
  uint32_t turns=0,visits=0,feeds=0,eaten=0;
  int foodCount=0;
  Food food[8]{};
  char lastSource[12]="none";
  void reset();
  bool feed(int amount,const char *source);
  void step(float realDt,int speedPercent);
  void bite(float mouthX,float mouthY);
};
struct FishPose {
  int frame=0,x=0,y=0,mouthX=0,mouthY=0;
};
const char *paletteName(int palette);
const char *themeName(int theme);
bool makePose(const PackView &pack,const Fish &fish,FishPose &pose);
void buildPaletteLut(uint16_t *lut,int palette);
void renderFish(uint16_t *canvas,const PackView &pack,const Fish &fish,
                int palette,int sceneY,const uint16_t *lut,const MaskSet &masks);
}
