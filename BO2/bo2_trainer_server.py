#!/usr/bin/env python3
"""
Black Ops II (PPSA34502) Web URL Trainer for PS5 Pro (ps5debug-NG port 744).
- Pure Python 3 stdlib, zero external dependencies.
- 100% RW .data/.bss memory engine (no .text patches, no port 9021 payloads).
- Dynamic dvar & player discovery with strict pre-write byte verification and exact OFF restore.
"""

import argparse
import http.server
import json
import os
import socket
import struct
import threading
import time
import urllib.parse

DEFAULT_PS5_HOST = os.environ.get("PS5_IP", "192.168.1.100")

PS5_MAGIC = 0xFFAABBCC
CMD_PROC_LIST = 0xBDAA0001
CMD_PROC_READ = 0xBDAA0002
CMD_PROC_WRITE = 0xBDAA0003
CMD_PROC_MAPS = 0xBDAA0004
CMD_PROC_INFO = 0xBDAA000A
STATUS_OK = 0x80000000

TARGET_TITLE_ID = "PPSA34502"
DVAR_STRIDE = 0x70
DVAR_OFF_NAME = 0x00
DVAR_OFF_FLAGS = 0x18
DVAR_OFF_TYPE = 0x1C
DVAR_OFF_CURRENT = 0x28
DVAR_OFF_LATCHED = 0x38

DVAR_TYPE_BOOL = 1
DVAR_TYPE_FLOAT = 2
DVAR_TYPE_INT = 6
DVAR_TYPE_ENUM = 7

GENTITY_SIZE = 0x368
GENTITY_OFF_NUMBER = 0x00
GENTITY_OFF_CLIENT = 0x158
GENTITY_OFF_HEALTH = 0x1C4
GCLIENT_OFF_SCORE = 0x55C8  # Verified from live codzm.elf field table
GCLIENT_OFF_CLIENTNUM = 0x1A0
GCLIENT_SIZE = 0x57F8  # live g_clients stride in codzm.elf
GOD_HEALTH = 10000
MAX_PLAYER_SLOTS = 18
KNOWN_GENTITIES = (0x1738740, 0x1739830, 0x173D4D0, 0x173C3E0)
# Live 01.011 codmp.elf g_entities[0]. Zombies offsets above stay unchanged.
KNOWN_GENTITIES_MP = (0x173C3C0,)

DVAR_SPECS = [
    ("cg_fov", DVAR_TYPE_FLOAT),
    ("cg_fovScale", DVAR_TYPE_FLOAT),
    ("player_sustainAmmo", DVAR_TYPE_BOOL),
    ("player_sprintUnlimited", DVAR_TYPE_BOOL),
    ("player_clipSizeMultiplier", DVAR_TYPE_FLOAT),
    ("player_meleeRange", DVAR_TYPE_FLOAT),
    ("player_sprintSpeedScale", DVAR_TYPE_FLOAT),
    ("g_speed", DVAR_TYPE_INT),
    ("jump_height", DVAR_TYPE_FLOAT),
    ("bg_fallDamageMinHeight", DVAR_TYPE_FLOAT),
    ("bg_fallDamageMaxHeight", DVAR_TYPE_FLOAT),
    ("timescale", DVAR_TYPE_FLOAT),
    ("r_fog", DVAR_TYPE_BOOL),
    ("perk_weapRateMultiplier", DVAR_TYPE_FLOAT),
    ("perk_weapReloadMultiplier", DVAR_TYPE_FLOAT),
    ("perk_weapSpreadMultiplier", DVAR_TYPE_FLOAT),
    ("g_ai", DVAR_TYPE_BOOL),
    ("ai_disableSpawn", DVAR_TYPE_BOOL),
    ("cg_thirdPerson", DVAR_TYPE_INT),
    ("bg_weaponBobMax", DVAR_TYPE_FLOAT),
    ("cg_gun_x", DVAR_TYPE_FLOAT),
]

TOGGLE_DEFS = {
    "infinite_ammo": {
        "label": "Infinite Ammo",
        "dvars": [("player_sustainAmmo", DVAR_TYPE_BOOL, 1)],
    },
    "unlimited_sprint": {
        "label": "Unlimited Sprint",
        "dvars": [("player_sprintUnlimited", DVAR_TYPE_BOOL, 1)],
    },
    "super_speed": {
        "label": "Super Speed (2x)",
        "dvars": [
            ("g_speed", DVAR_TYPE_INT, 380),
            ("player_sprintSpeedScale", DVAR_TYPE_FLOAT, 2.5),
        ],
    },
    "super_jump": {
        "label": "Super Jump + No Fall Damage",
        "dvars": [
            ("jump_height", DVAR_TYPE_FLOAT, 200.0),
            ("bg_fallDamageMinHeight", DVAR_TYPE_FLOAT, 9999.0),
            ("bg_fallDamageMaxHeight", DVAR_TYPE_FLOAT, 9999.0),
        ],
    },
    "big_clips": {
        "label": "5x Clip / Magazine Size",
        "dvars": [("player_clipSizeMultiplier", DVAR_TYPE_FLOAT, 5.0)],
    },
    "super_melee": {
        "label": "Super Melee Range",
        "dvars": [("player_meleeRange", DVAR_TYPE_FLOAT, 500.0)],
    },
    "fast_perks": {
        "label": "Super Perks (Rapid Fire / Fast Reload / Tight Spread)",
        "dvars": [
            ("perk_weapRateMultiplier", DVAR_TYPE_FLOAT, 0.15),
            ("perk_weapReloadMultiplier", DVAR_TYPE_FLOAT, 0.05),
            ("perk_weapSpreadMultiplier", DVAR_TYPE_FLOAT, 0.05),
        ],
    },
    "freeze_zombies": {
        "label": "Freeze Zombies (Disable AI)",
        "dvars": [("g_ai", DVAR_TYPE_BOOL, 0)],
    },
    "no_spawns": {
        "label": "Disable Zombie Spawns",
        "dvars": [("ai_disableSpawn", DVAR_TYPE_BOOL, 1)],
    },
    "no_fog": {
        "label": "No Fog",
        "dvars": [("r_fog", DVAR_TYPE_BOOL, 0)],
    },
    "third_person": {
        "label": "Third Person",
        "dvars": [("cg_thirdPerson", DVAR_TYPE_INT, 1)],
    },
    "promod": {
        "label": "Pro Mod (Gun Position + No Bob)",
        "dvars": [
            ("cg_gun_x", DVAR_TYPE_FLOAT, 4.0),
            ("bg_weaponBobMax", DVAR_TYPE_FLOAT, 0.0),
        ],
    },
}



# Multiplayer-only dvars, scanned only for codmp.elf. Zombies keeps DVAR_SPECS unchanged.
MP_DVAR_SPECS = [
    ("g_compassShowEnemies", DVAR_TYPE_BOOL),
    ("cg_drawThroughWalls", DVAR_TYPE_BOOL),
    ("cg_enemyNameFadeIn", DVAR_TYPE_INT),
    ("cg_enemyNameFadeOut", DVAR_TYPE_INT),
    ("cg_overheadNamesMaxDist", DVAR_TYPE_FLOAT),
    ("aim_lockon_enabled", DVAR_TYPE_BOOL),
    ("aim_lockon_strength", DVAR_TYPE_FLOAT),
    ("aim_lockon_region_width", DVAR_TYPE_FLOAT),
    ("aim_lockon_region_height", DVAR_TYPE_FLOAT),
    ("aim_autoaim_enabled", DVAR_TYPE_BOOL),
    ("aim_autoaim_lerp", DVAR_TYPE_FLOAT),
    ("bg_viewKickScale", DVAR_TYPE_FLOAT),
    ("bg_viewKickMax", DVAR_TYPE_FLOAT),
    ("jump_spreadAdd", DVAR_TYPE_FLOAT),
    ("jump_slowdownEnable", DVAR_TYPE_BOOL),
    ("bg_gravity", DVAR_TYPE_FLOAT),
    ("g_knockback", DVAR_TYPE_FLOAT),
    ("perk_weapAdsMultiplier", DVAR_TYPE_FLOAT),
    ("perk_weapSwitchMultiplier", DVAR_TYPE_FLOAT),
    ("perk_bulletPenetrationMultiplier", DVAR_TYPE_FLOAT),
    ("perk_armorPiercing", DVAR_TYPE_FLOAT),
    ("player_breath_hold_time", DVAR_TYPE_FLOAT),
    ("perk_extraBreath", DVAR_TYPE_FLOAT),
    ("bot_AllowGrenades", DVAR_TYPE_BOOL),
    ("r_fullbright", DVAR_TYPE_BOOL),
    ("cg_drawFPS", DVAR_TYPE_ENUM),
]

MP_TOGGLE_DEFS = {
    "mp_uav": {
        "label": "Always-On UAV / Radar",
        "dvars": [("g_compassShowEnemies", DVAR_TYPE_BOOL, 1)],
    },
    "mp_enemy_names": {
        "label": "Enemy Names Through Walls",
        "dvars": [
            ("cg_drawThroughWalls", DVAR_TYPE_BOOL, 1),
            ("cg_enemyNameFadeIn", DVAR_TYPE_INT, 99999),
            ("cg_enemyNameFadeOut", DVAR_TYPE_INT, 99999),
            ("cg_overheadNamesMaxDist", DVAR_TYPE_FLOAT, 99999.0),
        ],
    },
    "mp_aim_assist": {
        "label": "Stronger Aim Assist / Lock-On",
        "dvars": [
            ("aim_lockon_enabled", DVAR_TYPE_BOOL, 1),
            ("aim_lockon_strength", DVAR_TYPE_FLOAT, 1.0),
            ("aim_lockon_region_width", DVAR_TYPE_FLOAT, 320.0),
            ("aim_lockon_region_height", DVAR_TYPE_FLOAT, 240.0),
            ("aim_autoaim_enabled", DVAR_TYPE_BOOL, 1),
            ("aim_autoaim_lerp", DVAR_TYPE_FLOAT, 100.0),
        ],
    },
    "mp_no_recoil": {
        "label": "No Recoil Kick & Jump Accuracy",
        "dvars": [
            ("bg_viewKickScale", DVAR_TYPE_FLOAT, 0.0),
            ("bg_viewKickMax", DVAR_TYPE_FLOAT, 0.0),
            ("jump_spreadAdd", DVAR_TYPE_FLOAT, 0.0),
            ("jump_slowdownEnable", DVAR_TYPE_BOOL, 0),
        ],
    },
    "mp_low_gravity": {
        "label": "Low Gravity",
        "dvars": [("bg_gravity", DVAR_TYPE_FLOAT, 250.0)],
    },
    "mp_knockback": {
        "label": "Super Knockback",
        "dvars": [("g_knockback", DVAR_TYPE_FLOAT, 10000.0)],
    },
    "mp_fast_handling": {
        "label": "Fast Handling & Wallbangs",
        "dvars": [
            ("perk_weapAdsMultiplier", DVAR_TYPE_FLOAT, 0.1),
            ("perk_weapSwitchMultiplier", DVAR_TYPE_FLOAT, 0.1),
            ("perk_bulletPenetrationMultiplier", DVAR_TYPE_FLOAT, 10.0),
            ("perk_armorPiercing", DVAR_TYPE_FLOAT, 100.0),
        ],
    },
    "mp_sniper_breath": {
        "label": "Infinite Sniper Breath",
        "dvars": [
            ("player_breath_hold_time", DVAR_TYPE_FLOAT, 999.0),
            ("perk_extraBreath", DVAR_TYPE_FLOAT, 999.0),
        ],
    },
    "mp_no_bot_grenades": {
        "label": "Disable Bot Grenades",
        "dvars": [("bot_AllowGrenades", DVAR_TYPE_BOOL, 0)],
    },
    "mp_fullbright": {
        "label": "Fullbright Visibility",
        "dvars": [("r_fullbright", DVAR_TYPE_BOOL, 1)],
    },
    "mp_fps": {
        "label": "FPS Counter",
        "dvars": [("cg_drawFPS", DVAR_TYPE_ENUM, 1)],
    },
}


class PS5DebugError(RuntimeError):
    pass


class PS5DebugClient:
    def __init__(self, host: str, port: int, timeout: float = 5.0):
        self.host = host
        self.port = port
        self.timeout = timeout
        self._sock = None
        self._lock = threading.RLock()

    def connect(self):
        with self._lock:
            self.close()
            self._sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
            self._sock.settimeout(self.timeout)

    def close(self):
        with self._lock:
            if self._sock is not None:
                try:
                    self._sock.close()
                except OSError:
                    pass
                self._sock = None

    def _ensure(self):
        if self._sock is None:
            self.connect()

    def _recv_exact(self, n: int) -> bytes:
        if n < 0 or n > 64 * 1024 * 1024:
            self.close()
            raise PS5DebugError(f"Refusing unreasonable read of {n} bytes")
        buf = bytearray()
        deadline = time.monotonic() + max(self.timeout, 1.0) * 3
        while len(buf) < n:
            if time.monotonic() > deadline:
                self.close()
                raise PS5DebugError("Timed out reading from ps5debug-NG")
            try:
                chunk = self._sock.recv(n - len(buf))
            except OSError as exc:
                self.close()
                raise PS5DebugError(f"Socket error: {exc}") from exc
            if not chunk:
                self.close()
                raise PS5DebugError("Connection closed by ps5debug-NG")
            buf.extend(chunk)
        return bytes(buf)

    def _send_cmd(self, cmd: int, payload: bytes = b"") -> int:
        self._ensure()
        try:
            pkt = struct.pack("<III", PS5_MAGIC, cmd, len(payload)) + payload
            self._sock.sendall(pkt)
            status = struct.unpack("<I", self._recv_exact(4))[0]
        except OSError as exc:
            self.close()
            raise PS5DebugError(f"Socket error: {exc}") from exc
        if status != STATUS_OK:
            # A rejected command can leave unread bytes. Drop the socket so the next call reconnects cleanly.
            self.close()
            raise PS5DebugError(f"ps5debug-NG rejected cmd {cmd:#x} with status {status:#x}")
        return status

    def list_processes(self):
        with self._lock:
            self._send_cmd(CMD_PROC_LIST)
            count = struct.unpack("<I", self._recv_exact(4))[0]
            if count > 4096:
                self.close()
                raise PS5DebugError(f"Bad process count {count}")
            raw = self._recv_exact(count * 36)
            out = []
            for i in range(count):
                name = raw[i * 36 : i * 36 + 32].split(b"\x00", 1)[0].decode("utf-8", "replace")
                pid = struct.unpack_from("<I", raw, i * 36 + 32)[0]
                out.append({"pid": pid, "name": name})
            return out

    def get_proc_info(self, pid: int):
        with self._lock:
            self._send_cmd(CMD_PROC_INFO, struct.pack("<I", pid))
            raw = self._recv_exact(188)
            title_id = raw[108:124].split(b"\x00", 1)[0].decode("utf-8", "replace")
            content_id = raw[124:188].split(b"\x00", 1)[0].decode("utf-8", "replace")
            return {"pid": pid, "titleId": title_id, "contentId": content_id}

    def get_maps(self, pid: int):
        with self._lock:
            self._send_cmd(CMD_PROC_MAPS, struct.pack("<I", pid))
            count = struct.unpack("<I", self._recv_exact(4))[0]
            if count > 8192:
                self.close()
                raise PS5DebugError(f"Bad map count {count}")
            raw = self._recv_exact(count * 58)
            maps = []
            for i in range(count):
                mname = raw[i * 58 : i * 58 + 32].split(b"\x00", 1)[0].decode("utf-8", "replace")
                start, end = struct.unpack_from("<QQ", raw, i * 58 + 32)
                prot = struct.unpack_from("<H", raw, i * 58 + 56)[0]
                maps.append({"name": mname, "start": start, "end": end, "size": end - start, "prot": prot})
            return maps

    def read_mem(self, pid: int, addr: int, length: int) -> bytes:
        if length <= 0:
            return b""
        with self._lock:
            out = bytearray()
            chunk_max = 0x40000
            offset = 0
            while offset < length:
                sz = min(chunk_max, length - offset)
                self._send_cmd(CMD_PROC_READ, struct.pack("<IQI", pid, addr + offset, sz))
                out.extend(self._recv_exact(sz))
                offset += sz
            return bytes(out)

    def write_mem(self, pid: int, addr: int, data: bytes):
        if not data:
            return
        with self._lock:
            self._send_cmd(CMD_PROC_WRITE, struct.pack("<IQI", pid, addr, len(data)))
            try:
                self._sock.sendall(data)
                status = struct.unpack("<I", self._recv_exact(4))[0]
            except OSError as exc:
                self.close()
                raise PS5DebugError(f"Write socket error: {exc}") from exc
            if status != STATUS_OK:
                raise PS5DebugError(f"ps5debug-NG write failed with status {status:#x}")


def pack_dvar_value(dtype: int, value) -> bytes:
    if dtype == DVAR_TYPE_BOOL:
        return struct.pack("<I", 1 if value else 0)
    if dtype == DVAR_TYPE_FLOAT:
        return struct.pack("<f", float(value))
    if dtype in (DVAR_TYPE_INT, DVAR_TYPE_ENUM):
        return struct.pack("<i", int(value))
    raise ValueError(f"Unsupported dvar type {dtype}")


def unpack_dvar_value(dtype: int, raw: bytes):
    if dtype == DVAR_TYPE_BOOL:
        return bool(struct.unpack("<I", raw[:4])[0] & 0xFF)
    if dtype == DVAR_TYPE_FLOAT:
        return round(struct.unpack("<f", raw[:4])[0], 4)
    if dtype in (DVAR_TYPE_INT, DVAR_TYPE_ENUM):
        return struct.unpack("<i", raw[:4])[0]
    raise ValueError(f"Unsupported dvar type {dtype}")


class BO2Trainer:
    def __init__(self, host: str = DEFAULT_PS5_HOST, port: int = 744):
        self.client = PS5DebugClient(host, port)
        self.lock = threading.RLock()
        self.pid = None
        self.proc_name = None
        self.mode = "Not Running"
        self.base = None
        self.ro_start = None
        self.ro_size = None
        self.bss_start = None
        self.bss_end = None
        self.dvars = {}  # name -> {addr, str_addr, type, orig_cur, orig_lat, last_written}
        self.toggles = {k: False for k in TOGGLE_DEFS}
        self.toggles.update({k: False for k in MP_TOGGLE_DEFS})
        self.god_mode = False
        self._god_stop = threading.Event()
        self._god_thread = None
        self.player_ent_addr = None
        self.player_client_addr = None
        self.player_slot = None
        self.gentities_base = None
        self.saved_health = None
        self.god_pid = None
        self.rw_maps = []
        self.player_slot = None
        self.gentities_base = None
        self.saved_health = None
        self.god_pid = None
        self._god_gen = 0
        self.rw_maps = []
        self.last_error = None
        self._dvar_rel = {}  # process name -> {dvar name: offset from image base}
        self._player_scan_miss_at = 0.0
        self._player_scan_miss_pid = None
        # lobby/match-exit auto-reset tracking
        self._was_in_match = False
        self._out_of_match_misses = 0
        self._auto_pid = None
        self.auto_reset_count = 0
        self.last_auto_reset = None

    def _clear_state(self):
        self._stop_god_loop()
        self.pid = None
        self.proc_name = None
        self.mode = "Not Running"
        self.base = None
        self.ro_start = None
        self.ro_size = None
        self.bss_start = None
        self.bss_end = None
        self.dvars = {}
        self.toggles = {k: False for k in TOGGLE_DEFS}
        self.toggles.update({k: False for k in MP_TOGGLE_DEFS})
        self.player_ent_addr = None
        self.player_client_addr = None

    def attach(self):
        with self.lock:
            self.last_error = None
            try:
                procs = self.client.list_processes()
            except Exception as exc:
                self._clear_state()
                self.last_error = f"Cannot reach ps5debug-NG at {self.client.host}:{self.client.port}: {exc}"
                return False

            found = None
            for p in procs:
                lname = p["name"].lower()
                if lname in ("codzm.elf", "codmp.elf", "eboot.bin"):
                    try:
                        info = self.client.get_proc_info(p["pid"])
                    except Exception:
                        continue
                    if info.get("titleId") == TARGET_TITLE_ID:
                        found = (p["pid"], p["name"])
                        if lname in ("codzm.elf", "codmp.elf"):
                            break

            if not found:
                self._clear_state()
                self.mode = "Not Running"
                return False

            pid, name = found
            lname = name.lower()
            new_mode = "Zombies" if lname == "codzm.elf" else ("Multiplayer" if lname == "codmp.elf" else "Main Menu")

            maps = self.client.get_maps(pid)
            exec_maps = [m for m in maps if m["name"] == "executable"]
            live_base = exec_maps[0]["start"] if exec_maps else None
            same_process = (
                pid == self.pid
                and name == self.proc_name
                and live_base is not None
                and live_base == self.base
                and (self.dvars or new_mode == "Main Menu")
            )
            if same_process:
                self.mode = new_mode
                self.rw_maps = [(m["start"], m["end"]) for m in maps if m["prot"] & 2]
                if new_mode in ("Zombies", "Multiplayer") and not self.dvars and self.ro_start and self.bss_start:
                    self._scan_dvars()
                return True

            self._clear_state()
            self.pid = pid
            self.proc_name = name
            self.mode = new_mode
            self.rw_maps = [(m["start"], m["end"]) for m in maps if m["prot"] & 2]
            if not exec_maps:
                self.last_error = "No executable maps found for PPSA34502"
                return False

            self.base = exec_maps[0]["start"]
            # Locate .rodata (largest prot==1 map) and main .bss (largest prot==3 map)
            ro_candidates = [m for m in exec_maps if m["prot"] == 1]
            rw_candidates = [m for m in exec_maps if m["prot"] == 3]
            if ro_candidates:
                ro = max(ro_candidates, key=lambda m: m["size"])
                self.ro_start = ro["start"]
                self.ro_size = ro["size"]
            if rw_candidates:
                rw = max(rw_candidates, key=lambda m: m["size"])
                self.bss_start = rw["start"]
                self.bss_end = rw["end"]

            if new_mode in ("Zombies", "Multiplayer") and self.ro_start and self.bss_start:
                self._scan_dvars()
                self._scan_player()
            return True

    def _scan_dvars(self):
        rodata = self.client.read_mem(self.pid, self.ro_start, self.ro_size)
        str_addrs = {}
        specs = list(DVAR_SPECS)
        if (self.proc_name or "").lower() == "codmp.elf":
            specs.extend(MP_DVAR_SPECS)
        for name, dtype in specs:
            needle = b"\x00" + name.encode("ascii") + b"\x00"
            idx = rodata.find(needle)
            if idx != -1:
                str_addrs[name] = (self.ro_start + idx + 1, dtype)
            else:
                needle2 = name.encode("ascii") + b"\x00"
                idx2 = rodata.find(needle2)
                if idx2 != -1:
                    str_addrs[name] = (self.ro_start + idx2, dtype)

        if not str_addrs:
            return

        cached = self._dvar_rel.get(self.proc_name or "")
        if cached:
            hits = 0
            for name, rel in cached.items():
                if name not in str_addrs:
                    continue
                saddr, expected_type = str_addrs[name]
                addr = self.base + rel
                if not (self.bss_start <= addr < self.bss_end - DVAR_STRIDE):
                    continue
                try:
                    raw = self.client.read_mem(self.pid, addr, DVAR_STRIDE)
                except Exception:
                    continue
                name_ptr = struct.unpack_from("<Q", raw, DVAR_OFF_NAME)[0]
                dtype = struct.unpack_from("<I", raw, DVAR_OFF_TYPE)[0]
                if name_ptr != saddr or dtype != expected_type:
                    continue
                self.dvars[name] = {
                    "addr": addr,
                    "str_addr": saddr,
                    "type": dtype,
                    "orig_cur": raw[DVAR_OFF_CURRENT : DVAR_OFF_CURRENT + 4],
                    "orig_lat": raw[DVAR_OFF_LATCHED : DVAR_OFF_LATCHED + 4],
                    "expected_cur": raw[DVAR_OFF_CURRENT : DVAR_OFF_CURRENT + 4],
                }
                hits += 1
            missing_mp = (
                (self.proc_name or "").lower() == "codmp.elf"
                and any(name not in self.dvars for name, _dtype in MP_DVAR_SPECS)
            )
            if hits >= max(1, len(str_addrs) // 2) and not missing_mp:
                return

        # Fast path: scan known dvar pool window (base + 0x2800000 .. 0x2980000), fallback to full bss
        win_lo = max(self.bss_start, self.base + 0x2800000)
        win_hi = min(self.bss_end, self.base + 0x2980000)
        regions = []
        if win_lo < win_hi:
            regions.append((win_lo, win_hi))
        else:
            regions.append((self.bss_start, self.bss_end))

        remaining = dict(str_addrs)
        for reg_lo, reg_hi in regions:
            buf = self.client.read_mem(self.pid, reg_lo, reg_hi - reg_lo)
            for name, (saddr, expected_type) in list(remaining.items()):
                pat = struct.pack("<Q", saddr)
                pos = 0
                while True:
                    idx = buf.find(pat, pos)
                    if idx == -1:
                        break
                    if idx + DVAR_STRIDE <= len(buf):
                        dtype = struct.unpack_from("<I", buf, idx + DVAR_OFF_TYPE)[0]
                        if dtype == expected_type:
                            cur_bytes = buf[idx + DVAR_OFF_CURRENT : idx + DVAR_OFF_CURRENT + 4]
                            lat_bytes = buf[idx + DVAR_OFF_LATCHED : idx + DVAR_OFF_LATCHED + 4]
                            self.dvars[name] = {
                                "addr": reg_lo + idx,
                                "str_addr": saddr,
                                "type": dtype,
                                "orig_cur": cur_bytes,
                                "orig_lat": lat_bytes,
                                "expected_cur": cur_bytes,
                            }
                            remaining.pop(name, None)
                            break
                    pos = idx + 8

        if self.dvars and self.base is not None:
            self._dvar_rel[self.proc_name or ""] = {
                name: info["addr"] - self.base for name, info in self.dvars.items()
            }
        elif not self.dvars and (self.bss_start is not None):
            # Window missed. One bounded fallback over .bss, only when nothing was found.
            buf = self.client.read_mem(self.pid, self.bss_start, self.bss_end - self.bss_start)
            for name, (saddr, expected_type) in list(remaining.items()):
                pat = struct.pack("<Q", saddr)
                pos = 0
                while True:
                    idx = buf.find(pat, pos)
                    if idx == -1:
                        break
                    if idx + DVAR_STRIDE <= len(buf):
                        dtype = struct.unpack_from("<I", buf, idx + DVAR_OFF_TYPE)[0]
                        if dtype == expected_type:
                            cur_bytes = buf[idx + DVAR_OFF_CURRENT : idx + DVAR_OFF_CURRENT + 4]
                            lat_bytes = buf[idx + DVAR_OFF_LATCHED : idx + DVAR_OFF_LATCHED + 4]
                            self.dvars[name] = {
                                "addr": self.bss_start + idx,
                                "str_addr": saddr,
                                "type": dtype,
                                "orig_cur": cur_bytes,
                                "orig_lat": lat_bytes,
                                "expected_cur": cur_bytes,
                            }
                            remaining.pop(name, None)
                            break
                    pos = idx + 8
            if self.dvars and self.base is not None:
                self._dvar_rel[self.proc_name or ""] = {
                    name: info["addr"] - self.base for name, info in self.dvars.items()
                }

    def _verify_and_write_dvar(self, name: str, new_bytes: bytes, restore_latched: bytes = None):
        if name not in self.dvars:
            raise PS5DebugError(f"Dvar '{name}' not found in live process")
        entry = self.dvars[name]
        addr = entry["addr"]

        # STRICT PRE-WRITE VERIFICATION: re-read dvar header & current value
        hdr = self.client.read_mem(self.pid, addr, DVAR_OFF_LATCHED + 4)
        live_name_ptr = struct.unpack_from("<Q", hdr, DVAR_OFF_NAME)[0]
        live_type = struct.unpack_from("<I", hdr, DVAR_OFF_TYPE)[0]
        live_cur = hdr[DVAR_OFF_CURRENT : DVAR_OFF_CURRENT + 4]

        if live_name_ptr != entry["str_addr"] or live_type != entry["type"]:
            raise PS5DebugError(
                f"Safety refusal: '{name}' header mismatch at {addr:#x} "
                f"(ptr={live_name_ptr:#x} != {entry['str_addr']:#x}, type={live_type} != {entry['type']})"
            )

        # Verify current bytes match either original or our last written value
        if live_cur not in (entry["orig_cur"], entry["expected_cur"]):
            # Allow dvars like cg_fov that the game itself may adjust if within valid domain,
            # EXCEPT if bytes look corrupted (NaN for float). For strict safety, refuse unexpected bytes!
            raise PS5DebugError(
                f"Safety refusal: '{name}' current bytes {live_cur.hex()} did not match expected "
                f"{entry['expected_cur'].hex()} or original {entry['orig_cur'].hex()}"
            )

        lat_bytes = restore_latched if restore_latched is not None else new_bytes
        self.client.write_mem(self.pid, addr + DVAR_OFF_CURRENT, new_bytes)
        self.client.write_mem(self.pid, addr + DVAR_OFF_LATCHED, lat_bytes)
        entry["expected_cur"] = new_bytes

    def set_toggle(self, toggle_id: str, enabled: bool):
        with self.lock:
            if toggle_id == "god_mode":
                return self.set_god_mode(enabled)
            if toggle_id not in TOGGLE_DEFS and toggle_id not in MP_TOGGLE_DEFS:
                raise ValueError(f"Unknown toggle '{toggle_id}'")
            if not self.attach() or self.mode not in ("Zombies", "Multiplayer"):
                raise PS5DebugError("Enter Zombies or Multiplayer first")
            if toggle_id in MP_TOGGLE_DEFS and self.mode != "Multiplayer":
                raise PS5DebugError("This toggle is Multiplayer only")

            spec = MP_TOGGLE_DEFS[toggle_id] if toggle_id in MP_TOGGLE_DEFS else TOGGLE_DEFS[toggle_id]
            written = []
            try:
                for dvar_name, dtype, on_val in spec["dvars"]:
                    if enabled:
                        new_b = pack_dvar_value(dtype, on_val)
                        self._verify_and_write_dvar(dvar_name, new_b)
                    else:
                        entry = self.dvars[dvar_name]
                        self._verify_and_write_dvar(dvar_name, entry["orig_cur"], entry["orig_lat"])
                    written.append(dvar_name)
            except Exception:
                # Roll back any partial writes in a multi-dvar toggle
                for dvar_name in written:
                    try:
                        entry = self.dvars[dvar_name]
                        self._verify_and_write_dvar(dvar_name, entry["orig_cur"], entry["orig_lat"])
                    except Exception:
                        pass
                raise

            self.toggles[toggle_id] = bool(enabled)
            return True

    def set_fov(self, value: float):
        with self.lock:
            if not (60.0 <= value <= 125.0):
                raise ValueError("FOV must be between 60 and 125")
            if not self.attach() or self.mode not in ("Zombies", "Multiplayer"):
                raise PS5DebugError("Enter Zombies or Multiplayer first")
            self._verify_and_write_dvar("cg_fov", pack_dvar_value(DVAR_TYPE_FLOAT, value))
            return value

    def set_timescale(self, value: float):
        with self.lock:
            if not (0.25 <= value <= 3.0):
                raise ValueError("Timescale must be between 0.25 and 3.0")
            if not self.attach() or self.mode not in ("Zombies", "Multiplayer"):
                raise PS5DebugError("Enter Zombies or Multiplayer first")
            self._verify_and_write_dvar("timescale", pack_dvar_value(DVAR_TYPE_FLOAT, value))
            return value

    def _ptr_writable(self, ptr: int, size: int = 8) -> bool:
        if ptr % 8 or ptr == 0:
            return False
        if self.bss_start and self.bss_end and self.bss_start <= ptr < self.bss_end - size:
            return True
        for start, end in self.rw_maps:
            if start <= ptr < end - size:
                return True
        return False

    def _read_client_num(self, cptr: int):
        raw = self.client.read_mem(self.pid, cptr + GCLIENT_OFF_CLIENTNUM, 4)
        return struct.unpack("<i", raw)[0]

    def _slot_player(self, base: int, slot: int, raw: bytes):
        off = slot * GENTITY_SIZE
        if off + GENTITY_OFF_HEALTH + 4 > len(raw):
            return None
        num = struct.unpack_from("<I", raw, off + GENTITY_OFF_NUMBER)[0]
        if num != slot:
            return None
        cptr = struct.unpack_from("<Q", raw, off + GENTITY_OFF_CLIENT)[0]
        hp = struct.unpack_from("<i", raw, off + GENTITY_OFF_HEALTH)[0]
        if not (1 <= hp <= 100000):
            return None
        if not self._ptr_writable(cptr, GCLIENT_OFF_SCORE + 4):
            return None
        try:
            client_num = self._read_client_num(cptr)
        except Exception:
            return None
        if client_num != slot:
            return None
        return {"slot": slot, "ent": base + off, "client": cptr, "health": hp}

    def _array_looks_like_gentities(self, addr: int) -> bool:
        if not (self.bss_start <= addr < self.bss_end - GENTITY_SIZE * 4):
            return False
        raw = self.client.read_mem(self.pid, addr, GENTITY_SIZE * 4)
        num0 = struct.unpack_from("<I", raw, GENTITY_OFF_NUMBER)[0]
        if num0 != 0:
            return False
        clients = []
        for slot in range(4):
            off = slot * GENTITY_SIZE
            num = struct.unpack_from("<I", raw, off + GENTITY_OFF_NUMBER)[0]
            if num not in (0, slot):
                return False
            cptr = struct.unpack_from("<Q", raw, off + GENTITY_OFF_CLIENT)[0]
            clients.append(cptr)
        valid = [c for c in clients if self._ptr_writable(c, GCLIENT_OFF_CLIENTNUM + 4)]
        if not valid:
            return False
        for a, b in zip(clients, clients[1:]):
            if a and b and self._ptr_writable(a, 8) and self._ptr_writable(b, 8) and b - a == GCLIENT_SIZE:
                return True
        for slot, cptr in enumerate(clients):
            if not self._ptr_writable(cptr, GCLIENT_OFF_CLIENTNUM + 4):
                continue
            try:
                if self._read_client_num(cptr) == slot:
                    return True
            except Exception:
                continue
        return False

    def _choose_local_player(self, base: int):
        raw = self.client.read_mem(self.pid, base, GENTITY_SIZE * MAX_PLAYER_SLOTS)
        active = []
        for slot in range(MAX_PLAYER_SLOTS):
            found = self._slot_player(base, slot, raw)
            if found:
                active.append(found)
        if not active:
            return None
        # Prefer the previously locked local player if it is still the same entity.
        if self.player_ent_addr:
            for item in active:
                if item["ent"] == self.player_ent_addr and item["client"] == self.player_client_addr:
                    return item
        # Host / solo is slot 0. If slot 0 is not spawned, use the first active player slot.
        for item in active:
            if item["slot"] == 0:
                return item
        return active[0]

    def _scan_player(self):
        """Find the local player in solo, co-op, Local, and LAN Party.

        Solo leaves unused player slots numbered 0, so slot numbers 1 and 2 are not required.
        LAN Party / co-op can have several active player slots; slot 0 is used when it is spawned.
        """
        if not self.pid or not self.bss_start or self.base is None:
            self.player_ent_addr = None
            self.player_client_addr = None
            return False

        bases = []
        if self.gentities_base:
            bases.append(self.gentities_base)
        known_offsets = KNOWN_GENTITIES
        if (self.proc_name or "").lower() == "codmp.elf":
            known_offsets = KNOWN_GENTITIES_MP + KNOWN_GENTITIES
        for known in known_offsets:
            addr = self.base + known
            if addr not in bases:
                bases.append(addr)

        for addr in bases:
            try:
                if self._array_looks_like_gentities(addr):
                    chosen = self._choose_local_player(addr)
                    self.gentities_base = addr
                    if chosen:
                        self.player_ent_addr = chosen["ent"]
                        self.player_client_addr = chosen["client"]
                        self.player_slot = chosen["slot"]
                        self._player_scan_miss_at = 0.0
                        return True
                    # The array is still g_entities, but nobody is spawned.
                    self.player_ent_addr = None
                    self.player_client_addr = None
                    self.player_slot = None
                    return False
            except Exception:
                continue

        # Leaving a match zeroes g_entities. Do not walk the window with a network read
        # per candidate: that is thousands of round trips and blocks every /api/status poll.
        now = time.monotonic()
        if (
            self._player_scan_miss_pid == self.pid
            and now - self._player_scan_miss_at < 1.5
        ):
            self.player_ent_addr = None
            self.player_client_addr = None
            return False

        scan_lo = max(self.bss_start, self.base + 0x16E0000)
        scan_hi = min(self.bss_end, self.base + 0x17A0000)
        if scan_lo >= scan_hi:
            self.player_ent_addr = None
            self.player_client_addr = None
            return False
        buf = self.client.read_mem(self.pid, scan_lo, scan_hi - scan_lo)
        limit = len(buf) - GENTITY_SIZE * 4
        remote_checks = 0
        for i in range(0, max(0, limit), 8):
            if struct.unpack_from("<I", buf, i + GENTITY_OFF_NUMBER)[0] != 0:
                continue
            c0 = struct.unpack_from("<Q", buf, i + GENTITY_OFF_CLIENT)[0]
            if not self._ptr_writable(c0, GCLIENT_OFF_CLIENTNUM + 4):
                continue
            clients = [c0]
            shaped = True
            for slot in range(1, 4):
                off = i + slot * GENTITY_SIZE
                num = struct.unpack_from("<I", buf, off + GENTITY_OFF_NUMBER)[0]
                if num not in (0, slot):
                    shaped = False
                    break
                clients.append(struct.unpack_from("<Q", buf, off + GENTITY_OFF_CLIENT)[0])
            if not shaped:
                continue
            spaced = False
            for a, b in zip(clients, clients[1:]):
                if a and b and b - a == GCLIENT_SIZE:
                    spaced = True
                    break
            if not spaced:
                if remote_checks >= 8:
                    continue
                remote_checks += 1
                try:
                    if self._read_client_num(c0) != 0:
                        continue
                except PS5DebugError:
                    raise
                except Exception:
                    continue
            addr = scan_lo + i
            try:
                chosen = self._choose_local_player(addr)
            except PS5DebugError:
                raise
            except Exception:
                continue
            if chosen:
                self.gentities_base = addr
                self.player_ent_addr = chosen["ent"]
                self.player_client_addr = chosen["client"]
                self.player_slot = chosen["slot"]
                self._player_scan_miss_at = 0.0
                return True
        self.player_ent_addr = None
        self.player_client_addr = None
        self.player_slot = None
        self._player_scan_miss_at = time.monotonic()
        self._player_scan_miss_pid = self.pid
        return False

    def _verify_player_live(self):
        if not self.pid:
            return False
        if not self.player_ent_addr or not self.player_client_addr:
            return self._scan_player()
        try:
            raw = self.client.read_mem(self.pid, self.player_ent_addr, GENTITY_OFF_HEALTH + 4)
        except Exception:
            self.player_ent_addr = None
            self.player_client_addr = None
            return self._scan_player()
        slot = self.player_slot if self.player_slot is not None else 0
        num = struct.unpack_from("<I", raw, GENTITY_OFF_NUMBER)[0]
        cptr = struct.unpack_from("<Q", raw, GENTITY_OFF_CLIENT)[0]
        hp = struct.unpack_from("<i", raw, GENTITY_OFF_HEALTH)[0]
        if num != slot or cptr != self.player_client_addr or not (1 <= hp <= 100000):
            self.player_ent_addr = None
            self.player_client_addr = None
            return self._scan_player()
        try:
            if self._read_client_num(cptr) != slot:
                self.player_ent_addr = None
                self.player_client_addr = None
                return self._scan_player()
        except Exception:
            self.player_ent_addr = None
            self.player_client_addr = None
            return False
        return True

    def set_points(self, points: int):
        with self.lock:
            if not (0 <= points <= 9999999):
                raise ValueError("Points must be between 0 and 9,999,999")
            if not self.attach() or self.mode != "Zombies":
                raise PS5DebugError("Start a Zombies match first")
            if not self._verify_player_live():
                raise PS5DebugError("Not currently spawned in a Zombies match (player entity not active)")
            score_addr = self.player_client_addr + GCLIENT_OFF_SCORE
            self.client.write_mem(self.pid, score_addr, struct.pack("<i", int(points)))
            return points

    def _stop_god_loop(self):
        self.god_mode = False
        self._god_gen += 1
        self._god_stop.set()
        self._god_thread = None
        self.god_pid = None

    def _god_loop(self, gen: int, pid: int):
        while not self._god_stop.is_set() and gen == self._god_gen:
            try:
                with self.lock:
                    if gen != self._god_gen or not self.god_mode:
                        return
                    if self.pid != pid or self.god_pid != pid:
                        self._stop_god_loop()
                        return
                    if not self._god_target_safe(pid):
                        self._stop_god_loop()
                        return
                    self.client.write_mem(pid, self.player_ent_addr + GENTITY_OFF_HEALTH, struct.pack("<i", GOD_HEALTH))
            except Exception:
                with self.lock:
                    if gen == self._god_gen:
                        self._stop_god_loop()
                return
            self._god_stop.wait(0.25)

    def _god_target_safe(self, pid: int) -> bool:
        if self.pid != pid or not self.player_ent_addr or not self.player_client_addr:
            return False
        raw = self.client.read_mem(pid, self.player_ent_addr, GENTITY_OFF_HEALTH + 4)
        slot = self.player_slot if self.player_slot is not None else 0
        num = struct.unpack_from("<I", raw, GENTITY_OFF_NUMBER)[0]
        cptr = struct.unpack_from("<Q", raw, GENTITY_OFF_CLIENT)[0]
        hp = struct.unpack_from("<i", raw, GENTITY_OFF_HEALTH)[0]
        if num != slot or cptr != self.player_client_addr:
            return False
        if not (1 <= hp <= 100000):
            return False
        if self._read_client_num(cptr) != slot:
            return False
        return True

    def set_god_mode(self, enabled: bool):
        with self.lock:
            if not enabled:
                pid = self.pid
                safe = bool(pid and self.god_pid == pid and self._god_target_safe(pid))
                restore = self.saved_health if self.saved_health and 1 <= self.saved_health <= 100000 else 100
                self._stop_god_loop()
                if safe:
                    self.client.write_mem(pid, self.player_ent_addr + GENTITY_OFF_HEALTH, struct.pack("<i", restore))
                self.saved_health = None
                return False

            if not self.attach() or self.mode not in ("Zombies", "Multiplayer"):
                raise PS5DebugError("Start a Zombies or Multiplayer match first")
            if not self._verify_player_live():
                raise PS5DebugError("Not currently spawned in a match (player entity not active)")
            pid = self.pid
            if not self._god_target_safe(pid):
                raise PS5DebugError("Not currently spawned in a match (player entity not active)")

            hp = struct.unpack("<i", self.client.read_mem(pid, self.player_ent_addr + GENTITY_OFF_HEALTH, 4))[0]
            if not (1 <= hp <= 100000):
                raise PS5DebugError("Player health is not in a safe range")
            if hp != GOD_HEALTH:
                self.saved_health = hp
            self._stop_god_loop()
            self.client.write_mem(pid, self.player_ent_addr + GENTITY_OFF_HEALTH, struct.pack("<i", GOD_HEALTH))
            self.god_mode = True
            self.god_pid = pid
            self._god_stop.clear()
            gen = self._god_gen
            self._god_thread = threading.Thread(target=self._god_loop, args=(gen, pid), daemon=True)
            self._god_thread.start()
            return True

    def reset_all(self):
        with self.lock:
            self.set_god_mode(False)
            for tid in list(self.toggles.keys()):
                if self.toggles[tid]:
                    try:
                        self.set_toggle(tid, False)
                    except Exception:
                        self.toggles[tid] = False
            for dname in ("cg_fov", "timescale"):
                if dname in self.dvars:
                    try:
                        entry = self.dvars[dname]
                        self._verify_and_write_dvar(dname, entry["orig_cur"], entry["orig_lat"])
                    except Exception:
                        pass
            return True

    def _any_active(self):
        if self.god_mode or any(self.toggles.values()):
            return True
        for dname in ("cg_fov", "timescale"):
            entry = self.dvars.get(dname)
            if entry and entry.get("expected_cur") != entry.get("orig_cur"):
                return True
        return False

    def _reset_auto_tracking(self):
        self._was_in_match = False
        self._out_of_match_misses = 0

    def _check_auto_reset(self, connected, prev_pid, in_match):
        """Debounced lobby/match-exit reset. In-match = live local player entity check."""
        if not connected or self.pid is None:
            # attach()/_clear_state already dropped toggle state when the game went away
            self._stop_god_loop()
            for k in self.toggles:
                self.toggles[k] = False
            self._reset_auto_tracking()
            self._auto_pid = None
            return
        if prev_pid is not None and self.pid != prev_pid:
            # attach() already cleared toggle state for the new process
            self._reset_auto_tracking()
        self._auto_pid = self.pid
        if in_match:
            self._was_in_match = True
            self._out_of_match_misses = 0
            return
        if not self._was_in_match:
            return
        self._out_of_match_misses += 1
        if self._out_of_match_misses >= 2:
            self._reset_auto_tracking()
            if self._any_active():
                try:
                    self.reset_all()
                except Exception:
                    self._stop_god_loop()
                    for k in self.toggles:
                        self.toggles[k] = False
                self.auto_reset_count += 1
                self.last_auto_reset = "Left match — toggles reset"

    def get_status(self):
        with self.lock:
            prev_pid = self.pid
            connected = self.attach()
            in_match = False
            health = None
            points = None
            fov = None
            timescale = None

            if connected and self.mode in ("Zombies", "Multiplayer"):
                try:
                    if "cg_fov" in self.dvars:
                        raw = self.client.read_mem(self.pid, self.dvars["cg_fov"]["addr"] + DVAR_OFF_CURRENT, 4)
                        fov = unpack_dvar_value(DVAR_TYPE_FLOAT, raw)
                    if "timescale" in self.dvars:
                        raw = self.client.read_mem(self.pid, self.dvars["timescale"]["addr"] + DVAR_OFF_CURRENT, 4)
                        timescale = unpack_dvar_value(DVAR_TYPE_FLOAT, raw)
                    in_match = self._verify_player_live()
                    if in_match:
                        hraw = self.client.read_mem(self.pid, self.player_ent_addr + GENTITY_OFF_HEALTH, 4)
                        health = struct.unpack("<i", hraw)[0]
                        if self.mode == "Zombies":
                            praw = self.client.read_mem(self.pid, self.player_client_addr + GCLIENT_OFF_SCORE, 4)
                            points = struct.unpack("<i", praw)[0]
                except PS5DebugError as exc:
                    self.client.close()
                    connected = False
                    in_match = False
                    self.last_error = f"ps5debug-NG read failed: {exc}"
                except Exception:
                    in_match = False

            self._check_auto_reset(connected, prev_pid, in_match)

            toggles_out = dict(self.toggles)
            toggles_out["god_mode"] = self.god_mode

            return {
                "connected": connected,
                "ps5": f"{self.client.host}:{self.client.port}",
                "pid": self.pid,
                "process": self.proc_name,
                "mode": self.mode,
                "dvarsFound": len(self.dvars),
                "inMatch": in_match,
                "health": health,
                "points": points,
                "fov": fov,
                "timescale": timescale,
                "toggles": toggles_out,
                "error": self.last_error,
                "autoResetCount": self.auto_reset_count,
                "lastAutoReset": self.last_auto_reset,
            }


def make_handler(trainer: BO2Trainer, static_dir: str):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send_json(self, code: int, obj: dict):
            body = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def do_GET(self):
            path = urllib.parse.urlparse(self.path).path
            if path in ("/", "/index.html"):
                fp = os.path.join(static_dir, "index.html")
                with open(fp, "rb") as f:
                    body = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if path == "/api/status":
                self._send_json(200, trainer.get_status())
                return
            self._send_json(404, {"error": "Not found"})

        def do_POST(self):
            path = urllib.parse.urlparse(self.path).path
            try:
                data = self._read_json()
                if path == "/api/toggle":
                    tid = str(data.get("id", ""))
                    enabled = bool(data.get("enabled", False))
                    trainer.set_toggle(tid, enabled)
                    self._send_json(200, {"ok": True, "status": trainer.get_status()})
                elif path == "/api/fov":
                    val = float(data.get("value", 65.0))
                    trainer.set_fov(val)
                    self._send_json(200, {"ok": True, "status": trainer.get_status()})
                elif path == "/api/timescale":
                    val = float(data.get("value", 1.0))
                    trainer.set_timescale(val)
                    self._send_json(200, {"ok": True, "status": trainer.get_status()})
                elif path == "/api/points":
                    val = int(data.get("value", 50000))
                    trainer.set_points(val)
                    self._send_json(200, {"ok": True, "status": trainer.get_status()})
                elif path == "/api/reset":
                    trainer.reset_all()
                    self._send_json(200, {"ok": True, "status": trainer.get_status()})
                elif path == "/api/rescan":
                    with trainer.lock:
                        trainer._clear_state()
                    self._send_json(200, {"ok": True, "status": trainer.get_status()})
                else:
                    self._send_json(404, {"error": "Not found"})
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})

    return Handler


def get_lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect((DEFAULT_PS5_HOST, 744))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def main():
    ap = argparse.ArgumentParser(description="BO2 (PPSA34502) Web URL Trainer for PS5 Pro")
    ap.add_argument("--ps5-host", default=DEFAULT_PS5_HOST)
    ap.add_argument("--ps5-port", type=int, default=744)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8760)
    args = ap.parse_args()

    static_dir = os.path.dirname(os.path.abspath(__file__))
    trainer = BO2Trainer(args.ps5_host, args.ps5_port)
    server = http.server.ThreadingHTTPServer((args.host, args.port), make_handler(trainer, static_dir))
    lan_ip = get_lan_ip()
    print(f"========================================================")
    print(f"  Black Ops II (PPSA34502) Web Trainer - PS5 Pro")
    print(f"========================================================")
    print(f"  PC URL:    http://127.0.0.1:{args.port}")
    print(f"  Phone URL: http://{lan_ip}:{args.port}")
    print(f"  Target:    {args.ps5_host}:{args.ps5_port} (ps5debug-NG)")
    print(f"  Press Ctrl+C to stop.")
    print(f"========================================================")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        trainer._stop_god_loop()
        server.server_close()


if __name__ == "__main__":
    main()
