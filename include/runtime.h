#pragma once
#include "betta.h"
#include <Arduino.h>
#include <atomic>
namespace stage {
extern volatile bool imuOK;
extern std::atomic<bool> shakeEnabled;
extern std::atomic<bool> tapEnabled;
extern std::atomic<uint8_t> tapLevel;
extern std::atomic<uint32_t> tapCount;
extern std::atomic<int16_t> imuRawX,imuRawY,imuRawZ;
extern std::atomic<uint32_t> imuReadFailures,imuSamples;
extern std::atomic<uint8_t> imuStatus0,imuCtrl1,imuCtrl2,imuCtrl7,imuRevision;
extern std::atomic<uint16_t> batteryMillivolts;
extern std::atomic<uint8_t> batteryPercent;
extern std::atomic<bool> batteryReady,batteryConnected,batteryCharging;
extern std::atomic<bool> powerOffRequested,shuttingDown;
extern volatile uint32_t shown,late,decodeErrors,decodeUs,drawUs;
extern volatile float actualFps;
struct Metric {
  std::atomic<uint32_t> latest{0};
  void add(uint32_t us){latest.store(us,std::memory_order_relaxed);}
};
struct Performance { Metric command,convert,dmaWait; };
extern Performance performance;
Player snapshot();
Fish snapshotFish();
bool control(const char *op,int value);
void beginInputs();
void updateInputs();
void powerOff();
void beginPortal();
void updatePortal();
void beginDisplay();
void sendFrame(const uint16_t *pixels,int rotation,bool mirror,int sceneY);
}
