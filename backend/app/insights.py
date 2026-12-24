"""Advisory estimates only. Neither model can publish commands or alerts."""
import calendar
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from functools import lru_cache
from sklearn.linear_model import Ridge

VN = timezone(timedelta(hours=7))
CENTERS = json.loads((Path(__file__).resolve().parents[2] / "ai/load_centers.json").read_text("utf8"))


def identify(rows, now):
    if not rows:
        return "Chưa có số đo trực tiếp"
    try:
        times = [datetime.fromisoformat(r["ts"].replace("Z", "+00:00")).timestamp() for r in rows]
    except (ValueError, TypeError, AttributeError, OSError):
        return "Chưa xác định được thời điểm đo"
    if not -3 <= now.timestamp() - times[0] <= 25:
        return "Đang chờ dữ liệu mới"
    if not rows[0]["relay_on"] or rows[0]["power_w"] < 0.5:
        return "Chưa thấy tải đang chạy"
    if (len(rows) < 3 or len({r["boot_session"] for r in rows}) != 1
            or any(not r["relay_on"] for r in rows)
            or any(not 2 <= a-b <= 12 for a,b in zip(times, times[1:]))):
        return "Đang chờ 3 mẫu liên tiếp"
    # Robust nearest centroid. Reject unlike loads and mixed transition windows.
    def distance(r, model):
        return sum(((r[k]-v)/scale)**2 for k,v,scale in zip(
            ("power_w","current_a","pf"), model["center"], (3, .035, .10)))
    # A possible higher speed, inferred from the nameplate rather than training data.
    if (all("voltage_v" in r and 39 <= r["power_w"] <= 49 and .16 <= r["current_a"] <= .25 and .91 <= r["pf"] <= 1
            and abs(r["voltage_v"]*r["current_a"]*r["pf"]-r["power_w"]) <= r["power_w"]*.08
            for r in rows)
            and max(r["power_w"] for r in rows)-min(r["power_w"] for r in rows) <= 2):
        return "Có thể là quạt Senko L1638"
    model = min(CENTERS, key=lambda m: median(distance(r,m) for r in rows))
    if max(distance(r,model) for r in rows) > 1:
        return "Chưa nhận diện được tải"
    return "Có thể là " + model["label"]


@lru_cache(maxsize=64)
def forecast(db, device, today, version):
    first = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
    # Daily meter deltas, excluding resets, missing boundaries and long gaps.
    days = db.rows("""
      WITH readings AS (
        SELECT unixepoch(measured_at) t, energy_kwh e FROM measurements
        WHERE device_id=? AND measured_at>=? AND measured_at<?
      ), samples AS (
        SELECT date(t,'unixepoch','+7 hours') d, t, e,
               lag(t) OVER (ORDER BY t) prev, lag(e) OVER (ORDER BY t) last_e
        FROM readings WHERE t IS NOT NULL
      )
      SELECT d, max(e)-min(e) kwh FROM samples GROUP BY d
      HAVING max(t)-min(t)>=86100 AND
        max(CASE WHEN date(prev,'unixepoch','+7 hours')=d
                 THEN (t-prev>900 OR last_e>e) ELSE 0 END)=0
      ORDER BY d
    """, (device, str(today-timedelta(days=61)), str(today+timedelta(days=1))))
    history = [(datetime.fromisoformat(r["d"]).date(), r["kwh"]) for r in days
               if today-timedelta(days=60) <= datetime.fromisoformat(r["d"]).date() < today]
    result = dict(month=first.strftime("%m/%Y"), days=len(history), kwh=None)
    if len(history)<7 or (today-history[-1][0]).days>7:
        return result
    # Regularized weekday effects shrink toward the observed daily mean.
    def features(day):
        return [int(day.weekday()==i) for i in range(7)]
    model = Ridge(alpha=3).fit([features(d) for d,_ in history], [v for _,v in history])
    count = calendar.monthrange(first.year, first.month)[1]
    result["kwh"] = round(float(model.predict([features(first+timedelta(days=i)) for i in range(count)]).clip(0).sum()), 4)
    result["avg_power_w"] = round(result["kwh"] * 1000 / (count * 24), 1)
    return result


def insights(db, device, price):
    now = datetime.now(VN)
    rows = db.rows("""SELECT coalesce(nullif(measured_at,''),received_at) ts,
        boot_session,relay_on,power_w,current_a,pf,voltage_v FROM measurements
        WHERE device_id=? AND is_backfill=0 ORDER BY id DESC LIMIT 3""", (device,))
    # Invalidate after a late/backfilled measurement for a completed day.
    boundary = datetime.combine(now.date(), datetime.min.time(), VN).astimezone(timezone.utc).isoformat()
    version = db.one("SELECT max(id) v FROM measurements WHERE device_id=? AND measured_at<?",
                     (device,boundary))["v"]
    f = dict(forecast(db,device,now.date(),version))
    f["cost"] = None if f["kwh"] is None else round(f["kwh"]*price)
    recognition = identify(rows,now) if device=="esp32-meter-02" else "Chỉ nhận diện trên ổ thật"
    kind = "fan" if "Senko" in recognition else "light" if "Đèn" in recognition else ""
    return dict(device_id=device, recognition=recognition, load_kind=kind, forecast=f)
