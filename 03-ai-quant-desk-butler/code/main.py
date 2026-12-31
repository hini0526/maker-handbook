import gc,time,socket,ujson,network,dht,ssd1306,machine
from machine import Pin,SoftI2C,Timer
machine.freq(160000000);gc.collect()
import net;gc.collect()
import ui;gc.collect()
DEF_SSID="你的2.4G_WiFi名"
DEF_PASS="你的WiFi密码"
LAT,LON=39.9042,116.4074
BUZ_LOW=True
i2c=SoftI2C(scl=Pin(5),sda=Pin(4),freq=400000)
oled=ssd1306.SSD1306_I2C(128,64,i2c,addr=i2c.scan()[0])
sensor=dht.DHT11(Pin(14))
btn=Pin(0,Pin.IN,Pin.PULL_UP)
led=Pin(2,Pin.OUT);led.value(1)
bz=Pin(13,Pin.OUT,value=1 if BUZ_LOW else 0)
tmr=Timer(-1)
sta=network.WLAN(network.STA_IF);sta.active(True)
a_on=a_draw=a_bull=False
a_tk=a_until=0;a_max=10;a_msg=""
def buz(on):bz.value((0 if on else 1) if BUZ_LOW else (1 if on else 0))
def _cb(_t):
  global a_tk
  if not a_on or time.ticks_diff(a_until,time.ticks_ms())<=0:stop_a();return
  a_tk+=1;buz(a_tk%9 in (0,2,4) if a_bull else a_tk%4<3)
def start_a(sec=10,mode="bear",msg=""):
  global a_on,a_tk,a_max,a_bull,a_msg,a_until,a_draw
  stop_a()
  a_max=max(1,min(60,int(sec)));a_tk=0;a_bull=mode=="bull"
  a_msg="".join(c if 32<=ord(c)<127 else "?" for c in msg[:32])
  a_until=time.ticks_add(time.ticks_ms(),a_max*1000)
  a_on=a_draw=True;buz(True)
  tmr.init(period=120 if a_bull else 150,mode=Timer.PERIODIC,callback=_cb)
def stop_a():
  global a_on,a_msg,a_until,a_draw
  a_on=False;a_msg="";a_until=0
  try:tmr.deinit()
  except:pass
  buz(False);a_draw=True
def beep(ms=80):
  if not a_on:buz(True);time.sleep_ms(ms);buz(False)
def safe(fn,*a):
  gc.collect()
  try:return fn(*a)
  except Exception:return None
  finally:gc.collect()
def tstr(ntp_ok):
  if not ntp_ok:return "--:--"
  lt=time.localtime(time.time()+28800)
  return "{:02d}:{:02d}".format(lt[3],lt[4])
def draw(st,cfg,ntp_ok):
  if a_on and a_msg and time.ticks_diff(a_until,time.ticks_ms())>0:
    o=oled;o.fill(0);o.fill_rect(0,0,128,14,1)
    o.text("BULL" if a_bull else "! ALERT !",44 if a_bull else 28,3,0)
    ls=a_msg.split("|",1)
    if len(ls)==1:ls=[ls[0][:16],ls[0][16:32]]
    for j,l in enumerate(ls):
      l=l[:16];o.text(l,(128-len(l)*8)//2,22+j*14)
    o.text("FLASH=STOP",24,54);o.show()
  else:
    st["tstr"]=tstr(ntp_ok)
    ui.render(oled,st,cfg,sta.ifconfig()[0] if sta.isconnected() else "Offline")
def send_j(c,d):
  b=d if isinstance(d,bytes) else d.encode()
  c.sendall(("HTTP/1.0 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n".format(len(b))).encode()+b)
def http(srv,st,cfg,ntp_ok,boot_ms,pomo_r):
  try:c,_=srv.accept()
  except OSError:return False,pomo_r,False
  dirty=False
  try:
    c.settimeout(0.5);raw=c.recv(512)
    if not raw:return True,pomo_r,False
    p=raw.decode("utf-8","ignore").split(" ")[1]
    if p.startswith("/api/status"):
      send_j(c,ujson.dumps({
        "in_t":st["in_t"],"in_h":st["in_h"],"out_t":st["out_t"],"out_h":st["out_h"],
        "btc_p":st["btc_p"],"btc_c":st["btc_c"],"eth_p":st["eth_p"],"eth_c":st["eth_c"],
        "pomo_s":st["pomo_s"],"pomo_r":pomo_r,"page":cfg["page"],"alarm":a_on,
        "oled_on":True,"night":False,"time":tstr(ntp_ok),"ram":gc.mem_free(),
        "up":time.ticks_diff(time.ticks_ms(),boot_ms)//1000
      }))
    elif p.startswith("/api/pomo"):
      if "rst" in p:pomo_r,st["pomo_s"]=False,1500
      elif "start" in p:pomo_r=True
      elif "pause" in p:pomo_r=False
      else:pomo_r=not pomo_r
      dirty=True;send_j(c,ujson.dumps({"ok":True,"pomo_r":pomo_r,"pomo_s":st["pomo_s"]}))
    elif p.startswith("/api/alarm"):
      q={}
      for kv in (p.split("?",1)[1] if "?" in p else "").split("&"):
        if "=" in kv:k,v=kv.split("=",1);q[k]=v
      try:sec=max(1,min(60,int(q.get("sec",10))))
      except:sec=10
      if q.get("on")=="1":start_a(sec,q.get("mode","bear"),net.unq(q.get("msg","")))
      elif q.get("on")=="0":stop_a()
      send_j(c,ujson.dumps({"ok":True,"alarm":a_on,"sec":a_max}))
    elif p.startswith("/api/beep"):beep(100);send_j(c,'{"ok":true}')
    else:send_j(c,'{"ok":true,"node":"01"}')
  except Exception as e:
    try:send_j(c,ujson.dumps({"ok":False,"err":str(e)}))
    except:pass
  finally:c.close();gc.collect()
  return True,pomo_r,dirty
def run():
  global a_draw
  boot_ms=time.ticks_ms()
  cfg={"humi_low":35,"oled_on":True,"led_on":True,"night":False,"page":0}
  safe(net.connect_or_setup,sta,oled,DEF_SSID,DEF_PASS)
  ntp_ok=bool(safe(net.sync_ntp))
  w=safe(net.get_weather,LAT,LON) or (None,None)
  cr=safe(net.get_crypto) or (None,None,None,None)
  st={"in_t":None,"in_h":None,"out_t":w[0],"out_h":w[1],"btc_p":cr[0],"btc_c":cr[1],"eth_p":cr[2],"eth_c":cr[3],"pomo_s":1500,"tstr":"--:--","sec":0}
  srv=socket.socket();srv.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
  srv.bind(("0.0.0.0",80));srv.listen(4);srv.settimeout(0)
  pomo_r=btn_stop=False;btn_ms=last_u=0;dirty=True
  last_d=-2000;last_w=last_c=last_n=last_rc=boot_ms;last_tm=""
  ui.oled_pwr(oled,True);gc.collect()
  while True:
    now=time.ticks_ms()
    for _ in range(3):
      ok,pomo_r,hd=http(srv,st,cfg,ntp_ok,boot_ms,pomo_r)
      if hd:dirty=True
      if not ok:break
    if a_on and time.ticks_diff(a_until,now)<=0:stop_a()
    if a_draw:a_draw=False;draw(st,cfg,ntp_ok);dirty=False
    if btn.value()==0:
      if btn_ms==0:
        btn_ms=now
        if a_on:stop_a();btn_stop=True
    elif btn_ms:
      dur=time.ticks_diff(now,btn_ms);btn_ms=0
      if btn_stop:btn_stop=False
      elif dur>=1200 and cfg["page"]==2:pomo_r=not pomo_r
      elif dur>=40:cfg["page"]=(cfg["page"]+1)%4
      dirty=True
    if time.ticks_diff(now,last_d)>=2000:
      last_d=now
      try:
        sensor.measure();nt,nh=sensor.temperature(),sensor.humidity()
        if nt!=st["in_t"] or nh!=st["in_h"]:st["in_t"],st["in_h"]=nt,nh;dirty=True
      except OSError:pass
    if time.ticks_diff(now,last_rc)>=30000:last_rc=now;safe(net.ensure_wifi,sta,DEF_SSID,DEF_PASS)
    if sta.isconnected() and time.ticks_diff(now,last_c)>=120000:
      last_c=now;cr=safe(net.get_crypto)
      if cr and cr[0]:st["btc_p"],st["btc_c"],st["eth_p"],st["eth_c"]=cr;dirty=True
    if sta.isconnected() and time.ticks_diff(now,last_w)>=600000:
      last_w=now;w=safe(net.get_weather,LAT,LON)
      if w and w[0] is not None:st["out_t"],st["out_h"]=w;dirty=True
    if sta.isconnected() and time.ticks_diff(now,last_n)>=21600000:
      last_n=now
      if safe(net.sync_ntp):ntp_ok=True
    if time.ticks_diff(now,last_u)>=1000:
      last_u=now;st["sec"]+=1
      if st["sec"]%60==0:gc.collect()
      if pomo_r and st["pomo_s"]>0:
        st["pomo_s"]-=1;dirty=True
        if st["pomo_s"]==0:pomo_r=False;beep(150)
      tm=tstr(ntp_ok)
      if tm!=last_tm:last_tm=tm;dirty=True
      if cfg["page"]==0 and st["sec"]%2==0:dirty=True
      if dirty:draw(st,cfg,ntp_ok);dirty=False
    time.sleep_ms(20)
try:run()
except KeyboardInterrupt:raise
except Exception as e:
  print("FATAL:",e);time.sleep(3);machine.reset()
