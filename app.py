import os, sqlite3, secrets, hashlib, hmac, math, json, smtplib, re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from contextlib import contextmanager
from email.message import EmailMessage
from pathlib import Path
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from database import connect, add_column, PGConnection

ROOT=Path(__file__).parent
DB=Path(os.getenv('GOALONG_DB',str(ROOT/'goalong.db')))
TZ=ZoneInfo('Asia/Kolkata')
DEMO=os.getenv('GOALONG_DEMO','0' if os.getenv('DATABASE_URL') else '1')=='1'
if os.getenv('RENDER') and (DEMO or not os.getenv('DATABASE_URL') or os.getenv('GOALONG_HTTPS')!='1'):
    raise RuntimeError('Render requires PostgreSQL, HTTPS cookies and demo mode disabled')
app=FastAPI(title='GoAlong',version='1.0')
PLACES={
'Andheri Railway Station':(19.1197,72.8464),'SEEPZ, Andheri East':(19.1266,72.8752),'Andheri Metro Station':(19.1199,72.8480),'Chakala Metro Station':(19.1118,72.8604),'Marol Naka Metro Station':(19.1097,72.8794),'Powai':(19.1176,72.9060),'Thane Railway Station':(19.1860,72.9755),'Wagle Estate':(19.1967,72.9547),'Kurla Railway Station':(19.0652,72.8794),'BKC':(19.0607,72.8655),'Vikhroli Railway Station':(19.1105,72.9284),'Airoli Railway Station':(19.1575,72.9954),'Airoli IT Park':(19.166,72.996),'Malad Railway Station':(19.1860,72.8484),'Mindspace, Malad':(19.1823,72.8335),'Thane':(19.2183,72.9781),'Ghatkopar Metro Station':(19.0866,72.9081),'Lower Parel':(19.0000,72.8300),'Dadar Railway Station':(19.0185,72.8432),'Bandra Railway Station':(19.0544,72.8400),'Borivali Railway Station':(19.2290,72.8560),'Goregaon Railway Station':(19.1645,72.8494),'Mumbai Central':(18.9695,72.8194),'Churchgate':(18.9355,72.8274)}

def now(): return datetime.now(TZ)
def stamp(): return now().isoformat(timespec='seconds')
def dt(s):
    try:
        v=datetime.fromisoformat(str(s)); return v.replace(tzinfo=TZ) if v.tzinfo is None else v.astimezone(TZ)
    except Exception: raise HTTPException(400,'Invalid date or time')
def fail(msg,code=400): raise HTTPException(code,msg)
def clean(v,n=200): return str(v or '').strip()[:n]
def password(p,s=None):
    s=s or secrets.token_hex(16); return s+'$'+hashlib.pbkdf2_hmac('sha256',p.encode(),bytes.fromhex(s),240000).hex()
def verify(p,stored): return hmac.compare_digest(password(p,stored.split('$')[0]),stored)
def db(): return connect(DB)
def one(c,q,a=()): return c.execute(q,a).fetchone()
def rows(c,q,a=()): return [dict(r) for r in c.execute(q,a).fetchall()]
def notify(c,uid,msg): c.execute('INSERT INTO notifications(user_id,message,created) VALUES(?,?,?)',(uid,msg,stamp()))
def members(c,rid): return rows(c,'SELECT u.id,u.name,u.verified,u.company,u.gender,(SELECT ROUND(AVG(stars),1) FROM ratings WHERE to_id=u.id) AS rating FROM members m JOIN users u ON u.id=m.user_id WHERE m.ride_id=? ORDER BY m.joined',(rid,))
def ride_obj(c,r,uid):
    d=dict(r); d['members']=members(c,r['id']); d['joined']=any(m['id']==uid for m in d['members']); d['count']=len(d['members']); d['per_person']=round(d['fare']/max(1,d['count'])/100,2); d['fare']=d['fare']/100; d['owner']=next((m['name'] for m in d['members'] if m['id']==d['owner_id']),'Host'); d['favorite']=bool(one(c,'SELECT 1 FROM favorites WHERE user_id=? AND target_id=?',(uid,d['owner_id']))); return d

def init():
    with db() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,name TEXT NOT NULL,email TEXT UNIQUE NOT NULL,password TEXT NOT NULL,gender TEXT DEFAULT '',company TEXT DEFAULT '',verified INTEGER DEFAULT 0,role TEXT DEFAULT 'user',emergency TEXT DEFAULT '',created TEXT);
        CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,user_id INTEGER REFERENCES users(id),expires TEXT);
        CREATE TABLE IF NOT EXISTS codes(user_id INTEGER PRIMARY KEY REFERENCES users(id),code TEXT,expires TEXT,attempts INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS rides(id INTEGER PRIMARY KEY,owner_id INTEGER REFERENCES users(id),title TEXT,kind TEXT,pickup TEXT,destination TEXT,depart TEXT,vehicle TEXT,capacity INTEGER,fare INTEGER,women INTEGER DEFAULT 0,corporate INTEGER DEFAULT 0,status TEXT DEFAULT 'open',series TEXT DEFAULT '',created TEXT);
        CREATE TABLE IF NOT EXISTS members(ride_id INTEGER REFERENCES rides(id),user_id INTEGER REFERENCES users(id),joined TEXT,PRIMARY KEY(ride_id,user_id));
        CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY,ride_id INTEGER REFERENCES rides(id),user_id INTEGER REFERENCES users(id),body TEXT,created TEXT);
        CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY,user_id INTEGER REFERENCES users(id),message TEXT,created TEXT,seen INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS reports(id INTEGER PRIMARY KEY,user_id INTEGER REFERENCES users(id),ride_id INTEGER REFERENCES rides(id),body TEXT,status TEXT DEFAULT 'open',created TEXT);
        CREATE TABLE IF NOT EXISTS ratings(ride_id INTEGER REFERENCES rides(id),from_id INTEGER REFERENCES users(id),to_id INTEGER REFERENCES users(id),stars INTEGER,PRIMARY KEY(ride_id,from_id,to_id));
        CREATE TABLE IF NOT EXISTS favorites(user_id INTEGER REFERENCES users(id),target_id INTEGER REFERENCES users(id),PRIMARY KEY(user_id,target_id));
        CREATE TABLE IF NOT EXISTS locations(ride_id INTEGER REFERENCES rides(id),user_id INTEGER REFERENCES users(id),lat REAL,lng REAL,updated TEXT,PRIMARY KEY(ride_id,user_id));
        ''')
        add_column(c,'rides','access_features',"TEXT NOT NULL DEFAULT ''")
        add_column(c,'rides','access_notes',"TEXT NOT NULL DEFAULT ''")
        add_column(c,'locations','accuracy','REAL')
        c.execute('CREATE INDEX IF NOT EXISTS rides_depart_idx ON rides(depart)')
        c.execute('CREATE INDEX IF NOT EXISTS members_user_idx ON members(user_id)')
        c.execute('CREATE INDEX IF NOT EXISTS locations_updated_idx ON locations(updated)')
        if not DEMO and one(c,"SELECT id FROM users WHERE email LIKE ?",('%@goalong.example',)):
            raise RuntimeError('Use a fresh database for non-demo operation')
        if DEMO and not one(c,'SELECT id FROM users LIMIT 1'):
            people=[('Demo Commuter','demo@goalong.example','woman','Demo Corp',1,'user'),('Priya Shah','priya@goalong.example','woman','Demo Corp',1,'user'),('Ananya Rao','ananya@goalong.example','woman','Demo Corp',1,'user'),('Rahul Mehta','rahul@goalong.example','man','Demo Corp',1,'user'),('Admin','admin@goalong.example','','',1,'admin')]
            for name,email,g,co,v,role in people: c.execute('INSERT INTO users(name,email,password,gender,company,verified,role,created) VALUES(?,?,?,?,?,?,?,?)',(name,email,password('Demo1234!'),g,co,v,role,stamp()))
            day=now().date()+timedelta(days=1)
            samples=[(2,'SEEPZ Morning Group','station','Andheri Railway Station','SEEPZ, Andheri East','09:00','Auto',3,9000,1,0),(4,'Andheri Office Commuters','station','Andheri Railway Station','SEEPZ, Andheri East','09:15','Auto',3,12000,0,0),(3,'Powai Office Carpool','office','Thane','Powai','08:30','Carpool',4,40000,1,1),(4,'BKC Express','station','Kurla Railway Station','BKC','09:00','Cab',4,18000,0,0),(2,'Wagle Morning Crew','station','Thane Railway Station','Wagle Estate','08:45','Auto',3,10500,0,0),(3,'Mindspace Daily Ride','station','Malad Railway Station','Mindspace, Malad','09:30','Auto',3,9000,0,0)]
            for owner,title,kind,pick,dest,t,vehicle,cap,fare,w,corp in samples:
                rid=c.execute('INSERT INTO rides(owner_id,title,kind,pickup,destination,depart,vehicle,capacity,fare,women,corporate,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(owner,title,kind,pick,dest,dt(f'{day}T{t}').isoformat(),vehicle,cap,fare,w,corp,stamp())).lastrowid
                c.execute('INSERT INTO members VALUES(?,?,?)',(rid,owner,stamp()))
                if rid==1: c.execute('INSERT INTO members VALUES(?,?,?)',(rid,3,stamp()))
            rid=c.execute('INSERT INTO rides(owner_id,title,kind,pickup,destination,depart,vehicle,capacity,fare,status,created) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(2,'Yesterday station ride','station','Andheri Railway Station','SEEPZ, Andheri East',(now()-timedelta(days=1)).isoformat(),'Auto',3,9000,'completed',stamp())).lastrowid
            for uid in (1,2,3): c.execute('INSERT INTO members VALUES(?,?,?)',(rid,uid,stamp()))
            rid=c.execute('INSERT INTO rides(owner_id,title,kind,pickup,destination,depart,vehicle,capacity,fare,created,access_features,access_notes) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(2,'Accessible station commute','station','Andheri Railway Station','SEEPZ, Andheri East',dt(f'{day}T09:30').isoformat(),'Cab',3,24000,stamp(),'wheelchair_storage,step_free,boarding_help','Sample listing only. Confirm vehicle and boarding arrangements with host.')).lastrowid
            c.execute('INSERT INTO members VALUES(?,?,?)',(rid,2,stamp()))
            notify(c,1,'Welcome to GoAlong! Try finding a ride for tomorrow.')
        admin_email=os.getenv('GOALONG_ADMIN_EMAIL','').strip().lower(); admin_pw=os.getenv('GOALONG_ADMIN_PASSWORD','')
        if admin_email and admin_pw and len(admin_pw)>=12 and not one(c,'SELECT id FROM users WHERE email=?',(admin_email,)):
            c.execute('INSERT INTO users(name,email,password,role,created) VALUES(?,?,?,?,?)',('Administrator',admin_email,password(admin_pw),'admin',stamp()))
init()

def user(c,req):
    tok=req.cookies.get('goalong_session',''); u=one(c,'SELECT u.* FROM users u JOIN sessions s ON s.user_id=u.id WHERE s.token=? AND s.expires>?',(hashlib.sha256(tok.encode()).hexdigest(),stamp()))
    if not u: fail('Please sign in',401)
    return u

def public(u): return {k:u[k] for k in ('id','name','email','gender','company','verified','role','emergency')}
def session(c,u):
    tok=secrets.token_urlsafe(32); c.execute('INSERT INTO sessions VALUES(?,?,?)',(hashlib.sha256(tok.encode()).hexdigest(),u['id'],(now()+timedelta(days=7)).isoformat()))
    res=JSONResponse(public(u)); res.set_cookie('goalong_session',tok,httponly=True,samesite='strict',secure=os.getenv('GOALONG_HTTPS')=='1',max_age=604800); return res
@app.get('/api/config')
def config(): return {'demo':DEMO,'places':PLACES,'today':now().date().isoformat(),'tomorrow':(now().date()+timedelta(days=1)).isoformat(),'timezone':'Asia/Kolkata'}
@app.post('/api/register')
def register(p:dict):
    name=clean(p.get('name'),80); email=clean(p.get('email'),150).lower(); pw=str(p.get('password','')); gender=clean(p.get('gender'),20)
    if not name or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email) or not 8<=len(pw)<=128: fail('Enter a name, valid email and password of 8–128 characters')
    if gender not in ('','woman','man','other'): fail('Invalid preference')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if one(c,'SELECT id FROM users WHERE email=?',(email,)): fail('Email already registered',409)
        uid=c.execute('INSERT INTO users(name,email,password,gender,company,created) VALUES(?,?,?,?,?,?)',(name,email,password(pw),gender,clean(p.get('company'),80),stamp())).lastrowid
        notify(c,uid,'Welcome to GoAlong! Create or find a commute.')
        return session(c,one(c,'SELECT * FROM users WHERE id=?',(uid,)))
@app.post('/api/login')
def login(p:dict):
    with db() as c:
        u=one(c,'SELECT * FROM users WHERE email=?',(clean(p.get('email'),150).lower(),))
        if not u or not verify(str(p.get('password',''))[:128],u['password']): fail('Incorrect email or password',401)
        return session(c,u)
@app.post('/api/logout')
def logout(req:Request):
    with db() as c:
        token=hashlib.sha256(req.cookies.get('goalong_session','').encode()).hexdigest()
        c.execute('DELETE FROM locations WHERE user_id IN (SELECT user_id FROM sessions WHERE token=?)',(token,))
        c.execute('DELETE FROM sessions WHERE token=?',(token,))
    r=JSONResponse({'ok':True}); r.delete_cookie('goalong_session'); return r
@app.get('/api/me')
def me(req:Request):
    with db() as c: return public(user(c,req))
@app.patch('/api/me')
def profile(req:Request,p:dict):
    with db() as c:
        u=user(c,req); name=clean(p.get('name'),80); gender=clean(p.get('gender'),20); company=clean(p.get('company'),80)
        if not name or gender not in ('','woman','man','other'): fail('Invalid profile')
        if gender!=u['gender'] and one(c,"SELECT 1 FROM rides r JOIN members m ON m.ride_id=r.id WHERE m.user_id=? AND r.women=1 AND r.status='open'",(u['id'],)): fail('Leave active women-only groups before changing this preference')
        c.execute('UPDATE users SET name=?,gender=?,company=?,emergency=?,verified=CASE WHEN company=? THEN verified ELSE 0 END WHERE id=?',(name,gender,company,clean(p.get('emergency'),30),company,u['id']))
        return public(one(c,'SELECT * FROM users WHERE id=?',(u['id'],)))
@app.post('/api/verify/request')
def request_code(req:Request):
    with db() as c:
        u=user(c,req); domain=u['email'].split('@')[-1]; allowed=[s.strip().lower() for s in os.getenv('GOALONG_CORPORATE_DOMAINS','').split(',') if s.strip()]
        if not u['company']: fail('Add your company in your profile first')
        if not DEMO and domain not in allowed: fail('This email domain is not on the configured corporate allowlist')
        if DEMO and domain in ('gmail.com','yahoo.com','outlook.com','hotmail.com'): fail('Use a corporate-style email for this demo')
        prev=one(c,'SELECT expires FROM codes WHERE user_id=?',(u['id'],))
        if prev and dt(prev['expires'])>now()+timedelta(minutes=9): fail('Wait one minute before requesting another code',429)
        code=f'{secrets.randbelow(1000000):06d}'; c.execute('INSERT OR REPLACE INTO codes VALUES(?,?,?,0)',(u['id'],hashlib.sha256(code.encode()).hexdigest(),(now()+timedelta(minutes=10)).isoformat()))
        if DEMO: return {'message':'Demo code (not emailed)', 'demo_code':code}
        host=os.getenv('SMTP_HOST'); sender=os.getenv('SMTP_FROM')
        if not host or not sender: fail('SMTP is not configured',503)
        msg=EmailMessage(); msg['From']=sender; msg['To']=u['email']; msg['Subject']='GoAlong verification'; msg.set_content('Your verification code is '+code)
        try:
            with smtplib.SMTP(host,int(os.getenv('SMTP_PORT','587')),timeout=10) as s:
                s.starttls();
                if os.getenv('SMTP_USER'): s.login(os.getenv('SMTP_USER'),os.getenv('SMTP_PASSWORD',''))
                s.send_message(msg)
        except Exception: fail('Could not send verification email',503)
        return {'message':'Code sent to your email'}
@app.post('/api/verify/confirm')
def confirm(req:Request,p:dict):
    with db() as c:
        u=user(c,req); code=one(c,'SELECT * FROM codes WHERE user_id=?',(u['id'],))
        if not code or dt(code['expires'])<now() or code['attempts']>=5: fail('Request a new code')
        if not hmac.compare_digest(code['code'],hashlib.sha256(clean(p.get('code'),10).encode()).hexdigest()):
            c.execute('UPDATE codes SET attempts=attempts+1 WHERE user_id=?',(u['id'],)); c.commit(); fail('Incorrect code')
        c.execute('UPDATE users SET verified=1 WHERE id=?',(u['id'],)); c.execute('DELETE FROM codes WHERE user_id=?',(u['id'],)); return public(one(c,'SELECT * FROM users WHERE id=?',(u['id'],)))

def distance(a,b):
    if a==b:return 0
    if a not in PLACES or b not in PLACES:return 999
    x,y=PLACES[a]; z,w=PLACES[b]; return math.hypot((x-z)*111,(y-w)*105)
def score(r,pick,dest,depart):
    a=distance(pick,r['pickup']) if pick else 0; b=distance(dest,r['destination']) if dest else 0
    t=abs((dt(r['depart'])-dt(depart)).total_seconds())/60 if depart else 0
    if a>3 or b>3 or t>60: return 0
    return max(1,round(100-a*9-b*9-t*.5))
@app.get('/api/rides')
def rides(req:Request,kind:str='',pickup:str='',destination:str='',depart:str='',women:bool=False,corporate:bool=False,mine:bool=False,favorites:bool=False,accessible:bool=False,access_need:str=''):
    with db() as c:
        u=user(c,req); result=[]
        for r in c.execute('SELECT * FROM rides ORDER BY depart'):
            d=ride_obj(c,r,u['id'])
            if mine:
                if d['joined']: result.append(d)
                continue
            if r['status']!='open' or dt(r['depart'])<now() or d['count']>=r['capacity'] and not d['joined']: continue
            if favorites and not d['favorite']: continue
            if accessible and not r['access_features']: continue
            if access_need and access_need not in r['access_features'].split(','): continue
            if kind and kind!=r['kind'] or women and not r['women'] or corporate and not r['corporate']: continue
            if r['women'] and u['gender']!='woman' or r['corporate'] and not u['verified']: continue
            match=score(r,pickup,destination,depart)
            if match:
                if pickup or destination or depart: d['match']=match
                result.append(d)
        return sorted(result,key=lambda d:(-d.get('match',0),d['depart']))
@app.post('/api/rides')
def create_ride(req:Request,p:dict):
    with db() as c:
        u=user(c,req); c.execute('BEGIN IMMEDIATE'); title=clean(p.get('title'),100); pick=clean(p.get('pickup')); dest=clean(p.get('destination')); kind=p.get('kind'); vehicle=p.get('vehicle'); depart=dt(p.get('depart')); women=bool(p.get('women')); corp=bool(p.get('corporate'))
        try: cap=int(p.get('capacity')); fare=round(float(p.get('fare'))*100)
        except Exception: fail('Enter valid capacity and fare')
        if not title or not pick or not dest or pick==dest or kind not in ('station','office') or vehicle not in ('Auto','Cab','Carpool') or not 2<=cap<=(3 if vehicle=='Auto' else 6) or not 0<=fare<=1000000 or depart<=now(): fail('Check route, future time, fare and capacity (auto max 3)')
        if women and u['gender']!='woman': fail('Women-only groups require a woman profile')
        if corp and not u['verified']: fail('Corporate verification required')
        features=p.get('access_features',[])
        allowed={'wheelchair_storage','wheelchair_ramp','step_free','boarding_help','companion_seat'}
        if not isinstance(features,list) or any(not isinstance(f,str) or f not in allowed for f in features): fail('Invalid accessibility features')
        if vehicle=='Auto' and 'wheelchair_ramp' in features: fail('Choose a suitable accessible cab or carpool for wheelchair ramp access')
        features=','.join(sorted(set(features))); notes=clean(p.get('access_notes'),400)
        repeat=p.get('repeat','none'); dates=[depart]; series=''
        if repeat in ('weekdays','daily','weekly'):
            series=secrets.token_hex(8)
            for i in range(1,28):
                d=depart+timedelta(days=i)
                if repeat=='daily' or repeat=='weekdays' and d.weekday()<5 or repeat=='weekly' and i%7==0: dates.append(d)
        ids=[]
        for d in dates:
            rid=c.execute('INSERT INTO rides(owner_id,title,kind,pickup,destination,depart,vehicle,capacity,fare,women,corporate,series,created,access_features,access_notes) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(u['id'],title,kind,pick,dest,d.isoformat(),vehicle,cap,fare,int(women),int(corp),series,stamp(),features,notes)).lastrowid
            c.execute('INSERT INTO members VALUES(?,?,?)',(rid,u['id'],stamp())); ids.append(rid)
        notify(c,u['id'],f'Created {len(ids)} ride(s): {title}'); return {'ids':ids,'count':len(ids)}
def getride(c,rid):
    r=one(c,'SELECT * FROM rides WHERE id=?',(rid,));
    if not r: fail('Ride not found',404)
    return r
def require_member(c,rid,uid):
    if not one(c,'SELECT 1 FROM members WHERE ride_id=? AND user_id=?',(rid,uid)): fail('Join the ride first',403)
@app.get('/api/rides/{rid}')
def ride_details(req:Request,rid:int):
    with db() as c:
        u=user(c,req); r=getride(c,rid); d=ride_obj(c,r,u['id'])
        if not d['joined'] and (r['women'] and u['gender']!='woman' or r['corporate'] and not u['verified']): fail('Group access restricted',403)
        return d
@app.post('/api/rides/{rid}/actions/{action}')
def ride_action(req:Request,rid:int,action:str):
    with db() as c:
        u=user(c,req); c.execute('BEGIN IMMEDIATE'); r=getride(c,rid); uid=u['id']; joined=one(c,'SELECT 1 FROM members WHERE ride_id=? AND user_id=?',(rid,uid))
        if action=='join':
            if joined:return {'ok':True}
            if r['status']!='open' or dt(r['depart'])<now(): fail('Ride no longer available')
            if r['women'] and u['gender']!='woman' or r['corporate'] and not u['verified']: fail('You do not meet group requirements',403)
            if len(members(c,rid))>=r['capacity']: fail('Group is full',409)
            c.execute('INSERT INTO members VALUES(?,?,?)',(rid,uid,stamp())); notify(c,r['owner_id'],u['name']+' joined '+r['title']); notify(c,uid,'Joined '+r['title'])
        elif action=='leave':
            if not joined or uid==r['owner_id'] or r['status']!='open': fail('Cannot leave this ride')
            c.execute('DELETE FROM members WHERE ride_id=? AND user_id=?',(rid,uid)); c.execute('DELETE FROM locations WHERE ride_id=? AND user_id=?',(rid,uid)); notify(c,r['owner_id'],u['name']+' left '+r['title'])
        elif action in ('cancel','complete'):
            if uid!=r['owner_id'] or r['status']!='open': fail('Only the host can change an open ride',403)
            if action=='complete' and dt(r['depart'])>now(): fail('Cannot complete a ride before departure')
            status='cancelled' if action=='cancel' else 'completed'; c.execute('UPDATE rides SET status=? WHERE id=?',(status,rid)); c.execute('DELETE FROM locations WHERE ride_id=?',(rid,))
            for m in members(c,rid): notify(c,m['id'],r['title']+' was '+status)
        else: fail('Unknown action',404)
        return {'ok':True}
@app.get('/api/rides/{rid}/messages')
def messages(req:Request,rid:int):
    with db() as c:
        u=user(c,req); require_member(c,rid,u['id']); return rows(c,'SELECT m.*,u.name FROM messages m JOIN users u ON u.id=m.user_id WHERE ride_id=? ORDER BY m.id DESC LIMIT 100',(rid,))[::-1]
@app.post('/api/rides/{rid}/messages')
def send(req:Request,rid:int,p:dict):
    with db() as c:
        u=user(c,req); require_member(c,rid,u['id']); r=getride(c,rid); body=clean(p.get('body'),1000)
        if not body or r['status']!='open': fail('Message is empty or ride is closed')
        c.execute('INSERT INTO messages(ride_id,user_id,body,created) VALUES(?,?,?,?)',(rid,u['id'],body,stamp()))
        for m in members(c,rid):
            if m['id']!=u['id']: notify(c,m['id'],f"New message in {r['title']}")
        return {'ok':True}
@app.get('/api/rides/{rid}/locations')
def locations(req:Request,rid:int):
    with db() as c:
        u=user(c,req); require_member(c,rid,u['id']); c.execute('DELETE FROM locations WHERE updated<?',((now()-timedelta(minutes=10)).isoformat(),)); return rows(c,'SELECT l.*,u.name FROM locations l JOIN users u ON u.id=l.user_id WHERE ride_id=? AND updated>?',(rid,(now()-timedelta(minutes=10)).isoformat()))
@app.put('/api/rides/{rid}/locations')
def share_location(req:Request,rid:int,p:dict):
    with db() as c:
        u=user(c,req); require_member(c,rid,u['id']); r=getride(c,rid)
        if r['status']!='open' or abs((dt(r['depart'])-now()).total_seconds())>7200: fail('Location sharing is available within two hours of departure')
        try: lat=float(p['lat']); lng=float(p['lng']); accuracy=float(p['accuracy']) if p.get('accuracy') is not None else None
        except Exception: fail('Invalid coordinates')
        if not -90<=lat<=90 or not -180<=lng<=180 or accuracy is not None and not 0<=accuracy<=100000: fail('Invalid coordinates')
        c.execute('DELETE FROM locations WHERE updated<?',((now()-timedelta(minutes=10)).isoformat(),)); c.execute('INSERT OR REPLACE INTO locations(ride_id,user_id,lat,lng,updated,accuracy) VALUES(?,?,?,?,?,?)',(rid,u['id'],lat,lng,stamp(),accuracy)); return {'ok':True}
@app.delete('/api/rides/{rid}/locations')
def stop_location(req:Request,rid:int):
    with db() as c:
        u=user(c,req); c.execute('DELETE FROM locations WHERE ride_id=? AND user_id=?',(rid,u['id'])); return {'ok':True}
@app.get('/api/notifications')
def notifications(req:Request):
    with db() as c:
        u=user(c,req); return rows(c,'SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 100',(u['id'],))
@app.post('/api/notifications/read')
def read_notifications(req:Request):
    with db() as c:
        u=user(c,req); c.execute('UPDATE notifications SET seen=1 WHERE user_id=?',(u['id'],)); return {'ok':True}
@app.post('/api/favorites/{target}')
def favorite(req:Request,target:int):
    with db() as c:
        u=user(c,req); uid=u['id']
        if target==uid or not one(c,'SELECT id FROM users WHERE id=?',(target,)): fail('Invalid companion')
        if one(c,'SELECT 1 FROM favorites WHERE user_id=? AND target_id=?',(uid,target)):
            c.execute('DELETE FROM favorites WHERE user_id=? AND target_id=?',(uid,target)); return {'favorite':False}
        if not one(c,'SELECT 1 FROM members a JOIN members b ON a.ride_id=b.ride_id WHERE a.user_id=? AND b.user_id=?',(uid,target)): fail('Join a ride with this companion first',403)
        c.execute('INSERT INTO favorites VALUES(?,?)',(uid,target)); return {'favorite':True}
@app.get('/api/savings')
def savings(req:Request):
    with db() as c:
        u=user(c,req); rs=rows(c,"SELECT r.* FROM rides r JOIN members m ON m.ride_id=r.id WHERE m.user_id=? AND r.status='completed' ORDER BY r.depart DESC",(u['id'],)); items=[]; co2=0
        for r in rs:
            count=len(members(c,r['id'])); paid=round(r['fare']/count/100,2); solo=r['fare']/100; km=distance(r['pickup'],r['destination']); co2+=(km*1.3*(0.07 if r['vehicle']=='Auto' else 0.18)*(1-1/count)) if km<999 else 0; items.append({'title':r['title'],'date':r['depart'],'solo':solo,'paid':paid,'saved':round(solo-paid,2)})
        return {'items':items,'co2':round(co2,2),'total':round(sum(i['saved'] for i in items),2),'paid':round(sum(i['paid'] for i in items),2),'month':round(sum(i['saved'] for i in items if i['date'][:7]==stamp()[:7]),2),'year':round(sum(i['saved'] for i in items if i['date'][:4]==stamp()[:4]),2)}
@app.post('/api/reports')
def report(req:Request,p:dict):
    with db() as c:
        u=user(c,req); body=clean(p.get('body'),1500); rid=p.get('ride_id') or None
        if not body: fail('Describe the issue')
        if rid: require_member(c,rid,u['id'])
        c.execute('INSERT INTO reports(user_id,ride_id,body,created) VALUES(?,?,?,?)',(u['id'],rid,body,stamp())); return {'ok':True}
@app.post('/api/rides/{rid}/ratings')
def rate(req:Request,rid:int,p:dict):
    with db() as c:
        u=user(c,req); require_member(c,rid,u['id']); r=getride(c,rid)
        try: target=int(p['to_id']); stars=int(p['stars'])
        except Exception: fail('Invalid rating')
        if r['status']!='completed' or target==u['id'] or not 1<=stars<=5: fail('Rate another passenger after a completed ride')
        require_member(c,rid,target); c.execute('INSERT OR REPLACE INTO ratings VALUES(?,?,?,?)',(rid,u['id'],target,stars)); return {'ok':True}
@app.get('/api/admin')
def admin(req:Request):
    with db() as c:
        u=user(c,req)
        if u['role']!='admin': fail('Admin only',403)
        return {'users':rows(c,'SELECT id,name,email,company,verified,role FROM users'),'rides':rows(c,'SELECT id,title,kind,depart,status FROM rides ORDER BY depart DESC'),'reports':rows(c,'SELECT r.*,u.name FROM reports r JOIN users u ON u.id=r.user_id ORDER BY r.id DESC')}
@app.post('/api/admin/reports/{rid}/resolve')
def resolve(req:Request,rid:int):
    with db() as c:
        if user(c,req)['role']!='admin': fail('Admin only',403)
        c.execute("UPDATE reports SET status='resolved' WHERE id=?",(rid,)); return {'ok':True}
@app.get('/api/health')
def health():
    with db() as c: c.execute('SELECT 1'); return {'status':'ok'}
app.mount('/static',StaticFiles(directory=ROOT/'static'),name='static')
@app.get('/')
def index(): return FileResponse(ROOT/'static'/'index.html')
