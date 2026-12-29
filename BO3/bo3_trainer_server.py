#!/usr/bin/env python3
"""
Black Ops III (CUSA02624, version 01.33) Web URL Trainer for PS5 Pro.
ps5debug-NG on port 744. Pure Python 3 stdlib. HTTP on port 8761.

Patches come from the two published CUSA02624 01.33 GoldHEN/etaHEN JSON tables:
  - d01v_9.00  (etaHEN json/CUSA02624_01.33_2.json)
  - DeathRGH   (etaHEN json/CUSA02624_01.33.json)

Those tables do not use the same offset convention. The Infinite Ammo site is
0x1193E2A in the d01v table and 0x1593E2A in the DeathRGH table, exactly
0x400000 apart, with the same original bytes (44 89 28). GoldHEN/etaHEN JSON
offsets are normally added to the executable base, but a PS4 eboot is linked
at 0x400000, so some authors stored the absolute virtual address instead.

This trainer does not guess. For each table it tries:
  relative:            address = base + offset
  absolute:            address = offset
  absolute relocated:  address = base + (offset - 0x400000)
and keeps a convention only when every non-zero original-byte site in that
table matches the expected off bytes or the already-patched on bytes.
If none match, or more than one convention matches at different addresses,
it refuses to write.

Every enable verifies the original (off) bytes immediately before writing.
Every disable verifies the patched (on) bytes immediately before restoring.
A zero read where the original bytes are not zero is treated as unreadable
(execute-only) and is refused.
"""

from __future__ import annotations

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
# PROC_MAPS entries are 58 bytes; _recv_exact refuses reads above 64 MB.
MAX_MAP_COUNT = (64 * 1024 * 1024) // 58

TARGET_TITLE_ID = "CUSA02624"
TARGET_VERSION = "01.33"
PS4_PREFERRED_BASE = 0x400000
DEFAULT_HTTP_PORT = 8761

# source, id, label, group, patches[{offset, on, off}]
# Offsets are the hex values exactly as published in the JSON.
CHEATS = [
    {
        "id": "infinite_health",
        "label": "Infinite Health",
        "group": "Player",
        "source": "d01v",
        "credit": "d01v_9.00",
        "patches": [
            {"offset": 0x9A2F1F, "on": "9090909090909090", "off": "43898435C8020000"},
        ],
    },
    {
        "id": "all_client_godmode",
        "label": "All Client Godmode",
        "group": "Player",
        "source": "deathrgh",
        "credit": "DeathRGH",
        "patches": [
            {"offset": 0xDA1E30, "on": "C3", "off": "55"},
        ],
    },
    {
        "id": "infinite_ammo",
        "label": "Infinite Ammo (no reload)",
        "group": "Ammo",
        "source": "d01v",
        "credit": "d01v_9.00",
        "patches": [
            {"offset": 0x1193E2A, "on": "909090", "off": "448928"},
        ],
    },
    {
        "id": "infinite_stack_ammo",
        "label": "Infinite Stack Ammo",
        "group": "Ammo",
        "source": "d01v",
        "credit": "d01v_9.00",
        "patches": [
            {"offset": 0x1193AAC, "on": "9090", "off": "8908"},
        ],
    },
    {
        "id": "all_client_infinite_ammo",
        "label": "All Client Infinite Ammo",
        "group": "Ammo",
        "source": "deathrgh",
        "credit": "DeathRGH",
        "patches": [
            {"offset": 0x1593E2A, "on": "909090", "off": "448928"},
            {"offset": 0xDADC88, "on": "9090", "off": "8918"},
        ],
    },
    {
        "id": "grenade_99",
        "label": "Grenade x99 + Ammo",
        "group": "Ammo",
        "source": "d01v",
        "credit": "d01v_9.00",
        "patches": [
            {"offset": 0x151F800, "on": "41C6848E8406000063418B848E84060000E96737C7FF", "off": "00000000000000000000000000000000000000000000"},
            {"offset": 0x1192F75, "on": "E986C83800909090", "off": "418B848E84060000"},
        ],
    },
    {
        "id": "max_score",
        "label": "Max Score",
        "group": "Score",
        "source": "d01v",
        "credit": "d01v_9.00",
        "patches": [
            {"offset": 0x151F820, "on": "B89F8601008983A46E0100E9F8F645FF", "off": "00000000000000000000000000000000"},
            {"offset": 0x97EF22, "on": "E9F908BA0090", "off": "8983A46E0100"},
        ],
    },
    {
        "id": "super_jump",
        "label": "Super Jump",
        "group": "Movement",
        "source": "deathrgh",
        "credit": "DeathRGH",
        "patches": [
            {"offset": 0x16B5FBC, "on": "00C07944", "off": "00001C42"},
        ],
    },
    {
        "id": "fps_counter",
        "label": "FPS Counter",
        "group": "Display",
        "source": "deathrgh",
        "credit": "DeathRGH",
        "patches": [
            {"offset": 0x9EEFCB, "on": "909090909090", "off": "0F843A180000"},
        ],
    },
    {
        "id": "lagometer",
        "label": "Lagometer",
        "group": "Display",
        "source": "deathrgh",
        "credit": "DeathRGH",
        "patches": [
            {"offset": 0x9F4B6F, "on": "9090", "off": "7415"},
            {"offset": 0x9F4B84, "on": "EB0D", "off": "740D"},
        ],
    },
]

CHEAT_BY_ID = {c["id"]: c for c in CHEATS}

# Live Zombies scoreboard (eboot-relative). Entries are 0xB0 bytes and are
# sorted by score, so the local player is NOT always slot 0. Set these to the
# in-game name as it appears on the scoreboard (two spellings are accepted).
SCOREBOARD_NAME_OFF = 0x2FE8208
SCOREBOARD_STRIDE = 0xB0
SCOREBOARD_SLOTS = 8
SCOREBOARD_SCORE_DELTA = 0x34  # score int32 is name + 0x34
LOCAL_PLAYER_NAMES = (b"Player1", b"PlayerOne")
POINTS_MIN = 0
POINTS_MAX = 9999999
POINTS_APPLY_WAIT = 0.35
POINTS_PENDING_TIMEOUT = 20.0


def _hx(text: str) -> bytes:
    return bytes.fromhex(text)


def _is_zero(data: bytes) -> bool:
    return len(data) > 0 and all(b == 0 for b in data)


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
            # PS4 back-compat titles such as BO3 report far more than 8192 maps
            # (about 44,000 entries, ~2.5 MB). Cap by the 64 MB receive limit instead.
            if count > MAX_MAP_COUNT:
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
        try:
            return self._read_mem_once(pid, addr, length)
        except PS5DebugError:
            # One clean reconnect for a transient timeout / closed socket.
            self.close()
            return self._read_mem_once(pid, addr, length)

    def _read_mem_once(self, pid: int, addr: int, length: int) -> bytes:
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
                self.close()
                raise PS5DebugError(f"ps5debug-NG write failed with status {status:#x}")


def _module_maps(maps):
    named = []
    for m in maps:
        name = (m.get("name") or "").lower()
        if name == "executable" or name.endswith("eboot.bin") or "eboot.bin" in name:
            named.append(m)
    if named:
        return named
    return []


class BO3Trainer:
    def __init__(self, host: str = DEFAULT_PS5_HOST, port: int = 744, timeout: float = 5.0):
        self.client = PS5DebugClient(host, port, timeout=timeout)
        self.lock = threading.RLock()
        self.pid = None
        self.proc_name = None
        self.base = None
        self.module_maps = []
        self.connected = False
        self.last_error = None
        self.source_state = {}
        self.resolved = {}  # cheat id -> list of {addr, on, off, cave}
        self.enabled = {c["id"]: False for c in CHEATS}
        self._pending_points = None
        # lobby/match-exit auto-reset tracking
        self._was_in_match = False
        self._out_of_match_misses = 0
        self._auto_pid = None
        self.auto_reset_count = 0
        self.last_auto_reset = None

    def _clear_state(self):
        self.pid = None
        self.proc_name = None
        self.base = None
        self.module_maps = []
        self.connected = False
        self.source_state = {}
        self.resolved = {}
        self.enabled = {c["id"]: False for c in CHEATS}
        self._pending_points = None

    def _inside_module(self, addr: int, length: int) -> bool:
        end = addr + length
        for m in self.module_maps:
            if m["start"] <= addr and end <= m["end"]:
                return True
        return False

    def _candidates(self, offset: int):
        base = self.base
        out = []
        out.append(("relative", base + offset))
        out.append(("absolute", offset))
        if offset >= PS4_PREFERRED_BASE:
            out.append(("absolute_relocated", base + (offset - PS4_PREFERRED_BASE)))
        # Drop duplicates that land on the same address, keep first name.
        seen = {}
        uniq = []
        for name, addr in out:
            if addr in seen:
                continue
            seen[addr] = name
            uniq.append((name, addr))
        return uniq

    def _read(self, addr: int, length: int) -> bytes:
        return self.client.read_mem(self.pid, addr, length)

    def _site_matches(self, addr: int, on: bytes, off: bytes):
        if not self._inside_module(addr, len(off)):
            return False, "outside"
        try:
            live = self._read(addr, len(off))
        except PS5DebugError:
            return False, "read-failed"
        if live == off or live == on:
            return True, "match"
        if _is_zero(live) and not _is_zero(off):
            return False, "zero"
        return False, "mismatch"

    def _resolve_sources(self):
        previous_sources = dict(self.source_state)
        previous_resolved = dict(self.resolved)
        self.source_state = {}
        self.resolved = {}
        by_source = {}
        for cheat in CHEATS:
            by_source.setdefault(cheat["source"], []).append(cheat)

        for source, cheats in by_source.items():
            anchors = []
            for cheat in cheats:
                for p in cheat["patches"]:
                    off = _hx(p["off"])
                    if _is_zero(off):
                        continue
                    anchors.append((cheat["id"], p, off, _hx(p["on"])))

            convention_hits = {}
            convention_addrs = {}
            zero_seen = False
            for anchor_id, p, off, on in anchors:
                for name, addr in self._candidates(p["offset"]):
                    ok, why = self._site_matches(addr, on, off)
                    if why == "zero":
                        zero_seen = True
                    if ok:
                        convention_hits.setdefault(name, 0)
                        convention_hits[name] += 1
                        convention_addrs.setdefault(name, []).append(addr)

            viable = []
            for name, hits in convention_hits.items():
                if hits == len(anchors) and len(anchors) > 0:
                    viable.append(name)

            # If two convention names resolved every anchor to the same addresses, they are the same mapping.
            distinct = []
            signatures = {}
            for name in viable:
                sig = tuple(convention_addrs.get(name, []))
                if sig in signatures:
                    continue
                signatures[sig] = name
                distinct.append(name)

            if len(distinct) == 1:
                chosen = distinct[0]
                self.source_state[source] = {
                    "ok": True,
                    "convention": chosen,
                    "error": None,
                }
                for cheat in cheats:
                    sites = []
                    bad = None
                    for p in cheat["patches"]:
                        addr = self._address_for(chosen, p["offset"])
                        on = _hx(p["on"])
                        off = _hx(p["off"])
                        if addr is None or not self._inside_module(addr, len(off)):
                            bad = f"{cheat['label']}: resolved address is outside eboot.bin"
                            break
                        sites.append({
                            "addr": addr,
                            "on": on,
                            "off": off,
                            "cave": _is_zero(off),
                            "offset": p["offset"],
                        })
                    if bad:
                        self.resolved[cheat["id"]] = {"ok": False, "error": bad, "sites": []}
                    else:
                        self.resolved[cheat["id"]] = {"ok": True, "error": None, "sites": sites}
            elif len(distinct) > 1:
                msg = (
                    f"{source} offsets match more than one address convention "
                    f"({', '.join(distinct)}); refusing to write"
                )
                self.source_state[source] = {"ok": False, "convention": None, "error": msg}
                for cheat in cheats:
                    self.resolved[cheat["id"]] = {"ok": False, "error": msg, "sites": []}
            else:
                if zero_seen:
                    msg = (
                        f"{source} original bytes could not be read (memory returned zeros, "
                        "possible execute-only protection) or do not match CUSA02624 01.33; refusing to write"
                    )
                else:
                    msg = (
                        f"{source} original bytes do not match CUSA02624 01.33 at the relative "
                        "or absolute offsets; refusing to write"
                    )
                self.source_state[source] = {"ok": False, "convention": None, "error": msg}
                for cheat in cheats:
                    self.resolved[cheat["id"]] = {"ok": False, "error": msg, "sites": []}

        # If a site was changed after we already identified the table, keep the
        # known addresses so the per-write byte check can refuse precisely.
        for source, cheats in by_source.items():
            if self.source_state.get(source, {}).get("ok"):
                continue
            prev = previous_sources.get(source) or {}
            if not prev.get("ok"):
                continue
            self.source_state[source] = prev
            for cheat in cheats:
                if cheat["id"] in previous_resolved:
                    self.resolved[cheat["id"]] = previous_resolved[cheat["id"]]

    def _address_for(self, convention: str, offset: int):
        if convention == "relative":
            return self.base + offset
        if convention == "absolute":
            return offset
        if convention == "absolute_relocated":
            if offset < PS4_PREFERRED_BASE:
                return None
            return self.base + (offset - PS4_PREFERRED_BASE)
        return None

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
                if p["name"].lower() != "eboot.bin":
                    continue
                try:
                    info = self.client.get_proc_info(p["pid"])
                except Exception:
                    continue
                if info.get("titleId") == TARGET_TITLE_ID:
                    found = (p["pid"], p["name"])
                    break

            if not found:
                self._clear_state()
                self.last_error = "Black Ops III (CUSA02624) is not running"
                return False

            pid, name = found
            try:
                maps = self.client.get_maps(pid)
            except Exception as exc:
                self._clear_state()
                self.last_error = f"Could not read memory maps: {exc}"
                return False

            module = _module_maps(maps)
            if not module:
                self._clear_state()
                self.last_error = "No eboot.bin executable maps found for CUSA02624"
                return False
            live_base = min(m["start"] for m in module)

            same = (
                self.connected
                and pid == self.pid
                and name == self.proc_name
                and live_base == self.base
                and self.resolved
            )
            if same:
                # Re-check conventions cheaply so a late-loaded image can recover,
                # but keep it to the small patch reads. Do not overwrite the
                # user's toggle intent from live bytes: two cheats can share a site.
                try:
                    self.module_maps = module
                    self._resolve_sources()
                except Exception as exc:
                    self.last_error = str(exc)
                    return False
                return True

            self.pid = pid
            self.proc_name = name
            self.base = live_base
            self.module_maps = module
            self.connected = True
            self.enabled = {c["id"]: False for c in CHEATS}
            self.source_state = {}
            self.resolved = {}
            try:
                self._resolve_sources()
                self._refresh_enabled()
            except Exception as exc:
                self.last_error = f"Could not verify Black Ops III patches: {exc}"
                return False
            return True

    def _refresh_enabled(self):
        for cheat in CHEATS:
            info = self.resolved.get(cheat["id"])
            if not info or not info.get("ok"):
                self.enabled[cheat["id"]] = False
                continue
            all_on = True
            for site in info["sites"]:
                try:
                    live = self._read(site["addr"], len(site["on"]))
                except PS5DebugError:
                    all_on = False
                    break
                if live != site["on"]:
                    all_on = False
                    break
            self.enabled[cheat["id"]] = all_on

    def _owners_holding(self, addr: int, on: bytes, except_id: str):
        holders = []
        for cheat in CHEATS:
            if cheat["id"] == except_id:
                continue
            if not self.enabled.get(cheat["id"]):
                continue
            info = self.resolved.get(cheat["id"]) or {}
            for site in info.get("sites") or []:
                if site["addr"] == addr and site["on"] == on:
                    holders.append(cheat["id"])
        return holders

    def _verify_before_on(self, cheat, site):
        live = self._read(site["addr"], len(site["off"]))
        if live == site["on"]:
            return "already"
        if live == site["off"]:
            return "ok"
        if _is_zero(live) and not _is_zero(site["off"]):
            raise PS5DebugError(
                f"{cheat['label']}: live bytes at 0x{site['addr']:X} are zero, "
                "so the original code could not be read (execute-only or wrong address). Refusing to write."
            )
        raise PS5DebugError(
            f"{cheat['label']}: live bytes at 0x{site['addr']:X} are {live.hex().upper()}, "
            f"expected original {site['off'].hex().upper()}. Refusing to write."
        )

    def _verify_before_off(self, cheat, site):
        live = self._read(site["addr"], len(site["on"]))
        if live == site["off"]:
            return "already"
        if live == site["on"]:
            return "ok"
        raise PS5DebugError(
            f"{cheat['label']}: live bytes at 0x{site['addr']:X} are {live.hex().upper()}, "
            f"expected patched {site['on'].hex().upper()}. Refusing to restore."
        )

    def _write_checked(self, addr: int, data: bytes):
        self.client.write_mem(self.pid, addr, data)
        back = self._read(addr, len(data))
        if back != data:
            raise PS5DebugError(
                f"Write at 0x{addr:X} did not stick (read back {back.hex().upper()})"
            )

    def _enable(self, cheat):
        info = self.resolved.get(cheat["id"])
        if not info or not info.get("ok"):
            raise PS5DebugError((info or {}).get("error") or f"{cheat['label']} is not available")
        sites = list(info["sites"])
        # Code caves first, then the hooks that jump into them.
        order = sorted(range(len(sites)), key=lambda i: (0 if sites[i]["cave"] else 1, i))
        planned = []
        for i in order:
            site = sites[i]
            state = self._verify_before_on(cheat, site)
            planned.append((site, state))
        written = []
        try:
            for site, state in planned:
                if state == "already":
                    continue
                # Re-read immediately before the write.
                state2 = self._verify_before_on(cheat, site)
                if state2 == "already":
                    continue
                self._write_checked(site["addr"], site["on"])
                written.append(site)
        except Exception:
            for site in reversed(written):
                try:
                    live = self._read(site["addr"], len(site["on"]))
                    if live == site["on"]:
                        self.client.write_mem(self.pid, site["addr"], site["off"])
                except Exception:
                    pass
            raise
        self.enabled[cheat["id"]] = True

    def _disable(self, cheat):
        info = self.resolved.get(cheat["id"])
        if not info or not info.get("ok"):
            raise PS5DebugError((info or {}).get("error") or f"{cheat['label']} is not available")
        if cheat["id"] == "max_score":
            self._restore_pending_points()
        sites = list(info["sites"])
        # Restore hooks before clearing caves.
        order = sorted(range(len(sites)), key=lambda i: (1 if sites[i]["cave"] else 0, i))
        for i in order:
            site = sites[i]
            holders = self._owners_holding(site["addr"], site["on"], cheat["id"])
            if holders:
                continue
            state = self._verify_before_off(cheat, site)
            if state == "already":
                continue
            state2 = self._verify_before_off(cheat, site)
            if state2 == "already":
                continue
            self._write_checked(site["addr"], site["off"])
        self.enabled[cheat["id"]] = False


    def _scoreboard_entries(self):
        entries = []
        if self.base is None:
            return entries
        block_addr = self.base + SCOREBOARD_NAME_OFF
        block_len = SCOREBOARD_SLOTS * SCOREBOARD_STRIDE
        try:
            block = self._read(block_addr, block_len)
        except PS5DebugError:
            return entries
        if len(block) < block_len:
            return entries
        for i in range(SCOREBOARD_SLOTS):
            off = i * SCOREBOARD_STRIDE
            name_addr = block_addr + off
            raw = block[off : off + 24]
            score = struct.unpack_from("<i", block, off + SCOREBOARD_SCORE_DELTA)[0]
            name = raw.split(b"\x00", 1)[0]
            if not name or any(b < 32 or b > 126 for b in name):
                continue
            entries.append({
                "slot": i,
                "name": name.decode("ascii", "replace"),
                "name_bytes": name,
                "points": score,
                "score_addr": name_addr + SCOREBOARD_SCORE_DELTA,
                "name_addr": name_addr,
            })
        return entries

    def read_player(self):
        empty = {"available": False, "name": None, "points": None, "slot": None}
        if not self.connected or self.base is None:
            return empty
        try:
            entries = self._scoreboard_entries()
        except Exception:
            return empty
        board = [{"slot": e["slot"], "name": e["name"], "points": e["points"]} for e in entries]
        chosen = None
        for e in entries:
            if e["name_bytes"] in LOCAL_PLAYER_NAMES:
                chosen = e
                break
        if chosen is None:
            out = dict(empty)
            out["scoreboard"] = board
            return out
        return {
            "available": True,
            "name": chosen["name"],
            "points": chosen["points"],
            "slot": chosen["slot"],
            "scoreboard": board,
        }

    def _max_score_sites(self):
        info = self.resolved.get("max_score") or {}
        if not info.get("ok"):
            raise PS5DebugError(info.get("error") or "Max Score patch is not available")
        cave = None
        hook = None
        for site in info["sites"]:
            if site["cave"]:
                cave = site
            else:
                hook = site
        if cave is None or hook is None:
            raise PS5DebugError("Max Score cave/hook sites were not resolved")
        return cave, hook

    def _cave_with_points(self, cave_on: bytes, value: int) -> bytes:
        if len(cave_on) < 5 or cave_on[0] != 0xB8:
            raise PS5DebugError("Max Score cave does not start with a mov eax immediate")
        return cave_on[:1] + struct.pack("<i", int(value)) + cave_on[5:]

    def _is_custom_max_score_cave(self, live: bytes, cave_on: bytes) -> bool:
        if len(live) != len(cave_on) or len(cave_on) < 5:
            return False
        if live[0] != 0xB8 or cave_on[0] != 0xB8:
            return False
        return live[5:] == cave_on[5:] and live != cave_on

    def _restore_max_score_after_points(self, cave, hook, was_on: bool):
        live_hook = self._read(hook["addr"], len(hook["on"]))
        if was_on:
            if live_hook != hook["on"]:
                self._write_checked(hook["addr"], hook["on"])
            self._write_checked(cave["addr"], cave["on"])
            self.enabled["max_score"] = True
        else:
            if live_hook == hook["on"]:
                self._write_checked(hook["addr"], hook["off"])
            live_cave = self._read(cave["addr"], len(cave["off"]))
            if live_cave != cave["off"]:
                self._write_checked(cave["addr"], cave["off"])
            self.enabled["max_score"] = False

    def _pending_was_on(self):
        pending = self._pending_points
        if not pending:
            return None
        return bool(pending.get("was_on"))

    def _restore_pending_points(self):
        pending = self._pending_points
        if not pending:
            self._restore_custom_points_patch()
            return
        try:
            cave, hook = self._max_score_sites()
            self._restore_max_score_after_points(cave, hook, bool(pending.get("was_on")))
        finally:
            self._pending_points = None

    def _service_pending_points(self):
        pending = self._pending_points
        if not pending:
            return
        target = pending.get("target")
        expired = (time.monotonic() - pending.get("armed_at", 0)) >= POINTS_PENDING_TIMEOUT
        matched = False
        try:
            now = self.read_player()
            matched = bool(now.get("available") and now.get("points") == target)
        except PS5DebugError:
            matched = False
        if matched or expired:
            try:
                self._restore_pending_points()
            except PS5DebugError:
                pass

    def set_points(self, value):
        try:
            value = int(value)
        except (TypeError, ValueError):
            raise PS5DebugError("Points value must be an integer")
        value = max(POINTS_MIN, min(POINTS_MAX, value))
        with self.lock:
            if not self.attach():
                raise PS5DebugError(self.last_error or "Black Ops III is not running")
            self._service_pending_points()
            player = self.read_player()
            if not player.get("available"):
                raise PS5DebugError("Local Zombies player was not found on the scoreboard")
            if player.get("points") == value:
                if self._pending_points:
                    self._restore_pending_points()
                return {
                    "applied": True,
                    "pending": False,
                    "points": value,
                    "target": value,
                    "unchanged": True,
                    "name": player.get("name"),
                    "message": f"Points set to {value}",
                }
            cave, hook = self._max_score_sites()
            live_hook = self._read(hook["addr"], len(hook["on"]))
            live_cave = self._read(cave["addr"], len(cave["on"]))
            if self._pending_points:
                was_on = bool(self._pending_points.get("was_on"))
            else:
                was_on = live_hook == hook["on"] and (
                    live_cave == cave["on"] or self._is_custom_max_score_cave(live_cave, cave["on"])
                )
                if not was_on:
                    if live_hook != hook["off"]:
                        raise PS5DebugError("Max Score hook bytes are unexpected; refusing to write points")
                    if live_cave != cave["off"] and not self._is_custom_max_score_cave(live_cave, cave["on"]):
                        raise PS5DebugError("Max Score cave bytes are unexpected; refusing to write points")
            custom = self._cave_with_points(cave["on"], value)
            self._write_checked(cave["addr"], custom)
            if self._read(hook["addr"], len(hook["on"])) != hook["on"]:
                self._write_checked(hook["addr"], hook["on"])
            self._pending_points = {
                "target": value,
                "was_on": was_on,
                "armed_at": time.monotonic(),
            }
            time.sleep(POINTS_APPLY_WAIT)
            now = self.read_player()
            if now.get("available") and now.get("points") == value:
                self._restore_pending_points()
                now = self.read_player()
                return {
                    "applied": True,
                    "pending": False,
                    "points": now.get("points"),
                    "target": value,
                    "name": now.get("name"),
                    "message": f"Points set to {value}",
                }
            return {
                "applied": False,
                "pending": True,
                "points": now.get("points"),
                "target": value,
                "name": now.get("name"),
                "message": f"Armed for {value} — earn or spend any points to apply",
            }

    def add_points(self, delta):
        try:
            delta = int(delta)
        except (TypeError, ValueError):
            raise PS5DebugError("Points delta must be an integer")
        with self.lock:
            if not self.attach():
                raise PS5DebugError(self.last_error or "Black Ops III is not running")
            player = self.read_player()
            if not player.get("available") or player.get("points") is None:
                raise PS5DebugError("Local Zombies player was not found on the scoreboard")
            target = int(player["points"]) + delta
        return self.set_points(target)

    def _restore_custom_points_patch(self):
        info = self.resolved.get("max_score") or {}
        if not info.get("ok"):
            return
        cave = hook = None
        for site in info["sites"]:
            if site["cave"]:
                cave = site
            else:
                hook = site
        if cave is None or hook is None:
            return
        try:
            live_cave = self._read(cave["addr"], len(cave["on"]))
            live_hook = self._read(hook["addr"], len(hook["on"]))
        except PS5DebugError:
            return
        if not self._is_custom_max_score_cave(live_cave, cave["on"]):
            return
        if live_hook == hook["on"]:
            self._write_checked(hook["addr"], hook["off"])
        live_cave = self._read(cave["addr"], len(cave["off"]))
        if live_cave != cave["off"]:
            self._write_checked(cave["addr"], cave["off"])
        self.enabled["max_score"] = False

    def set_toggle(self, toggle_id: str, enabled: bool):
        with self.lock:
            if toggle_id not in CHEAT_BY_ID:
                raise PS5DebugError(f"Unknown cheat '{toggle_id}'")
            if not self.attach():
                raise PS5DebugError(self.last_error or "Black Ops III is not running")
            cheat = CHEAT_BY_ID[toggle_id]
            if toggle_id == "max_score" and self._pending_points:
                self._restore_pending_points()
            if enabled:
                self._enable(cheat)
            else:
                self._disable(cheat)
            return True

    def reset_all(self):
        with self.lock:
            if not self.attach():
                self.enabled = {c["id"]: False for c in CHEATS}
                return True
            errors = []
            try:
                self._restore_pending_points()
            except Exception as exc:
                errors.append(str(exc))
            # Disable hooks/cheats; caves are restored as part of their own cheat,
            # after hooks, inside _disable.
            for cheat in reversed(CHEATS):
                info = self.resolved.get(cheat["id"])
                if not info or not info.get("ok"):
                    self.enabled[cheat["id"]] = False
                    continue
                try:
                    live_on = True
                    any_on = False
                    for site in info["sites"]:
                        live = self._read(site["addr"], len(site["on"]))
                        if live == site["on"]:
                            any_on = True
                        else:
                            live_on = False
                    if any_on:
                        self.enabled[cheat["id"]] = True
                        self._disable(cheat)
                    else:
                        self.enabled[cheat["id"]] = False
                except Exception as exc:
                    errors.append(str(exc))
            if errors:
                raise PS5DebugError("; ".join(errors))
            return True

    def _any_active(self):
        return any(self.enabled.values()) or bool(self._pending_points)

    def _reset_auto_tracking(self):
        self._was_in_match = False
        self._out_of_match_misses = 0

    def _check_auto_reset(self, attached, prev_pid, player):
        """Debounced lobby/match-exit reset. In-match = scoreboard shows the local player."""
        if not attached:
            # attach() already cleared cheat state when the game/debugger went away
            self.enabled = {c["id"]: False for c in CHEATS}
            self._pending_points = None
            self._reset_auto_tracking()
            self._auto_pid = None
            return
        if prev_pid is not None and self.pid != prev_pid:
            # Game restarted: start fresh regardless of leftover bytes
            self.enabled = {c["id"]: False for c in CHEATS}
            self._pending_points = None
            self._reset_auto_tracking()
        self._auto_pid = self.pid
        in_match = bool(player and player.get("available"))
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
                    self.enabled = {c["id"]: False for c in CHEATS}
                    self._pending_points = None
                self.auto_reset_count += 1
                self.last_auto_reset = "Left match — toggles reset"

    def rescan(self):
        with self.lock:
            if self._pending_points and self.pid is not None:
                try:
                    self._restore_pending_points()
                except Exception:
                    self._pending_points = None
            self._clear_state()
            return self.attach()

    def get_status(self):
        with self.lock:
            prev_pid = self.pid
            attached = self.attach()
            if attached:
                self._service_pending_points()
            player = self.read_player() if attached else {"available": False, "name": None, "points": None, "slot": None}
            self._check_auto_reset(attached, prev_pid, player)
            attached = bool(attached and self.connected)
            toggles = {}
            cheats_out = []
            for cheat in CHEATS:
                info = self.resolved.get(cheat["id"]) or {}
                on = bool(self.enabled.get(cheat["id"]))
                toggles[cheat["id"]] = on
                cheats_out.append({
                    "id": cheat["id"],
                    "label": cheat["label"],
                    "group": cheat["group"],
                    "source": cheat["source"],
                    "credit": cheat["credit"],
                    "enabled": on,
                    "available": bool(attached and info.get("ok")),
                    "error": None if info.get("ok") else info.get("error"),
                })
            conventions = {
                src: {
                    "ok": st.get("ok"),
                    "convention": st.get("convention"),
                    "error": st.get("error"),
                }
                for src, st in self.source_state.items()
            }
            return {
                "connected": bool(attached),
                "ps5": f"{self.client.host}:{self.client.port}",
                "titleId": TARGET_TITLE_ID if attached else None,
                "version": TARGET_VERSION,
                "process": self.proc_name,
                "pid": self.pid,
                "base": None if self.base is None else f"0x{self.base:X}",
                "mode": "Black Ops III" if attached else "Not Running",
                "toggles": toggles,
                "cheats": cheats_out,
                "conventions": conventions,
                "error": self.last_error,
                "player": player if attached else {"available": False, "name": None, "points": None, "slot": None},
                "inMatch": bool(attached and player.get("available")),
                "autoResetCount": self.auto_reset_count,
                "lastAutoReset": self.last_auto_reset,
            }


def make_handler(trainer: BO3Trainer, static_dir: str):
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
                elif path == "/api/reset":
                    trainer.reset_all()
                    self._send_json(200, {"ok": True, "status": trainer.get_status()})
                elif path == "/api/rescan":
                    trainer.rescan()
                    self._send_json(200, {"ok": True, "status": trainer.get_status()})
                elif path == "/api/points/set":
                    result = trainer.set_points(data.get("value"))
                    self._send_json(200, {"ok": True, "result": result, "status": trainer.get_status()})
                elif path == "/api/points/add":
                    result = trainer.add_points(data.get("delta"))
                    self._send_json(200, {"ok": True, "result": result, "status": trainer.get_status()})
                else:
                    self._send_json(404, {"error": "Not found"})
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": str(exc), "status": trainer.get_status()})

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
    ap = argparse.ArgumentParser(description="BO3 (CUSA02624 01.33) Web URL Trainer for PS5 Pro")
    ap.add_argument("--ps5-host", default=DEFAULT_PS5_HOST)
    ap.add_argument("--ps5-port", type=int, default=744)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=DEFAULT_HTTP_PORT)
    args = ap.parse_args()

    static_dir = os.path.dirname(os.path.abspath(__file__))
    trainer = BO3Trainer(args.ps5_host, args.ps5_port)
    server = http.server.ThreadingHTTPServer((args.host, args.port), make_handler(trainer, static_dir))
    lan_ip = get_lan_ip()
    print("========================================================")
    print("  Black Ops III (CUSA02624 01.33) Web Trainer - PS5 Pro")
    print("========================================================")
    print(f"  PC URL:    http://127.0.0.1:{args.port}")
    print(f"  Phone URL: http://{lan_ip}:{args.port}")
    print(f"  Target:    {args.ps5_host}:{args.ps5_port} (ps5debug-NG)")
    print("  Press Ctrl+C to stop.")
    print("========================================================")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
