"""Bounded order language. Unknown words must not silently turn into a generic order."""
import re
from . import commerce
from .models import ALLERGEN_ALIASES, KNOWN_ALLERGENS, normalize_allergen

NUMBERS = dict(zip("one two three four five six seven eight nine ten".split(), range(1,11)))
NUMBERS.update(ek=1, do=2, teen=3, char=4, paanch=5)
COUNT = r"(?:\d+|" + "|".join(NUMBERS) + ")"
AMOUNT = r"(?P<amount>\d+(?:,\d{3})*)"
CURRENCY = r"(?:₹|rs\.?|inr|rupees?|bucks)"
LIMIT = r"(?:under|below|within|budget(?:\s+(?:of|is))?|less than|max(?:imum)?(?: spend)?|up to|upto|(?:no|not|don't spend|do not spend) more than|at most|cap(?:ped)? at|no higher than)"
PRICE_PATTERNS = [
    re.compile(r"\b"+LIMIT+r"\s*[:=]?\s*"+CURRENCY+r"?\s*"+AMOUNT+r"\b(?!\s*(?:minutes?|mins?|people|persons?)\b)"),
    re.compile(r"(?<!\w)"+CURRENCY+r"\s*"+AMOUNT+r"\b"),
    re.compile(r"\b"+AMOUNT+r"\s*(?:"+CURRENCY+r"|ke andar|se kam|tak|max(?:imum)?|or less|or below|budget)\b"),
]
NAMES = {d["name"].split(" (")[0].lower() for d in commerce.DISHES.values()}
ALIASES = {name:name for name in NAMES}
ALIASES.update({"chicken biryani":"hyderabadi chicken biryani","chicken biriyani":"hyderabadi chicken biryani",
                "paneer biriyani":"paneer biryani","dosai":"dosa","golgappa":"pani puri"})
for word in "paneer biryani dosa chicken salad rice noodles idli paratha thali brownie".split():
    ALIASES.setdefault(word,word)
DISH = re.compile(r"\b("+"|".join(map(re.escape,sorted(ALIASES,key=lambda k:(-len(k),k))))+r")s?\b")
ALLERGEN_NAMES = KNOWN_ALLERGENS | set(ALLERGEN_ALIASES) | {"tree nut","nut","peanuts","lactose"}
ALLERGEN = r"(?:"+"|".join(map(re.escape, sorted(ALLERGEN_NAMES,key=len,reverse=True)))+r")"
AVOID = re.compile(r"\b(?:no|avoid|without|allergic to|allergy to|bina|exclude|can't eat|no added)\s+("+ALLERGEN+r"(?:\s*(?:,|and|or|&)\s*"+ALLERGEN+r")*)\b|\b("+ALLERGEN+r")(?:[- ]free|\s+allergy|\s+mat dalna|\s+ke bina)\b")
FILLER = set("""order get give buy send me my please can could you i want would like a an the and also some any with for of
add find suggest show choose recommend need bring want us to have something anything lunch dinner breakfast snack meal food
hungry khana light vegetarian veg eggetarian jain spicy teekha mild non hot less not quick fast asap jaldi cheapest cheap
lowest price best rated top rating in that arrives arrive delivery deliver within under below minutes minute mins min
by more no at most spend than max maximum budget is up total only keep it make this stay amount limit rupees rupee rs inr
or each per person people persons serves cost costs around x plus now today tonight am i'm dessert desserts sweet sweets mithai
healthy gluten free without allergic allergy avoid exclude and or bina ke andar se kam tak mein me mujhe chahiye lao aur
for office we are want looking options nice good whatever they from recommend instead swap replace change to try another
different same less spice milder spicier extra very bit one as soon possible don't do capped cap higher than above
underneath available sort fastest restaurant restaurant's any dish dishes ordered complete cart all combined altogether
only together add on side craving prefer right away no""".split()) | set(NUMBERS)

def amount_limits(text):
    return [int(m['amount'].replace(',','')) for pattern in PRICE_PATTERNS for m in pattern.finditer(text)]

def exclusions(text):
    blocked=set()
    def strip(m):
        for word in re.findall(ALLERGEN, m.group(1) or m.group(2)):
            if word in ("nut","nuts"):
                blocked.update(("tree_nut","peanut"))
            else:
                blocked.add(normalize_allergen(word))
        return " "
    return blocked, AVOID.sub(strip,text)

def read_lines(text):
    """Return disjoint dish spans with quantities local to each span."""
    matches=list(DISH.finditer(text))
    lines=[]
    last=0
    for m in matches:
        prefix=text[last:m.start()]
        qty=re.search(r"\b("+COUNT+r")\s*(?:x\s*|plates? of\s*)?$", prefix)
        n=qty[1] if qty else '1'
        lines.append((ALIASES[m[1]],int(n) if n.isdecimal() else NUMBERS[n]))
        last=m.end()
    return lines

def refine(text,plan,cart,clean,lines):
    f=plan["filters"]
    intent=plan["intent"]
    def ask(message):
        plan.update(intent="clarify",question=message)
        return plan
    if intent in ("confirm","decline","track","cancel_order","view","clear"):
        return plan
    if re.search(r"\b(?:allergic|allergy|without|avoid|exclude|bina|vegan|halal|kosher)\b",clean):
        return ask("I can't verify that restriction from this menu. Which supported diet or allergen should I filter for?")
    if re.search(r"\b(?:do not|don't|never|no)\s+(?:order|buy|place|add|confirm)\b",clean):
        return ask("I left your cart unchanged. Would you like to review it?")
    if re.search(r"\b(?:no|not)\s+(?:chicken|meat|non[- ]?veg)\b",clean):
        f['diet']='veg'
        clean=re.sub(r"\b(?:no|not)\s+(?:chicken|meat|non[- ]?veg)\b"," ",clean)
        lines=read_lines(clean)
        if not lines:f.pop("query",None)
    if re.search(r"\bno\s+(?!more than|higher than|spice)",clean):
        return ask("Which ingredient should I exclude? I haven't changed the cart.")
    if re.search(r"\b(?:less spicy|less spice|milder|make it mild|not spicy|kam teekha|no spice)\b",text):
        f.pop("min_spice",None)
        f["max_spice"]=2
        if cart["items"] and re.search(r"\b(?:make|milder|less|instead|swap|kam)\b",text):
            intent=plan["intent"]="swap"
    elif re.search(r"\b(?:spicier|more spicy)\b",text):
        f['min_spice']=4
        if cart["items"]:intent=plan["intent"]="swap"
    clean=clean.replace("non-veg","non veg")
    if re.search(r"\bnon ?veg(?:etarian)?\b", clean):
        f["veg"]=False
        clean=re.sub(r"\bnon ?veg(?:etarian)?\b"," ",clean)
    if re.search(r"\b(?:don't|do not|not)\s+(?!more than|spicy)",clean):
        return ask("Can you clarify what you want to change? Your cart is unchanged.")
    if re.search(r"\b\d+\.\d+\b",clean):
        return ask("Please specify the quantity and spending limit in whole numbers.")
    if lines:
        f["query"]=lines[0][0].title()
        f["dish_only"]=True
        if f.get("cuisine")=="Biryani":f.pop("cuisine")
    count_match=re.search(r"\b(?:order|add|get|make it|for)\s+(\d+)\b(?!\s*(?:rupees?|rs|minutes?|mins?))",clean)
    if count_match:
        n=int(count_match[1])
        if not 1<=n<=50:return ask("Please choose a quantity from 1 to 50.")
    if any(n<1 or n>50 for _,n in lines):
        return ask("Please choose a quantity from 1 to 50 per dish.")
    if len(lines)>1:
        if intent=="swap" and len(lines)==2:
            f["query"]=lines[-1][0].title()
            plan["replace_name"]=lines[0][0]
        elif intent not in ("search","clarify") or re.search(r"\bor\b|\bfor\s+"+COUNT+r"\b",clean) or len(lines)>8:
            return ask("Which dishes and quantities should I use? Please list up to eight items.")
        else:
            plan["lines"]=lines
            plan["intent"]="search"
    elif lines and lines[0][1]!=1 and intent=="search":
        plan["quantity"]=lines[0][1]
        f["quantity"]=plan["quantity"]
    if (plan["intent"]=="search" and not plan["explicit_budget"]
            and not plan.get("lines") and plan["quantity"]>=5):
        f.pop("max_total",None)
    if intent=="quantity" and not plan["explicit_quantity"] and "double" not in text:
        return ask("What quantity would you like?")
    if intent=="quantity" and plan["quantity"]>50:
        return ask("The maximum is 50 per item. What quantity should I use?")
    if intent=="quantity" and lines and not any(lines[0][0] in i["name"].lower() for i in cart["items"]):
        return ask("That dish isn't in the cart. Do you want to add it?")
    if intent in ("quantity","usual","remove"):
        if intent=="remove" and not lines and not re.fullmatch(r"(remove|delete)( it| that| the item)?[.! ]*",text):
            return ask("Which cart item should I remove?")
        return plan
    if f.get("restaurant_name"):
        clean=clean.replace(f["restaurant_name"].lower()," ")
    if f.get("cuisine"):
        clean=clean.replace(f["cuisine"].lower()," ")
    residual=DISH.sub(" ",clean)
    unknown=[w for w in re.findall(r"[a-z]+(?:'[a-z]+)?",residual) if w not in FILLER]
    if re.search(r"[^\x00-\x7f₹–—]",residual):
        return ask("Please name a dish or cuisine in English or Romanized Hindi so I can match it to the menu.")
    if unknown:
        term=" ".join(unknown)[:70]
        return ask(f"I couldn't match “{term}” to a menu option or supported preference. Which dish or cuisine would you like instead?")
    if re.search(r"\bor\b(?! less| below)",clean) and lines:
        return ask("Which of those options would you like?")
    if not lines and not any(k in f for k in ("cuisine","restaurant_name","min_spice","max_spice","diet","sort_by","max_eta_minutes","exclude_allergens","veg")) and not re.search(r"\b(lunch|meal|dinner|breakfast|snack|food|khana|something|anything)\b",clean):
        return ask("Which dish or cuisine would you like?")
    return plan
