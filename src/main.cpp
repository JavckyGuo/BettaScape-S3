#include "runtime.h"
#include "board.h"
#include "betta.h"
#include <Preferences.h>
#include <WiFi.h>
#include <esp_partition.h>
#include <esp_rom_crc.h>
#include <esp_heap_caps.h>
#include <esp_sleep.h>
#include <esp_system.h>
#include <driver/rtc_io.h>
#include <algorithm>
#include <cstring>

namespace stage {
std::atomic<bool> shakeEnabled{false},tapEnabled{true};
std::atomic<uint8_t> tapLevel{5};
std::atomic<uint32_t> tapCount{0};
std::atomic<int16_t> imuRawX{0},imuRawY{0},imuRawZ{0};
std::atomic<uint32_t> imuReadFailures{0},imuSamples{0};
std::atomic<uint8_t> imuStatus0{0},imuCtrl1{0},imuCtrl2{0},imuCtrl7{0},imuRevision{0};
std::atomic<uint16_t> batteryMillivolts{0};
std::atomic<uint8_t> batteryPercent{0};
std::atomic<bool> batteryReady{false},batteryConnected{false},batteryCharging{false};
std::atomic<bool> powerOffRequested{false},shuttingDown{false};
volatile uint32_t shown=0,late=0,decodeErrors=0,decodeUs=0,drawUs=0;
volatile float actualFps=0;
Performance performance;

static Player player;
static Fish fish;
static Preferences prefs;
static SemaphoreHandle_t settingsMutex=nullptr;
static portMUX_TYPE playerMux=portMUX_INITIALIZER_UNLOCKED;
static portMUX_TYPE fishMux=portMUX_INITIALIZER_UNLOCKED;
static PackView speciesPack;
static MaskSet patternMasks;
static spi_flash_mmap_handle_t assetMapping;
static const uint8_t *assetBytes=nullptr;
static uint16_t *canvas=nullptr;
static uint16_t *paletteLut=nullptr;

static uint8_t estimateBatteryPercent(uint16_t mv){
  static constexpr uint16_t points[][2]={{3300,0},{3500,5},{3600,10},{3700,20},{3750,30},{3800,40},{3850,50},{3900,60},{3950,70},{4000,80},{4100,90},{4200,100}};
  if(mv<=points[0][0])return 0;
  for(size_t i=1;i<sizeof(points)/sizeof(points[0]);i++)if(mv<=points[i][0]){
    const uint16_t x0=points[i-1][0],y0=points[i-1][1],x1=points[i][0],y1=points[i][1];
    return uint8_t(y0+(uint32_t(mv-x0)*(y1-y0)+(x1-x0)/2)/(x1-x0));
  }
  return 100;
}
static void updateBattery(){
  static uint32_t lastSample=0;
  const uint32_t now=millis();if(now-lastSample<1500)return;lastSample=now;
  uint32_t adcMv=0;
  for(int i=0;i<8;i++){adcMv+=analogReadMilliVolts(board::batAdc);delayMicroseconds(250);}
  const uint16_t measured=uint16_t((adcMv*3u+4u)/8u);
  batteryMillivolts.store(measured);batteryConnected.store(measured>=2500);
  batteryPercent.store(estimateBatteryPercent(measured));
  batteryCharging.store(digitalRead(board::chargeStatus)==LOW);batteryReady.store(true);
}
Player snapshot(){
  portENTER_CRITICAL(&playerMux);Player copy=player;portEXIT_CRITICAL(&playerMux);return copy;
}
Fish snapshotFish(){
  portENTER_CRITICAL(&fishMux);Fish copy=fish;portEXIT_CRITICAL(&fishMux);return copy;
}
static bool persistUChar(const char *key,uint8_t value){return prefs.putUChar(key,value)==1;}
bool control(const char *op,int value){
  if(!op)return false;
  if(!strcmp(op,"feed")||!strcmp(op,"next")){
    const Player p=snapshot();
    portENTER_CRITICAL(&fishMux);fish.feed(value>0?value:p.portion,!strcmp(op,"next")?"plus-or-tap":"phone");portEXIT_CRITICAL(&fishMux);
    return true;
  }
  if(!strcmp(op,"mode"))return true; // The former playlist mode has no meaning in the dedicated fish scene.
  if(!strcmp(op,"tapLevel")){
    if(value<3||value>7||!settingsMutex||xSemaphoreTake(settingsMutex,pdMS_TO_TICKS(250))!=pdTRUE)return false;
    const bool ok=tapLevel.load()==value||persistUChar("tapLevel",uint8_t(value));
    if(ok)tapLevel.store(uint8_t(value));
    xSemaphoreGive(settingsMutex);return ok;
  }
  if(!strcmp(op,"tapEnabled")){
    if((value!=0&&value!=1)||!settingsMutex||xSemaphoreTake(settingsMutex,pdMS_TO_TICKS(250))!=pdTRUE)return false;
    const bool ok=tapEnabled.load()==bool(value)||prefs.putBool("tapEnabled",value)==1;
    if(ok)tapEnabled.store(bool(value));
    xSemaphoreGive(settingsMutex);return ok;
  }
  if(!strcmp(op,"shakeEnabled"))return value==0;
  if(!settingsMutex||xSemaphoreTake(settingsMutex,pdMS_TO_TICKS(250))!=pdTRUE)return false;
  Player next=snapshot();bool valid=true;const char *key=nullptr;int saved=value;
  if(!strcmp(op,"color")&&value>=0&&value<PaletteCount){next.cue=(next.cue/PaletteCount)*PaletteCount+value;key="color";}
  else if(!strcmp(op,"theme")&&value>=0&&value<ThemeCount){next.cue=value*PaletteCount+(next.cue%PaletteCount);key="theme";}
  else if(!strcmp(op,"speed")&&value>=65&&value<=150&&value%5==0){next.speed=value;key="speed";}
  else if(!strcmp(op,"portion")&&value>=1&&value<=8){next.portion=value;key="portion";}
  else if(!strcmp(op,"rotation")&&(value==0||value==90||value==180||value==270)){next.rotation=value;key="rotation";}
  else if(!strcmp(op,"mirror")&&(value==0||value==1)){next.mirror=value;key="mirror";}
  else if(!strcmp(op,"sceneUp")&&value==0){if(next.sceneY>-20)next.sceneY-=5;key="sceneY";saved=next.sceneY;}
  else if(!strcmp(op,"sceneDown")&&value==0){if(next.sceneY<20)next.sceneY+=5;key="sceneY";saved=next.sceneY;}
  else valid=false;
  bool stored=valid;
  if(valid&&key){
    if(!strcmp(key,"color")||!strcmp(key,"theme")||!strcmp(key,"portion"))stored=persistUChar(key,uint8_t(saved));
    else if(!strcmp(key,"speed")||!strcmp(key,"rotation"))stored=prefs.putUShort(key,uint16_t(saved))==2;
    else if(!strcmp(key,"mirror"))stored=prefs.putBool(key,saved)==1;
    else if(!strcmp(key,"sceneY"))stored=prefs.putShort(key,int16_t(saved))==2;
  }
  if(stored){portENTER_CRITICAL(&playerMux);next.revision=player.revision+1;player=next;portEXIT_CRITICAL(&playerMux);}
  xSemaphoreGive(settingsMutex);return stored;
}

static bool mountAssets(){
  const esp_partition_t *part=esp_partition_find_first(ESP_PARTITION_TYPE_DATA,esp_partition_subtype_t(0x40),"betta");
  if(!part||part->size<sizeof(AssetHeader))return false;
  AssetHeader header{};
  if(esp_partition_read(part,0,&header,sizeof(header))!=ESP_OK)return false;
  if(memcmp(header.magic,"BSC3",4)||header.version!=3||header.fishCount!=1||header.maskCount!=PatternMaskCount||
     header.totalBytes<sizeof(AssetHeader)||header.totalBytes>part->size||header.fishOffset!=sizeof(AssetHeader)||
     header.fishBytes>header.totalBytes-header.fishOffset||header.maskOffset!=header.fishOffset+header.fishBytes||
     header.maskOffset>header.totalBytes||header.maskBytes!=header.totalBytes-header.maskOffset)return false;
  const void *mapped=nullptr;
  if(esp_partition_mmap(part,0,header.totalBytes,SPI_FLASH_MMAP_DATA,&mapped,&assetMapping)!=ESP_OK)return false;
  assetBytes=static_cast<const uint8_t*>(mapped);
  const uint32_t crc=esp_rom_crc32_le(0,assetBytes+sizeof(AssetHeader),header.totalBytes-sizeof(AssetHeader));
  if(crc!=header.payloadCrc)return false;
  if(!speciesPack.init(assetBytes+header.fishOffset,header.fishBytes)||
     !patternMasks.init(assetBytes+header.maskOffset,header.maskBytes,speciesPack,header.maskCount))return false;
  Serial.printf("[assets] species-pack=%u masks=%u bytes=%u crc=%08x\n",header.fishBytes,header.maskCount,header.maskBytes,crc);
  return true;
}
static void fatal(const char *reason){
  Serial.printf("[fatal] %s\n",reason);
  for(;;){digitalWrite(board::backlight,LOW);delay(1500);Serial.println("[fatal] BettaScape-S3 startup blocked");}
}
static void inputTask(void*){
  beginInputs();TickType_t wake=xTaskGetTickCount();
  for(;;){updateInputs();vTaskDelayUntil(&wake,pdMS_TO_TICKS(4));}
}
static void renderTask(void*){
  TickType_t wake=xTaskGetTickCount();uint32_t previous=millis();int lastPalette=-1;uint32_t lastStats=millis();
  for(;;){
    const uint32_t now=millis();float elapsed=(now-previous)*.001f;previous=now;
    if(elapsed>.12f){late++;elapsed=.12f;}
    const Player p=snapshot();const int palette=std::max(0,std::min(TotalPaletteCount-1,int(p.cue)));
    const PackView &pack=speciesPack;
    if(palette!=lastPalette){buildPaletteLut(paletteLut,palette);lastPalette=palette;Serial.printf("[palette] %s\n",paletteName(palette));}
    Fish current;
    portENTER_CRITICAL(&fishMux);
    fish.step(elapsed,p.speed);
    FishPose pose;
    if(makePose(pack,fish,pose))fish.bite(float(pose.mouthX),float(pose.mouthY));
    current=fish;
    portEXIT_CRITICAL(&fishMux);
    const uint32_t drawStart=micros();
    renderFish(canvas,pack,current,palette,p.sceneY,paletteLut,patternMasks);
    drawUs=micros()-drawStart;
    sendFrame(canvas,p.rotation,p.mirror,p.sceneY);
    shown++;
    if(now-lastStats>=5000){
      lastStats=now;
      Serial.printf("[betta] fps=%.1f palette=%s feeds=%u eaten=%u food=%d heap=%u psram=%u\n",
        actualFps,paletteName(palette),current.feeds,current.eaten,current.foodCount,ESP.getFreeHeap(),ESP.getFreePsram());
    }
    vTaskDelayUntil(&wake,pdMS_TO_TICKS(33));
  }
}
static void start(){
  Serial.println("[boot] BettaScape-S3 33867");
  if(!psramFound())fatal("8 MB OPI PSRAM not detected");
  if(!mountAssets())fatal("missing or invalid betta asset partition at 0x310000");
  settingsMutex=xSemaphoreCreateMutex();if(!settingsMutex)fatal("settings mutex allocation failed");
  prefs.begin("betta",false);
  const uint8_t savedTheme=prefs.getUChar("theme",0),savedColor=prefs.getUChar("color",0);
  player.cue=(savedTheme<ThemeCount?savedTheme:0)*PaletteCount+(savedColor<PaletteCount?savedColor:0);
  player.speed=prefs.getUShort("speed",100);if(player.speed<65||player.speed>150||player.speed%5)player.speed=100;
  player.portion=prefs.getUChar("portion",3);if(player.portion<1||player.portion>8)player.portion=3;
  player.rotation=prefs.getUShort("rotation",0);if(player.rotation!=0&&player.rotation!=90&&player.rotation!=180&&player.rotation!=270)player.rotation=0;
  player.mirror=prefs.getBool("mirror",true);
  player.sceneY=prefs.getShort("sceneY",0);if(player.sceneY<-20||player.sceneY>20||player.sceneY%5)player.sceneY=0;
  uint8_t level=prefs.getUChar("tapLevel",5);tapLevel.store(level>=3&&level<=7?level:5);
  tapEnabled.store(prefs.getBool("tapEnabled",true));shakeEnabled.store(false);
  fish.reset();
  canvas=static_cast<uint16_t*>(ps_malloc(N*sizeof(uint16_t)));
  paletteLut=static_cast<uint16_t*>(ps_malloc(65536*sizeof(uint16_t)));
  if(!canvas||!paletteLut)fatal("render buffers do not fit in PSRAM");
  beginDisplay();
  buildPaletteLut(paletteLut,player.cue);
  beginPortal();
  if(xTaskCreatePinnedToCore(inputTask,"inputs",6144,nullptr,6,nullptr,0)!=pdPASS)fatal("input task start failed");
  if(xTaskCreatePinnedToCore(renderTask,"betta",8192,nullptr,5,nullptr,1)!=pdPASS)fatal("render task start failed");
  Serial.printf("[ready] Wi-Fi %s · connect and open http://192.168.4.1/\n",board::ssid);
}
void powerOff(){
  Serial.println("[POWER] stopping display and Wi-Fi");
  shuttingDown.store(true);digitalWrite(board::backlight,LOW);WiFi.mode(WIFI_OFF);
  while(!digitalRead(board::power))delay(10);
  const gpio_num_t pin=static_cast<gpio_num_t>(board::power);
  ESP_ERROR_CHECK(rtc_gpio_init(pin));ESP_ERROR_CHECK(rtc_gpio_set_direction(pin,RTC_GPIO_MODE_INPUT_ONLY));
  ESP_ERROR_CHECK(rtc_gpio_pullup_en(pin));ESP_ERROR_CHECK(rtc_gpio_pulldown_dis(pin));
  ESP_ERROR_CHECK(esp_sleep_pd_config(ESP_PD_DOMAIN_RTC_PERIPH,ESP_PD_OPTION_ON));
  ESP_ERROR_CHECK(esp_sleep_enable_ext1_wakeup(1ULL<<board::power,ESP_EXT1_WAKEUP_ANY_LOW));
  Serial.flush();digitalWrite(board::batEnable,LOW);delay(10);esp_deep_sleep_start();
}
}

void setup(){
  digitalWrite(board::batEnable,HIGH);pinMode(board::batEnable,OUTPUT);digitalWrite(board::batEnable,HIGH);
  Serial.begin(115200);delay(150);analogReadResolution(12);analogSetPinAttenuation(board::batAdc,ADC_6db);
  pinMode(board::chargeStatus,INPUT_PULLUP);stage::start();
}
void loop(){
  using namespace stage;
  if(powerOffRequested.exchange(false))powerOff();
  updateBattery();updatePortal();
  static uint32_t last=millis(),old=shown;
  const uint32_t now=millis();
  if(now-last>=5000){actualFps=(shown-old)*1000.f/(now-last);old=shown;last=now;}
  delay(1);
}
