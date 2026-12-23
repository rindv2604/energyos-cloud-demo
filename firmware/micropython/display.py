"""Minimal ST7735 160x128 display driver used by the MicroPython port."""

from machine import Pin, SPI
import framebuf


# 5x7 ASCII font.  The meter screen deliberately uses ASCII labels so it can
# be rendered without a large Unicode font table.
FONT = {
    " ": (0, 0, 0, 0, 0), "-": (8, 8, 8, 8, 8), ".": (0, 96, 96, 0, 0),
    ":": (0, 54, 54, 0, 0), "/": (2, 4, 8, 16, 32),
    "0": (62, 81, 73, 69, 62), "1": (0, 66, 127, 64, 0),
    "2": (98, 81, 73, 73, 70), "3": (34, 65, 73, 73, 54),
    "4": (24, 20, 18, 127, 16), "5": (47, 73, 73, 73, 49),
    "6": (60, 74, 73, 73, 48), "7": (1, 113, 9, 5, 3),
    "8": (54, 73, 73, 73, 54), "9": (6, 73, 73, 41, 30),
    "A": (126, 9, 9, 9, 126), "B": (127, 73, 73, 73, 54),
    "C": (62, 65, 65, 65, 34), "D": (127, 65, 65, 34, 28),
    "E": (127, 73, 73, 73, 65), "F": (127, 9, 9, 9, 1),
    "G": (62, 65, 73, 73, 122), "H": (127, 8, 8, 8, 127),
    "I": (0, 65, 127, 65, 0), "J": (32, 64, 65, 63, 1),
    "K": (127, 8, 20, 34, 65), "L": (127, 64, 64, 64, 64),
    "M": (127, 2, 12, 2, 127), "N": (127, 4, 8, 16, 127),
    "O": (62, 65, 65, 65, 62), "P": (127, 9, 9, 9, 6),
    "Q": (62, 65, 81, 33, 94), "R": (127, 9, 25, 41, 70),
    "S": (70, 73, 73, 73, 49), "T": (1, 1, 127, 1, 1),
    "U": (63, 64, 64, 64, 63), "V": (31, 32, 64, 32, 31),
    "W": (127, 32, 24, 32, 127), "X": (99, 20, 8, 20, 99),
    "Y": (7, 8, 112, 8, 7), "Z": (97, 81, 73, 69, 67),
}


class Display:
    WIDTH = 160
    HEIGHT = 128
    ROW_HEIGHT = 8
    BLACK = 0x0000
    WHITE = 0xFFFF
    GREEN = 0x07E0
    YELLOW = 0xFFE0
    RED = 0xF800
    GRAY = 0x8410
    CYAN = 0x07FF

    def __init__(self, sclk, mosi, cs, dc, rst):
        self.spi = SPI(2, baudrate=16_000_000, polarity=0, phase=0,
                       sck=Pin(sclk), mosi=Pin(mosi), miso=Pin(19))
        self.cs = Pin(cs, Pin.OUT, value=1)
        self.dc = Pin(dc, Pin.OUT, value=1)
        self.rst = Pin(rst, Pin.OUT, value=1)
        # Keep the ESP32 heap available for TLS by buffering one text row.
        self.buffer = bytearray(self.WIDTH * self.ROW_HEIGHT * 2)
        self.fb = framebuf.FrameBuffer(self.buffer, self.WIDTH, self.ROW_HEIGHT, framebuf.RGB565)
        self._init_panel()
        self.clear()

    def _write(self, command, data=b""):
        self.cs.value(0)
        self.dc.value(0)
        self.spi.write(bytes((command,)))
        if data:
            self.dc.value(1)
            self.spi.write(data)
        self.cs.value(1)

    def _init_panel(self):
        self.rst.value(0)
        import time
        time.sleep_ms(50)
        self.rst.value(1)
        time.sleep_ms(120)
        self._write(0x01)
        time.sleep_ms(150)
        self._write(0x11)
        time.sleep_ms(120)
        self._write(0x3A, b"\x05")
        self._write(0x36, b"\x68")
        self._write(0xB1, b"\x01\x2C\x2D")
        self._write(0xB2, b"\x01\x2C\x2D")
        self._write(0xB3, b"\x01\x2C\x2D\x01\x2C\x2D")
        self._write(0xB4, b"\x07")
        self._write(0xC0, b"\xA2\x02\x84")
        self._write(0xC1, b"\xC5")
        self._write(0xC2, b"\x0A\x00")
        self._write(0xC3, b"\x8A\x2A")
        self._write(0xC4, b"\x8A\xEE")
        self._write(0xC5, b"\x0E")
        self._write(0xE0, b"\x02\x1C\x07\x12\x37\x32\x29\x2D\x29\x25\x2B\x39\x00\x01\x03\x10")
        self._write(0xE1, b"\x03\x1D\x07\x06\x2E\x2C\x29\x2D\x2E\x2E\x37\x3F\x00\x00\x02\x10")
        self._write(0x13)
        self._write(0x29)

    def _window(self, x0, y0, x1, y1):
        self._write(0x2A, bytes((0, x0, 0, x1)))
        self._write(0x2B, bytes((0, y0, 0, y1)))
        self.cs.value(0)
        self.dc.value(0)
        self.spi.write(b"\x2C")
        self.dc.value(1)

    def clear(self):
        self.fb.fill(self.BLACK)
        self._window(0, 0, self.WIDTH - 1, self.HEIGHT - 1)
        for _ in range(self.HEIGHT // self.ROW_HEIGHT):
            self.spi.write(self.buffer)
        self.cs.value(1)

    def _line(self, y, rows, label, scale, color, bg=BLACK):
        # Paint larger glyphs in eight-pixel strips, without a full framebuffer.
        while scale > 1 and 6 * scale * len(label) > self.WIDTH:
            scale -= 1
        x0 = (self.WIDTH - (6 * len(label) - 1) * scale) // 2
        top = (rows * 8 - 7 * scale) // 2
        ink = ((color & 255) << 8) | (color >> 8)
        paper = ((bg & 255) << 8) | (bg >> 8)
        for i in range(rows):
            self.fb.fill(paper)
            x = x0
            for ch in label:
                glyph = FONT.get(ch, FONT[" "])
                for col, bits in enumerate(glyph):
                    for j in range(7):
                        dy = top + j * scale - i * 8
                        if -scale < dy < 8 and bits & (1 << j):
                            self.fb.fill_rect(x + col * scale, max(0, dy), scale,
                                              min(8, dy + scale) - max(0, dy), ink)
                x += 6 * scale
            self._window(0, y + i * 8, self.WIDTH - 1, y + i * 8 + 7)
            self.spi.write(self.buffer)
            self.cs.value(1)

    def render(self, voltage, current, power, energy, relay_on, mqtt_online, error=False, alert=False):
        state = "ON" if relay_on else "OFF"
        net = "MQTT OK" if mqtt_online else "MQTT --"
        self._line(0, 2, state + "   " + net, 2,
                   self.GREEN if mqtt_online else self.YELLOW, 0x10E5)
        watts = "--" if power is None else "{:.1f}".format(power)
        volts = "--" if voltage is None else "{:.1f}".format(voltage)
        amps = "--" if current is None else "{:.3f}".format(current)
        kwh = "--" if energy is None else "{:.3f}".format(energy)
        # Preserve the last readings on timeout, marked as stale.
        self._line(16, 3, "P:" + watts + " W", 3, self.CYAN)
        self._line(40, 3, "U:" + volts + " V", 3, self.WHITE, 0x10C4)
        self._line(64, 3, "I:" + amps + " A", 3, self.WHITE)
        self._line(88, 3, "E:" + kwh + " KWH", 2, self.YELLOW, 0x10C4)
        note = "PZEM ERROR" if error else "PZEM WAIT" if power is None else "PZEM OK"
        if error and power is not None:
            note = "ERR LAST DATA"
        if alert:
            note = "ALERT ERR" if error else "ALERT"
        self._line(112, 2, note, 2, self.YELLOW if error or alert else self.CYAN, 0x10E5)
