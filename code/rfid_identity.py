"""Identitas sementara di RAM. Tidak menulis absensi, hasil, atau nomor kartu."""
import json
import math
import re
import secrets
import subprocess
import threading
import time
from pathlib import Path

import os
DEVICE = os.environ.get('FITSCAN_RFID_DEVICE', '/dev/input/by-id/CONFIGURE_READER')
KEY = re.compile(r'^Event: .*type 1 \(EV_KEY\), code \d+ \(KEY_([A-Z0-9_]+)\), value 1$')
TTL = 15

def registry(directory):
    profiles = json.loads((directory/'participants.json').read_text(encoding='utf-8'))['participants']
    by_id = {p['participant_id']: {k:p[k] for k in ('participant_id','participant_name')} for p in profiles}
    cards = json.loads((directory/'rfid_cards.json').read_text(encoding='utf-8'))
    if not cards or len(by_id)!=len(profiles) or any(not re.fullmatch(r'[0-9]{10}', c) or pid not in by_id for c,pid in cards.items()):
        raise ValueError('Peta RFID tidak cocok dengan profil kiosk.')
    return {c:by_id[pid] for c,pid in cards.items()}

class Identity:
    def __init__(self, cards, guard, clock=time.monotonic):
        self.cards,self.guard,self.clock=cards,guard,clock
        self.lock=threading.RLock(); self.ready=False; self.owner=None; self.fixed=None
        self.buf=''; self.last=0.; self._clear('offline')

    def _clear(self, state):
        self.state=state; self.pending=None; self.ticket=None; self.deadline=0.

    def _refresh(self):
        if self.owner and not self.guard.owns(self.owner):
            self.owner=self.fixed=None; self._clear('idle' if self.ready else 'offline')
        if self.ticket and self.clock()>=self.deadline: self._clear('expired')

    def connection(self, ready):
        with self.lock:
            self.buf=''; self.ready=ready; self._clear('idle' if ready else 'offline')

    def feed(self,line):
        if line.strip().startswith('Testing ...'):
            self.connection(True); return
        m=KEY.match(line.strip())
        if not m:return
        with self.lock:
            self._refresh()
            if self.owner or not self.ready: self.buf=''; return
            now=self.clock(); key=m[1]
            if now-self.last>2: self.buf=''
            self.last=now
            if key=='ENTER':
                buf,self.buf=self.buf,''
                if not buf:return
                p=self.cards.get(buf)
                if not p:self._clear('unknown');return
                if self.pending==p:return
                self.pending=p;self.ticket=secrets.token_urlsafe(18); self.deadline=now+TTL;self.state='pending'
            elif len(key)==1 and '0' <= key <= '9' and len(self.buf)<10:self.buf+=key
            else:self.buf='!'*11

    def snapshot(self):
        with self.lock:
            self._refresh();return dict(ready=self.ready,state='busy' if self.owner else self.state,profile=self.pending,ticket=self.ticket,seconds=max(0,math.ceil(self.deadline-self.clock())) if self.ticket else 0)

    def cancel(self,ticket):
        with self.lock:
            self._refresh()
            if not ticket or ticket!=self.ticket:return False
            self._clear('cancelled');return True

    def confirm(self,ticket,token):
        with self.lock:
            self._refresh()
            if not self.ready or not ticket or ticket!=self.ticket or not self.guard.claim(token):return None
            self.owner=token;self.fixed=self.pending;self._clear('idle');return self.fixed

    def bound(self,token):
        with self.lock:
            self._refresh();return self.fixed if self.owner and token==self.owner else None

    def listen(self):
        """Reader bernama persis; tidak menyentuh keyboard lain. Tanpa sudo/log UID."""
        proc=subprocess.Popen(['stdbuf','-oL','evtest','--grab',DEVICE],stdout=subprocess.PIPE,stdin=subprocess.DEVNULL,stderr=subprocess.DEVNULL,text=True,encoding='ascii',errors='replace')
        def drain():
            try:
                with proc.stdout:
                    for line in proc.stdout:self.feed(line)
            finally:self.connection(False);proc.wait()
        threading.Thread(target=drain,daemon=True).start();return proc
