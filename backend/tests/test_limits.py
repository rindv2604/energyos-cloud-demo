import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from backend.app.insights import identify, insights, VN


def controller(tmp_path):
    # Run the production functions without importing the board drivers.
    tree = ast.parse((Path(__file__).parents[2]/"firmware/micropython/main.py").read_text("utf8"))
    constants = [n for n in tree.body if isinstance(n,ast.Assign) and
                 getattr(n.targets[0],"id",None) in ("MARGIN_W","LAMP_LIMIT_W","FAN_LIMIT_W","APPLIANCES","RF_LABELS","RF_REFERENCE","rf_window")]
    tree.body = constants + [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in
                 ("connect_mqtt","rf_predict","rf_observe","read_profiles","choose_profile","observe_profile","clear_profile","match_load","track_load","enforce_safety","reset_count","configure_limit","set_relay",
                  "reset_ready","reset_protection","on_command")]
    import os
    clock = SimpleNamespace(ticks_ms=lambda: clock.now, ticks_diff=lambda a,b:a-b, now=0)
    import json
    fw = dict(selected_kind="",selected_at=0,selected_w=0,learning=False,window=[],learned={},
              profile_file=str(tmp_path/"profiles.json"),json=json,auto_limit=False, manual_w=900, sequence_no=1, boot_session="boot", time=clock, os=os, limit_w=900, HARD_W=2500, HARD_A=10, PERIOD=5000,
              relay_on=True, relay=Mock(), status_led=Mock(), RELAY_ACTIVE_HIGH=False,
              limit_file=str(tmp_path/"limit"), auto_trip_latched=False,
              publish_auto_trip_alert=Mock(), publish_state=Mock(), show_alert=Mock())
    exec(compile(tree,"controller","exec"),fw)
    fw["RF_FILE"]=str(Path(__file__).parents[2]/"firmware/micropython/rf1.bin")
    fw["clear_profile"]()
    fw["reset_count"]()
    return fw


def test_trip(tmp_path):
    fw = controller(tmp_path)
    def sample(w, delta=5000):
        fw["time"].now += delta
        fw["enforce_safety"](w,4)
    for _ in range(4):
        sample(901)
    assert fw["relay_on"] and fw["over_count"] == 4
    sample(900)
    assert fw["over_count"] == 0
    sample(901)
    sample(901,10000)
    assert fw["over_count"] == 1
    assert not fw["configure_limit"](3680)
    assert fw["configure_limit"](800) and fw["over_count"] == 0
    assert (tmp_path/"limit").read_text()=="800"
    for _ in range(4):
        sample(801)
    assert fw["relay_on"]
    sample(801)
    sample(801)
    assert not fw["relay_on"] and fw["auto_trip_latched"]
    fw["publish_auto_trip_alert"].assert_called_once()


def test_instant(tmp_path):
    for power,current in [(2501,9),(1000,10.01)]:
        fw = controller(tmp_path)
        fw["enforce_safety"](power,current)
        assert not fw["relay_on"]


def test_identify():
    now = datetime.now(timezone.utc)
    for power,current,pf,label in [(18,.12,.66,"Đèn"),(41,.185,.96,"Senko"),(88,.5,.7,"Chưa")]:
        rows = [dict(ts=(now-timedelta(seconds=i*5)).isoformat(), relay_on=True,
                     boot_session="boot", power_w=power,current_a=current,pf=pf) for i in range(3)]
        assert label in identify(rows,now)


def test_month(system):
    db,_=system
    start = datetime.now(VN).replace(hour=0,minute=0,second=0,microsecond=0)-timedelta(days=7)
    assert insights(db,"lamp",2500)["forecast"]["kwh"] is None
    with db.connect() as conn:
        for i in range(7*1440):
            ts = (start+timedelta(minutes=i)).astimezone(timezone.utc).isoformat()
            conn.execute("""INSERT INTO measurements(sample_id,device_id,boot_session,sequence_no,
                received_at,measured_at,voltage_v,current_a,power_w,energy_kwh,pf,relay_on)
                VALUES (?,'lamp','b',?,?,?,220,1,220,?,1,1)""",(str(i),i,ts,ts,i/1440))
    f = insights(db,"lamp",2500)["forecast"]
    assert f["days"] == 7 and 27 < f["kwh"] <= 31
    assert f["cost"] == round(2500*f["kwh"])


def test_command_requires_control_and_respects_firmware_cap(system,monkeypatch):
    from fastapi.testclient import TestClient
    from backend.app import main
    import json
    db,_ = system
    device = "esp32-meter-02"
    db.update_device_state(device, {"limit_w": 400, "hard_w": 1200}, datetime.now(VN).isoformat())
    monkeypatch.setattr(main,"db",db)
    monkeypatch.setattr(main,"settings",SimpleNamespace(web_control_enabled=True))
    client = TestClient(main.app)
    mqtt = Mock()
    mqtt.publish.return_value.rc = 0
    monkeypatch.setattr(main,"bridge",SimpleNamespace(client=mqtt))
    url = "/api/commands/"+device
    command = dict(action="SET_LIMIT",limit_w=900)
    assert client.post(url,json=command).status_code == 401
    monkeypatch.setitem(main._control_sessions,"Bearer unit-test",float("inf"))
    client.headers["Authorization"]="Bearer unit-test"
    for bad in (0,-1,1400,True,2.5):
        assert client.post(url,json=dict(command,limit_w=bad)).status_code == 422
    mode=dict(action="SET_LIMIT",limit_w=400,auto_limit=True)
    assert client.post(url,json=mode).status_code == 409
    mqtt.publish.assert_not_called()
    assert client.post(url,json=command).status_code == 200
    topic,payload = mqtt.publish.call_args.args
    data = json.loads(payload)
    assert topic == "energy/"+device+"/command"
    assert data["limit_w"]==900 and data["expires_at"] and "relay_on" not in data
    status = dict(auto_limit=False,manual_w=400,hard_w=1200,relay_on=True)
    db.update_device_state(device,status,datetime.now(VN).isoformat())
    assert client.post(url,json=mode).status_code == 409
    status["relay_on"]=False
    db.update_device_state(device,status,datetime.now(VN).isoformat())
    assert client.post(url,json=mode).status_code == 200
    assert json.loads(mqtt.publish.call_args.args[1])["auto_limit"] is True


def test_reset_off_and_new_trip(tmp_path):
    import json
    fw = controller(tmp_path)
    fw.update(time_synced=True, cached_command=lambda _:None, cache_command=Mock(),
              utc_iso=lambda:"now", parse_iso=lambda _:100, now_epoch=lambda:90,
              mqtt_online=False, DEVICE_ID="esp32-meter-02", json=json,
              show_live=Mock(), show_error=Mock(), pzem_status="ok", last_power=0,
              last_current=0, last_sample_at=0)
    fw["enforce_safety"](2600,9)
    first=fw["trip_id"]
    fw["auto_trip_published"]=True
    fw["relay"].reset_mock()
    reset=dict(command_id="one", action="RESET_PROTECTION", trip_id=first)
    for invalid in [dict(trip_id="old"),dict(relay_on=True)]:
        fw["on_command"]({**reset,**invalid})
        assert fw["auto_trip_latched"]
    for field,value in [("last_power",1),("last_current",.01),("last_sample_at",-20000),
                        ("pzem_status","unavailable")]:
        previous=fw[field]
        fw[field]=value
        fw["on_command"](reset)
        assert fw["auto_trip_latched"]
        fw[field]=previous
    fw["on_command"](reset)
    ack=json.loads(fw["cache_command"].call_args.args[1])
    assert ack["accepted"] and ack["reason"]=="reset_off" and not ack["relay_on"]
    fw["relay"].value.assert_called_once_with(1)  # active low, OFF
    assert not fw["relay_on"] and not fw["auto_trip_latched"] and not fw["auto_trip_published"]
    assert not fw["trip_id"] and fw["limit_w"]==900 and fw["over_count"]==0
    fw["sequence_no"]+=1
    fw["set_relay"](True)
    fw["enforce_safety"](2600,9)
    assert fw["trip_id"]!=first
    fw["on_command"](reset)
    assert fw["auto_trip_latched"] and not fw["relay_on"]


def test_reset_requires_current_trip_and_auth(system,monkeypatch):
    import json
    from fastapi.testclient import TestClient
    from backend.app import main
    db,_=system
    device="esp32-meter-02"
    client=TestClient(main.app)
    mqtt=Mock()
    mqtt.publish.return_value.rc=0
    monkeypatch.setattr(main,"db",db)
    monkeypatch.setattr(main,"settings",SimpleNamespace(web_control_enabled=True))
    monkeypatch.setattr(main,"bridge",SimpleNamespace(client=mqtt))
    url="/api/commands/"+device
    command=dict(action="RESET_PROTECTION",trip_id="event")
    assert client.post(url,json=command).status_code==401
    monkeypatch.setitem(main._control_sessions,"Bearer test-reset",float("inf"))
    client.headers["Authorization"]="Bearer test-reset"
    now=datetime.now(timezone.utc).isoformat()
    status=dict(created_at=now,reset_ready=True,reset_supported=True,relay_on=False,
                auto_trip_latched=True,trip_id="event")
    for invalid in [dict(reset_supported=False),dict(trip_id="other"),dict(relay_on=True),
                    dict(reset_ready=False),dict(created_at="2020-01-01T00:00:00Z")]:
        db.update_device_state(device,{**status,**invalid},now)
        assert client.post(url,json=command).status_code==409
    db.update_device_state(device,status,now)
    assert client.post(url,json=dict(command,relay_on=True)).status_code==422
    mqtt.publish.assert_not_called()
    assert client.post(url,json=command).status_code==200
    payload=json.loads(mqtt.publish.call_args.args[1])
    assert payload["action"]=="RESET_PROTECTION" and payload["trip_id"]=="event"
    assert "relay_on" not in payload and payload["expires_at"]


def test_auto_profile(tmp_path):
    fw=controller(tmp_path)
    fw["set_relay"](False)
    assert fw["configure_limit"](15)
    assert fw["configure_limit"](15, True)
    assert (tmp_path/"limit").read_text()=="auto:15"
    assert fw["limit_w"]==15
    assert fw["configure_limit"](100, True)
    assert fw["auto_limit"] and fw["limit_w"]==100
    def measure(w,a,pf,n):
        for _ in range(n):
            fw["time"].now+=5000
            fw["track_load"](w,a,pf,230)
            fw["enforce_safety"](w,a)
    for w,a,pf in [(41.1,.186,.96),(47,.213,.96)]:
        fw["set_relay"](True)
        measure(w,a,pf,2)
        assert fw["over_count"] == 0
        assert fw["limit_w"]==100
        measure(w,a,pf,10)
        assert fw["load_kind"]=="fan" and fw["limit_w"]==97 and fw["over_count"]==0
        assert not fw["configure_limit"](15,False)
        fw["set_relay"](False)
        assert fw["limit_w"]==100 and not fw["load_kind"]
    fw["set_relay"](True)
    measure(18,.12,.66,3)
    assert fw["limit_w"]==70 and fw["load_kind"]=="light"
    measure(70,.32,.95,10)
    assert fw["over_count"]==0
    measure(71,.325,.95,4)
    assert fw["limit_w"]==70 and fw["over_count"]==4
    measure(71,.325,.95,1)
    assert fw["auto_trip_latched"] and not fw["relay_on"]


def test_mismatch_and_manual(tmp_path):
    for auto,w,a,pf in [(True,47,.31,.66),(False,47,.213,.96)]:
        fw=controller(tmp_path)
        fw["set_relay"](False)
        fw["configure_limit"](15)
        fw["configure_limit"](15,auto)
        fw["set_relay"](True)
        for _ in range(10):
            fw["time"].now+=5000
            fw["track_load"](w,a,pf,230)
            fw["enforce_safety"](w,a)
        assert fw["auto_trip_latched"] and fw["limit_w"]==15 and not fw["relay_on"]


def test_fan_limit_boundary(tmp_path):
    fw=controller(tmp_path)
    fw["set_relay"](False)
    assert fw["configure_limit"](97) and fw["configure_limit"](97,True)
    fw["set_relay"](True)
    for w in [47]*3+[97]*10+[98]*4:
        fw["time"].now+=5000
        fw["track_load"](w,w/(230*.96),.96,230)
        fw["enforce_safety"](w,w/(230*.96))
    assert fw["limit_w"]==97 and fw["over_count"]==4 and fw["relay_on"]
    fw["time"].now+=5000
    fw["enforce_safety"](98,.45)
    assert fw["auto_trip_latched"] and not fw["relay_on"]


def test_household_profiles(tmp_path):
    # Synthetic only. No relay or real load is involved.
    fw=controller(tmp_path)
    fw['set_relay'](False)
    assert fw['configure_limit'](900,True)
    assert not fw['choose_profile']('unknown',50)
    assert not fw['choose_profile']('kettle',2451)
    for key,rated in zip(fw['APPLIANCES'],[25,65,1500,450,700,160]):
        assert fw['choose_profile'](key,rated)
        assert fw['limit_w']==min(900,rated+50) and not fw['relay_on']
        fw['set_relay'](True)
        assert not fw['choose_profile']('',0)
        w=rated*.8
        for i in range(3):
            fw['time'].now+=5000
            fw['track_load'](w,w/230,1,230)
        assert not fw['learning'] and fw['learned'][key][0]==rated
        fw['set_relay'](False)
        assert not fw['selected_kind'] and fw['limit_w']==900
    loaded=controller(tmp_path)
    loaded['set_relay'](False)
    loaded['read_profiles']()
    assert len(loaded['learned'])==6
    assert loaded['configure_limit'](900,True)
    loaded['set_relay'](True)
    for i in range(3):
        loaded['time'].now+=5000
        loaded['track_load'](52,52/230,1,230)
    assert loaded['load_kind']=='laptop' and loaded['limit_w']==115
    loaded['set_relay'](False)
    assert loaded['choose_profile']('desktop',450)
    loaded['time'].now+=121000
    loaded['set_relay'](True)
    assert not loaded['selected_kind'] and loaded['limit_w']==900


def test_household_api(system,monkeypatch):
    import json
    from fastapi.testclient import TestClient
    from backend.app import main
    db,_=system
    device='esp32-meter-02'
    client=TestClient(main.app)
    mqtt=Mock()
    mqtt.publish.return_value.rc=0
    monkeypatch.setattr(main,'db',db)
    monkeypatch.setattr(main,'settings',SimpleNamespace(web_control_enabled=True))
    monkeypatch.setattr(main,'bridge',SimpleNamespace(client=mqtt))
    url='/api/commands/'+device
    command=dict(action='SET_PROFILE',profile='laptop',rated_w=65)
    assert client.post(url,json=command).status_code==401
    monkeypatch.setitem(main._control_sessions,'Bearer profile-test',float('inf'))
    client.headers['Authorization']='Bearer profile-test'
    now=datetime.now(timezone.utc).isoformat()
    status=dict(created_at=now,auto_limit=True,relay_on=False,profiles={},hard_w=2500)
    db.update_device_state(device,status,now)
    for invalid in [dict(profile='tv'),dict(rated_w=True),dict(rated_w=2451),dict(relay_on=True)]:
        assert client.post(url,json={**command,**invalid}).status_code==422
    mqtt.publish.assert_not_called()
    for kind in main.profile_registry.data['appliances']:
        assert client.post(url,json=dict(command,profile=kind)).status_code==200
        data=json.loads(mqtt.publish.call_args.args[1])
        assert data['profile']==kind and 'relay_on' not in data
    db.update_device_state(device,dict(status,selected_kind='laptop',relay_on=True),now)
    assert client.post(url,json=command).status_code==409
    assert client.get('/api/ai/info').json()['load_kind']=='laptop'


def test_household_rf(tmp_path):
    # Smoke vectors, not a validation set. Cross-validation is in ai/household.
    for kind, values, limit in [
        ("phone_charger",[4,4,4,2,2],56),
        ("laptop",[19,30,17,19,21],85),
        ("desktop",[124,102,156,136,136],183),
        ("kettle",[1808,1793,1789,1791,1789],900),
        ("fridge",[75,73,73,73,73],186),
        ("rice_cooker",[976,975,974,974,976],900),
        ("",[2]*5,900),
    ]:
        fw=controller(tmp_path)
        fw["auto_limit"]=True
        fw["clear_profile"]()
        for i,w in enumerate(values):
            assert fw["limit_w"]==900 and not fw["load_kind"]
            fw["time"].now+=5000
            fw["track_load"](w,w/230,1,230)
        assert fw["load_kind"]==kind and fw["limit_w"]==limit
        assert fw["relay_on"]
        fw["set_relay"](False)
        assert not fw["rf_window"] and not fw["load_kind"] and not fw["rf_score"]


def test_rf_cannot_bypass_trip(tmp_path):
    for auto in [True,False]:
        fw=controller(tmp_path)
        fw.update(auto_limit=auto,manual_w=50)
        fw["clear_profile"]()
        for i in range(10):
            fw["time"].now+=5000
            fw["track_load"](1800,1800/230,1,230)
            assert fw["limit_w"]<=50
            fw["enforce_safety"](1800,1800/230)
        assert fw["auto_trip_latched"] and not fw["relay_on"]


def test_broker_reconnect_does_not_interrupt_trip(tmp_path):
    fw = controller(tmp_path)
    worker = Mock()
    fw.update(auto_limit=True, manual_w=50, mqtt_online=False, client=None,
              mqtt_connecting=False, mqtt_ready=None, last_mqtt_attempt=-5000,
              _thread=worker, connect_mqtt_worker=Mock())
    fw["clear_profile"]()
    for expected in range(1, 6):
        fw["time"].now += 5000
        fw["connect_mqtt"]()
        fw["enforce_safety"](100, 0.5)
        if expected < 5:
            assert fw["relay_on"] and fw["over_count"] == expected
    worker.start_new_thread.assert_called_once_with(fw["connect_mqtt_worker"], ())
    assert fw["auto_trip_latched"] and not fw["relay_on"]
    assert "5 mau" in fw["trip_message"]


def test_recognition_keeps_sampling_after_invalid_and_rejected_windows(tmp_path):
    fw = controller(tmp_path)
    fw.update(auto_limit=True, manual_w=100)
    fw["clear_profile"]()
    predictions = Mock(side_effect=[("", 74, 6), ("phone_charger", 86, 6)])
    fw["rf_predict"] = predictions
    for _ in range(5):
        fw["time"].now += 5000
        fw["track_load"](2.5, 0, 1, 220)
    predictions.assert_not_called()
    for _ in range(5):
        fw["time"].now += 5000
        fw["track_load"](2.5, 0.025, 0.45, 220)
    assert fw["load_kind"] == "" and fw["rf_score"] == 74 and fw["limit_w"] == 100
    fw["time"].now += 5000
    fw["track_load"](2.5, 0.025, 0.45, 220)
    assert fw["load_kind"] == "phone_charger" and fw["rf_score"] == 86 and fw["limit_w"] == 56
    assert all(len(call.args[0]) == 5 for call in predictions.call_args_list)
