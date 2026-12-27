(() => {
'use strict';
const $=id=>document.getElementById(id);
let token=localStorage.getItem('twiggyToken')||'', profile=null, cart=null,busy=false,traceVisible=true,checkout='',speech=false,trackAbort=null,guest=true;
const diets={veg:'Vegetarian',jain:'Jain',eggetarian:'Eggetarian',nonveg:'Non-vegetarian'};
const cities=['Bengaluru','Mumbai','Delhi','Hyderabad','Chennai','Pune'];
const allergies=['peanut','dairy','egg','gluten','soy','shellfish','tree_nut'];
const fmt=v=>'₹'+Number(v||0).toLocaleString('en-IN');
const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const pretty=t=>String(t).replace(/_/g,' ');
function toast(msg){$('toast').textContent=msg;$('toast').classList.remove('hidden');clearTimeout(window.toastTimer);window.toastTimer=setTimeout(()=>$('toast').classList.add('hidden'),3300)}
async function api(path,method='GET',body=null,auth=true){
 const opt={method,headers:{'Content-Type':'application/json'}};if(auth&&token)opt.headers.Authorization='Bearer '+token;if(body!==null)opt.body=JSON.stringify(body);
 let r=await fetch(path,opt),obj=await r.json().catch(()=>({detail:'Unexpected response'}));if(!r.ok)throw new Error(typeof obj.detail==='string'?obj.detail:JSON.stringify(obj.detail));return obj;
}
async function demo(p={diet:'veg',allergens:[],city:'Bengaluru',budget:500}){
 let result=await api('/api/eval/token','POST',p,false);token=result.token;localStorage.setItem('twiggyToken',token);localStorage.setItem('twiggyGuest','1');guest=true;await refresh();
}
async function refresh(){
 profile=await api('/api/profile');cart=await api('/api/cart');guest=localStorage.getItem('twiggyGuest')!=='0';renderProfile();renderCart();
}
function renderProfile(){
 $('cityLabel').textContent=profile.city;$('dietLabel').textContent=diets[profile.diet]||profile.diet;$('allergyLabel').textContent=profile.allergens.length?profile.allergens.map(pretty).join(', '):'None selected';$('budgetLabel').textContent=fmt(profile.budget);$('accountLabel').textContent=guest?'Guest':'Account';
}
function renderCart(){
 if(!cart)return;
 $('cartCount').textContent=cart.item_count;$('cartSubtotal').textContent=fmt(cart.total);$('cartEta').textContent=cart.eta_minutes?cart.eta_minutes+' min':'—';$('cartTotal').textContent=fmt(cart.total);$('clearCart').disabled=!cart.items.length||busy;$('reviewBtn').disabled=!cart.items.length||busy;$('budgetNotice').textContent=cart.over_budget?'Above your '+fmt(cart.budget)+' default budget. Extra approval required.':cart.requires_high_value_confirmation?'High-value order: extra confirmation required.':'';
 $('reviewBtn').innerHTML=checkout==='review'?'Confirm order <span>→</span>':checkout==='extra'?'Confirm high-value order <span>→</span>':'Review order <span>→</span>';
 const root=$('cartContent');root.replaceChildren();
 if(!cart.items.length){root.innerHTML='<div class="empty-cart"><div class="bag-icon">♧</div><h3>Your cart is empty</h3><p>Find your next meal with Genie. Your items will appear here.</p></div>';return}
 cart.items.forEach(item=>{
  const el=document.createElement('div');el.className='cart-item';
  el.innerHTML='<div class="top"><div class="dish-symbol">♨</div><div><div class="title">'+esc(item.name)+'</div><div class="restaurant">'+esc(item.restaurant_name)+' · '+esc(item.eta_minutes)+' min</div></div></div><div class="bottom"><span class="diet-dot '+(item.veg_type==='veg'?'':'nonveg')+'" title="'+esc(item.veg_type)+'"></span><div class="counter"><button aria-label="Decrease quantity" '+(busy?'disabled':'')+'>−</button><strong>'+item.quantity+'</strong><button aria-label="Increase quantity" '+(busy?'disabled':'')+'>+</button></div><span class="price">'+fmt(item.subtotal)+'</span></div>';
  const [minus,plus]=el.querySelectorAll('button');
  minus.onclick=()=>changeQuantity(item,item.quantity-1);plus.onclick=()=>changeQuantity(item,item.quantity+1);root.appendChild(el);
 });
}
function showUser(text){$('welcome')?.classList.add('hidden');const row=document.createElement('div');row.className='bubble-row user';const bubble=document.createElement('div');bubble.className='bubble';bubble.textContent=text;row.appendChild(bubble);$('messages').appendChild(row);scroll()}
function showBot(){
 $('welcome')?.classList.add('hidden');let row=document.createElement('div');row.className='bubble-row';row.innerHTML='<div class="bot-avatar">✳</div><div class="message-col"><div class="message-author">Genie</div><div class="bubble" aria-live="polite">Thinking…</div><details class="trace"><summary>Tool calls</summary><div class="trace-list"></div></details><div class="quick-actions"></div></div>';
 $('messages').appendChild(row);scroll();return {row,bubble:row.querySelector('.bubble'),trace:row.querySelector('.trace-list'),summary:row.querySelector('summary'),actions:row.querySelector('.quick-actions')};
}
function scroll(){const m=$('messages');m.scrollTop=m.scrollHeight}
function appendTrace(el,data){
 const line=document.createElement('div');line.className='trace-line';line.innerHTML='<span class="'+(data.ok?'passed':'failed')+'">'+(data.ok?'✓':'!')+'</span><code>'+esc(data.tool)+'</code><span class="ms">'+esc(data.ms)+' ms</span>';line.title=data.summary||'';el.trace.appendChild(line);const args=Object.entries(data.arguments||{});if(args.length){const detail=document.createElement('div');detail.className='trace-args';detail.textContent=args.map(([k,v])=>k+': '+JSON.stringify(v)).join(' · ');el.trace.appendChild(detail)}el.summary.textContent=el.trace.querySelectorAll('.trace-line').length+' MCP tool call'+(el.trace.querySelectorAll('.trace-line').length===1?'':'s');
}
function richText(el,text){
 el.replaceChildren();const parts=String(text).split(/(\*\*[^*]+\*\*)/g);parts.forEach(p=>{if(p.startsWith('**')&&p.endsWith('**')){const s=document.createElement('strong');s.textContent=p.slice(2,-2);el.appendChild(s)}else el.append(document.createTextNode(p))});
}
async function readSSE(response,handler){
 if(!response.ok)throw new Error('Request failed ('+response.status+')');
 const reader=response.body.getReader(),decoder=new TextDecoder();let buf='';
 while(true){const {done,value}=await reader.read();if(done)break;buf+=decoder.decode(value,{stream:true});let parts=buf.split('\n\n');buf=parts.pop();for(const part of parts){for(const line of part.split('\n'))if(line.startsWith('data: '))handler(JSON.parse(line.slice(6)))}}
}
async function send(text,label){
 text=(text||$('messageInput').value).trim();if(!text||busy||!token)return;
 document.querySelectorAll('.quick-actions button').forEach(button=>button.disabled=true);
 busy=true;$('messageInput').value='';$('messageInput').style.height='auto';$('sendBtn').disabled=true;renderCart();showUser(label||text);const el=showBot();let message='',gotDone=false;checkout='';
 try{
 const res=await fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json',Authorization:'Bearer '+token},body:JSON.stringify({message:text})});
 await readSSE(res,event=>{
  if(event.type==='trace'){appendTrace(el,event.data);el.trace.parentElement.classList.remove('hidden')}
  else if(event.type==='delta'){message+=event.text;richText(el.bubble,message);scroll()}
  else if(event.type==='error'){richText(el.bubble,event.message);gotDone=true}
  else if(event.type==='done'){gotDone=true;message=event.response;richText(el.bubble,message);cart=event.cart;checkout=event.outcome==='preview'?'review':event.outcome==='extra_confirmation'?'extra':'';renderCart();
   if(checkout){let yes=document.createElement('button'),no=document.createElement('button');yes.textContent=checkout==='extra'?'Yes, confirm amount':'Yes, continue';no.textContent='Not now';yes.onclick=()=>send('yes');no.onclick=()=>send('no');el.actions.append(yes,no)}
   if(event.order)watchOrder(event.order);
   if(speech&&'speechSynthesis'in window){window.speechSynthesis.cancel();window.speechSynthesis.speak(new SpeechSynthesisUtterance(message.replace(/\*\*/g,'')))}
   scroll();
  }
 });
 if(!gotDone)throw new Error('Connection ended before the response finished');
 }catch(error){richText(el.bubble,'Sorry, I could not reach the service. '+error.message);toast('Please try again.')}
 finally{busy=false;$('sendBtn').disabled=false;renderCart();$('messageInput').focus()}
}
async function changeQuantity(item,qty){
 if(busy)return;
 if(qty>50){toast('Maximum quantity is 50.');return}
 await send('Set quantity of '+item.dish_id+' to '+qty,'Set '+item.name+' quantity to '+qty);
}
function modal(title,content,eyebrow='TWIGGY GENIE'){
 $('modalEyebrow').textContent=eyebrow;$('modalTitle').textContent=title;$('modalBody').innerHTML=content;$('modalBackdrop').classList.remove('hidden');
}
function closeModal(){$('modalBackdrop').classList.add('hidden')}
function profileForm(){
 const p=profile||{city:'Bengaluru',diet:'veg',allergens:[],budget:500,address:''};
 modal('Food profile','<p class="description">These preferences are enforced by the commerce API. Diet and allergen conflicts cannot be overridden by chat.</p><form id="profileForm"><div class="field-row"><div><label>City</label><select id="city">'+cities.map(c=>'<option '+(p.city===c?'selected':'')+'>'+c+'</option>').join('')+'</select></div><div><label>Diet</label><select id="diet">'+Object.entries(diets).map(([k,v])=>'<option value="'+k+'" '+(p.diet===k?'selected':'')+'>'+v+'</option>').join('')+'</select></div></div><label>Delivery address</label><input id="address" value="'+esc(p.address)+'" placeholder="Street, neighborhood or landmark"><label>Default budget (₹)</label><input id="budget" type="number" min="1" max="100000" value="'+p.budget+'" required><label>Allergens to avoid</label><div class="chips">'+allergies.map(a=>'<label class="chip"><input type="checkbox" value="'+a+'" '+(p.allergens.includes(a)?'checked':'')+'> '+pretty(a)+'</label>').join('')+'</div><div class="field-row"><div><label>Latitude (optional)</label><input id="lat" type="number" step="any" value="'+(p.lat??'')+'"></div><div><label>Longitude (optional)</label><input id="lng" type="number" step="any" value="'+(p.lng??'')+'"></div></div><p class="description" style="margin-top:10px">ETA uses a city-centre location when coordinates are not provided.</p><div class="error" id="profileError"></div><button class="primary" type="submit">Save preferences</button></form>');
 $('city').onchange=()=>{$('lat').value='';$('lng').value='';$('address').value=''};
 $('profileForm').onsubmit=async ev=>{ev.preventDefault();let data={city:$('city').value,diet:$('diet').value,budget:Number($('budget').value),address:$('address').value,allergens:[...$('profileForm').querySelectorAll('input[type=checkbox]:checked')].map(x=>x.value),lat:$('lat').value?Number($('lat').value):null,lng:$('lng').value?Number($('lng').value):null};try{await api('/api/profile','PUT',data);checkout='';await refresh();closeModal();toast('Profile saved. Any previous checkout preview is invalid.')}catch(e){$('profileError').textContent=e.message}};
}
function accountForm(mode='login'){
 if(!guest){modal('Your account','<p class="description">Signed in. Your cart and orders are private to this account.</p><button class="primary" id="signOut">Sign out</button><button class="alt" id="manageProfile">Edit profile</button><button class="alt" id="accountGroup">Create group invitation</button>');$('manageProfile').onclick=profileForm;$('accountGroup').onclick=groupModal;$('signOut').onclick=async()=>{await api('/api/logout','POST').catch(()=>{});localStorage.removeItem('twiggyToken');await demo();resetChat();closeModal();toast('Signed out')};return}
 modal(mode==='login'?'Sign in to Twiggy':'Create an account','<p class="description">Keep your profile and past orders across sessions, or continue as a guest.</p><button class="alt" id="guestGroup">Create group invitation</button><form id="authForm"><label>Email</label><input id="authEmail" type="email" autocomplete="email" required placeholder="you@example.com"><label>Password</label><input id="authPassword" type="password" minlength="8" autocomplete="'+(mode==='login'?'current-password':'new-password')+'" required placeholder="At least 8 characters"><div id="authError" class="error"></div><button class="primary" type="submit">'+(mode==='login'?'Sign in':'Create account')+'</button></form><button class="alt" id="authSwitch">'+(mode==='login'?'New here? Create an account':'Already have an account? Sign in')+'</button>');
 $('guestGroup').onclick=groupModal;$('authSwitch').onclick=()=>accountForm(mode==='login'?'signup':'login');
 $('authForm').onsubmit=async e=>{e.preventDefault();let data={email:$('authEmail').value,password:$('authPassword').value};if(mode==='signup')data.profile=profile;try{let r=await api('/api/'+mode,'POST',data,false);token=r.token;localStorage.setItem('twiggyToken',token);localStorage.setItem('twiggyGuest','0');await refresh();closeModal();resetChat();toast('Signed in')}catch(err){$('authError').textContent=err.message}};
}
function resetChat(){api('/api/chat/reset','POST').catch(()=>{});document.querySelectorAll('.bubble-row').forEach(x=>x.remove());$('welcome').classList.remove('hidden');checkout='';renderCart()}
async function groupModal(){
 modal('Group order','<p class="description">Create a private link so friends can add compatible dishes to your cart. They cannot view your address, place orders, or exceed your budget. The link expires in two hours.</p><button id="createGroup" class="primary">Create invitation</button><button id="revokeGroup" class="alt">Revoke existing invitations</button><div id="groupLink"></div>');
 $('createGroup').onclick=async()=>{try{let r=await api('/api/groups','POST'),url=location.origin+'/group#'+r.code;let target=$('groupLink');target.innerHTML='<label>Share this link</label><input id="groupUrl" readonly value="'+esc(url)+'"><button class="primary" id="copyGroup">Copy link</button>';$('copyGroup').onclick=async()=>{try{await navigator.clipboard.writeText(url);toast('Invitation copied')}catch{$('groupUrl').select();toast('Copy the selected link')}}}catch(e){toast(e.message)}};
 $('revokeGroup').onclick=async()=>{try{await api('/api/groups','DELETE');$('groupLink').replaceChildren();toast('Invitations revoked')}catch(e){toast(e.message)}};
}
function mcpModal(){
 modal('Connect to MCP','<p class="description">Use this account with an MCP-compatible client. Your bearer token grants access to your cart and orders. Keep it private.</p><label>Streamable HTTP endpoint</label><pre>'+esc(location.origin+'/mcp')+'</pre><label>Authorization header</label><pre id="tokenPreview">Bearer ••••••••••••••••</pre><button class="primary" id="copyConfig">Copy client configuration</button><button class="alt" id="showToken">Show token</button>','ANY MCP ASSISTANT');
 $('copyConfig').onclick=async()=>{let config={mcpServers:{twiggy:{url:location.origin+'/mcp',headers:{Authorization:'Bearer '+token}}}};try{await navigator.clipboard.writeText(JSON.stringify(config,null,2));toast('MCP configuration copied')}catch{toast('Clipboard unavailable. Reveal and copy the token.')}};
 $('showToken').onclick=()=>{$('tokenPreview').textContent='Bearer '+token};
}
async function historyModal(){
 try{const rows=await api('/api/orders');modal('Order history',rows.length?rows.map(o=>'<div class="history-card"><strong>'+esc(o.order_id)+' · '+fmt(o.total)+'</strong><small>'+esc(pretty(o.status))+' · '+esc(o.items.map(i=>i.name).join(', '))+'</small><button class="alt historyTrack" data-id="'+esc(o.order_id)+'">Track order</button></div>').join(''):'<p class="description">Your completed and active orders will appear here.</p>');document.querySelectorAll('.historyTrack').forEach(b=>b.onclick=()=>{closeModal();send('track '+b.dataset.id)})}catch(e){toast(e.message)}
}
function displayOrder(order){
 const steps=['PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY','DELIVERED'];const el=$('tracking');el.classList.remove('hidden');el.innerHTML='<p class="eyebrow">LIVE TRACKING</p><h3>'+esc(pretty(order.status))+'</h3><p>'+esc(order.order_id)+' · '+fmt(order.total)+'</p><div class="track-steps">'+steps.map(s=>'<div class="track-step '+(order.timeline.includes(s)?'active':'')+'"><i></i>'+esc(pretty(s))+'</div>').join('')+'</div>';
 if(order.status==='CANCELLED')el.innerHTML='<h3>Cancelled</h3><p>'+esc(order.order_id)+'</p>';
}
async function watchOrder(order){
 if(trackAbort)trackAbort.abort();displayOrder(order);if(['CANCELLED','DELIVERED'].includes(order.status))return;trackAbort=new AbortController();
 try{let res=await fetch('/api/orders/'+encodeURIComponent(order.order_id)+'/events',{headers:{Authorization:'Bearer '+token},signal:trackAbort.signal});
 let prev=order.status;await readSSE(res,next=>{displayOrder(next);if(next.status!==prev){prev=next.status;const b=showBot();richText(b.bubble,'Order update: **'+pretty(next.status)+'**.');b.row.querySelector('.trace').classList.add('hidden')}})}catch(e){if(e.name!=='AbortError')toast('Live tracking disconnected')}
}
$('locationBtn').onclick=profileForm;$('editProfile').onclick=profileForm;$('accountBtn').onclick=()=>accountForm();$('mcpBtn').onclick=mcpModal;$('groupBtn').onclick=groupModal;$('historyBtn').onclick=historyModal;$('newChat').onclick=resetChat;$('closeModal').onclick=closeModal;$('modalBackdrop').addEventListener('click',e=>{if(e.target===$('modalBackdrop'))closeModal()});document.addEventListener('keydown',e=>{if(e.key==='Escape')closeModal()});
$('sendBtn').onclick=()=>send();$('messageInput').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();send()}};$('messageInput').oninput=()=>{$('messageInput').style.height='auto';$('messageInput').style.height=Math.min(120,$('messageInput').scrollHeight)+'px'};
const hour=Number(new Intl.DateTimeFormat('en-GB',{hour:'2-digit',hourCycle:'h23',timeZone:'Asia/Kolkata'}).format(new Date()));
const meal=hour<11?'breakfast':hour<16?'lunch':hour<19?'snack':'dinner';
const timeSuggestion=document.querySelectorAll('.suggestion')[1];timeSuggestion.dataset.prompt='Get me a light healthy '+meal+' under ₹250';timeSuggestion.querySelector('small').textContent=meal.charAt(0).toUpperCase()+meal.slice(1)+' under ₹250';
document.querySelectorAll('.suggestion').forEach(b=>b.onclick=()=>send(b.dataset.prompt));$('clearCart').onclick=()=>send('clear cart');$('reviewBtn').onclick=()=>send(checkout?'yes':'show cart');$('toggleTools').onclick=()=>{traceVisible=!traceVisible;$('messages').classList.toggle('tool-hidden',!traceVisible);toast(traceVisible?'MCP trace visible':'MCP trace hidden')};
$('speechBtn').onclick=()=>{speech=!speech;$('speechBtn').textContent=speech?'Sound on':'Sound off';if(!speech&&'speechSynthesis'in window)window.speechSynthesis.cancel()};
$('micBtn').onclick=()=>{const Recognition=window.SpeechRecognition||window.webkitSpeechRecognition;if(!Recognition){toast('Voice input is not supported in this browser. Try Chrome.');return}const rec=new Recognition();rec.lang='en-IN';rec.interimResults=false;rec.onstart=()=>$('micBtn').classList.add('active');rec.onend=()=>$('micBtn').classList.remove('active');rec.onresult=e=>{$('messageInput').value=e.results[0][0].transcript;$('messageInput').focus()};rec.onerror=()=>toast('Voice input could not start');rec.start()};
(async()=>{try{if(token)await refresh();else await demo();$('mcpStatus').innerHTML='<span></span>MCP online';}catch{try{await demo()}catch(error){toast('Service unavailable: '+error.message)}}})();
setInterval(async()=>{if(!token||busy||!cart)return;try{const fresh=await api('/api/cart');if(fresh.version!==cart.version){cart=fresh;checkout='';renderCart();toast('Cart updated. Review again before ordering.')}}catch{}},3500);
})();
