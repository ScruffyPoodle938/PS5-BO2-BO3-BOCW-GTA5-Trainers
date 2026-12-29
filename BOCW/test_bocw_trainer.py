"""Unit tests for the Black Ops Cold War Zombies trainer, against a mock ps5debug-NG server."""
import json
import os
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bocw_trainer_server as S  # noqa: E402

MAGIC = 0xFFAABBCC
BASE = 0x400000


def swap(x):
    return ((x >> 1) & 0x55555555) | ((x << 1) & 0xAAAAAAAA)


class Region:
    def __init__(self, name, start, size, prot):
        self.name, self.start, self.end, self.prot = name, start, start + size, prot
        self.data = bytearray(size)


class MockPS5:
    def __init__(self, title="PPSA02050"):
        self.regions = []
        self.procs = [("SceShellCore", 40), ("eboot.bin", 211), ("SceShellUI", 77)]
        self.title = title
        self.writes = []
        self.open_clients = 0
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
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
        self.open_clients += 1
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
                    c.sendall(struct.pack("<I40s64s16s64s", pid, b"eboot.bin", b"/app0/eboot.bin", self.title.encode(), b"EP0000"))
                elif cmd == 0xBDAA0004:
                    self.st(c, 0x40000000)
                    c.sendall(struct.pack("<I", len(self.regions)))
                    for r in self.regions:
                        c.sendall(struct.pack("<32sQQQH", r.name.encode(), r.start, r.end, 0, r.prot))
                elif cmd == 0xBDAA0002:
                    pid, addr, n = struct.unpack("<IQI", body)
                    self.st(c, 0x40000000)
                    r = self.find(addr, n)
                    c.sendall(b"\x00" * n if r is None else bytes(r.data[addr - r.start: addr - r.start + n]))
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
            self.open_clients -= 1
            c.close()


DATA_START = BASE + 0xB000000
DATA_SIZE = 0xC00000


class Base(unittest.TestCase):
    title = "PPSA02050"

    def setUp(self):
        self.mock = MockPS5(self.title)
        self.mock.add("executable", BASE, 0x100000, 5)
        self.data = self.mock.add("eboot.bin", DATA_START, DATA_SIZE, 3)
        self.tmp = tempfile.mkdtemp()
        self.spots = os.path.join(self.tmp, "saved_teleports.json")
        self.ent0 = BASE + S.OFF_G_ENTITIES
        self.cli = BASE + S.OFF_G_CLIENTS
        self.setup_world()
        self.t = S.Trainer(saved_path=self.spots, start_loop=False)

    def tearDown(self):
        try:
            self.t.disconnect()
        except Exception:
            pass
        self.mock.close()
        for f in os.listdir(self.tmp):
            os.remove(os.path.join(self.tmp, f))
        os.rmdir(self.tmp)

    def ent(self, i):
        return self.ent0 + i * S.ENT_STRIDE

    def set_ent(self, i, health=None, max_health=None, client=None, coords=None):
        a = self.ent(i)
        if health is not None:
            self.mock.poke(a + S.ENT_HEALTH, struct.pack("<i", health))
        if max_health is not None:
            self.mock.poke(a + S.ENT_MAX_HEALTH, struct.pack("<i", max_health))
        if client is not None:
            self.mock.poke(a + S.ENT_CLIENT, struct.pack("<Q", client))
        if coords is not None:
            self.mock.poke(a + S.ENT_COORDS, struct.pack("<fff", *coords))

    def ent_health(self, i):
        return struct.unpack("<i", self.mock.peek(self.ent(i) + S.ENT_HEALTH, 4))[0]

    def cli_i32(self, off):
        return struct.unpack("<i", self.mock.peek(self.cli + off, 4))[0]

    def setup_world(self):
        self.set_ent(0, health=150, max_health=150, client=self.cli, coords=(100.5, -200.25, 32.0))
        self.mock.poke(self.cli + S.CLI_GOD, b"\x20")
        self.mock.poke(self.cli + S.CLI_NAME, b"Player1\x00")
        self.mock.poke(self.cli + S.CLI_RUN_SPEED, struct.pack("<f", 1.0))
        self.mock.poke(self.cli + S.CLI_POINTS, struct.pack("<i", 2265))
        for off, val in ((0x1364, 8), (0x136C, 32), (0x1374, 0), (0x1378, 43), (0x13E4, 2)):
            self.mock.poke(self.cli + off, struct.pack("<i", val))
        # player slots 1..3 with client pointers, like co-op slots
        for i in (1, 2, 3):
            self.set_ent(i, health=150, max_health=150, client=self.cli + i * S.CLI_STRIDE)
        # zombies
        self.set_ent(4, health=150, max_health=150, client=0)
        self.set_ent(5, health=1200, max_health=1200, client=0)
        self.set_ent(6, health=1, max_health=150, client=0)       # already 1
        self.set_ent(7, health=0, max_health=150, client=0)       # dead
        self.set_ent(8, health=300, max_health=0, client=0)       # no max health
        self.set_ent(9, health=300, max_health=300, client=0x12345678)  # has client ptr
        self.set_ent(10, health=999999, max_health=999999, client=0)    # insane health
        self.set_ent(96, health=500, max_health=500, client=0)
        self.set_ent(97, health=500, max_health=500, client=0)    # beyond scan range

    def connect(self):
        return self.t.connect("127.0.0.1", self.mock.port)


class TestConnection(Base):
    def test_connect_reads_player(self):
        r = self.connect()
        self.assertEqual(r["pid"], 211)
        self.assertEqual(r["titleId"], "PPSA02050")
        self.assertEqual(r["ebootBase"], "0x%X" % BASE)
        p = self.t.read_player()
        self.assertEqual(p["name"], "Player1")
        self.assertEqual((p["health"], p["maxHealth"]), (150, 150))
        self.assertEqual(p["points"], 2265)
        self.assertAlmostEqual(p["runSpeed"], 1.0)
        self.assertEqual(p["pos"], [100.5, -200.25, 32.0])
        self.assertEqual(p["godByte"], "0x20")
        self.assertFalse(p["godOn"])
        self.assertEqual(p["ammo"], {"clip1": 8, "reserve1": 32, "reserve2": 0, "clip2": 43, "equipment": 2})
        self.assertEqual(p["clientSource"], "live pointer")
        self.assertEqual(self.mock.writes, [])

    def test_client_fallback_when_pointer_invalid(self):
        self.set_ent(0, client=0)
        self.connect()
        p = self.t.read_player()
        self.assertEqual(p["client"], "0x%X" % self.cli)
        self.assertEqual(p["clientSource"], "eboot + 0xB7EBB60")
        self.assertEqual(p["points"], 2265)

    def test_disconnect_closes_socket_and_stops_toggles(self):
        self.connect()
        self.t.god(True)
        self.t.set_ammo(True)
        self.t.set_oneshot(True)
        self.t.set_speed(2.0)
        time.sleep(0.1)
        self.assertGreater(self.mock.open_clients, 0)
        r = self.t.disconnect()
        self.assertTrue(r["socketClosed"])
        self.assertFalse(self.t.client.connected)
        self.assertFalse(any(self.t.toggles.values()))
        deadline = time.time() + 2
        while self.mock.open_clients and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(self.mock.open_clients, 0)
        with self.assertRaises(S.TrainerError):
            self.t.read_player()

    def test_disconnect_restores_god_and_speed(self):
        self.connect()
        self.t.god(True)
        self.t.set_speed(3.0)
        self.assertEqual(self.mock.peek(self.cli + S.CLI_GOD, 1)[0], 0xA0)
        r = self.t.disconnect()
        self.assertEqual(self.mock.peek(self.cli + S.CLI_GOD, 1)[0], 0x20)
        self.assertAlmostEqual(struct.unpack("<f", self.mock.peek(self.cli + S.CLI_RUN_SPEED, 4))[0], 1.0)
        self.assertIn("God Mode", r["restored"])
        self.assertIn("Run Speed 1.0", r["restored"])

    def test_disconnect_without_changes_writes_nothing(self):
        self.connect()
        self.t.disconnect()
        self.assertEqual(self.mock.writes, [])

    def test_actions_require_connection(self):
        for fn in (lambda: self.t.heal(), lambda: self.t.god(True), lambda: self.t.set_points(5),
                   lambda: self.t.teleport(1, 2, 3), lambda: self.t.read_player()):
            with self.assertRaises(S.TrainerError):
                fn()


class TestWrongGame(Base):
    title = "PPSA01721"

    def test_refuses_other_title(self):
        with self.assertRaises(S.TrainerError) as cm:
            self.connect()
        self.assertIn("PPSA02050", str(cm.exception))
        self.assertFalse(self.t.client.connected)
        self.assertEqual(self.mock.writes, [])


class TestGodAndHealth(Base):
    def test_god_sets_and_clears_bit_preserving_others(self):
        self.connect()
        r = self.t.god(True)
        self.assertEqual(r["godByte"], "0xA0")
        self.assertEqual(self.mock.peek(self.cli + S.CLI_GOD, 1)[0], 0xA0)
        self.assertTrue(self.t.state()["player"]["godOn"])
        r = self.t.god(False)
        self.assertEqual(r["godByte"], "0x20")
        self.assertEqual(self.mock.peek(self.cli + S.CLI_GOD, 1)[0], 0x20)

    def test_god_preserves_extra_bits(self):
        self.mock.poke(self.cli + S.CLI_GOD, b"\x25")
        self.connect()
        self.t.god(True)
        self.assertEqual(self.mock.peek(self.cli + S.CLI_GOD, 1)[0], 0xA5)
        self.t.god(False)
        self.assertEqual(self.mock.peek(self.cli + S.CLI_GOD, 1)[0], 0x25)

    def test_god_loop_reapplies(self):
        self.connect()
        self.t.god(True)
        self.mock.poke(self.cli + S.CLI_GOD, b"\x20")
        self.set_ent(0, health=40)
        self.t.tick()
        self.assertEqual(self.mock.peek(self.cli + S.CLI_GOD, 1)[0], 0xA0)
        self.assertEqual(self.ent_health(0), 150)

    def test_full_heal(self):
        self.connect()
        self.set_ent(0, health=35)
        r = self.t.heal()
        self.assertEqual(r["health"], 150)
        self.assertEqual(self.ent_health(0), 150)

    def test_heal_refuses_invalid_max(self):
        self.connect()
        self.set_ent(0, health=35, max_health=0)
        with self.assertRaises(S.TrainerError):
            self.t.heal()
        self.assertEqual(self.ent_health(0), 35)

    def test_infinite_health_lock(self):
        self.connect()
        self.t.infinite_health(True)
        self.set_ent(0, health=10)
        self.t.tick()
        self.assertEqual(self.ent_health(0), 150)
        self.assertEqual(self.mock.peek(self.cli + S.CLI_GOD, 1)[0], 0x20)  # god bit untouched
        self.t.infinite_health(False)
        self.set_ent(0, health=10)
        self.t.tick()
        self.assertEqual(self.ent_health(0), 10)


class TestSpeed(Base):
    def test_speed_presets(self):
        self.connect()
        for v in (1.5, 2.0, 3.0, 1.0):
            r = self.t.set_speed(v)
            self.assertAlmostEqual(r["runSpeed"], v, places=3)
            self.assertAlmostEqual(struct.unpack("<f", self.mock.peek(self.cli + S.CLI_RUN_SPEED, 4))[0], v, places=3)

    def test_speed_rejects_out_of_range(self):
        self.connect()
        for v in (0, -1, 50, float("nan")):
            with self.assertRaises(S.TrainerError):
                self.t.set_speed(v)
        self.assertEqual(self.mock.writes, [])

    def test_speed_held_by_loop_until_reset(self):
        self.connect()
        self.t.set_speed(2.0)
        self.mock.poke(self.cli + S.CLI_RUN_SPEED, struct.pack("<f", 1.0))
        self.t.tick()
        self.assertAlmostEqual(struct.unpack("<f", self.mock.peek(self.cli + S.CLI_RUN_SPEED, 4))[0], 2.0)
        self.t.set_speed(1.0)
        self.t.disconnect()
        self.assertAlmostEqual(struct.unpack("<f", self.mock.peek(self.cli + S.CLI_RUN_SPEED, 4))[0], 1.0)


class TestAmmo(Base):
    def test_infinite_ammo_tops_up_nonzero_only(self):
        self.connect()
        self.t.set_ammo(True)
        self.assertEqual(self.cli_i32(0x1364), 99)
        self.assertEqual(self.cli_i32(0x136C), 999)
        self.assertEqual(self.cli_i32(0x1374), 0)   # empty slot untouched
        self.assertEqual(self.cli_i32(0x1378), 99)
        self.assertEqual(self.cli_i32(0x13E4), 99)

    def test_ammo_loop_and_off(self):
        self.connect()
        self.t.set_ammo(True)
        self.mock.poke(self.cli + 0x1378, struct.pack("<i", 40))
        self.mock.poke(self.cli + 0x1374, struct.pack("<i", 12))  # slot becomes active
        self.t.tick()
        self.assertEqual(self.cli_i32(0x1378), 99)
        self.assertEqual(self.cli_i32(0x1374), 999)
        self.t.set_ammo(False)
        self.mock.poke(self.cli + 0x1378, struct.pack("<i", 40))
        self.t.tick()
        self.assertEqual(self.cli_i32(0x1378), 40)

    def test_ammo_ignores_negative_garbage(self):
        self.connect()
        self.mock.poke(self.cli + 0x1364, struct.pack("<i", -5))
        self.t.set_ammo(True)
        self.assertEqual(self.cli_i32(0x1364), -5)


class TestPoints(Base):
    def test_add_points(self):
        self.connect()
        self.assertEqual(self.t.add_points(10000)["points"], 12265)
        self.assertEqual(self.t.add_points(50000)["points"], 62265)
        self.assertEqual(self.t.add_points(100000)["points"], 162265)
        self.assertEqual(self.cli_i32(S.CLI_POINTS), 162265)

    def test_add_points_clamped(self):
        self.connect()
        self.t.set_points(9950000)
        self.assertEqual(self.t.add_points(100000)["points"], 9999999)

    def test_set_points(self):
        self.connect()
        self.assertEqual(self.t.set_points(0)["points"], 0)
        self.assertEqual(self.t.set_points(9999999)["points"], 9999999)
        for v in (-1, 10000000):
            with self.assertRaises(S.TrainerError):
                self.t.set_points(v)


class TestOneShot(Base):
    def test_oneshot_skips_player_slots(self):
        self.connect()
        r = self.t.set_oneshot(True)
        self.assertEqual(r["touched"], 3)  # 4, 5, 96
        for i in (0, 1, 2, 3):
            self.assertEqual(self.ent_health(i), 150, "player slot %d changed" % i)
        self.assertEqual(self.ent_health(4), 1)
        self.assertEqual(self.ent_health(5), 1)
        self.assertEqual(self.ent_health(96), 1)
        self.assertEqual(self.ent_health(6), 1)
        self.assertEqual(self.ent_health(7), 0)
        self.assertEqual(self.ent_health(8), 300)
        self.assertEqual(self.ent_health(9), 300)
        self.assertEqual(self.ent_health(10), 999999)
        self.assertEqual(self.ent_health(97), 500)
        written = {w[0] for w in self.mock.writes}
        for i in (0, 1, 2, 3):
            self.assertNotIn(self.ent(i) + S.ENT_HEALTH, written)

    def test_oneshot_loop_and_off(self):
        self.connect()
        self.t.set_oneshot(True)
        self.set_ent(4, health=150)
        self.t.tick()
        self.assertEqual(self.ent_health(4), 1)
        self.t.set_oneshot(False)
        self.set_ent(4, health=150)
        self.t.tick()
        self.assertEqual(self.ent_health(4), 150)


class TestTeleport(Base):
    def test_teleport(self):
        self.connect()
        r = self.t.teleport(10, 20.5, -3)
        self.assertEqual(r["from"], [100.5, -200.25, 32.0])
        self.assertEqual([round(v, 2) for v in self.t.position()], [10.0, 20.5, -3.0])

    def test_teleport_rejects_bad_coords(self):
        self.connect()
        for c in ((float("nan"), 0, 0), (1e9, 0, 0), ("a", 0, 0), (None, 1, 2)):
            with self.assertRaises(S.TrainerError):
                self.t.teleport(*c)
        self.assertEqual(self.mock.writes, [])

    def test_saved_spots(self):
        self.connect()
        self.assertEqual(self.t.list_spots()["spots"], [])
        r = self.t.save_spot("Spawn")
        self.assertEqual(r["spots"][0]["name"], "Spawn")
        self.t.teleport(1, 2, 3)
        self.t.save_spot("Power")
        self.assertEqual(len(self.t.save_spot("Power")["spots"]), 2)  # overwrite same name
        names = [s["name"] for s in self.t.list_spots()["spots"]]
        self.assertEqual(sorted(names), ["Power", "Spawn"])
        with open(self.spots, encoding="utf-8") as f:
            self.assertEqual(len(json.load(f)), 2)
        self.t.go_spot("Spawn")
        self.assertEqual([round(v, 2) for v in self.t.position()], [100.5, -200.25, 32.0])
        self.t.go_spot("Power")
        self.assertEqual([round(v, 2) for v in self.t.position()], [1.0, 2.0, 3.0])
        with self.assertRaises(S.TrainerError):
            self.t.go_spot("Nope")
        with self.assertRaises(S.TrainerError):
            self.t.save_spot("   ")
        r = self.t.delete_spot("Spawn")
        self.assertEqual([s["name"] for s in r["spots"]], ["Power"])
        with self.assertRaises(S.TrainerError):
            self.t.delete_spot("Spawn")
        self.assertFalse(os.path.exists(self.spots + ".tmp"))


class TestHTTP(Base):
    def test_http_routes_and_page(self):
        old = S.TRAINER
        S.TRAINER = self.t
        srv = S.ThreadingHTTPServer(("127.0.0.1", 0), S.Handler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            page = urllib.request.urlopen("http://127.0.0.1:%d/" % port).read().decode("utf-8")
            self.assertIn("Always click Disconnect and close this trainer before closing or switching games", page)
            self.assertIn("One-Shot Zombies", page)

            def post(path, body=None):
                req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path),
                                             data=json.dumps(body or {}).encode(), method="POST")
                try:
                    return json.loads(urllib.request.urlopen(req).read())
                except urllib.error.HTTPError as e:
                    return json.loads(e.read())

            self.assertTrue(post("/api/connect", {"ip": "127.0.0.1", "port": self.mock.port})["ok"])
            st = json.loads(urllib.request.urlopen("http://127.0.0.1:%d/api/state" % port).read())
            self.assertTrue(st["connected"])
            self.assertEqual(st["player"]["name"], "Player1")
            self.assertTrue(post("/api/god", {"on": True})["ok"])
            self.assertTrue(post("/api/points/add", {"amount": 10000})["ok"])
            self.assertEqual(self.cli_i32(S.CLI_POINTS), 12265)
            bad = post("/api/points/set", {"value": -5})
            self.assertFalse(bad["ok"])
            self.assertTrue(post("/api/speed", {"value": 1.5})["ok"])
            self.assertTrue(post("/api/teleports/save", {"name": "A"})["ok"])
            self.assertEqual(len(post("/api/teleports/list")["result"]["spots"]), 1)
            self.assertFalse(post("/api/nope")["ok"] if "ok" in post("/api/nope") else False)
            r = post("/api/disconnect")
            self.assertTrue(r["ok"])
            self.assertTrue(r["result"]["socketClosed"])
            self.assertEqual(self.mock.peek(self.cli + S.CLI_GOD, 1)[0], 0x20)
        finally:
            srv.shutdown()
            srv.server_close()
            S.TRAINER = old


if __name__ == "__main__":
    unittest.main()


class TestAutoResetOnMatchExit(Base):
    def leave(self):
        self.set_ent(0, health=0)

    def enter(self):
        self.set_ent(0, health=150)

    def test_status_reports_auto_reset_fields(self):
        self.connect()
        st = self.t.state()
        self.assertTrue(st["inMatch"])
        self.assertEqual(st["autoResetCount"], 0)
        self.assertIsNone(st["lastAutoReset"])

    def test_leaving_match_resets_active_toggles(self):
        self.connect()
        self.t.state()
        self.t.god(True)
        self.t.set_ammo(True)
        self.t.set_speed(2.0)
        self.assertTrue(self.t.state()["inMatch"])
        self.leave()
        st = self.t.state()
        self.assertEqual(st["autoResetCount"], 0)
        self.assertTrue(any(self.t.toggles.values()))
        st = self.t.state()
        self.assertEqual(st["autoResetCount"], 1)
        self.assertEqual(st["lastAutoReset"], "Left match — toggles reset")
        self.assertFalse(any(st["toggles"].values()))
        self.assertEqual(self.mock.peek(self.cli + S.CLI_GOD, 1)[0] & S.GOD_BIT, 0)
        self.assertAlmostEqual(struct.unpack("<f", self.mock.peek(self.cli + S.CLI_RUN_SPEED, 4))[0], 1.0)
        # staying in the lobby does not reset again
        self.t.state()
        self.t.state()
        self.assertEqual(self.t.state()["autoResetCount"], 1)

    def test_single_transient_miss_does_not_reset(self):
        self.connect()
        self.t.state()
        self.t.set_ammo(True)
        self.t.state()
        self.leave()
        self.t.state()
        self.enter()
        st = self.t.state()
        self.assertTrue(st["toggles"]["ammo"])
        self.assertEqual(st["autoResetCount"], 0)
        self.t.state()
        self.assertTrue(self.t.toggles["ammo"])

    def test_staying_in_lobby_does_not_reset(self):
        self.connect()
        self.leave()
        self.t.state()
        self.t.state()
        # toggles switched on while in the lobby are left alone
        self.t.set_ammo(True)
        for _ in range(4):
            st = self.t.state()
        self.assertTrue(st["toggles"]["ammo"])
        self.assertEqual(st["autoResetCount"], 0)

    def test_disconnect_resets_toggle_state(self):
        self.connect()
        self.t.state()
        self.t.set_ammo(True)
        self.t.disconnect()
        st = self.t.state()
        self.assertFalse(any(st["toggles"].values()))
        self.assertFalse(self.t._was_in_match)
        self.assertEqual(self.t._out_of_match_misses, 0)

    def test_pid_change_resets_toggle_state(self):
        self.connect()
        self.t.state()
        self.t.set_ammo(True)
        self.t.state()
        self.t.pid = self.t.pid + 5
        st = self.t.state()
        self.assertFalse(any(st["toggles"].values()))
        self.assertEqual(st["autoResetCount"], 0)
