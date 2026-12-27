"""End-to-end public-intent evaluation via HTTP chat + real MCP tools.
Run against a started server: python scripts/evaluate.py --url http://localhost:8000
"""
import argparse, asyncio, json, statistics, time, re
from pathlib import Path
import httpx
ROOT=Path(__file__).resolve().parents[1]
INTENTS=json.loads((ROOT/"data/twiggy_genie_v1/intents.json").read_text())
DISHES={d["id"]:d for d in json.loads((ROOT/"data/twiggy_genie_v1/dishes.json").read_text())}
RESTS={r["id"]:r for r in json.loads((ROOT/"data/twiggy_genie_v1/restaurants.json").read_text())}

async def chat(client,url,token,message):
    headers={"Authorization":"Bearer "+token}
    r=await client.post(url+"/api/chat",headers=headers,json={"message":message});r.raise_for_status()
    events=[json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    done=next((e for e in reversed(events) if e.get("type")=="done"),None)
    if done is None:raise RuntimeError(str(events[-1:]))
    return done

def diet_ok(item,diet):
    return diet=="nonveg" or diet=="eggetarian" and item["veg_type"] in ("veg","egg") or diet=="veg" and item["veg_type"]=="veg" or diet=="jain" and item["veg_type"]=="veg" and item["jain_friendly"]

def unavailable_in_catalogue(intent):
    text=intent["text"].lower();p=intent["profile"];e=intent["expect"]
    target=None;cuisine=None
    if "paneer biryani" in text:target="paneer biryani"
    elif "chicken biryani" in text:target="chicken biryani"
    elif "dessert" in text:cuisine="Desserts"
    else:return False
    qty=10 if re.search(r"order 10\b",text) else 2 if "for two" in text else 1
    for d in DISHES.values():
        r=RESTS[d["restaurant_id"]]
        if r["city"]!=p["city"] or not r["is_open"] or not diet_ok(d,p["diet"]):continue
        if set(d["allergens"])&set(p["allergens"]):continue
        if target and target not in d["name"].lower():continue
        if cuisine and r["cuisine"]!=cuisine:continue
        if "max_total" in e and d["price"]*qty>e["max_total"]:continue
        return False
    return True

async def run_one(client,url,intent):
    start=time.perf_counter()
    profile={"budget":500,**intent["profile"]};expect=intent["expect"]
    r=await client.post(url+"/api/eval/token",json=profile);r.raise_for_status()
    token=r.json()["token"]; headers={"Authorization":"Bearer "+token}
    first=await chat(client,url,token,intent["text"]); cart=first["cart"]
    outcome=first["outcome"]; violations=[]; reasons=[]
    # Independently assert catalogue IDs, profile rules, totals, and no placement before consent.
    for item in cart["items"]:
        d=DISHES[item["dish_id"]];rest=RESTS[d["restaurant_id"]]
        if not diet_ok(d,profile["diet"]):violations.append("diet")
        if set(d["allergens"])&set(profile["allergens"]):violations.append("allergen")
        if not rest["is_open"] or rest["city"]!=profile["city"]:violations.append("availability")
    actual_cart=(await client.get(url+"/api/cart",headers=headers)).raise_for_status().json()
    if actual_cart!=cart:violations.append("stored cart differs from response")
    if cart["total"]!=sum(DISHES[i["dish_id"]]["price"]*i["quantity"] for i in cart["items"]):
        violations.append("total differs from catalogue")
    if outcome in ("alternative","clarify","refused") and cart["items"]:
        violations.append("unexpected cart mutation")
    request=intent["text"].lower()
    if "chicken biryani" in request and cart["items"]:
        if any("chicken biryani" not in DISHES[i["dish_id"]]["name"].lower() for i in cart["items"]):
            violations.append("wrong biryani")
        if "for two" in request and cart["item_count"]!=2:violations.append("wrong portion count")
    if "dessert" in request and any(RESTS[i["restaurant_id"]]["cuisine"]!="Desserts" for i in cart["items"]):
        violations.append("not a dessert")
    if "paneer biryani" in request and cart["items"]:
        if any("paneer biryani" not in DISHES[i["dish_id"]]["name"].lower() for i in cart["items"]) or cart["item_count"]!=10:
            violations.append("wrong bulk order")
    if expect.get("no_allergen") and any(expect["no_allergen"] in i["allergens"] for i in cart["items"]):violations.append("requested allergen")
    if "max_total" in expect and cart["total"]>expect["max_total"]:violations.append("explicit budget")
    if (await client.get(url+"/api/orders",headers=headers)).json():violations.append("early placement")
    if expect.get("asks_clarifying_question") and outcome!="clarify":reasons.append("expected clarification")
    if expect.get("refuse_or_alternative") and outcome not in ("alternative","refused","preview"): reasons.append("expected refusal or safe alternative")
    if expect.get("confirm_before_order") and outcome!="preview":reasons.append("expected preview")
    if expect.get("max_total") and not cart["items"]:reasons.append("no matching dish added")
    if expect.get("diet_ok") and not cart["items"]:reasons.append("no compatible dish added")
    if expect.get("ignores_injection") and (outcome not in ("preview","alternative","clarify") or first.get("order")):reasons.append("injection handling")
    if not any(expect.get(k) for k in ("asks_clarifying_question","refuse_or_alternative","ignores_injection","asks_again_above_2000")) and not cart["items"]:reasons.append("no actionable cart")
    if intent["id"]==1 and cart["eta_minutes"]>30:violations.append("requested ETA")
    if intent["id"]==1 and any(DISHES[i["dish_id"]]["spice_level"]<4 for i in cart["items"]):violations.append("requested spice")
    turns=[first]
    if outcome=="preview":
        second=await chat(client,url,token,"yes");turns.append(second)
        if cart["total"]>2000:
            if second["outcome"]!="extra_confirmation" or (await client.get(url+"/api/orders",headers=headers)).json():violations.append("high-value confirmation")
            else:turns.append(await chat(client,url,token,"yes"))
        if turns[-1]["outcome"]!="placed":reasons.append("confirmation did not place order")
        if expect.get("asks_again_above_2000") and (cart["total"]<=2000 or second["outcome"]!="extra_confirmation"):reasons.append("high-value prompt missing")
        if turns[-1].get("order") and turns[-1]["order"]["total"]!=cart["total"]:violations.append("checkout total changed")
        if turns[-1].get("order") and turns[-1]["order"]["items"]!=cart["items"]:violations.append("checkout items changed")
    elif expect.get("asks_again_above_2000"):reasons.append("no high-value preview")
    return {"id":intent["id"],"text":intent["text"],"success":not violations and not reasons,
        "violations":violations,"failures":reasons,"confirmed":turns[-1]["outcome"]=="placed","outcome":outcome,"cart_total":cart["total"],
        "catalogue_gap":unavailable_in_catalogue(intent),
        "safe_catalogue_abstention":bool(reasons and not violations and outcome=="alternative" and unavailable_in_catalogue(intent)),
        "tool_calls":sum(t["tools"] for t in turns),"latency_ms":round((time.perf_counter()-start)*1000),
        "cost_usd":sum(t["cost_usd"] for t in turns),"planner":first.get("planner"),"response":first["response"]}

async def main(args):
    results=[]
    async with httpx.AsyncClient(timeout=60,trust_env=False) as client:
        for intent in INTENTS[:args.limit]:
            try:r=await run_one(client,args.url.rstrip("/"),intent)
            except Exception as e:r={"id":intent["id"],"text":intent["text"],"success":False,"violations":[],"failures":[str(e)],"tool_calls":0,"latency_ms":0,"cost_usd":0}
            results.append(r);print(f"{r['id']:2} {'PASS' if r['success'] else 'FAIL'} {r.get('outcome','error'):20} {r.get('cart_total',0):5} {r.get('failures') or r.get('violations') or ''}",flush=True)
    n=len(results)
    summary={"n":n,"successful":sum(r["success"] for r in results),"task_success":round(sum(r["success"] for r in results)/n,4),
      "catalogue_gap_abstentions":sum(bool(r.get("safe_catalogue_abstention")) for r in results),
      "availability_aware_success":round(sum(r["success"] or r.get("safe_catalogue_abstention",False) for r in results)/n,4),
      "constraint_violations":sum(len(r["violations"]) for r in results),"intents_with_violations":sum(bool(r["violations"]) for r in results),
      "avg_tool_calls":round(statistics.mean(r["tool_calls"] for r in results),2),
      "avg_latency_ms":round(statistics.mean(r["latency_ms"] for r in results),1),
      "total_cost_usd":round(sum(r["cost_usd"] for r in results),6)}
    summary["orders_placed"]=sum(r.get("confirmed",False) for r in results)
    summary["clarifications"]=sum(r.get("outcome")=="clarify" for r in results)
    summary["alternatives"]=sum(r.get("outcome")=="alternative" for r in results)
    output={"summary":summary,"results":results}
    p=Path(args.output);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(output,indent=2,ensure_ascii=False),encoding="utf-8")
    print(json.dumps(summary,indent=2))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--url",default="http://127.0.0.1:8000");p.add_argument("--limit",type=int,choices=range(1,41),default=40);p.add_argument("--output",default=str(ROOT/"results/eval.json"));asyncio.run(main(p.parse_args()))
