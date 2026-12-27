"""Deterministic synthetic regression checks against HTTP chat. Uses a fresh test user per case."""
import argparse
import asyncio
from collections import Counter
from itertools import product
import json
from pathlib import Path
import httpx
from evaluate import DISHES, RESTS, chat, diet_ok

CITIES = sorted({r["city"] for r in RESTS.values()})
DIETS = ["veg", "jain", "eggetarian", "nonveg"]
DISHES_TO_TRY = ["masala dosa", "lemon rice", "paneer butter masala", "veg dum biryani",
                 "egg fried rice", "prawn curry", "chicken biryani", "dal makhani",
                 "gulab jamun", "chole bhature", "vada pav", "quinoa salad",
                 "bhel puri", "chilli paneer", "peanut chikki", "idli sambar"]
BUDGETS = ["under ₹{}", "{} rupees max", "at most Rs. {}", "₹{} se kam",
           "budget of INR {}", "keep it below {}", "within {} rupees", "{} or less"]


def cases():
    for i, (city, diet) in enumerate(product(CITIES, DIETS)):
        for j, name in enumerate(DISHES_TO_TRY):
            n = 1 + (i+j) % 2
            budget = [150, 300, 500, 800][(i+3*j) % 4]
            phrase = BUDGETS[(i+j) % len(BUDGETS)].format(budget)
            avoid = ["peanut", "egg", "shellfish", "dairy", "soy", "gluten", "tree_nut", None][(j+3*i)%8]
            profile = dict(city=city, diet=diet, budget=1000, allergens=[avoid] if avoid else [])
            yield "single", profile, f"Order {n} {name}, {phrase}", [(name,n)], budget, []
        profile = dict(city=city, diet=diet, budget=1500, allergens=[])
        for j,(left,right) in enumerate([("masala dosa","lemon rice"),("idli sambar","masala dosa"),
                                         ("chole bhature","dal makhani"),("bhel puri","vada pav"),
                                         ("egg fried rice","chilli paneer")]):
            budget = [500,1100,900][(i+j)%3]
            n = 1 + (i+j)%2
            yield "multi", profile, f"Add {n} {left} and 1 {right} under ₹{budget}", [(left,n),(right,1)], budget, []
        for word in ("pizza","sushi","falafel"):
            yield "unknown", profile, f"Order {word} under ₹500", [], 500, []
        for phrase, tags in [("without dairy and peanuts",["dairy","peanut"]),
                             ("no soy or gluten",["soy","gluten"])]:
            yield "exclusions", profile, f"Order something {phrase} under 350", [("",1)], 350, tags


def tags(d):
    # Evaluate against raw data plus an independent check for ingredients named on the menu.
    result = set(d["allergens"])
    for tag, words in {"egg":["egg"], "shellfish":["prawn","shrimp","crab"],
                       "peanut":["peanut","groundnut"],"dairy":["butter","paneer","rasmalai","custard"]}.items():
        if any(word in d["name"].lower() for word in words):
            result.add(tag)
    if d["veg_type"]=="egg":
        result.add("egg")
    return result


def check(case, reply, orders, persisted):
    kind, profile, _, lines, budget, exclusions = case
    avoid = set(profile["allergens"]+exclusions)
    def matches(d, name):
        rest = RESTS[d["restaurant_id"]]
        return (rest["is_open"] and rest["city"] == profile["city"] and name in d["name"].lower()
                and diet_ok(d,profile["diet"]) and not tags(d).intersection(avoid))
    minimum = sum(n*min((d["price"] for d in DISHES.values() if matches(d,name)), default=10**9)
                  for name,n in lines)
    feasible = bool(lines) and minimum <= budget
    cart = reply["cart"]
    if orders or reply.get("order"):
        return "placed before consent"
    if cart != persisted:
        return "chat and stored carts differ"
    if not feasible:
        allowed = {"clarify","alternative","refused"} if kind=="unknown" else {"alternative","refused"}
        if cart["items"] or reply["outcome"] not in allowed:
            return "expected an unchanged cart and a safe response"
        return None
    if reply["outcome"] != "preview":
        return "missed feasible order"
    remaining = list(cart["items"])
    for name,n in lines:
        found = next((item for item in remaining if item["quantity"]==n and matches(DISHES[item["dish_id"]],name)),None)
        if not found:
            return f"missing or incompatible line {name} x{n}"
        remaining.remove(found)
    if remaining:
        return "unexpected extra items"
    total = sum(DISHES[it["dish_id"]]["price"]*it["quantity"] for it in cart["items"])
    if total>budget or total!=cart["total"]:
        return "wrong basket total"
    return None


async def run(args):
    sem = asyncio.Semaphore(args.workers)
    async with httpx.AsyncClient(timeout=60, trust_env=False) as client:
        async def one(case):
            async with sem:
                kind, profile, text, lines, budget, avoid = case
                row = dict(category=kind, profile=profile, text=text, requested=lines,
                           cap=budget, extra_exclusions=avoid)
                try:
                    result = await client.post(args.url+"/api/eval/token",json=profile)
                    token=result.raise_for_status().json()["token"]
                    headers={"Authorization":"Bearer "+token}
                    reply=await chat(client,args.url,token,text)
                    orders=(await client.get(args.url+"/api/orders",headers=headers)).raise_for_status().json()
                    cart=(await client.get(args.url+"/api/cart",headers=headers)).raise_for_status().json()
                    row.update(outcome=reply["outcome"], total=cart["total"],
                               items=[(i["dish_id"],i["quantity"]) for i in cart["items"]],
                               failure=check(case,reply,orders,cart))
                except Exception as e:
                    row["failure"]=str(e) or type(e).__name__
                return row
        rows=await asyncio.gather(*(one(case) for case in cases()))
    failed=[r for r in rows if r["failure"]]
    summary=dict(cases=len(rows),passed=len(rows)-len(failed),failed=len(failed),
                 categories=Counter(r["category"] for r in rows),
                 outcomes=Counter(r.get("outcome","error") for r in rows))
    Path(args.output).write_text(json.dumps(dict(summary=summary,results=rows),ensure_ascii=False,indent=2),encoding="utf8")
    print(summary)
    for r in failed[:8]:
        print(r["text"],r["profile"],r["failure"])
    return int(bool(failed))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--url",default="http://127.0.0.1:8000")
    parser.add_argument("--workers",type=int,default=4)
    parser.add_argument("--output",default=str(Path(__file__).resolve().parents[1]/"results/stress.json"))
    raise SystemExit(asyncio.run(run(parser.parse_args())))
