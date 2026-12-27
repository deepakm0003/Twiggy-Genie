'use strict';
const $=id=>document.getElementById(id),code=location.hash.slice(1);
const money=n=>'₹'+Number(n||0).toLocaleString('en-IN');
const esc=s=>String(s??'').replace(/[&<>"']/g,x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]));
let locked=false;
async function req(path,method='GET',body){
 const r=await fetch(path,{method,headers:{'Content-Type':'application/json','X-Group-Token':code},...(body?{body:JSON.stringify(body)}:{})});let data=await r.json();if(!r.ok)throw new Error(data.detail||'Unable to load group order');return data;
}
function toast(s){$('toast').textContent=s;$('toast').classList.remove('hidden');setTimeout(()=>$('toast').classList.add('hidden'),3000)}
function cart(c){$('groupTotal').textContent=money(c.total);$('groupBudget').textContent='Host budget: '+money(c.budget);$('groupItems').innerHTML=c.items.length?c.items.map(i=>'<div class="group-item"><span>'+i.quantity+' × '+esc(i.name)+'</span><strong>'+money(i.subtotal)+'</strong></div>').join(''):'<p>The host’s cart is empty.</p>'}
async function load(){let r=await req('/api/group');$('groupDesc').textContent='Ordering in '+r.city+'. All choices respect the host’s diet, allergens and budget.';cart(r.cart)}
async function search(){if(locked)return;locked=true;try{
 let q=$('groupSearch').value.trim(),r=await req('/api/group/search'+(q?'?query='+encodeURIComponent(q):''));$('groupDishes').innerHTML='';
 for(let d of r.dishes.slice(0,30)){const card=document.createElement('div');card.className='group-card';card.innerHTML='<h3>'+esc(d.name)+'</h3><div class="meta">'+esc(d.restaurant_name)+' · '+d.eta_minutes+' min · ★ '+d.rating+'</div><div class="foot"><strong>'+money(d.price)+'</strong><button>Add +</button></div>';card.querySelector('button').onclick=async()=>{try{let r=await req('/api/group/add','POST',{dish_id:d.id,quantity:1});if(!r.ok)throw new Error(r.error);cart(r.cart);toast('Added to shared cart');search()}catch(e){toast(e.message)}};$('groupDishes').appendChild(card)}
 if(!r.dishes.length)$('groupDishes').textContent='No compatible dishes within the remaining group budget.';
}catch(e){toast(e.message);$('groupDesc').textContent=e.message}finally{locked=false}}
$('searchGroup').onclick=search;$('groupSearch').onkeydown=e=>{if(e.key==='Enter')search()};
(async()=>{try{await load();await search();setInterval(()=>load().catch(()=>{}),4000)}catch(e){$('groupDesc').textContent=e.message;$('searchGroup').disabled=true}})();
