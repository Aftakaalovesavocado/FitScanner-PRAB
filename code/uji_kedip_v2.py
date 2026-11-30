"""Uji diagnostik lokal; tidak mengubah ambang atau menulis riwayat peserta."""
import json
from pathlib import Path
from tempfile import mkdtemp
import numpy as np
import analyzer
from capture import run_capture, release_camera_pool
from pipeline import analyze_capture, quality_gate


def summarize(prefix, manual):
    meta = json.loads(prefix.with_suffix('.json').read_text(encoding='utf-8'))
    lms = np.load(prefix.with_suffix('.npy'), allow_pickle=False)
    result = analyze_capture(lms, meta)
    np.savetxt(prefix.parent/'ear.csv', np.column_stack((np.arange(len(lms)), meta['frame_times_s'], analyzer.ear_both(lms))), header='frame,t_read_s,EAR', delimiter=',', comments='', fmt=['%d','%.9f','%.7f'])
    summary = dict(manual=manual, time_basis=result['time_basis'], fps=meta['fps_measured'],
                   landmark_valid=result['landmark_valid_frac'], kedip=result['blink_count'],
                   penutupan_panjang=result.get('closure_count'), jeda_sampling=result['timing_gap_count'],
                   kualitas=quality_gate(meta)['verdict'])
    text = json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False)
    (prefix.parent/'hasil.json').write_text(text+'\n', encoding='utf-8')
    return text


def main():
    root = Path.home()/'fit_scan_diagnostik'; root.mkdir(exist_ok=True)
    folder = Path(mkdtemp(prefix='waktu_v2_', dir=root)); prefix = folder/'rekam'
    print('Tanpa foto/video; landmark, waktu, dan EAR tersimpan di:', folder)
    input('Siap menghitung sendiri? Tekan Enter, lalu tunggu MULAI. ')
    try:
        run_capture(30,str(prefix),camera=0,show=False)
    finally:
        release_camera_pool()
    while True:
        raw = input('SELESAI. Jumlah kedipan menurutmu (Enter bila ragu): ').strip()
        if not raw or (raw.isascii() and raw.isdecimal()): break
    print('HASIL UJI KEDIP V2\n'+summarize(prefix,int(raw) if raw else None))

if __name__ == '__main__': main()
