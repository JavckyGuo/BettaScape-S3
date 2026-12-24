#pragma once
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <math.h>

namespace stage {
constexpr int W=240, H=240, N=W*H, Count=10, Frames=622, Fps=22;
struct Clip {
  uint16_t id, first, count, key;
  int duration() const { return 2*(count-1)*(count<30?3:1); }
  int frame(int tick) const {
    int end=count-1, period=2*end;
    int at=(tick+(2*key>end ? period-key : key))%period;
    return at>end?period-at:at;
  }
};
struct Pack {
  char magic[4];
  uint16_t w,h,fps,count,frames,ticks;
  uint32_t bgOffset, firstOffset, bytes, crc;
  Clip clip[Count];
  uint32_t offsets[Frames+1];
  const uint8_t *data() const { return reinterpret_cast<const uint8_t*>(this); }
  const uint16_t *background() const { return reinterpret_cast<const uint16_t*>(data()+bgOffset); }
  int base(int cue) const { int b=0; for(int i=0;i<cue;i++) b+=clip[i].count; return b; }
  bool valid(size_t limit) const {
    if(memcmp(magic,"STG2",4)||w!=W||h!=H||fps!=Fps||count!=Count||frames!=Frames||
        bgOffset!=sizeof(Pack)||firstOffset!=bgOffset+2*N+16384||bytes>limit||offsets[0]!=firstOffset||
        offsets[Frames]!=bytes||bytes<=firstOffset) return false;
    int t=0;
    for(const auto& c:clip){ if(c.count<2||c.key>=c.count)return false; t+=c.duration(); }
    if(base(Count)!=Frames||t!=ticks||ticks!=1388)return false;
    for(int i=0;i<Frames;i++){
      if(offsets[i+1]>bytes||offsets[i]+8>offsets[i+1]||offsets[i]%4)return false;
    }
    return true;
  }
};
static_assert(sizeof(Pack)==2604,"stage.bin layout");

struct Player {
  // phase is measured in 1/100000 of a frame. Integer accumulation avoids drift at 0.05x steps.
  int cue=0, speed=100, rotation=0, sceneY=0, portion=3;
  bool mirror=true;
  uint32_t phase=0, revision=0;
  uint64_t last=0;
  bool paused=false, repeat=false;
  int tick() const { return phase/100000; }
  float seconds() const { return phase/(100000.f*Fps); }
  void advance(const Pack& p,uint64_t now){
    uint64_t delta=now-last;
    last=now;
    if(paused)return;
    uint64_t position=phase+delta*speed*Fps;
    while(position>=p.clip[cue].duration()*100000U){
      position-=p.clip[cue].duration()*100000U;
      if(!repeat)cue=(cue+1)%Count;
    }
    phase=position;
  }
  void select(int i){ cue=i; phase=0; revision++; }
  void next(){ select((cue+1)%Count); }
  void shake(uint32_t random){select((cue+1+random%(Count-1))%Count);}
  bool moveSceneY(int delta){
    if(delta!=-5&&delta!=5)return false;
    int next=sceneY+delta;
    if(next>=-20&&next<=20){sceneY=next;revision++;}
    return true;
  }
  int absolute(const Pack& p,int ahead=0) const {
    int i=cue, k=tick()+ahead;
    while(k>=p.clip[i].duration()){
      k-=p.clip[i].duration(); if(!repeat)i=(i+1)%Count;
    }
    return p.base(i)+p.clip[i].frame(k);
  }
};
enum class KeyAction { none,next,mode };
struct Key {
  bool raw=false,down=false,held=false;
  uint32_t changed=0,pressed=0;
  KeyAction sample(bool level,uint32_t now){
    if(level!=raw){raw=level;changed=now;}
    if(raw!=down && now-changed>=25){
      down=raw;
      if(down){ pressed=now;held=false; }
      else if(!held)return KeyAction::next;
    }
    if(down&&!held&&now-pressed>=800){ held=true;return KeyAction::mode; }
    return KeyAction::none;
  }
};

// PWR is independent from PLUS. A qualified press held for 3 s shuts down.
// The initial level is seeded so holding PWR during cold boot cannot turn it
// straight back off before the user releases it.
struct PwrKey {
  bool raw=false,down=false,triggered=false;
  uint32_t changed=0,pressed=0;
  void begin(bool isPressed,uint32_t now){
    raw=down=isPressed;changed=pressed=now;triggered=isPressed;
  }
  bool sample(bool isPressed,uint32_t now){
    if(isPressed!=raw){raw=isPressed;changed=now;}
    if(raw!=down&&uint32_t(now-changed)>=30){
      down=raw;
      if(down){pressed=now;triggered=false;}
      else triggered=false;
    }
    if(down&&!triggered&&uint32_t(now-pressed)>=3000){triggered=true;return true;}
    return false;
  }
};

struct Shake {
  int samples=0;
  float baseline=0;
  bool high=false,armed=false;
  uint32_t peak=0,last=0;
  bool sample(float mag,uint32_t now,bool suppress){
    if(samples<100){baseline+=mag/100.f;samples++;return false;}
    float diff=mag-baseline;
    if(diff<0)diff=-diff;
    if(armed&&uint32_t(now-peak)>430)armed=false;
    if(diff<.18f)baseline+=.018f*(mag-baseline);
    if(suppress || now-last<1200){armed=false; high=false;return false;}
    if(diff<.20f)high=false;
    if(diff<.48f||high)return false;
    high=true;
    if(armed&&now-peak<60)return false;
    if(armed&&now-peak<=430){last=now;armed=false;return true;}
    peak=now;armed=true;return false;
  }
};

// Input is in g, degrees/s and milliseconds. Only a quiet interval may
// establish a new reference. Never promote the end of a move to a tap.
enum class MotionAction { none,tap,shake };
struct Motion {
  struct Vec {
    float x,y,z;
    float distance2(Vec b) const {
      float dx=x-b.x,dy=y-b.y,dz=z-b.z;
      return dx*dx+dy*dy+dz*dz;
    }
    float distance(Vec b) const {return sqrtf(distance2(b));}
    void follow(Vec v,float k){
      x+=k*(v.x-x);y+=k*(v.y-y);z+=k*(v.z-z);
    }
  };
  enum class State { settling,ready,impact };
  State state=State::settling;
  Shake shake;
  Vec prev{},gravity{},bias{},meanRate{};
  Vec initialRate{},initialGravity{};
  uint32_t windowStart=0;
  unsigned windowSamples=0;
  float initialNoise=0;
  bool calibrated=false;
  uint32_t start=0,last=0,quietSince=0,onset=0,lastDisturbance=0,lastAction=0;
  float noise=.0015f,peak=0,angularTravel=0;
  float attackEnergy=0,tailEnergy=0;
  Vec rotation{},restRotation{};
  unsigned displaced=0;
  uint32_t activeMs=0,tailMs=0,recoveryMs=220;
  bool init=false,cooling=false;
  static constexpr uint32_t settleMs=220,returnMs=80,burstMs=120;
  void settle(Vec v,uint32_t now){
    if(state==State::settling&&now-quietSince<100)recoveryMs=400;
    else if(state!=State::settling)recoveryMs=settleMs;
    state=State::settling;quietSince=now;gravity=v;
  }
  void interrupt(){
    init=false;windowSamples=0;state=State::settling;shake.armed=false;shake.high=false;
  }
  // Estimate the installed unit's bias from a window, not an absolute
  // per-axis zero-rate limit. A real pitch/roll would also move gravity.
  // Gravity alone cannot expose a steady spin about the vertical axis.
  void observeRest(Vec v,Vec gyro,float mag,float step,uint32_t now){
    const float yaw=(v.x*gyro.x+v.y*gyro.y+v.z*gyro.z)/mag;
    if(fabsf(mag-1.f)>.22f||step>.04f||fabsf(yaw)>30.f||gyro.distance2({})>90.f*90.f){
      windowSamples=0;return;
    }
    if(!windowSamples||gyro.distance(initialRate)>2.f||v.distance(initialGravity)>.03f){
      windowStart=now;windowSamples=0;initialNoise=0;
    }
    const float k=1.f/++windowSamples;
    initialRate.follow(gyro,k);initialGravity.follow(v,k);
    initialNoise+=k*(step-initialNoise);
    if(now-windowStart>=500&&windowSamples>=64&&initialNoise<.012f){
      bias=meanRate=initialRate;noise=fmaxf(.0005f,initialNoise);
      calibrated=true;settle(initialGravity,now);recoveryMs=settleMs;
    }
  }
  MotionAction emit(MotionAction action,Vec v,uint32_t now){
    // Confirmation may take longer for ringing strikes. Count lockout
    // from physical onset so enabling shake doesn't swallow the next tap.
    settle(v,now);lastAction=action==MotionAction::tap?onset:now;cooling=true;
    shake.armed=false;shake.high=false;
    return action;
  }
  MotionAction sample(Vec v,Vec gyro,uint32_t now,bool key,int level,bool allowShake){
    const float mag=v.distance({});
    if(!isfinite(mag)||mag<.2f||mag>4.5f||!isfinite(gyro.distance2({}))){
      interrupt();return MotionAction::none;
    }
    const uint32_t dt=now-last;
    last=now;
    if(!init||dt>20){
      if(!init)start=now;
      init=true;prev=v;windowSamples=0;settle(v,now);
      shake.armed=false;shake.high=false;
      return MotionAction::none;
    }
    const float step=v.distance(prev),drift=v.distance(gravity);
    const float rate=gyro.distance(bias);
    prev=v;
    if(cooling&&now-lastAction>=550)cooling=false;
    const bool muted=key||now-start<1000||cooling;
    const bool tapping=level>=3&&level<=7;
    // A disabled tap switch must not consume a shake or start a cooldown.
    const bool shaken=shake.sample(mag,now,muted||!allowShake);
    if(shaken&&!(tapping&&state==State::impact&&now-onset<=burstMs)){
      return emit(MotionAction::shake,v,now);
    }
    if(key||!tapping){
      windowSamples=0;
      settle(v,now);return MotionAction::none;
    }
    if(!calibrated){
      observeRest(v,gyro,mag,step,now);
      return MotionAction::none;
    }

    // Floors describe sensitivity, not the amplitude of a particular unit.
    // Raise the required signal-to-noise ratio on noisier units.
    constexpr float floors[]={.050f,.030f,.020f,.012f,.006f};
    const float gate=fmaxf(floors[level-3],noise*(12-level));
    const float quiet=fminf(.022f,fmaxf(.009f,4*noise));
    // Average vectors, not magnitudes: hand tremor alternates direction
    // whereas a slow turn builds a sustained signed angular velocity.
    const bool turning=meanRate.distance2(bias)>1.f;
    // One rate spike on a mechanically quiet unit is not a sustained turn.
    // The filtered rate still vetoes slow rotation on all sensitivity levels.
    const bool still=!turning&&rate<6.f&&step<quiet&&drift<.018f&&fabsf(mag-1.f)<.22f;
    // Sample phase can put the leading edge below threshold. Give it a
    // short rise window, without accepting a slow ramp or a late peak.
    if(state==State::ready&&!turning&&!muted&&step>=fminf(quiet,gate)&&drift>=.5f*step){
      state=State::impact;onset=lastDisturbance=now;peak=step;rotation=restRotation={};
      activeMs=tailMs=displaced=0;angularTravel=attackEnergy=tailEnergy=0;
    }
    if(state==State::impact){
      const uint32_t age=now-onset;
      // Freeze gravity, noise and bias until the entire event is resolved.
      // Allow a short angular kick, but not a sustained rotation or tilt.
      // Signed displacement distinguishes rocking back to the same pose
      // from a continuing turn. A tap can excite a long, decaying resonance.
      const float seconds=.001f*dt;
      angularTravel+=rate*seconds;
      rotation.x+=(gyro.x-bias.x)*seconds;
      rotation.y+=(gyro.y-bias.y)*seconds;
      rotation.z+=(gyro.z-bias.z)*seconds;
      if(age<=16){
        peak=fmaxf(peak,step);
        // One torn sensor word produces two large adjacent differences
        // (out and back), but only one sample displaced from gravity.
        if(drift>=fmaxf(.5f*gate,3.f*noise))++displaced;
      }
      if(step>=fmaxf(quiet,.18f*peak))activeMs+=dt;
      // Compare the initial impulse with its tail, discounting background
      // vibration. High-contrast impacts can legitimately ring much longer.
      const float energy=fmaxf(0.f,step*step-2.f*noise*noise)*dt;
      if(age<32)attackEnergy+=energy;
      else if(age<80)tailEnergy+=energy;
      // A persistent vibration keeps much of its amplitude. Ignore the
      // noise floor and allow a brief, isolated secondary rebound.
      if(age>60&&step>fmaxf(2.f*noise,.35f*peak))tailMs+=dt;
      const float displacement=rotation.distance2({});
      // Permit integration error on strong back-and-forth motion, bounded
      // by one degree. A continuing turn still fails the quiet-tail check.
      const float angleLimit=fminf(1.f,fmaxf(.6f,.25f*angularTravel));
      const bool returned=rate<3.f&&drift<fminf(.018f,fmaxf(.005f,fmaxf(4*noise,.25f*peak)))
                                &&step<fminf(.015f,.8f*gate)&&displacement<angleLimit*angleLimit;
      const bool sustained=age>48&&drift>fmaxf(.018f,.22f*peak)&&step<quiet;
      // Reject a second burst, or a tail that does not decay relative to
      // the initial peak. The upper bound is time-based across all units.
      const bool renewed=age>burstMs&&step>fmaxf(quiet,.12f*peak);
      const bool tail=age>burstMs&&(drift>fmaxf(.018f,.16f*peak)||displacement>1.f);
      if(age>=16&&(peak<gate||displaced<2)){
        // An isolated bad sample with no angular motion should not keep
        // taking the device out of service for a full settling interval.
        if(still&&displaced<2&&displacement<.01f&&drift<quiet)state=State::ready;
        else settle(v,now);
        return MotionAction::none;
      }
      if(activeMs>64||tailMs>20||displacement>9.f||
         sustained||renewed||tail||(!returned&&age>360)){
        settle(v,now);return MotionAction::none;
      }
      if(!returned){lastDisturbance=now;restRotation=rotation;}
      // A large strike can arm the independent two-peak shake detector.
      if(returned&&now-lastDisturbance>=returnMs&&!(allowShake&&shake.armed)){
        const float allowedTail=fminf(.5f,.1f+peak/(1000.f*noise));
        if(tailEnergy>allowedTail*attackEnergy){
          settle(v,now);return MotionAction::none;
        }
        // A slow turn can start at impact. Check its signed mean rate in
        // the quiet tail separately from the brief angular kick.
        if(rotation.distance(restRotation)>.001f*(now-lastDisturbance)){
          settle(v,now);return MotionAction::none;
        }
        return emit(MotionAction::tap,v,now);
      }
      return MotionAction::none;
    }
    meanRate.follow(gyro,dt/(60.f+dt));
    if(!still){
      settle(v,now);return MotionAction::none;
    }
    if(now-quietSince>=recoveryMs)state=State::ready;
    if(state==State::ready){
      gravity.follow(v,.03f);
      // Limit adaptation to near-zero rates. Never learn continuous turns.
      if(rate<1.f&&meanRate.distance2(bias)<.16f)bias.follow(gyro,.003f);
      noise+=.012f*(fminf(step,3*noise)-noise);
      noise=fmaxf(.0005f,noise);
    }
    return MotionAction::none;
  }
};
}
