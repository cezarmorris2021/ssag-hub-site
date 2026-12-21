(()=>{
  const anchor=document.getElementById('currentStatePanel')||document.getElementById('healthPanel');
  if(!anchor)return;
  const panel=document.createElement('section'); panel.className='panel';panel.id='live-repo-inventory';
  panel.innerHTML='<div class="eyebrow">LIVE GITHUB INVENTORY • PUBLIC REPOSITORIES</div><h2>Latest source projects — live or last verified snapshot</h2><p class="muted">This inventory shows public source repositories, not proof that an app is deployed or earning revenue. Private repositories and Vercel-only builds are not included. The historical 389-asset baseline remains unchanged.</p><div class="toolbar"><button class="btn ice" id="repo-refresh" type="button">Refresh live inventory</button><span class="muted" id="repo-freshness" role="status">Loading current GitHub repositories…</span></div><div id="repo-metrics" class="metrics"></div><div id="repo-grid" class="grid"></div>';
  anchor.after(panel);
  const refreshBtn=document.getElementById('repo-refresh'),status=document.getElementById('repo-freshness'),metrics=document.getElementById('repo-metrics'),grid=document.getElementById('repo-grid');
  const owners=['cezarmorris2021','datatranferservice-hue'];let busy=false; let lastResult=null;
  const stamp=x=>{if(!x)return 'Unknown';const d=new Date(x);return isNaN(d.getTime())?'Unknown':d.toLocaleString();};
  function put(parent,tag,cls,label){const el=document.createElement(tag);if(cls)el.className=cls;if(label!==undefined)el.textContent=label;parent.appendChild(el);return el;}
  function render(repositories){
    const data=repositories.filter(v=>v.private===false && owners.includes(v.owner?.login) && /^https:\/\/github\.com\//i.test(v.html_url||'')).sort((a,b)=>new Date(b.pushed_at||b.updated_at)-new Date(a.pushed_at||a.updated_at));
    metrics.replaceChildren();grid.replaceChildren();
    const metric=put(metrics,'div','metric');put(metric,'strong','',String(data.length));put(metric,'span','','Visible public repositories');
    const deployed=put(metrics,'div','metric');put(deployed,'strong','',String(data.filter(x=>x.has_pages).length));put(deployed,'span','','GitHub Pages configured (not verified live)');
    for(const repo of data){
      const card=put(grid,'div','card');put(card,'span','badge',repo.archived?'ARCHIVED SOURCE':'SOURCE REPOSITORY');put(card,'h3','',repo.name);
      put(card,'p','',repo.description||'No repository description supplied.');
      put(card,'p','',repo.owner.login+' • Last code push: '+stamp(repo.pushed_at));
      const a=put(card,'a','btn','View source');a.href=repo.html_url;a.target='_blank';a.rel='noopener noreferrer';
      if(repo.homepage&&/^https:\/\//i.test(repo.homepage)){const h=put(card,'a','btn ice','Website listed by repo');h.href=repo.homepage;h.target='_blank';h.rel='noopener noreferrer';}
    }
    return data.length;
  }
  async function readSnapshot(){
    const r=await fetch('./repository-inventory.json',{cache:'no-store'});if(!r.ok)throw Error('Stored snapshot unavailable');
    const x=await r.json();if(!Array.isArray(x.repositories)||!x.checkedAt||!x.repositories.length)throw Error('Invalid stored snapshot');
    return {repositories:x.repositories,checkedAt:x.checkedAt,source:x.source||'stored snapshot'};
  }
  async function fetchOwner(owner){
    const data=[];
    for(let page=1;page<=20;page++){
      const r=await fetch('https://api.github.com/users/'+encodeURIComponent(owner)+'/repos?per_page=100&sort=updated&type=public&page='+page,{cache:'no-store',headers:{Accept:'application/vnd.github+json'},signal:AbortSignal.timeout(12000)});
      if(!r.ok)throw Error('GitHub request '+r.status+' for '+owner);
      const x=await r.json();if(!Array.isArray(x))throw Error('Invalid inventory response for '+owner);
      data.push(...x.filter(v=>v.private===false));if(x.length<100)return data;
    }
    throw Error('Inventory pagination limit reached');
  }
  async function load(){
    if(busy)return;busy=true;refreshBtn.disabled=true;
    if(!lastResult){
      try{lastResult=await readSnapshot();const n=render(lastResult.repositories);status.textContent='Last verified snapshot: '+stamp(lastResult.checkedAt)+' • '+n+' repositories • checking live GitHub…';}catch(e){status.textContent='Checking GitHub now…';}
    }else{status.textContent='Checking GitHub now • keeping last verified list visible…';}
    try{
      const results=await Promise.all(owners.map(fetchOwner));
      const data=results.flat(),now=new Date().toISOString();
      const n=render(data);lastResult={repositories:data,checkedAt:now,source:'live GitHub response'};
      status.textContent='Last fetched: '+stamp(now)+' • Live GitHub response • '+n+' repositories';
    }catch(e){
      if(lastResult){const n=render(lastResult.repositories);status.textContent='Live inventory unavailable ('+e.message+'). Showing last verified list from '+stamp(lastResult.checkedAt)+' • '+n+' repositories; not live.';}
      else{status.textContent='Live and stored inventory unavailable: '+e.message;grid.replaceChildren();put(grid,'p','muted','GitHub inventory failed to load. Use the refresh button later.');}
    }finally{busy=false;refreshBtn.disabled=false;}
  }
  refreshBtn.addEventListener('click',load);load();
  setInterval(()=>{if(!document.hidden)load();},300000);
})();