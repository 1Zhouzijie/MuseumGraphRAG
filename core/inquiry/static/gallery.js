'use strict';
(() => {
  const $ = id => document.getElementById(id);
  const el = (tag, cls='', txt='') => {
    const n=document.createElement(tag); if(cls)n.className=cls; if(txt)n.textContent=txt; return n;
  };
  const svg=(tag,attrs={})=>{
    const n=document.createElementNS('http://www.w3.org/2000/svg',tag);
    for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));return n;
  };
  const paths={
    clock:'M3 11a9 9 0 1 1 2.5 7.3M3 5.5V11h5.5M12 7v5l3.5 2',
    image:'M6 3.5h12A2.5 2.5 0 0 1 20.5 6v12a2.5 2.5 0 0 1-2.5 2.5H6A2.5 2.5 0 0 1 3.5 18V6A2.5 2.5 0 0 1 6 3.5ZM4 17.5l4.8-4.8 3.5 3.5 4.9-5 3.3 3.4M8.8 7.3a1.5 1.5 0 1 1-.01 3.01 1.5 1.5 0 0 1 .01-3.01Z',
    send:'M12 20V4m-7 7 7-7 7 7',close:'M5.5 5.5l13 13m0-13-13 13',out:'M6 18 18 6H7m11 0v11',
    find:'M10.5 3a7.5 7.5 0 1 0 .01 15.01A7.5 7.5 0 0 0 10.5 3ZM16 16l5 5',
    new:'M12 4v16M4 12h16',book:'M12 5Q8 2.5 3 4v15q5-1.6 9 1 4-2.6 9-1V4q-5-1.5-9 1Zm0 0v15',
    map:'M5.5 9.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5ZM18 2.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5Zm0 14a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5ZM7.7 10.8l8.1-4.6M7.7 13.2l8.1 4.6'
  };
  function icon(id){
    const s=svg('svg',{viewBox:'0 0 24 24',fill:'none',stroke:'currentColor','stroke-width':id==='send'?2:1.75,'stroke-linecap':'round','stroke-linejoin':'round','aria-hidden':'true'});
    s.append(svg('path',{d:paths[id]}));return s;
  }
  document.querySelectorAll('[data-icon]').forEach(n=>n.append(icon(n.dataset.icon)));
  const input=$('question'),thread=$('thread'),sheet=$('details'),historyBox=$('history');
  const media=matchMedia('(prefers-reduced-motion: reduce)');
  let session='',busy=false,photo='',timer=0,loadId=0;
  function notice(msg='') {
    clearTimeout(timer);$('alert').textContent=msg;$('alert').hidden=!msg;
    if(msg)timer=setTimeout(()=>notice(),5000);
  }
  class Notice extends Error {}
  function readable(error){
    return error instanceof Notice ? error.message : '暂时无法访问，请稍后重试。';
  }
  async function request(url,body){
    const res=await fetch(url,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{cache:'no-store'});
    if(!res.ok){
      const known={403:'请从本机问答页重试。',404:'未找到所需内容。',429:'当前有其他问题正在处理，请稍后再试。',422:'请重新选择图片。',503:'暂时无法完成查询，请稍后重试。'};
      const invalid=url==='/api/photo'?'请选择 5 MB 以内的 JPG、PNG 或 WebP 图片。':'请输入有效的问题，最多 350 字。';
      throw new Notice(known[res.status]||([400,413].includes(res.status)?invalid:'暂时无法访问，请稍后重试。'));
    }
    return await res.json();
  }
  function resize(){
    input.style.height='auto';
    input.style.height=Math.min(144,Math.max(32,input.scrollHeight))+'px';
    $('submit').disabled=busy||!(photo||input.value.trim());
  }
  function locked(value){
    busy=value;
    for(const id of ['recent','fresh','attach','photo'])$(id).disabled=value;
    $('composer').setAttribute('aria-busy',String(value));resize();
  }
  function attach(data){
    photo=data;$('attachment').hidden=!photo;
    const preview=$('attachment').querySelector('img');
    if(data)preview.src='data:image/jpeg;base64,'+data;else preview.removeAttribute('src');
    resize();
  }
  const link=(url,cls='')=>{
    const a=el('a',cls);a.href=url;a.rel='noopener noreferrer';a.target='_blank';return a;
  };
  function thumb(card){
    const n=el('img');n.alt='';n.loading='lazy';n.src=card.image;n.onerror=()=>n.remove();return n;
  }
  function action(label,id,fn){
    const b=el('button');b.type='button';b.append(icon(id),label);b.onclick=fn;return b;
  }
  function drawer(title,map=false){
    $('detailTitle').textContent=title;sheet.classList.toggle('map',map);
    const panel=$('detailBody');panel.replaceChildren();if(!sheet.open)sheet.showModal();return panel;
  }
  function sources(cards,target=0){
    const wrap=drawer('馆方资料');
    cards.forEach((card,j)=>{
      const a=link(card.url,'record'+(target===j+1?' here':''));
      a.append(el('span','no',String(j+1)));
      if(card.image)a.append(thumb(card));
      const info=el('div');info.append(el('strong','',card.name),el('small','',card.number));
      a.append(info,icon('out'));a.setAttribute('aria-label','查看馆方原页 '+card.name+' '+card.number);wrap.append(a);
    });
    wrap.scrollTop=0;wrap.querySelector('.here')?.scrollIntoView({block:'nearest'});
  }
  function drawNetwork(data){
    const panel=drawer('藏品关联图',true),box=el('div','network'),info=el('div','nodeInfo');
    panel.append(box,info);
    const points=data.points,edges=data.links;
    const short=(str,max)=>{const a=[...str];let len=0,i=0;for(;i<a.length;i++){len+=a[i].charCodeAt(0)>255?2:1;if(len>max)break}return a.slice(0,i).join('')+(i<a.length?'…':'')};
    const neighbours=points.map(()=>[]);
    for(const [u,v,r] of edges){neighbours[u].push([v,r]);neighbours[v].push([u,r])}
    const linked=new Set([0]);for(const x of linked)for(const y of neighbours[x])linked.add(y[0]);
    const path=linked.size===points.length && edges.length===points.length-1 && points.every((p,i)=>neighbours[i].length<=2) && points.length<=6;
    let selected=0;
    function paint(ix){
      selected=ix;
      const current=points[ix];info.replaceChildren(el('span','',current.kind+(current.code?' · '+current.code:'')),el('b','',current.name));
      if(current.url){const a=link(current.url);a.append('馆方原页',icon('out'));info.append(a)}
      box.querySelectorAll('.vertex').forEach(v=>{
        const active=+v.dataset.index===ix,art=v.dataset.art==='1',rect=v.querySelector('rect');
        rect.setAttribute('stroke',active?'#295e50':art?'#8daa9a':'#c3ab84');
        rect.setAttribute('fill',active?'#245448':art?'#fff':'#fffaf1');
        v.querySelectorAll('text').forEach((t,n)=>t.setAttribute('fill',active?n?'#fff':'#e0eee9':n?'#1e3c33':'#657165'));
        v.setAttribute('aria-pressed',String(active));
      });
    }
    function render(){
      const w=box.clientWidth||760,compact=w<625;
      let height=0,width=w,lines=[],pos=[];
      const line=(u,v,r,forward=true)=>lines.push([u,v,r,forward]);
      if(path){
        let at=neighbours.findIndex(r=>r.length===1),prev=-1;const list=[];
        while(at>=0 && list.length<points.length){
          list.push(at);const next=neighbours[at].find(z=>z[0]!==prev);
          if(!next)break;
          line(at,next[0],next[1],edges.some(z=>z[0]===at&&z[1]===next[0]));prev=at;at=next[0];
        }
        const col=compact||points.length>5||w<points.length*158;
        const pitch=Math.max(84,Math.min(112,Math.floor((window.innerHeight*.55-8)/list.length)));
        height=col?list.length*pitch+8:236;
        const nw=col?Math.min(w-50,302):Math.min(190,(w-32-66*(list.length-1))/list.length);
        list.forEach((i,j)=>{pos[i]=col?[w/2,4+pitch*(j+.5),nw]:[18+nw/2+j*(w-36-nw)/(list.length-1),height/2,nw]});
      } else {
        const left=points.map((_,i)=>i).filter(i=>edges.some(x=>x[0]===i));
        const right=points.map((_,i)=>i).filter(i=>!left.includes(i));
        const mid=left.filter(i=>edges.some(x=>x[1]===i));
        const columns=[left.filter(i=>!mid.includes(i)),mid,right].filter(col=>col.length);
        width=Math.max(w,columns.length*200+60);
        height=Math.max(222,Math.max(...columns.map(c=>c.length))*82+26);
        const nw=Math.min(228,(width-44-78*(columns.length-1))/columns.length);
        columns.forEach((col,j)=>col.forEach((i,k)=>{pos[i]=[columns.length===1?width/2:22+nw/2+j*(width-44-nw)/(columns.length-1),(k+.5)*(height-12)/col.length+6,nw]}));
        edges.forEach(([u,v,r])=>line(u,v,r));
      }
      const root=svg('svg',{viewBox:'0 0 '+width+' '+height,role:'group','aria-label':'藏品之间的关联'});
      root.style.width=width+'px';root.style.height=height+'px';
      for(const [u,v,rel,forward] of lines){
        if(!pos[u]||!pos[v])continue;
        const [x,y,a]=pos[u],[xx,yy,b]=pos[v],up=x===xx;
        const x1=up?x:x+Math.sign(xx-x)*a/2,x2=up?xx:xx-Math.sign(xx-x)*b/2;
        const y1=up?y+Math.sign(yy-y)*30:y,y2=up?yy-Math.sign(yy-y)*30:yy;
        const cx=(x1+x2)/2,cy=(y1+y2)/2;
        root.append(svg('path',{d:'M'+x1+' '+y1+' C'+cx+' '+y1+' '+cx+' '+y2+' '+x2+' '+y2,stroke:'#92a69a','stroke-width':1.4,fill:'none'}));
        const tip=forward?[x2,y2]:[x1,y1];let rot=up?(yy>y?90:-90):(xx>x?0:180);
        root.append(svg('path',{d:'M -7 -3 L 0 0 L -7 3',fill:'none',stroke:'#738e80','stroke-width':1.6,transform:'translate('+tip.join(' ')+') rotate('+(rot+(forward?0:180))+')'}));
        const text=svg('text',{x:cx+(up?12:0),y:cy+(up?4:-7),'font-size':12,fill:'#53685f','text-anchor':up?'start':'middle',stroke:'#faf9f4','stroke-width':5,'paint-order':'stroke'});
        text.textContent=rel;root.append(text);
      }
      pos.forEach(([x,y,a],i)=>{
        const p=points[i],g=svg('g',{class:'vertex',role:'button',tabindex:'0','aria-label':p.kind+' '+p.name+' '+p.code,transform:'translate('+x+' '+y+')'});
        g.dataset.index=i;g.dataset.art=p.url?'1':'0';
        const tip=svg('title');tip.textContent=p.name;g.append(tip,svg('rect',{x:-a/2,y:-30,width:a,height:60,rx:11}));
        const t=svg('text',{'font-size':12,'text-anchor':'middle',y:-6});t.textContent=p.kind;
        const val=svg('text',{'font-size':14,'font-weight':500,'text-anchor':'middle',y:15});
        val.textContent=short(p.code||p.name,Math.floor((a-14)/7.8));g.append(t,val);
        g.onclick=()=>paint(i);g.onkeydown=ev=>{if(['Enter',' '].includes(ev.key)){ev.preventDefault();paint(i)}};root.append(g);
      });
      box.replaceChildren(root);paint(selected);
    }
    render();let frame;const redraw=()=>{cancelAnimationFrame(frame);frame=requestAnimationFrame(render)};
    window.addEventListener('resize',redraw);sheet.addEventListener('close',()=>{window.removeEventListener('resize',redraw);cancelAnimationFrame(frame)},{once:true});
  }
  function turn(question){
    const card=el('article','exchange'),q=el('div','prompt',question),reply=el('div','reply');
    const stamp=el('img');stamp.src='/seal.svg';stamp.alt='';
    const name=el('div','speaker');name.append(stamp,'馆藏问答');
    const text=el('div','answer');reply.append(name,text);card.append(q,reply);thread.append(card);
    return {card,text};
  }
  function answer(t,n){
    const box=n.text;box.replaceChildren();
    for(const p of t.passages){
      if(t.choices.length && /^\d+[.、]/.test(p.text) && /馆方类型为/.test(p.text) && t.choices.some(c=>p.text.includes(c.number)))continue;
      const paragraph=el('p',p.lead?'lead':'',p.text);
      const grouped=p.cites.length>2 && p.cites.every((n,i)=>n===p.cites[0]+i);
      if(grouped){
        const cite=el('button','cite',p.cites[0]+'–'+p.cites[p.cites.length-1]);
        cite.setAttribute('aria-label','查看这 '+p.cites.length+' 条馆方资料');
        cite.onclick=()=>sources(t.sources,p.cites[0]);paragraph.append(cite);
      }
      for(const j of grouped?[]:p.cites.slice(0,3)){
        const cite=el('button','cite',String(j));cite.title=t.sources[j-1].name;
        cite.setAttribute('aria-label','查看第 '+j+' 条馆方资料');cite.onclick=()=>sources(t.sources,j);paragraph.append(cite);
      }
      if(!grouped&&p.cites.length>3){const more=el('button','cite','+'+(p.cites.length-3));more.onclick=()=>sources(t.sources);paragraph.append(more)}
      box.append(paragraph);
    }
    if(t.choices.length){
      const gallery=el('div','choices');
      for(const c of t.choices){const item=link(c.url);if(c.image)item.append(thumb(c));item.append(el('strong','',c.name),el('small','',c.number));gallery.append(item)}
      box.append(gallery);
    }
    const bar=el('div','sourceBar');
    if(t.sources.length)bar.append(action('馆方资料','book',()=>sources(t.sources)));
    if(t.diagram)bar.append(action('关联图','map',()=>drawNetwork(t.diagram)));
    if(bar.children.length)box.append(bar);
  }
  function reveal(card,end=false){
    requestAnimationFrame(()=>{
      if(end)thread.scrollTop=thread.scrollHeight;
      else thread.scrollTo({top:Math.min(thread.scrollHeight-thread.clientHeight,card.offsetTop-thread.offsetTop),behavior:media.matches?'instant':'smooth'});
    });
  }
  async function send(ev){
    ev.preventDefault();if(busy)return;
    const q=input.value.trim(),pic=photo;
    if(!q&&!pic){input.focus();return}
    locked(true);notice();document.body.classList.remove('welcome');
    const row=turn(q||(pic?'查找相似藏品':'')),pending=el('span','working');pending.append(el('span'));
    pending.setAttribute('role','status');pending.setAttribute('aria-label','正在查询');row.text.append(pending);
    attach('');input.value='';resize();reveal(row.card,true);
    try{
      const data={question:q,session_id:session||undefined};if(pic)data.image=pic;
      const t=await request(pic?'/api/photo':'/api/chat',data);
      session=t.session_id;answer(t,row);reveal(row.card);
    }catch(error){
      row.card.remove();if(!thread.childElementCount)document.body.classList.add('welcome');
      if(!input.value)input.value=q;if(pic)attach(pic);notice(readable(error));
    }finally{locked(false);if(matchMedia('(pointer:fine)').matches)input.focus({preventScroll:true})}
  }
  function fresh(){
    if(busy)return;session='';input.value='';thread.replaceChildren();attach('');notice();
    document.body.classList.add('welcome');resize();input.focus({preventScroll:true});
  }
  async function openConversation(id){
    if(busy)return;
    historyBox.close();locked(true);notice();
    try{
      const data=await request('/api/sessions/'+encodeURIComponent(id));
      thread.replaceChildren();attach('');input.value='';session=id;
      document.body.classList.remove('welcome');
      for(const row of data.turns)answer(row,turn(row.question));
      reveal(thread.lastChild,true);
    }catch(e){notice(readable(e))}finally{locked(false)}
  }
  async function list(){
    const token=++loadId,area=$('sessions'),query=$('filter').value.trim();
    try{
      const data=await request('/api/sessions?q='+encodeURIComponent(query));
      if(token!==loadId)return;area.replaceChildren();
      if(!data.sessions.length)area.append(el('p','empty',query?'没有找到相关对话':'还没有历史对话'));
      for(const s of data.sessions){
        const b=el('button','convo'+(session===s.id?' now':''));b.title=s.title;
        b.append(el('span','',s.title),el('small','',s.date));b.onclick=()=>openConversation(s.id);area.append(b);
      }
    }catch(e){if(token===loadId)area.replaceChildren(el('p','empty','无法读取历史对话，请稍后再试。'))}
  }
  $('recent').onclick=()=>{$('filter').value='';$('sessions').replaceChildren();historyBox.showModal();list();$('filter').focus()};
  $('filter').oninput=list;$('fresh').onclick=fresh;
  $('filter').onkeydown=ev=>{if(ev.key==='Escape'&&!ev.isComposing){ev.preventDefault();historyBox.close()}};
  document.querySelectorAll('dialog').forEach(d=>{
    d.querySelector('.dismiss').onclick=()=>d.close();
    d.onclick=ev=>{if(ev.target===d){const r=d.getBoundingClientRect();if(ev.clientX<r.left||ev.clientX>r.right||ev.clientY<r.top||ev.clientY>r.bottom)d.close()}};
  });
  document.querySelector('.wordmark').onclick=ev=>{ev.preventDefault();fresh()};
  input.oninput=resize;input.onkeydown=ev=>{if(ev.key==='Enter'&&!ev.shiftKey&&!ev.isComposing&&ev.keyCode!==229){ev.preventDefault();if(!busy)$('composer').requestSubmit()}};
  $('composer').onsubmit=send;
  $('attach').onclick=()=>$('photo').click();
  $('attachment').querySelector('button').onclick=()=>attach('');
  $('photo').onchange=()=>{
    const file=$('photo').files[0];$('photo').value='';if(!file)return;
    if(!['image/jpeg','image/webp','image/png'].includes(file.type)||file.size>5242880||!file.size){notice('请选择 5 MB 以内的 JPG、PNG 或 WebP 图片。');return}
    const reader=new FileReader();reader.onload=()=>attach(String(reader.result).split(',')[1]);reader.onerror=()=>notice('无法读取这张图片。');reader.readAsDataURL(file);
  };
  window.addEventListener('resize',resize);resize();
})();
