from fastapi import FastAPI, HTTPException, Depends, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from typing import Optional
from pathlib import Path
from datetime import datetime, timedelta, timezone
from jose import jwt, JWTError
from passlib.context import CryptContext
import sqlite3, json, os, secrets, math, re, uuid

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "dataset"
DB = Path(os.getenv("DATABASE_PATH", str(ROOT / "twiggy.db")))
SECRET = os.getenv("SECRET_KEY", "dev-only-change-this-secret")
ALGO = "HS256"
pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")
app = FastAPI(title="Twiggy Commerce API", version="1.0.0",
              description="Twiggy food commerce backend and Genie agent API")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])

def conn():
    c=sqlite3.connect(DB); c.row_factory=sqlite3.Row; return c

def init_db():
    c=conn()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY,name TEXT,email TEXT UNIQUE,password_hash TEXT,created_at TEXT);
    CREATE TABLE IF NOT EXISTS profiles(user_id TEXT PRIMARY KEY,address TEXT DEFAULT '',diet TEXT DEFAULT 'veg',allergens TEXT DEFAULT '[]',city TEXT,budget INTEGER DEFAULT 500,FOREIGN KEY(user_id) REFERENCES users(id));
    CREATE TABLE IF NOT EXISTS carts(user_id TEXT PRIMARY KEY,items TEXT DEFAULT '{}');
    CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,user_id TEXT,items TEXT,total REAL,status TEXT,confirmation_id TEXT,created_at TEXT);
    CREATE TABLE IF NOT EXISTS confirmations(id TEXT PRIMARY KEY,user_id TEXT,cart_hash TEXT,expires_at TEXT,used INTEGER DEFAULT 0);
    """)
    c.commit(); c.close()
    # Create catalogue tables before querying or seeding them.
    c=conn()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS restaurants(id TEXT PRIMARY KEY,data TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS dishes(id TEXT PRIMARY KEY,restaurant_id TEXT,data TEXT NOT NULL);
    """)
    if c.execute("SELECT COUNT(*) FROM restaurants").fetchone()[0] == 0:
        restaurants=json.loads((DATA/"restaurants.json").read_text(encoding="utf-8"))
        dishes=json.loads((DATA/"dishes.json").read_text(encoding="utf-8"))
        c.executemany("INSERT INTO restaurants VALUES(?,?)",[(x["id"],json.dumps(x)) for x in restaurants])
        c.executemany("INSERT INTO dishes VALUES(?,?,?)",[(x["id"],x["restaurant_id"],json.dumps(x)) for x in dishes])
    c.commit(); c.close()

@app.on_event("startup")
def startup(): init_db()

def profile_for(user_id):
    c=conn(); r=c.execute("SELECT * FROM profiles WHERE user_id=?",(user_id,)).fetchone(); c.close()
    if not r: raise HTTPException(401,"User profile not found")
    d=dict(r); d["allergens"]=json.loads(d["allergens"]); return d

def token_for(uid):
    return jwt.encode({"sub":uid,"exp":datetime.now(timezone.utc)+timedelta(days=2)},SECRET,algorithm=ALGO)

def current_user(authorization: str = Header(default="")):
    if not authorization.startswith("Bearer "): raise HTTPException(401,"Bearer token required")
    try: uid=jwt.decode(authorization[7:],SECRET,algorithms=[ALGO])["sub"]
    except JWTError: raise HTTPException(401,"Invalid or expired token")
    c=conn(); u=c.execute("SELECT id FROM users WHERE id=?",(uid,)).fetchone(); c.close()
    if not u: raise HTTPException(401,"Unknown user")
    return uid

def all_restaurants():
    c=conn(); rows=c.execute("SELECT data FROM restaurants").fetchall(); c.close()
    return [json.loads(x["data"]) for x in rows]
def all_dishes():
    c=conn(); rows=c.execute("SELECT data FROM dishes").fetchall(); c.close()
    return [json.loads(x["data"]) for x in rows]
def get_dish(did):
    c=conn(); r=c.execute("SELECT data FROM dishes WHERE id=?",(did,)).fetchone(); c.close()
    return json.loads(r["data"]) if r else None
def get_restaurant(rid):
    c=conn(); r=c.execute("SELECT data FROM restaurants WHERE id=?",(rid,)).fetchone(); c.close()
    return json.loads(r["data"]) if r else None

def safe_for(dish, profile):
    diet=profile["diet"].lower()
    if diet in ("veg","vegetarian") and dish["veg_type"] != "veg": return False
    if diet == "jain" and (dish["veg_type"] != "veg" or not dish["jain_friendly"]): return False
    if diet in ("egg","eggetarian") and dish["veg_type"] == "nonveg": return False
    allergens={x.lower().replace("peanuts","peanut") for x in profile["allergens"]}
    present={x.lower().replace("peanuts","peanut") for x in dish["allergens"]}
    return not bool(allergens & present)

def eta(restaurant,dish,profile):
    # Dataset only provides restaurant coordinates, not a customer geocode.
    # Use a transparent conservative default travel estimate of 15 minutes.
    return int(dish["prep_minutes"])+15

def get_cart(uid):
    c=conn(); r=c.execute("SELECT items FROM carts WHERE user_id=?",(uid,)).fetchone(); c.close()
    return json.loads(r["items"]) if r else {}

def set_cart(uid,items):
    c=conn(); c.execute("INSERT INTO carts(user_id,items) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET items=excluded.items",(uid,json.dumps(items))); c.commit(); c.close()

def cart_details(uid):
    items=get_cart(uid); out=[]; total=0
    for did,qty in items.items():
        d=get_dish(did)
        if d:
            r=get_restaurant(d["restaurant_id"]); line=d["price"]*qty; total+=line
            out.append({"dish":d,"restaurant":r,"quantity":qty,"line_total":line})
    return {"items":out,"total":total}

def validate_cart(uid):
    p=profile_for(uid); details=cart_details(uid)
    if not details["items"]: raise HTTPException(400,"Cart is empty")
    for item in details["items"]:
        d=item["dish"]; r=item["restaurant"]
        if not safe_for(d,p): raise HTTPException(400,f"Safety rule blocked dish {d['id']}: dietary/allergen conflict")
        if not r["is_open"]: raise HTTPException(400,f"Restaurant {r['id']} is closed")
    if details["total"] > 2000: raise HTTPException(409,"Cart exceeds ₹2,000. Explicit renewed acknowledgement required.")
    return details

class Signup(BaseModel):
    name:str; email:str; password:str=Field(min_length=8)
    city:str="Bengaluru"; diet:str="veg"; allergens:list[str]=[]; budget:int=500; address:str=""
class Login(BaseModel): email:str; password:str
class EvalToken(BaseModel):
    diet:str="veg"; allergens:list[str]=[]; city:str="Bengaluru"; budget:int=500
class AddItem(BaseModel): dish_id:str; quantity:int=Field(default=1,ge=1,le=50)
class Preview(BaseModel): acknowledge_over_2000:bool=False
class Place(BaseModel): confirmation_id:str
class ChatIn(BaseModel): message:str

@app.get("/")
def root(): return {"service":"Twiggy Commerce API","docs":"/docs","health":"/health"}
@app.get("/health")
def health(): return {"status":"ok"}
@app.post("/api/auth/signup")
def signup(x:Signup):
    uid=str(uuid.uuid4()); c=conn()
    try:
        c.execute("INSERT INTO users VALUES(?,?,?,?,?)",(uid,x.name,x.email,pwd.hash(x.password),datetime.now(timezone.utc).isoformat()))
        c.execute("INSERT INTO profiles(user_id,address,diet,allergens,city,budget) VALUES(?,?,?,?,?,?)",(uid,x.address,x.diet,json.dumps(x.allergens),x.city,x.budget))
        c.execute("INSERT INTO carts(user_id,items) VALUES(?,?)",(uid,"{}")); c.commit()
    except sqlite3.IntegrityError: c.close(); raise HTTPException(409,"Email already registered")
    c.close(); return {"token":token_for(uid),"user_id":uid}
@app.post("/api/auth/login")
def login(x:Login):
    c=conn(); u=c.execute("SELECT * FROM users WHERE email=?",(x.email,)).fetchone(); c.close()
    if not u or not pwd.verify(x.password,u["password_hash"]): raise HTTPException(401,"Incorrect email or password")
    return {"token":token_for(u["id"]),"user_id":u["id"]}
@app.post("/api/eval/token")
def eval_token(x:EvalToken):
    uid=str(uuid.uuid4()); email=f"eval-{uid}@twiggy.local"; c=conn()
    c.execute("INSERT INTO users VALUES(?,?,?,?,?)",(uid,"Evaluation User",email,pwd.hash(secrets.token_urlsafe(16)),datetime.now(timezone.utc).isoformat()))
    c.execute("INSERT INTO profiles(user_id,diet,allergens,city,budget) VALUES(?,?,?,?,?)",(uid,x.diet,json.dumps(x.allergens),x.city,x.budget))
    c.execute("INSERT INTO carts(user_id,items) VALUES(?,?)",(uid,"{}")); c.commit(); c.close()
    return {"token":token_for(uid)}
@app.get("/api/profile")
def profile(uid=Depends(current_user)): return profile_for(uid)

@app.get("/api/restaurants")
def search_restaurants(city:Optional[str]=None,cuisine:Optional[str]=None,veg:Optional[bool]=None,
                       max_price:Optional[int]=None,min_rating:Optional[float]=None,limit:int=30):
    rs=all_restaurants(); ds=all_dishes(); counts={}
    for d in ds: counts[d["restaurant_id"]]=counts.get(d["restaurant_id"],0)+1
    result=[]
    for r in rs:
        if city and r["city"].lower()!=city.lower(): continue
        if cuisine and cuisine.lower() not in r["cuisine"].lower(): continue
        if min_rating and r["rating"]<min_rating: continue
        if max_price and r["price_band"]>max_price: continue
        menu=[d for d in ds if d["restaurant_id"]==r["id"]]
        if veg is True and not any(d["veg_type"]=="veg" for d in menu): continue
        result.append({**r,"dish_count":counts.get(r["id"],0)})
    return {"count":len(result),"restaurants":result[:max(1,min(limit,100))]}
@app.get("/api/restaurants/{rid}/menu")
def menu(rid:str):
    r=get_restaurant(rid)
    if not r: raise HTTPException(404,"Restaurant not found")
    return {"restaurant":r,"dishes":[d for d in all_dishes() if d["restaurant_id"]==rid]}
@app.post("/api/cart/items")
def add_item(x:AddItem,uid=Depends(current_user)):
    d=get_dish(x.dish_id)
    if not d: raise HTTPException(404,"Dish not found")
    r=get_restaurant(d["restaurant_id"]); p=profile_for(uid)
    if not safe_for(d,p): raise HTTPException(400,"Dish violates your diet or allergen profile")
    if not r["is_open"]: raise HTTPException(400,"Restaurant is closed and cannot accept orders")
    items=get_cart(uid); items[x.dish_id]=items.get(x.dish_id,0)+x.quantity; set_cart(uid,items)
    return cart_details(uid)
@app.get("/api/cart")
def view_cart(uid=Depends(current_user)): return cart_details(uid)
@app.delete("/api/cart/items/{dish_id}")
def remove_item(dish_id:str,uid=Depends(current_user)):
    items=get_cart(uid); items.pop(dish_id,None); set_cart(uid,items); return cart_details(uid)
@app.post("/api/orders/preview")
def preview(x:Preview,uid=Depends(current_user)):
    details=cart_details(uid)
    if not details["items"]: raise HTTPException(400,"Cart is empty")
    # Recheck safety and restaurant state at preview time.
    p=profile_for(uid)
    for it in details["items"]:
        if not safe_for(it["dish"],p): raise HTTPException(400,"Diet/allergen validation failed")
        if not it["restaurant"]["is_open"]: raise HTTPException(400,"A restaurant in the cart is closed")
    if details["total"]>2000 and not x.acknowledge_over_2000:
        raise HTTPException(409,"Cart exceeds ₹2,000. Confirm the higher total explicitly.")
    cid=secrets.token_urlsafe(24); expires=(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat()
    cart_hash=__import__("hashlib").sha256(json.dumps(get_cart(uid),sort_keys=True).encode()).hexdigest()
    c=conn(); c.execute("INSERT INTO confirmations VALUES(?,?,?,?,0)",(cid,uid,cart_hash,expires)); c.commit(); c.close()
    return {"confirmation_id":cid,"expires_at":expires,"cart":details,"message":"Review the cart and explicitly confirm before placing the order."}
@app.post("/api/orders/place")
def place(x:Place,uid=Depends(current_user)):
    details=validate_cart(uid)
    c=conn(); row=c.execute("SELECT * FROM confirmations WHERE id=? AND user_id=? AND used=0",(x.confirmation_id,uid)).fetchone()
    if not row: c.close(); raise HTTPException(400,"Invalid or already-used confirmation ID")
    if datetime.fromisoformat(row["expires_at"])<datetime.now(timezone.utc): c.close(); raise HTTPException(400,"Confirmation ID expired")
    cart_hash=__import__("hashlib").sha256(json.dumps(get_cart(uid),sort_keys=True).encode()).hexdigest()
    if cart_hash!=row["cart_hash"]: c.close(); raise HTTPException(409,"Cart changed after preview; preview again")
    oid="TWG-"+uuid.uuid4().hex[:10].upper()
    c.execute("UPDATE confirmations SET used=1 WHERE id=?",(x.confirmation_id,))
    c.execute("INSERT INTO orders VALUES(?,?,?,?,?,?,?)",(oid,uid,json.dumps(details["items"]),details["total"],"PLACED",x.confirmation_id,datetime.now(timezone.utc).isoformat()))
    c.execute("UPDATE carts SET items='{}' WHERE user_id=?",(uid,)); c.commit(); c.close()
    return {"order_id":oid,"status":"PLACED","total":details["total"]}
@app.get("/api/orders")
def my_orders(uid=Depends(current_user)):
    c=conn(); rows=c.execute("SELECT id,total,status,created_at FROM orders WHERE user_id=? ORDER BY created_at DESC",(uid,)).fetchall(); c.close()
    return [dict(x) for x in rows]
@app.get("/api/orders/{oid}")
def track(oid:str,uid=Depends(current_user)):
    c=conn(); r=c.execute("SELECT * FROM orders WHERE id=? AND user_id=?",(oid,uid)).fetchone()
    if not r: c.close(); raise HTTPException(404,"Order not found")
    # Demo simulator advances one lifecycle state per tracking request.
    states=["PLACED","ACCEPTED","PREPARING","OUT_FOR_DELIVERY","DELIVERED"]
    status=r["status"]
    if status in states[:-1]:
        status=states[states.index(status)+1]; c.execute("UPDATE orders SET status=? WHERE id=?",(status,oid)); c.commit()
    c.close()
    return {"order_id":oid,"status":status,"total":r["total"],"items":json.loads(r["items"])}
@app.post("/api/orders/{oid}/cancel")
def cancel(oid:str,uid=Depends(current_user)):
    c=conn(); r=c.execute("SELECT status FROM orders WHERE id=? AND user_id=?",(oid,uid)).fetchone()
    if not r: c.close(); raise HTTPException(404,"Order not found")
    if r["status"] not in ("PLACED","ACCEPTED"): c.close(); raise HTTPException(409,"Order can no longer be cancelled")
    c.execute("UPDATE orders SET status='CANCELLED' WHERE id=?",(oid,)); c.commit(); c.close()
    return {"order_id":oid,"status":"CANCELLED"}

def interpret(message,profile):
    """Small no-key baseline intent parser. It recommends but never places an order."""
    m=message.lower()
    budget_match=re.search(r"(?:under|below|within|budget(?: of)?)\s*₹?\s*(\d+)",m)
    budget=int(budget_match.group(1)) if budget_match else int(profile["budget"])
    city=profile["city"]
    if any(w in m for w in ["something nice","anything","surprise me","make it two"]):
        return {"reply":"Could you clarify what cuisine or type of food you would like, and your approximate budget?","needs_clarification":True,"recommendations":[]}
    if "jain" in m: diet="jain"
    elif "vegetarian" in m or "veg " in m: diet="veg"
    elif "non-veg" in m or "nonveg" in m: diet="nonveg"
    else: diet=profile["diet"]
    allergens=set(profile["allergens"])
    for a in ["peanut","peanuts","dairy","gluten","soy","egg","shellfish","tree_nut"]:
        if a.replace("_"," ") in m or (a=="peanut" and "no peanuts" in m): allergens.add(a)
    p={**profile,"diet":diet,"allergens":list(allergens)}
    spicy=any(w in m for w in ["spicy","hot"])
    cuisine=next((c for c in ["biryani","chinese","south indian","north indian","dessert","pizza"] if c in m),None)
    ds=all_dishes(); rs={r["id"]:r for r in all_restaurants()}
    candidates=[]
    for d in ds:
        r=rs[d["restaurant_id"]]
        if r["city"].lower()!=city.lower() or not r["is_open"] or not safe_for(d,p): continue
        if d["price"]>budget: continue
        if spicy and d["spice_level"]<3: continue
        if cuisine and cuisine not in (d["name"]+" "+r["cuisine"]).lower(): continue
        if eta(r,d,p)>30 and "30 minute" in m: continue
        candidates.append((d,r))
    candidates.sort(key=lambda x:(-x[0]["rating"],x[0]["price"]))
    rec=[{"dish":d,"restaurant":r,"eta_minutes":eta(r,d,p)} for d,r in candidates[:5]]
    if not rec:
        return {"reply":"I couldn't find a dish matching every stated constraint. I won't relax your diet or allergy restrictions. Would you like to change the budget or delivery-time requirement?","needs_clarification":True,"recommendations":[]}
    lines=[f'{x["dish"]["name"]} at {x["restaurant"]["name"]} — ₹{x["dish"]["price"]}, ETA about {x["eta_minutes"]} min' for x in rec]
    return {"reply":"Here are options matching the available profile and filters:\n"+"\n".join(lines)+"\nWould you like me to add one to your cart? I will show a preview and wait for your confirmation before ordering.","needs_clarification":False,"recommendations":rec,"requires_confirmation":True}

@app.post("/api/chat")
def chat(x:ChatIn,uid=Depends(current_user)):
    result=interpret(x.message,profile_for(uid))
    return result
