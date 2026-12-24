"""EnergyOS ESP32 Meter firmware for MicroPython.

For Flespi TLS on the ESP32, run build_esp32.py on the PC. Upload the
generated launcher, rf1.bin and energyos.mpy as described in README.md.
"""

import json
import os
import time
import ubinascii
import _thread

import network
import ntptime
from machine import Pin, PWM, UART

from config import *
from mqtt_simple import MQTTClient
from pzem004t import PZEM004T

try:
    from display import Display
except ImportError:
    Display = None


wifi = network.WLAN(network.STA_IF)
wifi.active(True)
try:
    wifi.config(pm=0xA11140)
except Exception:
    pass

# Dat GPIO ve muc OFF ngay khi khoi tao, tranh relay dong thoang qua khi reset.
relay = Pin(RELAY_PIN, Pin.OUT, value=1 if not RELAY_ACTIVE_HIGH else 0)
status_led = Pin(STATUS_LED_PIN, Pin.OUT, value=0)
button_on = Pin(BUTTON_ON_PIN, Pin.IN, Pin.PULL_UP)
button_off = Pin(BUTTON_OFF_PIN, Pin.IN, Pin.PULL_UP)
uart = UART(2, baudrate=9600, bits=8, parity=None, stop=1,
            tx=PZEM_TX_PIN, rx=PZEM_RX_PIN, timeout=1000)
pzem = PZEM004T(uart)

display = None
if USE_TFT and Display is not None:
    try:
        display = Display(TFT_SCLK, TFT_MOSI, TFT_CS, TFT_DC, TFT_RST)
    except Exception as exc:
        print("TFT disabled:", exc)

client = None
boot_session = ubinascii.hexlify(os.urandom(4)).decode()
sequence_no = 0
previous_power = 0.0
relay_on = False
auto_trip_latched = False
# Independent ceilings. A stricter site configuration always wins.
HARD_W = min(2500, MAX_POWER_W)
HARD_A = min(10, MAX_CURRENT_A)
PERIOD = 5000
limit_w = int(HARD_W)
over_count = 0
over_tick = None
trip_message = ""
trip_id = ""
limit_file = "power_limit.txt"
manual_w = limit_w
auto_limit = False
# User-selected maximum load plus a fixed margin in watts.
MARGIN_W = 50
LAMP_LIMIT_W = 20 + MARGIN_W
FAN_LIMIT_W = 47 + MARGIN_W
load_kind = ""
candidate_kind = ""
candidate_count = 0
load_samples = 0
load_tick = None
candidate_min = candidate_max = 0


APPLIANCES = ("phone_charger", "laptop", "kettle", "desktop", "rice_cooker", "fridge")
# BEGIN HOUSEHOLD RF
RF_LABELS = ('phone_charger', 'laptop', 'desktop', 'kettle', 'fridge', 'rice_cooker')
RF_REFERENCE = (6, 35, 133, 2646, 136, 1409)
RF_FILE = 'rf1.bin'
# END HOUSEHOLD RF
rf_window = []
rf_score = 0
profile_file = "appliance_samples.json"
selected_kind = ""
selected_w = 0
selected_at = 0
learning = False
window = []
learned = {}


def read_profiles():
    try:
        with open(profile_file) as f:
            saved = json.loads(f.read())
        for key in APPLIANCES:
            row = saved.get(key)
            if (isinstance(row, list) and len(row) == 4
                    and all(type(x) in (int,float) and 0 < x <= 2500 for x in row)
                    and row[1] <= row[0] and row[3] <= 1):
                learned[key] = row
    except (OSError, ValueError, TypeError, AttributeError):
        pass


def choose_profile(key, watts):
    global selected_kind, selected_w, learning, selected_at
    if relay_on or auto_trip_latched or not auto_limit:
        return False
    if type(watts) is not int or not ((key == "" and watts == 0) or
            (key in APPLIANCES and 1 <= watts <= HARD_W-MARGIN_W)):
        return False
    selected_at = time.ticks_ms()
    selected_kind, selected_w = key, watts
    learning = bool(key)
    clear_profile()
    reset_count()
    return True


def observe_profile(w, amps, pf, volts):
    global learning
    if not learning:
        return
    now = time.ticks_ms()
    if not (1 <= w <= selected_w and 0 < amps <= HARD_A and 0 < pf <= 1
            and volts > 0 and abs(volts*amps*pf-w) <= max(1,w*.08)):
        window.clear()
        return
    if window and not 4500 <= time.ticks_diff(now,window[-1][3]) <= 6500:
        window.clear()
    if len(window) == 3:
        window.pop(0)
    window.append((w,amps,pf,now))
    if len(window) < 3:
        return
    center = [sum(r[i] for r in window)/3 for i in range(3)]
    if (center[0] < .1*selected_w or any(abs(r[0]-center[0]) > max(.5,center[0]*.05)
            or abs(r[2]-center[2]) > .05 for r in window)):
        return
    record = [selected_w] + [round(x,4) for x in center]
    try:
        updated = dict(learned)
        updated[selected_kind] = record
        if learned.get(selected_kind) != record:
            with open(profile_file+".tmp","w") as out:
                out.write(json.dumps(updated))
            getattr(os,"replace",os.rename)(profile_file+".tmp",profile_file)
        learned[selected_kind] = record
        learning = False
    except OSError:
        print("Profile save failed")


def clear_profile():
    global load_kind, candidate_kind, candidate_count, load_samples, load_tick, limit_w
    global rf_score
    rf_score = 0
    rf_window.clear()
    window.clear()
    load_kind = selected_kind
    candidate_kind = ""
    candidate_count = load_samples = 0
    load_tick = None
    limit_w = manual_w
    if selected_kind:
        limit_w = min(manual_w, selected_w + MARGIN_W)


def match_load(w, amps, pf, volts):
    # Pilot medians from ai/load_centers.json. The upper fan band is
    # extrapolated from the 47 W label, not a measured second speed.
    if not (volts > 0 and amps > 0 and 0 < pf <= 1):
        return ""
    if abs(volts * amps * pf - w) > max(1, w * .08):
        return ""
    matched = ""
    for key in learned:
        rated, wp, ap, fp = learned[key]
        if (w <= rated and abs(w-wp) <= max(.5,.08*wp)
                and abs(amps-ap) <= max(.01,.12*ap) and abs(pf-fp) <= .06):
            if matched:
                return ""
            matched = key
    if ((w-17.8)/3)**2 + ((amps-.117)/.035)**2 + ((pf-.66)/.10)**2 <= 1:
        return "" if matched else "light"
    if 39 <= w <= 49 and .16 <= amps <= .25 and .91 <= pf <= 1:
        return "" if matched else "fan"
    return matched


def rf_predict(samples):
    avg = sum(samples) / 5
    low, high = min(samples), max(samples)
    span = high - low
    delta = sum(abs(samples[i]-samples[i-1]) for i in range(1,5)) / 4
    features = (avg, low, high, span, delta, samples[-1]-samples[0], span/avg, delta/avg)
    votes = [0]*6
    import struct
    import gc
    gc.collect()
    with open(RF_FILE, 'rb') as f:
        for _ in range(7):
            length = f.read(1)[0] * 7
            tree = f.read(length)
            offset = 0
            while tree[offset] != 255:
                feature, split, left, right = struct.unpack_from('<BfBB', tree, offset)
                offset = 7 * (left if features[feature] <= split else right)
            for i in range(6):
                votes[i] += tree[offset+1+i]
            del tree
    best = votes.index(max(votes))
    score = votes[best] // 7
    return (RF_LABELS[best] if score >= 80 else "", score, RF_REFERENCE[best])


def rf_observe(w, amps, pf, volts):
    global rf_score, load_kind, limit_w
    if not (1 <= w <= HARD_W and 0 < amps <= HARD_A and 0 < pf <= 1
            and volts > 0 and abs(volts*amps*pf-w) <= max(1, w*.08)):
        rf_window.clear()
        return
    rf_window.append(int(w+.5))
    if len(rf_window) != 5:
        return
    try:
        kind, rf_score, ref = rf_predict(rf_window)
    except Exception as exc:
        print("RF unavailable:", exc)
        return
    if kind:
        load_kind = kind
        if auto_limit:
            # Training P95 is a reference only. Never exceed the site setting.
            limit_w = min(manual_w, int(HARD_W), ref + MARGIN_W)


def track_load(w, amps, pf, volts):
    global candidate_kind, candidate_count, load_samples, load_tick, load_kind, limit_w
    global candidate_min, candidate_max
    if selected_kind and relay_on and not auto_trip_latched:
        observe_profile(w,amps,pf,volts)
        return
    if not relay_on or auto_trip_latched or (w == 0 and amps == 0):
        clear_profile()
        return
    # Select only at startup. Never raise an established threshold mid-run.
    if load_kind or load_samples >= 5:
        return
    now = time.ticks_ms()
    if load_tick is not None and not 4500 <= time.ticks_diff(now, load_tick) <= 6500:
        candidate_count = load_samples = 0
        rf_window.clear()
    load_tick = now
    load_samples += 1
    kind = match_load(w, amps, pf, volts)
    if not kind:
        rf_observe(w, amps, pf, volts)
        candidate_count = 0
        return
    if (not candidate_count or kind != candidate_kind
            or max(w,candidate_max)-min(w,candidate_min) > (max(2,w*.06) if kind in learned else 2)):
        candidate_count = 0
        candidate_min = candidate_max = w
    candidate_kind = kind
    candidate_min = min(candidate_min, w)
    candidate_max = max(candidate_max, w)
    candidate_count += 1
    if candidate_count < 3:
        rf_observe(w, amps, pf, volts)
    if candidate_count == 3:
        load_kind = kind
        if auto_limit and kind in learned:
            limit_w = min(manual_w, int(HARD_W), learned[kind][0] + MARGIN_W)
        if auto_limit and kind in ("light","fan"):
            limit_w = min(manual_w, int(HARD_W), FAN_LIMIT_W if kind == "fan" else LAMP_LIMIT_W)



def reset_count():
    global over_count, over_tick
    over_count = 0
    over_tick = None


def configure_limit(value, automatic=False):
    global manual_w, auto_limit, limit_w
    if selected_kind:
        return False
    if type(value) is not int or not 1 <= value <= HARD_W:
        return False
    if type(automatic) is not bool or (automatic != auto_limit and (relay_on or auto_trip_latched)):
        return False
    if automatic and auto_trip_latched:
        return False
    if value != manual_w or automatic != auto_limit:
        with open(limit_file + ".tmp", "w") as out:
            out.write(("auto:" if automatic else "") + str(value))
        getattr(os, "replace", os.rename)(limit_file + ".tmp", limit_file)
        manual_w = value
        auto_limit = automatic
        if automatic and relay_on:
            reference_limit = manual_w
            if load_kind == "light":
                reference_limit = LAMP_LIMIT_W
            elif load_kind == "fan":
                reference_limit = FAN_LIMIT_W
            elif rf_score >= 80 and load_kind in RF_LABELS:
                reference_limit = RF_REFERENCE[RF_LABELS.index(load_kind)] + MARGIN_W
            elif load_kind in learned:
                reference_limit = learned[load_kind][0] + MARGIN_W
            limit_w = min(manual_w, reference_limit)
        else:
            clear_profile()
            reset_count()
    return True


try:
    with open(limit_file) as saved:
        setting = saved.read().strip()
        manual_w = max(1, min(int(HARD_W), int(setting.split(":")[-1])))
        auto_limit = setting == "auto:" + str(manual_w)
except (OSError, ValueError):
    pass
read_profiles()
clear_profile()

auto_trip_published = False
mqtt_online = False
time_synced = False
last_voltage = None
last_current = None
last_power = None
last_energy = None
last_pf = None
last_error = False
last_alert = False
last_alert_id = ""
last_mqtt_attempt = 0
mqtt_connecting = False
mqtt_ready = None
last_mqtt_ping = 0
last_state_at = 0
pzem_status = "waiting" if USE_PZEM else "disabled"
last_sample_at = 0
last_spool_flush = 0
last_stats_save = 0
spool_inflight = set()
command_cache = []
stats = {}


def mqtt_topic(kind):
    return "energy/{}/{}".format(DEVICE_ID, kind)


def utc_iso():
    if not time_synced:
        return ""
    value = time.gmtime()
    return "{:04d}-{:02d}-{:02d}T{:02d}:{:02d}:{:02d}Z".format(
        value[0], value[1], value[2], value[3], value[4], value[5]
    )


def now_epoch():
    return time.time() if time_synced else 0


def parse_iso(value):
    try:
        if not value or len(value) < 19:
            return 0
        return time.mktime((int(value[0:4]), int(value[5:7]), int(value[8:10]),
                            int(value[11:13]), int(value[14:16]), int(value[17:19]), 0, 0))
    except Exception:
        return 0


def set_relay(on):
    global relay_on, selected_kind, selected_w, learning
    if not relay_on and on and selected_kind and time.ticks_diff(time.ticks_ms(),selected_at) >= 120000:
        choose_profile("", 0)
    if relay_on and not on:
        selected_kind, selected_w, learning = "", 0, False
    if relay_on != bool(on):
        reset_count()
        clear_profile()
    relay_on = bool(on)
    value = 1 if relay_on == RELAY_ACTIVE_HIGH else 0
    relay.value(value)
    status_led.value(1 if relay_on else 0)


def beep(frequency, duration_ms):
    try:
        buzzer = PWM(Pin(BUZZER_PIN), freq=frequency, duty=512)
        time.sleep_ms(duration_ms)
        buzzer.duty(0)
        buzzer.deinit()
    except Exception as exc:
        print("Buzzer error:", exc)


def render():
    if display is None:
        return
    try:
        display.render(last_voltage, last_current, last_power, last_energy,
                       relay_on, mqtt_online, last_error, last_alert)
    except Exception as exc:
        print("TFT render error:", exc)


def show_error(message):
    global last_error, last_alert
    last_error = True
    last_alert = False
    print("ERROR:", message)
    render()
    beep(500, 220)


def show_alert(message, audible=False):
    global last_error, last_alert
    last_error = False
    last_alert = True
    print("ALERT:", message)
    render()
    if audible:
        beep(1200, 180)


def show_live():
    global last_error, last_alert
    last_error = False
    last_alert = False
    render()


def publish_json(kind, data):
    if client is None or not mqtt_online:
        return False
    data = dict(data)
    data["kind"] = kind
    client.publish(mqtt_topic(kind), json.dumps(data), qos=0)
    return True


def publish_state():
    global last_state_at
    publish_json("state", {
        "device_id": DEVICE_ID,
        "pzem_status": pzem_status,
        "relay_on": relay_on,
        "auto_trip_latched": auto_trip_latched,
        "reset_supported": True, "trip_id": trip_id,
        "reset_ready": reset_ready(),
        "selected_kind": selected_kind, "selected_w": selected_w, "learning": learning,
        "profiles": {key: learned[key][0] for key in learned},
        "lamp_limit_w": LAMP_LIMIT_W, "fan_limit_w": FAN_LIMIT_W,
        "auto_cap_edit": True, "auto_cap_live": True, "auto_cap_startup": True, "rf_version": 1, "rf_score": rf_score,
        "auto_limit": auto_limit, "manual_w": manual_w, "load_kind": load_kind,
        "limit_w": limit_w, "hard_w": HARD_W, "hard_a": HARD_A,
        "over_count": over_count, "trip_samples": 5, "trip_reason": trip_message,
        "connection": "mqtt",
        "simulation": False,
        "created_at": utc_iso(),
    })
    last_state_at = time.ticks_ms()


def publish_auto_trip_alert():
    global auto_trip_published
    if not auto_trip_latched or auto_trip_published or not mqtt_online:
        return
    now = utc_iso()
    publish_json("alert", {
        "alert_id": trip_id,
        "device_id": DEVICE_ID,
        "alert_type": "auto_trip",
        "severity": "critical",
        "message": trip_message,
        "created_at": now,
        "measured_at": now,
        "historical": False,
        "simulation": False,
    })
    auto_trip_published = True


def load_stats():
    global stats
    try:
        with open(ENERGY_STATS_FILE, "r") as file:
            stats = json.load(file)
    except Exception:
        stats = {}


def save_stats(force=False):
    global last_stats_save
    if not stats or (not force and time.ticks_diff(time.ticks_ms(), last_stats_save) < 30000):
        return
    temp_name = ENERGY_STATS_FILE + ".tmp"
    try:
        with open(temp_name, "w") as file:
            file.write(json.dumps(stats))
        try:
            os.remove(ENERGY_STATS_FILE)
        except OSError:
            pass
        os.rename(temp_name, ENERGY_STATS_FILE)
        last_stats_save = time.ticks_ms()
    except Exception as exc:
        print("Stats save error:", exc)


def update_stats(cumulative_kwh):
    if not time_synced:
        return
    now = time.gmtime()
    day_key = "{:04d}-{:02d}-{:02d}".format(now[0], now[1], now[2])
    month_key = "{:04d}-{:02d}".format(now[0], now[1])
    if stats.get("day_key") != day_key:
        if stats.get("day_key"):
            stats["yesterday_kwh"] = stats.get("today_kwh", 0.0)
            stats["has_yesterday"] = True
        stats["day_key"] = day_key
        stats["day_base_kwh"] = cumulative_kwh
        stats["today_kwh"] = 0.0
    if stats.get("month_key") != month_key:
        if stats.get("month_key"):
            stats["last_month_kwh"] = stats.get("month_kwh", 0.0)
            stats["has_last_month"] = True
        stats["month_key"] = month_key
        stats["month_base_kwh"] = cumulative_kwh
        stats["month_kwh"] = 0.0
    stats["today_kwh"] = max(0.0, cumulative_kwh - stats.get("day_base_kwh", cumulative_kwh))
    stats["month_kwh"] = max(0.0, cumulative_kwh - stats.get("month_base_kwh", cumulative_kwh))
    stats["initialized"] = True
    save_stats()


def spool(data):
    try:
        if os.stat(SPOOL_FILE)[6] > 64 * 1024:
            print("Spool full; dropping oldest measurement")
            return
    except OSError:
        pass
    try:
        with open(SPOOL_FILE, "a") as file:
            file.write(json.dumps(data) + "\n")
    except Exception as exc:
        print("Spool error:", exc)


def remove_spooled(sample_id):
    global spool_inflight
    spool_inflight.discard(sample_id)
    try:
        with open(SPOOL_FILE, "r") as source:
            lines = source.readlines()
        with open(SPOOL_FILE + ".tmp", "w") as target:
            for line in lines:
                try:
                    if json.loads(line).get("sample_id") != sample_id:
                        target.write(line)
                except Exception:
                    target.write(line)
        try:
            os.remove(SPOOL_FILE)
        except OSError:
            pass
        os.rename(SPOOL_FILE + ".tmp", SPOOL_FILE)
    except OSError:
        pass


def flush_spool():
    if relay_on or not mqtt_online or client is None:
        return
    if time.ticks_diff(time.ticks_ms(), last_spool_flush) < 1000:
        return
    globals()["last_spool_flush"] = time.ticks_ms()
    try:
        with open(SPOOL_FILE, "r") as file:
            lines = file.readlines()
        sent = 0
        for line in lines:
            if sent >= 12:
                break
            try:
                data = json.loads(line)
            except Exception as exc:
                # A damaged old spool entry must not take down the live MQTT
                # connection used by relay control.  Ignore only that line;
                # valid queued telemetry can still be delivered.
                print("Spool malformed entry skipped:", exc)
                continue
            try:
                sample_id = data.get("sample_id")
                if not sample_id or sample_id in spool_inflight:
                    continue
                data["is_backfill"] = True
                client.publish(mqtt_topic("measurement"), json.dumps(data), qos=0)
                spool_inflight.add(sample_id)
                sent += 1
            except Exception as exc:
                # A transient socket error is handled by the normal MQTT
                # polling/reconnect path.  Do not tear down the client from
                # inside the spool loop and thereby lose relay commands.
                print("Spool publish deferred:", exc)
                return
    except OSError:
        return


def cache_command(command_id, payload):
    if not command_id:
        return
    command_cache.append((command_id, payload))
    while len(command_cache) > 8:
        command_cache.pop(0)


def cached_command(command_id):
    for cached_id, payload in command_cache:
        if cached_id == command_id:
            return payload
    return None


def on_measurement_ack(data):
    if data.get("saved") and data.get("sample_id"):
        remove_spooled(data["sample_id"])


def reset_ready():
    return (auto_trip_latched and not relay_on and pzem_status == "ok"
            and last_power == 0 and last_current == 0
            and 0 <= time.ticks_diff(time.ticks_ms(), last_sample_at) < 2 * PERIOD)


def reset_protection(data):
    global auto_trip_latched, auto_trip_published, trip_message, trip_id
    if not trip_id or data.get("trip_id") != trip_id or "relay_on" in data:
        return False, "trip_mismatch"
    if not reset_ready():
        return False, "reset_not_ready"
    set_relay(False)
    reset_count()
    auto_trip_latched = False
    auto_trip_published = False
    trip_message = ""
    trip_id = ""
    show_live()
    return True, "reset_off"


def on_command(data):
    command_id = str(data.get("command_id", ""))
    old = cached_command(command_id)
    if old is not None:
        if mqtt_online:
            client.publish(mqtt_topic("command_ack"), old, qos=0)
        return

    action = str(data.get("action", "")).upper()
    requested_on = action == "ON" or (action == "SET_RELAY" and bool(data.get("relay_on", False)))
    accepted = True
    reason = "executed"
    if not command_id:
        accepted, reason = False, "missing_command_id"
    elif not time_synced:
        accepted, reason = False, "clock_not_synchronized"
    elif parse_iso(str(data.get("expires_at", ""))) <= now_epoch():
        accepted, reason = False, "expired_or_missing_expires_at"
    elif auto_trip_latched and requested_on:
        accepted, reason = False, "blocked_by_auto_trip_reset_required"
    elif action == "RESET_PROTECTION":
        accepted, reason = reset_protection(data)
    elif action == "SET_PROFILE":
        if not choose_profile(data.get("profile"), data.get("rated_w")):
            accepted, reason = False, "profile_not_ready"
    elif action == "SET_LIMIT":
        try:
            if not configure_limit(data.get("limit_w"), data.get("auto_limit", False)):
                accepted, reason = False, "invalid_limit"
        except OSError:
            accepted, reason = False, "limit_write_failed"
    elif action not in ("ON", "OFF", "SET_RELAY"):
        accepted, reason = False, "unsupported_action"
    else:
        set_relay(requested_on)
        show_live()
        print("COMMAND_EXECUTED:", command_id, "relay=", relay_on)

    if not accepted:
        show_error(reason)
    ack = {
        "command_id": command_id or "missing",
        "device_id": DEVICE_ID,
        "action": action,
        "accepted": accepted,
        "reason": reason,
        "executed_at": utc_iso(),
        "relay_on": relay_on,
        "simulation": False,
    }
    payload = json.dumps(ack)
    cache_command(command_id, payload)
    if mqtt_online:
        client.publish(mqtt_topic("command_ack"), payload, qos=0)
    if accepted:
        publish_state()


def on_alert(data):
    global last_alert_id
    if data.get("alert_type") == "ai_anomaly":
        return
    alert_id = str(data.get("alert_id", ""))
    if alert_id and alert_id == last_alert_id:
        return
    last_alert_id = alert_id
    show_alert(str(data.get("message", data.get("alert_type", "alert")))[:30], not bool(data.get("historical", False)))


def mqtt_callback(topic, message):
    try:
        name = topic.decode() if isinstance(topic, bytes) else topic
        data = json.loads(message.decode() if isinstance(message, bytes) else message)
        if name.endswith("/command"):
            on_command(data)
        elif name.endswith("/measurement_ack"):
            on_measurement_ack(data)
        elif name.endswith("/alert"):
            on_alert(data)
    except Exception as exc:
        print("MQTT message error:", exc)


def disconnect_mqtt(reason="unknown"):
    global client, mqtt_online, spool_inflight
    print("MQTT disconnect:", reason)
    mqtt_online = False
    spool_inflight = set()
    if client is not None:
        try:
            client.close()
        except Exception:
            pass
    client = None
    render()


def connect_mqtt_worker():
    global mqtt_connecting, mqtt_ready
    candidate = None
    try:
        if not wifi.isconnected() and not connect_wifi():
            return
        ensure_dns()
        ca = None
        if globals().get('MQTT_TLS', False):
            if not time_synced:
                sync_clock()
                if not time_synced:
                    return
            with open(globals().get('MQTT_CA_FILE', 'mqtt_ca.der'), 'rb') as cert:
                ca = cert.read()
        candidate = MQTTClient(DEVICE_ID, MQTT_HOST, MQTT_PORT,
                               MQTT_USERNAME or None, MQTT_PASSWORD or None,
                               tls_ca=ca)
        candidate.set_callback(mqtt_callback)
        import gc
        gc.collect()
        candidate.connect()
        candidate.subscribe(mqtt_topic("command"), qos=1)
        candidate.subscribe(mqtt_topic("measurement_ack"), qos=1)
        candidate.subscribe(mqtt_topic("alert"), qos=1)
        candidate.set_io_timeout(0.25)
        mqtt_ready = candidate
        candidate = None
    except Exception as exc:
        print("MQTT connect failed:", exc)
    finally:
        try:
            if candidate is not None:
                candidate.close()
        finally:
            mqtt_connecting = False


def connect_mqtt():
    global client, mqtt_online, last_mqtt_attempt, last_mqtt_ping
    global mqtt_connecting, mqtt_ready
    if mqtt_online or mqtt_connecting:
        return
    if mqtt_ready is not None:
        client, mqtt_ready = mqtt_ready, None
        mqtt_online = True
        last_mqtt_ping = time.ticks_ms()
        print("MQTT connected to {}:{}".format(MQTT_HOST, MQTT_PORT))
        try:
            publish_state()
            publish_auto_trip_alert()
        except Exception as exc:
            disconnect_mqtt(str(exc))
        return
    now = time.ticks_ms()
    if time.ticks_diff(now, last_mqtt_attempt) < 5000:
        return
    last_mqtt_attempt = now
    mqtt_connecting = True
    try:
        _thread.stack_size(8192)
        _thread.start_new_thread(connect_mqtt_worker, ())
    except Exception as exc:
        mqtt_connecting = False
        print("MQTT worker unavailable:", exc)


def poll_mqtt():
    global last_mqtt_ping
    if not mqtt_online or client is None:
        return
    try:
        if time.ticks_diff(time.ticks_ms(), last_mqtt_ping) >= 25000:
            client.ping()
            last_mqtt_ping = time.ticks_ms()
        client.check_msg()
        # A USB-only meter is still reachable. Never fabricate power samples.
        if time.ticks_diff(time.ticks_ms(), last_state_at) >= 15000:
            publish_state()
    except Exception as exc:
        print("MQTT disconnected:", exc)
        disconnect_mqtt("poll: " + str(exc))


def ensure_dns():
    # Some Windows hotspots give the station an IP but no DNS server.
    if wifi.ifconfig()[3] == "0.0.0.0":
        network.ipconfig(dns="8.8.8.8")


def sync_clock():
    global time_synced
    for host in ("time.google.com", "pool.ntp.org", "time.cloudflare.com"):
        try:
            ensure_dns()
            ntptime.host = host
            ntptime.timeout = 3
            ntptime.settime()
            # ESP32 can count seconds from 2000 instead of the Unix epoch.
            time_synced = time.gmtime()[0] >= 2024
            if time_synced:
                print("Clock synchronized:", utc_iso())
                return
        except Exception as exc:
            print("NTP unavailable:", exc)
        time.sleep_ms(1000)
    print("Clock not synchronized; relay commands will be rejected")


def connect_wifi():
    print("Connecting Wi-Fi:", WIFI_SSID)
    # ESP32 MicroPython can retain a half-initialized STA state after a soft
    # reset.  Clear it before connect so one transient radio error cannot
    # terminate main() and leave the device at the REPL prompt.
    try:
        wifi.active(True)
    except Exception as exc:
        print("Wi-Fi activate warning:", exc)
    try:
        if wifi.isconnected():
            print("Wi-Fi already connected:", wifi.ifconfig())
            sync_clock()
            return True
    except Exception as exc:
        print("Wi-Fi state warning:", exc)
    try:
        wifi.disconnect()
    except Exception:
        pass
    time.sleep_ms(200)
    try:
        wifi.connect(WIFI_SSID, WIFI_PASSWORD)
    except Exception as exc:
        print("Wi-Fi connect error:", exc)
        try:
            wifi.active(False)
            time.sleep_ms(300)
            wifi.active(True)
            wifi.connect(WIFI_SSID, WIFI_PASSWORD)
        except Exception as retry_exc:
            print("Wi-Fi retry error:", retry_exc)
            return False
    deadline = time.ticks_add(time.ticks_ms(), 15000)
    while not wifi.isconnected() and time.ticks_diff(deadline, time.ticks_ms()) > 0:
        time.sleep_ms(250)
    if wifi.isconnected():
        print("Wi-Fi connected:", wifi.ifconfig())
        sync_clock()
        return True
    else:
        print("Wi-Fi connection failed; check SSID/password")
        return False


def check_button(pin, state):
    current = pin.value()
    now = time.ticks_ms()
    if current != state["last"]:
        state["changed"] = now
        state["last"] = current
    if current == 0 and not state["pressed"] and time.ticks_diff(now, state["changed"]) >= 35:
        state["pressed"] = True
        return True
    if current != 0:
        state["pressed"] = False
    return False


def local_relay_request(requested_on):
    if auto_trip_latched and requested_on:
        show_error("blocked by auto trip")
        return
    set_relay(requested_on)
    print("LOCAL_RELAY:", "ON" if requested_on else "OFF")
    publish_state()
    beep(1200 if requested_on else 700, 80)
    show_live()


def enforce_safety(power, current):
    global over_tick, over_count, auto_trip_latched, trip_message, trip_id
    if auto_trip_latched or not relay_on:
        reset_count()
        return
    if power > HARD_W or current > HARD_A:
        trip_message = "Tu ngat: {} W / {} A, gioi han {} W / {} A".format(power, current, HARD_W, HARD_A)
    elif power > limit_w and current >= 0:
        now = time.ticks_ms()
        if over_tick is not None:
            gap = time.ticks_diff(now, over_tick)
            if gap < PERIOD - 500:
                return
            if gap > PERIOD + 1500:
                reset_count()
        over_tick = now
        over_count += 1
        if over_count < 5:
            return
        trip_message = "Tu ngat: 5 mau vuot {} W, mau cuoi {} W".format(limit_w, power)
    else:
        reset_count()
        return
    trip_id = "auto-trip-{}-{}".format(boot_session, sequence_no + 1)
    auto_trip_latched = True
    set_relay(False)
    show_alert("AUTO TRIP - relay OFF", True)
    try:
        publish_auto_trip_alert()
        publish_state()
    except Exception as exc:
        disconnect_mqtt(str(exc))


def publish_or_spool(data):
    if mqtt_online and client is not None:
        try:
            publish_json("measurement", data)
            return
        except Exception as exc:
            print("Measurement publish failed:", exc)
            disconnect_mqtt("measurement: " + str(exc))
    spool(data)


def read_and_publish():
    global pzem_status
    global sequence_no, previous_power, last_voltage, last_current
    global last_power, last_energy, last_pf, last_error, last_sample_at
    last_sample_at = time.ticks_ms()
    try:
        result = pzem.read()
        if not (0 <= result["power_w"] < float("inf") and 0 <= result["current_a"] < float("inf")):
            raise ValueError("invalid power/current")
    except Exception as exc:
        pzem_status = "unavailable"
        last_error = True
        print("PZEM read error:", exc)
        render()
        # Do not hammer a disconnected PZEM on every 50 ms loop.  Retrying at
        # the normal telemetry cadence leaves enough time for MQTT polling,
        # including incoming relay commands.
        reset_count()
        return

    pzem_status = "ok"
    last_error = False
    voltage = result["voltage_v"]
    current = result["current_a"]
    power = result["power_w"]
    energy = result["energy_kwh"]
    pf = result["pf"]
    was_learning = learning
    old_kind = load_kind
    track_load(power, current, pf, voltage)
    was_latched = auto_trip_latched
    enforce_safety(power, current)
    last_voltage, last_current = voltage, current
    last_power, last_energy, last_pf = power, energy, pf
    update_stats(energy)
    sequence_no += 1
    now = utc_iso()
    sample = {
        "sample_id": "{}:{}:{}".format(DEVICE_ID, boot_session, sequence_no),
        "device_id": DEVICE_ID,
        "boot_session": boot_session,
        "sequence_no": sequence_no,
        "measured_at": now,
        "timestamp_known": bool(time_synced),
        "received_at": now,
        "voltage_v": voltage,
        "current_a": current,
        "power_w": power,
        "energy_kwh": energy,
        "pf": pf,
        "power_delta_w": 0.0 if sequence_no == 1 else power - previous_power,
        "relay_on": relay_on,
        "startup": sequence_no == 1,
        "simulation": False,
    }
    previous_power = power
    publish_or_spool(sample)
    if (was_learning != learning or old_kind != load_kind or over_count or (was_latched and auto_trip_latched)) and mqtt_online:
        try:
            publish_state()
        except Exception as exc:
            disconnect_mqtt(str(exc))
    show_live()
    print("sample #{}: V={:.1f} V, I={:.3f} A, P={:.1f} W, E={:.3f} kWh, PF={:.2f}, relay={}".format(
        sequence_no, voltage, current, power, energy, pf, "ON" if relay_on else "OFF"))


def report_pzem_disabled():
    """Keep network-only bench tests quiet when AC/PZEM is not connected."""
    global last_sample_at
    last_sample_at = time.ticks_ms()


def main():
    global last_sample_at
    set_relay(False)
    load_stats()
    render()
    print("EnergyOS MicroPython meter", DEVICE_ID)
    print("MQTT {}:{}; PZEM RX={} TX={}".format(MQTT_HOST, MQTT_PORT, PZEM_RX_PIN, PZEM_TX_PIN))
    last_sample_at = time.ticks_add(time.ticks_ms(), -PERIOD)
    button_on_state = {"last": button_on.value(), "changed": time.ticks_ms(), "pressed": False}
    button_off_state = {"last": button_off.value(), "changed": time.ticks_ms(), "pressed": False}

    while True:
        if selected_kind and not relay_on and time.ticks_diff(time.ticks_ms(),selected_at) >= 120000:
            choose_profile("", 0)
        if check_button(button_on, button_on_state):
            local_relay_request(True)
        if check_button(button_off, button_off_state):
            local_relay_request(False)

        if USE_PZEM and time.ticks_diff(time.ticks_ms(), last_sample_at) >= PERIOD:
            read_and_publish()
        if mqtt_online and not wifi.isconnected():
            disconnect_mqtt("wifi_lost")
        connect_mqtt()
        poll_mqtt()
        flush_spool()

        if not USE_PZEM:
            report_pzem_disabled()
        save_stats()
        time.sleep_ms(50)


main()
