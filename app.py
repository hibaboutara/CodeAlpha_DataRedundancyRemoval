"""
CodeAlpha Internship - Task 1: Data Redundancy Removal System
Author: CodeAlpha Intern
Description: Identifies and classifies data as redundant or false positive,
             prevents duplicate data, and appends only unique verified entries.
"""

from flask import Flask, request, jsonify, render_template_string
import sqlite3
import hashlib
import json
from datetime import datetime
from difflib import SequenceMatcher

app = Flask(__name__)
DB_PATH = "database.db"

# ──────────────────────────────────────────────
# DATABASE SETUP
# ──────────────────────────────────────────────

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS records (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT NOT NULL,
            email       TEXT NOT NULL,
            data        TEXT,
            hash        TEXT UNIQUE NOT NULL,
            created_at  TEXT NOT NULL
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS rejected_records (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            name            TEXT,
            email           TEXT,
            data            TEXT,
            reason          TEXT,
            similarity      REAL,
            duplicate_of    INTEGER,
            rejected_at     TEXT
        )
    """)
    conn.commit()
    conn.close()

# ──────────────────────────────────────────────
# CORE LOGIC
# ──────────────────────────────────────────────

def compute_hash(name: str, email: str, data: str) -> str:
    """Exact-match fingerprint."""
    raw = f"{name.strip().lower()}|{email.strip().lower()}|{data.strip().lower()}"
    return hashlib.sha256(raw.encode()).hexdigest()

def similarity_ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()

def classify_record(name: str, email: str, data: str):
    """
    Returns:
        status  : 'unique' | 'exact_duplicate' | 'near_duplicate' | 'false_positive'
        score   : similarity score (0-1)
        dup_id  : id of the similar record if found
    """
    h = compute_hash(name, email, data)
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    # 1 — Exact hash match → definite duplicate
    c.execute("SELECT id FROM records WHERE hash = ?", (h,))
    row = c.fetchone()
    if row:
        conn.close()
        return "exact_duplicate", 1.0, row[0], h

    # 2 — Near-duplicate: same email, different content
    c.execute("SELECT id, name, data FROM records WHERE email = ?", (email.strip().lower(),))
    rows = c.fetchall()
    conn.close()

    for rec_id, rec_name, rec_data in rows:
        name_sim  = similarity_ratio(name, rec_name)
        data_sim  = similarity_ratio(data, rec_data or "")
        combined  = (name_sim + data_sim) / 2
        if combined >= 0.85:
            return "near_duplicate", round(combined, 3), rec_id, h
        if combined >= 0.60:
            # Suspicious but not conclusive → false positive
            return "false_positive", round(combined, 3), rec_id, h

    return "unique", 0.0, None, h

def add_record(name: str, email: str, data: str):
    status, score, dup_id, h = classify_record(name, email, data)
    now = datetime.utcnow().isoformat()
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    if status == "unique":
        c.execute(
            "INSERT INTO records (name, email, data, hash, created_at) VALUES (?,?,?,?,?)",
            (name.strip(), email.strip().lower(), data.strip(), h, now)
        )
        new_id = c.lastrowid
        conn.commit()
        conn.close()
        return {"status": "added", "id": new_id, "message": "Record is unique and has been saved."}

    # Rejected
    reason_map = {
        "exact_duplicate": "Exact duplicate detected via hash fingerprint.",
        "near_duplicate":  f"Near-duplicate detected (similarity {score*100:.1f}%).",
        "false_positive":  f"Flagged as possible false positive (similarity {score*100:.1f}%). Manual review recommended.",
    }
    c.execute(
        """INSERT INTO rejected_records (name, email, data, reason, similarity, duplicate_of, rejected_at)
           VALUES (?,?,?,?,?,?,?)""",
        (name.strip(), email.strip().lower(), data.strip(), reason_map[status], score, dup_id, now)
    )
    conn.commit()
    conn.close()
    return {
        "status": status,
        "similarity": score,
        "duplicate_of": dup_id,
        "message": reason_map[status]
    }

# ──────────────────────────────────────────────
# ROUTES
# ──────────────────────────────────────────────

@app.route("/")
def index():
    return render_template_string(DASHBOARD_HTML)

@app.route("/api/add", methods=["POST"])
def api_add():
    body = request.get_json(force=True)
    name  = body.get("name", "").strip()
    email = body.get("email", "").strip()
    data  = body.get("data", "").strip()
    if not name or not email:
        return jsonify({"error": "name and email are required"}), 400
    result = add_record(name, email, data)
    return jsonify(result)

@app.route("/api/records")
def api_records():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM records ORDER BY id DESC").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])

@app.route("/api/rejected")
def api_rejected():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM rejected_records ORDER BY id DESC").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])

@app.route("/api/stats")
def api_stats():
    conn = sqlite3.connect(DB_PATH)
    total    = conn.execute("SELECT COUNT(*) FROM records").fetchone()[0]
    rejected = conn.execute("SELECT COUNT(*) FROM rejected_records").fetchone()[0]
    exact    = conn.execute("SELECT COUNT(*) FROM rejected_records WHERE reason LIKE 'Exact%'").fetchone()[0]
    near     = conn.execute("SELECT COUNT(*) FROM rejected_records WHERE reason LIKE 'Near%'").fetchone()[0]
    fp       = conn.execute("SELECT COUNT(*) FROM rejected_records WHERE reason LIKE 'Flagged%'").fetchone()[0]
    conn.close()
    return jsonify({
        "unique_records": total,
        "rejected_total": rejected,
        "exact_duplicates": exact,
        "near_duplicates": near,
        "false_positives": fp
    })

# ──────────────────────────────────────────────
# EMBEDDED DASHBOARD
# ──────────────────────────────────────────────

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Data Redundancy Removal System</title>
<style>
  @import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;700&family=Syne:wght@400;700;800&display=swap');
  :root{--bg:#0a0c10;--surface:#12151c;--border:#1e2330;--accent:#00e5ff;--warn:#ff6b35;--ok:#39ff7e;--text:#e2e8f0;--muted:#64748b}
  *{margin:0;padding:0;box-sizing:border-box}
  body{background:var(--bg);color:var(--text);font-family:'Syne',sans-serif;min-height:100vh;padding:2rem}
  h1{font-size:2rem;font-weight:800;letter-spacing:-.03em;color:var(--accent);margin-bottom:.25rem}
  .sub{color:var(--muted);font-family:'JetBrains Mono',monospace;font-size:.75rem;margin-bottom:2rem}
  .grid{display:grid;grid-template-columns:1fr 1fr;gap:1.5rem;margin-bottom:2rem}
  .card{background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:1.5rem}
  .card h2{font-size:.85rem;text-transform:uppercase;letter-spacing:.1em;color:var(--muted);margin-bottom:1rem}
  label{display:block;font-size:.8rem;color:var(--muted);margin-bottom:.35rem;font-family:'JetBrains Mono',monospace}
  input,textarea{width:100%;background:#0d1017;border:1px solid var(--border);border-radius:8px;padding:.65rem .9rem;color:var(--text);font-family:'JetBrains Mono',monospace;font-size:.85rem;margin-bottom:1rem;outline:none;transition:border .2s}
  input:focus,textarea:focus{border-color:var(--accent)}
  textarea{resize:vertical;min-height:80px}
  button{background:var(--accent);color:#000;border:none;border-radius:8px;padding:.7rem 1.5rem;font-family:'Syne',sans-serif;font-weight:700;font-size:.9rem;cursor:pointer;transition:opacity .2s;width:100%}
  button:hover{opacity:.85}
  .result{margin-top:1rem;padding:1rem;border-radius:8px;font-family:'JetBrains Mono',monospace;font-size:.8rem;display:none}
  .result.ok{background:#0d2e1a;border:1px solid var(--ok);color:var(--ok)}
  .result.err{background:#2e1a0d;border:1px solid var(--warn);color:var(--warn)}
  .stats{display:grid;grid-template-columns:repeat(3,1fr);gap:1rem;margin-bottom:2rem}
  .stat{background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:1.2rem;text-align:center}
  .stat .num{font-size:2rem;font-weight:800;color:var(--accent)}
  .stat .lbl{font-size:.7rem;color:var(--muted);text-transform:uppercase;letter-spacing:.08em;margin-top:.25rem}
  table{width:100%;border-collapse:collapse;font-family:'JetBrains Mono',monospace;font-size:.75rem}
  th{color:var(--muted);text-align:left;padding:.6rem .8rem;border-bottom:1px solid var(--border);text-transform:uppercase;letter-spacing:.08em}
  td{padding:.6rem .8rem;border-bottom:1px solid var(--border);color:var(--text)}
  .badge{display:inline-block;padding:.2rem .6rem;border-radius:20px;font-size:.65rem;font-weight:700}
  .badge.ok{background:#0d2e1a;color:var(--ok)}
  .badge.warn{background:#2e1a0d;color:var(--warn)}
  .badge.info{background:#0d1e2e;color:var(--accent)}
  @media(max-width:700px){.grid,.stats{grid-template-columns:1fr}}
</style>
</head>
<body>
<h1>⬡ Data Redundancy Removal</h1>
<p class="sub">// CodeAlpha Task 1 — Duplicate classification & prevention engine</p>

<div class="stats" id="stats">
  <div class="stat"><div class="num" id="s-unique">—</div><div class="lbl">Unique Records</div></div>
  <div class="stat"><div class="num" id="s-rejected" style="color:var(--warn)">—</div><div class="lbl">Rejected</div></div>
  <div class="stat"><div class="num" id="s-fp" style="color:#f0c040">—</div><div class="lbl">False Positives</div></div>
</div>

<div class="grid">
  <div class="card">
    <h2>Submit Record</h2>
    <label>Full Name</label>
    <input id="f-name" placeholder="John Doe">
    <label>Email Address</label>
    <input id="f-email" type="email" placeholder="john@example.com">
    <label>Data / Notes</label>
    <textarea id="f-data" placeholder="Any additional information..."></textarea>
    <button onclick="submitRecord()">Validate & Submit →</button>
    <div class="result" id="result"></div>
  </div>
  <div class="card">
    <h2>Classification Engine</h2>
    <p style="font-family:'JetBrains Mono',monospace;font-size:.78rem;line-height:1.8;color:var(--muted)">
      <span style="color:var(--ok)">● UNIQUE</span> — No match found. Record added.<br>
      <span style="color:var(--warn)">● EXACT DUPLICATE</span> — SHA-256 hash collision.<br>
      <span style="color:#f0c040">● NEAR DUPLICATE</span> — Similarity ≥ 85%.<br>
      <span style="color:var(--accent)">● FALSE POSITIVE</span> — Similarity 60–85%. Flagged for review.<br><br>
      All incoming data is hashed and compared against existing records using both exact fingerprinting and fuzzy string matching. Only verified unique entries are persisted.
    </p>
  </div>
</div>

<div class="card" style="margin-bottom:1.5rem">
  <h2>Accepted Records (Unique)</h2>
  <div style="overflow-x:auto"><table id="tbl-records"><thead><tr><th>ID</th><th>Name</th><th>Email</th><th>Data</th><th>Added</th></tr></thead><tbody></tbody></table></div>
</div>
<div class="card">
  <h2>Rejected Records Log</h2>
  <div style="overflow-x:auto"><table id="tbl-rejected"><thead><tr><th>Name</th><th>Email</th><th>Status</th><th>Similarity</th><th>Reason</th></tr></thead><tbody></tbody></table></div>
</div>

<script>
async function loadStats(){
  const r=await fetch('/api/stats');const d=await r.json();
  document.getElementById('s-unique').textContent=d.unique_records;
  document.getElementById('s-rejected').textContent=d.rejected_total;
  document.getElementById('s-fp').textContent=d.false_positives;
}
async function loadRecords(){
  const r=await fetch('/api/records');const rows=await r.json();
  const tb=document.querySelector('#tbl-records tbody');
  tb.innerHTML=rows.map(x=>`<tr><td>${x.id}</td><td>${x.name}</td><td>${x.email}</td><td>${x.data||'—'}</td><td>${x.created_at.slice(0,19)}</td></tr>`).join('');
}
async function loadRejected(){
  const r=await fetch('/api/rejected');const rows=await r.json();
  const tb=document.querySelector('#tbl-rejected tbody');
  const badge=s=>s.includes('Exact')?'warn':s.includes('Near')?'warn':'info';
  const label=s=>s.includes('Exact')?'EXACT DUP':s.includes('Near')?'NEAR DUP':'FALSE POS';
  tb.innerHTML=rows.map(x=>`<tr><td>${x.name}</td><td>${x.email}</td><td><span class="badge ${badge(x.reason)}">${label(x.reason)}</span></td><td>${(x.similarity*100).toFixed(1)}%</td><td style="max-width:260px;white-space:normal">${x.reason}</td></tr>`).join('');
}
async function submitRecord(){
  const name=document.getElementById('f-name').value;
  const email=document.getElementById('f-email').value;
  const data=document.getElementById('f-data').value;
  const res=document.getElementById('result');
  const r=await fetch('/api/add',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name,email,data})});
  const d=await r.json();
  res.style.display='block';
  if(d.status==='added'){res.className='result ok';res.textContent='✓ '+d.message;}
  else{res.className='result err';res.textContent='✗ ['+d.status.toUpperCase()+'] '+d.message;}
  loadStats();loadRecords();loadRejected();
}
loadStats();loadRecords();loadRejected();
</script>
</body>
</html>"""

if __name__ == "__main__":
    init_db()
    print("Starting Data Redundancy Removal System on http://localhost:5000")
    app.run(debug=True, host="0.0.0.0", port=5000)
