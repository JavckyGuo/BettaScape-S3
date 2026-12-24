// QMI8658 register setup and gravity calibration adapted from CyberTank-S3-Open.
#include "runtime.h"
#include "board.h"
#include <Wire.h>
#include <cmath>
namespace stage {
volatile bool imuOK=false;
static uint8_t address=0;
static Key key;
static PwrKey pwrKey;
static Motion motion;
static uint32_t lastProbe,keyActivity,lastFrame;
// CTRL2: +/-4 g, CTRL3: +/-512 dps. Matched ODR above the 250 Hz poll rate.
static constexpr uint8_t accelConfig=0x14,gyroConfig=0x54,bothReady=0x03;
static constexpr float accelScale=8192.f,gyroScale=64.f;
static int errors,zeroSamples,invalidSamples;
static bool configured;
static uint8_t resetValueUsed;
static uint8_t probeFailures;
static bool readRegs(uint8_t reg,uint8_t *out,size_t len){
  Wire.beginTransmission(address);
  Wire.write(reg);
  if(Wire.endTransmission(false)!=0||Wire.requestFrom(address,len,true)!=len)return false;
  for(size_t i=0;i<len;i++)out[i]=Wire.read();
  return true;
}
static bool writeReg(uint8_t reg,uint8_t value){
  Wire.beginTransmission(address); Wire.write(reg); Wire.write(value);
  return Wire.endTransmission()==0;
}
static bool readByte(uint8_t reg,uint8_t &value){return readRegs(reg,&value,1);}
static bool configure(uint8_t resetValue){
  uint8_t id=0,c1=0,c2=0,c3=0,c7=0,status=0,revision=0;
  int16_t lastX=0,lastY=0,lastZ=0;
  if(!readByte(0,id)||id!=5)return false;
  // QMI8658C can retain a half-initialized state through a battery-latch PWR
  // cycle. Reset the IMU before configuring it, then verify actual accel data.
  if(!writeReg(0x60,resetValue))return false;
  delay(20);
  if(!readByte(0,id)||id!=5)return false;
  if(readByte(1,revision))imuRevision.store(revision);
  if(!writeReg(8,0)||!writeReg(2,0x40)||!writeReg(3,accelConfig)||
     !writeReg(4,gyroConfig)||!writeReg(8,0x03))return false;
  delay(50);
  if(!readByte(2,c1)||!readByte(3,c2)||!readByte(4,c3)||!readByte(8,c7))return false;
  imuCtrl1.store(c1);imuCtrl2.store(c2);imuCtrl7.store(c7);
  if((c1&0x41)!=0x40||c2!=accelConfig||c3!=gyroConfig||(c7&3)!=3)return false;
  // A valid identity and I2C ACK alone do not mean the accelerometer started.
  for(int attempt=0;attempt<12;attempt++){
    uint8_t data[12];
    if(readByte(0x2e,status)&&(status&bothReady)==bothReady&&readRegs(0x35,data,sizeof data)){
      imuStatus0.store(status);
      int16_t x=int16_t(data[0]|(uint16_t(data[1])<<8));
      int16_t y=int16_t(data[2]|(uint16_t(data[3])<<8));
      int16_t z=int16_t(data[4]|(uint16_t(data[5])<<8));
      lastX=x;lastY=y;lastZ=z;
      float gx=x/accelScale,gy=y/accelScale,gz=z/accelScale;
      float magnitude=sqrtf(gx*gx+gy*gy+gz*gz);
      if(magnitude>0.35f&&magnitude<3.8f){
        resetValueUsed=resetValue;
        imuRawX.store(x);imuRawY.store(y);imuRawZ.store(z);
        imuSamples.fetch_add(1);zeroSamples=0;invalidSamples=0;
        return true;
      }
    }
    delay(10);
  }
  Serial.printf("[IMU] reset=%02x rev=%02x accel silent raw=%d,%d,%d ctrl=%02x/%02x/%02x status=%02x\n",resetValue,revision,lastX,lastY,lastZ,c1,c2,c7,status);
  return false;
}
static void probe(){
  lastProbe=millis();
  configured=false;imuOK=false;
  address=0x6b; // Fixed SA0 address on the Waveshare 33867 board.
  uint8_t id=0,revision=0;
  if(readByte(0,id)&&id==5){
    readByte(1,revision);
    // This attached board reports revision 0x7c and responds to the newer
    // 0x0b reset command. Older QMI8658C revisions use 0xb0, so retain fallback.
    bool ready=revision==0x7c?(configure(0x0B)||configure(0xB0)):(configure(0xB0)||configure(0x0B));
    if(ready){
      configured=true;imuOK=true;motion=Motion{};lastFrame=millis();errors=0;zeroSamples=0;invalidSamples=0;probeFailures=0;
    }
  }
  if(!configured){
    if(probeFailures<255)++probeFailures;
    Serial.printf("[IMU] not ready addr=6b id=%02x rev=%02x; retry %ums\n",id,revision,probeFailures<10?500:3000);
  }
  if(configured)Serial.printf("[IMU] QMI8658 ready addr=%02x rev=%02x reset=%02x ctrl=%02x/%02x/%02x status=%02x\n",address,imuRevision.load(),resetValueUsed,imuCtrl1.load(),imuCtrl2.load(),imuCtrl7.load(),imuStatus0.load());
}
void beginInputs(){
  pinMode(board::plus,INPUT_PULLUP);pinMode(board::power,INPUT_PULLUP);
  pwrKey.begin(!digitalRead(board::power),millis());
  Wire.begin(board::sda,board::scl,400000); Wire.setTimeOut(20);probe();
}
void updateInputs(){
  uint32_t now=millis();
  if(pwrKey.sample(!digitalRead(board::power),now)){
    Serial.println("[POWER] 3s hold, shutdown requested");
    powerOffRequested.store(true);
  }
  bool pressed=!digitalRead(board::plus);
  if(pressed)keyActivity=now;
  switch(key.sample(pressed,now)){
    case KeyAction::next: control("next",0);break;
    case KeyAction::mode: control("mode",0);break;
    default:break;
  }
  if(!configured){if(now-lastProbe>=(probeFailures<10?500:3000))probe();return;}
  uint8_t buf[12],status=0;
  bool ok=readByte(0x2e,status);
  imuStatus0.store(status);
  if(ok&&(status&bothReady)!=bothReady){
    // A poll can race the next conversion. Never count stale data as stillness.
    if(now-lastFrame>20)motion.interrupt();
    if(now-lastFrame>250){imuOK=false;configured=false;lastProbe=now;}
    return;
  }
  if(!ok||!readRegs(0x35,buf,sizeof buf)){
    motion.interrupt();
    ++imuReadFailures;
    if(++errors>=5){imuOK=false;configured=false;lastProbe=now;probeFailures=0;motion=Motion{};}
    return;
  }
  lastFrame=now;errors=0;
  imuSamples.fetch_add(1);
  float sum=0,xyz[3];
  int16_t axes[3],rates[3];
  for(int i=0;i<6;i+=2){
    int16_t raw=int16_t(buf[i]|(uint16_t(buf[i+1])<<8));
    axes[i/2]=raw;
    rates[i/2]=int16_t(buf[i+6]|(uint16_t(buf[i+7])<<8));
    if(i==0)imuRawX.store(raw);
    else if(i==2)imuRawY.store(raw);
    else imuRawZ.store(raw);
    float v=raw/accelScale;
    xyz[i/2]=v;
    sum+=v*v;
  }
  if(axes[0]==0&&axes[1]==0&&axes[2]==0){
    motion.interrupt();
    if(++zeroSamples>=64){
      configured=false;imuOK=false;lastProbe=now;probeFailures=0;motion=Motion{};
      Serial.printf("[IMU] accel output stayed zero; reset/retry in 3s ctrl=%02x/%02x/%02x status=%02x\n",imuCtrl1.load(),imuCtrl2.load(),imuCtrl7.load(),imuStatus0.load());
    }
    return;
  }
  zeroSamples=0;
  float magnitude=sqrtf(sum);
  if(magnitude<0.2f||magnitude>4.5f){
    motion.interrupt();
    if(++invalidSamples>=64){
      configured=false;imuOK=false;lastProbe=now;probeFailures=0;motion=Motion{};
      Serial.printf("[IMU] invalid accel magnitude %.2fg; reset/retry in 3s\n",magnitude);
    }
    return;
  }
  invalidSamples=0;imuOK=true;
  Motion::Vec sample{xyz[0],xyz[1],xyz[2]};
  Motion::Vec gyro{rates[0]/gyroScale,rates[1]/gyroScale,rates[2]/gyroScale};
  const bool confirming=motion.state==Motion::State::impact;
  auto action=motion.sample(sample,gyro,now,now-keyActivity<400,
                            tapEnabled.load()?tapLevel.load():0,shakeEnabled.load());
  // Optional USB-only diagnostic trace, never enabled by normal operation.
  // A 'T' starts a bounded recording, 'X' stops it. Skip rows on backpressure.
  static uint32_t traceStart=0;
  static bool trace=false;
  if(Serial.available()){
    int cmd=Serial.read();
    if(cmd=='T'){traceStart=now;trace=true;}
    if(cmd=='X')trace=false;
  }
  if(trace&&now-traceStart>=180000)trace=false;
  if(trace&&Serial.availableForWrite()>=56){
    Serial.printf("M,%u,%d,%d,%d,%d,%d,%d,%u,%u\n",now,axes[0],axes[1],axes[2],
                  rates[0],rates[1],rates[2],unsigned(motion.state),unsigned(action));
  }
  // Cumulative counts keep the serial log useful even when connected late.
  static uint32_t candidates=0,rejected=0;
  if(!confirming&&motion.state==Motion::State::impact)++candidates;
  if(confirming&&motion.state!=Motion::State::impact&&action!=MotionAction::tap)++rejected;
  static uint32_t lastDiagnostic=0;
  if(now-lastDiagnostic>=5000){
    lastDiagnostic=now;
    Serial.printf("[IMU] six-axis gyro=%.2f,%.2f,%.2f dps bias=%.2f,%.2f,%.2f noise=%.4fg state=%u candidates=%u rejected=%u\n",
      gyro.x,gyro.y,gyro.z,motion.bias.x,motion.bias.y,motion.bias.z,motion.noise,
      unsigned(motion.state),candidates,rejected);
  }
  if(action==MotionAction::tap&&tapEnabled.load()){
    control("next",0);
    ++tapCount;
    Serial.printf("[IMU] tap %u cue %d\n",tapCount.load(),snapshot().cue);
  }else if(action==MotionAction::shake){
    if(!control("shake",0))return;
    Serial.printf("[IMU] shake cue %d\n",snapshot().cue);
  }
}
}
