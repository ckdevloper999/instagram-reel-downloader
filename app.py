import os,secrets,hashlib,hmac,glob,tempfile,time
from datetime import datetime,timezone
from io import BytesIO
from urllib.parse import urlparse
from functools import wraps
import psycopg2
from psycopg2.extras import RealDictCursor
from flask import Flask,request,jsonify,render_template,redirect,url_for,session,flash,send_file
from werkzeug.security import check_password_hash
import jwt
from jwt import PyJWKClient
from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError
app=Flask(__name__);app.secret_key=os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE="Lax",SESSION_COOKIE_SECURE=True,PERMANENT_SESSION_LIFETIME=3600)
MAX_FILE_SIZE=100*1024*1024
def db():
 dsn=os.environ.get("SUPABASE_DB_URL","").strip()
 if not dsn: raise RuntimeError("SUPABASE_DB_URL is missing")
 return psycopg2.connect(dsn,sslmode="require",connect_timeout=10)
def supabase_user_id():
 auth=request.headers.get("Authorization","")
 if not auth.startswith("Bearer "): raise ValueError("Bearer token required")
 token=auth[7:].strip()
 base=os.environ.get("SUPABASE_URL","").rstrip("/")
 if not base: raise RuntimeError("SUPABASE_URL is missing")
 jwks=PyJWKClient(base+"/auth/v1/.well-known/jwks.json")
 signing_key=jwks.get_signing_key_from_jwt(token)
 claims=jwt.decode(token,signing_key.key,algorithms=["ES256","RS256"],audience="authenticated",issuer=base+"/auth/v1")
 uid=claims.get("sub")
 if not uid: raise ValueError("Invalid user token")
 return uid
def customer_auth(fn):
 @wraps(fn)
 def w(*a,**kw):
  try: uid=supabase_user_id()
  except Exception:
   return jsonify(error="Valid Supabase sign-in required."),401
  return fn(uid,*a,**kw)
 return w
def has_active_subscription(q,uid):
 q.execute("SELECT EXISTS(SELECT 1 FROM public.subscriptions WHERE user_id=%s AND status='active' AND starts_at<=now() AND expires_at>now()) AS active",(uid,))
 return bool(q.fetchone()["active"])
def admin(fn):
 @wraps(fn)
 def w(*a,**kw):
  if not session.get("cnx_admin"): return (jsonify(error="Admin login required."),401) if request.path.startswith("/api/") else redirect(url_for("login"))
  return fn(*a,**kw)
 return w
def valid_url(v):
 try:
  p=urlparse(v.strip());return p.scheme in ("http","https") and p.hostname in ("instagram.com","www.instagram.com") and p.path.startswith(("/reel/","/reels/","/p/","/tv/","/share/"))
 except Exception:return False
@app.get("/")
def home():return jsonify(name="CNX Instagram Downloader API",version="2.0",admin="/admin",download="POST /api/v1/download (X-API-Key required)")
@app.get("/health")
def health():
 try:
  with db() as c:c.cursor().execute("SELECT 1")
  return jsonify(status="ok",database="connected")
 except Exception:return jsonify(status="degraded",database="unavailable"),503
@app.get("/admin")
def panel():return redirect(url_for("login")) if not session.get("cnx_admin") else render_template("admin.html")
@app.route("/admin/login",methods=["GET","POST"])
def login():
 if request.method=="POST":
  u=os.environ.get("ADMIN_USERNAME","");h=os.environ.get("ADMIN_PASSWORD_HASH","")
  if u and h and hmac.compare_digest(request.form.get("username",""),u) and check_password_hash(h,request.form.get("password","")):
   session.clear();session["cnx_admin"]=True;session.permanent=True;return redirect("/admin")
  time.sleep(.6);flash("Incorrect username or password.")
 return render_template("login.html")
@app.post("/admin/logout")
@admin
def logout():session.clear();return redirect("/admin/login")
@app.get("/api/v1/customer/keys")
@customer_auth
def customer_keys(uid):
 try:
  with db() as c:
   with c.cursor(cursor_factory=RealDictCursor) as q:
    q.execute("SELECT id,name,key_prefix,status,requests_per_minute,daily_request_limit,expires_at,last_used_at,created_at FROM private.api_keys WHERE user_id=%s ORDER BY created_at DESC",(uid,))
    return jsonify(keys=[dict(x) for x in q.fetchall()])
 except Exception:app.logger.exception("customer keys");return jsonify(error="Database unavailable."),503
@app.post("/api/v1/customer/keys")
@customer_auth
def customer_create_key(uid):
 b=request.get_json(silent=True) or {};name=str(b.get("name","")).strip()[:80]
 if not name:return jsonify(error="Key name required."),400
 try:
  with db() as c:
   with c.cursor(cursor_factory=RealDictCursor) as q:
    if not has_active_subscription(q,uid):return jsonify(error="An active subscription is required to create API keys."),403
    q.execute("SELECT COUNT(*)::int n FROM private.api_keys WHERE user_id=%s AND status='active'",(uid,))
    if q.fetchone()["n"]>=5:return jsonify(error="Maximum 5 active keys per account."),409
    raw="cnx_"+secrets.token_urlsafe(32);digest=hashlib.sha256(raw.encode()).hexdigest()
    q.execute("""INSERT INTO private.api_keys(user_id,name,key_prefix,key_hash,status,requests_per_minute,daily_request_limit) VALUES(%s,%s,%s,%s,'active',60,1000) RETURNING id,name,key_prefix,status,requests_per_minute,daily_request_limit,expires_at,created_at""",(uid,name,raw[:12],digest))
    return jsonify(key=raw,api_key=dict(q.fetchone())),201
 except Exception:app.logger.exception("customer create key");return jsonify(error="Could not create API key."),503
@app.post("/api/v1/customer/keys/<key_id>/revoke")
@customer_auth
def customer_revoke_key(uid,key_id):
 try:
  with db() as c:
   with c.cursor() as q:q.execute("UPDATE private.api_keys SET status='revoked',updated_at=now() WHERE id=%s AND user_id=%s AND status='active'",(key_id,uid));n=q.rowcount
  return jsonify(success=True) if n else (jsonify(error="Active key not found."),404)
 except Exception:app.logger.exception("customer revoke");return jsonify(error="Database unavailable."),503
@app.get("/api/v1/customer/usage")
@customer_auth
def customer_usage(uid):
 try:
  with db() as c:
   with c.cursor(cursor_factory=RealDictCursor) as q:
    q.execute("""SELECT COUNT(*)::int total_requests,COUNT(*) FILTER(WHERE u.created_at>=date_trunc('day',now()))::int today_requests,COUNT(*) FILTER(WHERE u.http_status<400)::int successful_requests FROM private.api_usage u JOIN private.api_keys k ON k.id=u.api_key_id WHERE k.user_id=%s""",(uid,))
    row=dict(q.fetchone());row["success_rate"]=round(100*row["successful_requests"]/row["total_requests"],1) if row["total_requests"] else 0
    return jsonify(row)
 except Exception:app.logger.exception("customer usage");return jsonify(error="Usage unavailable."),503
@app.get("/api/v1/admin/keys")
@admin
def keys():
 try:
  with db() as c:
   with c.cursor(cursor_factory=RealDictCursor) as q:
    q.execute("SELECT id,name,key_prefix,status,requests_per_minute,daily_request_limit,expires_at,last_used_at,created_at FROM private.api_keys ORDER BY created_at DESC")
    return jsonify(keys=[dict(x) for x in q.fetchall()])
 except Exception:app.logger.exception("keys");return jsonify(error="Database unavailable. Configure SUPABASE_DB_URL."),503
@app.post("/api/v1/admin/keys")
@admin
def create_key():
 b=request.get_json(silent=True) or {};name=str(b.get("name","")).strip()[:80];rpm=b.get("requests_per_minute",10);daily=b.get("daily_request_limit");expiry=b.get("expires_at")
 if not name:return jsonify(error="Key name required."),400
 if not isinstance(rpm,int) or isinstance(rpm,bool) or not 1<=rpm<=10000:return jsonify(error="RPM must be 1–10000."),400
 if daily is not None and (not isinstance(daily,int) or isinstance(daily,bool) or daily<1):return jsonify(error="Daily limit must be positive or null."),400
 raw="cnx_"+secrets.token_urlsafe(32);digest=hashlib.sha256(raw.encode()).hexdigest()
 try:
  with db() as c:
   with c.cursor(cursor_factory=RealDictCursor) as q:
    q.execute("""INSERT INTO private.api_keys(name,key_prefix,key_hash,status,requests_per_minute,daily_request_limit,expires_at) VALUES(%s,%s,%s,'active',%s,%s,%s) RETURNING id,name,key_prefix,status,requests_per_minute,daily_request_limit,expires_at,created_at""",(name,raw[:12],digest,rpm,daily,expiry));row=dict(q.fetchone())
  return jsonify(key=raw,api_key=row),201
 except Exception:app.logger.exception("create key");return jsonify(error="Could not create key. Check database/schema."),503
@app.post("/api/v1/admin/keys/<key_id>/revoke")
@admin
def revoke(key_id):
 try:
  with db() as c:
   with c.cursor() as q:q.execute("UPDATE private.api_keys SET status='revoked',updated_at=now() WHERE id=%s AND status='active'",(key_id,));n=q.rowcount
  return (jsonify(success=True) if n else (jsonify(error="Active key not found."),404))
 except Exception:app.logger.exception("revoke");return jsonify(error="Database unavailable."),503
@app.get("/api/v1/admin/usage/summary")
@admin
def usage():
 try:
  with db() as c:
   with c.cursor(cursor_factory=RealDictCursor) as q:
    q.execute("""SELECT COUNT(*)::int total_requests,COUNT(*) FILTER(WHERE created_at>=date_trunc('day',now()))::int today_requests,COUNT(*) FILTER(WHERE http_status<400)::int successful_requests FROM private.api_usage""");s=dict(q.fetchone())
    q.execute("SELECT COUNT(*)::int n FROM private.api_keys WHERE status='active'");s["active_keys"]=q.fetchone()["n"]
  s["success_rate"]=round(100*s["successful_requests"]/s["total_requests"],1) if s["total_requests"] else 0;s["daily_limit"]=None;return jsonify(s)
 except Exception:app.logger.exception("usage");return jsonify(error="Database unavailable."),503
def log_use(k,status,ms=0,size=0):
 try:
  with db() as c:c.cursor().execute("INSERT INTO private.api_usage(api_key_id,endpoint,http_status,duration_ms,response_bytes) VALUES(%s,'/api/v1/download',%s,%s,%s)",(k,status,ms,size))
 except Exception:app.logger.exception("usage log")
def authorize():
 raw=request.headers.get("X-API-Key","")
 if not raw:return None,(jsonify(error="Missing X-API-Key header."),401)
 try:
  with db() as c:
   with c.cursor(cursor_factory=RealDictCursor) as q:
    q.execute("SELECT id,user_id,status,requests_per_minute,daily_request_limit,expires_at FROM private.api_keys WHERE key_hash=%s",(hashlib.sha256(raw.encode()).hexdigest(),));k=q.fetchone()
    if not k or k["status"]!="active":return None,(jsonify(error="Invalid or inactive API key."),401)
    if k["user_id"] and not has_active_subscription(q,k["user_id"]):return None,(jsonify(error="Subscription expired or inactive."),403)
    if k["expires_at"] and k["expires_at"]<=datetime.now(timezone.utc):return None,(jsonify(error="API key expired."),401)
    q.execute("SELECT COUNT(*)::int n FROM private.api_usage WHERE api_key_id=%s AND created_at>=now()-interval '1 minute'",(k["id"],))
    if q.fetchone()["n"]>=k["requests_per_minute"]:return None,(jsonify(error="Rate limit exceeded."),429)
    if k["daily_request_limit"] is not None:
     q.execute("SELECT COUNT(*)::int n FROM private.api_usage WHERE api_key_id=%s AND created_at>=date_trunc('day',now())",(k["id"],))
     if q.fetchone()["n"]>=k["daily_request_limit"]:return None,(jsonify(error="Daily limit exceeded."),429)
    q.execute("UPDATE private.api_keys SET last_used_at=now(),updated_at=now() WHERE id=%s",(k["id"],));return k,None
 except Exception:app.logger.exception("auth");return None,(jsonify(error="API authentication unavailable."),503)
@app.post("/api/v1/download")
def download():
 k,e=authorize()
 if e:return e
 t=time.monotonic();b=request.get_json(silent=True) or {};url=b.get("url")
 if not isinstance(url,str) or not valid_url(url):log_use(k["id"],400);return jsonify(error="Provide a valid public Instagram Reel/post/share URL."),400
 try:
  with tempfile.TemporaryDirectory(prefix="cnxreel_") as d:
   opts={"outtmpl":os.path.join(d,"video.%(ext)s"),"format":"best[ext=mp4]/best","merge_output_format":"mp4","max_filesize":MAX_FILE_SIZE,"noplaylist":True,"quiet":True,"no_warnings":True,"retries":2,"socket_timeout":20}
   encoded=os.environ.get("IG_COOKIES_B64","").strip()
   if encoded:
    cp=os.path.join(d,"cookies.txt");open(cp,"wb").write(__import__("base64").b64decode(encoded,validate=True));opts["cookiefile"]=cp
   with YoutubeDL(opts) as y: y.download([url])
   paths=[p for p in glob.glob(os.path.join(d,"video.*")) if os.path.isfile(p) and not p.endswith(".part")]
   if not paths:log_use(k["id"],422,int((time.monotonic()-t)*1000));return jsonify(error="No downloadable video found."),422
   p=max(paths,key=os.path.getsize);size=os.path.getsize(p)
   if size>MAX_FILE_SIZE:log_use(k["id"],413);return jsonify(error="Video exceeds 100 MB."),413
   data=BytesIO(open(p,"rb").read())
  data.seek(0);log_use(k["id"],200,int((time.monotonic()-t)*1000),size);return send_file(data,mimetype="video/mp4",as_attachment=True,download_name="instagram-reel.mp4")
 except DownloadError:log_use(k["id"],422,int((time.monotonic()-t)*1000));return jsonify(error="Instagram download failed or post is restricted."),422
 except Exception:app.logger.exception("download");log_use(k["id"],500);return jsonify(error="Download failed."),500
if __name__=="__main__":app.run(host="0.0.0.0",port=int(os.environ.get("PORT","5000")))
