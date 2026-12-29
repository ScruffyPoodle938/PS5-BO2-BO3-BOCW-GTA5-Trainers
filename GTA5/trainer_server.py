#!/usr/bin/env python3
"""GTA V (PPSA01721) web trainer for a jailbroken PS5 running ps5debug-NG on TCP 744.

Pure Python standard library. Data-only: every read and write is checked against the
process map table and refused unless the whole range lies inside read/write pages
(prot & 3 == 3). No code pages, no protection changes, no debugger attach.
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
PROFILE_PATH = os.path.join(HERE, "trainer_profile.json")
SAVED_TELEPORTS_PATH = os.path.join(HERE, "saved_teleports.json")
WEB_PORT = 8755
DEFAULT_PS5 = os.environ.get("PS5_IP", "192.168.1.100")

PACKET_MAGIC = 0xFFAABBCC
CMD_VERSION = 0xBD000001
CMD_FW_VERSION = 0xBD000500
CMD_BRANDING = 0xBD000501
CMD_PROC_LIST = 0xBDAA0001
CMD_PROC_READ = 0xBDAA0002
CMD_PROC_WRITE = 0xBDAA0003
CMD_PROC_MAPS = 0xBDAA0004
CMD_PROC_INFO = 0xBDAA000A
STATUS_SUCCESS = 0x80000000  # on-the-wire value
STATUS_NAMES = {0x80000000: "success", 0xF0000001: "error", 0xF0000003: "data null",
                0xF0000004: "already debugging", 0xF0000005: "invalid index"}

SIGTRAMP_START = 0x800000000
SIGTRAMP_END = 0x800000000 + 0x4000

# Verified on PS5 GTA V by GronedWaffel/gta-v-ps5-menu (PPSA04263 / PPSA04264 builds).
OFF_FLAGS = 0x158          # u32 entity flags, invincible = bit 0x100
INVINCIBLE_BIT = 0x100
OFF_HEALTH = 0x250         # float
OFF_MAX_HEALTH = 0x254     # float
OFF_PLAYER_INFO = 0x1088   # CPlayerInfo*
OFF_WEAPONS = 0x1090       # weapon manager*
KNOWN_RUN_OFFSETS = (0xCB0, 0xD00, 0xD10)  # CPlayerInfo run multiplier, differs per build
PED_READ_LEN = 0x1098

# Classic RAGE layout (PC offset lists). NOT verified for PS5, so only used when the
# values found there pass validation; otherwise the field stays unlocked.
OFF_NAV_GUESS = 0x30       # CNavigation*, live-verified on PPSA01721 01.011.001
OFF_NAV_POS = 0x50         # vector3 inside CNavigation, live-verified
OFF_POS_GUESS = 0x90       # vector3 in the entity, live-verified
OFF_PLAYER_ROOT = 0x56BEFA8  # eboot base + this -> world; *(world + 8) = CPed
OFF_WORLD_PED = 0x08
OFF_VEHICLE = 0xCF0        # CVehicle*, live-verified
# CPlayerInfo wanted fields, from 1-star and 2-star reads:
# +0x8A0 is 1 while wanted and 0 when clear.
# +0x8A4 and +0x8A8 were 2 at 1 star and 3 at 2 stars, and 0 when clear.
OFF_WANTED_FLAG = 0x8A0
OFF_WANTED = 0x8A4
OFF_WANTED_DISPLAY = 0x8A8
OFF_SWIM_SPEED = 0xCEC     # CPlayerInfo swim multiplier, live-verified 1.0
OFF_RUN_SPEED = 0xD10      # CPlayerInfo run multiplier, read as 1.0
OFF_MONEY = 0x41A04C0      # eboot base + this = story cash int32, live-verified 377236 -> 338783
MONEY_MAX = 2000000000
OFF_AMMO_FLAGS = 0x71      # byte on *(ped + 0x1090): bit 0 infinite ammo, bit 1 infinite clip
AMMO_BIT = 0x01
CLIP_BIT = 0x02
OFF_FRAME_FLAGS = 0x280    # CPlayerInfo frame flags, from GronedWaffel 01.010.002 profile; not write-tested on 01.011.001
FRAME_BITS = {
    "superjump": 0x4000,
    "fireammo": 0x1000,
}
SKILLS = (
    "STAMINA", "SHOOTING_ABILITY", "STRENGTH", "STEALTH_ABILITY",
    "FLYING_ABILITY", "WHEELIE_ABILITY", "LUNG_CAPACITY", "SPECIAL_ABILITY_UNLOCKED",
)
CHARACTERS = ("SP0", "SP1", "SP2", "MP0")
CHAR_LABEL = {"SP0": "Michael", "SP1": "Franklin", "SP2": "Trevor", "MP0": "MP Character"}
OFF_STAMINA = 0xD14        # CPlayerInfo, read as 100.0
OFF_STAMINA_MAX = 0xD18    # CPlayerInfo, read as 100.0
OFF_VISIBLE = 0x2C         # ped byte, bit 0x01 set while visible
VISIBLE_BIT = 0x01
OFF_SEATBELT = 0x141C      # ped byte, bit 0x01 set while seatbelt is on (0xC8 -> 0xC9)
SEATBELT_BIT = 0x01
OFF_CFG_FLAGS = 0x1424     # CPedConfigFlags bitfield (-0x20 from PC b3095/b3258 0x1444)
NORAGDOLL_OFF1 = OFF_CFG_FLAGS + 0x0D  # flags 106..110 (vehicle/bullet/explosion/fire/elec)
NORAGDOLL_MASK1 = 0x7C
NORAGDOLL_OFF2 = OFF_CFG_FLAGS + 0x14  # flags 161,162,164,165 (melee/water/falling/rubber)
NORAGDOLL_MASK2 = 0x36
OFF_WAYPOINT = 0x50B5D50   # g_WaypointPos (float x, y, z=20.0) on PPSA01721 01.011.001

WORLD = (-4500.0, 4500.0, -4500.0, 8000.0, -200.0, 1500.0)
PRESETS = [
    ("LSIA Airport", -1037.0, -2737.0, 20.2),
    ("Mt. Chiliad", 501.7, 5604.0, 797.9),
    ("Maze Bank Tower Roof", -75.0, -818.6, 326.2),
    ("Vespucci Beach", -1223.0, -1490.0, 4.4),
    ("Grove Street", 105.0, -1940.0, 20.8),
    ("Fort Zancudo", -2047.0, 3132.0, 32.8),
]
SCAN_TYPES = {"int32": ("<i", 4), "uint32": ("<I", 4), "float": ("<f", 4),
              "int64": ("<q", 8), "int16": ("<h", 2), "byte": ("<B", 1)}
CHUNK = 0x40000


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


def u64(b, off=0):
    return struct.unpack_from("<Q", b, off)[0]


def finite(x):
    return isinstance(x, float) and math.isfinite(x)


def joaat(text):
    h = 0
    for c in text.lower().encode("ascii"):
        h = (h + c) & 0xFFFFFFFF
        h = (h + (h << 10)) & 0xFFFFFFFF
        h ^= (h >> 6)
    h = (h + (h << 3)) & 0xFFFFFFFF
    h ^= (h >> 11)
    h = (h + (h << 15)) & 0xFFFFFFFF
    return h


STAT_HASHES = {}
for _sp in CHARACTERS:
    for _sk in SKILLS:
        STAT_HASHES[joaat("%s_%s" % (_sp, _sk))] = (_sp, _sk)


def in_world(x, y, z):
    return (finite(x) and finite(y) and finite(z)
            and WORLD[0] <= x <= WORLD[1] and WORLD[2] <= y <= WORLD[3] and WORLD[4] <= z <= WORLD[5]
            and not (abs(x) < 1.0 and abs(y) < 1.0))


class Memory:
    """RW-only view of one process."""

    def __init__(self, client, pid):
        self.client = client
        self.pid = pid
        self.maps = []
        self.rw = []  # merged (start, end)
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

    def read_u64(self, addr):
        return u64(self.read(addr, 8))

    def read_f32(self, addr):
        return f32(self.read(addr, 4))


class Trainer:
    def __init__(self):
        self.client = DebugClient()
        self.mem = None
        self.pid = None
        self.info = {}
        self.lock = threading.RLock()
        self.ped = None
        self.ped_info = {}
        self.candidates = []
        self.locks = {}       # name -> {"addr": int, "type": str}
        self.scan = None      # {"type":..., "cands": {addr: value}}
        self.freeze = {"god": False, "wanted": False, "speed": False, "swim": False, "seatbelt": False, "noragdoll": False, "autotp": False, "ammo": False, "clip": False, "superjump": False, "fireammo": False, "stamina": False, "cargod": False, "oneshot": False, "nospread": False, "norecoil": False, "maxrange": False, "nodamage": False, "superbrakes": False, "driveboost": False}
        self.weapon_orig = {}
        self.handling_orig = {}
        self.stat_cache = {"pid": None, "objects": {}}
        self.speed = 1.0
        self.swim_speed = 1.0
        self.saved_spot = None
        self._last_wp = None
        self.log = []
        self.profile = self._load_profile()
        self.stop = threading.Event()
        # session-exit auto-reset tracking
        self._was_in_match = False
        self._out_of_match_misses = 0
        self._auto_pid = None
        self.auto_reset_count = 0
        self.last_auto_reset = None
        self._exit_had_active = False
        threading.Thread(target=self._freeze_loop, daemon=True).start()

    # ---------- profile ----------
    def _load_profile(self):
        try:
            with open(PROFILE_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def save_profile(self):
        data = {"locks": {k: {"addr": "0x%X" % v["addr"], "type": v["type"]} for k, v in self.locks.items()},
                "pedOffsets": self.ped_info.get("offsets", {}),
                "savedAt": time.strftime("%Y-%m-%d %H:%M:%S")}
        with open(PROFILE_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        return data

    def note(self, msg):
        self.log.append(time.strftime("%H:%M:%S ") + msg)
        del self.log[:-60]

    # ---------- connection ----------
    def connect(self, host, port):
        with self.lock:
            self.client.connect(host, port)
            ver = self.client.version()
            brand = self.client.branding()
            fw = self.client.fw_version()
            procs = self.client.processes()
            games = [p for p in procs if p["name"] == "eboot.bin"]
            chosen = None
            infos = []
            for g in games:
                try:
                    pi = self.client.proc_info(g["pid"])
                except TrainerError:
                    pi = {"titleId": "", "contentId": "", "name": "", "path": ""}
                infos.append(dict(g, **pi))
                if pi.get("titleId") == "PPSA01721" and chosen is None:
                    chosen = dict(g, **pi)
            if chosen is None and len(games) == 1:
                chosen = infos[0]
            self.mem = None
            self.pid = None
            self.ped = None
            self.ped_info = {}
            if chosen:
                self.pid = chosen["pid"]
                self.info = chosen
                self.mem = Memory(self.client, self.pid)
            self.note("Connected to %s:%s (%s, FW %s)" % (host, port, brand, fw))
            located = None
            locate_error = None
            if self.mem:
                try:
                    located = self.locate()
                except TrainerError as e:
                    locate_error = str(e)
            return {"version": ver, "branding": brand, "firmware": fw,
                    "processes": len(procs), "games": infos,
                    "pid": self.pid, "titleId": self.info.get("titleId") if chosen else None,
                    "rwRegions": len(self.mem.rw) if self.mem else 0,
                    "rwBytes": sum(e - s for s, e in self.mem.rw) if self.mem else 0,
                    "located": bool(self.ped),
                    "player": (located or {}).get("selected") if located else None,
                    "locateError": locate_error}

    def need_mem(self):
        if not self.client.connected or not self.mem:
            raise TrainerError("Connect first, with GTA V running")
        return self.mem

    def maps_view(self):
        mem = self.need_mem()
        mem.refresh_maps()
        return [{"name": m["name"], "start": "0x%X" % m["start"], "end": "0x%X" % m["end"],
                 "size": m["end"] - m["start"], "prot": m["prot"], "rw": (m["prot"] & 3) == 3}
                for m in mem.maps]

    # ---------- player locate ----------
    def _check_ped(self, mem, ped, blob):
        if len(blob) < PED_READ_LEN:
            return None
        hp, mx = f32(blob, OFF_HEALTH), f32(blob, OFF_MAX_HEALTH)
        if not (finite(hp) and finite(mx)):
            return None
        if not (150.0 <= mx <= 400.0) or not (0.0 < hp <= mx + 1.0):
            return None
        info = u64(blob, OFF_PLAYER_INFO)
        weap = u64(blob, OFF_WEAPONS)
        if info % 8 or weap % 8 or not mem.is_rw(info, 0x100) or not mem.is_rw(weap, 0x80):
            return None
        score = 0
        if abs(mx - 200.0) < 0.01:
            score += 3
        if 100.0 <= hp <= mx:
            score += 1
        nav_off, nav, pos = None, None, None
        probe = [OFF_NAV_GUESS] + [o for o in range(0x20, 0x60, 8) if o != OFF_NAV_GUESS]
        for o in probe:
            p = u64(blob, o)
            if p % 8 or p == ped or not mem.is_rw(p, OFF_NAV_POS + 12):
                continue
            nb = mem.try_read(p + OFF_NAV_POS, 12)
            if not nb:
                continue
            x, y, z = struct.unpack("<fff", nb)
            if in_world(x, y, z):
                nav_off, nav, pos = o, p, (x, y, z)
                score += 3 if o == OFF_NAV_GUESS else 2
                break
        ent = struct.unpack_from("<fff", blob, OFF_POS_GUESS)
        ent_ok = in_world(*ent)
        if ent_ok and pos and all(abs(a - b) < 3.0 for a, b in zip(ent, pos)):
            score += 2
        return {"ped": ped, "health": hp, "maxHealth": mx, "playerInfo": info, "weapons": weap,
                "navOffset": nav_off, "nav": nav, "pos": pos, "entityPosOk": ent_ok,
                "entityPos": ent if ent_ok else None, "score": score}

    def eboot_base(self):
        mem = self.need_mem()
        named = [m["start"] for m in mem.maps if m["name"] in ("executable", "eboot.bin")]
        if named:
            return min(named)
        raise TrainerError("eboot.bin base was not found")

    def _chain_ped(self):
        """Resolve eboot_base + 0x56BEFA8 -> world -> *(world + 8) -> CPed."""
        mem = self.need_mem()
        base = self.eboot_base()
        slot = base + OFF_PLAYER_ROOT
        world = mem.read_u64(slot)
        if world % 8 or not mem.is_rw(world, OFF_WORLD_PED + 8):
            return None
        ped = mem.read_u64(world + OFF_WORLD_PED)
        if ped % 8 or not mem.is_rw(ped, PED_READ_LEN):
            return None
        blob = mem.try_read(ped, PED_READ_LEN)
        if not blob:
            return None
        c = self._check_ped(mem, ped, blob)
        if not c or c["nav"] is None:
            return None
        c["world"] = world
        c["root"] = slot
        c["base"] = base
        return c

    def locate(self):
        mem = self.need_mem()
        with self.lock:
            mem.refresh_maps()
            chained = None
            try:
                chained = self._chain_ped()
            except TrainerError:
                chained = None
            if chained:
                self.candidates = [chained]
                self._select(chained)
                self.note("Player root base+0x%X -> world 0x%X -> ped 0x%X" % (OFF_PLAYER_ROOT, chained["world"], chained["ped"]))
                return {"candidates": [self._cand_view(chained)], "selected": self.ped_view(), "method": "playerRoot"}
            found = []
            scanned = 0
            pat = None  # fallback scans max-health floats in 150..400
            for s, e in mem.rw:
                size = e - s
                if size < PED_READ_LEN or size > 0x40000000:
                    continue
                pos = s
                tail = b""
                while pos < e:
                    n = min(CHUNK, e - pos)
                    data = mem.try_read(pos, n)
                    if data is None:
                        pos += n
                        tail = b""
                        continue
                    scanned += n
                    buf = tail + data
                    base = pos - len(tail)
                    for i in range(0, len(buf) - 3, 4):
                        mx = f32(buf, i)
                        if not (finite(mx) and 150.0 <= mx <= 400.0):
                            continue
                        ped = base + i - OFF_MAX_HEALTH
                        if ped >= s and ped % 8 == 0 and ped + PED_READ_LEN <= e:
                            blob = mem.try_read(ped, PED_READ_LEN)
                            if blob:
                                c = self._check_ped(mem, ped, blob)
                                if c and c["nav"] is not None:
                                    found.append(c)
                    tail = buf[-PED_READ_LEN:]
                    pos += n
                    if len(found) > 40:
                        break
            found.sort(key=lambda c: -c["score"])
            self.candidates = found
            if found and found[0]["score"] >= 6 and (len(found) == 1 or found[0]["score"] > found[1]["score"]):
                self._select(found[0])
            self.note("Player scan: %d candidate(s) in %.1f MB of RW memory" % (len(found), scanned / 1048576))
            return {"candidates": [self._cand_view(c) for c in found[:15]], "selected": self.ped_view()}

    def _cand_view(self, c):
        p = c["pos"] or c["entityPos"]
        return {"ped": "0x%X" % c["ped"], "health": round(c["health"], 1), "maxHealth": round(c["maxHealth"], 1),
                "playerInfo": "0x%X" % c["playerInfo"], "score": c["score"],
                "navOffset": None if c["navOffset"] is None else "0x%X" % c["navOffset"],
                "pos": None if not p else [round(v, 1) for v in p]}

    def _select(self, c):
        self.ped = c["ped"]
        self.ped_info = dict(c)
        self.ped_info["offsets"] = {"nav": c["navOffset"]}

    def select_candidate(self, ped_hex):
        ped = int(str(ped_hex), 16)
        for c in self.candidates:
            if c["ped"] == ped:
                self._select(c)
                return self.ped_view()
        raise TrainerError("That candidate is not in the last scan")

    def _refresh_ped(self):
        mem = self.need_mem()
        if not self.ped:
            try:
                self.locate()
            except TrainerError:
                pass
        if not self.ped:
            raise TrainerError("Find the player first")
        blob = mem.try_read(self.ped, PED_READ_LEN)
        c = self._check_ped(mem, self.ped, blob) if blob else None
        if not c:
            self.ped = None
            self.freeze = {k: False for k in self.freeze}
            raise TrainerError("Player pointer is no longer valid (character changed or game restarted). Find the player again.")
        old = self.ped_info.get("offsets", {})
        self.ped_info = dict(c)
        self.ped_info["offsets"] = old or {"nav": c["navOffset"]}
        return c

    def position(self):
        mem = self.need_mem()
        c = self._refresh_ped()
        nav_off = self.ped_info.get("offsets", {}).get("nav", c["navOffset"])
        nav_pos = None
        nav = None
        if nav_off is not None:
            nav = mem.read_u64(self.ped + nav_off)
            if mem.is_rw(nav, OFF_NAV_POS + 12):
                v = struct.unpack("<fff", mem.read(nav + OFF_NAV_POS, 12))
                if in_world(*v):
                    nav_pos = v
        ent = struct.unpack_from("<fff", mem.read(self.ped, PED_READ_LEN), OFF_POS_GUESS)
        ent_ok = in_world(*ent)
        return {"nav": nav, "navPos": nav_pos, "entityPos": ent if ent_ok else None}

    def ped_view(self):
        if not self.ped:
            return None
        try:
            c = self._refresh_ped()
            p = self.position()
        except TrainerError as e:
            return {"error": str(e)}
        mem = self.mem
        flags = struct.unpack("<I", mem.read(self.ped + OFF_FLAGS, 4))[0]
        pos = p["navPos"] or p["entityPos"]
        return {"ped": "0x%X" % self.ped, "health": round(c["health"], 1), "maxHealth": round(c["maxHealth"], 1),
                "playerInfo": "0x%X" % c["playerInfo"], "invincible": bool(flags & INVINCIBLE_BIT),
                "pos": None if not pos else [round(v, 2) for v in pos],
                "navOffset": None if p["nav"] is None else "0x%X" % (self.ped_info.get("offsets", {}).get("nav") or 0),
                "armorOffset": self.ped_info.get("offsets", {}).get("armor")}

    # ---------- player actions ----------
    def _set_invincible(self, addr, on):
        mem = self.mem
        cur = struct.unpack("<I", mem.read(addr, 4))[0]
        new = (cur | INVINCIBLE_BIT) if on else (cur & ~INVINCIBLE_BIT)
        if new != cur:
            mem.write(addr, struct.pack("<I", new & 0xFFFFFFFF))

    def heal(self):
        with self.lock:
            self._refresh_ped()
            mx = f32(self.mem.read(self.ped + OFF_MAX_HEALTH, 4))
            self.mem.write(self.ped + OFF_HEALTH, struct.pack("<f", mx))
            armor = self.ped_info.get("offsets", {}).get("armor")
            if armor is not None:
                self.mem.write(self.ped + int(armor), struct.pack("<f", 100.0))
            return {"health": mx, "armorSet": armor is not None}

    def god(self, on):
        with self.lock:
            self._refresh_ped()
            self._set_invincible(self.ped + OFF_FLAGS, on)
            self.freeze["god"] = bool(on)
            if on:
                self.heal()
            return {"god": bool(on)}

    def teleport(self, x, y, z):
        with self.lock:
            x, y, z = float(x), float(y), float(z)
            if not in_world(x, y, z) and not (z == -210.0 and in_world(x, y, 0.0)) and not (abs(x) < 1 and abs(y) < 1):
                raise TrainerError("Coordinates are outside the GTA V map")
            p = self.position()
            data = struct.pack("<fff", x, y, z)
            wrote = []
            if p["navPos"] is not None:
                self.mem.write(p["nav"] + OFF_NAV_POS, data)
                wrote.append("navigation")
            if p["entityPos"] is not None and (p["navPos"] is None or all(abs(a - b) < 3.0 for a, b in zip(p["entityPos"], p["navPos"]))):
                self.mem.write(self.ped + OFF_POS_GUESS, data)
                wrote.append("entity")
            if not wrote:
                raise TrainerError("No validated position field for this player; teleport refused")
            return {"wrote": wrote, "to": [x, y, z]}

    def save_spot(self):
        p = self.position()
        pos = p["navPos"] or p["entityPos"]
        if not pos:
            raise TrainerError("Current position is not readable")
        self.saved_spot = list(pos)
        return {"saved": [round(v, 2) for v in pos]}

    def _load_saved_teleports(self):
        try:
            with open(SAVED_TELEPORTS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return data
        except Exception:
            pass
        return []

    def _store_saved_teleports(self, spots):
        with open(SAVED_TELEPORTS_PATH, "w", encoding="utf-8") as f:
            json.dump(spots, f, indent=2)
        return spots

    def list_saved_teleports(self):
        return {"spots": self._load_saved_teleports()}

    def save_named_teleport(self, name):
        name = str(name or "").strip()
        if not name or len(name) > 40:
            raise TrainerError("Enter a short name for this spot")
        p = self.position()
        pos = p["navPos"] or p["entityPos"]
        if not pos:
            raise TrainerError("Current position is not readable")
        spots = [s for s in self._load_saved_teleports() if s.get("name") != name]
        spots.append({"name": name, "x": round(pos[0], 3), "y": round(pos[1], 3), "z": round(pos[2], 3)})
        self._store_saved_teleports(spots)
        return {"spots": spots}

    def teleport_saved(self, name):
        name = str(name or "")
        for s in self._load_saved_teleports():
            if s.get("name") == name:
                return self.teleport(s["x"], s["y"], s["z"])
        raise TrainerError("That saved spot was not found")

    def delete_saved_teleport(self, name):
        name = str(name or "")
        spots = self._load_saved_teleports()
        kept = [s for s in spots if s.get("name") != name]
        if len(kept) == len(spots):
            raise TrainerError("That saved spot was not found")
        self._store_saved_teleports(kept)
        return {"spots": kept}

    def teleport_back(self):
        if not self.saved_spot:
            raise TrainerError("No spot saved yet")
        return self.teleport(*self.saved_spot)

    def find_waypoint(self):
        self.need_mem()
        base = self.eboot_base()
        if not base:
            raise TrainerError("eboot base not found")
        raw = self.client.read(self.pid, base + OFF_WAYPOINT, 12)
        x, y, z = struct.unpack("<3f", raw)
        if not (math.isfinite(x) and math.isfinite(y)):
            return None
        if abs(x) < 1.0 and abs(y) < 1.0:
            return None
        if not (-5000.0 <= x <= 5000.0 and -5000.0 <= y <= 9000.0):
            return None
        return {"x": x, "y": y, "z": z}

    def teleport_waypoint(self):
        wp = self.find_waypoint()
        if not wp:
            raise TrainerError("No purple waypoint placed on the map")
        x, y = wp["x"], wp["y"]
        # z = -210.0 triggers GTA V's built-in void-recovery snap directly onto ground at (x, y)
        z = -210.0
        res = self.teleport(x, y, z)
        self._last_wp = (round(x, 1), round(y, 1))
        self.note("Teleported to Waypoint (%.1f, %.1f, ground snap)" % (x, y))
        res["waypoint"] = wp
        return res

    def set_autotp(self, on):
        with self.lock:
            self.freeze["autotp"] = bool(on)
            if on:
                try:
                    wp = self.find_waypoint()
                    self._last_wp = (round(wp["x"], 1), round(wp["y"], 1)) if wp else None
                except Exception:
                    self._last_wp = None
            else:
                self._last_wp = None
            self.note("Auto TP to Waypoint %s" % ("ON" if on else "OFF"))
            return {"autotp": bool(on)}

    # ---------- vehicle ----------
    def find_vehicle(self):
        mem = self.need_mem()
        p = self.position()
        here = p["navPos"] or p["entityPos"]
        if not here:
            return None
        v = mem.read_u64(self.ped + OFF_VEHICLE)
        if v in (0, 0xFFFFFFFFFFFFFFFF) or v % 8 or not mem.is_rw(v, OFF_MAX_HEALTH + 4):
            return None
        vb = mem.try_read(v, OFF_MAX_HEALTH + 4)
        if not vb:
            return None
        hp, mx = f32(vb, OFF_HEALTH), f32(vb, OFF_MAX_HEALTH)
        if not (finite(hp) and finite(mx) and 300.0 <= mx <= 5000.0 and 0.0 <= hp <= mx + 1.0):
            return None
        return {"addr": v, "ptrOffset": OFF_VEHICLE, "health": hp, "maxHealth": mx}
        blob = mem.read(self.ped, 0x1600) if mem.is_rw(self.ped, 0x1600) else mem.read(self.ped, PED_READ_LEN)
        nav_off = self.ped_info.get("offsets", {}).get("nav")
        for o in range(0x28, len(blob) - 8, 8):
            v = u64(blob, o)
            if v % 8 or v == self.ped or not mem.is_rw(v, PED_READ_LEN):
                continue
            vb = mem.try_read(v, OFF_MAX_HEALTH + 4)
            if not vb:
                continue
            hp, mx = f32(vb, OFF_HEALTH), f32(vb, OFF_MAX_HEALTH)
            if not (finite(hp) and finite(mx) and 300.0 <= mx <= 5000.0 and 0.0 <= hp <= mx + 1.0):
                continue
            vp = None
            if nav_off is not None:
                nav = u64(vb, nav_off)
                if mem.is_rw(nav, OFF_NAV_POS + 12):
                    vp = struct.unpack("<fff", mem.read(nav + OFF_NAV_POS, 12))
            if vp is None:
                vp = struct.unpack_from("<fff", vb, OFF_POS_GUESS)
            if in_world(*vp) and all(abs(a - b) < 6.0 for a, b in zip(vp, here)):
                return {"addr": v, "ptrOffset": o, "health": hp, "maxHealth": mx}
        return None

    def _lock_vehicle_health(self, addr):
        mx = f32(self.mem.read(addr + OFF_MAX_HEALTH, 4))
        if not finite(mx) or mx < 1000.0:
            self.mem.write(addr + OFF_MAX_HEALTH, struct.pack("<f", 1000.0))
        self.mem.write(addr + OFF_HEALTH, struct.pack("<f", 1000.0))

    def vehicle_action(self, god=None, repair=False):
        with self.lock:
            if god is not None and not god:
                self.freeze["cargod"] = False
                return {"carGod": False}
            v = self.find_vehicle()
            if not v:
                raise TrainerError("No vehicle found under the player. Sit in a vehicle and try again.")
            if repair or god:
                self._lock_vehicle_health(v["addr"])
            if god:
                self.freeze["cargod"] = True
            return {"vehicle": "0x%X" % v["addr"], "health": 1000.0 if (repair or god) else v["health"],
                    "carGod": bool(self.freeze.get("cargod"))}

    # ---------- guided scan ----------
    def scan_first(self, vtype, value):
        mem = self.need_mem()
        if vtype not in SCAN_TYPES:
            raise TrainerError("Unknown value type")
        fmt, size = SCAN_TYPES[vtype]
        target = struct.pack(fmt, float(value) if vtype == "float" else int(float(value)))
        with self.lock:
            mem.refresh_maps()
            cands = {}
            for s, e in mem.rw:
                if e - s > 0x40000000:
                    continue
                pos = s
                tail = b""
                while pos < e:
                    n = min(CHUNK, e - pos)
                    data = mem.try_read(pos, n)
                    if data is None:
                        pos += n
                        tail = b""
                        continue
                    buf = tail + data
                    base = pos - len(tail)
                    i = buf.find(target)
                    while i != -1:
                        a = base + i
                        if a % size == 0 and a not in cands:
                            cands[a] = target
                        i = buf.find(target, i + 1)
                    tail = buf[-(size - 1):] if size > 1 else b""
                    pos += n
                    if len(cands) > 3000000:
                        raise TrainerError("Too many matches; use a more unusual value")
            self.scan = {"type": vtype, "cands": cands}
            self.note("Scan start (%s = %s): %d matches" % (vtype, value, len(cands)))
            return self.scan_view()

    def scan_next(self, mode, value=None):
        mem = self.need_mem()
        if not self.scan:
            raise TrainerError("Start a scan first")
        fmt, size = SCAN_TYPES[self.scan["type"]]
        is_float = self.scan["type"] == "float"
        tv = None
        if mode == "exact":
            tv = float(value) if is_float else int(float(value))
        with self.lock:
            groups = {}
            for a in self.scan["cands"]:
                groups.setdefault(a // CHUNK, []).append(a)
            keep = {}
            for g, addrs in groups.items():
                lo = min(addrs)
                hi = max(addrs) + size
                data = mem.try_read(lo, hi - lo)
                if data is None:
                    continue
                for a in addrs:
                    raw = data[a - lo:a - lo + size]
                    if len(raw) < size:
                        continue
                    cur = struct.unpack(fmt, raw)[0]
                    old = struct.unpack(fmt, self.scan["cands"][a])[0]
                    ok = ((mode == "exact" and (abs(cur - tv) < 0.01 if is_float else cur == tv))
                          or (mode == "changed" and cur != old)
                          or (mode == "unchanged" and cur == old)
                          or (mode == "increased" and cur > old)
                          or (mode == "decreased" and cur < old))
                    if ok:
                        keep[a] = raw
            self.scan["cands"] = keep
            self.note("Scan filter (%s): %d left" % (mode, len(keep)))
            return self.scan_view()

    def scan_view(self):
        if not self.scan or not self.mem:
            return {"count": 0, "results": []}
        fmt, size = SCAN_TYPES[self.scan["type"]]
        res = []
        if len(self.scan["cands"]) <= 50:
            for a, raw in sorted(self.scan["cands"].items()):
                cur = self.mem.try_read(a, size)
                res.append({"addr": "0x%X" % a, "value": struct.unpack(fmt, cur)[0] if cur else None})
        return {"count": len(self.scan["cands"]), "type": self.scan["type"], "results": res}

    def lock_address(self, name, addr_hex, vtype):
        mem = self.need_mem()
        if vtype not in SCAN_TYPES:
            raise TrainerError("Unknown value type")
        if name == "wanted":
            raise TrainerError("Wanted level is disabled until the real offset is verified.")
        addr = int(str(addr_hex), 16)
        if not mem.is_rw(addr, SCAN_TYPES[vtype][1]):
            raise TrainerError("That address is not in RW memory")
        self.locks[name] = {"addr": addr, "type": vtype}
        self.save_profile()
        return self.locks_view()

    def unlock(self, name):
        self.locks.pop(name, None)
        if name == "wanted":
            self.freeze["wanted"] = False
        if name in ("run", "swim"):
            self.freeze["speed"] = False
        self.save_profile()
        return self.locks_view()

    def _lock_read(self, name):
        if name not in self.locks:
            raise TrainerError("Lock %s first with the guided scan" % name)
        l = self.locks[name]
        fmt, size = SCAN_TYPES[l["type"]]
        return struct.unpack(fmt, self.need_mem().read(l["addr"], size))[0]

    def _lock_write(self, name, value):
        if name not in self.locks:
            raise TrainerError("Lock %s first with the guided scan" % name)
        l = self.locks[name]
        fmt, size = SCAN_TYPES[l["type"]]
        v = float(value) if l["type"] == "float" else int(round(float(value)))
        self.need_mem().write(l["addr"], struct.pack(fmt, v))
        return v

    def locks_view(self):
        out = {}
        for k, l in self.locks.items():
            try:
                val = self._lock_read(k)
            except TrainerError:
                val = None
            out[k] = {"addr": "0x%X" % l["addr"], "type": l["type"], "value": val}
        return out

    def set_lock(self, name, value):
        with self.lock:
            if name == "wanted":
                raise TrainerError("Wanted level is disabled until the real offset is verified.")
            if name == "money":
                return self.set_money(value)
            self._lock_write(name, value)
            return self.locks_view()

    def _money_addr(self):
        return self.eboot_base() + OFF_MONEY

    def read_money(self):
        mem = self.need_mem()
        addr = self._money_addr()
        if not mem.is_rw(addr, 4):
            raise TrainerError("Cash address is not in RW memory")
        return struct.unpack("<i", mem.read(addr, 4))[0]

    def set_money(self, value):
        raise TrainerError("Money writes are disabled. eboot_base + 0x41A04C0 is only the HUD previous-balance cache.")

    def add_money(self, amount):
        raise TrainerError("Money writes are disabled. eboot_base + 0x41A04C0 is only the HUD previous-balance cache.")

    def _inventory(self):
        self._refresh_ped()
        inv = self.mem.read_u64(self.ped + OFF_WEAPONS)
        if inv % 8 or not self.mem.is_rw(inv, OFF_AMMO_FLAGS + 1):
            raise TrainerError("Weapon inventory pointer is not valid")
        return inv

    def _set_ammo_bit(self, bit, on):
        inv = self._inventory()
        cur = self.mem.read(inv + OFF_AMMO_FLAGS, 1)[0]
        new = (cur | bit) if on else (cur & ~bit)
        if new != cur:
            self.mem.write(inv + OFF_AMMO_FLAGS, bytes([new & 0xFF]))
        return new

    def set_ammo(self, ammo=None, clip=None):
        with self.lock:
            if ammo is not None:
                self._set_ammo_bit(AMMO_BIT, bool(ammo))
                self.freeze["ammo"] = bool(ammo)
            if clip is not None:
                self._set_ammo_bit(CLIP_BIT, bool(clip))
                self.freeze["clip"] = bool(clip)
            inv = self._inventory()
            flags = self.mem.read(inv + OFF_AMMO_FLAGS, 1)[0]
            return {"ammoFlags": flags, "infiniteAmmo": bool(flags & AMMO_BIT), "infiniteClip": bool(flags & CLIP_BIT)}

    def _frame_addr(self):
        info = self._info_ptr()
        addr = info + OFF_FRAME_FLAGS
        if not self.mem.is_rw(addr, 4):
            raise TrainerError("Frame flags address is not in RW memory")
        return addr

    def set_frame_flag(self, name, on):
        if name not in FRAME_BITS:
            raise TrainerError("That frame flag is disabled")
        with self.lock:
            addr = self._frame_addr()
            cur = struct.unpack("<I", self.mem.read(addr, 4))[0]
            bit = FRAME_BITS[name]
            new = (cur | bit) if on else (cur & ~bit)
            if new != cur:
                self.mem.write(addr, struct.pack("<I", new & 0xFFFFFFFF))
            self.freeze[name] = bool(on)
            return {"name": name, "on": bool(on), "frameFlags": new}

    def set_stamina(self, on):
        with self.lock:
            self.freeze["stamina"] = bool(on)
            if on:
                self._fill_stamina()
            return {"stamina": bool(on)}

    def _fill_stamina(self):
        info = self._info_ptr()
        if not self.mem.is_rw(info + OFF_STAMINA, 8):
            raise TrainerError("Stamina address is not in RW memory")
        self.mem.write(info + OFF_STAMINA, struct.pack("<ff", 100.0, 100.0))

    def set_invisible(self, on):
        raise TrainerError("Invisibility is disabled.")

    def _set_invisible_unused(self, on):
        with self.lock:
            self._refresh_ped()
            addr = self.ped + OFF_VISIBLE
            cur = self.mem.read(addr, 1)[0]
            new = (cur & ~VISIBLE_BIT) if on else (cur | VISIBLE_BIT)
            if new != cur:
                self.mem.write(addr, bytes([new & 0xFF]))
            self.freeze["invisible"] = bool(on)
            return {"invisible": bool(on), "visibleByte": new}

    def _info_ptr(self):
        self._refresh_ped()
        info = self.mem.read_u64(self.ped + OFF_PLAYER_INFO)
        if info % 8 or not self.mem.is_rw(info, OFF_RUN_SPEED + 4):
            raise TrainerError("CPlayerInfo pointer is not valid")
        return info

    def _wanted_raw(self):
        info = self._info_ptr()
        return struct.unpack("<i", self.mem.read(info + OFF_WANTED, 4))[0]

    def _wanted_stars(self):
        raw = self._wanted_raw()
        if raw <= 0:
            return 0
        return max(0, raw - 1)

    def _write_wanted(self, stars):
        raise TrainerError("Wanted level writes are disabled. The CPlayerInfo +0x8A0/+0x8A4/+0x8A8 writes are not safe.")

    def wanted(self, level=None, never=None):
        self.freeze["wanted"] = False
        raise TrainerError("Wanted level is disabled until the real offset is verified. It will not be written.")

    def set_speed(self, mult, freeze=None):
        with self.lock:
            mult = max(1.0, min(2.5, float(mult)))
            self.speed = mult
            info = self._info_ptr()
            self.mem.write(info + OFF_RUN_SPEED, struct.pack("<f", mult))
            if freeze is not None:
                self.freeze["speed"] = bool(freeze)
            return {"speed": mult, "applied": ["run"], "runSpeed": mult}

    def set_swim_speed(self, mult, freeze=None):
        with self.lock:
            mult = max(1.0, min(2.5, float(mult)))
            self.swim_speed = mult
            info = self._info_ptr()
            self.mem.write(info + OFF_SWIM_SPEED, struct.pack("<f", mult))
            if freeze is not None:
                self.freeze["swim"] = bool(freeze)
            return {"swimSpeed": mult, "freeze": self.freeze["swim"]}

    def _apply_seatbelt(self, on):
        self._refresh_ped()
        if not self.mem.is_rw(self.ped + OFF_SEATBELT, 1):
            raise TrainerError("Seatbelt address is not writable")
        cur = self.mem.read(self.ped + OFF_SEATBELT, 1)[0]
        new = (cur | SEATBELT_BIT) if on else (cur & ~SEATBELT_BIT)
        if new != cur:
            self.mem.write(self.ped + OFF_SEATBELT, bytes([new & 0xFF]))
        return new

    def set_seatbelt(self, on):
        with self.lock:
            self.freeze["seatbelt"] = bool(on)
            val = self._apply_seatbelt(bool(on))
            self.note("Seatbelt %s" % ("ON" if on else "OFF"))
            return {"seatbelt": bool(on), "byte": val}

    def _apply_noragdoll(self, on):
        self._refresh_ped()
        for off, mask in ((NORAGDOLL_OFF1, NORAGDOLL_MASK1), (NORAGDOLL_OFF2, NORAGDOLL_MASK2)):
            if not self.mem.is_rw(self.ped + off, 1):
                raise TrainerError("No Ragdoll address is not writable")
            cur = self.mem.read(self.ped + off, 1)[0]
            new = (cur | mask) if on else (cur & ~mask)
            if new != cur:
                self.mem.write(self.ped + off, bytes([new & 0xFF]))
        return bool(on)

    def set_noragdoll(self, on):
        with self.lock:
            self.freeze["noragdoll"] = bool(on)
            self._apply_noragdoll(bool(on))
            self.note("No Ragdoll %s" % ("ON" if on else "OFF"))
            return {"noragdoll": bool(on)}

    def armor_from_scan(self, addr_hex):
        """Record armor offset relative to the player if the locked address sits inside the player struct."""
        self._refresh_ped()
        addr = int(str(addr_hex), 16)
        off = addr - self.ped
        if not (0 < off < 0x2000):
            raise TrainerError("That address is not inside the player struct")
        self.ped_info.setdefault("offsets", {})["armor"] = off
        self.save_profile()
        return {"armorOffset": "0x%X" % off}

    def _is_exec_ptr(self, addr):
        mem = self.need_mem()
        if addr < 0x10000:
            return False
        for m in mem.maps:
            if m["start"] <= addr < m["end"] and m["name"] in ("executable", "eboot.bin"):
                return True
        return False

    def _decode_stat(self, obj):
        raw = struct.unpack("<I", self.mem.read(obj + 0x0C, 4))[0]
        return raw ^ ((obj + 0x0C) & 0xFFFFFFFF)

    def _encode_stat(self, obj, value):
        return (int(value) ^ ((obj + 0x0C) & 0xFFFFFFFF)) & 0xFFFFFFFF

    def _valid_stat_obj(self, obj):
        mem = self.mem
        if obj % 8 or not mem.is_rw(obj, 0x10):
            return None
        blob = mem.try_read(obj, 0x10)
        if not blob:
            return None
        vt = u64(blob, 0)
        if not self._is_exec_ptr(vt):
            return None
        raw = struct.unpack_from("<I", blob, 0x0C)[0]
        dec = raw ^ ((obj + 0x0C) & 0xFFFFFFFF)
        if dec > 100:
            return None
        return dec

    def locate_stats(self, force=False):
        mem = self.need_mem()
        if (not force and self.stat_cache.get("pid") == self.pid
                and len(self.stat_cache.get("objects") or {}) == 24):
            return self.stat_cache["objects"]
        found = {}
        started = time.time()
        scanned = 0
        mem.refresh_maps()
        regions = []
        for m in mem.maps:
            if (m["prot"] & 3) != 3 or m["end"] <= m["start"]:
                continue
            name = (m["name"] or "").lower()
            if "gpu" in name or "backbuffer" in name:
                continue
            if m["name"] not in ("", None) and not name.startswith("anon"):
                if m["name"] != "executable":
                    continue
            size = m["end"] - m["start"]
            if size > 0x40000000:
                continue
            regions.append((0 if m["name"] in ("", None) or name.startswith("anon") else 1, -size, m["start"], m["end"]))
        regions.sort()
        pats = {struct.pack("<I", h): key for h, key in STAT_HASHES.items()}
        for _, size, start, end in regions:
            pos = start
            tail = b""
            while pos < end and len(found) < 24:
                if time.time() - started > 55:
                    break
                n = min(CHUNK, end - pos)
                data = mem.try_read(pos, n)
                if data is None:
                    pos += n
                    tail = b""
                    continue
                scanned += n
                buf = tail + data
                base_addr = pos - len(tail)
                for pat, key in pats.items():
                    if key in found:
                        continue
                    i = buf.find(pat)
                    while i != -1:
                        addr = base_addr + i
                        if addr % 4 == 0 and i + 16 <= len(buf):
                            ptr = u64(buf, i + 8)
                            if self._valid_stat_obj(ptr) is not None:
                                found[key] = ptr
                                break
                        i = buf.find(pat, i + 1)
                tail = buf[-15:]
                pos += n
            if len(found) >= 24 or time.time() - started > 55:
                break
        if len(found) < 24:
            raise TrainerError("Story Mode stat table not found (%d/24). Load Story Mode and try Read Stats again." % len(found))
        self.stat_cache = {"pid": self.pid, "objects": found}
        self.note("Story stats located: 24 objects in %.1fs, %.1f MB" % (time.time() - started, scanned / 1048576))
        return found

    def read_stats(self):
        with self.lock:
            objs = self.locate_stats()
            out = {}
            for sp in CHARACTERS:
                row = {}
                for sk in SKILLS:
                    obj = objs[(sp, sk)]
                    dec = self._decode_stat(obj)
                    row[sk] = dec
                out[sp] = row
            return {"stats": out, "labels": CHAR_LABEL}

    def max_stats(self, who):
        with self.lock:
            who = str(who or "").upper()
            if who in ("ALL", "ALL3", "ALL 3"):
                targets = list(CHARACTERS)
            elif who in CHARACTERS:
                targets = [who]
            elif who in ("MICHAEL",):
                targets = ["SP0"]
            elif who in ("FRANKLIN",):
                targets = ["SP1"]
            elif who in ("TREVOR",):
                targets = ["SP2"]
            else:
                raise TrainerError("Choose Michael, Franklin, Trevor, or all 3")
            objs = self.locate_stats()
            written = {}
            for sp in targets:
                written[sp] = {}
                for sk in SKILLS:
                    obj = objs[(sp, sk)]
                    enc = self._encode_stat(obj, 100)
                    self.mem.write(obj + 0x0C, struct.pack("<I", enc))
                    back = self._decode_stat(obj)
                    if back != 100:
                        raise TrainerError("Stat readback failed for %s %s: %s" % (sp, sk, back))
                    written[sp][sk] = back
            return {"maxed": written, "stats": self.read_stats()["stats"]}


    def _ptr_ok(self, addr, length=8):
        return addr >= 0x10000000 and addr % 8 == 0 and self.mem and self.mem.is_rw(addr, length)

    def _weapon_info(self):
        self._refresh_ped()
        wm = self.mem.read_u64(self.ped + 0x1098)
        if not self._ptr_ok(wm, 0x28):
            return None
        wi = self.mem.read_u64(wm + 0x20)
        if not self._ptr_ok(wi, 0x2F8):
            return None
        return wi

    def _read_weapon_stats(self, wi):
        return {
            "damage": f32(self.mem.read(wi + 0xB0, 4)),
            "spread": f32(self.mem.read(wi + 0x74, 4)),
            "range": f32(self.mem.read(wi + 0x28C, 4)),
            "recoil": f32(self.mem.read(wi + 0x2F4, 4)),
        }

    def _cache_weapon(self, wi):
        if wi not in self.weapon_orig:
            self.weapon_orig[wi] = self._read_weapon_stats(wi)

    def _apply_weapon_mods(self):
        wi = self._weapon_info()
        if not wi:
            return None
        self._cache_weapon(wi)
        orig = self.weapon_orig[wi]
        targets = {
            "damage": 1000.0 if self.freeze.get("oneshot") else orig["damage"],
            "spread": 0.0 if self.freeze.get("nospread") else orig["spread"],
            "range": 500.0 if self.freeze.get("maxrange") else orig["range"],
            "recoil": 0.0 if self.freeze.get("norecoil") else orig["recoil"],
        }
        offs = {"damage": 0xB0, "spread": 0x74, "range": 0x28C, "recoil": 0x2F4}
        for key, off in offs.items():
            cur = f32(self.mem.read(wi + off, 4))
            if not finite(cur) or abs(cur - targets[key]) > 0.0001:
                if finite(targets[key]):
                    self.mem.write(wi + off, struct.pack("<f", targets[key]))
        return wi

    def set_weapon_mod(self, name, on):
        if name not in ("oneshot", "nospread", "norecoil", "maxrange"):
            raise TrainerError("Unknown weapon mod")
        with self.lock:
            self.freeze[name] = bool(on)
            wi = self._apply_weapon_mods()
            if not wi and on:
                self.freeze[name] = False
                raise TrainerError("No weapon info found. Hold a weapon and try again.")
            return {"weapon": None if not wi else "0x%X" % wi, "stats": None if not wi else self._read_weapon_stats(wi), "mods": {k: self.freeze.get(k) for k in ("oneshot", "nospread", "norecoil", "maxrange")}}

    def restore_weapon(self):
        with self.lock:
            for k in ("oneshot", "nospread", "norecoil", "maxrange"):
                self.freeze[k] = False
            self._restore_weapons()
            wi = self._weapon_info()
            return {"restored": True, "stats": None if not wi else self._read_weapon_stats(wi)}

    def _restore_weapons(self):
        if not self.mem:
            self.weapon_orig = {}
            return
        offs = {"damage": 0xB0, "spread": 0x74, "range": 0x28C, "recoil": 0x2F4}
        for wi, orig in list(self.weapon_orig.items()):
            if not self._ptr_ok(wi, 0x2F8):
                continue
            for key, off in offs.items():
                if finite(orig[key]):
                    self.mem.write(wi + off, struct.pack("<f", orig[key]))
        self.weapon_orig = {}

    def _vehicle_ptr(self):
        self._refresh_ped()
        v = self.mem.read_u64(self.ped + 0xCF0)
        if not self._ptr_ok(v, 0xC70):
            return None
        return v

    def _handling_ptr(self, veh):
        h = self.mem.read_u64(veh + 0x930)
        if not self._ptr_ok(h, 0xFC):
            return None
        return h

    def set_gravity(self, value):
        with self.lock:
            veh = self._vehicle_ptr()
            if not veh:
                raise TrainerError("Sit in a vehicle first")
            cur = f32(self.mem.read(veh + 0xC6C, 4))
            if not finite(cur) or not (-50.0 <= cur <= 100.0):
                raise TrainerError("Vehicle gravity does not look valid")
            value = float(value)
            if value not in (9.8, 5.0, 2.5, 0.0, 20.0):
                raise TrainerError("Unknown gravity preset")
            self.mem.write(veh + 0xC6C, struct.pack("<f", value))
            return {"gravity": f32(self.mem.read(veh + 0xC6C, 4))}

    def _cache_handling(self, h):
        if h not in self.handling_orig:
            self.handling_orig[h] = {
                "drive": f32(self.mem.read(h + 0x4C, 4)),
                "brake": f32(self.mem.read(h + 0x6C, 4)),
                "deform": f32(self.mem.read(h + 0xC8, 4)),
                "collision": f32(self.mem.read(h + 0xF0, 4)),
                "weapon": f32(self.mem.read(h + 0xF4, 4)),
                "engine": f32(self.mem.read(h + 0xF8, 4)),
            }

    def _apply_handling(self):
        veh = self._vehicle_ptr()
        if not veh:
            return None
        h = self._handling_ptr(veh)
        if not h:
            return None
        self._cache_handling(h)
        orig = self.handling_orig[h]
        if not all(finite(orig[k]) for k in orig):
            raise TrainerError("Handling values are not valid floats")
        if self.freeze.get("nodamage"):
            for off in (0xC8, 0xF0, 0xF4, 0xF8):
                self.mem.write(h + off, struct.pack("<f", 0.0))
        else:
            self.mem.write(h + 0xC8, struct.pack("<f", orig["deform"]))
            self.mem.write(h + 0xF0, struct.pack("<f", orig["collision"]))
            self.mem.write(h + 0xF4, struct.pack("<f", orig["weapon"]))
            self.mem.write(h + 0xF8, struct.pack("<f", orig["engine"]))
        brake = min(5.0, orig["brake"] * 2.5) if self.freeze.get("superbrakes") else orig["brake"]
        drive = min(5.0, orig["drive"] * 2.0) if self.freeze.get("driveboost") else orig["drive"]
        self.mem.write(h + 0x6C, struct.pack("<f", brake))
        self.mem.write(h + 0x4C, struct.pack("<f", drive))
        return h

    def set_handling_mod(self, name, on):
        if name not in ("nodamage", "superbrakes", "driveboost"):
            raise TrainerError("Unknown handling mod")
        with self.lock:
            self.freeze[name] = bool(on)
            h = self._apply_handling()
            if not h and on:
                self.freeze[name] = False
                raise TrainerError("No vehicle handling found. Sit in a vehicle and try again.")
            return {"handling": None if not h else "0x%X" % h, "on": bool(self.freeze.get(name))}

    def restore_handling(self):
        with self.lock:
            for k in ("nodamage", "superbrakes", "driveboost"):
                self.freeze[k] = False
            self._restore_handling()
            return {"restored": True}

    def _restore_handling(self):
        if not self.mem:
            self.handling_orig = {}
            return
        for h, orig in list(self.handling_orig.items()):
            if not self._ptr_ok(h, 0xFC):
                continue
            pairs = (("drive", 0x4C), ("brake", 0x6C), ("deform", 0xC8), ("collision", 0xF0), ("weapon", 0xF4), ("engine", 0xF8))
            for key, off in pairs:
                if finite(orig[key]):
                    self.mem.write(h + off, struct.pack("<f", orig[key]))
        self.handling_orig = {}

    # ---------- freeze ----------
    def _freeze_loop(self):
        last_auto_check = 0.0
        while not self.stop.wait(0.03 if any(self.freeze.get(k) for k in FRAME_BITS) else 0.25):
            try:
                if time.time() - last_auto_check >= 1.0:
                    last_auto_check = time.time()
                    self._check_auto_reset()
                with self.lock:
                    if not self.mem or not self.client.connected:
                        continue
                    if self.ped and (self.freeze.get("ammo") or self.freeze.get("clip")):
                        if self.freeze.get("ammo"):
                            self._set_ammo_bit(AMMO_BIT, True)
                        if self.freeze.get("clip"):
                            self._set_ammo_bit(CLIP_BIT, True)
                    bits = 0
                    for name, bit in FRAME_BITS.items():
                        if self.freeze.get(name):
                            bits |= bit
                    if bits and self.ped:
                        addr = self._frame_addr()
                        cur = struct.unpack("<I", self.mem.read(addr, 4))[0]
                        newf = cur | bits
                        if newf != cur:
                            self.mem.write(addr, struct.pack("<I", newf & 0xFFFFFFFF))
                    if self.freeze.get("stamina") and self.ped:
                        self._fill_stamina()
                    if self.freeze.get("cargod") and self.ped:
                        v = self.find_vehicle()
                        if v:
                            self._lock_vehicle_health(v["addr"])
                    if self.ped and any(self.freeze.get(k) for k in ("oneshot", "nospread", "norecoil", "maxrange")):
                        self._apply_weapon_mods()
                    if self.ped and any(self.freeze.get(k) for k in ("nodamage", "superbrakes", "driveboost")):
                        self._apply_handling()
                    if self.freeze["god"] and self.ped:
                        self._refresh_ped()
                        mx = f32(self.mem.read(self.ped + OFF_MAX_HEALTH, 4))
                        self.mem.write(self.ped + OFF_HEALTH, struct.pack("<f", mx))
                        self._set_invincible(self.ped + OFF_FLAGS, True)
                        armor = self.ped_info.get("offsets", {}).get("armor")
                        if armor is not None:
                            self.mem.write(self.ped + int(armor), struct.pack("<f", 100.0))
                    if self.freeze["wanted"]:
                        self.freeze["wanted"] = False
                    if self.freeze["speed"] and self.ped:
                        info = self._info_ptr()
                        self.mem.write(info + OFF_RUN_SPEED, struct.pack("<f", self.speed))
                    if self.freeze.get("swim") and self.ped:
                        info = self._info_ptr()
                        self.mem.write(info + OFF_SWIM_SPEED, struct.pack("<f", self.swim_speed))
                    if self.freeze.get("seatbelt") and self.ped:
                        self._apply_seatbelt(True)
                    if self.freeze.get("noragdoll") and self.ped:
                        self._apply_noragdoll(True)
                    if self.freeze.get("autotp") and self.ped:
                        wp = self.find_waypoint()
                        if wp:
                            key = (round(wp["x"], 1), round(wp["y"], 1))
                            if key != self._last_wp:
                                self._last_wp = key
                                self.teleport(wp["x"], wp["y"], -210.0)
                                self.note("Auto-TP to Waypoint (%.1f, %.1f)" % (wp["x"], wp["y"]))
            except Exception as e:
                self.note("Freeze stopped: %s" % e)
                self.freeze = {k: False for k in self.freeze}

    # ---------- session-exit auto reset ----------
    def _in_session(self):
        """In-world check: WorldPTR (eboot_base + 0x56BEFA8 -> world -> *(world + 8)) resolves to a valid player ped."""
        if not self.client.connected or not self.mem or self.pid is None:
            return False
        try:
            return self._chain_ped() is not None
        except Exception:
            return False

    def _any_active(self):
        return any(bool(v) for v in self.freeze.values()) or bool(self.weapon_orig) or bool(self.handling_orig) \
            or abs(float(self.speed or 1.0) - 1.0) > 1e-6 or abs(float(self.swim_speed or 1.0) - 1.0) > 1e-6

    def reset_all(self):
        """Turn every toggle off and restore patched weapon/handling/flag values, staying connected."""
        with self.lock:
            if self.mem and self.client.connected:
                try:
                    self._restore_weapons()
                except Exception:
                    pass
                try:
                    self._restore_handling()
                except Exception:
                    pass
                ped = self.ped
                if ped and self.mem.is_rw(ped, PED_READ_LEN):
                    if self.freeze.get("god"):
                        try:
                            self._set_invincible(ped + OFF_FLAGS, False)
                        except Exception:
                            pass
                    if self.freeze.get("seatbelt"):
                        try:
                            if self.mem.is_rw(ped + OFF_SEATBELT, 1):
                                cur = self.mem.read(ped + OFF_SEATBELT, 1)[0]
                                self.mem.write(ped + OFF_SEATBELT, bytes([(cur & ~SEATBELT_BIT) & 0xFF]))
                        except Exception:
                            pass
                    if self.freeze.get("noragdoll"):
                        try:
                            for off, mask in ((NORAGDOLL_OFF1, NORAGDOLL_MASK1), (NORAGDOLL_OFF2, NORAGDOLL_MASK2)):
                                if self.mem.is_rw(ped + off, 1):
                                    cur = self.mem.read(ped + off, 1)[0]
                                    self.mem.write(ped + off, bytes([(cur & ~mask) & 0xFF]))
                        except Exception:
                            pass
                    try:
                        inv = self.mem.read_u64(ped + OFF_WEAPONS)
                        if self.mem.is_rw(inv, OFF_AMMO_FLAGS + 1):
                            cur = self.mem.read(inv + OFF_AMMO_FLAGS, 1)[0]
                            new = cur
                            if self.freeze.get("ammo"):
                                new &= ~AMMO_BIT
                            if self.freeze.get("clip"):
                                new &= ~CLIP_BIT
                            if new != cur:
                                self.mem.write(inv + OFF_AMMO_FLAGS, bytes([new & 0xFF]))
                    except Exception:
                        pass
                    try:
                        info = self.mem.read_u64(ped + OFF_PLAYER_INFO)
                        if self.mem.is_rw(info, OFF_RUN_SPEED + 4):
                            bits = 0
                            for name, bit in FRAME_BITS.items():
                                if self.freeze.get(name):
                                    bits |= bit
                            if bits and self.mem.is_rw(info + OFF_FRAME_FLAGS, 4):
                                cur = struct.unpack("<I", self.mem.read(info + OFF_FRAME_FLAGS, 4))[0]
                                newf = cur & ~bits
                                if newf != cur:
                                    self.mem.write(info + OFF_FRAME_FLAGS, struct.pack("<I", newf & 0xFFFFFFFF))
                            if self.freeze.get("speed") or abs(float(self.speed or 1.0) - 1.0) > 1e-6:
                                self.mem.write(info + OFF_RUN_SPEED, struct.pack("<f", 1.0))
                            if self.freeze.get("swim") or abs(float(self.swim_speed or 1.0) - 1.0) > 1e-6:
                                if self.mem.is_rw(info + OFF_SWIM_SPEED, 4):
                                    self.mem.write(info + OFF_SWIM_SPEED, struct.pack("<f", 1.0))
                    except Exception:
                        pass
            self.freeze = {k: False for k in self.freeze}
            self.weapon_orig = {}
            self.handling_orig = {}
            self.speed = 1.0
            self.swim_speed = 1.0
            return {"reset": True}

    def _reset_auto_tracking(self):
        self._was_in_match = False
        self._out_of_match_misses = 0
        self._exit_had_active = False

    def _check_auto_reset(self):
        """Debounced: 2 consecutive out-of-world polls after being in a session resets toggles."""
        with self.lock:
            if not self.client.connected or not self.mem or self.pid is None:
                if self._any_active():
                    self.freeze = {k: False for k in self.freeze}
                    self.weapon_orig = {}
                    self.handling_orig = {}
                    self.speed = 1.0
                    self.swim_speed = 1.0
                self._reset_auto_tracking()
                self._auto_pid = None
                return
            if self._auto_pid is not None and self.pid != self._auto_pid:
                if self._any_active():
                    self.reset_all()
                self._reset_auto_tracking()
            self._auto_pid = self.pid
            if self._in_session():
                self._was_in_match = True
                self._out_of_match_misses = 0
                self._exit_had_active = False
                return
            if not self._was_in_match:
                return
            self._out_of_match_misses += 1
            # _refresh_ped may already have dropped freeze flags on the first bad poll,
            # so remember whether anything was active when the session dropped.
            if self._any_active():
                self._exit_had_active = True
            if self._out_of_match_misses >= 2:
                had_active = self._exit_had_active or self._any_active()
                self._reset_auto_tracking()
                if had_active:
                    self.reset_all()
                    self.auto_reset_count += 1
                    self.last_auto_reset = "Left session — toggles reset"
                    self.note("Left session: toggles reset automatically")

    def disconnect(self):
        with self.lock:
            if self.mem and self.client.connected:
                try:
                    self._restore_weapons()
                except Exception:
                    pass
                try:
                    self._restore_handling()
                except Exception:
                    pass
            self.freeze = {k: False for k in self.freeze}
            self.weapon_orig = {}
            self.handling_orig = {}
            self.client.close()
            self.mem = None
            self.pid = None
            self.ped = None
            self.ped_info = {}
            self.candidates = []
            self.stat_cache = {"pid": None, "objects": {}}
            self.speed = 1.0
            self._reset_auto_tracking()
            self._auto_pid = None
            self.note("Disconnected")
            return {"disconnected": True}


    def _weapon_stats_view(self):
        if not self.ped or not self.mem:
            return None
        try:
            wi = self._weapon_info()
            if not wi:
                return None
            st = self._read_weapon_stats(wi)
            return {k: round(v, 3) for k, v in st.items()}
        except Exception:
            return None

    def state(self):
        self._check_auto_reset()
        with self.lock:
            return self._state_locked()

    def _state_locked(self):
        extra = {}
        if self.ped and self.mem:
            try:
                extra["wanted"] = self._wanted_stars()
                info = self.mem.read_u64(self.ped + OFF_PLAYER_INFO)
                if self.mem.is_rw(info, OFF_RUN_SPEED + 4):
                    extra["runSpeed"] = round(f32(self.mem.read(info + OFF_RUN_SPEED, 4)), 2)
                if self.mem.is_rw(info + OFF_SWIM_SPEED, 4):
                    extra["swimSpeed"] = round(f32(self.mem.read(info + OFF_SWIM_SPEED, 4)), 2)
                if self.mem.is_rw(self.ped + OFF_SEATBELT, 1):
                    extra["seatbelt"] = bool(self.mem.read(self.ped + OFF_SEATBELT, 1)[0] & SEATBELT_BIT)
                if self.mem.is_rw(self.ped + NORAGDOLL_OFF1, 1):
                    extra["noragdoll"] = bool((self.mem.read(self.ped + NORAGDOLL_OFF1, 1)[0] & NORAGDOLL_MASK1) == NORAGDOLL_MASK1)
                try:
                    extra["money"] = self.read_money()
                except TrainerError:
                    extra["money"] = None
                inv = self.mem.read_u64(self.ped + OFF_WEAPONS)
                if self.mem.is_rw(inv, OFF_AMMO_FLAGS + 1):
                    extra["ammoFlags"] = self.mem.read(inv + OFF_AMMO_FLAGS, 1)[0]
                extra["visibleByte"] = self.mem.read(self.ped + OFF_VISIBLE, 1)[0]
                if self.mem.is_rw(info + OFF_FRAME_FLAGS, 4):
                    extra["frameFlags"] = struct.unpack("<I", self.mem.read(info + OFF_FRAME_FLAGS, 4))[0]
                if self.mem.is_rw(info + OFF_STAMINA, 8):
                    extra["stamina"] = [round(f32(self.mem.read(info + OFF_STAMINA, 4)), 1),
                                        round(f32(self.mem.read(info + OFF_STAMINA_MAX, 4)), 1)]
            except Exception:
                pass
        return {"connected": self.client.connected, "pid": self.pid,
                "wanted": extra.get("wanted"), "runSpeed": extra.get("runSpeed"),
                "money": extra.get("money"), "ammoFlags": extra.get("ammoFlags"),
                "visibleByte": extra.get("visibleByte"), "frameFlags": extra.get("frameFlags"),
                "stamina": extra.get("stamina"),
                "titleId": self.info.get("titleId") if self.pid else None,
                "player": self.ped_view() if self.ped and self.mem else None,
                "locks": self.locks_view() if self.mem else {},
                "freeze": self.freeze, "speed": self.speed,
                "weaponStats": self._weapon_stats_view(),
                "savedSpot": self.saved_spot, "savedTeleports": self._load_saved_teleports(), "scan": self.scan_view(),
                "savedProfile": self.profile, "log": self.log[-12:],
                "inWorld": self._in_session(),
                "autoResetCount": self.auto_reset_count, "lastAutoReset": self.last_auto_reset}


TRAINER = Trainer()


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
        if self.path in ("/", "/index.html"):
            try:
                with open(os.path.join(HERE, "index.html"), "rb") as f:
                    body = f.read()
            except OSError:
                body = b"index.html missing"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path in ("/api/state", "/api/status"):
            try:
                self._json(TRAINER.state())
            except Exception as e:
                self._json({"error": str(e)}, 500)
        elif self.path == "/api/maps":
            try:
                self._json({"maps": TRAINER.maps_view()})
            except Exception as e:
                self._json({"error": str(e)}, 400)
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            req = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            req = {}
        t = TRAINER
        routes = {
            "/api/connect": lambda: t.connect(req.get("ip", DEFAULT_PS5), int(req.get("port", 744))),
            "/api/disconnect": lambda: t.disconnect(),
            "/api/locate": lambda: t.locate(),
            "/api/select": lambda: t.select_candidate(req["ped"]),
            "/api/heal": lambda: t.heal(),
            "/api/god": lambda: t.god(bool(req.get("on"))),
            "/api/teleport": lambda: t.teleport(req["x"], req["y"], req["z"]),
            "/api/save_spot": lambda: t.save_spot(),
            "/api/teleports/list": lambda: t.list_saved_teleports(),
            "/api/teleports/save": lambda: t.save_named_teleport(req.get("name")),
            "/api/teleports/go": lambda: t.teleport_saved(req.get("name")),
            "/api/teleports/delete": lambda: t.delete_saved_teleport(req.get("name")),
            "/api/teleport_back": lambda: t.teleport_back(),
            "/api/teleport_waypoint": lambda: t.teleport_waypoint(),
            "/api/autotp": lambda: t.set_autotp(bool(req.get("on"))),
            "/api/vehicle": lambda: t.vehicle_action(req.get("god"), bool(req.get("repair"))),
            "/api/weapon": lambda: t.set_weapon_mod(req.get("name"), bool(req.get("on"))),
            "/api/weapon/restore": lambda: t.restore_weapon(),
            "/api/gravity": lambda: t.set_gravity(req.get("value")),
            "/api/handling": lambda: t.set_handling_mod(req.get("name"), bool(req.get("on"))),
            "/api/handling/restore": lambda: t.restore_handling(),
            "/api/scan/first": lambda: t.scan_first(req.get("type", "int32"), req.get("value", 0)),
            "/api/scan/next": lambda: t.scan_next(req.get("mode", "exact"), req.get("value")),
            "/api/lock": lambda: t.lock_address(req["name"], req["addr"], req.get("type", "int32")),
            "/api/unlock": lambda: t.unlock(req["name"]),
            "/api/set": lambda: t.set_lock(req["name"], req["value"]),
            "/api/stats/read": lambda: t.read_stats(),
            "/api/stats/max": lambda: t.max_stats(req.get("who", "all")),
            "/api/ammo": lambda: t.set_ammo(req.get("ammo"), req.get("clip")),
            "/api/frame": lambda: t.set_frame_flag(req.get("name"), bool(req.get("on"))),
            "/api/stamina": lambda: t.set_stamina(bool(req.get("on"))),
            "/api/invisible": lambda: t.set_invisible(bool(req.get("on"))),
            "/api/wanted": lambda: t.wanted(req.get("level"), req.get("never")),
            "/api/speed": lambda: t.set_speed(req.get("value", 1.0), req.get("freeze")),
            "/api/swim": lambda: t.set_swim_speed(req.get("value", 1.0), req.get("freeze")),
            "/api/seatbelt": lambda: t.set_seatbelt(bool(req.get("on"))),
            "/api/noragdoll": lambda: t.set_noragdoll(bool(req.get("on"))),
            "/api/armor_offset": lambda: t.armor_from_scan(req["addr"]),
        }
        fn = routes.get(self.path)
        if not fn:
            return self._json({"error": "not found"}, 404)
        try:
            self._json({"ok": True, "result": fn()})
        except (TrainerError, OSError, KeyError, ValueError) as e:
            if isinstance(e, OSError):
                t.client.close()
            self._json({"ok": False, "error": str(e)}, 400)


def main():
    port = WEB_PORT
    if len(sys.argv) > 1:
        port = int(sys.argv[1])
    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    url = "http://127.0.0.1:%d" % port
    print("GTA V PS5 trainer running at %s (phone: http://<this PC's IP>:%d)" % (url, port))
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
