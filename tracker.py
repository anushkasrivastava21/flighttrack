import os, re, json, time, pathlib, requests
from datetime import datetime, timedelta, timezone
from fast_flights import FlightQuery, create_query
from fast_flights.fetcher import fetch_flights_html

# ---- CONFIG ----
ROUTES = [("DED", "MAA"), ("DEL", "MAA")]   # from, to
DATES = ["2027-01-02", "2027-01-03", "2027-01-04", "2027-01-05", "2027-01-06"]
AFTERNOON = ("12:00", "17:00")              # departure window
ARRIVE_BEFORE = "22:00"                     # same day Chennai arrival
MIN_DROP = 100                              # itne rupaye se kam girne pe alert nahi
TOP = 3                                     # pehle summary mein har category ki kitni flights
# ----------------

STATE = pathlib.Path("state.json")
CATEGORIES = {"noon": "🌤 Afternoon departure", "early": "🌙 Chennai before 10 PM", "other": "✈️ Baaki"}

def hhmm(t):
    t = list(t or []) + [0, 0]
    return f"{t[0] or 0:02d}:{t[1] or 0:02d}"

def parse(html, date):
    m = re.search(r'<script class="ds:1"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        raise ValueError("data block nahi mila")
    data = json.loads(m.group(1).split("data:", 1)[1].rsplit(",", 1)[0])
    day = [int(x) for x in date.split("-")]
    flights, skipped = {}, 0
    for section in (2, 3):
        try:
            items = data[section][0] or []
        except (IndexError, TypeError):
            continue
        for k in items:
            try:
                info, price = k[0], k[1][0][1]
                legs = info[2]
                first, last = legs[0], legs[-1]
                dep, arr = hhmm(first[8]), hhmm(last[10])
                same_day = list(last[21]) == day
                cats = []
                if AFTERNOON[0] <= dep < AFTERNOON[1]:
                    cats.append("noon")
                if same_day and arr < ARRIVE_BEFORE:
                    cats.append("early")
                f = {
                    "price": int(price), "cats": cats or ["other"],
                    "id": f"{','.join(info[1])}|{dep}|{arr}|{len(legs) - 1}|{same_day}",
                    "text": f"{', '.join(info[1])} | {dep} → {arr}{'' if same_day else ' (+1)'} | {len(legs) - 1} stop",
                }
                old = flights.get(f["id"])
                if not old or f["price"] < old["price"]:
                    flights[f["id"]] = f
            except (IndexError, TypeError, ValueError):
                skipped += 1
    print(f"  parsed {len(flights)}, skipped {skipped}")
    return sorted(flights.values(), key=lambda f: f["price"])

def fetch(q, date, tries=5):
    for i in range(tries):
        try:
            flights = parse(fetch_flights_html(q), date)
            if flights:
                return flights
            err = "no fares"
        except Exception as e:
            err = repr(e)
        print(f"  try {i+1} fail: {err}")
        time.sleep(5 * (i + 1))
    raise ValueError(f"{tries} tries ke baad bhi fail")

def send(text):
    chunk = ""
    for line in text.split("\n") + [None]:
        if line is None or len(chunk) + len(line) > 3800:
            requests.post(
                f"https://api.telegram.org/bot{os.environ['BOT_TOKEN']}/sendMessage",
                data={"chat_id": os.environ["CHAT_ID"], "text": chunk,
                      "disable_web_page_preview": True},
                timeout=30,
            ).raise_for_status()
            chunk = ""
        if line is not None:
            chunk += line + "\n"

def build_message(title, flights, old, url):
    first_run = not old
    lines = []
    for cat, label in CATEGORIES.items():
        rows = []
        for f in (f for f in flights if cat in f["cats"]):
            before = old.get(f["id"])
            if first_run:
                if len(rows) < TOP:
                    rows.append(f"₹{f['price']} | {f['text']}")
            elif before is not None and before - f["price"] >= MIN_DROP:
                rows.append(f"₹{before} → ₹{f['price']} | {f['text']}")
            elif before is None and min(old.values()) - f["price"] >= MIN_DROP:
                rows.append(f"NEW ₹{f['price']} | {f['text']}")
        if rows:
            lines += [label] + rows
    if not lines:
        return None
    head = "📋 Current fares" if first_run else "📉 Price gira"
    return "\n".join([f"{head}: {title}"] + lines + [url])

def main():
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date().isoformat()
    failed = []
    for src, dst in ROUTES:
        for date in DATES:
            if date < today:
                continue
            key = f"{src}-{dst}|{date}"
            print(key)
            try:
                q = create_query(
                    flights=[FlightQuery(date=date, from_airport=src, to_airport=dst)],
                    trip="one-way", currency="INR", language="en-US",
                )
                flights = fetch(q, date)
                for f in flights:
                    print(f"  ₹{f['price']} | {f['text']} | {','.join(f['cats'])}")
                old = state.get(key, {})
                message = build_message(f"{src}→{dst} {date}", flights, old, q.url())
                if message:
                    send(message)
                state[key] = {**old, **{f["id"]: f["price"] for f in flights}}
                STATE.write_text(json.dumps(state))
            except Exception as e:
                failed.append(f"{key}: {type(e).__name__}")
            time.sleep(5)
    STATE.write_text(json.dumps(state))
    if failed:
        raise SystemExit("\n".join(failed))

if __name__ == "__main__":
    main()