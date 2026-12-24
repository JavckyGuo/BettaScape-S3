#include "runtime.h"
#include "board.h"
#include "page.h"
#include <WiFi.h>
#include <DNSServer.h>
#include <esp_http_server.h>
#include <cstdlib>
#include <cstdio>

namespace stage {
static DNSServer dns;
static httpd_handle_t server=nullptr;
static esp_err_t send(httpd_req_t *r,const void *buf,size_t size,const char *type){
  httpd_resp_set_type(r,type);
  httpd_resp_set_hdr(r,"Cache-Control","no-store");
  return httpd_resp_send(r,(const char*)buf,size);
}
static esp_err_t home(httpd_req_t *r){
  httpd_resp_set_hdr(r,"Content-Encoding","gzip");
  return send(r,pageGzip,sizeof(pageGzip),"text/html; charset=utf-8");
}
static esp_err_t state(httpd_req_t *r){
  const Player p=snapshot();
  const Fish f=snapshotFish();
  char json[768];
  const int n=snprintf(json,sizeof(json),
    "{\"theme\":%d,\"color\":%d,\"speed\":%d,\"portion\":%d,\"rotation\":%d,\"mirror\":%s,\"sceneY\":%d,"
    "\"tapEnabled\":%s,\"tapLevel\":%u,\"tapCount\":%u,\"imu\":%s,\"batteryReady\":%s,"
    "\"batteryConnected\":%s,\"batteryPercent\":%u,\"batteryMv\":%u,\"batteryCharging\":%s,"
    "\"feeds\":%u,\"eaten\":%u,\"food\":%d,\"fps\":%.1f,\"uptime\":%u}",
    p.cue/PaletteCount,p.cue%PaletteCount,p.speed,p.portion,p.rotation,p.mirror?"true":"false",p.sceneY,
    tapEnabled.load()?"true":"false",unsigned(tapLevel.load()),tapCount.load(),imuOK?"true":"false",
    batteryReady.load()?"true":"false",batteryConnected.load()?"true":"false",unsigned(batteryPercent.load()),
    unsigned(batteryMillivolts.load()),batteryCharging.load()?"true":"false",f.feeds,f.eaten,f.foodCount,
    actualFps,millis());
  if(n<0||n>=int(sizeof(json)))return httpd_resp_send_500(r);
  return send(r,json,n,"application/json");
}
static esp_err_t themes(httpd_req_t *r){
  char json[1536];size_t used=0;
  int n=snprintf(json,sizeof(json),"{\"themes\":[");
  if(n<0||size_t(n)>=sizeof(json))return httpd_resp_send_500(r);
  used=size_t(n);
  for(int t=0;t<ThemeCount;t++){
    n=snprintf(json+used,sizeof(json)-used,"%s{\"id\":%d,\"name\":\"%s\",\"colors\":[",t?",":"",t,themeName(t));
    if(n<0||size_t(n)>=sizeof(json)-used)return httpd_resp_send_500(r);used+=size_t(n);
    for(int c=0;c<PaletteCount;c++){
      const uint8_t *swatch=PaletteMaps[t*PaletteCount+c].body[2];
      n=snprintf(json+used,sizeof(json)-used,"%s{\"id\":%d,\"name\":\"%s\",\"swatch\":\"#%02x%02x%02x\"}",
                 c?",":"",c,paletteName(t*PaletteCount+c),swatch[0],swatch[1],swatch[2]);
      if(n<0||size_t(n)>=sizeof(json)-used)return httpd_resp_send_500(r);used+=size_t(n);
    }
    n=snprintf(json+used,sizeof(json)-used,"]}");
    if(n<0||size_t(n)>=sizeof(json)-used)return httpd_resp_send_500(r);used+=size_t(n);
  }
  n=snprintf(json+used,sizeof(json)-used,"]}");
  if(n<0||size_t(n)>=sizeof(json)-used)return httpd_resp_send_500(r);used+=size_t(n);
  return send(r,json,used,"application/json");
}
static int number(const char *query,const char *key){
  char raw[10];
  if(httpd_query_key_value(query,key,raw,sizeof(raw))!=ESP_OK||!*raw)return -1;
  char *end=nullptr;long value=strtol(raw,&end,10);
  return *end||value<0||value>10000?-1:int(value);
}
static esp_err_t bad(httpd_req_t *r){return httpd_resp_send_err(r,HTTPD_400_BAD_REQUEST,"invalid request");}
static esp_err_t command(httpd_req_t *r){
  char query[96],op[16];
  if(httpd_req_get_url_query_str(r,query,sizeof(query))!=ESP_OK||
     httpd_query_key_value(query,"op",op,sizeof(op))!=ESP_OK||r->content_len||
     !control(op,number(query,"v")))return bad(r);
  return state(r);
}
static void route(const char *uri,httpd_method_t method,esp_err_t(*handler)(httpd_req_t*)){ 
  httpd_uri_t path={};path.uri=uri;path.method=method;path.handler=handler;
  ESP_ERROR_CHECK(httpd_register_uri_handler(server,&path));
}
void beginPortal(){
  WiFi.persistent(false);WiFi.mode(WIFI_AP);
  if(!WiFi.softAP(board::ssid,board::password)){Serial.println("[WiFi] AP failed");return;}
  dns.start(53,"*",WiFi.softAPIP());
  httpd_config_t cfg=HTTPD_DEFAULT_CONFIG();
  cfg.lru_purge_enable=true;cfg.max_open_sockets=5;
  cfg.recv_wait_timeout=3;cfg.send_wait_timeout=3;
  cfg.core_id=0;cfg.task_priority=1;cfg.stack_size=6144;
  cfg.uri_match_fn=httpd_uri_match_wildcard;
  if(httpd_start(&server,&cfg)!=ESP_OK){Serial.println("[HTTP] start failed");return;}
  route("/",HTTP_GET,home);
  route("/api/state",HTTP_GET,state);
  route("/api/themes",HTTP_GET,themes);
  route("/api/control",HTTP_POST,command);
  route("/*",HTTP_GET,[](httpd_req_t *r){
    httpd_resp_set_status(r,"302 Found");httpd_resp_set_hdr(r,"Location","http://192.168.4.1/");
    return httpd_resp_send(r,nullptr,0);
  });
  Serial.printf("[WiFi] %s http://%s/\n",board::ssid,WiFi.softAPIP().toString().c_str());
}
void updatePortal(){dns.processNextRequest();}
}
