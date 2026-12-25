import sqlite3
import json
import re
import os
import urllib.request
import urllib.parse
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

HOST = "0.0.0.0"
PORT = int(os.environ.get("PORT", 10000))
DB = "mouood.db"

def db():
    c = sqlite3.connect(DB, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c

def init_db():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS books(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT, content TEXT, created_at TEXT
        );
        """)

def save_book(title, content):
    with db() as c:
        c.execute("INSERT INTO books(title,content,created_at) VALUES(?,?,?)",
                  (title, content, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))

def get_books():
    with db() as c:
        return [dict(r) for r in c.execute("SELECT id,title,created_at FROM books ORDER BY id DESC LIMIT 50")]

def get_book(bid):
    with db() as c:
        row = c.execute("SELECT * FROM books WHERE id=?", (bid,)).fetchone()
        return dict(row) if row else None

def search_in_books(q):
    with db() as c:
        rows = c.execute("SELECT * FROM books WHERE content LIKE ? OR title LIKE ? ORDER BY id DESC LIMIT 5",
                         (f"%{q}%", f"%{q}%")).fetchall()
        return [dict(r) for r in rows]

def fetch_html(url, timeout=20):
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "fa-IR,fa;q=0.9,en;q=0.8",
        })
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", errors="ignore")
    except Exception as e:
        print("fetch error:", e)
        return ""

def clean_text(html):
    for tag in ["script", "style", "noscript", "nav", "footer", "header",
                "aside", "iframe", "form", "button", "input"]:
        html = re.sub(rf"<{tag}[^>]*>.*?</{tag}>", " ", html, flags=re.S | re.I)
    html = re.sub(r"<!--.*?-->", " ", html, flags=re.S)
    comment_block = re.compile(
        r'<(div|section|ol|ul|aside)[^>]*(id|class)="[^"]*'
        r'(comment|comments|comment-list|comment-form|reply|respond|discussion|'
        r'related|sidebar|widget|share|social|breadcrumb|menu|nav)'
        r'[^"]*"[^>]*>.*?</\1>',
        flags=re.S | re.I)
    for _ in range(5):
        new_html = comment_block.sub(" ", html)
        if new_html == html: break
        html = new_html
    m = re.search(r'<(article|main)[^>]*>(.*?)</\1>', html, flags=re.S | re.I)
    if m:
        html = m.group(2)
    html = re.sub(r"<li[^>]*>", "• ", html, flags=re.I)
    html = re.sub(r"</(p|div|li|h1|h2|h3|h4|br|tr)[^>]*>", "\n", html, flags=re.I)
    html = re.sub(r"<br[^>]*>", "\n", html, flags=re.I)
    html = re.sub(r"<[^>]+>", " ", html)
    html = re.sub(r"[ \t]+", " ", html)
    html = re.sub(r"\n\s*\n+", "\n", html)
    return html.strip()

JUNK = re.compile(
    r"(کپی برداری|حرام|ورود به|ثبت نام|عضویت|دسته بندی|برچسب|اشتراک|مطالب مرتبط|"
    r"دیدگاه|کامنت|نظر بدهید|نظر شما|نام شما|ایمیل|وب‌سایت|پاسخ به|لغو پاسخ|"
    r"قبلی|بعدی|صفحه اصلی|تماس با ما|درباره ما|کپی‌رایت|همه حقوق|"
    r"تلگرام|اینستاگرام|آپارات|یوتیوب|واتساپ|ایتا|روبیکا|"
    r"جستجو|منوی اصلی|همیار به صورت اختصاصی|اختصاصی نوشته شده|متعلق به|"
    r"درج دیدگاه|دیدگاهتان|ارسال دیدگاه)"
)

def is_junk_line(line):
    line = line.strip()
    if len(line) < 4: return True
    if JUNK.search(line): return True
    if re.fullmatch(r"[\d۰-۹\s:\-/]+", line): return True
    return False

def extract_questions(text):
    lines = text.split("\n")
    qs, cur = [], []
    for line in lines:
        line = line.strip()
        if not line or is_junk_line(line): continue
        if re.match(r"^[\d۰-۹]+[\.\)\-]\s*", line) or "؟" in line or "?" in line:
            if cur: qs.append(" ".join(cur)); cur = []
            cur.append(line)
        elif re.match(r"^[آ-یA-Da-d][\.\)\-]\s*", line):
            cur.append(line)
        else:
            if cur and len(line) < 200:
                cur.append(line)
    if cur: qs.append(" ".join(cur))
    result = [q for q in qs if len(q) > 20 and (
        "؟" in q or "?" in q or any(o in q for o in ["الف)","ب)","ج)","د)","A)","B)","C)","D)"])
    )]
    return "\n\n".join(result[:20])

def search_hamyar(q):
    queries = [q, q + " گام به گام", q + " جزوه", q + " سوالات", q + " جواب فعالیت"]
    for qv in queries:
        url = "https://hamyar.me/?s=" + urllib.parse.quote(qv)
        html = fetch_html(url)
        if not html: continue
        links = re.findall(r'href="(https://hamyar\.me/[^"#?]+)"', html)
        uniq, seen = [], set()
        for l in links:
            if l in seen or "/category/" in l or "/tag/" in l: continue
            seen.add(l); uniq.append(l)
        for l in uniq[:3]:
            page = fetch_html(l)
            if not page: continue
            text = clean_text(page)
            qs = extract_questions(text)
            if qs: return {"title": l, "content": qs}
            if len(text) > 200: return {"title": l, "content": text[:1500]}
    return None

def search_paderes(q):
    try:
        url = "https://paderes.ir/?s=" + urllib.parse.quote(q)
        html = fetch_html(url)
        if not html: return None
        links = re.findall(r'href="(https://paderes\.ir/[^"#?]+)"', html)
        uniq, seen = [], set()
        for l in links:
            if l in seen or "/category/" in l: continue
            seen.add(l); uniq.append(l)
        for l in uniq[:2]:
            page = fetch_html(l)
            if not page: continue
            text = clean_text(page)
            qs = extract_questions(text)
            if qs: return {"title": l, "content": qs}
            if len(text) > 200: return {"title": l, "content": text[:1500]}
    except: pass
    return None

HTML = """<!doctype html>
<html lang="fa" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>موعود دانا</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#0b1f1a;color:#e9fff5;font-family:tahoma;padding:16px;padding-bottom:120px}
header{background:linear-gradient(135deg,#065f46,#0e8f68);padding:20px;border-radius:20px;border:1px solid #d6ad52;text-align:center}
h1{margin:0;color:#f4d17c;font-size:22px}
.card{background:#0d2922;border:1px solid #b68b3c;border-radius:16px;padding:16px;margin-bottom:14px}
input,textarea{width:100%;padding:10px;margin:5px 0;border-radius:10px;border:1px solid #3b6b58;background:#061a15;color:#fff;font:14px tahoma}
button{background:linear-gradient(135deg,#d6ad52,#f4d17c);color:#10251c;border:0;border-radius:10px;padding:10px 14px;font-weight:bold;cursor:pointer;margin:3px}
.btn-green{background:#27ae60;color:#fff}
.btn-blue{background:#2980b9;color:#fff}
.out{padding:12px;background:#061a15;border-radius:10px;margin-top:8px;white-space:pre-wrap;line-height:1.9;min-height:40px}
.item{padding:10px;margin:6px 0;background:#123a2f;border-radius:10px;border-right:4px solid #d6ad52;cursor:pointer}
.empty{text-align:center;color:#9bc9b5;padding:20px}
.sources{position:fixed;bottom:0;right:0;left:0;background:#0d2922;border-top:2px solid #d6ad52;padding:10px;display:flex;justify-content:space-around;flex-wrap:wrap;gap:6px;z-index:100}
.sources a{color:#f4d17c;text-decoration:none;font-size:12px;padding:6px 10px;border-radius:8px;background:#061a15;border:1px solid #3b6b58}
</style>
</head>
<body>
<header>
<h1>✦ موعود دانا ✦</h1>
<small>جستجو در منابع درسی</small>
</header>

<div class="card">
<h3>🔍 عنوان کتاب یا درس</h3>
<input id="q" placeholder="مثلاً: علوم هفتم فصل ۱">
<button class="btn-green" onclick="getFromHamyar()">همیار</button>
<button class="btn-blue" onclick="getFromPaderes()">پادرس</button>
<button class="btn-blue" onclick="searchLocal()">کتاب‌های ذخیره‌شده</button>
<div id="out" class="out">آماده...</div>
</div>

<div class="card">
<h3>📚 کتاب‌های ذخیره‌شده</h3>
<div id="books">...</div>
</div>

<div class="card">
<h3>➕ ذخیره کتاب جدید</h3>
<input id="bTitle" placeholder="عنوان کتاب/درس">
<textarea id="bContent" placeholder="متن کامل کتاب یا سوالات..."></textarea>
<button class="btn-green" onclick="saveBook()">ذخیره</button>
</div>

<div class="sources">
<a href="https://hamyar.me/" target="_blank">📚 همیار</a>
<a href="https://paderes.ir/" target="_blank">📝 پادرس</a>
<a href="https://faradars.org/" target="_blank">🎓 فرادرس</a>
<a href="https://www.filimo.com/section/school" target="_blank">🎬 فیلیمو مدرسه</a>
</div>

<script>
const $=id=>document.getElementById(id);
async function getFromHamyar(){
  const q=$('q').value.trim(); if(!q) return;
  $('out').textContent='در حال جستجو در همیار...';
  const r=await fetch('/api/hamyar?q='+encodeURIComponent(q));
  const d=await r.json();
  $('out').textContent=d.result || 'نتیجه‌ای پیدا نشد';
}
async function getFromPaderes(){
  const q=$('q').value.trim(); if(!q) return;
  $('out').textContent='در حال جستجو در پادرس...';
  const r=await fetch('/api/paderes?q='+encodeURIComponent(q));
  const d=await r.json();
  $('out').textContent=d.result || 'نتیجه‌ای پیدا نشد';
}
async function searchLocal(){
  const q=$('q').value.trim(); if(!q) return;
  $('out').textContent='در حال جستجو...';
  const r=await fetch('/api/search?q='+encodeURIComponent(q));
  const data=await r.json();
  if(!data.length){ $('out').textContent='در کتاب‌های ذخیره‌شده پیدا نشد'; return; }
  $('out').textContent=data.map(b=>`📖 ${b.title}\n\n${b.content}`).join('\n\n---\n\n');
}
async function loadBooks(){
  const r=await fetch('/api/books');
  const data=await r.json();
  const box=$('books');
  if(!data.length){ box.innerHTML='<div class="empty">هنوز کتابی ذخیره نشده</div>'; return; }
  box.innerHTML=data.map(b=>`<div class="item" onclick="showBook(${b.id})">📚 ${b.title} <small>(${b.created_at})</small></div>`).join('');
}
async function showBook(id){
  const r=await fetch('/api/book?id='+id);
  const b=await r.json();
  $('out').textContent=`📚 ${b.title}\n\n${b.content}`;
}
async function saveBook(){
  const t=$('bTitle').value.trim(), c=$('bContent').value.trim();
  if(!t||!c){ alert('عنوان و متن را پر کن'); return; }
  await fetch('/api/books',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:t,content:c})});
  $('bTitle').value=''; $('bContent').value='';
  alert('ذخیره شد'); loadBooks();
}
loadBooks();
</script>
</body>
</html>"""

class H(BaseHTTPRequestHandler):
    def _j(self, d, st=200):
        b = json.dumps(d, ensure_ascii=False).encode()
        self.send_response(st); self.send_header("Content-Type","application/json; charset=utf-8"); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        p = urlparse(self.path).path
        qs = urllib.parse.parse_qs(urlparse(self.path).query)
        if p == "/":
            b = HTML.encode("utf-8")
            self.send_response(200); self.send_header("Content-Type","text/html; charset=utf-8"); self.end_headers(); self.wfile.write(b)
        elif p == "/api/books": return self._j(get_books())
        elif p == "/api/book": return self._j(get_book(qs.get("id",["0"])[0]))
        elif p == "/api/search": return self._j(search_in_books(qs.get("q",[""])[0]))
        elif p == "/api/hamyar":
            q = qs.get("q",[""])[0]
            res = search_hamyar(q)
            self._j({"result": f"📚 {res['title']}\n\n{res['content']}" if res else "در همیار پیدا نشد."})
        elif p == "/api/paderes":
            q = qs.get("q",[""])[0]
            res = search_paderes(q)
            self._j({"result": f"📝 {res['title']}\n\n{res['content']}" if res else "در پادرس پیدا نشد."})
        else: self.send_error(404)
    def do_POST(self):
        p = urlparse(self.path).path
        ln = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(ln) or b"{}")
        try:
            if p == "/api/books":
                save_book(body["title"], body["content"]); self._j({"ok": True})
            else: self.send_error(404)
        except Exception as e:
            self._j({"error": str(e)}, 500)
    def log_message(self, *a): pass

if __name__ == "__main__":
    init_db()
    srv = ThreadingHTTPServer((HOST, PORT), H)
    print("RUN on port", PORT)
    srv.serve_forever()
  
