#!/usr/bin/env python3
"""Liga Portugal 2: a ESPN não tem esta competição, por isso vai-se buscar a outras fontes.
1.ª fonte: TheSportsDB (API pública). 2.ª fonte (se a 1.ª vier vazia): Sofascore.
Guarda data/por.2.json (jogos, no mesmo formato dos outros) e data/tabela_por.2.json
(classificação calculada a partir dos resultados). Nunca falha o trabalho inteiro."""
import json, os, re, sys, time, datetime, urllib.request

UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
TSDB = "https://www.thesportsdb.com/api/v1/json/3/"
TSDB_ID = 4662            # Portuguese LigaPro / Liga Portugal 2
SOFA = "https://api.sofascore.com/api/v1/unique-tournament/239/"
ROUNDS = 34
OUT = "data/por.2.json"
TAB = "data/tabela_por.2.json"

def get(url, hdr=None):
    for i in range(2):
        try:
            h = {"User-Agent": UA, "Accept": "application/json, */*", "Accept-Language": "pt-PT,pt;q=0.9"}
            h.update(hdr or {})
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=25) as r:
                return json.load(r)
        except Exception as e:
            err = str(e)
            time.sleep(1.5)
    print("  falhou:", url.split("?")[0][-60:], err[:60], flush=True)
    return None

def season():
    t = datetime.date.today()
    y = t.year if t.month >= 7 else t.year - 1
    return f"{y}-{y+1}"

def ev(eid, iso, state, detail, h, a, hs, as_, venue, rd):
    def team(t, ha, sc):
        return {"homeAway": ha, "score": "" if sc is None else str(sc),
                "team": {"id": str(t[0]), "displayName": t[1], "shortDisplayName": t[1], "logo": t[2] or ""}}
    return {"id": eid, "date": iso, "rd": rd,
            "status": {"type": {"state": state, "shortDetail": detail}},
            "competitions": [{"competitors": [team(h, "home", hs), team(a, "away", as_)],
                              "venue": {"fullName": venue or None, "address": {"city": None}}, "details": []}]}

# ---------- TheSportsDB ----------
POST = {"match finished", "ft", "aet", "pen", "finished", "after pen", "aot"}
NOSTART = {"not started", "ns", "tbd", "time to be defined", ""}
CANC = {"postponed", "pst", "cancelled", "canceled", "canc", "abandoned"}

def badge(u):
    return (u + "/small") if u and u.endswith(".png") else (u or "")

def conv_tsdb(e):
    ts = e.get("strTimestamp") or ((e.get("dateEvent") or "") + "T" + (e.get("strTime") or "00:00:00"))
    if not re.search(r"(Z|[+-]\d\d:?\d\d)$", ts):
        ts += "Z"
    hs, as_ = e.get("intHomeScore"), e.get("intAwayScore")
    has = hs not in (None, "") and as_ not in (None, "")
    st = (e.get("strStatus") or "").strip().lower()
    if st in POST or (st == "" and has):
        state, det = "post", "FT"
    elif st in CANC:
        state, det = "pre", "Adiado"
    elif st in NOSTART:
        state, det = "pre", ""
    else:
        state, det = "in", (e.get("strProgress") or st.upper())
    try:
        rd = int(e.get("intRound"))
    except Exception:
        rd = None
    return ev("t" + str(e["idEvent"]), ts, state, det,
              (e.get("idHomeTeam"), e.get("strHomeTeam"), badge(e.get("strHomeTeamBadge"))),
              (e.get("idAwayTeam"), e.get("strAwayTeam"), badge(e.get("strAwayTeamBadge"))),
              hs if has else None, as_ if has else None, e.get("strVenue"), rd)

def fetch_tsdb(rounds):
    out, s = [], season()
    for r in rounds:
        d = get(f"{TSDB}eventsround.php?id={TSDB_ID}&r={r}&s={s}")
        for e in (d or {}).get("events") or []:
            try:
                out.append(conv_tsdb(e))
            except Exception:
                pass
        time.sleep(2.2)              # a chave grátis permite ~30 pedidos por minuto
    return out

# ---------- Sofascore (reserva) ----------
def conv_sofa(e, rd):
    st = (e.get("status") or {}).get("type", "")
    hs, as_ = (e.get("homeScore") or {}).get("current"), (e.get("awayScore") or {}).get("current")
    if st == "finished":
        state, det = "post", "FT"
    elif st == "inprogress":
        state, det = "in", ((e.get("status") or {}).get("description") or "AO VIVO")
    elif st in ("postponed", "canceled", "cancelled"):
        state, det = "pre", "Adiado"
    else:
        state, det = "pre", ""
    iso = datetime.datetime.fromtimestamp(e["startTimestamp"], datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    def tm(t):
        return (t["id"], t.get("name"), f"https://api.sofascore.com/api/v1/team/{t['id']}/image")
    return ev("s" + str(e["id"]), iso, state, det, tm(e["homeTeam"]), tm(e["awayTeam"]),
              hs if state != "pre" else None, as_ if state != "pre" else None, None, rd)

def fetch_sofa(rounds):
    hdr = {"Referer": "https://www.sofascore.com/", "Origin": "https://www.sofascore.com"}
    d = get(SOFA + "seasons", hdr)
    try:
        sid = d["seasons"][0]["id"]
    except Exception:
        return []
    out = []
    for r in rounds:
        d = get(f"{SOFA}season/{sid}/events/round/{r}", hdr)
        for e in (d or {}).get("events") or []:
            try:
                out.append(conv_sofa(e, r))
            except Exception:
                pass
        time.sleep(1)
    return out

# ---------- tabela calculada ----------
def tabela(events):
    t = {}
    for e in events:
        if e["status"]["type"]["state"] != "post":
            continue
        c = e["competitions"][0]["competitors"]
        try:
            hg, ag = int(c[0]["score"]), int(c[1]["score"])
        except Exception:
            continue
        for me, og, mg, ogg in ((c[0], c[1], hg, ag), (c[1], c[0], ag, hg)):
            r = t.setdefault(me["team"]["id"], {"id": me["team"]["id"], "lo": me["team"]["logo"], "n": me["team"]["displayName"],
                                                 "j": 0, "v": 0, "e": 0, "d": 0, "gf": 0, "ga": 0})
            r["j"] += 1; r["gf"] += mg; r["ga"] += ogg
            if mg > ogg: r["v"] += 1
            elif mg == ogg: r["e"] += 1
            else: r["d"] += 1
    rows = sorted(t.values(), key=lambda r: (-(3 * r["v"] + r["e"]), -(r["gf"] - r["ga"]), -r["gf"], r["n"]))
    return [{"gr": "", "id": r["id"], "lo": r["lo"], "n": r["n"], "r": i + 1, "j": r["j"], "v": r["v"], "e": r["e"], "d": r["d"],
             "sg": r["gf"] - r["ga"], "p": 3 * r["v"] + r["e"]} for i, r in enumerate(rows)]

def main():
    os.makedirs("data", exist_ok=True)
    old = {}
    if os.path.exists(OUT):
        try:
            old = {e["id"]: e for e in json.load(open(OUT, encoding="utf-8"))["events"]}
        except Exception:
            old = {}
    full = (not old) or (datetime.datetime.utcnow().weekday() == 0 and datetime.datetime.utcnow().hour < 2)
    if full:
        rounds = list(range(1, ROUNDS + 1))
    else:
        pend = [e.get("rd") for e in old.values() if e["status"]["type"]["state"] != "post" and e.get("rd")]
        cur = min(pend) if pend else ROUNDS
        rounds = [r for r in range(max(1, cur - 1), min(ROUNDS, cur + 2) + 1)]
    print("Liga Portugal 2 · jornadas", rounds[0], "a", rounds[-1], flush=True)
    new = fetch_tsdb(rounds)
    fonte = "TheSportsDB"
    if len(new) < 5:
        print("TheSportsDB sem dados suficientes; a tentar Sofascore", flush=True)
        new = fetch_sofa(rounds)
        fonte = "Sofascore"
    if not new:
        print("nenhuma fonte devolveu jogos; mantém o ficheiro antigo")
        return
    pref = new[0]["id"][0]
    old = {k: v for k, v in old.items() if k[0] == pref}      # não misturar fontes diferentes
    for e in new:
        old[e["id"]] = e
    evs = sorted(old.values(), key=lambda e: (e["date"], e["id"]))
    s = json.dumps({"events": evs}, ensure_ascii=False, separators=(",", ":"))
    if not os.path.exists(OUT) or open(OUT, encoding="utf-8").read() != s:
        open(OUT, "w", encoding="utf-8").write(s)
    tb = json.dumps(tabela(evs), ensure_ascii=False, separators=(",", ":"))
    if not os.path.exists(TAB) or open(TAB, encoding="utf-8").read() != tb:
        open(TAB, "w", encoding="utf-8").write(tb)
    print(f"jogos {len(evs)} · fonte {fonte} · equipas na tabela {len(json.loads(tb))}")

if __name__ == "__main__":
    try:
        main()
    except Exception as ex:                       # nunca estragar o resto da tarefa
        print("erro:", ex)
        sys.exit(0)
