"""Pull real Cardano mainnet governance + staking data from Koios (public, no key)
and write data/mainnet.js for the simulator.

    python tools/fetch_data.py

Everything in the demo is computed from this file; re-run to refresh.
"""
import json, os, sys, time, urllib.request, urllib.error

K = "https://api.koios.rest/api/v1"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "mainnet.js")
FIRST_EPOCH = 507  # first Conway governance action on mainnet


def call(path, body=None, tries=6):
    url = f"{K}/{path}"
    data = json.dumps(body).encode() if body is not None else None
    headers = {"accept": "application/json", "user-agent": "gov-incentives-sim"}
    if data:
        headers["content-type"] = "application/json"
    for i in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            wait = 2 + i * 3
            print(f"  retry {path[:60]} ({e}) in {wait}s", file=sys.stderr)
            time.sleep(wait)
    raise SystemExit(f"failed: {path}")


def paged(path, body=None, page=1000):
    out, off = [], 0
    sep = "&" if "?" in path else "?"
    while True:
        rows = call(f"{path}{sep}offset={off}&limit={page}", body)
        out += rows
        if len(rows) < page:
            return out
        off += page
        time.sleep(0.15)


def main():
    tip = call("tip")[0]
    cur = tip["epoch_no"]
    last = cur - 1  # last completed epoch
    print("tip epoch", cur)

    params = call(f"epoch_params?_epoch_no={cur}")[0]
    P = {
        "a0": params["influence"], "rho": params["monetary_expand_rate"],
        "tau": params["treasury_growth_rate"], "k": params["optimal_pool_count"],
        "minPoolCost": int(params["min_pool_cost"]) / 1e6,
        "drepDeposit": int(params["drep_deposit"]) / 1e6,
        "drepActivity": params["drep_activity"],
        "govActionLifetime": params["gov_action_lifetime"],
        "govActionDeposit": int(params["gov_action_deposit"]) / 1e6,
        "dvtTreasuryWithdrawal": params.get("dvt_treasury_withdrawal"),
        "minFeeA": params["min_fee_a"], "minFeeB": params["min_fee_b"],
    }

    print("epoch history")
    totals = {r["epoch_no"]: r for r in paged("totals?select=epoch_no,treasury,supply,reserves,circulation")}
    info = {r["epoch_no"]: r for r in paged("epoch_info?select=epoch_no,fees,blk_count,active_stake,start_time")}
    epochs = []
    for e in range(FIRST_EPOCH, cur + 1):
        t, i = totals.get(e), info.get(e)
        if not t or not i:
            continue
        epochs.append({
            "e": e, "start": i["start_time"],
            "reserves": round(int(t["reserves"]) / 1e6), "supply": round(int(t["supply"]) / 1e6),
            "treasury": round(int(t["treasury"]) / 1e6),
            "active": round(int(i["active_stake"] or 0) / 1e6),
            "fees": round(int(i["fees"] or 0) / 1e6), "blocks": i["blk_count"],
        })

    print("proposals")
    props = paged("proposal_list")
    props.sort(key=lambda p: (p["block_time"], p["proposal_index"]))
    actions, aidx = [], {}
    for p in props:
        mj = p.get("meta_json") or {}
        title = None
        if isinstance(mj, dict):
            title = ((mj.get("body") or {}).get("title")) if isinstance(mj.get("body"), dict) else None
        if isinstance(title, dict):
            title = title.get("@value")
        wd = sum(int(w["amount"]) for w in (p.get("withdrawal") or [])) / 1e6
        ends = [x for x in (p["ratified_epoch"], p["dropped_epoch"], p["expired_epoch"]) if x is not None]
        outcome = ("enacted" if p["enacted_epoch"] is not None else "ratified" if p["ratified_epoch"] is not None
                   else "expired" if p["expired_epoch"] is not None else "dropped" if p["dropped_epoch"] is not None
                   else "open")
        aidx[p["proposal_id"]] = len(actions)
        actions.append({
            "id": p["proposal_id"], "type": p["proposal_type"],
            "title": (title or "").strip()[:140] or None,
            "proposed": p["proposed_epoch"], "expiration": p["expiration"],
            "end": min(ends) if ends else None, "outcome": outcome,
            "withdrawal": round(wd) or None, "votes": [], "cc": [],
        })

    print("votes")
    votes = paged("vote_list?select=voter_role,voter_id,proposal_id,epoch_no,block_time,vote&order=block_time.asc")
    print(" ", len(votes), "vote rows")
    dreps, didx, ccs, cidx = [], {}, [], {}
    latest = {}
    for v in votes:  # ascending: later rows overwrite earlier (re-votes)
        if v["proposal_id"] in aidx and v["voter_role"] in ("DRep", "ConstitutionalCommittee"):
            latest[(v["voter_role"], v["voter_id"], v["proposal_id"])] = v
    VC = {"Yes": "Y", "No": "N", "Abstain": "A"}
    for (role, vid, pid), v in latest.items():
        a = actions[aidx[pid]]
        if role == "DRep":
            if vid not in didx:
                didx[vid] = len(dreps); dreps.append({"id": vid, "name": None})
            a["votes"].append([didx[vid], VC[v["vote"]], v["epoch_no"]])
        else:
            if vid not in cidx:
                cidx[vid] = len(ccs); ccs.append({"id": vid})
            a["cc"].append([cidx[vid], VC[v["vote"]], v["epoch_no"]])

    print("voting power snapshots")
    power = {}
    for e in range(FIRST_EPOCH, last + 1):
        rows = paged(f"drep_voting_power_history?_epoch_no={e}&select=drep_id,amount")
        snap = {}
        for r in rows:
            did = r["drep_id"]
            if did.startswith("drep_always"):
                snap[did] = round(int(r["amount"]) / 1e6)
                continue
            amt = round(int(r["amount"]) / 1e6)
            if amt < 1:
                continue
            if did not in didx:
                didx[did] = len(dreps); dreps.append({"id": did, "name": None})
            snap[didx[did]] = amt
        if snap:
            power[e] = snap
        if e % 20 == 0:
            print("  epoch", e, len(snap))
        time.sleep(0.1)

    print("drep names")
    ids = [d["id"] for d in dreps]
    for i in range(0, len(ids), 50):
        try:
            rows = call("drep_metadata", {"_drep_ids": ids[i:i + 50]})
        except SystemExit:
            continue
        for r in rows:
            mj = r.get("meta_json") or {}
            body = mj.get("body") if isinstance(mj, dict) else None
            name = body.get("givenName") if isinstance(body, dict) else None
            if isinstance(name, dict):
                name = name.get("@value")
            if isinstance(name, str) and name.strip():
                dreps[didx[r["drep_id"]]]["name"] = name.strip()[:48]
        time.sleep(0.15)

    print("committee names")
    import cc_names
    cc_names.cc_names(ccs)
    committee = call("committee_info")
    seats = len((committee[0] or {}).get("members") or []) if committee else 7

    data = {
        "fetchedAt": int(time.time()), "tipEpoch": cur, "lastEpoch": last, "params": P,
        "committeeSeats": seats, "epochs": epochs, "actions": actions,
        "dreps": dreps, "cc": ccs, "power": power,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("window.MAINNET = ")
        json.dump(data, f, separators=(",", ":"), ensure_ascii=False)
        f.write(";\n")
    print("wrote", OUT, os.path.getsize(OUT) // 1024, "KB",
          f"| {len(actions)} actions, {len(dreps)} dreps, {len(power)} power snapshots")


if __name__ == "__main__":
    main()
