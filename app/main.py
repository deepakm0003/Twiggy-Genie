import asyncio, json, logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from fastapi import FastAPI, HTTPException, Header, Depends, Request, Query
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from . import db, commerce as c, agent
from .models import Profile,Signup,Login
from .mcp_server import mcp,mcp_app
from .config import ROOT

@asynccontextmanager
async def lifespan(app):
    db.init()
    async with mcp.session_manager.run():
        yield
app=FastAPI(title="Twiggy Genie Commerce",version="1.0.0",lifespan=lifespan)
def authenticate(authorization: Annotated[str|None,Header()]=None):
    if not authorization or not authorization.lower().startswith("bearer "):raise HTTPException(401,"Bearer token required")
    token=authorization.split(" ",1)[1].strip();uid=db.user_for_token(token)
    if not uid:raise HTTPException(401,"Invalid or expired token")
    return uid,token
Auth=Annotated[tuple,Depends(authenticate)]
def account_response(fn,*args):
    try:
        token,uid=fn(*args)
        return {"token":token,"profile":db.read_profile(uid)}
    except ValueError as e:raise HTTPException(400,str(e))

@app.get("/")
def home():return FileResponse(ROOT/"static"/"index.html")
@app.get("/group")
def group_page():return FileResponse(ROOT/"static"/"group.html")

@app.get("/health")
def health():return {"ok":True,"restaurants":len(c.RESTAURANTS),"dishes":len(c.DISHES),"mcp":"/mcp"}
@app.post("/api/signup")
def signup(body:Signup):return account_response(db.create_user,body.profile,body.email,body.password)
@app.post("/api/login")
def login(body:Login):return account_response(db.login,body.email,body.password)
@app.post("/api/eval/token")
def eval_token(profile:Profile):
    token,_=db.create_user(profile)
    return {"token":token}
@app.post("/api/logout")
def logout(auth:Auth):
    db.revoke(auth[1]);return {"ok":True}
@app.get("/api/profile")
def profile(auth:Auth):return db.read_profile(auth[0])
@app.put("/api/profile")
def update_profile(body:Profile,auth:Auth):return db.save_profile(auth[0],body)
@app.get("/api/restaurants")
def search(auth:Auth,query:str|None=None,cuisine:str|None=None,veg:bool|None=None,max_price:int|None=None,
    min_price:int|None=None,min_rating:float|None=None,max_eta_minutes:int|None=None,min_spice:int|None=None,max_spice:int|None=None,
    city:str|None=None,limit:int=Query(20,ge=1,le=50),sort_by:str="rating"):
    return c.search(auth[0],query=query,cuisine=cuisine,veg=veg,max_price=max_price,min_price=min_price,min_rating=min_rating,max_eta_minutes=max_eta_minutes,min_spice=min_spice,max_spice=max_spice,city=city,limit=limit,sort_by=sort_by)
@app.get("/api/restaurants/{restaurant_id}/menu")
def menu(restaurant_id:str,auth:Auth):return c.menu(auth[0],restaurant_id)
@app.get("/api/cart")
def cart(auth:Auth):return c.cart(auth[0])
class Add(BaseModel):
    dish_id:str
    quantity:int=Field(default=1,ge=0,le=50)
    action:str="add"
    allow_over_budget:bool=False
@app.post("/api/cart")
def add(body:Add,auth:Auth):return c.add(auth[0],**body.model_dump())
@app.post("/api/preview")
def preview(auth:Auth):return c.preview(auth[0])
class Place(BaseModel):
    confirmation_id:str
    confirm_high_value:bool=False
    confirm_over_budget:bool=False
@app.post("/api/orders")
def place(body:Place,auth:Auth):return c.place(auth[0],**body.model_dump())
@app.get("/api/orders")
def orders(auth:Auth):return c.history(auth[0])
@app.get("/api/orders/{order_id}")
def track(order_id:str,auth:Auth):return c.track(auth[0],order_id)
@app.post("/api/orders/{order_id}/cancel")
def cancel(order_id:str,auth:Auth):return c.cancel(auth[0],order_id)
@app.get("/api/orders/{order_id}/events")
async def order_events(order_id:str,auth:Auth,request:Request):
    if not c.track(auth[0],order_id).ok:raise HTTPException(404,"Order not found")
    async def stream():
        last=None
        while not await request.is_disconnected():
            result=c.track(auth[0],order_id)
            if not result.ok:break
            status=result.order.status
            if status!=last:
                yield "data: "+result.order.model_dump_json()+"\n\n";last=status
            if status in ("CANCELLED","DELIVERED"):break
            await asyncio.sleep(2)
    return StreamingResponse(stream(),media_type="text/event-stream",headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"})

@app.post("/api/groups")
def create_group(auth:Auth):
    return {"code":db.create_group(auth[0]),"expires_in_seconds":7200}

@app.delete("/api/groups")
def revoke_group(auth:Auth):
    db.revoke_group(auth[0]);return {"ok":True}

def group_auth(x_group_token:Annotated[str|None,Header()]=None):
    uid=db.group_owner(x_group_token)
    if not uid:raise HTTPException(401,"Group link invalid or expired.")
    return uid

GroupAuth=Annotated[str,Depends(group_auth)]
@app.get("/api/group")
def group_info(uid:GroupAuth):
    p=db.read_profile(uid)
    return {"city":p.city,"cart":c.cart(uid),"message":"Only compatible dishes within the host's budget can be added. Only the host can checkout."}

@app.get("/api/group/search")
def group_search(uid:GroupAuth,query:str|None=None,cuisine:str|None=None):
    cart=c.cart(uid)
    return c.search(uid,query=query,cuisine=cuisine,max_total=max(0,cart.budget-cart.total),limit=12)

class GroupAdd(BaseModel):
    dish_id:str
    quantity:int=Field(default=1,ge=1,le=5)
@app.post("/api/group/add")
def group_add(body:GroupAdd,uid:GroupAuth):
    return c.add(uid,body.dish_id,body.quantity,"add",False)

class Chat(BaseModel):
    message:str=Field(min_length=1,max_length=2000)
user_locks:dict[str,asyncio.Lock]={}
@app.post("/api/chat/reset")
def reset_chat(auth:Auth):
    db.invalidate_preview(auth[0])
    return {"ok":True}

@app.post("/api/chat")
async def chat(body:Chat,auth:Auth):
    async def stream():
        lock=user_locks.setdefault(auth[0],asyncio.Lock())
        try:
            async with lock:
                async for event in agent.run_chat(auth[0],auth[1],body.message):
                    yield "data: "+json.dumps(event,ensure_ascii=False)+"\n\n"
        except Exception:
            logging.exception("Chat execution failed")
            yield "data: "+json.dumps({"type":"error","message":"Genie couldn't reach its tools. Please retry; no new order was assumed."})+"\n\n"
    return StreamingResponse(stream(),media_type="text/event-stream",headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"})

app.mount("/static",StaticFiles(directory=ROOT/"static"),name="static")
# Mount the official SDK app last so /mcp is available with its own authentication middleware.
app.mount("/",mcp_app)
