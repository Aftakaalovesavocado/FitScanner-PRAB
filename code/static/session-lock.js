/* A per-document token, never shared through localStorage/sessionStorage. */
(function(root,factory){if(typeof module==='object'&&module.exports)module.exports=factory;else root.createSessionLock=factory;})(typeof window==='undefined'?globalThis:window,function(options={}){
  const token=options.token||crypto.randomUUID(),request=options.fetch||((...args)=>fetch(...args));
  const now=options.now||(()=>performance.now());
  const every=options.setInterval||setInterval,cancel=options.clearInterval||clearInterval;
  let held=false,lost=false,closed=false,claiming=null,beating=null,timer=null,lastConfirmed=0;
  function stop(){if(timer!==null)cancel(timer);timer=null;}
  function lose(message){held=false;lost=true;stop();if(options.onLost)options.onLost(message);}
  async function send(path,keepalive=false,fields={}){
    const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),5000);
    try{
      const r=await request('/api/session/'+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...fields,owner_token:token}),signal:controller.signal,keepalive});
      const data=await r.json();
      if(!r.ok||data.ok!==true){const e=new Error(data.error||'Tidak dapat mengunci perangkat. Pastikan server terbaru berjalan.');e.status=r.status;throw e;}
      return data;
    }finally{clearTimeout(timeout);}
  }
  function claim(fields={}){
    if(claiming)return claiming;
    if(held)return Promise.resolve({ok:true});
    closed=false;lost=false;
    claiming=send('claim',false,fields).then(async data=>{
      if(closed){await send('release',true);throw new Error('Sesi ditutup.');}
      held=true;lastConfirmed=now();stop();timer=every(()=>heartbeat(),10000);return data;
    }).finally(()=>{claiming=null;});
    return claiming;
  }
  function heartbeat(){
    if(!held)return Promise.resolve(false);
    if(beating)return beating;
    beating=send('heartbeat').then(()=>{lastConfirmed=now();return true;}).catch(e=>{
      if(held&&(e.status===409||now()-lastConfirmed>=40000))lose(e.status===409?'Sesi tidak lagi aktif. Kembali ke halaman awal untuk mencoba lagi.':'Koneksi ke server terputus. Sesi dihentikan; hubungi operator.');
      return false;
    }).finally(()=>{beating=null;});
    return beating;
  }
  async function release({beacon=false}={}){
    if(!held&&!claiming)return;
    closed=true;held=false;stop();
    if(beacon&&typeof navigator!=='undefined'&&navigator.sendBeacon){
      if(navigator.sendBeacon('/api/session/release',new Blob([JSON.stringify({owner_token:token})],{type:'application/json'})))return;
    }
    try{return await send('release',true);}catch(_){/* Idle lease expires; active workers remain pinned. */}
  }
  return {token,claim,heartbeat,release,get held(){return held;},get lost(){return lost;}};
});
