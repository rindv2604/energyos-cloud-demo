"""Small PZEM-004T v3 reader for MicroPython.

The PZEM uses Modbus RTU over UART.  The default address is 0xF8 and the
read-input-register response contains voltage, current, power, energy,
frequency, power factor and alarm fields.
"""

from time import ticks_add, ticks_diff, ticks_ms, sleep_ms


def _crc16(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return bytes((crc & 0xFF, (crc >> 8) & 0xFF))


def _u16(data, index):
    return (data[index] << 8) | data[index + 1]


def _u32(data, index):
    # PZEM sends the low 16-bit Modbus register first, then the high register.
    return (data[index + 2] << 24) | (data[index + 3] << 16) | (data[index] << 8) | data[index + 1]


class PZEM004T:
    def __init__(self, uart, address=0xF8):
        self.uart = uart
        self.address = address

    def _request(self):
        command = bytes((self.address, 0x04, 0x00, 0x00, 0x00, 0x0A))
        self.uart.read()
        self.uart.write(command + _crc16(command))

        frame = bytearray()
        deadline = ticks_add(ticks_ms(), 1000)
        while ticks_diff(deadline, ticks_ms()) > 0 and len(frame) < 25:
            waiting = self.uart.any()
            if waiting:
                frame.extend(self.uart.read(waiting))
            else:
                sleep_ms(5)
        if len(frame) < 25:
            raise OSError("PZEM response timeout")
        frame = bytes(frame[:25])
        if frame[0] != self.address or frame[1] != 0x04 or frame[2] != 20:
            raise ValueError("invalid PZEM response")
        if frame[-2:] != _crc16(frame[:-2]):
            raise ValueError("PZEM CRC error")
        return frame

    def read(self):
        frame = self._request()
        return {
            "voltage_v": _u16(frame, 3) / 10.0,
            "current_a": _u32(frame, 5) / 1000.0,
            "power_w": _u32(frame, 9) / 10.0,
            "energy_kwh": _u32(frame, 13) / 1000.0,
            "frequency_hz": _u16(frame, 17) / 10.0,
            "pf": _u16(frame, 19) / 100.0,
            "alarm": _u16(frame, 21),
        }
