/* Operator history: all displayed records originate from the local API. */
'use strict';
(()=>{
 const $=id=>document.getElementById(id);
 let rows=[],selected=new URLSearchParams(location.search).get('record'), detailRequest=0;
 async function getJSON(url){const res=await fetch(url,{cache:'no-store'});if(!res.ok)throw new Error('HTTP '+res.status);return res.json();}
 function text(parent,tag,value){const el=document.createElement(tag);el.textContent=value;parent.append(el);return el;}
 function renderList(){
   const q=$('search').value.trim().toLowerCase(),kind=$('kind').value;
   const visible=rows.filter(r=>(String(r.participant_name||'')+' '+String(r.nim||'')+' '+String(r.session_id||'')).toLowerCase().includes(q)
     && (kind==='all'||(kind==='development'&&r.development===true)||(kind==='research'&&r.development===false)));
   $('rows').replaceChildren();
   for(const r of visible){const tr=text($('rows'),'tr','');if(r.record_id===selected)tr.className='selected';
     const score=FitResults.scoreModel(r);
     for(const value of [r.saved_at||'—',r.participant_name?`${r.participant_name} · ${r.nim}`:r.nim||'—',r.session_id||'—',FitResults.model(r).kind,score.value,score.trendValue,score.label,r.quality_label||'Belum diperiksa'])text(tr,'td',value);
     const cell=text(tr,'td',''),button=text(cell,'button','Lihat hasil');button.addEventListener('click',()=>select(r.record_id));
   }
   $('state').textContent=rows.length===0?'Belum ada sesi tersimpan.':visible.length===0?'Tidak ada sesi yang cocok dengan filter.':`${visible.length} dari ${rows.length} sesi ditampilkan.`;
 }
 async function select(id){
   const request=++detailRequest;selected=id;renderList();$('detail').textContent='Memuat detail…';
   try{const data=await getJSON('/api/results/detail?record='+encodeURIComponent(id));if(request!==detailRequest)return;
     if(!data.result)throw new Error('Detail tidak tersedia');
     FitResults.render($('detail'),data.result);history.replaceState(null,'','/results?record='+encodeURIComponent(id));
   }catch(error){if(request===detailRequest)$('detail').textContent='Tidak dapat memuat detail. '+error.message;}
 }
 async function loadParticipants(){
   $('participantState').textContent='Memuat progres peserta…';$('participantCards').replaceChildren();
   try{const data=await getJSON('/api/participants');
     if(!Array.isArray(data.participants))throw new Error('Format profil tidak valid');
     for(const p of data.participants){
       const card=text($('participantCards'),'article','');card.className='participant-card';
       text(card,'h3',p.participant_name);text(card,'p',p.participant_id).className='participant-id';
       text(card,'strong',`${p.valid_sessions} / ${data.target_sessions}`).className='participant-count';
       text(card,'p','sesi valid teknis');text(card,'p',`${p.total_attempts} percobaan tercatat`);
       const progress=text(card,'progress','');progress.max=data.target_sessions;progress.value=Math.min(p.valid_sessions,data.target_sessions);progress.setAttribute('aria-label','Sesi valid teknis '+p.participant_name);
       text(card,'p',p.target_reached?'Target uji tercapai':`Sisa ${p.remaining_sessions} sesi valid teknis`).className='participant-target';
       const button=text(card,'button','Lihat riwayat');button.addEventListener('click',()=>{$('search').value=p.participant_id;$('kind').value='all';renderList();$('search').focus();});
     }
     $('participantState').textContent='Dihitung dari rekaman tersimpan, bukan skor.'+(data.errors?.length?` ${data.errors.length} berkas bermasalah tidak dapat dihitung.`:'')+(data.duplicate_records?` ${data.duplicate_records} salinan identik dihitung sekali.`:'');
   }catch(_){$('participantCards').replaceChildren();$('participantState').textContent='Progres profil uji tidak tersedia. Riwayat sesi dan input manual tetap dapat digunakan.';}
 }
 async function load(){
   const profiles=loadParticipants();
   $('refresh').disabled=true;$('state').textContent='Memuat riwayat…';$('errors').textContent='';
   try{const data=await getJSON('/api/results');if(!Array.isArray(data.results))throw new Error('Format riwayat tidak valid');
     rows=data.results;renderList();
     if(Array.isArray(data.errors)&&data.errors.length)$('errors').textContent=`${data.errors.length} berkas tidak dapat dibaca; tidak dimasukkan ke tabel atau ekspor. Periksa berkas di folder runs.`;
     if(selected)await select(selected);
   }catch(error){rows=[];$('rows').replaceChildren();$('state').textContent='Tidak dapat memuat riwayat. '+error.message;$('detail').textContent='Pastikan server kiosk aktif, lalu tekan Muat ulang.';}
   finally{await profiles;$('refresh').disabled=false;}
 }
 $('search').addEventListener('input',renderList);$('kind').addEventListener('change',renderList);$('refresh').addEventListener('click',load);load();
})();
