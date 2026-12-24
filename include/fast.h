#pragma once
#include "stage.h"
namespace stage {
// Look up a 12-bit prefix and refill by aligned 16-bit units. Each emitted
// word is ARGB565 or (when alpha is zero) a transparent span length.
struct Reader {
  const uint16_t *src,*end;
  uint32_t bits=0;
  unsigned left=0;
  explicit Reader(const uint8_t *p,const uint8_t *q):
    src(reinterpret_cast<const uint16_t*>(p)),end(reinterpret_cast<const uint16_t*>(q)){}
  inline void fill(){
    if(left<16&&src<end){bits|=uint32_t(*src++)<<left;left+=16;}
  }
  inline unsigned take(unsigned n){
    fill();unsigned result=bits&((1U<<n)-1);bits>>=n;left-=n;return result;
  }
};
inline const uint32_t *prefix(const Pack& p){
  return reinterpret_cast<const uint32_t*>(p.background()+N);
}
inline bool unpack(const Pack& p,int frame,const uint32_t *lookup,uint32_t *dst){
  Reader in(p.data()+p.offsets[frame],p.data()+p.offsets[frame+1]);
  uint32_t alpha=255u<<16;
  uint16_t prev=0;
  int remain=N;
  while(remain>0){
    in.fill();
    uint32_t word=lookup[in.bits&4095],len=word&255;
    if(len>12||!len||in.left<len)return false;
    in.bits>>=len;in.left-=len;
    unsigned sym=word>>8;
    if(sym<=65536){
      prev+=sym<65536?sym:in.take(16);
      *dst++=alpha|prev;remain--;alpha=255u<<16;
    }else if(sym==65539){
      alpha=in.take(8)<<16;
      if(!alpha)return false;
    }else if(sym==65538){
      int n=4+in.take(8);
      if(n>remain)return false;
      remain-=n;
      while(n--)*dst++=0xff0000u|prev;
    }else if(sym==65537||sym==65540){
      unsigned n=1+in.take(sym==65537?16:8);
      if(n>unsigned(remain))return false;
      *dst++=n;remain-=n;
    }else return false;
    if(in.left>31)return false;
  }
  return remain==0;
}
// 5 input pixels -> 4 output pixels. Two area samples per axis with
// 3/16 and 6/16 weights. RGB lanes have four guard bits for rounding.
inline uint32_t spread(uint16_t c){
  return (c&31u)|((c&0x7e0u)<<4)|((c&0xf800u)<<8);
}
inline uint32_t mix16(uint32_t a,uint32_t b,unsigned k){
  return ((a*(16-k)+b*k+((8u<<19)|(8u<<9)|8u))>>4)&((31u<<19)|(63u<<9)|31u);
}
inline uint16_t narrow(uint32_t t){
  return uint16_t((t&31u)|((t>>4)&0x7e0u)|((t>>8)&0xf800u));
}
constexpr int Side=240,Border=(W-Side)/2;
inline void compactScreen(uint16_t *pixels){
  // Compact forward so no unread pixel is overwritten.
  auto dst=pixels;
  constexpr unsigned weights[]={3,6,10,13};
  for(int y=0;y<Side;y++){
    const auto top=pixels+(y+y/4)*W;
    const auto bottom=top+W;
    unsigned t=weights[y&3];
    for(int x=0;x<W;x+=5){
      uint32_t a=mix16(spread(top[x]),spread(bottom[x]),t);
      for(int j=0;j<4;j++){
        uint32_t b=mix16(spread(top[x+j+1]),spread(bottom[x+j+1]),t);
        *dst++=narrow(mix16(a,b,weights[j]));
        a=b;
      }
    }
  }
}
inline void fitScreen(uint16_t *pixels){
  compactScreen(pixels);
  for(int y=Side-1;y>=0;y--){
    auto row=pixels+(y+Border)*W;
    memmove(row+Border,pixels+y*Side,Side*2);
    memset(row,0,Border*2);memset(row+Border+Side,0,Border*2);
  }
  memset(pixels,0,Border*W*2);memset(pixels+W*(H-Border),0,Border*W*2);
}
// Coordinates in displayed space -> unrotated canvas. Mirror after rotating.
inline int sourceIndex(int x,int y,int deg,bool mirror,int size=W){
  if(mirror)x=size-1-x;
  if(deg==90)return (size-1-x)*size+y;
  if(deg==180)return size*size-1-y*size-x;
  if(deg==270)return x*size+size-1-y;
  return y*size+x;
}
}
