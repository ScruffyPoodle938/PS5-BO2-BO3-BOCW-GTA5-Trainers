"""Mock ps5debug-NG server implementing the documented wire protocol."""
import socket
import struct
import threading

MAGIC = 0xFFAABBCC
OK = 0x80000000
ERR = 0xF0000001

def swap(x):
    return ((x >> 1) & 0x55555555) | ((x << 1) & 0xAAAAAAAA)

class Region:
    def __init__(self, name, start, size, prot):
        self.name, self.start, self.end, self.prot = name, start, start + size, prot
        self.data = bytearray(size)

class MockPS5:
    def __init__(self, host="127.0.0.1", port=0):
        self.regions = []
        self.procs = [("SceShellCore", 40), ("eboot.bin", 123), ("SceShellUI", 77)]
        self.title = "PPSA01721"
        self.writes = []
        self.bad_reads = []
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind((host, port))
        self.srv.listen(4)
        self.port = self.srv.getsockname()[1]
        self.stop = False
        threading.Thread(target=self._accept, daemon=True).start()

    def add(self, name, start, size, prot):
        r = Region(name, start, size, prot)
        self.regions.append(r)
        return r

    def find(self, addr, n):
        for r in self.regions:
            if r.start <= addr and addr + n <= r.end:
                return r
        return None

    def poke(self, addr, data):
        r = self.find(addr, len(data))
        r.data[addr - r.start: addr - r.start + len(data)] = data

    def peek(self, addr, n):
        r = self.find(addr, n)
        return bytes(r.data[addr - r.start: addr - r.start + n])

    def _accept(self):
        while not self.stop:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._client, args=(c,), daemon=True).start()

    def close(self):
        self.stop = True
        self.srv.close()

    @staticmethod
    def rx(c, n):
        b = b""
        while len(b) < n:
            p = c.recv(n - len(b))
            if not p:
                raise ConnectionError
            b += p
        return b

    def st(self, c, v):
        c.sendall(struct.pack("<I", swap(v)))

    def _client(self, c):
        try:
            while True:
                magic, cmd, dlen = struct.unpack("<III", self.rx(c, 12))
                if magic != MAGIC:
                    continue
                body = self.rx(c, dlen) if dlen else b""
                if cmd == 0xBD000001:
                    v = b"1.3"; c.sendall(struct.pack("<I", len(v)) + v)
                elif cmd == 0xBD000501:
                    v = b"ps5debug-NG by Pharaoh2k v1.3.4 [mock]\x001.1"; c.sendall(struct.pack("<I", len(v)) + v)
                elif cmd == 0xBD000500:
                    c.sendall(struct.pack("<H", 1442))
                elif cmd == 0xBDAA0001:
                    self.st(c, 0x40000000)
                    c.sendall(struct.pack("<I", len(self.procs)))
                    for n, p in self.procs:
                        c.sendall(struct.pack("<32si", n.encode(), p))
                elif cmd == 0xBDAA000A:
                    pid = struct.unpack("<I", body)[0]
                    self.st(c, 0x40000000)
                    c.sendall(struct.pack("<I40s64s16s64s", pid, b"eboot.bin", b"/app0/eboot.bin", self.title.encode(), b"EP0000-PPSA01721_00-GTAV"))
                elif cmd == 0xBDAA0004:
                    self.st(c, 0x40000000)
                    c.sendall(struct.pack("<I", len(self.regions)))
                    for r in self.regions:
                        c.sendall(struct.pack("<32sQQQH", r.name.encode(), r.start, r.end, 0, r.prot))
                elif cmd == 0xBDAA0002:
                    pid, addr, n = struct.unpack("<IQI", body)
                    self.st(c, 0x40000000)
                    r = self.find(addr, n)
                    if r is None or (r.prot & 1) == 0:
                        self.bad_reads.append(addr)
                        c.sendall(b"\x00" * n)
                    else:
                        c.sendall(bytes(r.data[addr - r.start: addr - r.start + n]))
                elif cmd == 0xBDAA0003:
                    pid, addr, n = struct.unpack("<IQI", body)
                    self.st(c, 0x40000000)
                    data = self.rx(c, n)
                    r = self.find(addr, n)
                    if r is None or (r.prot & 3) != 3:
                        self.writes.append(("REJECTED", addr, data))
                        self.st(c, 0xF0000002)
                    else:
                        r.data[addr - r.start: addr - r.start + n] = data
                        self.writes.append((addr, data))
                        self.st(c, 0x40000000)
                else:
                    self.st(c, 0xF0000002)
        except (ConnectionError, OSError):
            pass
        finally:
            c.close()
