/* Mode panel fisik lewat Pi. Waktu kedatangan HTTP bukan waktu penekanan. */
function createFitPanel(){
  const label={a:'Merah',s:'Kuning',d:'Hijau',f:'Biru'};
  const state=document.getElementById('panelState');state.hidden=false;
  async function get(){const r=await fetch('/api/panel',{cache:'no-store',signal:AbortSignal.timeout(2500)});if(!r.ok)throw Error('Panel tidak tersedia');return r.json();}
  async function idle(){if(document.body.dataset.screen!=='id')return;try{const d=await get();state.textContent=d.ready?'Panel siap. '+(d.last?'Terakhir: '+label[d.last]+'. ':'')+Object.keys(label).map(k=>label[k]+' '+d.counts[k]).join(' · '):'Panel terputus.';}catch(_){state.textContent='Panel tidak terhubung.';}setTimeout(idle,450);}
  idle();let sync=null, first=0,cursor=0,run=false;
  async function read(after,wait){const r=await fetch('/api/panel/events',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({after,wait,owner_token:sessionLock.token}),signal:AbortSignal.timeout(3000)});if(!r.ok)throw Error('Sesi panel tidak tersedia');const d=await r.json();if(!d.ready||d.gap)throw Error('Panel terputus atau riwayat tekanan tidak lengkap');return d;}
  async function prepare(){let best=null;for(let i=0;i<5;i++){const t0=performance.now(),d=await get(),t1=performance.now();if(!d.ready)throw Error('Panel belum siap');const rtt=t1-t0;if(!best||rtt<best.rtt_ms)best={rtt_ms:rtt,browser_minus_pi_ms:(t0+t1)/2-d.pi_ms};cursor=d.seq;}
    if(best.rtt_ms>100)throw Error('Jaringan terlalu lambat untuk uji panel; coba lagi.');sync={source:'gpio_pi_monotonic_estimate',latency_calibrated:false,...best};first=cursor;await read(first,false);}
  const when=e=>e.pi_ms+sync.browser_minus_pi_ms;
  function fail(message){run=false;if(document.body.dataset.screen!=='tesA')return; S.panelStopped=true;clearTimers();document.getElementById('hud').hidden=true;document.getElementById('doneTitle').textContent='Tes panel dihentikan';document.getElementById('doneMsg').textContent=message+' Sesi tidak disimpan.';document.getElementById('resultLinks').hidden=true;show('done');sessionLock.release();}
  async function start(){run=true;try{while(run && document.body.dataset.screen==='tesA'){const d=await read(cursor,true);if(!run)return;cursor=d.seq;
    for(const e of d.events){const at=when(e),rt=at-S.onsetMs;if(!S.responded&&S.onsetMs!==null&&!document.getElementById('grid').hidden&&rt>=0&&rt<=CFG.lapse_ms)recordResponse(CFG.keymap[e.key],at,e.pi_ms);}
  }}catch(err){if(run)fail(err.message);}}
  async function finish(){run=false;const d=await read(first,false); // Tangkap juga event tepat waktu yang terlambat tiba melalui HTTP.
    for(let i=0;i<S.results.length;i++){const row=S.results[i],next=S.results[i+1];const e=d.events.find(e=>when(e)>=row.onset_ms&&when(e)<=row.onset_ms+CFG.lapse_ms&&(!next||when(e)<next.onset_ms));row.resp_color=e?CFG.keymap[e.key]:null;row.resp_ms=e?when(e):null;row.panel_pi_ms=e?e.pi_ms:null;}
  }
  document.addEventListener('visibilitychange',()=>{if(document.hidden&&document.body.dataset.screen==='tesA')fail('Tab tes tidak lagi terlihat.');});
  return {prepare,start,finish,fail,get timing(){return sync;}};
}
