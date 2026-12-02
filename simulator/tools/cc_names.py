"""Look up Constitutional Committee member names from the rationale documents
attached to their votes, and record who currently holds a seat.
Patches data/mainnet.js in place:  python tools/cc_names.py
"""
import json, os, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fetch_data import call, paged, OUT

GATEWAYS = ["https://ipfs.blockfrost.dev/ipfs/", "https://ipfs.io/ipfs/", "https://gateway.pinata.cloud/ipfs/", "https://dweb.link/ipfs/"]

def fetch_doc(url):
    if url.startswith("ipfs://"): urls = [g + url[7:] for g in GATEWAYS]
    elif url.startswith("https://"): urls = [url] + ([g + url.split("/ipfs/", 1)[1] for g in GATEWAYS] if "/ipfs/" in url else [])
    else: urls = []
    for u in urls:
        try:
            req = urllib.request.Request(u, headers={"user-agent": "gov-incentives-sim"})
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.loads(r.read(400_000).decode("utf-8", "replace"))
        except Exception:
            continue
    return None

def author(doc):
    for a in (doc or {}).get("authors") or []:
        n = a.get("name") if isinstance(a, dict) else None
        if isinstance(n, dict): n = n.get("@value")
        if isinstance(n, str) and n.strip(): return n.strip()[:60]
    return None

def cc_names(ccs):
    rows = paged("vote_list?voter_role=eq.ConstitutionalCommittee&select=voter_id,meta_url,block_time&order=block_time.desc")
    urls = {}
    for r in rows:
        if r.get("meta_url"): urls.setdefault(r["voter_id"], []).append(r["meta_url"])
    for c in ccs:
        for u in urls.get(c["id"], [])[:4]:
            n = author(fetch_doc(u))
            if n: c["name"] = n; break
        print(" ", c["id"][:22], "->", c.get("name"))
    info = call("committee_info")
    cur = {m["cc_hot_id"]: m for m in ((info[0] or {}).get("members") or [])} if info else {}
    for c in ccs:
        m = cur.get(c["id"])
        c["seated"] = bool(m) and m.get("status") == "authorized"
        if m: c["expires"] = m.get("expiration_epoch")
    return ccs

if __name__ == "__main__":
    raw = open(OUT, encoding="utf-8").read()
    data = json.loads(raw[len("window.MAINNET = "):].rstrip().rstrip(";"))
    cc_names(data["cc"])
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("window.MAINNET = "); json.dump(data, f, separators=(",", ":"), ensure_ascii=False); f.write(";\n")
    print("patched", OUT)
