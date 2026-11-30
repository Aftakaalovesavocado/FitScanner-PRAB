"""Kiosk utama dengan reader RFID, panel kontak GPIO dan kamera DJI; localhost saja."""
import json, math, subprocess, threading, time
from collections import deque
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
import kiosk
from panel_gpio import PINS
from rfid_identity import Identity,registry
from session_guard import SessionGuard
HERE=Path(__file__).resolve().parent

def dji_ready():
    matches=list(Path('/dev/v4l/by-id').glob('usb-DJI_OsmoAction4_*-video-index0'))
    return len(matches)==1 and matches[0].is_char_device() and matches[0].resolve()==Path('/dev/video0')

class Panel:
    def __init__(self):
        self.cv=threading.Condition();self.ready=False;self.seq=0;self.log=deque(maxlen=256);self.count={k:0 for k in PINS}
    def set_ready(self,v):
        with self.cv:self.ready=v;self.cv.notify_all()
    def press(self,key,pi_ms):
        if key not in PINS or not math.isfinite(pi_ms):raise ValueError('Event panel tidak valid')
        with self.cv:
            if not self.ready:return
            self.seq+=1;self.count[key]+=1;self.log.append(dict(seq=self.seq,key=key,pi_ms=pi_ms));self.cv.notify_all()
    def snapshot(self):
        with self.cv:return dict(ready=self.ready,seq=self.seq,counts=dict(self.count),last=self.log[-1]['key'] if self.log else None,pi_ms=time.monotonic()*1000)
    def events(self,after,wait):
        with self.cv:
            if wait and self.ready and after==self.seq:self.cv.wait_for(lambda:not self.ready or self.seq!=after,timeout=.8)
            return dict(ready=self.ready,seq=self.seq,gap=after>self.seq or (bool(self.log) and after<self.log[0]['seq']-1),events=[e for e in self.log if e['seq']>after])
    def listen(self):
        proc=subprocess.Popen(['/usr/bin/python3','-Bu',str(HERE/'panel_gpio.py')],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,text=True)
        def loop():
            try:
                with proc.stdout:
                    for line in proc.stdout:
                        o=json.loads(line)
                        if o.get('ready') is True:self.set_ready(True)
                        else:self.press(o['key'],o['pi_ms'])
            finally:self.set_ready(False)
        threading.Thread(target=loop,daemon=True).start();return proc

class Handler(kiosk.Handler):
    def log_message(self,fmt,*args):
        if urlsplit(self.path).path not in ('/api/panel','/api/panel/events','/api/rfid') and '/api/warmup-camera' not in self.path: super().log_message(fmt,*args)
    def _send(self,code,body,ctype='application/json'):
        if ctype.startswith('text/html'):
            body=body.replace(b'<script src="session-lock.js',b'<script src="panel-ui.js?v=1"></script>\n<script src="session-lock.js',1)
            body=body.replace(b'<body data-screen="id" data-reader="on">',b'<body data-screen="id" data-reader="on" data-panel="on">',1)
        return super()._send(code,body,ctype)
    def do_GET(self):
        path=urlsplit(self.path).path
        if path=='/api/panel':return self._json(200,self.server.panel.snapshot())
        if path=='/api/warmup-camera':return self._json(409,{'error':'Mode panel: kamera baru dibuka setelah tes warna.'})
        return super().do_GET()
    def do_POST(self):
        path=urlsplit(self.path).path
        if path=='/api/session/complete' and not self.server.camera_check():return self._json(503,{'error':'DJI tidak terdeteksi; jangan gunakan kamera pengganti tanpa pemeriksaan.'})
        if path!='/api/panel/events':return super().do_POST()
        try:
            n=int(self.headers.get('Content-Length','0'));assert_size=0<n<=1024
            if not assert_size:raise ValueError()
            data=json.loads(self.rfile.read(n));after=data['after'];token=data['owner_token']
            if type(after)!=int or after<0 or not isinstance(token,str):raise ValueError()
        except (TypeError,ValueError,KeyError):return self._json(400,{'error':'Permintaan panel tidak valid.'})
        if not self.server.rfid.bound(token):return self._json(409,{'error':'Sesi bukan milik tab ini.'})
        result=self.server.panel.events(after,data.get('wait') is True)
        if not self.server.rfid.bound(token):return self._json(409,{'error':'Sesi sudah dilepas.'})
        return self._json(200,result)

def capture_and_release(payload):
    try:return kiosk.run_session(payload)
    finally:kiosk.capture_mod.release_camera_pool()

def main():
    if not dji_ready():raise SystemExit('DJI harus terdeteksi pada input kamera kiosk (/dev/video0).')
    kiosk._SHOW_CAM=False
    with ThreadingHTTPServer(('127.0.0.1',8765),Handler) as srv:
        srv.camera_check=dji_ready;srv.capture_session=capture_and_release;srv.session_guard=SessionGuard();srv.rfid=Identity(registry(HERE),srv.session_guard);srv.panel=Panel();children=[]
        try:
            children.append(srv.rfid.listen());children.append(srv.panel.listen())
            for _ in range(40):
                if any(c.poll() is not None for c in children):raise SystemExit('Reader atau panel berhenti; periksa log.')
                if srv.panel.snapshot()['ready'] and srv.rfid.snapshot()['ready']:break
                time.sleep(.1)
            else:raise SystemExit('Reader/panel belum siap. Periksa GPIO dan reader.')
            print('FIT-SCAN terintegrasi siap di localhost:8765',flush=True);srv.serve_forever()
        finally:
            for c in children:
                if c.poll() is None:c.terminate()
                c.wait(timeout=4)
            kiosk.capture_mod.release_camera_pool()
if __name__=='__main__':main()
