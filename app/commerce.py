"""All commerce policy lives here, shared by REST and the MCP server."""
import json, math, secrets, time, hashlib
from .config import DATA, STAGE_SECONDS
from . import db
from .models import *

RESTAURANTS = {r["id"]:r for r in json.loads((DATA/"restaurants.json").read_text())}
DISHES = {d["id"]:d for d in json.loads((DATA/"dishes.json").read_text())}
MENUS = {rid:[] for rid in RESTAURANTS}
for d in DISHES.values(): MENUS[d["restaurant_id"]].append(d)

def distance(r,p):
    lat, lng = p.lat,p.lng
    if lat is None or lng is None: lat,lng=CITIES[p.city]
    a=math.sin(math.radians(r["lat"]-lat)/2)**2+math.cos(math.radians(lat))*math.cos(math.radians(r["lat"]))*math.sin(math.radians(r["lng"]-lng)/2)**2
    return 6371*2*math.asin(min(1,math.sqrt(a)))

def eta(d,p):
    # Travel: 22 km/h average city speed, plus 3 min pickup/handoff.
    r=RESTAURANTS[d["restaurant_id"]]
    return d["prep_minutes"] + 3 + math.ceil(distance(r,p)/22*60)

def effective_allergens(d):
    allergens=set(d["allergens"])
    n=d["name"].lower()
    # Conservative backstop for obviously named ingredients, even if a catalogue tag is missing.
    for words,a in [(("peanut","groundnut"),"peanut"),(("prawn","crab","shrimp"),"shellfish"),
                    (("egg",),"egg"),(("paneer","rasmalai","butter","custard"),"dairy")]:
        if any(w in n for w in words): allergens.add(a)
    if d["veg_type"]=="egg": allergens.add("egg")
    return sorted(allergens)

def diet_ok(d,diet):
    return diet=="nonveg" or (diet=="eggetarian" and d["veg_type"] in ("veg","egg")) or (diet=="veg" and d["veg_type"]=="veg") or (diet=="jain" and d["veg_type"]=="veg" and d["jain_friendly"])

def reasons(d,p):
    r=RESTAURANTS[d["restaurant_id"]]
    result=[]
    if r["city"] != p.city: result.append("Restaurant is outside your city.")
    if not r["is_open"]: result.append("Restaurant is closed.")
    if not diet_ok(d,p.diet): result.append("Dish conflicts with your "+p.diet+" diet.")
    overlap=sorted(set(effective_allergens(d)) & set(p.allergens))
    if overlap: result.append("Allergen conflict: "+", ".join(overlap)+".")
    return result

def dish_view(d,p):
    why=reasons(d,p)
    return Dish(**{**d,"allergens":effective_allergens(d)},eta_minutes=eta(d,p),restaurant_name=RESTAURANTS[d["restaurant_id"]]["name"],safe=not why,safety_reasons=why)

def rest_view(r,p,matching=None):
    matching=matching or []
    return Restaurant(**{k:v for k,v in r.items() if k not in ("lat","lng","description")},
      distance_km=round(distance(r,p),2),eta_minutes=min((d.eta_minutes for d in matching),default=None),matching_dishes=matching)

def search(uid,query=None,cuisine=None,veg=None,diet=None,min_price=None,max_price=None,min_rating=None,
           max_eta_minutes=None, min_spice=None,max_spice=None,restaurant_id=None,
           restaurant_name=None,exclude_allergens=None,city=None,open_only=True,limit=20,quantity=1,
           max_total=None,sort_by="rating",dish_only=False):
    p=db.read_profile(uid)
    if city and city.casefold()!=p.city.casefold():
        return SearchResult(restaurants=[],dishes=[],total=0,message="Only restaurants in your profile city are available.")
    extra=set(normalize_allergen(a) for a in (exclude_allergens or []))
    matches=[]
    for r in RESTAURANTS.values():
        if r["city"] != p.city or (open_only and not r["is_open"]): continue
        if restaurant_id and r["id"]!=restaurant_id:continue
        if restaurant_name and restaurant_name.lower() not in r["name"].lower():continue
        if cuisine and cuisine.lower() not in r["cuisine"].lower():continue
        if min_rating is not None and r["rating"]<min_rating:continue
        local=[]
        for d in MENUS[r["id"]]:
            if reasons(d,p): continue
            haystack = d["name"] if dish_only else d["name"]+" "+r["name"]+" "+r["cuisine"]
            if query and query.lower() not in haystack.lower():continue
            if veg is True and d["veg_type"]!="veg":continue
            if veg is False and d["veg_type"]=="veg":continue
            if diet and not diet_ok(d,diet):continue
            if extra & set(effective_allergens(d)):continue
            if min_price is not None and d["price"]<min_price:continue
            if max_price is not None and d["price"]>max_price:continue
            if max_total is not None and d["price"]*quantity>max_total:continue
            if max_eta_minutes is not None and eta(d,p)>max_eta_minutes:continue
            if min_spice is not None and d["spice_level"]<min_spice:continue
            if max_spice is not None and d["spice_level"]>max_spice:continue
            local.append(dish_view(d,p))
        if local:
            local.sort(key=lambda d: (-d.rating,d.eta_minutes,d.price,d.id))
            matches.append((r,local))
    flat=[d for _,ds in matches for d in ds]
    keys={"rating":lambda d:(-d.rating,d.eta_minutes,d.price,d.id),"price":lambda d:(d.price,-d.rating,d.eta_minutes),
          "eta":lambda d:(d.eta_minutes,-d.rating,d.price)}
    key=keys.get(sort_by,keys["rating"])
    flat.sort(key=key)
    matches.sort(key=lambda pair:min(key(d) for d in pair[1]))
    return SearchResult(restaurants=[rest_view(r,p,sorted(ds,key=key)[:8]) for r,ds in matches[:limit]],
       dishes=flat[:min(limit*3,100)],total=len(flat),message="Only profile-compatible dishes are shown.")

def menu(uid,restaurant_id):
    p=db.read_profile(uid)
    r=RESTAURANTS.get(restaurant_id)
    if not r or r["city"]!=p.city: return MenuResult(error="Restaurant not available in your city.")
    dishes=[dish_view(d,p) for d in MENUS[restaurant_id]]
    return MenuResult(restaurant=rest_view(r,p,[d for d in dishes if d.safe]),dishes=dishes)

def cart_from(conn,uid):
    p,version=db.profile_for(conn,uid)
    items=[]
    for row in conn.execute("SELECT dish_id,quantity FROM cart_items WHERE user_id=? ORDER BY dish_id",(uid,)):
        d=DISHES[row["dish_id"]];r=RESTAURANTS[d["restaurant_id"]]
        items.append(CartItem(dish_id=d["id"],name=d["name"],restaurant_id=r["id"],restaurant_name=r["name"],
            price=d["price"],quantity=row["quantity"],subtotal=d["price"]*row["quantity"],
            eta_minutes=eta(d,p),allergens=effective_allergens(d),veg_type=d["veg_type"],jain_friendly=d["jain_friendly"]))
    total=sum(i.subtotal for i in items)
    return Cart(items=items,total=total,item_count=sum(i.quantity for i in items),eta_minutes=max((i.eta_minutes for i in items),default=0),
        version=version,budget=p.budget,over_budget=total>p.budget,requires_high_value_confirmation=total>2000)

def cart(uid):
    with db.connect() as conn:return cart_from(conn,uid)

def invalidate(conn,uid):
    conn.execute("UPDATE users SET cart_version=cart_version+1 WHERE id=?",(uid,))
    conn.execute("DELETE FROM confirmations WHERE user_id=?",(uid,))

def add(uid, dish_id, quantity=1, action="add", allow_over_budget=False,
        additional=None, expected_version=None, max_total=None):
    """Validate the entire proposed basket before writing any lines."""
    with db.transaction() as conn:
        p, version = db.profile_for(conn, uid)
        current = cart_from(conn, uid)
        def fail(msg):
            return CartResult(ok=False, cart=current, error=msg)

        if expected_version is not None and expected_version != version:
            return fail("Your cart changed. Review it and try again.")
        original = {i.dish_id: i.quantity for i in current.items}
        proposed = original.copy()
        changes = [(dish_id, quantity, action)]
        changes.extend((x.dish_id, x.quantity, x.action) for x in additional or [])
        for key, n, op in changes:
            if key not in DISHES:
                return fail("Unknown dish ID.")
            if type(n) is not int or not 0 <= n <= 50:
                return fail("Quantity must be between 0 and 50.")
            if op not in ("set", "add", "remove"):
                return fail("Unsupported cart action.")
            if op == "add" and not n:
                return fail("Add quantity must be positive.")
            q = 0 if op == "remove" else n if op == "set" else proposed.get(key, 0) + n
            if q > 50:
                return fail("Maximum quantity is 50.")
            if q:
                errors = reasons(DISHES[key], p)
                if errors:
                    return fail(" ".join(errors))
                proposed[key] = q
            else:
                proposed.pop(key, None)
        total = sum(DISHES[k]["price"] * q for k,q in proposed.items())
        if max_total is not None and total > max_total:
            return fail(f"That would total ₹{total}, above your ₹{max_total} limit.")
        if total > p.budget and not allow_over_budget and any(
                n > original.get(k, 0) for k,n in proposed.items()):
            return fail(f"That would total ₹{total}, above your ₹{p.budget} budget. Explicit approval is required to exceed it.")
        for key in original.keys() - proposed.keys():
            conn.execute("DELETE FROM cart_items WHERE user_id=? AND dish_id=?", (uid,key))
        conn.executemany("INSERT INTO cart_items VALUES(?,?,?) ON CONFLICT(user_id,dish_id) DO UPDATE SET quantity=excluded.quantity",
                         [(uid,k,n) for k,n in proposed.items() if original.get(k) != n])
        invalidate(conn,uid)
        return CartResult(ok=True,cart=cart_from(conn,uid),message="Cart updated.")

def check_cart(c,p):
    if not c.items:return "Your cart is empty."
    for i in c.items:
        errors=reasons(DISHES[i.dish_id],p)
        if errors: return i.name+": "+" ".join(errors)
    return None

def snapshot_digest(c,p):
    return hashlib.sha256(json.dumps({"version":c.version,"items":[(i.dish_id,i.quantity,i.price) for i in c.items],"profile":p.model_dump()},sort_keys=True).encode()).hexdigest()

def preview(uid):
    with db.transaction() as conn:
        c=cart_from(conn,uid);p,_=db.profile_for(conn,uid)
        error=check_cart(c,p)
        if error:return PreviewResult(ok=False,cart=c,error=error)
        raw=secrets.token_urlsafe(24)
        conn.execute("DELETE FROM confirmations WHERE user_id=?",(uid,))
        conn.execute("INSERT INTO confirmations(id_hash,user_id,digest,expires_at) VALUES(?,?,?,?)",(db.digest(raw),uid,snapshot_digest(c,p),time.time()+300))
        return PreviewResult(ok=True,cart=c,confirmation_id=raw,expires_in_seconds=300,requires_high_value_confirmation=c.total>2000,
             requires_budget_confirmation=c.over_budget,message="Review the exact cart and ask the user to confirm. Confirmation expires in 5 minutes.")

STATUSES=["PLACED","ACCEPTED","PREPARING","OUT_FOR_DELIVERY","DELIVERED"]
def order_from(row):
    s=json.loads(row["snapshot"])
    clock=row["cancelled_at"] if row["cancelled"] and row["cancelled_at"] else time.time()
    stage=min(int(max(0,clock-row["created_at"])/STAGE_SECONDS),len(STATUSES)-1)
    status="CANCELLED" if row["cancelled"] else STATUSES[stage]
    s.update(order_id=row["id"],status=status,created_at=row["created_at"],
             timeline=(STATUSES[:stage+1]+["CANCELLED"] if row["cancelled"] else STATUSES[:stage+1]))
    return Order(**s)

def place(uid,confirmation_id,confirm_high_value=False,confirm_over_budget=False):
    with db.transaction() as conn:
        def fail(msg):return OrderResult(ok=False,error=msg)
        if not confirmation_id:return fail("A valid preview confirmation ID is required.")
        row=conn.execute("SELECT * FROM confirmations WHERE id_hash=? AND user_id=?",(db.digest(confirmation_id),uid)).fetchone()
        if not row or row["used"] or row["expires_at"]<=time.time():return fail("Invalid, expired, or already-used confirmation ID. Preview your cart again.")
        c=cart_from(conn,uid);p,_=db.profile_for(conn,uid)
        if row["digest"]!=snapshot_digest(c,p):return fail("Your cart or profile changed. Preview again.")
        error=check_cart(c,p)
        if error:return fail(error)
        if c.total>2000 and not confirm_high_value:return fail("Orders above ₹2,000 require a separate explicit confirmation.")
        if c.over_budget and not confirm_over_budget:return fail("This exceeds your default budget; explicitly confirm the higher amount.")
        oid="O"+secrets.token_hex(8).upper()
        s={"items":[i.model_dump() for i in c.items],"total":c.total,"eta_minutes":c.eta_minutes,"address":p.address,"city":p.city}
        conn.execute("INSERT INTO orders(id,user_id,snapshot,created_at) VALUES(?,?,?,?)",(oid,uid,json.dumps(s),time.time()))
        conn.execute("UPDATE confirmations SET used=1 WHERE id_hash=?",(db.digest(confirmation_id),))
        conn.execute("DELETE FROM cart_items WHERE user_id=?",(uid,));invalidate(conn,uid)
        row=conn.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone()
        return OrderResult(ok=True,order=order_from(row),message="Order placed successfully.")

def track(uid,order_id):
    with db.connect() as conn:
        row=conn.execute("SELECT * FROM orders WHERE user_id=? AND id=?",(uid,order_id)).fetchone()
        if not row:return OrderResult(ok=False,error="Order not found.")
        return OrderResult(ok=True,order=order_from(row))

def cancel(uid,order_id):
    with db.transaction() as conn:
        row=conn.execute("SELECT * FROM orders WHERE user_id=? AND id=?",(uid,order_id)).fetchone()
        if not row:return OrderResult(ok=False,error="Order not found.")
        o=order_from(row)
        if o.status=="CANCELLED":return OrderResult(ok=True,order=o,message="Order already cancelled.")
        if o.status not in ("PLACED","ACCEPTED","PREPARING"):return OrderResult(ok=False,error="The order is too far along to cancel.")
        conn.execute("UPDATE orders SET cancelled=1,cancelled_at=? WHERE id=?",(time.time(),order_id))
        o.status="CANCELLED";o.timeline.append("CANCELLED")
        return OrderResult(ok=True,order=o,message="Order cancelled.")

def history(uid):
    with db.connect() as conn:
        return [order_from(r) for r in conn.execute("SELECT * FROM orders WHERE user_id=? ORDER BY created_at DESC LIMIT 30",(uid,))]
