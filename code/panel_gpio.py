"""Reader kontak kering untuk Pi 5; jalankan dengan Python sistem, tanpa sudo."""
import json
import time
PINS={'a':17,'s':27,'d':22,'f':23}
class Switch:
    def __init__(self):
        self.level=None; self.since=0.; self.armed=False
    def feed(self,t,level):
        if level not in (0,1): raise ValueError('Level GPIO tidak valid')
        if level!=self.level:self.level=level;self.since=t
        age=t-self.since
        if level and age>=.035:self.armed=True
        if not level and self.armed and age>=.008:
            self.armed=False;return self.since
        return None

def main():
    import lgpio as g
    h=g.gpiochip_open(0)
    try:
        if g.gpio_get_chip_info(h)[3]!='pinctrl-rp1':raise RuntimeError('Chip bukan RP1')
        for pin in PINS.values():g.gpio_claim_input(h,pin,g.SET_PULL_UP)
        time.sleep(.05)
        if any(g.gpio_read(h,p)!=1 for p in PINS.values()):raise RuntimeError('Lepaskan semua tombol sebelum memulai')
        switches={k:Switch() for k in PINS}; print(json.dumps({'ready':True}),flush=True)
        while True:
            for k,pin in PINS.items():
                level=g.gpio_read(h,pin); t=switches[k].feed(time.monotonic(),level)
                if t is not None:print(json.dumps({'key':k,'pi_ms':t*1000}),flush=True)
            time.sleep(.001)
    finally:g.gpiochip_close(h)
if __name__=='__main__':main()
