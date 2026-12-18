/* 小戴Studies · 墨线猫 v1.1. Original peek drawing from direction A.
   ViewBox 4 0 48 44. The ledge stays at y=38 in every pose. */
(function(root, factory) {
  const cat = factory();
  if (typeof module === 'object' && module.exports) module.exports = cat;
  else root.InkCat = cat;
})(globalThis, function() {
  'use strict';
  // [name, duration in ms, key pose, context, movement]
  const variants = {
    logo:    ['探头', 0, 0, '品牌标志', '双爪搭在纸边，保留一枚紫色铃铛。'],
    wave:    ['招手', 1320, .46, '站标悬停', '耳朵先动，抬头眯眼，举起右爪挥两下。'],
    peek:    ['张望', 1200, .55, '试读分隔', '探出头看向旁边的文字，再落回纸边。'],
    read:    ['翻书', 1550, .48, '阅读手记', '低头看书，视线随书页从右移到左。'],
    skeptic: ['疑惑', 1250, .53, '反例点评', '一只耳朵压低，眯起眼，冒出一个小问号。'],
    nap:     ['打盹', 1850, .58, '空状态', '眼睛慢慢合上，脑袋伏下，轻轻呼一口气。'],
    saved:   ['喜欢', 1100, .55, '收藏成功', '闭眼笑一下，小爱心从耳边浮起。'],
    stamp:   ['盖章', 1160, .60, '复制或解锁', '举爪，把一颗紫色小星星盖在纸上。']
  };
  for (const info of Object.values(variants)) Object.freeze(info);
  Object.freeze(variants);
  const clamp = v => Math.max(0, Math.min(1,v));
  const step = (a,b,t) => { const k=clamp((t-a)/(b-a));return k*k*(3-2*k) };
  const rnd = n => Math.round(n*100)/100;
  const esc = s => String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;');
  const path = (d,attrs='') => '<path d="'+d+'" '+attrs+'/>';
  const dot = (x,y,r,fill='currentColor') => '<circle cx="'+x+'" cy="'+y+'" r="'+r+'" stroke="none" fill="'+fill+'"/>';
  const group = (transform,shapes,attrs='') => '<g transform="'+transform+'" '+attrs+'>'+shapes+'</g>';
  const at = (x,y) => 'translate('+rnd(x)+' '+rnd(y)+')';
  // Keep the face and ink independent of the site's text/surface colors.
  const bodyFill='var(--cat-paper,#ffffff)';
  const rim='var(--cat-rim,transparent)';
  const accent='#7c3aed';
  const wash='#f3effe';
  const purple='stroke="'+accent+'"';
  const valid = name => Object.hasOwn(variants,name) ? name : 'logo';

  // One continuous outline. Ears and face move relative to two fixed points on the ledge.
  function draw(name,progress) {
    const t=name==='logo'?0:clamp(progress), is=k=>name===k;
    const rise=(a,b,c,d)=>step(a,b,t)*(1-step(c,d,t));
    const pulse=rise(.08,.29,.76,.98), wink=rise(.03,.08,.095,.15);
    const wave=is('wave')?rise(.16,.34,.71,.89):0;
    const lift=is('peek')?pulse:0, nap=is('nap')?rise(.04,.31,.71,.98):0;
    const quirk=is('skeptic')?pulse:0, read=is('read')?pulse:0;
    const heart=is('saved')?pulse:0, stamp=is('stamp')?pulse:0;
    const prep=is('logo')?0:rise(0,.07,.07,.18);
    const reach=is('wave')?pulse:0;
    const bounce=rise(.18,.24,.24,.34);
    const squash=rise(.83,.92,.92,1);
    const x=rnd(-1.6*reach-3.1*lift-1.5*quirk-1.6*stamp);
    const y=rnd(1.25*prep+1.1*squash-(4.3+bounce)*reach-4.8*lift+4.3*nap-2.75*read-2*heart-1.1*stamp+2.4*stamp*rise(.32,.42,.42,.56));
    const flick=rise(.02,.085,.085,.2)+.45*rise(.69,.74,.74,.83);
    const earL=rnd(2.3*flick+3.1*quirk+1.2*nap), earR=rnd(1.7*rise(.08,.13,.13,.22)-1.5*quirk+1.2*nap);
    const d='M13 38 C13 '+(24+y)+' '+(15+x)+' '+(17+y)+' '+rnd(17+x-earL*.55)+' '+rnd(10+y+earL)+
      ' L'+(23+x)+' '+(16+y)+' C'+(26+x)+' '+(15+y)+' '+(30+x)+' '+(15+y)+' '+(33+x)+' '+(16+y)+
      ' L'+rnd(39+x+earR*.55)+' '+rnd(10+y+earR)+' C'+(41+x)+' '+(17+y)+' 43 '+(24+y)+' 43 38';
    let art=path(d,'fill="'+bodyFill+'"');
    const lookX=rnd(-2.1*lift+quirk+read*(1.4-2.8*step(.35,.62,t))+stamp+reach*.45);
    const lookY=rnd(-lift+read*1.0+.6*stamp);
    const smile=Math.max(wave,heart,stamp*rise(.36,.43,.64,.72));
    const shut=Math.max(smile,nap,quirk);
    const openness=rnd(Math.max(.38,1-Math.max(shut,wink)));
    let face='';
    for(const eye of [23,33]){
      if(shut>.5){
        const arch=rnd(-3.2*smile+2.5*nap+.5*quirk);
        face+=path('M'+(eye-2.1)+' 24.5 q2.1 '+arch+' 4.2 '+rnd((eye<28?.75:-.75)*quirk));
      }else face+=group(at(eye,24)+' scale(1 '+openness+')',dot(0,0,1.42));
    }
    face+=smile>.5?path('M25.9 27.3q2.1 3.5 4.2 0'):path('M26.5 27.5 28 29l1.5-1.5');
    art+=group(at(x+lookX,y+lookY),face,'data-part="face"');
    const bellOpacity=1-step(1.2,3.3,y);
    art+='<circle data-part="bell" cx="'+rnd(28+x+reach*Math.sin(t*20)*1.2)+'" cy="'+rnd(34.5+Math.min(y,1))+'" r="2.1" '+purple+' fill="'+wash+'" opacity="'+bellOpacity+'"/>';
    art+=path('M9 38H47','data-part="ledge"');
    art+=path('M15.5 38C15.5 33.8 21 33.8 21 38','fill="'+bodyFill+'"');
    // The raised paw is drawn from the wrist; its base never slides along the paper.
    const press=is('stamp')?rise(.12,.26,.28,.41)+.3*rise(.42,.47,.48,.57):0;
    const up=wave||press;
    const swing=wave*Math.sin((t-.31)*Math.PI*10);
    const shoulder=rnd(37.75+up*4.4+swing*2.8);
    const high=rnd(34.85-15*wave-10*press+Math.abs(swing)*1.1);
    const radius=rnd(2.75+up*1.95);
    const paw='M35 38 C35 '+rnd(33.8-up*5)+' '+rnd(shoulder-radius)+' '+rnd(high+radius*2)+' '+rnd(shoulder-radius)+' '+rnd(high+radius)+
       ' a'+radius+' '+radius+' 0 0 1 '+rnd(2*radius)+' 0 C'+rnd(shoulder+radius)+' '+rnd(high+radius*2)+' 40.5 '+rnd(33.8-up*3)+' 40.5 38';
    art+=path(paw,'data-part="paw" fill="'+bodyFill+'"');
    if(wave>.3){
      art+=group(at(shoulder,high+4.5)+' scale('+rnd(wave)+')',
        dot(0,1.8,1.55,accent)+dot(-2,-.3,.74,accent)+dot(0,-1.6,.74,accent)+dot(2,-.3,.74,accent));
      art+=group(at(43,15)+' scale('+rnd(wave)+')',path('M0 0l2-4M4 2l3-1',purple));
    }
    if(quirk>0)art+=group(at(45,13)+' scale('+quirk+')',path('M-3-2c0-4 6-4 6 0 0 2-3 2-3 4',purple)+dot(0,5,1.1,accent));
    if(nap>0)art+=group(at(44,14-6*nap)+' scale('+nap+')',path('M-2 3h4l-4 4h4M1-2h3l-3 3h3',purple+' stroke-width="1.4"'));
    if(heart>0)art+=group(at(45,15-13*t)+' scale('+heart*.82+')',path('M0 4C-12-3-3-8 0-4 3-8 12-3 0 4Z','fill="'+accent+'" stroke="none"'));
    if(read>0){
      const turn=rnd(11-22*step(.23,.64,t));
      art+=group(at(28,39)+' scale('+read+')',
        path('M0 0Q-7-3-13-2V-11Q-7-12 0-9Q7-12 13-11V-2Q7-3 0 0Z','fill="'+bodyFill+'"')+
        path('M0 0V-9Q'+turn/2+' -12.6 '+turn+' -12v8Q'+turn/2+' -4 0 0','fill="'+wash+'" '+purple+' stroke-width="1.4"'));
    }
    if(stamp>0){
      const seal=rise(.16,.29,.78,.91);
      art+=group(at(38,33-10*press)+' scale('+seal+')',
        '<rect x="-5.6" y="-5.6" width="11.2" height="11.2" rx="2" fill="'+wash+'" '+purple+'/>'+
        path('M0-4Q.6-.6 4 0Q.6.6 0 4Q-.6.6-4 0Q-.6-.6 0-4Z','stroke="none" fill="'+accent+'"'));
      const flash=rise(.39,.45,.53,.67);
      if(flash)art+=group(at(45,27)+' scale('+flash+')',path('M0 0l3-3M1 4h4',purple));
    }
    // Put the rim behind the silhouette only. The paw and ledge are inked
    // on top so their intersections never get a second, internal white line.
    const outline=path(d)+(up>0 ? path(paw) : '')+path('M9 38H47');
    return '<g data-part="rim" stroke="'+rim+'" stroke-width="3.85" fill="none">'+outline+'</g>'+art;
  }
  function frame(name,t,theme,mono){
    let art=draw(name,t).replaceAll('currentColor','#141318');
    if(mono) art=art.replaceAll(accent,'#141318').replaceAll(wash,bodyFill);
    if(theme==='dark')return art.replaceAll(bodyFill,'#f6f5fa').replaceAll(rim,'#f6f5fa');
    if(theme==='light')return art.replaceAll(bodyFill,'#ffffff').replace(/<g data-part="rim".*?<\/g>/,'');
    return art;
  }
  function svg(name='logo',opt={}){
    name=valid(name);
    const t=Number.isFinite(opt.progress)?opt.progress:variants[name][2];
    const aria=opt.label?'role="img" aria-label="'+esc(opt.label)+'"':'aria-hidden="true"';
    const theme=opt.theme==='dark'||opt.theme==='light'?opt.theme:'auto';
    const inner=frame(name,t,theme,opt.mono);
    const output='<svg xmlns="http://www.w3.org/2000/svg" width="48" height="44" viewBox="4 0 48 44" fill="none" stroke="#141318" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" '+aria+' data-ink-cat="'+name+'" data-coat="'+theme+'" data-mono="'+!!opt.mono+'">'+inner+'</svg>';
    return output;
  }
  const owners=new WeakMap();
  function bind(host,name='wave',opt={}){
    name=valid(name);
    const el=host.matches('svg[data-ink-cat]')?host:host.querySelector('svg[data-ink-cat]');
    if(!el)throw new Error('InkCat.bind needs an inline InkCat.svg');
    owners.get(host)?.destroy();
    const reduced=matchMedia('(prefers-reduced-motion: reduce)');
    const events=new AbortController();
    let id=0,start=null,playing=false;
    function pose(t){
      el.innerHTML=frame(name,t,el.dataset.coat,el.dataset.mono==='true');
      opt.onFrame?.(t);
    }
    function stop(){cancelAnimationFrame(id);playing=false}
    function seek(t){stop();pose(clamp(t))}
    function play(){
      stop();
      if(!variants[name][1]||reduced.matches){pose(variants[name][2]);return}
      start=null;playing=true;
      function tick(now){
        if(!el.isConnected||!host.contains(el)){stop();return}
        if(start===null)start=now;
        const t=clamp((now-start)*Math.max(.1,Number(opt.speed)||1)/variants[name][1]);
        pose(t);
        if(t<1)id=requestAnimationFrame(tick);
        else {playing=false;if(opt.hold)pose(variants[name][2])}
      }
      id=requestAnimationFrame(tick);
    }
    function trigger(){if(!playing&&!reduced.matches)play()}
    const listen=(event,fn)=>host.addEventListener(event,fn,{signal:events.signal});
    if(opt.interactive!==false){
      listen('pointerenter',e=>{if(e.pointerType!=='touch')trigger()});
      listen('pointerdown',e=>{if(e.pointerType==='touch')trigger()});
      listen('focus',()=>{if(host.matches(':focus-visible'))trigger()});
    }
    reduced.addEventListener('change',()=>seek(opt.hold?variants[name][2]:0),{signal:events.signal});
    const api={play,seek,stop,destroy(){stop();events.abort();owners.delete(host)}};
    owners.set(host,api);
    if(opt.autoplay)play();
    return api;
  }
  return Object.freeze({svg,bind,variants});
});
