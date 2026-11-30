/* Shared result renderer. User/API strings enter textContent only. */
(function(root){
  'use strict';
  function number(v, digits=2){return typeof v==='number' && Number.isFinite(v)
    ? v.toLocaleString('id-ID',{maximumFractionDigits:digits}) : '—';}
  function scoreModel(r){
    const s=r&&r.scoring||{},t=s.trend||{};
    const experimental=s.mode==='experimental';
    const labels={uncalibrated:'Belum terkalibrasi',configuration_error:'Konfigurasi kalibrasi bermasalah',invalid_data:'Data tidak memadai',insufficient_data:'Respons belum mencukupi',scored:'Referensi kalibrasi tersedia'};
    if(experimental)Object.assign(labels,{scored:'Skor eksperimen (belum tervalidasi)',configuration_error:'Parameter eksperimen bermasalah',uncalibrated:'Parameter eksperimen belum tersedia'});
    const inRange=v=>typeof v==='number'&&Number.isFinite(v)&&v>=1&&v<=100;
    const valid=s.status==='scored'&&inRange(s.score)&&Number.isInteger(s.score);
    const malformed=s.status==='scored'&&!valid;
    return {status:malformed?'invalid_data':s.status||'unknown',
      experimental,
      label:malformed?'Skor tidak dapat dibaca':labels[s.status]||'Status skor belum tersedia',
      value:valid?number(s.score,0):'—',
      reason:malformed?'Server mengirim nilai skor yang tidak valid. Hubungi operator.':s.reason||'Mulai ulang server untuk memuat modul scoring terbaru.',
      trendValue:t.status==='ready'&&inRange(t.score)?number(t.score,1):'—',
      trendReason:t.reason||'Tren belum tersedia. Diperlukan sesi yang memenuhi syarat dan referensi kalibrasi yang sama.',
      sessions:typeof t.n_sessions==='number'&&Number.isInteger(t.n_sessions)&&t.n_sessions>=0?t.n_sessions:null,
      required:typeof t.required_sessions==='number'&&Number.isInteger(t.required_sessions)&&t.required_sessions>0?t.required_sessions:7,
      admin:s.admin_summary||'Belum ada kesimpulan skor. Keputusan praktik tetap oleh dosen/operator.',
      calibration:typeof s.calibration_id==='string'?s.calibration_id:null,
      components:s.components&&typeof s.components==='object'?s.components:null};
  }
  function model(r){
    r=r||{}; const m=r.metrics||{};
    const card=(label,value,unit,help)=>({label,value:number(value),unit,help});
    return {
      title:r.session_id||'Sesi belum tersedia',
      identity:r.nim||'Tanpa identitas',
      kind:r.development===true?'Uji pengembangan':r.development===false?'Sesi non-uji':'Status data belum diketahui',
      quality:r.quality_label||'Kualitas belum tersedia',
      notice:'Skor dan status ini bukan keputusan kesiapan praktik. Skor 1–100 adalah indeks performa, bukan persentase sehat atau izin praktik.',
      notes:Array.isArray(r.warnings)?r.warnings.map(String):[],
      cards:[
        card('Percobaan',m.n_total,'trial','Jumlah percobaan yang tercatat.'),
        card('Respons benar',m.n_correct,'trial','Respons benar dengan timing yang lolos pemeriksaan.'),
        card('Respons salah',m.n_error,'trial','Kesalahan pilihan warna; dilaporkan terpisah.'),
        card('Tanpa respons',m.n_lapse,'trial','Tidak merespons sampai batas waktu; bukan diagnosis microsleep.'),
        card('Respons terlalu cepat',m.n_anticipatory,'trial','Dikeluarkan dari statistik RT.'),
        card('Respons lolos timing',m.n_clean,'trial','Termasuk jawaban benar dan salah. Bukan jumlah benar.'),
        card('RT respons benar',m.rt_correct_median_ms,'ms','Median khusus jawaban benar. Data lama mungkin tidak menyimpan rincian trial.'),
        card('Variasi RT benar',m.rt_correct_iqr_ms,'ms IQR','Rentang kuartil waktu reaksi pada jawaban benar.'),
        card('RT semua respons',m.rt_median_ms,'ms','Median respons lolos timing, termasuk respons salah; untuk pembanding historis.'),
        card('Variasi semua RT',m.rt_iqr_ms,'ms IQR','IQR seluruh respons yang lolos timing.'),
        card('Estimasi PERCLOS',m.perclos_pct,'%','Estimasi dari EAR; belum menjadi penetapan kondisi kesehatan.'),
        card('Kedipan terdeteksi',m.blink_count,'event','Hasil detektor, masih membutuhkan validasi terhadap acuan.'),
        card('Frekuensi kedip',m.blink_rate_per_min,'/menit','Bukan ambang kelulusan atau kesiapan kerja.'),
        card('Penutupan panjang',m.closure_count,'event','Kandidat penutupan mata; tidak otomatis berarti microsleep.'),
        card('Kecepatan kamera',m.fps,'fps','Throughput perekaman yang dilaporkan server.'),
        card('Proporsi landmark',m.landmark_valid_frac,'0–1','1 berarti landmark tersedia di seluruh frame; bukan jaminan akurasi.'),
        card('Proses server',m.elapsed_s,'detik','Bukan durasi seluruh alur dari login hingga selesai.')
      ]
    };
  }
  function render(container,r,{compact=false}={}){
    const view=model(r), doc=container.ownerDocument;
    container.replaceChildren();
    function add(tag,text,parent=container,cls=''){
      const el=doc.createElement(tag); el.textContent=text; if(cls)el.className=cls;parent.append(el);return el;
    }
    add('p',view.kind+' · '+view.quality,container,'result-badge');
    add('h2',view.title+' · '+view.identity);
    if(r.participant_name)add('p','Peserta uji: '+r.participant_name+' · '+(r.participant_id||r.nim||''),container,'result-participant');
    const score=scoreModel(r),hero=add('section','',container,'score-overview');
    hero.setAttribute('aria-label','Skor dan status sesi');
    const current=add('div','',hero,'score-primary');
    add('h3','Skor sesi',current);
    add('div',score.value+' / 100',current,'score-value');
    const status=add('p',score.label,current,'score-status');status.dataset.status=score.status;
    add('p',score.reason,current,'score-help');
    if(score.experimental)add('p','Parameter uji pengembangan, bukan kalibrasi ilmiah. Skor dapat tersedia sejak sesi pertama yang memenuhi syarat; target 7 sesi hanya progres uji.',current,'result-notice');
    const trend=add('div','',hero,'score-trend');
    add('h3','Skor tren',trend);
    add('div',score.trendValue+' / 100',trend,'score-value');
    add('p','Rata-rata 5 sesi terakhir yang memenuhi syarat',trend,'score-status');
    add('p',score.trendReason,trend,'score-help');
    if(score.sessions!==null)add('p','Sesi memenuhi syarat: '+number(score.sessions,0)+' · minimum '+number(score.required,0),trend,'score-help');
    if(!compact){
      const admin=add('section','',container,'score-admin');
      add('h3','Ringkasan untuk operator',admin);
      add('p',score.admin,admin);
      if(score.calibration)add('p',(score.experimental?'Referensi parameter: ':'Referensi: ')+score.calibration,admin,'score-help');
      if(score.components){
        const c=score.components,component=v=>typeof v==='number'&&Number.isFinite(v)&&v>=0&&v<=1?number(v,3):'—';
        add('p','Komponen 0–1 · Ketepatan '+component(c.accuracy)+' · Kecepatan '+component(c.reaction)+' · Okular '+component(c.ocular),admin,'score-help');
      }
      add('p',score.experimental?'Skor eksperimen belum tervalidasi. Parameter ini bukan acuan ilmiah dan tidak menghasilkan keputusan FIT/UNFIT otomatis.':'Referensi kalibrasi tersedia tidak berarti instrumen tervalidasi. Tidak ada keputusan FIT/UNFIT otomatis.',admin,'score-help');
    }
    add('p',view.notice,container,'result-notice');
    if(r.saved_at)add('p','Disimpan: '+r.saved_at,container,'result-muted');
    const grid=add('div','',container,'result-grid');
    const chosen=compact?view.cards.filter(c=>['Respons benar','Respons salah','RT respons benar','Estimasi PERCLOS','Kecepatan kamera','Tanpa respons'].includes(c.label)):view.cards;
    for(const c of chosen){const box=add('div','',grid,'result-card');add('h3',c.label,box);add('div',c.value+' '+c.unit,box,'result-value');add('p',c.help,box,'result-muted');}
    if(view.notes.length){add('h3','Catatan pemeriksaan');const list=add('ul','',container,'result-warnings');for(const note of view.notes)add('li',note,list);}
    else add('p','Tidak ada catatan tambahan dari pemeriksa otomatis. Ini bukan bukti validasi instrumen.',container,'result-muted');
    return view;
  }
  const api={number,model,scoreModel,render};
  if(typeof module!=='undefined' && module.exports)module.exports=api;
  else root.FitResults=api;
})(typeof window!=='undefined'?window:globalThis);
