/* Hanya mode reader Pi. Enter dari reader tidak pernah menjadi klik. */
function setupRfid(confirmIdentity) {
  const by=id=>document.getElementById(id), yes=by('rfidYes'), no=by('rfidNo');
  const status=by('rfidStatus'), name=by('rfidName'), timer=by('rfidTime');
  let ticket=null, working=false, generation=0, closed=false;
  const messages={idle:'Reader siap. Tempelkan satu kartu.',pending:'Apakah ini namamu?',unknown:'Kartu tidak terdaftar. Tempelkan kartu peserta uji.',expired:'Waktu konfirmasi habis. Tidak ada data yang disimpan. Tempelkan kartu lagi.',cancelled:'Dibatalkan. Tidak ada data yang disimpan. Tempelkan kartu lagi.',offline:'Reader belum siap atau terputus. Jangan tap dulu.',busy:'Perangkat sedang digunakan.'};
  function paint(s){
    ticket=s.state==='pending' && s.profile ? s.ticket : null;
    const text=messages[s.state]||messages.offline;
    if(status.textContent!==text)status.textContent=text;
    name.textContent=ticket?s.profile.participant_name:'';
    timer.textContent=ticket?'Sisa waktu: '+s.seconds+' detik':'';
    yes.hidden=no.hidden=!ticket;yes.disabled=no.disabled=working||!ticket;
  }
  async function poll(){
    if(closed||document.body.dataset.screen!=='id')return;
    const gen=generation;
    if(!working){try{
      const r=await fetch('/api/rfid',{cache:'no-store',signal:AbortSignal.timeout(2500)});
      if(!r.ok)throw Error();const s=await r.json();
      if(gen===generation&&!working)paint(s);
    }catch(_){if(gen===generation&&!working)paint({state:'offline'});}}
    if(!closed)setTimeout(poll,350);
  }
  async function action(confirm){
    if(!ticket||working)return;const t=ticket;working=true;generation++;yes.disabled=no.disabled=true;
    try{
      if(confirm){await confirmIdentity(t);closed=true;paint({state:'busy'});}
      else{const r=await fetch('/api/rfid/cancel',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({rfid_ticket:t}),signal:AbortSignal.timeout(3000)});if(!r.ok)throw Error();paint({state:'cancelled'});}
    }catch(_){paint({state:'offline'});status.textContent='Tidak dapat memproses konfirmasi. Periksa nama atau tap kembali.';}
    finally{working=false;}
  }
  yes.addEventListener('click',()=>action(true));no.addEventListener('click',()=>action(false));poll();
}
