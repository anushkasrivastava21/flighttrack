import os, json, time, pathlib, requests
from fast_flights import FlightQuery, create_query, get_flights
import re
from types import SimpleNamespace as NS
from fast_flights.fetcher import fetch_flights_html

def get_flights(q):  # library wale get_flights ko replace karta hai
    html = fetch_flights_html(q)
    m = re.search(r'<script class="ds:1"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        raise ValueError("data block nahi mila")
    data = json.loads(m.group(1).split("data:", 1)[1].rsplit(",", 1)[0])

    out, skipped = [], 0
    for section in (2, 3):  # best + other flights
        try:
            items = data[section][0] or []
        except (IndexError, TypeError):
            continue
        for k in items:
            try:
                info = k[0]
                legs = [NS(departure=NS(time=leg[8] or [0])) for leg in info[2]]
                if not legs:
                    raise ValueError("no legs")
                out.append(NS(price=k[1][0][1], airlines=info[1], flights=legs))
            except (IndexError, TypeError, ValueError):
                skipped += 1
    print(f"  parsed {len(out)}, skipped {skipped}")
    return out
# ---- CONFIG ----
ROUTE = ("MAA", "DED")
DATES = ["2027-01-01", "2027-01-04", "2027-01-05"]
ANY_THRESHOLD = 11000  # koi bhi flight
WATCH = []

# ----------------
STATE = pathlib.Path("state.json")
state = json.loads(STATE.read_text()) if STATE.exists() else {}

def dep_time(f):
    t = list(f.flights[0].departure.time) + [0, 0]
    return f"{t[0] or 0:02d}:{t[1] or 0:02d}"

def describe(f):
    stops = len(f.flights) - 1
    return f"₹{f.price} | {', '.join(f.airlines)} | {dep_time(f)} | {stops} stop"

def check(key, flights, threshold, url):
    hits = sorted((f for f in flights if f.price <= threshold), key=lambda f: f.price)
    if not hits:
        state.pop(key, None)  # reset
        return
    if key in state and hits[0].price >= state[key]:
        return  # already bata chuke
    text = f"🔥 {key}\n" + "\n".join(map(describe, hits[:5])) + f"\n{url}"
    requests.post(
        f"https://api.telegram.org/bot{os.environ['BOT_TOKEN']}/sendMessage",
        data={"chat_id": os.environ["CHAT_ID"], "text": text},
        timeout=30,
    ).raise_for_status()
    state[key] = hits[0].price
def fetch(q, tries=5):
    for i in range(tries):
        try:
            flights = [f for f in get_flights(q) if f.price]
            if flights:
                return flights
            err = "no fares"
        except Exception as e:
            err = repr(e)
        print(f"  try {i+1} fail: {err}")
        time.sleep(5 * (i + 1))
    raise ValueError(f"{tries} tries ke baad bhi fail")
failed = []
for date in DATES:
    try:
        q = create_query(
            flights=[FlightQuery(date=date, from_airport=ROUTE[0], to_airport=ROUTE[1])],
            trip="one-way", currency="INR", language="en-US",
        )
        flights = fetch(q)     

        for f in sorted(flights, key=lambda f: f.price):
            print(date, describe(f))  # yahan se WATCH ke liye time uthao

        check(f"{date} any", flights, ANY_THRESHOLD, q.url())
        for w in WATCH:
            if w["date"] == date:
                match = [f for f in flights
                         if w["airline"] in f.airlines and dep_time(f) == w["time"]]
                if not match:
                    print("Watched flight nahi mili:", w)
                    continue
                check(f"{date} {w['airline']} {w['time']}", match, w["threshold"], q.url())
    except Exception as e:
        failed.append(f"{date}: {e}")
    time.sleep(5)

STATE.write_text(json.dumps(state))
if failed:
    raise SystemExit("\n".join(failed))