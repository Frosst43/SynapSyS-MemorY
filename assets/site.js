'use strict';
const $=s=>document.querySelector(s), $$=s=>Array.from(document.querySelectorAll(s));
const steps=$$('.step'), shots=$$('.shot'), play=$('[data-play]'), zoom=$('dialog');
let selected=0, timer;
const preview=$('.preview'), clients=$$('[data-client]');
const first=shots[0], screenshot=first.querySelector('img');
const prefix=first.getAttribute('href').replace(/7\.png$/,'');
const spanish=document.documentElement.lang==='es';
function switches(mask){
  const names=[];
  clients.forEach((b,j)=>{
    const on=!!(mask & (1<<j));
    b.setAttribute('aria-checked',String(on));
    if(on) names.push(b.textContent);
  });
  return names;
}
function previewState(mask){
  const names=switches(mask);
  const url=prefix+mask+'.png';
  first.setAttribute('href',url);
  screenshot.src=url;
  screenshot.alt=names.length ? (spanish?'Conexiones activas · ':'Connected assistants · ')+names.join(', ') : shots[2].querySelector('img').alt;
}
clients.forEach((b,j)=>b.addEventListener('click',()=>{
  let mask=clients.reduce((value,btn,k)=>value | (btn.getAttribute('aria-checked')==='true'?1<<k:0),0);
  show(0);stop();previewState(mask ^ (1<<j));
}));
preview.hidden=false;
function show(i){
  selected=i;
  if(i===2) switches(0); else previewState(7);
  steps.forEach((s,j)=>{s.setAttribute('aria-pressed',String(i===j));shots[j].hidden=i!==j});
  $('.count').textContent='0'+(i+1)+' / 03';
  if(i===2) stop();
}
function stop(){
  clearInterval(timer);timer=null;
  play.classList.remove('playing');
  play.querySelector('span').textContent=selected===2?play.dataset.again:play.dataset.start;
}
function start(){
  if(selected===2) show(0);
  previewState(7);
  clearInterval(timer);
  play.classList.add('playing');
  play.querySelector('span').textContent=play.dataset.pause;
  timer=setInterval(()=>show(selected+1),4000);
}
show(0);
steps.forEach((s,i)=>s.addEventListener('click',()=>{show(i);stop()}));
play.addEventListener('click',()=>timer?stop():start());
$('[data-watch]').addEventListener('click',()=>{show(0);start()});
document.addEventListener('visibilitychange',()=>{if(document.hidden)stop()});
function expand(e){
  if(!zoom.showModal)return;
  e.preventDefault();stop();
  const picture=shots[selected].querySelector('img');
  $('dialog img').src=picture.src;$('dialog img').alt=picture.alt;
  zoom.showModal();
}
shots.forEach(s=>s.addEventListener('click',expand));
$('[data-zoom]').addEventListener('click',expand);
$('dialog button').addEventListener('click',()=>zoom.close());
zoom.addEventListener('click',e=>{if(e.target===zoom)zoom.close()});
const copy=$('[data-copy]'),label=copy.querySelector('span'),initial=label.textContent;
let reset;
copy.addEventListener('click',async()=>{
  try{
    await navigator.clipboard.writeText($('.codebox pre code').textContent+'\n');
    label.textContent=copy.dataset.done;
  }catch{
    const range=document.createRange();range.selectNodeContents($('.codebox pre code'));
    window.getSelection().removeAllRanges();window.getSelection().addRange(range);
    label.textContent=copy.dataset.manual;
  }
  clearTimeout(reset);reset=setTimeout(()=>{label.textContent=initial},2500);
});
const other=$('[data-language]'), base=other.href;
function language(){other.href=base+(['#demo','#platforms','#start','#feedback'].includes(location.hash)?location.hash:'')}
window.addEventListener('hashchange',language);language();

// Draft stays in memory until the visitor explicitly follows the GitHub link.
const report = $('#report');
const draft = $('#draft');
const issue = $('#draft a');
function invalidateDraft() {
  draft.hidden = true;
  issue.removeAttribute('href');
  $('#draft pre').textContent = '';
}
report.addEventListener('input', invalidateDraft);
report.addEventListener('change', invalidateDraft);
report.addEventListener('reset', invalidateDraft);
report.addEventListener('submit', event => {
  event.preventDefault();
  invalidateDraft();
  if (!report.reportValidity()) return;
  const values = new FormData(report);
  const title = '[RC15-7] ' + values.get('os') + ' ' + values.get('version') +
    ' · ' + (spanish ? 'Prueba de compatibilidad' : 'Compatibility test');
  const lines = [...report.querySelectorAll('fieldset')].map(group => {
    const heading = group.querySelector('legend').textContent;
    const items = [...group.querySelectorAll('label')].map(label => {
      const field = label.querySelector('select,input');
      if (!field.value) return '';
      return '- ' + label.querySelector('span').textContent + ': ' + field.value;
    }).filter(Boolean);
    return '### ' + heading + '\n' + items.join('\n');
  });
  const body = 'SynapSyS-MemorY RC15-7 · 5058118\n\n' + lines.join('\n\n');
  const url = new URL('https://github.com/Frosst43/SynapSyS-MemorY/issues/new');
  url.searchParams.set('title', title);
  url.searchParams.set('body', body);
  $('#draft pre').textContent = title + '\n\n' + body;
  issue.href = url.href;
  draft.hidden = false;
  $('#draft h3').focus();
});
report.hidden = false;
for (const link of $$('.download')) {
  link.addEventListener('click', () => {
    const steps = document.getElementById('setup-' + link.dataset.os);
    if (steps) steps.open = true;
  });
}
