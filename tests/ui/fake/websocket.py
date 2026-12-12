"""A minimal WebSocket server side (RFC 6455, text frames only) for the fake terminal /host/term."""
import struct
import threading


# ---- WebSocket (RFC 6455, text frames only) ------------------------------------------------------
class WebSocket:
    GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'

    def __init__(self, sock):
        self.sock = sock
        self.wlock = threading.Lock()
        self.closed = False

    def send_text(self, text):
        self._send(0x1, text.encode('utf-8'))

    def _send(self, opcode, payload):
        n = len(payload)
        head = bytes([0x80 | opcode])
        if n < 126:
            head += bytes([n])
        elif n < 65536:
            head += bytes([126]) + struct.pack('>H', n)
        else:
            head += bytes([127]) + struct.pack('>Q', n)
        with self.wlock:
            if self.closed:
                return
            try:
                self.sock.sendall(head + payload)
            except OSError:
                self.closed = True

    def _read(self, n):
        buf = b''
        while len(buf) < n:
            part = self.sock.recv(n - len(buf))
            if not part:
                raise ConnectionError('closed')
            buf += part
        return buf

    def recv(self):
        """The next text message, or None when the peer closes."""
        while True:
            b0, b1 = self._read(2)
            opcode, masked, n = b0 & 0x0F, b1 & 0x80, b1 & 0x7F
            if n == 126:
                n = struct.unpack('>H', self._read(2))[0]
            elif n == 127:
                n = struct.unpack('>Q', self._read(8))[0]
            mask = self._read(4) if masked else b'\0\0\0\0'
            data = bytes(c ^ mask[i % 4] for i, c in enumerate(self._read(n)))
            if opcode == 0x8:
                self._send(0x8, b'')
                return None
            if opcode == 0x9:
                self._send(0xA, data)
                continue
            if opcode == 0x1:
                return data.decode('utf-8', 'replace')
