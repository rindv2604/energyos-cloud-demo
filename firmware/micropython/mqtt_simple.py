"""Tiny MQTT 3.1.1 client for MicroPython.

It supports the operations needed by EnergyOS: connect, publish, subscribe
and non-blocking message polling.  It keeps the dependency self-contained so
the files can be uploaded directly with Thonny.
"""

import gc
import time
import struct
import usocket as socket


class MQTTException(Exception):
    pass


class MQTTClient:
    def __init__(self, client_id, server, port=1883, user=None, password=None, keepalive=60, tls_ca=None):
        self.client_id = client_id.encode() if isinstance(client_id, str) else client_id
        self.server = server
        self.port = port
        self.user = user.encode() if isinstance(user, str) and user else user
        self.password = password.encode() if isinstance(password, str) and password else password
        self.keepalive = keepalive
        self.tls_ca = tls_ca
        self.poller = None
        self.sock = None
        self.transport = None
        self.io_timeout = 5
        self.cb = None
        self.pid = 0

    @staticmethod
    def _encode_remaining(length):
        output = bytearray()
        while True:
            digit = length % 128
            length //= 128
            if length:
                digit |= 0x80
            output.append(digit)
            if not length:
                return bytes(output)

    @staticmethod
    def _pack_string(value):
        return struct.pack("!H", len(value)) + value

    def _next_pid(self):
        self.pid = (self.pid % 65535) + 1
        return self.pid

    def set_callback(self, callback):
        self.cb = callback

    def connect(self, clean_session=True):
        try:
            self._connect(clean_session)
        except Exception:
            self.close()
            raise

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            finally:
                self.sock = None
                self.transport = None
                self.poller = None

    def set_io_timeout(self, seconds):
        self.transport.settimeout(seconds)
        self.io_timeout = seconds

    def _connect(self, clean_session):
        self.sock = self.transport = socket.socket()
        self.sock.settimeout(5)
        self.sock.connect(socket.getaddrinfo(self.server, self.port)[0][-1])
        if self.tls_ca is not None:
            import select
            import ssl
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.verify_mode = ssl.CERT_REQUIRED
            context.load_verify_locations(cadata=self.tls_ca)
            gc.collect()
            self.sock = context.wrap_socket(self.sock, server_hostname=self.server)
            self.poller = select.poll()
            self.poller.register(self.sock, select.POLLIN)
        flags = 2 if clean_session else 0
        if self.user is not None:
            flags |= 0x80
            if self.password is not None:
                flags |= 0x40
        variable = self._pack_string(b"MQTT") + bytes((4, flags)) + struct.pack("!H", self.keepalive)
        payload = self._pack_string(self.client_id)
        if self.user is not None:
            payload += self._pack_string(self.user)
            if self.password is not None:
                payload += self._pack_string(self.password)
        self.sock.write(b"\x10" + self._encode_remaining(len(variable) + len(payload)) + variable + payload)
        response = self._read_packet()
        if response[0] != 0x20 or len(response[1]) < 2 or response[1][1] != 0:
            raise MQTTException("MQTT connection refused")

    def disconnect(self):
        if self.sock:
            try:
                self.sock.write(b"\xE0\x00")
            finally:
                self.close()

    def ping(self):
        self.sock.write(b"\xC0\x00")

    def publish(self, topic, msg, retain=False, qos=0):
        if isinstance(topic, str):
            topic = topic.encode()
        if isinstance(msg, str):
            msg = msg.encode()
        flags = (qos << 1) | (1 if retain else 0)
        variable = self._pack_string(topic)
        if qos:
            variable += struct.pack("!H", self._next_pid())
        packet = variable + msg
        self.sock.write(bytes((0x30 | flags,)) + self._encode_remaining(len(packet)) + packet)
        if qos:
            packet_type, data = self._read_packet()
            if packet_type != 0x40:
                raise MQTTException("MQTT publish acknowledgement missing")

    def subscribe(self, topic, qos=0):
        if isinstance(topic, str):
            topic = topic.encode()
        pid = self._next_pid()
        packet = struct.pack("!H", pid) + self._pack_string(topic) + bytes((qos,))
        self.sock.write(b"\x82" + self._encode_remaining(len(packet)) + packet)
        packet_type, data = self._read_packet()
        if packet_type != 0x90 or len(data) != 3 or data[0:2] != struct.pack("!H", pid) or data[2] not in (0, 1):
            raise MQTTException("MQTT subscription failed")

    def _read_remaining(self):
        multiplier = 1
        value = 0
        while True:
            byte = self.sock.read(1)
            if not byte:
                raise OSError("MQTT socket closed")
            digit = byte[0]
            value += (digit & 127) * multiplier
            if not digit & 128:
                return value
            multiplier *= 128
            if multiplier > 128 * 128 * 128:
                raise MQTTException("invalid MQTT packet length")

    def _read_packet(self):
        first = self.sock.read(1)
        if not first:
            raise OSError("MQTT socket closed")
        packet_type = first[0]
        remaining = self._read_remaining()
        if remaining > 8192:
            raise MQTTException("MQTT packet too large")
        deadline = time.ticks_add(time.ticks_ms(), int(self.io_timeout * 1000))
        data = bytearray()
        while len(data) < remaining:
            if time.ticks_diff(deadline, time.ticks_ms()) <= 0:
                raise OSError("MQTT packet read timeout")
            chunk = self.sock.read(remaining - len(data))
            if not chunk:
                raise OSError("incomplete MQTT packet")
            data.extend(chunk)
        return packet_type, bytes(data)

    def wait_msg(self):
        packet_type, data = self._read_packet()
        kind = packet_type & 0xF0
        if kind == 0xD0:
            return
        if kind != 0x30:
            return
        topic_length = struct.unpack("!H", data[:2])[0]
        index = 2
        topic = data[index:index + topic_length]
        index += topic_length
        qos = (packet_type >> 1) & 3
        packet_id = None
        if qos:
            packet_id = data[index:index + 2]
            index += 2
        if self.cb:
            self.cb(topic, data[index:])
        if qos == 1 and packet_id:
            self.sock.write(b"@\x02" + packet_id)

    def check_msg(self):
        if not self.sock:
            return
        if self.poller is not None:
            if self.poller.poll(0):
                self.wait_msg()
            return
        # Keep the normal socket timeout for publish/disconnect operations.
        # Leaving the socket in non-blocking mode after one poll makes the
        # next write/read fail intermittently on ESP32 and causes a reconnect
        # loop, which can drop commands sent from the dashboard.
        self.sock.settimeout(0)
        try:
            self.wait_msg()
        except OSError:
            pass
        finally:
            self.sock.settimeout(self.io_timeout)
