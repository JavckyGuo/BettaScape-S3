// ST7789 init sequence for Waveshare SKU 33867, with a queued SPI2 DMA transport.
#include "runtime.h"
#include "fast.h"
#include "board.h"
#include <driver/spi_master.h>
#include <driver/gpio.h>
#include <esp_heap_caps.h>
namespace stage {
static spi_device_handle_t lcd;
constexpr int Rows=16, Strip=Rows*W;
static uint16_t *dma[2];
static spi_transaction_t tx[2];
static void cmd(uint8_t id,const uint8_t *args=nullptr,int count=0){
  spi_transaction_t t={};
  t.length=8;t.flags=SPI_TRANS_USE_TXDATA;t.tx_data[0]=id;
  gpio_set_level(gpio_num_t(board::dc),0);
  ESP_ERROR_CHECK(spi_device_polling_transmit(lcd,&t));
  gpio_set_level(gpio_num_t(board::dc),1);
  if(count){
    t.length=count*8;memcpy(t.tx_data,args,count);
    ESP_ERROR_CHECK(spi_device_polling_transmit(lcd,&t));
  }
}
void beginDisplay(){
  pinMode(board::backlight,OUTPUT); digitalWrite(board::backlight,LOW);
  pinMode(board::dc,OUTPUT);pinMode(board::reset,OUTPUT);
  spi_bus_config_t bus={};
  bus.sclk_io_num=board::sclk; bus.mosi_io_num=board::mosi;bus.miso_io_num=-1;
  bus.quadwp_io_num=bus.quadhd_io_num=-1;bus.max_transfer_sz=Strip*2;
  ESP_ERROR_CHECK(spi_bus_initialize(SPI2_HOST,&bus,SPI_DMA_CH_AUTO));
  spi_device_interface_config_t device={};
  device.clock_speed_hz=board::spiHz;device.mode=0;device.spics_io_num=board::cs;device.queue_size=2;
  ESP_ERROR_CHECK(spi_bus_add_device(SPI2_HOST,&device,&lcd));
  for(int i=0;i<2;i++){
    dma[i]=(uint16_t*)heap_caps_malloc(Strip*2,MALLOC_CAP_DMA|MALLOC_CAP_INTERNAL);
    ESP_ERROR_CHECK(dma[i]?ESP_OK:ESP_ERR_NO_MEM);
    tx[i].length=Strip*16;tx[i].tx_buffer=dma[i];
  }
  digitalWrite(board::reset,HIGH);delay(20);digitalWrite(board::reset,LOW);delay(30);
  digitalWrite(board::reset,HIGH);delay(120);
  cmd(1);delay(150);cmd(0x11);delay(120);
  const uint8_t color=0x55;
  cmd(0x3a,&color,1);cmd(0x36,&board::madctl,1);cmd(0x21);cmd(0x13);cmd(0x29);delay(20);
  // Write the fixed black border once, before enabling the backlight.
  const uint8_t x[]={0,board::xOffset,0,board::xOffset+W-1};
  const uint8_t y[]={0,board::yOffset,0,board::yOffset+H-1};
  cmd(0x2a,x,4);cmd(0x2b,y,4);cmd(0x2c);
  memset(dma[0],0,Strip*2);
  // The SPI driver fills rxlength in-place. Keep the full-width clear
  // transaction separate from the shorter streaming transactions.
  spi_transaction_t clear=tx[0];
  for(int i=0;i<H/Rows;i++)ESP_ERROR_CHECK(spi_device_transmit(lcd,&clear));
  for(auto& t:tx)t.length=W*Rows*16;
}
static void drain(){
  spi_transaction_t *done;
  ESP_ERROR_CHECK(spi_device_get_trans_result(lcd,&done,portMAX_DELAY));
}
void sendFrame(const uint16_t *pixels,int rotation,bool mirror,int sceneY){
  static_assert(H%Rows==0&&W%Rows==0,"DMA spans must fill the panel");
  (void)sceneY; // Scene position moves the fish inside the 4:3 image.
  uint32_t commandStart=micros();
  const uint8_t x[]={0,board::xOffset,0,board::xOffset+W-1};
  const uint8_t y[]={0,board::yOffset,0,board::yOffset+H-1};
  cmd(0x2a,x,4);cmd(0x2b,y,4);cmd(0x2c);
  performance.command.add(micros()-commandStart);
  uint32_t convertTotal=0,waitTotal=0;
  for(int i=0;i<H/Rows;i++){
    if(i>=2){uint32_t waitStart=micros();drain();waitTotal+=micros()-waitStart;}
    auto out=dma[i&1];
    int stride=sourceIndex(1,0,rotation,mirror,W)-sourceIndex(0,0,rotation,mirror,W);
    uint32_t convertStart=micros();
    if(rotation%180==0){
      for(int y=0;y<Rows;y++){
        int index=sourceIndex(0,i*Rows+y,rotation,mirror,W);
        for(int x=0;x<W;x++,index+=stride)*out++=__builtin_bswap16(pixels[index]);
      }
    }else{
      // Gather in source-row order for PSRAM cache locality.
      int dy=rotation==90?1:-1;
      for(int x=0;x<W;x++){
        int index=sourceIndex(x,i*Rows,rotation,mirror,W);
        for(int y=0;y<Rows;y++,index+=dy)out[y*Side+x]=__builtin_bswap16(pixels[index]);
      }
    }
    convertTotal+=micros()-convertStart;
    uint32_t queueStart=micros();
    ESP_ERROR_CHECK(spi_device_queue_trans(lcd,&tx[i&1],portMAX_DELAY));
    waitTotal+=micros()-queueStart;
  }
  for(int i=0;i<2;i++){uint32_t waitStart=micros();drain();waitTotal+=micros()-waitStart;}
  performance.convert.add(convertTotal);performance.dmaWait.add(waitTotal);
  digitalWrite(board::backlight,HIGH);
}
}
