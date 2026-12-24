#pragma once
namespace board {
// Waveshare ESP32-S3-LCD-1.54, SKU 33867 (non-touch)
constexpr int sclk=38, mosi=39, cs=21, dc=45, reset=40, backlight=46;
constexpr int sda=42, scl=41, plus=4, batAdc=1, batEnable=2, chargeStatus=3, power=5;
constexpr int spiHz=40000000;
constexpr int xOffset=0, yOffset=0;
constexpr unsigned char madctl=0;
constexpr char ssid[]="BettaScape-S3";
constexpr char password[]="12345678";
}
