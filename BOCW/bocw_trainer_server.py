#!/usr/bin/env python3
"""Call of Duty: Black Ops Cold War (PPSA02050 v01.042.000) Zombies web trainer for PS5 Pro.

Pure Python standard library. ps5debug-NG on TCP 744. HTTP on port 8762.

Data-only: every read and write is checked against the process map table and refused
unless the whole range lies inside read/write pages (prot & 3 == 3). No code pages,
no protection changes, no debugger attach.

Live-confirmed offsets (fixed from the eboot.bin base, so they survive ASLR/restarts):
  g_entities = eboot_base + 0xB0466E0, stride 0x5E8
      coords +0x10 (3 floats), client_ptr +0x2F8 (u64), health +0x390 (int32), max_health +0x394 (int32)
  g_clients  = eboot_base + 0xB7EBB60, stride 0xB970
      god mode +0xE67 (u8, bit 0x80), ammo +0x1364/+0x136C/+0x1374/+0x1378/+0x13E4 (int32),
      player name +0x5C1A (ASCII), run speed +0x5C70 (float), points/Essence +0x5D24 (int32)
"""
import json
import math
import os
import socket
import struct
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
SAVED_TELEPORTS_PATH = os.path.join(HERE, "saved_teleports.json")
WEB_PORT = 8762
DEFAULT_PS5 = os.environ.get("PS5_IP", "192.168.1.100")
DEFAULT_DBG_PORT = 744

TARGET_TITLE_ID = "PPSA02050"
TARGET_VERSION = "01.042.000"

PACKET_MAGIC = 0xFFAABBCC
CMD_VERSION = 0xBD000001
CMD_FW_VERSION = 0xBD000500
CMD_BRANDING = 0xBD000501
CMD_PROC_LIST = 0xBDAA0001
CMD_PROC_READ = 0xBDAA0002
CMD_PROC_WRITE = 0xBDAA0003
CMD_PROC_MAPS = 0xBDAA0004
CMD_PROC_INFO = 0xBDAA000A
STATUS_SUCCESS = 0x80000000
STATUS_NAMES = {0x80000000: "success", 0xF0000001: "error", 0xF0000003: "data null",
                0xF0000004: "already debugging", 0xF0000005: "invalid index"}

SIGTRAMP_START = 0x800000000
SIGTRAMP_END = 0x800000000 + 0x4000
CHUNK = 0x40000

# ---- g_entities ----
OFF_G_ENTITIES = 0xB0466E0
ENT_STRIDE = 0x5E8
ENT_COORDS = 0x10
ENT_CLIENT = 0x2F8
ENT_HEALTH = 0x390
ENT_MAX_HEALTH = 0x394

# ---- g_clients ----
OFF_G_CLIENTS = 0xB7EBB60
CLI_STRIDE = 0xB970
CLI_GOD = 0xE67
GOD_BIT = 0x80
CLI_NAME = 0x5C1A
NAME_LEN = 32
CLI_RUN_SPEED = 0x5C70
CLI_POINTS = 0x5D24

# (offset, label, kind)  kind decides the Infinite Ammo top-up target
AMMO_SLOTS = (
    (0x1364, "clip1", "clip"),
    (0x136C, "reserve1", "reserve"),
    (0x1374, "reserve2", "reserve"),
    (0x1378, "clip2", "clip"),
    (0x13E4, "equipment", "equipment"),
)
AMMO_TOPUP = {"clip": 99, "reserve": 999, "equipment": 99}
AMMO_SANE_MAX = 100000

POINTS_MAX = 9999999
SPEED_PRESETS = (1.0, 1.5, 2.0, 3.0)
SPEED_MIN, SPEED_MAX = 0.1, 10.0

PLAYER_SLOTS = 4          # g_entities[0..3] are the four player slots
ZOMBIE_LAST = 96          # scan g_entities[4..96]
ZOMBIE_HEALTH_MAX = 50000
LOOP_INTERVAL = 0.2

COORD_LIMIT = 1000000.0


class TrainerError(Exception):
    pass


def recv_exact(sock, n):
    buf = bytearray()
    while len(buf) < n:
        part = sock.recv(n - len(buf))
        if not part:
            raise TrainerError("PS5 closed the connection")
        buf += part
    return bytes(buf)


class DebugClient:
    """ps5debug-NG wire protocol client (little-endian, 12-byte header)."""

    def __init__(self):
        self.sock = None
        self.lock = threading.RLock()

    @property
    def connected(self):
        return self.sock is not None

    def connect(self, host, port, timeout=5.0):
        self.close()
        s = socket.create_connection((host, int(port)), timeout=timeout)
        s.settimeout(30.0)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock = s

    def close(self):
        if self.sock:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None

    def _send(self, cmd, body=b""):
        if not self.sock:
            raise TrainerError("Not connected to ps5debug-NG")
        self.sock.sendall(struct.pack("<III", PACKET_MAGIC, cmd, len(body)) + body)

    def _status(self, what):
        st = struct.unpack("<I", recv_exact(self.sock, 4))[0]
        if st != STATUS_SUCCESS:
            raise TrainerError("%s failed: %s (0x%08X)" % (what, STATUS_NAMES.get(st, "unknown"), st))

    def _u32(self):
        return struct.unpack("<I", recv_exact(self.sock, 4))[0]

    def version(self):
        with self.lock:
            self._send(CMD_VERSION)
            return recv_exact(self.sock, self._u32()).decode("utf-8", "replace")

    def branding(self):
        with self.lock:
            self._send(CMD_BRANDING)
            raw = recv_exact(self.sock, self._u32())
            return raw.split(b"\x00", 1)[0].decode("utf-8", "replace")

    def fw_version(self):
        with self.lock:
            self._send(CMD_FW_VERSION)
            return struct.unpack("<H", recv_exact(self.sock, 2))[0]

    def processes(self):
        with self.lock:
            self._send(CMD_PROC_LIST)
            self._status("process list")
            n = self._u32()
            blob = recv_exact(self.sock, n * 36)
        out = []
        for i in range(n):
            name, pid = struct.unpack_from("<32si", blob, i * 36)
            out.append({"name": name.split(b"\x00", 1)[0].decode("utf-8", "replace"), "pid": pid})
        return out

    def proc_info(self, pid):
        with self.lock:
            self._send(CMD_PROC_INFO, struct.pack("<I", pid))
            self._status("process info")
            blob = recv_exact(self.sock, 188)
        _pid, name, path, title, content = struct.unpack("<I40s64s16s64s", blob)
        dec = lambda b: b.split(b"\x00", 1)[0].decode("utf-8", "replace").strip()
        return {"name": dec(name), "path": dec(path), "titleId": dec(title).upper(), "contentId": dec(content)}

    def maps(self, pid):
        with self.lock:
            self._send(CMD_PROC_MAPS, struct.pack("<I", pid))
            self._status("maps")
            n = self._u32()
            blob = recv_exact(self.sock, n * 58)
        out = []
        for i in range(n):
            name, start, end, off, prot = struct.unpack_from("<32sQQQH", blob, i * 58)
            out.append({"name": name.split(b"\x00", 1)[0].decode("utf-8", "replace"),
                        "start": start, "end": end, "offset": off, "prot": prot})
        return out

    def read(self, pid, addr, length):
        if length <= 0:
            return b""
        out = bytearray()
        off = 0
        with self.lock:
            while off < length:
                sz = min(CHUNK, length - off)
                self._send(CMD_PROC_READ, struct.pack("<IQI", pid, addr + off, sz))
                self._status("read")
                out += recv_exact(self.sock, sz)
                off += sz
        return bytes(out)

    def write(self, pid, addr, data):
        with self.lock:
            self._send(CMD_PROC_WRITE, struct.pack("<IQI", pid, addr, len(data)))
            self._status("write ack")
            self.sock.sendall(data)
            self._status("write")


def f32(b, off=0):
    return struct.unpack_from("<f", b, off)[0]


def i32(b, off=0):
    return struct.unpack_from("<i", b, off)[0]


def u64(b, off=0):
    return struct.unpack_from("<Q", b, off)[0]


def finite(x):
    return isinstance(x, (int, float)) and math.isfinite(x)


def valid_coords(x, y, z):
    return all(finite(v) and abs(v) <= COORD_LIMIT for v in (x, y, z))


class Memory:
    """RW-only view of one process."""

    def __init__(self, client, pid):
        self.client = client
        self.pid = pid
        self.maps = []
        self.rw = []
        self.refresh_maps()

    def refresh_maps(self):
        self.maps = self.client.maps(self.pid)
        spans = sorted((m["start"], m["end"]) for m in self.maps
                       if (m["prot"] & 3) == 3 and m["end"] > m["start"])
        merged = []
        for s, e in spans:
            if merged and s <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], e)
            else:
                merged.append([s, e])
        self.rw = [(s, e) for s, e in merged]

    def is_rw(self, addr, length):
        if length <= 0 or addr < 0x10000:
            return False
        end = addr + length
        if addr < SIGTRAMP_END and end > SIGTRAMP_START:
            return False
        for s, e in self.rw:
            if s <= addr and end <= e:
                return True
            if s > addr:
                break
        return False

    def read(self, addr, length):
        if not self.is_rw(addr, length):
            raise TrainerError("Refused read outside RW memory at 0x%X" % addr)
        return self.client.read(self.pid, addr, length)

    def try_read(self, addr, length):
        try:
            return self.read(addr, length)
        except TrainerError:
            return None

    def write(self, addr, data):
        if not self.is_rw(addr, len(data)):
            raise TrainerError("Refused write outside RW memory at 0x%X" % addr)
        self.client.write(self.pid, addr, data)


class Trainer:
    def __init__(self, saved_path=SAVED_TELEPORTS_PATH, start_loop=True):
        self.client = DebugClient()
        self.mem = None
        self.pid = None
        self.info = {}
        self.base = None
        self.lock = threading.RLock()
        self.toggles = {"god": False, "infhealth": False, "ammo": False, "oneshot": False, "speed": False}
        self.speed = 1.0
        self.speed_modified = False
        self.god_modified = False
        self.saved_path = saved_path
        self.client_source = None
        self.log = []
        self.last_oneshot = 0
        self.stop = threading.Event()
        # lobby/match-exit auto-reset tracking
        self._was_in_match = False
        self._out_of_match_misses = 0
        self._auto_pid = None
        self.auto_reset_count = 0
        self.last_auto_reset = None
        if start_loop:
            threading.Thread(target=self._loop, daemon=True).start()

    def note(self, msg):
        self.log.append(time.strftime("%H:%M:%S ") + msg)
        del self.log[:-60]

    # ---------- connection ----------
    def connect(self, host=DEFAULT_PS5, port=DEFAULT_DBG_PORT):
        with self.lock:
            if self.client.connected:
                self.disconnect()
            self.client.connect(host, port)
            try:
                ver = self.client.version()
                brand = self.client.branding()
                fw = self.client.fw_version()
                procs = self.client.processes()
                chosen = None
                infos = []
                for p in procs:
                    if p["name"] != "eboot.bin":
                        continue
                    try:
                        pi = self.client.proc_info(p["pid"])
                    except TrainerError:
                        pi = {"titleId": "", "contentId": "", "name": "", "path": ""}
                    infos.append(dict(p, **pi))
                    if pi.get("titleId") == TARGET_TITLE_ID and chosen is None:
                        chosen = dict(p, **pi)
                self.mem = None
                self.pid = None
                self.base = None
                self.info = {}
                if chosen is None:
                    titles = ", ".join(sorted({i.get("titleId") or "?" for i in infos})) or "none"
                    raise TrainerError("Black Ops Cold War (%s) is not running on the PS5 (found: %s)"
                                       % (TARGET_TITLE_ID, titles))
                self.pid = chosen["pid"]
                self.info = chosen
                self.mem = Memory(self.client, self.pid)
                self.base = self._find_base()
                self._client_addr()  # validates that we are in a match-capable state
            except Exception:
                self.client.close()
                self.mem = None
                self.pid = None
                self.base = None
                raise
            self.note("Connected to %s:%s (%s, FW %s), Cold War PID %s" % (host, port, brand, fw, self.pid))
            return {"version": ver, "branding": brand, "firmware": fw, "pid": self.pid,
                    "titleId": self.info.get("titleId"), "ebootBase": "0x%X" % self.base,
                    "rwRegions": len(self.mem.rw)}

    def need_mem(self):
        if not self.client.connected or not self.mem or self.base is None:
            raise TrainerError("Connect first, with Black Ops Cold War running")
        return self.mem

    def _find_base(self):
        named = [m["start"] for m in self.mem.maps if m["name"] in ("executable", "eboot.bin")]
        if not named:
            raise TrainerError("eboot.bin base was not found")
        return min(named)

    # ---------- addresses ----------
    def entity_addr(self, idx=0):
        return self.base + OFF_G_ENTITIES + idx * ENT_STRIDE

    def _client_addr(self):
        """Live client pointer from g_entities[0] + 0x2F8 when valid, else eboot_base + 0xB7EBB60."""
        mem = self.need_mem()
        fallback = self.base + OFF_G_CLIENTS
        ptr = None
        raw = mem.try_read(self.entity_addr(0) + ENT_CLIENT, 8)
        if raw:
            cand = u64(raw)
            if cand and cand % 8 == 0 and mem.is_rw(cand, CLI_STRIDE):
                ptr = cand
        addr = ptr if ptr is not None else fallback
        self.client_source = "live pointer" if ptr is not None else "eboot + 0xB7EBB60"
        if not mem.is_rw(addr, CLI_STRIDE):
            mem.refresh_maps()
            if not mem.is_rw(addr, CLI_STRIDE):
                raise TrainerError("Player client struct is not readable; load into a Zombies match first")
        return addr

    # ---------- reads ----------
    def read_player(self):
        mem = self.need_mem()
        ent = mem.read(self.entity_addr(0), ENT_STRIDE)
        cli_addr = self._client_addr()
        cli = mem.read(cli_addr, CLI_STRIDE)
        x, y, z = struct.unpack_from("<fff", ent, ENT_COORDS)
        name = cli[CLI_NAME:CLI_NAME + NAME_LEN].split(b"\x00", 1)[0].decode("utf-8", "replace")
        god_byte = cli[CLI_GOD]
        ammo = {}
        for off, label, _kind in AMMO_SLOTS:
            ammo[label] = i32(cli, off)
        return {
            "name": name,
            "health": i32(ent, ENT_HEALTH),
            "maxHealth": i32(ent, ENT_MAX_HEALTH),
            "points": i32(cli, CLI_POINTS),
            "runSpeed": round(f32(cli, CLI_RUN_SPEED), 3),
            "pos": [round(x, 2), round(y, 2), round(z, 2)],
            "godByte": "0x%02X" % god_byte,
            "godOn": bool(god_byte & GOD_BIT),
            "ammo": ammo,
            "entity": "0x%X" % self.entity_addr(0),
            "client": "0x%X" % cli_addr,
            "clientSource": self.client_source,
        }

    # ---------- god mode / health ----------
    def _set_god_bit(self, on):
        mem = self.need_mem()
        addr = self._client_addr() + CLI_GOD
        cur = mem.read(addr, 1)[0]
        new = (cur | GOD_BIT) if on else (cur & ~GOD_BIT & 0xFF)
        if new != cur:
            mem.write(addr, bytes([new]))
        back = mem.read(addr, 1)[0]
        if bool(back & GOD_BIT) != bool(on):
            raise TrainerError("God Mode readback mismatch (byte 0x%02X)" % back)
        return cur, back

    def _heal(self):
        mem = self.need_mem()
        ent = self.entity_addr(0)
        mx = i32(mem.read(ent + ENT_MAX_HEALTH, 4))
        if not (0 < mx <= ZOMBIE_HEALTH_MAX):
            raise TrainerError("Max health looks invalid (%d); heal refused" % mx)
        mem.write(ent + ENT_HEALTH, struct.pack("<i", mx))
        return mx

    def god(self, on):
        with self.lock:
            on = bool(on)
            cur, back = self._set_god_bit(on)
            self.toggles["god"] = on
            if on:
                self.god_modified = True
                try:
                    self._heal()
                except TrainerError:
                    pass
            else:
                self.god_modified = False
            self.note("God Mode %s (0x%02X -> 0x%02X)" % ("on" if on else "off", cur, back))
            return {"god": on, "godByte": "0x%02X" % back}

    def infinite_health(self, on):
        with self.lock:
            self.need_mem()
            self.toggles["infhealth"] = bool(on)
            if on:
                self._heal()
            self.note("Infinite Health %s" % ("on" if on else "off"))
            return {"infhealth": bool(on)}

    def heal(self):
        with self.lock:
            mx = self._heal()
            self.note("Full Heal to %d" % mx)
            return {"health": mx}

    # ---------- run speed ----------
    def set_speed(self, mult):
        with self.lock:
            mem = self.need_mem()
            mult = float(mult)
            if not (finite(mult) and SPEED_MIN <= mult <= SPEED_MAX):
                raise TrainerError("Run speed must be between %.1f and %.1f" % (SPEED_MIN, SPEED_MAX))
            addr = self._client_addr() + CLI_RUN_SPEED
            mem.write(addr, struct.pack("<f", mult))
            back = f32(mem.read(addr, 4))
            self.speed = mult
            self.toggles["speed"] = abs(mult - 1.0) > 1e-6
            if self.toggles["speed"]:
                self.speed_modified = True
            else:
                self.speed_modified = False
            self.note("Run Speed %.2fx" % mult)
            return {"runSpeed": round(back, 3)}

    # ---------- ammo ----------
    def set_ammo(self, on):
        with self.lock:
            self.need_mem()
            self.toggles["ammo"] = bool(on)
            if on:
                self._topup_ammo()
            self.note("Infinite Ammo %s" % ("on" if on else "off"))
            return {"ammo": bool(on)}

    def _topup_ammo(self):
        mem = self.need_mem()
        cli = self._client_addr()
        changed = 0
        for off, _label, kind in AMMO_SLOTS:
            cur = i32(mem.read(cli + off, 4))
            target = AMMO_TOPUP[kind]
            # Never touch empty (0) or odd/negative slots, so unused weapon slots stay empty.
            if 0 < cur < target:
                mem.write(cli + off, struct.pack("<i", target))
                changed += 1
        return changed

    # ---------- points ----------
    def _points(self):
        return i32(self.need_mem().read(self._client_addr() + CLI_POINTS, 4))

    def _write_points(self, value):
        mem = self.need_mem()
        value = max(0, min(POINTS_MAX, int(value)))
        addr = self._client_addr() + CLI_POINTS
        mem.write(addr, struct.pack("<i", value))
        return i32(mem.read(addr, 4))

    def add_points(self, amount):
        with self.lock:
            amount = int(amount)
            cur = self._points()
            new = self._write_points(cur + amount)
            self.note("Points %d -> %d" % (cur, new))
            return {"points": new}

    def set_points(self, value):
        with self.lock:
            value = int(value)
            if value < 0 or value > POINTS_MAX:
                raise TrainerError("Points must be between 0 and %s" % format(POINTS_MAX, ","))
            new = self._write_points(value)
            self.note("Points set to %d" % new)
            return {"points": new}

    # ---------- one-shot zombies ----------
    def set_oneshot(self, on):
        with self.lock:
            self.need_mem()
            self.toggles["oneshot"] = bool(on)
            n = self._oneshot_pass() if on else 0
            self.note("One-Shot Zombies %s" % ("on" if on else "off"))
            return {"oneshot": bool(on), "touched": n}

    def _oneshot_pass(self):
        mem = self.need_mem()
        first = self.entity_addr(PLAYER_SLOTS)
        count = ZOMBIE_LAST - PLAYER_SLOTS + 1
        blob = mem.try_read(first, count * ENT_STRIDE)
        if blob is None:
            return 0
        touched = 0
        for i in range(count):
            base = i * ENT_STRIDE
            client_ptr = u64(blob, base + ENT_CLIENT)
            hp = i32(blob, base + ENT_HEALTH)
            mx = i32(blob, base + ENT_MAX_HEALTH)
            if client_ptr != 0:
                continue
            if not (1 < hp <= ZOMBIE_HEALTH_MAX):
                continue
            if not (0 < mx <= ZOMBIE_HEALTH_MAX):
                continue
            mem.write(first + base + ENT_HEALTH, struct.pack("<i", 1))
            touched += 1
        self.last_oneshot = touched
        return touched

    # ---------- teleport ----------
    def position(self):
        raw = self.need_mem().read(self.entity_addr(0) + ENT_COORDS, 12)
        return struct.unpack("<fff", raw)

    def teleport(self, x, y, z):
        with self.lock:
            mem = self.need_mem()
            try:
                x, y, z = float(x), float(y), float(z)
            except (TypeError, ValueError):
                raise TrainerError("Enter numeric X, Y and Z")
            if not valid_coords(x, y, z):
                raise TrainerError("Coordinates are not valid")
            cur = self.position()
            if not valid_coords(*cur):
                raise TrainerError("Current position is not readable; teleport refused")
            addr = self.entity_addr(0) + ENT_COORDS
            mem.write(addr, struct.pack("<fff", x, y, z))
            back = struct.unpack("<fff", mem.read(addr, 12))
            self.note("Teleport to %.1f, %.1f, %.1f" % (x, y, z))
            return {"from": [round(v, 2) for v in cur], "to": [round(v, 2) for v in back]}

    def _load_spots(self):
        try:
            with open(self.saved_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return [s for s in data if isinstance(s, dict) and "name" in s]
        except Exception:
            pass
        return []

    def _store_spots(self, spots):
        tmp = self.saved_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(spots, f, indent=2)
        os.replace(tmp, self.saved_path)

    def list_spots(self):
        return {"spots": self._load_spots()}

    def save_spot(self, name):
        with self.lock:
            self.need_mem()
            name = str(name or "").strip()
            if not name or len(name) > 40:
                raise TrainerError("Enter a short name for this spot (1-40 characters)")
            pos = self.position()
            if not valid_coords(*pos):
                raise TrainerError("Current position is not readable")
            spots = [s for s in self._load_spots() if s.get("name") != name]
            spots.append({"name": name, "x": round(pos[0], 3), "y": round(pos[1], 3), "z": round(pos[2], 3)})
            self._store_spots(spots)
            return {"spots": spots}

    def go_spot(self, name):
        for s in self._load_spots():
            if s.get("name") == str(name or ""):
                return self.teleport(s["x"], s["y"], s["z"])
        raise TrainerError("That saved spot was not found")

    def delete_spot(self, name):
        with self.lock:
            spots = self._load_spots()
            kept = [s for s in spots if s.get("name") != str(name or "")]
            if len(kept) == len(spots):
                raise TrainerError("That saved spot was not found")
            self._store_spots(kept)
            return {"spots": kept}

    # ---------- lobby / match-exit auto reset ----------
    def _in_match(self):
        """Live player check: the local player entity/client is readable with sane health."""
        if not self.mem or not self.client.connected or self.base is None:
            return False
        try:
            p = self.read_player()
        except Exception:
            return False
        hp, mx = p.get("health"), p.get("maxHealth")
        return isinstance(hp, int) and isinstance(mx, int) and hp > 0 and 0 < mx <= ZOMBIE_HEALTH_MAX

    def _any_active(self):
        return any(self.toggles.values()) or self.speed_modified or self.god_modified

    def reset_all(self):
        """Turn every toggle off and restore God Mode / Run Speed, staying connected."""
        with self.lock:
            restored = []
            if self.mem and self.client.connected:
                if self.god_modified or self.toggles["god"]:
                    try:
                        self._set_god_bit(False)
                        restored.append("God Mode")
                    except Exception:
                        pass
                if self.speed_modified:
                    try:
                        self.mem.write(self._client_addr() + CLI_RUN_SPEED, struct.pack("<f", 1.0))
                        restored.append("Run Speed 1.0")
                    except Exception:
                        pass
            for k in self.toggles:
                self.toggles[k] = False
            self.speed = 1.0
            self.speed_modified = False
            self.god_modified = False
            return {"reset": True, "restored": restored}

    def _reset_auto_tracking(self):
        self._was_in_match = False
        self._out_of_match_misses = 0

    def _check_auto_reset(self):
        """Debounced: 2 consecutive out-of-match polls after being in a match resets toggles."""
        with self.lock:
            connected = bool(self.mem and self.client.connected and self.pid is not None)
            if not connected:
                if self._any_active():
                    for k in self.toggles:
                        self.toggles[k] = False
                    self.speed = 1.0
                    self.speed_modified = False
                    self.god_modified = False
                self._reset_auto_tracking()
                self._auto_pid = None
                return
            if self._auto_pid is not None and self.pid != self._auto_pid:
                if self._any_active():
                    self.reset_all()
                self._reset_auto_tracking()
            self._auto_pid = self.pid
            if self._in_match():
                self._was_in_match = True
                self._out_of_match_misses = 0
                return
            if not self._was_in_match:
                return
            self._out_of_match_misses += 1
            if self._out_of_match_misses >= 2:
                self._reset_auto_tracking()
                if self._any_active():
                    self.reset_all()
                    self.auto_reset_count += 1
                    self.last_auto_reset = "Left match — toggles reset"
                    self.note("Left match: toggles reset automatically")

    # ---------- refresh loop ----------
    def tick(self):
        """One refresh pass. Returns False if nothing is active."""
        with self.lock:
            if not self.mem or not self.client.connected:
                return False
            t = self.toggles
            if not any(t.values()):
                return False
            if t["god"]:
                self._set_god_bit(True)
            if t["god"] or t["infhealth"]:
                self._heal()
            if t["speed"]:
                self.need_mem().write(self._client_addr() + CLI_RUN_SPEED, struct.pack("<f", self.speed))
            if t["ammo"]:
                self._topup_ammo()
            if t["oneshot"]:
                self._oneshot_pass()
            return True

    def _loop(self):
        while not self.stop.wait(LOOP_INTERVAL):
            try:
                self._check_auto_reset()
                self.tick()
            except Exception as e:
                with self.lock:
                    self.note("Refresh loop stopped toggles: %s" % e)
                    for k in self.toggles:
                        self.toggles[k] = False

    # ---------- disconnect ----------
    def disconnect(self):
        with self.lock:
            restored = []
            if self.mem and self.client.connected:
                if self.god_modified or self.toggles["god"]:
                    try:
                        self._set_god_bit(False)
                        restored.append("God Mode")
                    except Exception:
                        pass
                if self.speed_modified:
                    try:
                        self.mem.write(self._client_addr() + CLI_RUN_SPEED, struct.pack("<f", 1.0))
                        restored.append("Run Speed 1.0")
                    except Exception:
                        pass
            for k in self.toggles:
                self.toggles[k] = False
            self.speed = 1.0
            self.speed_modified = False
            self.god_modified = False
            self.client.close()
            self.mem = None
            self.pid = None
            self.base = None
            self.info = {}
            self._reset_auto_tracking()
            self._auto_pid = None
            self.note("Disconnected" + (" (restored %s)" % ", ".join(restored) if restored else ""))
            return {"disconnected": True, "restored": restored, "socketClosed": not self.client.connected}

    def state(self):
        self._check_auto_reset()
        with self.lock:
            player = None
            err = None
            if self.mem and self.client.connected:
                try:
                    player = self.read_player()
                except Exception as e:
                    err = str(e)
            return {"connected": self.client.connected, "pid": self.pid,
                    "titleId": self.info.get("titleId") if self.pid else None,
                    "ebootBase": None if self.base is None else "0x%X" % self.base,
                    "player": player, "playerError": err,
                    "toggles": dict(self.toggles), "speed": self.speed,
                    "lastOneshot": self.last_oneshot,
                    "savedTeleports": self._load_spots(), "log": self.log[-12:],
                    "inMatch": self._in_match() if (self.mem and self.client.connected) else False,
                    "autoResetCount": self.auto_reset_count, "lastAutoReset": self.last_auto_reset}


TRAINER = Trainer(start_loop=False)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            try:
                with open(os.path.join(HERE, "index.html"), "rb") as f:
                    body = f.read()
            except OSError:
                body = b"index.html missing"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        elif path in ("/api/state", "/api/status"):
            try:
                self._json(TRAINER.state())
            except Exception as e:
                self._json({"error": str(e)}, 500)
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            req = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            req = {}
        if not isinstance(req, dict):
            req = {}
        t = TRAINER
        routes = {
            "/api/connect": lambda: t.connect(req.get("ip") or DEFAULT_PS5, int(req.get("port") or DEFAULT_DBG_PORT)),
            "/api/disconnect": lambda: t.disconnect(),
            "/api/god": lambda: t.god(req.get("on")),
            "/api/infhealth": lambda: t.infinite_health(req.get("on")),
            "/api/heal": lambda: t.heal(),
            "/api/speed": lambda: t.set_speed(req.get("value", 1.0)),
            "/api/ammo": lambda: t.set_ammo(req.get("on")),
            "/api/points/add": lambda: t.add_points(req.get("amount", 0)),
            "/api/points/set": lambda: t.set_points(req.get("value", 0)),
            "/api/oneshot": lambda: t.set_oneshot(req.get("on")),
            "/api/teleport": lambda: t.teleport(req.get("x"), req.get("y"), req.get("z")),
            "/api/teleports/list": lambda: t.list_spots(),
            "/api/teleports/save": lambda: t.save_spot(req.get("name")),
            "/api/teleports/go": lambda: t.go_spot(req.get("name")),
            "/api/teleports/delete": lambda: t.delete_spot(req.get("name")),
        }
        fn = routes.get(self.path)
        if not fn:
            return self._json({"error": "not found"}, 404)
        try:
            self._json({"ok": True, "result": fn()})
        except (TrainerError, OSError, KeyError, ValueError, TypeError) as e:
            if isinstance(e, OSError) and not isinstance(e, FileNotFoundError):
                with t.lock:
                    t.disconnect()
            self._json({"ok": False, "error": str(e)}, 400)


def readonly_check(host=DEFAULT_PS5, port=DEFAULT_DBG_PORT):
    """Connect, read the live player values, disconnect. Never writes."""
    t = Trainer(start_loop=False)
    out = {"connect": t.connect(host, port)}
    out["player"] = t.read_player()
    out["disconnect"] = t.disconnect()
    return out


def main():
    args = sys.argv[1:]
    if "--check" in args:
        print(json.dumps(readonly_check(), indent=2))
        return
    port = WEB_PORT
    for a in args:
        if a.isdigit():
            port = int(a)
    TRAINER.stop.clear()
    threading.Thread(target=TRAINER._loop, daemon=True).start()
    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    url = "http://127.0.0.1:%d" % port
    print("========================================================")
    print("  Black Ops Cold War (PPSA02050 %s) Zombies Trainer" % TARGET_VERSION)
    print("========================================================")
    print("  PC URL:  %s" % url)
    print("  Target:  %s:%d (ps5debug-NG)" % (DEFAULT_PS5, DEFAULT_DBG_PORT))
    print("  Always click Disconnect before closing or switching games!")
    print("  Press Ctrl+C to stop.")
    print("========================================================")
    if "--no-browser" not in args:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            TRAINER.disconnect()
        except Exception:
            pass
        srv.server_close()


if __name__ == "__main__":
    main()
