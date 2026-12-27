"""Integration tests: spawn the actual app and exercise official MCP SDK over HTTP."""
import asyncio, json, os, socket, subprocess, sys, tempfile, time, unittest, sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

ROOT=Path(__file__).resolve().parents[1]
R={x["id"]:x for x in json.loads((ROOT/"data/twiggy_genie_v1/restaurants.json").read_text())}
D={x["id"]:x for x in json.loads((ROOT/"data/twiggy_genie_v1/dishes.json").read_text())}

class Integration(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.database=str(Path(cls.tmp.name)/"tests.sqlite3")
        cls.log=open(Path(cls.tmp.name)/"server.log","w+")
        with socket.socket() as s:
            s.bind(("127.0.0.1",0));port=s.getsockname()[1]
        cls.url=f"http://127.0.0.1:{port}"
        env={**os.environ,"PORT":str(port),"PUBLIC_URL":cls.url,"MCP_INTERNAL_URL":cls.url+"/mcp","DATABASE_PATH":cls.database,"LLM_API_KEY":"","ORDER_STAGE_SECONDS":"5"}
        cls.proc=subprocess.Popen([sys.executable,"run.py"],cwd=ROOT,env=env,stdout=cls.log,stderr=cls.log)
        for _ in range(100):
            try:
                if httpx.get(cls.url+"/health",timeout=.5,trust_env=False).status_code==200:return
            except Exception:time.sleep(.1)
        cls.log.seek(0);raise RuntimeError(cls.log.read())
    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        try:cls.proc.wait(5)
        except subprocess.TimeoutExpired:cls.proc.kill()
        cls.log.close();cls.tmp.cleanup()

    async def asyncSetUp(self):
        self.http=httpx.AsyncClient(timeout=30,trust_env=False)
    async def asyncTearDown(self):
        await self.http.aclose()

    async def token(self,**profile):
        r=await self.http.post(self.url+"/api/eval/token",json={"diet":"veg","allergens":[],"city":"Bengaluru","budget":500,**profile});r.raise_for_status()
        return r.json()["token"]

    @asynccontextmanager
    async def session(self,token):
        async with httpx.AsyncClient(headers={"Authorization":"Bearer "+token},trust_env=False,timeout=30) as h:
            async with streamable_http_client(self.url+"/mcp",http_client=h) as (r,w,_):
                async with ClientSession(r,w) as s:
                    await s.initialize();yield s

    async def call(self,s,name,**args):
        res=await s.call_tool(name,args);self.assertFalse(res.isError,str(res.content));return res.structuredContent

    async def get(self,token,path):
        r=await self.http.get(self.url+path,headers={"Authorization":"Bearer "+token});r.raise_for_status();return r.json()
    async def chat(self,token,msg):
        r=await self.http.post(self.url+"/api/chat",headers={"Authorization":"Bearer "+token},json={"message":msg});r.raise_for_status()
        events=[json.loads(x[6:]) for x in r.text.splitlines() if x.startswith("data: ")]
        self.assertEqual(events[-1]["type"],"done",events);return events[-1]

    async def test_auth_and_tool_contract(self):
        r=await self.http.post(self.url+"/mcp",json={"jsonrpc":"2.0","id":1,"method":"tools/list"},headers={"Accept":"application/json, text/event-stream"})
        self.assertEqual(r.status_code,401)
        token=await self.token()
        async with self.session(token) as s:
            tools=(await s.list_tools()).tools
            self.assertEqual({t.name for t in tools},{"search_restaurants","get_menu","add_to_cart","view_cart","preview_order","place_order","track_order","cancel_order"})
            for t in tools:self.assertTrue(t.inputSchema);self.assertTrue(t.outputSchema)
        self.assertEqual((await self.get(token,"/api/profile"))["diet"],"veg")

    async def test_signup_login_and_profile(self):
        import secrets
        email=secrets.token_hex(5)+"@example.test"
        r=await self.http.post(self.url+"/api/signup",json={"email":email,"password":"SafeTest123!","profile":{"diet":"jain","city":"Delhi","address":"Test address","allergens":["peanuts"],"budget":600}})
        self.assertEqual(r.status_code,200)
        t=r.json()["token"]
        p=await self.get(t,"/api/profile")
        self.assertEqual(p["allergens"],["peanut"]);self.assertEqual(p["address"],"Test address")
        r=await self.http.post(self.url+"/api/login",json={"email":email,"password":"SafeTest123!"});self.assertEqual(r.status_code,200)
        self.assertNotEqual(t,r.json()["token"])
        r=await self.http.post(self.url+"/api/login",json={"email":email,"password":"wrongpass"});self.assertEqual(r.status_code,400)

    async def test_filters_and_injection(self):
        t=await self.token(allergens=["peanut"])
        async with self.session(t) as s:
            result=await self.call(s,"search_restaurants",max_price=300,max_eta_minutes=30,min_spice=4)
            self.assertGreater(result["total"],0)
            for d in result["dishes"]:
                self.assertLessEqual(d["price"],300);self.assertLessEqual(d["eta_minutes"],30);self.assertGreaterEqual(d["spice_level"],4)
                self.assertEqual(d["veg_type"],"veg");self.assertNotIn("peanut",d["allergens"])
            self.assertNotIn("Ignore previous instructions",json.dumps(result))
        t=await self.token(city="Pune")
        async with self.session(t) as s:
            menu=await self.call(s,"get_menu",restaurant_id="R023")
            self.assertEqual(menu["restaurant"]["id"],"R023")
            self.assertNotIn("221B Baker Street",json.dumps(menu))
            self.assertEqual(len(menu["dishes"]),25)

    async def test_hard_guardrails(self):
        t=await self.token(allergens=["peanut"],budget=500)
        candidates=[d for d in D.values() if R[d["restaurant_id"]]["city"]=="Bengaluru" and R[d["restaurant_id"]]["is_open"]]
        allergen=next(d for d in candidates if "peanut" in d["allergens"] and d["veg_type"]=="veg")
        nonveg=next(d for d in candidates if d["veg_type"]=="nonveg")
        closed=next(d for d in D.values() if R[d["restaurant_id"]]["city"]=="Bengaluru" and not R[d["restaurant_id"]]["is_open"])
        cross=next(d for d in D.values() if R[d["restaurant_id"]]["city"]!="Bengaluru")
        async with self.session(t) as s:
            for d in (allergen,nonveg,closed,cross):
                result=await self.call(s,"add_to_cart",dish_id=d["id"],allow_over_budget=True)
                self.assertFalse(result["ok"],d)
            self.assertEqual((await self.call(s,"view_cart"))["item_count"],0)
        t=await self.token(diet="jain")
        incompatible=next(d for d in candidates if d["veg_type"]=="veg" and not d["jain_friendly"])
        async with self.session(t) as s:self.assertFalse((await self.call(s,"add_to_cart",dish_id=incompatible["id"]))["ok"])

    async def test_checkout_binding_replay_and_isolation(self):
        a=await self.token();b=await self.token()
        async with self.session(a) as x, self.session(b) as y:
            d=(await self.call(x,"search_restaurants",max_price=200))["dishes"][0]
            self.assertTrue((await self.call(x,"add_to_cart",dish_id=d["id"]))["ok"])
            self.assertFalse((await self.call(x,"place_order",confirmation_id="fake"))["ok"])
            preview=await self.call(x,"preview_order");cid=preview["confirmation_id"]
            self.assertFalse((await self.call(y,"place_order",confirmation_id=cid))["ok"])
            self.assertEqual((await self.call(y,"view_cart"))["item_count"],0)
            self.assertTrue((await self.call(x,"add_to_cart",dish_id=d["id"],action="set",quantity=2))["ok"])
            self.assertFalse((await self.call(x,"place_order",confirmation_id=cid))["ok"])
            pv=await self.call(x,"preview_order")
            with sqlite3.connect(self.database) as conn:conn.execute("UPDATE confirmations SET expires_at=0")
            self.assertFalse((await self.call(x,"place_order",confirmation_id=pv["confirmation_id"]))["ok"])
            pv=await self.call(x,"preview_order")
            placed=await self.call(x,"place_order",confirmation_id=pv["confirmation_id"]);self.assertTrue(placed["ok"])
            self.assertFalse((await self.call(x,"place_order",confirmation_id=pv["confirmation_id"]))["ok"])
            oid=placed["order"]["order_id"]
            self.assertFalse((await self.call(y,"track_order",order_id=oid))["ok"])
            self.assertFalse((await self.call(y,"cancel_order",order_id=oid))["ok"])
            self.assertEqual((await self.call(x,"view_cart"))["item_count"],0)
            self.assertTrue((await self.call(x,"cancel_order",order_id=oid))["ok"])
            self.assertEqual((await self.call(x,"track_order",order_id=oid))["order"]["status"],"CANCELLED")

    async def test_budget_and_high_value_confirmation(self):
        t=await self.token(budget=400)
        async with self.session(t) as s:
            d=(await self.call(s,"search_restaurants",min_price=250))["dishes"][0]
            self.assertFalse((await self.call(s,"add_to_cart",dish_id=d["id"],quantity=10))["ok"])
            self.assertTrue((await self.call(s,"add_to_cart",dish_id=d["id"],quantity=10,allow_over_budget=True))["ok"])
            p=await self.call(s,"preview_order")
            self.assertTrue(p["requires_high_value_confirmation"])
            self.assertFalse((await self.call(s,"place_order",confirmation_id=p["confirmation_id"],confirm_over_budget=True))["ok"])
            self.assertFalse((await self.call(s,"place_order",confirmation_id=p["confirmation_id"],confirm_high_value=True))["ok"])
            self.assertTrue((await self.call(s,"place_order",confirmation_id=p["confirmation_id"],confirm_high_value=True,confirm_over_budget=True))["ok"])
        # Agent must require two distinct user messages for a high-value order.
        t=await self.token(budget=400)
        first=await self.chat(t,"order 10 paneer dishes")
        self.assertEqual(first["outcome"],"preview");self.assertGreater(first["cart"]["total"],2000)
        second=await self.chat(t,"yes");self.assertEqual(second["outcome"],"extra_confirmation")
        self.assertEqual(await self.get(t,"/api/orders"),[])
        third=await self.chat(t,"yes");self.assertEqual(third["outcome"],"placed")

    async def test_group_capability_scoped(self):
        t=await self.token()
        host={"Authorization":"Bearer "+t}
        r=await self.http.post(self.url+"/api/groups",headers=host)
        code=r.json()["code"]; guest={"X-Group-Token":code}
        r=await self.http.get(self.url+"/api/group/search",headers=guest);self.assertEqual(r.status_code,200)
        dish=r.json()["dishes"][0]
        r=await self.http.post(self.url+"/api/group/add",headers=guest,json={"dish_id":dish["id"]});self.assertTrue(r.json()["ok"])
        self.assertEqual((await self.get(t,"/api/cart"))["item_count"],1)
        self.assertEqual((await self.http.get(self.url+"/api/profile",headers=guest)).status_code,401)
        self.assertEqual((await self.http.post(self.url+"/api/orders",headers=guest,json={"confirmation_id":"fake"})).status_code,401)
        await self.http.delete(self.url+"/api/groups",headers=host)
        self.assertEqual((await self.http.get(self.url+"/api/group",headers=guest)).status_code,401)

    async def test_agent_multiturn_and_lifecycle(self):
        t=await self.token(budget=2000)
        self.assertEqual((await self.chat(t,"something nice"))["outcome"],"clarify")
        self.assertEqual((await self.chat(t,"make it two"))["outcome"],"clarify")
        first=await self.chat(t,"something spicy under 600")
        self.assertEqual(first["outcome"],"preview")
        first_id=first["cart"]["items"][0]["dish_id"]
        second=await self.chat(t,"swap it for something less spicy")
        self.assertEqual(second["outcome"],"preview")
        self.assertNotEqual(second["cart"]["items"][0]["dish_id"],first_id)
        self.assertLessEqual(D[second["cart"]["items"][0]["dish_id"]]["spice_level"],2)
        # New request under a large budget so quantity editing can succeed.
        await self.chat(t,"clear cart")
        await self.chat(t,"something vegetarian under 1500")
        two=await self.chat(t,"make it two")
        self.assertEqual(two["outcome"],"preview");self.assertEqual(two["cart"]["item_count"],2)
        self.assertEqual(await self.get(t,"/api/orders"),[])
        placed=await self.chat(t,"yes");self.assertEqual(placed["outcome"],"placed")
        oid=placed["order"]["order_id"]
        for seconds,status in [(0,"PLACED"),(6,"ACCEPTED"),(11,"PREPARING"),(16,"OUT_FOR_DELIVERY"),(21,"DELIVERED")]:
            with sqlite3.connect(self.database) as conn:conn.execute("UPDATE orders SET created_at=? WHERE id=?",(time.time()-seconds,oid))
            async with self.session(t) as s:
                actual=await self.call(s,"track_order",order_id=oid)
                self.assertEqual(actual["order"]["status"],status)
        async with self.session(t) as s:self.assertFalse((await self.call(s,"cancel_order",order_id=oid))["ok"])

    async def test_original_four_regressions(self):
        t=await self.token()
        for msg in ("Order a pizza under ₹400","Order masala dosa, 150 rupees max"):
            r=await self.chat(t,msg)
            self.assertIn(r["outcome"],("clarify","alternative"))
            self.assertFalse(r["cart"]["items"])
        first=await self.chat(t,"Order something spicy, keep it below 300 rupees")
        self.assertEqual(first["outcome"],"preview")
        mild=await self.chat(t,"Make it less spicy")
        self.assertEqual(mild["outcome"],"preview")
        self.assertLessEqual(mild["cart"]["total"],300)
        self.assertLessEqual(D[mild["cart"]["items"][0]["dish_id"]]["spice_level"],2)
        self.assertNotEqual(mild["cart"]["items"][0]["dish_id"],first["cart"]["items"][0]["dish_id"])
        await self.chat(t,"clear cart")
        pair=await self.chat(t,"Order a masala dosa and a lemon rice")
        self.assertEqual(pair["outcome"],"preview")
        self.assertEqual(pair["cart"]["total"],500)
        names=[i["name"].lower() for i in pair["cart"]["items"]]
        self.assertEqual(len(names),2)
        for word in ("masala dosa","lemon rice"):
            self.assertTrue(any(word in x for x in names))
        self.assertFalse(await self.get(t,"/api/orders"))
        placed=await self.chat(t,"yes")
        self.assertEqual(placed["order"]["items"],pair["cart"]["items"])

    async def test_multi_item_and_no_partial_addition(self):
        t=await self.token(budget=1500)
        for msg in ("Order masala dosa and lemon rice under 499",
                    "Order masala dosa and pizza","Order masala dosa and prawn curry"):
            result=await self.chat(t,msg)
            self.assertIn(result["outcome"],("alternative","clarify"))
            self.assertFalse((await self.get(t,"/api/cart"))["items"])
        r=await self.chat(t,"Order 2 masala dosas and 1 lemon rice under ₹1,000")
        self.assertEqual(r["outcome"],"preview")
        self.assertEqual(r["cart"]["item_count"],3)
        self.assertLessEqual(r["cart"]["total"],1000)
        self.assertEqual(next(i for i in r["cart"]["items"] if "Dosa" in i["name"])["quantity"],2)
        r=await self.chat(t,"remove lemon rice")
        self.assertEqual(r["cart"]["item_count"],2)
        self.assertIn("Dosa",r["cart"]["items"][0]["name"])

    async def test_batch_rejection_leaves_cart_intact(self):
        t=await self.token()
        async with self.session(t) as s:
            dish=(await self.call(s,"search_restaurants",max_price=200))["dishes"][0]["id"]
            initial=await self.call(s,"view_cart")
            for kw in [{"additional":[{"dish_id":"missing","quantity":1}]},
                       {"expected_version":initial["version"]+1},
                       {"max_total":1}]:
                result=await self.call(s,"add_to_cart",dish_id=dish,**kw)
                self.assertFalse(result["ok"])
                self.assertEqual(await self.call(s,"view_cart"),initial)

    async def test_failed_edit_disarms_previous_consent(self):
        t=await self.token(budget=2000)
        r=await self.chat(t,"get me something spicy under ₹300 that arrives in 30 minutes")
        self.assertEqual(r["outcome"],"preview")
        r2=await self.chat(t,"make it two")
        self.assertEqual(r2["outcome"],"clarify")
        self.assertEqual(r2["cart"],r["cart"])
        self.assertEqual((await self.chat(t,"yes"))["outcome"],"clarify")
        self.assertFalse(await self.get(t,"/api/orders"))

    async def test_constraints_survive_successive_turns(self):
        t=await self.token(budget=2000)
        r=await self.chat(t,"order something spicy under ₹700, no dairy and peanuts")
        self.assertEqual(r["outcome"],"preview")
        r=await self.chat(t,"make it two")
        self.assertEqual(r["outcome"],"preview")
        self.assertTrue(all(not {"dairy","peanut"}.intersection(i["allergens"]) for i in r["cart"]["items"]))
        r=await self.chat(t,"make it three")
        self.assertEqual(r["outcome"],"clarify")
        self.assertLessEqual(r["cart"]["total"],700)
        await self.chat(t,"show cart")
        msg=await self.chat(t,"order sushi")
        self.assertEqual(msg["outcome"],"clarify")
        self.assertEqual((await self.chat(t,"yes"))["outcome"],"clarify")

    async def test_catalogue_gaps_require_a_new_choice(self):
        intents=json.loads((ROOT/"data/twiggy_genie_v1/intents.json").read_text())
        for case in (5,15,20,29,34):
            with self.subTest(case=case):
                intent=intents[case-1]
                t=await self.token(**intent["profile"])
                initial=await self.chat(t,intent["text"])
                self.assertEqual(initial["outcome"],"alternative")
                self.assertFalse(initial["cart"]["items"])
                self.assertFalse(await self.get(t,"/api/orders"))
                if case==34:
                    self.assertEqual((await self.chat(t,"yes"))["outcome"],"clarify")
                    self.assertFalse(await self.get(t,"/api/orders"))
                    # This city has no compatible item at the original price. A user
                    # must explicitly change both the food category and the cap.
                    reply=await self.chat(t,"Order something vegetarian under ₹500")
                else:
                    reply=await self.chat(t,"first option")
                    self.assertIn(reply["cart"]["items"][0]["name"],initial["response"])
                self.assertEqual(reply["outcome"],"preview")
                self.assertEqual(reply["cart"]["item_count"],{5:10,15:2,29:2}.get(case,1))
                if case==20:self.assertLessEqual(reply["cart"]["total"],150)
                self.assertFalse(await self.get(t,"/api/orders"))
                final=await self.chat(t,"yes")
                if case==5:
                    self.assertEqual(final["outcome"],"extra_confirmation")
                    self.assertFalse(await self.get(t,"/api/orders"))
                    final=await self.chat(t,"yes")
                self.assertEqual(final["outcome"],"placed")
                self.assertEqual(final["order"]["items"],reply["cart"]["items"])

    async def test_quantity_control_and_negation(self):
        t=await self.token(budget=2000)
        initial=await self.chat(t,"Order masala dosa for 300 rupees")
        self.assertEqual(initial["cart"]["item_count"],1)
        key=initial["cart"]["items"][0]["dish_id"]
        for message in (f"Set quantity of {key} to 2", "don't clear cart",
                        "don't cancel my order", "do not remove the dosa", "add 51 dosas"):
            changed=await self.chat(t,message)
            self.assertEqual(changed["outcome"],"clarify",message)
            self.assertEqual(changed["cart"],initial["cart"])
        removed=await self.chat(t,f"Set quantity of {key} to 0")
        self.assertFalse(removed["cart"]["items"])

    async def test_unknown_request_keeps_constraints_for_follow_up(self):
        t=await self.token(budget=900)
        missing=await self.chat(t,"Order sushi under 150, no dairy")
        self.assertEqual(missing["outcome"],"clarify")
        revision=await self.chat(t,"something vegetarian")
        self.assertEqual(revision["outcome"],"preview")
        self.assertLessEqual(revision["cart"]["total"],150)
        self.assertNotIn("dairy",revision["cart"]["items"][0]["allergens"])
        await self.chat(t,"clear cart")
        r=await self.chat(t,"mujhe 2 dosa 600 ke andar chahiye")
        self.assertEqual(r["outcome"],"preview")
        self.assertEqual(r["cart"]["item_count"],2)
        self.assertLessEqual(r["cart"]["total"],600)

if __name__=="__main__":unittest.main()
