#!/usr/bin/env python3
"""Automated tests for the BO3 (CUSA02624 01.33) trainer against a mock ps5debug-NG server."""

import http.client
import json
import socket
import struct
import threading
import time
import unittest

import bo3_trainer_server as srv


def hx(s):
    return bytes.fromhex(s)


class MockPS5DebugServer:
    def __init__(self, base=0x400000):
        self.base = base
        self.span = 0x1800000
        self.mem = bytearray(self.span)
        self.pid = 220
        self.proc_name = "eboot.bin"
        self.title_id = "CUSA02624"
        self.extra_procs = []
        self.map_name = "executable"
        self.zero_reads = False
        self.stall = False
        self.writes = []
        self.filler_maps = 0

        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self.port = self._sock.getsockname()[1]
        self._sock.listen(8)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()

    def poke(self, addr, data):
        off = addr - self.base
        if off < 0 or off + len(data) > len(self.mem):
            raise AssertionError(f"poke outside mock image: {addr:#x}")
        self.mem[off:off + len(data)] = data

    def peek(self, addr, n):
        off = addr - self.base
        if off < 0 or off + n > len(self.mem):
            return bytes(n)
        return bytes(self.mem[off:off + n])

    def place(self, cheat, convention):
        for p in cheat["patches"]:
            addr = self.addr_for(p["offset"], convention)
            self.poke(addr, hx(p["off"]))

    def addr_for(self, offset, convention):
        if convention == "relative":
            return self.base + offset
        if convention == "absolute":
            return offset
        if convention == "absolute_relocated":
            return self.base + (offset - 0x400000)
        raise ValueError(convention)

    def _read_slice(self, addr, length):
        if self.zero_reads:
            return bytes(length)
        off = addr - self.base
        if 0 <= off and off + length <= len(self.mem):
            return bytes(self.mem[off:off + length])
        return bytes(length)

    def _write_slice(self, addr, data):
        off = addr - self.base
        if 0 <= off and off + len(data) <= len(self.mem):
            self.mem[off:off + len(data)] = data
            self.writes.append((addr, bytes(data)))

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
                    procs = [(self.proc_name, self.pid)] + list(self.extra_procs)
                    out = bytearray(struct.pack("<II", srv.STATUS_OK, len(procs)))
                    for name, pid in procs:
                        out.extend(name.encode("ascii").ljust(32, b"\x00"))
                        out.extend(struct.pack("<I", pid))
                    conn.sendall(bytes(out))
                elif cmd == srv.CMD_PROC_INFO:
                    pid = struct.unpack("<I", body)[0]
                    info = bytearray(188)
                    struct.pack_into("<I", info, 0, pid)
                    title = self.title_id if pid == self.pid else "PPSA34502"
                    info[108:108 + len(title)] = title.encode("ascii")
                    conn.sendall(struct.pack("<I", srv.STATUS_OK) + bytes(info))
                elif cmd == srv.CMD_PROC_MAPS:
                    maps = [
                        (self.map_name.encode("ascii"), self.base, self.base + 0x900000, 5),
                        (self.map_name.encode("ascii"), self.base + 0x900000, self.base + self.span, 3),
                    ]
                    for k in range(self.filler_maps):
                        maps.append((b"filler", 0x100000000 + k * 0x4000, 0x100000000 + k * 0x4000 + 0x4000, 1))
                    out = bytearray(struct.pack("<II", srv.STATUS_OK, len(maps)))
                    for nm, st, en, pr in maps:
                        out.extend(nm.ljust(32, b"\x00"))
                        out.extend(struct.pack("<QQ", st, en))
                        out.extend(b"\x00" * 8)
                        out.extend(struct.pack("<H", pr))
                    conn.sendall(bytes(out))
                elif cmd == srv.CMD_PROC_READ:
                    if self.stall:
                        time.sleep(8)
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


def load_published(mock, d01v="relative", death="absolute"):
    for cheat in srv.CHEATS:
        conv = d01v if cheat["source"] == "d01v" else death
        mock.place(cheat, conv)


class TestBO3Trainer(unittest.TestCase):
    def setUp(self):
        self.mock = MockPS5DebugServer(base=0x400000)
        load_published(self.mock)
        self.trainer = srv.BO3Trainer("127.0.0.1", self.mock.port, timeout=1.5)

    def tearDown(self):
        self.trainer.client.close()
        self.mock.close()

    def test_attach_detects_cusa02624_and_both_conventions(self):
        self.assertTrue(self.trainer.attach())
        self.assertEqual(self.trainer.pid, 220)
        self.assertEqual(self.trainer.base, 0x400000)
        self.assertEqual(self.trainer.source_state["d01v"]["convention"], "relative")
        self.assertEqual(self.trainer.source_state["deathrgh"]["convention"], "absolute")
        st = self.trainer.get_status()
        self.assertTrue(st["connected"])
        self.assertEqual(len(st["cheats"]), 10)
        self.assertTrue(all(c["available"] for c in st["cheats"]))

    def test_ignores_other_eboot_title(self):
        self.mock.title_id = "PPSA34502"
        self.assertFalse(self.trainer.attach())
        self.assertIn("not running", self.trainer.last_error)

    def test_reattach_when_pid_and_base_change(self):
        self.assertTrue(self.trainer.attach())
        self.trainer.set_toggle("infinite_health", True)
        self.mock.pid = 221
        self.mock.base = 0x800000
        self.mock.mem = bytearray(self.mock.span)
        load_published(self.mock, d01v="relative", death="absolute_relocated")
        self.assertTrue(self.trainer.attach())
        self.assertEqual(self.trainer.pid, 221)
        self.assertEqual(self.trainer.base, 0x800000)
        self.assertFalse(self.trainer.enabled["infinite_health"])
        self.assertEqual(self.trainer.source_state["d01v"]["convention"], "relative")
        self.assertIn(self.trainer.source_state["deathrgh"]["convention"], ("absolute_relocated",))
        self.trainer.set_toggle("all_client_godmode", True)
        addr = self.mock.addr_for(0xDA1E30, "absolute_relocated")
        self.assertEqual(self.mock.peek(addr, 1), hx("C3"))

    def test_deathrgh_relative_layout_also_detected(self):
        self.mock.mem = bytearray(self.mock.span)
        load_published(self.mock, d01v="relative", death="relative")
        self.assertTrue(self.trainer.attach())
        self.assertEqual(self.trainer.source_state["deathrgh"]["convention"], "relative")
        self.trainer.set_toggle("super_jump", True)
        addr = self.mock.base + 0x16B5FBC
        self.assertEqual(self.mock.peek(addr, 4), hx("00C07944"))
        self.trainer.set_toggle("super_jump", False)
        self.assertEqual(self.mock.peek(addr, 4), hx("00001C42"))

    def test_toggle_on_off_exact_restore(self):
        self.trainer.attach()
        cheat = srv.CHEAT_BY_ID["infinite_health"]
        addr = self.mock.base + 0x9A2F1F
        original = hx(cheat["patches"][0]["off"])
        patched = hx(cheat["patches"][0]["on"])
        self.assertEqual(self.mock.peek(addr, len(original)), original)
        self.trainer.set_toggle("infinite_health", True)
        self.assertEqual(self.mock.peek(addr, len(patched)), patched)
        self.trainer.set_toggle("infinite_health", False)
        self.assertEqual(self.mock.peek(addr, len(original)), original)

    def test_code_cave_on_off_and_order(self):
        self.trainer.attach()
        cave = self.mock.base + 0x151F800
        hook = self.mock.base + 0x1192F75
        cave_off = hx("00000000000000000000000000000000000000000000")
        cave_on = hx("41C6848E8406000063418B848E84060000E96737C7FF")
        hook_off = hx("418B848E84060000")
        hook_on = hx("E986C83800909090")
        self.trainer.set_toggle("grenade_99", True)
        self.assertEqual(self.mock.peek(cave, len(cave_on)), cave_on)
        self.assertEqual(self.mock.peek(hook, len(hook_on)), hook_on)
        written = [addr for addr, _ in self.mock.writes]
        self.assertLess(written.index(cave), written.index(hook))
        self.mock.writes.clear()
        self.trainer.set_toggle("grenade_99", False)
        self.assertEqual(self.mock.peek(cave, len(cave_off)), cave_off)
        self.assertEqual(self.mock.peek(hook, len(hook_off)), hook_off)
        written = [addr for addr, _ in self.mock.writes]
        self.assertLess(written.index(hook), written.index(cave))

    def test_mismatch_refuses_write(self):
        self.trainer.attach()
        addr = self.mock.base + 0x9A2F1F
        self.mock.poke(addr, b"\x11" * 8)
        before = bytes(self.mock.mem)
        with self.assertRaises(srv.PS5DebugError) as ctx:
            self.trainer.set_toggle("infinite_health", True)
        self.assertIn("Refusing to write", str(ctx.exception))
        self.assertEqual(bytes(self.mock.mem), before)

    def test_zero_read_xom_refuses_write(self):
        self.trainer.attach()
        self.mock.zero_reads = True
        before_writes = len(self.mock.writes)
        with self.assertRaises(srv.PS5DebugError) as ctx:
            self.trainer.set_toggle("infinite_ammo", True)
        self.assertIn("zero", str(ctx.exception).lower())
        self.assertEqual(len(self.mock.writes), before_writes)

    def test_off_refuses_if_patched_bytes_changed(self):
        self.trainer.attach()
        self.trainer.set_toggle("infinite_stack_ammo", True)
        addr = self.mock.base + 0x1193AAC
        self.mock.poke(addr, b"\xCC\xCC")
        with self.assertRaises(srv.PS5DebugError) as ctx:
            self.trainer.set_toggle("infinite_stack_ammo", False)
        self.assertIn("Refusing to restore", str(ctx.exception))
        self.assertEqual(self.mock.peek(addr, 2), b"\xCC\xCC")

    def test_shared_ammo_site_kept_until_both_off(self):
        self.trainer.attach()
        addr = self.mock.base + 0x1193E2A
        self.trainer.set_toggle("infinite_ammo", True)
        self.trainer.set_toggle("all_client_infinite_ammo", True)
        self.assertEqual(self.mock.peek(addr, 3), hx("909090"))
        self.trainer.set_toggle("infinite_ammo", False)
        self.assertEqual(self.mock.peek(addr, 3), hx("909090"))
        self.trainer.set_toggle("all_client_infinite_ammo", False)
        self.assertEqual(self.mock.peek(addr, 3), hx("448928"))
        other = self.mock.addr_for(0xDADC88, "absolute")
        self.assertEqual(self.mock.peek(other, 2), hx("8918"))

    def test_reset_all_restores_every_patch(self):
        self.trainer.attach()
        snapshot = bytes(self.mock.mem)
        for cheat in srv.CHEATS:
            self.trainer.set_toggle(cheat["id"], True)
        self.assertNotEqual(bytes(self.mock.mem), snapshot)
        self.trainer.reset_all()
        self.assertEqual(bytes(self.mock.mem), snapshot)
        self.assertFalse(any(self.trainer.enabled.values()))

    def test_ambiguous_convention_refuses(self):
        # Put the same original bytes at both the relative and absolute DeathRGH addresses.
        for cheat in srv.CHEATS:
            if cheat["source"] != "deathrgh":
                continue
            self.mock.place(cheat, "relative")
            self.mock.place(cheat, "absolute")
        self.trainer.rescan()
        self.assertTrue(self.trainer.connected)
        self.assertFalse(self.trainer.source_state["deathrgh"]["ok"])
        before = len(self.mock.writes)
        with self.assertRaises(srv.PS5DebugError):
            self.trainer.set_toggle("fps_counter", True)
        self.assertEqual(len(self.mock.writes), before)
        # d01v table is still usable.
        self.trainer.set_toggle("infinite_health", True)

    def test_http_api(self):
        httpd = srv.http.server.ThreadingHTTPServer(("127.0.0.1", 0), srv.make_handler(self.trainer, "."))
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/api/status")
            res = conn.getresponse()
            body = json.loads(res.read().decode())
            self.assertEqual(res.status, 200)
            self.assertTrue(body["connected"])
            self.assertEqual(len(body["cheats"]), 10)

            conn.request("GET", "/")
            res = conn.getresponse()
            page = res.read().decode()
            self.assertEqual(res.status, 200)
            self.assertIn("BLACK OPS III", page)

            conn.request("POST", "/api/toggle", body=json.dumps({"id": "max_score", "enabled": True}), headers={"Content-Type": "application/json"})
            res = conn.getresponse()
            body = json.loads(res.read().decode())
            self.assertEqual(res.status, 200)
            self.assertTrue(body["status"]["toggles"]["max_score"])

            conn.request("POST", "/api/reset", body=b"{}", headers={"Content-Type": "application/json"})
            res = conn.getresponse()
            body = json.loads(res.read().decode())
            self.assertEqual(res.status, 200)
            self.assertFalse(body["status"]["toggles"]["max_score"])

            conn.request("POST", "/api/rescan", body=b"{}", headers={"Content-Type": "application/json"})
            res = conn.getresponse()
            body = json.loads(res.read().decode())
            self.assertEqual(res.status, 200)
            self.assertTrue(body["ok"])
            conn.close()
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_socket_timeout_recovers(self):
        self.trainer.attach()
        self.mock.stall = True
        started = time.monotonic()
        with self.assertRaises(srv.PS5DebugError):
            self.trainer.client.read_mem(self.trainer.pid, self.mock.base + 0x9A2F1F, 8)
        self.assertLess(time.monotonic() - started, 8)
        self.mock.stall = False
        data = self.trainer.client.read_mem(self.trainer.pid, self.mock.base + 0x9A2F1F, 8)
        self.assertEqual(data, hx("43898435C8020000"))
        self.assertTrue(self.trainer.attach())


    def test_large_map_list_from_ps4_backcompat_is_accepted(self):
        # BO3 on PS5 reports ~28k-44k maps; the old 8192 cap rejected them as "Bad map count".
        self.mock.filler_maps = 44453
        maps = self.trainer.client.get_maps(self.mock.pid)
        self.assertEqual(len(maps), 44455)
        self.assertEqual(maps[0]["name"], "executable")
        self.assertTrue(self.trainer.attach())
        self.assertEqual(self.trainer.base, 0x400000)
        self.assertIsNone(self.trainer.last_error)

    def test_absurd_map_count_is_still_rejected(self):
        self.mock.filler_maps = srv.MAX_MAP_COUNT + 1
        with self.assertRaises(srv.PS5DebugError) as ctx:
            self.trainer.client.get_maps(self.mock.pid)
        self.assertIn("Bad map count", str(ctx.exception))

    def _place_scoreboard(self, entries):
        # entries: list of (name, points) in slot order
        for i, (name, points) in enumerate(entries):
            name_addr = self.mock.base + srv.SCOREBOARD_NAME_OFF + i * srv.SCOREBOARD_STRIDE
            self.mock.poke(name_addr, name.encode("ascii") + b"\x00")
            self.mock.poke(name_addr + srv.SCOREBOARD_SCORE_DELTA, struct.pack("<i", points))

    def _ensure_scoreboard_span(self):
        need = srv.SCOREBOARD_NAME_OFF + srv.SCOREBOARD_SLOTS * srv.SCOREBOARD_STRIDE + 0x40
        if self.mock.span < need:
            self.mock.span = need
            self.mock.mem = bytearray(self.mock.span)
            load_published(self.mock)

    def test_status_reads_local_player_even_when_scoreboard_is_sorted(self):
        self._ensure_scoreboard_span()
        self._place_scoreboard([
            ("Player2", 54910),
            ("Player1", 36080),
            ("Player3", 27580),
        ])
        st = self.trainer.get_status()
        self.assertTrue(st["connected"])
        self.assertTrue(st["player"]["available"])
        self.assertEqual(st["player"]["name"], "Player1")
        self.assertEqual(st["player"]["points"], 36080)
        self.assertEqual(st["player"]["slot"], 1)
        self.assertFalse(st["toggles"]["grenade_99"])

    def test_set_points_patches_max_score_immediate_and_restores(self):
        self._ensure_scoreboard_span()
        self._place_scoreboard([("Player1", 36080)])
        self.trainer.attach()
        srv.POINTS_APPLY_WAIT = 0.01
        cave = self.mock.base + 0x151F820
        hook = self.mock.base + 0x97EF22
        cave_off = self.mock.peek(cave, 15)
        hook_off = self.mock.peek(hook, 6)
        result = self.trainer.set_points(123456)
        self.assertEqual(result["target"], 123456)
        self.assertFalse(result["applied"])
        self.assertTrue(result["pending"])
        self.assertIn("Armed for 123456", result["message"])
        self.assertIsNotNone(self.trainer._pending_points)
        custom_live = self.mock.peek(cave, len(cave_off))
        self.assertEqual(custom_live[1:5], struct.pack("<i", 123456))
        self.assertEqual(self.mock.peek(hook, 6), hx(srv.CHEAT_BY_ID["max_score"]["patches"][1]["on"]))
        self.trainer.reset_all()
        self.assertIsNone(self.trainer._pending_points)
        self.assertEqual(self.mock.peek(cave, len(cave_off)), cave_off)
        self.assertEqual(self.mock.peek(hook, 6), hook_off)
        custom = [data for addr, data in self.mock.writes if addr == cave and data[:1] == b"\xB8"]
        self.assertTrue(custom)
        self.assertEqual(custom[0][1:5], struct.pack("<i", 123456))
        self.assertEqual(hx(srv.CHEAT_BY_ID["grenade_99"]["patches"][0]["off"]), self.mock.peek(self.mock.base + 0x151F800, 22))

    def test_set_points_clamps_and_add_points_uses_live_score(self):
        self._ensure_scoreboard_span()
        self._place_scoreboard([("Player2", 10), ("Player1", 5000)])
        srv.POINTS_APPLY_WAIT = 0.01
        result = self.trainer.set_points(5000)
        self.assertTrue(result["applied"])
        self.assertTrue(result.get("unchanged"))
        result = self.trainer.set_points(20000000)
        self.assertEqual(result["target"], 9999999)
        result = self.trainer.add_points(10000)
        self.assertEqual(result["target"], 15000)
        result = self.trainer.set_points(-50)
        self.assertEqual(result["target"], 0)

    def test_points_api_and_reset_restores_custom_cave(self):
        self._ensure_scoreboard_span()
        self._place_scoreboard([("Player1", 36080)])
        srv.POINTS_APPLY_WAIT = 0.01
        httpd = srv.http.server.ThreadingHTTPServer(("127.0.0.1", 0), srv.make_handler(self.trainer, "."))
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=5)
            conn.request("GET", "/api/status")
            res = conn.getresponse()
            body = json.loads(res.read().decode())
            self.assertEqual(body["player"]["name"], "Player1")
            self.assertEqual(body["player"]["points"], 36080)
            conn.request("POST", "/api/points/set", body=json.dumps({"value": 77777}), headers={"Content-Type": "application/json"})
            res = conn.getresponse()
            body = json.loads(res.read().decode())
            self.assertEqual(res.status, 200)
            self.assertEqual(body["result"]["target"], 77777)
            cave = self.mock.base + 0x151F820
            hook = self.mock.base + 0x97EF22
            # Simulate a leftover custom points patch, then Reset All.
            custom = bytearray(hx(srv.CHEAT_BY_ID["max_score"]["patches"][0]["on"]))
            custom[1:5] = struct.pack("<i", 424242)
            self.mock.poke(cave, bytes(custom))
            self.mock.poke(hook, hx(srv.CHEAT_BY_ID["max_score"]["patches"][1]["on"]))
            conn.request("POST", "/api/reset", body=b"{}", headers={"Content-Type": "application/json"})
            res = conn.getresponse()
            body = json.loads(res.read().decode())
            self.assertTrue(body["ok"])
            off = hx(srv.CHEAT_BY_ID["max_score"]["patches"][0]["off"])
            self.assertEqual(self.mock.peek(cave, len(off)), off)
            self.assertEqual(self.mock.peek(hook, 6), hx(srv.CHEAT_BY_ID["max_score"]["patches"][1]["off"]))
            conn.close()
        finally:
            httpd.shutdown()
            httpd.server_close()


    def test_scoreboard_is_read_in_one_block(self):
        self._ensure_scoreboard_span()
        self._place_scoreboard([
            ("Player2", 54910),
            ("Player1", 36080),
        ])
        self.trainer.attach()
        reads = []
        orig = self.trainer.client.read_mem
        def wrapped(pid, addr, length):
            reads.append((addr, length))
            return orig(pid, addr, length)
        self.trainer.client.read_mem = wrapped
        player = self.trainer.read_player()
        self.assertTrue(player["available"])
        self.assertEqual(player["points"], 36080)
        block = self.mock.base + srv.SCOREBOARD_NAME_OFF
        scoreboard_reads = [r for r in reads if r[0] == block]
        self.assertEqual(len(scoreboard_reads), 1)
        self.assertEqual(scoreboard_reads[0][1], srv.SCOREBOARD_SLOTS * srv.SCOREBOARD_STRIDE)

    def test_pending_points_auto_restore_when_score_matches(self):
        self._ensure_scoreboard_span()
        self._place_scoreboard([("Player1", 36080)])
        srv.POINTS_APPLY_WAIT = 0.01
        result = self.trainer.set_points(88888)
        self.assertTrue(result["pending"])
        cave = self.mock.base + 0x151F820
        hook = self.mock.base + 0x97EF22
        name_addr = self.mock.base + srv.SCOREBOARD_NAME_OFF
        self.mock.poke(name_addr + srv.SCOREBOARD_SCORE_DELTA, struct.pack("<i", 88888))
        st = self.trainer.get_status()
        self.assertEqual(st["player"]["points"], 88888)
        self.assertIsNone(self.trainer._pending_points)
        off = hx(srv.CHEAT_BY_ID["max_score"]["patches"][0]["off"])
        self.assertEqual(self.mock.peek(cave, len(off)), off)
        self.assertEqual(self.mock.peek(hook, 6), hx(srv.CHEAT_BY_ID["max_score"]["patches"][1]["off"]))

    def test_pending_points_timeout_restores(self):
        self._ensure_scoreboard_span()
        self._place_scoreboard([("Player1", 36080)])
        srv.POINTS_APPLY_WAIT = 0.01
        result = self.trainer.set_points(77777)
        self.assertTrue(result["pending"])
        self.trainer._pending_points["armed_at"] = time.monotonic() - (srv.POINTS_PENDING_TIMEOUT + 1)
        self.trainer.get_status()
        self.assertIsNone(self.trainer._pending_points)
        cave = self.mock.base + 0x151F820
        hook = self.mock.base + 0x97EF22
        off = hx(srv.CHEAT_BY_ID["max_score"]["patches"][0]["off"])
        self.assertEqual(self.mock.peek(cave, len(off)), off)
        self.assertEqual(self.mock.peek(hook, 6), hx(srv.CHEAT_BY_ID["max_score"]["patches"][1]["off"]))

    def test_read_reconnects_once_after_socket_error(self):
        self.trainer.attach()
        calls = {"n": 0}
        orig = self.trainer.client._read_mem_once
        def flaky(pid, addr, length):
            calls["n"] += 1
            if calls["n"] == 1:
                raise srv.PS5DebugError("Connection closed by ps5debug-NG")
            return orig(pid, addr, length)
        self.trainer.client._read_mem_once = flaky
        data = self.trainer.client.read_mem(self.trainer.pid, self.mock.base + 0x9A2F1F, 8)
        self.assertEqual(data, hx("43898435C8020000"))
        self.assertEqual(calls["n"], 2)

    # ---------- lobby / match-exit auto reset ----------
    def _enter_match(self):
        self._ensure_scoreboard_span()
        self._place_scoreboard([("Player2", 500), ("Player1", 1500)])

    def _leave_match(self):
        for i in range(srv.SCOREBOARD_SLOTS):
            name_addr = self.mock.base + srv.SCOREBOARD_NAME_OFF + i * srv.SCOREBOARD_STRIDE
            self.mock.poke(name_addr, b"\x00" * 24)

    def test_auto_reset_when_leaving_match(self):
        self._enter_match()
        st = self.trainer.get_status()
        self.assertTrue(st["player"]["available"])
        self.assertEqual(st["autoResetCount"], 0)
        self.trainer.set_toggle("infinite_ammo", True)
        self.trainer.get_status()
        self._leave_match()
        st = self.trainer.get_status()
        self.assertEqual(st["autoResetCount"], 0)
        self.assertTrue(st["toggles"]["infinite_ammo"])
        st = self.trainer.get_status()
        self.assertEqual(st["autoResetCount"], 1)
        self.assertEqual(st["lastAutoReset"], "Left match — toggles reset")
        self.assertFalse(any(st["toggles"].values()))
        self.trainer.get_status()
        self.trainer.get_status()
        self.assertEqual(self.trainer.get_status()["autoResetCount"], 1)

    def test_auto_reset_restores_pending_points(self):
        self._enter_match()
        self.trainer.get_status()
        self.trainer.set_points(50000)
        self.trainer.get_status()
        self._leave_match()
        self.trainer.get_status()
        st = self.trainer.get_status()
        self.assertIsNone(self.trainer._pending_points)
        self.assertGreaterEqual(st["autoResetCount"], 1)

    def test_auto_reset_ignores_single_transient_miss(self):
        self._enter_match()
        self.trainer.get_status()
        self.trainer.set_toggle("infinite_ammo", True)
        self.trainer.get_status()
        self._leave_match()
        self.trainer.get_status()
        self._enter_match()
        st = self.trainer.get_status()
        self.assertTrue(st["toggles"]["infinite_ammo"])
        self.assertEqual(st["autoResetCount"], 0)

    def test_auto_reset_not_triggered_while_in_lobby(self):
        self._ensure_scoreboard_span()
        self._leave_match()
        self.trainer.get_status()
        self.trainer.get_status()
        self.trainer.set_toggle("infinite_ammo", True)
        for _ in range(4):
            st = self.trainer.get_status()
        self.assertTrue(st["toggles"]["infinite_ammo"])
        self.assertEqual(st["autoResetCount"], 0)

    def test_auto_reset_on_disconnect_or_pid_change(self):
        self._enter_match()
        self.trainer.get_status()
        self.trainer.set_toggle("infinite_ammo", True)
        self.trainer.get_status()
        old_pid = self.trainer.pid
        self.mock.pid = old_pid + 3
        st = self.trainer.get_status()
        self.assertEqual(st["pid"], old_pid + 3)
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
