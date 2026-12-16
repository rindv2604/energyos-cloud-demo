def topic(device_id: str, kind: str) -> str:
    return f"energy/{device_id}/{kind}"


MEASUREMENT = "measurement"
MEASUREMENT_ACK = "measurement_ack"
STATE = "state"
COMMAND = "command"
COMMAND_ACK = "command_ack"
ALERT = "alert"

