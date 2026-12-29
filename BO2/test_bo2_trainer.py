#!/usr/bin/env python3
"""Automated test suite for BO2 (PPSA34502) Web Trainer against a mock ps5debug-NG server."""

import http.client
import json
import os
import socket
import struct
import threading
import time
import unittest

import bo2_trainer_server as srv


class MockPS5DebugServer:
    """In-memory mock of ps5debug-NG v1.3.4 matching codzm.elf / codmp.elf / eboot.bin layouts."""

    def __init__(self):
        self.base = 0x64150000
        self.ro_start = self.base + 0x904000
        self.ro_size = 0x2000
        self.bss_start = self.base + 0xBA0000
        self.bss_size = 0x2E00000  # covers 0x1700000..0x2980000
        self.proc_name = "codzm.elf"
        self.pid = 172
        self.title_id = "PPSA34502"

        self.ro = bytearray(self.ro_size)
        self.bss = bytearray(self.bss_size)
        self.dvar_addrs = {}
        self.ent0_addr = self.base + 0x1739830
        self.client0_addr = self.base + 0x16466F0
        self._populate_memory()

        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self.port = self._sock.getsockname()[1]
        self._sock.listen(5)
        self._stop = threading.Event()
        self.read_count = 0
        self.stall = False
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()

    def _populate_memory(self):
        defaults = {
            "cg_fov": (srv.DVAR_TYPE_FLOAT, 65.0),
            "cg_fovScale": (srv.DVAR_TYPE_FLOAT, 1.0),
            "player_sustainAmmo": (srv.DVAR_TYPE_BOOL, 0),
            "player_sprintUnlimited": (srv.DVAR_TYPE_BOOL, 0),
            "player_clipSizeMultiplier": (srv.DVAR_TYPE_FLOAT, 1.0),
            "player_meleeRange": (srv.DVAR_TYPE_FLOAT, 55.0),
            "player_sprintSpeedScale": (srv.DVAR_TYPE_FLOAT, 1.5),
            "g_speed": (srv.DVAR_TYPE_INT, 190),
            "jump_height": (srv.DVAR_TYPE_FLOAT, 39.0),
            "bg_fallDamageMinHeight": (srv.DVAR_TYPE_FLOAT, 128.0),
            "bg_fallDamageMaxHeight": (srv.DVAR_TYPE_FLOAT, 300.0),
            "timescale": (srv.DVAR_TYPE_FLOAT, 1.0),
            "r_fog": (srv.DVAR_TYPE_BOOL, 1),
            "perk_weapRateMultiplier": (srv.DVAR_TYPE_FLOAT, 0.75),
            "perk_weapReloadMultiplier": (srv.DVAR_TYPE_FLOAT, 0.50),
            "perk_weapSpreadMultiplier": (srv.DVAR_TYPE_FLOAT, 0.65),
            "g_ai": (srv.DVAR_TYPE_BOOL, 1),
            "ai_disableSpawn": (srv.DVAR_TYPE_BOOL, 0),
            "cg_thirdPerson": (srv.DVAR_TYPE_INT, 0),
            "bg_weaponBobMax": (srv.DVAR_TYPE_FLOAT, 8.0),
            "cg_gun_x": (srv.DVAR_TYPE_FLOAT, 0.0),
        }
        ro_pos = 0x10
        dvar_off = (self.base + 0x2880000) - self.bss_start
        for name, (dtype, val) in defaults.items():
            raw_s = name.encode("ascii") + b"\x00"
            self.ro[ro_pos : ro_pos + len(raw_s)] = raw_s
            saddr = self.ro_start + ro_pos
            ro_pos += len(raw_s) + 1

            struct.pack_into("<Q", self.bss, dvar_off + srv.DVAR_OFF_NAME, saddr)
            struct.pack_into("<I", self.bss, dvar_off + srv.DVAR_OFF_TYPE, dtype)
            val_b = srv.pack_dvar_value(dtype, val)
            self.bss[dvar_off + srv.DVAR_OFF_CURRENT : dvar_off + srv.DVAR_OFF_CURRENT + 4] = val_b
            self.bss[dvar_off + srv.DVAR_OFF_LATCHED : dvar_off + srv.DVAR_OFF_LATCHED + 4] = val_b
            self.dvar_addrs[name] = self.bss_start + dvar_off
            dvar_off += srv.DVAR_STRIDE

        self.set_in_match(True)

    def set_in_match(self, active: bool):
        e0 = self.ent0_addr - self.bss_start
        for i in range(3):
            off = e0 + i * srv.GENTITY_SIZE
            struct.pack_into("<I", self.bss, off + srv.GENTITY_OFF_NUMBER, i if active else 0)
            struct.pack_into("<Q", self.bss, off + srv.GENTITY_OFF_CLIENT, self.client0_addr if (active and i == 0) else 0)
            struct.pack_into("<i", self.bss, off + srv.GENTITY_OFF_HEALTH, 100 if (active and i == 0) else 0)
        c0 = self.client0_addr - self.bss_start
        struct.pack_into("<i", self.bss, c0 + srv.GCLIENT_OFF_SCORE, 500 if active else 0)

    def _read_slice(self, addr: int, length: int) -> bytes:
        if self.ro_start <= addr and addr + length <= self.ro_start + self.ro_size:
            o = addr - self.ro_start
            return bytes(self.ro[o : o + length])
        if self.bss_start <= addr and addr + length <= self.bss_start + self.bss_size:
            o = addr - self.bss_start
            return bytes(self.bss[o : o + length])
        return bytes(length)

    def _write_slice(self, addr: int, data: bytes):
        if self.bss_start <= addr and addr + len(data) <= self.bss_start + self.bss_size:
            o = addr - self.bss_start
            self.bss[o : o + len(data)] = data

    def _accept_loop(self):
        self._sock.settimeout(0.2)
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle_conn, args=(conn,), daemon=True).start()

    def _recv_exact(self, conn, n):
        b = bytearray()
        while len(b) < n:
            c = conn.recv(n - len(b))
            if not c:
                raise EOFError()
            b.extend(c)
        return bytes(b)

    def _handle_conn(self, conn):
        try:
            while not self._stop.is_set():
                hdr = self._recv_exact(conn, 12)
                magic, cmd, dlen = struct.unpack("<III", hdr)
                assert magic == srv.PS5_MAGIC
                body = self._recv_exact(conn, dlen) if dlen else b""

                if cmd == srv.CMD_PROC_LIST:
                    rec = self.proc_name.encode("ascii").ljust(32, b"\x00") + struct.pack("<I", self.pid)
                    conn.sendall(struct.pack("<II", srv.STATUS_OK, 1) + rec)
                elif cmd == srv.CMD_PROC_INFO:
                    info = bytearray(188)
                    struct.pack_into("<I", info, 0, self.pid)
                    info[108 : 108 + len(self.title_id)] = self.title_id.encode("ascii")
                    conn.sendall(struct.pack("<I", srv.STATUS_OK) + bytes(info))
                elif cmd == srv.CMD_PROC_MAPS:
                    maps = [
                        (b"executable", self.base, self.base + 0x904000, 5),
                        (b"executable", self.ro_start, self.ro_start + self.ro_size, 1),
                        (b"executable", self.bss_start, self.bss_start + self.bss_size, 3),
                    ]
                    out = bytearray(struct.pack("<II", srv.STATUS_OK, len(maps)))
                    for nm, st, en, pr in maps:
                        out.extend(nm.ljust(32, b"\x00"))
                        out.extend(struct.pack("<QQ", st, en))
                        out.extend(b"\x00" * 8)
                        out.extend(struct.pack("<H", pr))
                    conn.sendall(bytes(out))
                elif cmd == srv.CMD_PROC_READ:
                    self.read_count += 1
                    if self.stall:
                        time.sleep(30)
                        continue
                    _, addr, length = struct.unpack("<IQI", body)
                    conn.sendall(struct.pack("<I", srv.STATUS_OK) + self._read_slice(addr, length))
                elif cmd == srv.CMD_PROC_WRITE:
                    _, addr, length = struct.unpack("<IQI", body)
                    conn.sendall(struct.pack("<I", srv.STATUS_OK))
                    data = self._recv_exact(conn, length)
                    self._write_slice(addr, data)
                    conn.sendall(struct.pack("<I", srv.STATUS_OK))
                else:
                    conn.sendall(struct.pack("<I", 0xF0000001))
        except Exception:
            pass
        finally:
            conn.close()

    def close(self):
        self._stop.set()
        try:
            self._sock.close()
        except OSError:
            pass


class TestBO2Trainer(unittest.TestCase):
    def setUp(self):
        self.mock = MockPS5DebugServer()
        self.trainer = srv.BO2Trainer("127.0.0.1", self.mock.port)

    def tearDown(self):
        self.trainer._stop_god_loop()
        self.trainer.client.close()
        self.mock.close()

    def test_attach_modes(self):
        self.assertTrue(self.trainer.attach())
        self.assertEqual(self.trainer.mode, "Zombies")
        self.assertEqual(len(self.trainer.dvars), len(srv.DVAR_SPECS))

        self.mock.proc_name = "codmp.elf"
        self.mock.pid = 173
        self.assertTrue(self.trainer.attach())
        self.assertEqual(self.trainer.mode, "Multiplayer")

        self.mock.proc_name = "eboot.bin"
        self.mock.pid = 174
        self.assertTrue(self.trainer.attach())
        self.assertEqual(self.trainer.mode, "Main Menu")
        with self.assertRaises(srv.PS5DebugError):
            self.trainer.set_toggle("infinite_ammo", True)

    def test_toggle_on_off_exact_restore(self):
        self.trainer.attach()
        addr = self.mock.dvar_addrs["player_sustainAmmo"]
        self.assertEqual(self.mock._read_slice(addr + srv.DVAR_OFF_CURRENT, 4), struct.pack("<I", 0))

        self.trainer.set_toggle("infinite_ammo", True)
        self.assertEqual(self.mock._read_slice(addr + srv.DVAR_OFF_CURRENT, 4), struct.pack("<I", 1))
        self.assertEqual(self.mock._read_slice(addr + srv.DVAR_OFF_LATCHED, 4), struct.pack("<I", 1))

        self.trainer.set_toggle("infinite_ammo", False)
        self.assertEqual(self.mock._read_slice(addr + srv.DVAR_OFF_CURRENT, 4), struct.pack("<I", 0))
        self.assertEqual(self.mock._read_slice(addr + srv.DVAR_OFF_LATCHED, 4), struct.pack("<I", 0))

        # Multi-dvar toggle (super_jump)
        self.trainer.set_toggle("super_jump", True)
        j_addr = self.mock.dvar_addrs["jump_height"]
        f_addr = self.mock.dvar_addrs["bg_fallDamageMinHeight"]
        self.assertAlmostEqual(struct.unpack("<f", self.mock._read_slice(j_addr + srv.DVAR_OFF_CURRENT, 4))[0], 200.0)
        self.assertAlmostEqual(struct.unpack("<f", self.mock._read_slice(f_addr + srv.DVAR_OFF_CURRENT, 4))[0], 9999.0)

        self.trainer.set_toggle("super_jump", False)
        self.assertAlmostEqual(struct.unpack("<f", self.mock._read_slice(j_addr + srv.DVAR_OFF_CURRENT, 4))[0], 39.0)
        self.assertAlmostEqual(struct.unpack("<f", self.mock._read_slice(f_addr + srv.DVAR_OFF_CURRENT, 4))[0], 128.0)

    def test_safety_refusal_on_mismatch(self):
        self.trainer.attach()
        addr = self.mock.dvar_addrs["g_speed"]
        # Corrupt the dvar name pointer in memory -> trainer MUST refuse to write!
        orig_ptr = self.mock._read_slice(addr + srv.DVAR_OFF_NAME, 8)
        self.mock._write_slice(addr + srv.DVAR_OFF_NAME, struct.pack("<Q", 0xDEADBEEF))
        with self.assertRaises(srv.PS5DebugError):
            self.trainer.set_toggle("super_speed", True)
        # Value must remain untouched (190)
        self.assertEqual(struct.unpack("<i", self.mock._read_slice(addr + srv.DVAR_OFF_CURRENT, 4))[0], 190)

        # Restore pointer, corrupt current bytes to unexpected value -> MUST refuse!
        self.mock._write_slice(addr + srv.DVAR_OFF_NAME, orig_ptr)
        self.mock._write_slice(addr + srv.DVAR_OFF_CURRENT, struct.pack("<i", 777))
        with self.assertRaises(srv.PS5DebugError):
            self.trainer.set_toggle("super_speed", True)
        self.assertEqual(struct.unpack("<i", self.mock._read_slice(addr + srv.DVAR_OFF_CURRENT, 4))[0], 777)

    def test_fov_timescale_points_godmode(self):
        self.trainer.attach()
        self.trainer.set_fov(110.0)
        fov_addr = self.mock.dvar_addrs["cg_fov"]
        self.assertAlmostEqual(struct.unpack("<f", self.mock._read_slice(fov_addr + srv.DVAR_OFF_CURRENT, 4))[0], 110.0)

        self.trainer.set_timescale(1.5)
        ts_addr = self.mock.dvar_addrs["timescale"]
        self.assertAlmostEqual(struct.unpack("<f", self.mock._read_slice(ts_addr + srv.DVAR_OFF_CURRENT, 4))[0], 1.5)

        # Points 50k & 999k
        self.trainer.set_points(50000)
        self.assertEqual(struct.unpack("<i", self.mock._read_slice(self.mock.client0_addr + srv.GCLIENT_OFF_SCORE, 4))[0], 50000)
        self.trainer.set_points(999999)
        self.assertEqual(struct.unpack("<i", self.mock._read_slice(self.mock.client0_addr + srv.GCLIENT_OFF_SCORE, 4))[0], 999999)

        # God mode ON -> health 999999; OFF -> restored to 100
        self.trainer.set_god_mode(True)
        self.assertEqual(struct.unpack("<i", self.mock._read_slice(self.mock.ent0_addr + srv.GENTITY_OFF_HEALTH, 4))[0], srv.GOD_HEALTH)
        self.trainer.set_god_mode(False)
        self.assertEqual(struct.unpack("<i", self.mock._read_slice(self.mock.ent0_addr + srv.GENTITY_OFF_HEALTH, 4))[0], 100)

        # Lobby refusal when not in match
        self.mock.set_in_match(False)
        with self.assertRaises(srv.PS5DebugError):
            self.trainer.set_points(50000)
        with self.assertRaises(srv.PS5DebugError):
            self.trainer.set_god_mode(True)

    def test_solo_local_zombies_match(self):
        """Solo Local Zombies leaves entities 1 and 2 unused (s.number == 0)."""
        self.trainer.attach()
        e0 = self.mock.ent0_addr - self.mock.bss_start
        for i in range(3):
            off = e0 + i * srv.GENTITY_SIZE
            struct.pack_into("<I", self.mock.bss, off + srv.GENTITY_OFF_NUMBER, 0)
            struct.pack_into("<Q", self.mock.bss, off + srv.GENTITY_OFF_CLIENT, self.mock.client0_addr + i * srv.GCLIENT_SIZE)
            struct.pack_into("<i", self.mock.bss, off + srv.GENTITY_OFF_HEALTH, 100 if i == 0 else 0)
        c0 = self.mock.client0_addr - self.mock.bss_start
        struct.pack_into("<i", self.mock.bss, c0 + srv.GCLIENT_OFF_CLIENTNUM, 0)
        struct.pack_into("<i", self.mock.bss, c0 + srv.GCLIENT_OFF_SCORE, 870)

        st = self.trainer.get_status()
        self.assertTrue(st["inMatch"], st)
        self.assertEqual(st["health"], 100)
        self.assertEqual(st["points"], 870)

        self.trainer.set_points(50000)
        self.assertEqual(struct.unpack("<i", self.mock._read_slice(self.mock.client0_addr + srv.GCLIENT_OFF_SCORE, 4))[0], 50000)
        self.trainer.set_god_mode(True)
        self.assertEqual(struct.unpack("<i", self.mock._read_slice(self.mock.ent0_addr + srv.GENTITY_OFF_HEALTH, 4))[0], srv.GOD_HEALTH)
        self.trainer.set_god_mode(False)
        self.assertEqual(struct.unpack("<i", self.mock._read_slice(self.mock.ent0_addr + srv.GENTITY_OFF_HEALTH, 4))[0], 100)



    def _setup_lan_players(self, slots):
        e0 = self.mock.ent0_addr - self.mock.bss_start
        for i in range(4):
            off = e0 + i * srv.GENTITY_SIZE
            active = i in slots
            struct.pack_into("<I", self.mock.bss, off + srv.GENTITY_OFF_NUMBER, i if active else 0)
            caddr = self.mock.client0_addr + i * srv.GCLIENT_SIZE
            struct.pack_into("<Q", self.mock.bss, off + srv.GENTITY_OFF_CLIENT, caddr if active else 0)
            struct.pack_into("<i", self.mock.bss, off + srv.GENTITY_OFF_HEALTH, 100 if active else 0)
            if active:
                coff = caddr - self.mock.bss_start
                struct.pack_into("<i", self.mock.bss, coff + srv.GCLIENT_OFF_CLIENTNUM, i)
                struct.pack_into("<i", self.mock.bss, coff + srv.GCLIENT_OFF_SCORE, 500)

    def test_lan_party_and_multiplayer_detection(self):
        self.mock.proc_name = "codzm.elf"
        self.trainer.attach()
        self._setup_lan_players({0, 1, 2})
        st = self.trainer.get_status()
        self.assertEqual(st["mode"], "Zombies")
        self.assertTrue(st["inMatch"], st)
        self.assertEqual(st["health"], 100)
        self.assertEqual(st["points"], 500)

        self.mock.proc_name = "codmp.elf"
        self.mock.pid = 190
        self.trainer.attach()
        self._setup_lan_players({0, 1})
        st = self.trainer.get_status()
        self.assertEqual(st["mode"], "Multiplayer")
        self.assertTrue(st["inMatch"], st)
        self.assertEqual(st["health"], 100)
        self.trainer.set_fov(90)
        self.assertAlmostEqual(self.trainer.get_status()["fov"], 90.0)


    def test_codmp_live_011_gentities_offset(self):
        """Live 01.011 codmp.elf g_entities[0] is at base + 0x173c3c0, health 100, clientNum 0."""
        self.mock.proc_name = "codmp.elf"
        self.mock.pid = 110
        self.mock.set_in_match(False)
        ent = self.mock.base + 0x173C3C0
        client = self.mock.base + 0x18163C0
        e0 = ent - self.mock.bss_start
        struct.pack_into("<I", self.mock.bss, e0 + srv.GENTITY_OFF_NUMBER, 0)
        struct.pack_into("<Q", self.mock.bss, e0 + srv.GENTITY_OFF_CLIENT, client)
        struct.pack_into("<i", self.mock.bss, e0 + srv.GENTITY_OFF_HEALTH, 100)
        for slot in range(1, 4):
            off = e0 + slot * srv.GENTITY_SIZE
            struct.pack_into("<I", self.mock.bss, off + srv.GENTITY_OFF_NUMBER, 0)
            struct.pack_into("<Q", self.mock.bss, off + srv.GENTITY_OFF_CLIENT, client + slot * srv.GCLIENT_SIZE)
            struct.pack_into("<i", self.mock.bss, off + srv.GENTITY_OFF_HEALTH, 0)
            coff = (client + slot * srv.GCLIENT_SIZE) - self.mock.bss_start
            struct.pack_into("<i", self.mock.bss, coff + srv.GCLIENT_OFF_CLIENTNUM, 0)
        c0 = client - self.mock.bss_start
        struct.pack_into("<i", self.mock.bss, c0 + srv.GCLIENT_OFF_CLIENTNUM, 0)
        st = self.trainer.get_status()
        self.assertEqual(st["mode"], "Multiplayer")
        self.assertTrue(st["inMatch"], st)
        self.assertEqual(st["health"], 100)
        self.assertEqual(self.trainer.gentities_base, ent)

    def test_guest_slot_when_host_slot_empty(self):
        self.trainer.attach()
        self._setup_lan_players({1})
        st = self.trainer.get_status()
        self.assertTrue(st["inMatch"], st)
        self.assertEqual(st["health"], 100)
        self.trainer.set_god_mode(True)
        ent1 = self.mock.ent0_addr + srv.GENTITY_SIZE
        self.assertEqual(struct.unpack("<i", self.mock._read_slice(ent1 + srv.GENTITY_OFF_HEALTH, 4))[0], srv.GOD_HEALTH)
        self.trainer.set_god_mode(False)

    def test_pid_change_reattach_and_god_disarm(self):
        self.trainer.attach()
        self.trainer.set_god_mode(True)
        self.assertTrue(self.trainer.god_mode)
        old_pid = self.trainer.pid
        self.mock.pid = old_pid + 7
        self.mock.set_in_match(True)
        st = self.trainer.get_status()
        self.assertEqual(st["pid"], old_pid + 7)
        self.assertFalse(st["toggles"]["god_mode"])
        self.assertTrue(st["inMatch"], st)

    def test_god_mode_disarms_when_match_exits(self):
        self.trainer.attach()
        self.trainer.set_god_mode(True)
        self.assertEqual(struct.unpack("<i", self.mock._read_slice(self.mock.ent0_addr + srv.GENTITY_OFF_HEALTH, 4))[0], srv.GOD_HEALTH)
        self.mock.set_in_match(False)
        deadline = time.time() + 2.0
        while time.time() < deadline and self.trainer.god_mode:
            time.sleep(0.05)
        self.assertFalse(self.trainer.god_mode)
        hp = struct.unpack("<i", self.mock._read_slice(self.mock.ent0_addr + srv.GENTITY_OFF_HEALTH, 4))[0]
        self.assertNotEqual(hp, srv.GOD_HEALTH)

    def test_concurrent_status_and_god_loop(self):
        self.trainer.attach()
        self.trainer.set_god_mode(True)
        errors = []
        def poll():
            try:
                for _ in range(8):
                    st = self.trainer.get_status()
                    if not st["connected"]:
                        errors.append(st)
            except Exception as exc:
                errors.append(exc)
        threads = [threading.Thread(target=poll) for _ in range(3)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        self.assertEqual(errors, [])
        self.assertTrue(self.trainer.god_mode)
        self.trainer.set_god_mode(False)



    def test_leave_match_status_stays_fast(self):
        """After leaving a match, g_entities is zeroed and the scan window is full of junk pointers.

        Status must not issue a memory read for every candidate, and must answer quickly.
        """
        self.trainer.attach()
        self.assertTrue(self.trainer.get_status()["inMatch"])
        self.mock.set_in_match(False)
        # Fill the player-scan window with aligned pointers into writable memory.
        lo = (self.mock.base + 0x16E0000) - self.mock.bss_start
        hi = (self.mock.base + 0x17A0000) - self.mock.bss_start
        junk = struct.pack("<Q", self.mock.client0_addr)
        for off in range(lo, hi - 8, 0x40):
            self.mock.bss[off + srv.GENTITY_OFF_CLIENT : off + srv.GENTITY_OFF_CLIENT + 8] = junk
        self.trainer.player_ent_addr = None
        self.trainer.player_client_addr = None
        self.trainer.gentities_base = None
        self.trainer._player_scan_miss_at = 0.0
        before = self.mock.read_count
        t0 = time.time()
        st = self.trainer.get_status()
        elapsed = time.time() - t0
        reads = self.mock.read_count - before
        self.assertFalse(st["inMatch"], st)
        self.assertTrue(st["connected"], st)
        self.assertLess(elapsed, 2.0, elapsed)
        self.assertLess(reads, 40, reads)

        # A new PID of the same mode should reuse cached dvar offsets and stay fast.
        self.mock.pid = 301
        self.mock.proc_name = "codzm.elf"
        t0 = time.time()
        st = self.trainer.get_status()
        self.assertEqual(st["pid"], 301)
        self.assertGreater(st["dvarsFound"], 0)
        self.assertLess(time.time() - t0, 2.0)

    def test_socket_timeout_does_not_deadlock(self):
        self.trainer.attach()
        self.mock.stall = True
        self.trainer.client.timeout = 0.4
        if self.trainer.client._sock is not None:
            self.trainer.client._sock.settimeout(0.4)
        t0 = time.time()
        st = self.trainer.get_status()
        elapsed = time.time() - t0
        self.assertLess(elapsed, 3.0, elapsed)
        self.assertFalse(st["connected"])
        self.mock.stall = False
        t0 = time.time()
        st = self.trainer.get_status()
        self.assertLess(time.time() - t0, 2.0)
        self.assertTrue(st["connected"], st)


    def _install_mp_dvars(self):
        defaults = {
            "g_compassShowEnemies": (srv.DVAR_TYPE_BOOL, 0),
            "cg_drawThroughWalls": (srv.DVAR_TYPE_BOOL, 0),
            "cg_enemyNameFadeIn": (srv.DVAR_TYPE_INT, 250),
            "cg_enemyNameFadeOut": (srv.DVAR_TYPE_INT, 250),
            "cg_overheadNamesMaxDist": (srv.DVAR_TYPE_FLOAT, 10000.0),
            "aim_lockon_enabled": (srv.DVAR_TYPE_BOOL, 1),
            "aim_lockon_strength": (srv.DVAR_TYPE_FLOAT, 0.6),
            "aim_lockon_region_width": (srv.DVAR_TYPE_FLOAT, 90.0),
            "aim_lockon_region_height": (srv.DVAR_TYPE_FLOAT, 90.0),
            "aim_autoaim_enabled": (srv.DVAR_TYPE_BOOL, 0),
            "aim_autoaim_lerp": (srv.DVAR_TYPE_FLOAT, 40.0),
            "bg_viewKickScale": (srv.DVAR_TYPE_FLOAT, 0.175),
            "bg_viewKickMax": (srv.DVAR_TYPE_FLOAT, 90.0),
            "jump_spreadAdd": (srv.DVAR_TYPE_FLOAT, 64.0),
            "jump_slowdownEnable": (srv.DVAR_TYPE_BOOL, 1),
            "bg_gravity": (srv.DVAR_TYPE_FLOAT, 800.0),
            "g_knockback": (srv.DVAR_TYPE_FLOAT, 1000.0),
            "perk_weapAdsMultiplier": (srv.DVAR_TYPE_FLOAT, 0.5),
            "perk_weapSwitchMultiplier": (srv.DVAR_TYPE_FLOAT, 0.5),
            "perk_bulletPenetrationMultiplier": (srv.DVAR_TYPE_FLOAT, 2.0),
            "perk_armorPiercing": (srv.DVAR_TYPE_FLOAT, 95.0),
            "player_breath_hold_time": (srv.DVAR_TYPE_FLOAT, 4.5),
            "perk_extraBreath": (srv.DVAR_TYPE_FLOAT, 5.0),
            "bot_AllowGrenades": (srv.DVAR_TYPE_BOOL, 1),
            "r_fullbright": (srv.DVAR_TYPE_BOOL, 0),
            "cg_drawFPS": (srv.DVAR_TYPE_ENUM, 0),
        }
        ro_pos = 0x800
        dvar_off = (self.mock.base + 0x28C0000) - self.mock.bss_start
        for name, (dtype, val) in defaults.items():
            raw_s = name.encode("ascii") + b"\x00"
            self.mock.ro[ro_pos:ro_pos + len(raw_s)] = raw_s
            saddr = self.mock.ro_start + ro_pos
            ro_pos += len(raw_s) + 1
            struct.pack_into("<Q", self.mock.bss, dvar_off + srv.DVAR_OFF_NAME, saddr)
            struct.pack_into("<I", self.mock.bss, dvar_off + srv.DVAR_OFF_TYPE, dtype)
            val_b = srv.pack_dvar_value(dtype, val)
            self.mock.bss[dvar_off + srv.DVAR_OFF_CURRENT:dvar_off + srv.DVAR_OFF_CURRENT + 4] = val_b
            self.mock.bss[dvar_off + srv.DVAR_OFF_LATCHED:dvar_off + srv.DVAR_OFF_LATCHED + 4] = val_b
            self.mock.dvar_addrs[name] = self.mock.bss_start + dvar_off
            dvar_off += srv.DVAR_STRIDE

    def test_multiplayer_exclusives_and_reset(self):
        self._install_mp_dvars()
        self.mock.proc_name = "codmp.elf"
        self.mock.pid = 210
        self.trainer._clear_state()
        st = self.trainer.get_status()
        self.assertEqual(st["mode"], "Multiplayer")
        self.assertEqual(st["dvarsFound"], len(srv.DVAR_SPECS) + len(srv.MP_DVAR_SPECS))
        for tid in srv.MP_TOGGLE_DEFS:
            self.assertIn(tid, st["toggles"])
            self.trainer.set_toggle(tid, True)
            self.assertTrue(self.trainer.toggles[tid])
        addr = self.mock.dvar_addrs["bg_gravity"]
        self.assertAlmostEqual(struct.unpack("<f", self.mock._read_slice(addr + srv.DVAR_OFF_CURRENT, 4))[0], 250.0)
        fps = self.mock.dvar_addrs["cg_drawFPS"]
        self.assertEqual(struct.unpack("<i", self.mock._read_slice(fps + srv.DVAR_OFF_CURRENT, 4))[0], 1)
        self.trainer.reset_all()
        self.assertAlmostEqual(struct.unpack("<f", self.mock._read_slice(addr + srv.DVAR_OFF_CURRENT, 4))[0], 800.0)
        self.assertEqual(struct.unpack("<i", self.mock._read_slice(fps + srv.DVAR_OFF_CURRENT, 4))[0], 0)
        for tid in srv.MP_TOGGLE_DEFS:
            self.assertFalse(self.trainer.toggles[tid])
        for name, entry_addr in self.mock.dvar_addrs.items():
            if name in dict(srv.MP_DVAR_SPECS):
                entry = self.trainer.dvars[name]
                cur = self.mock._read_slice(entry_addr + srv.DVAR_OFF_CURRENT, 4)
                self.assertEqual(cur, entry["orig_cur"], name)

    def test_zombies_mode_ignores_multiplayer_dvars(self):
        self._install_mp_dvars()
        self.mock.proc_name = "codzm.elf"
        self.trainer._clear_state()
        st = self.trainer.get_status()
        self.assertEqual(st["mode"], "Zombies")
        self.assertEqual(st["dvarsFound"], len(srv.DVAR_SPECS))
        for name, _dtype in srv.MP_DVAR_SPECS:
            self.assertNotIn(name, self.trainer.dvars)
        with self.assertRaises(srv.PS5DebugError):
            self.trainer.set_toggle("mp_uav", True)
        self.trainer.set_toggle("infinite_ammo", True)
        self.assertTrue(self.trainer.toggles["infinite_ammo"])
        self.trainer.set_toggle("infinite_ammo", False)

    def test_http_api(self):
        static_dir = os.path.dirname(os.path.abspath(__file__))
        httpd = srv.http.server.ThreadingHTTPServer(("127.0.0.1", 0), srv.make_handler(self.trainer, static_dir))
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/")
            r = conn.getresponse()
            self.assertEqual(r.status, 200)
            self.assertIn(b"BLACK OPS II", r.read())

            conn.request("GET", "/api/status")
            r = conn.getresponse()
            st = json.loads(r.read().decode())
            self.assertTrue(st["connected"])
            self.assertEqual(st["mode"], "Zombies")
            self.assertTrue(st["inMatch"])
            self.assertEqual(st["points"], 500)

            conn.request("POST", "/api/fov", json.dumps({"value": 100}), {"Content-Type": "application/json"})
            r = conn.getresponse()
            data = json.loads(r.read().decode())
            self.assertTrue(data["ok"])
            self.assertAlmostEqual(data["status"]["fov"], 100.0)

            conn.request("POST", "/api/reset", "{}", {"Content-Type": "application/json"})
            r = conn.getresponse()
            data = json.loads(r.read().decode())
            self.assertTrue(data["ok"])
            self.assertAlmostEqual(data["status"]["fov"], 65.0)
            conn.close()
        finally:
            httpd.shutdown()
            httpd.server_close()

    # ---------- lobby / match-exit auto reset ----------
    def _ammo_on(self):
        addr = self.mock.dvar_addrs["player_sustainAmmo"]
        return self.mock._read_slice(addr + srv.DVAR_OFF_CURRENT, 4) == struct.pack("<I", 1)

    def test_auto_reset_when_leaving_match(self):
        self.mock.set_in_match(True)
        st = self.trainer.get_status()
        self.assertTrue(st["inMatch"], st)
        self.assertEqual(st["autoResetCount"], 0)
        self.trainer.set_toggle("infinite_ammo", True)
        self.trainer.get_status()
        self.assertTrue(self._ammo_on())
        self.mock.set_in_match(False)
        st = self.trainer.get_status()
        self.assertFalse(st["inMatch"])
        self.assertEqual(st["autoResetCount"], 0)
        self.assertTrue(st["toggles"]["infinite_ammo"])
        st = self.trainer.get_status()
        self.assertEqual(st["autoResetCount"], 1)
        self.assertEqual(st["lastAutoReset"], "Left match — toggles reset")
        self.assertFalse(any(st["toggles"].values()))
        self.assertFalse(self._ammo_on())
        self.trainer.get_status()
        self.trainer.get_status()
        self.assertEqual(self.trainer.get_status()["autoResetCount"], 1)

    def test_auto_reset_ignores_single_transient_miss(self):
        self.mock.set_in_match(True)
        self.trainer.get_status()
        self.trainer.set_toggle("infinite_ammo", True)
        self.trainer.get_status()
        self.mock.set_in_match(False)
        self.trainer.get_status()
        self.mock.set_in_match(True)
        st = self.trainer.get_status()
        self.assertTrue(st["inMatch"])
        self.assertTrue(st["toggles"]["infinite_ammo"])
        self.assertEqual(st["autoResetCount"], 0)

    def test_auto_reset_not_triggered_while_in_lobby(self):
        self.mock.set_in_match(False)
        for _ in range(4):
            st = self.trainer.get_status()
            self.assertFalse(st["inMatch"])
        self.assertEqual(st["autoResetCount"], 0)
        self.assertFalse(self.trainer._was_in_match)

    def test_auto_reset_on_disconnect_or_pid_change(self):
        self.mock.set_in_match(True)
        self.trainer.get_status()
        self.trainer.set_toggle("infinite_ammo", True)
        self.trainer.get_status()
        old_pid = self.trainer.pid
        self.mock.pid = old_pid + 7
        st = self.trainer.get_status()
        self.assertEqual(st["pid"], old_pid + 7)
        self.assertFalse(any(st["toggles"].values()))
        self.assertEqual(self.trainer._out_of_match_misses, 0)
        self.trainer.set_toggle("infinite_ammo", True)
        self.mock.close()
        st = self.trainer.get_status()
        self.assertFalse(st["connected"])
        self.assertFalse(any(st["toggles"].values()))
        self.assertFalse(self.trainer._was_in_match)
        self.assertEqual(self.trainer._out_of_match_misses, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
