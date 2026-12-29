import json, os, struct, sys, threading, time, urllib.request
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
import trainer_server as ts
from mock_ps5debug import MockPS5

results = []
def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + ("  " + str(detail) if detail else ""))

mock = MockPS5()
# execute-only .text (XOM): prot 4
text = mock.add("eboot.bin", 0x400000, 0x200000, 4)
# RW data
data = mock.add("eboot.bin", 0x2000000, 0x100000, 3)
# playerRoot slot at eboot base + 0x56BEFA8 (base is the first executable map, 0x400000)
root = mock.add("eboot.bin", 0x400000 + 0x56BEFA8, 0x1000, 3)
cashmap = mock.add("eboot.bin", 0x400000 + 0x41A04C0, 0x1000, 3)
# read-only data
ro = mock.add("rodata", 0x3000000, 0x10000, 1)
# RW heap
heap = mock.add("heap", 0x200000000, 0x600000, 3)
statsmap = mock.add("", 0x210000000, 0x20000, 3)
# sigtramp XOM alias
sig = mock.add("sigtramp", 0x800000000, 0x4000, 4)

HEAP = 0x200000000
PED = HEAP + 0x12340
NAV = HEAP + 0x400000
INFO = HEAP + 0x410000
WEAP = HEAP + 0x420000
VEH = HEAP + 0x300000
VNAV = HEAP + 0x430000
MONEY = HEAP + 0x500100
WANTED = INFO + 0x8A4
WANTED_DISPLAY = INFO + 0x8A8
WANTED_FLAG = INFO + 0x8A0
WORLD = HEAP + 0x20000

def put(a, fmt, *v): mock.poke(a, struct.pack(fmt, *v))

# decoy: max health 200 but no valid pointers
put(HEAP + 0x8000 + 0x254, "<f", 200.0)
put(HEAP + 0x8000 + 0x250, "<f", 150.0)
# decoy in read-only region must never be read as candidate... it is not RW so skipped
put(0x3000000 + 0x254, "<f", 200.0)

put(PED + 0x250, "<f", 175.0)
put(PED + 0x254, "<f", 238.0)
put(PED + 0x158, "<I", 0x20)
put(PED + 0x1088, "<Q", INFO)
put(PED + 0x1090, "<Q", WEAP)
put(PED + 0x30, "<Q", NAV)
put(PED + 0x90, "<fff", -200.0, -800.0, 31.0)
put(NAV + 0x50, "<fff", -200.0, -800.0, 31.0)
put(INFO + 0xD10, "<f", 1.0)
put(WANTED_FLAG, "<i", 1)
put(WANTED, "<i", 2)          # stored value is stars + 1; this is 1 star
put(WANTED_DISPLAY, "<i", 2)
put(WORLD + 0x08, "<Q", PED)
put(0x400000 + 0x56BEFA8, "<Q", WORLD)
put(WEAP + 0x71, "<B", 0)
put(MONEY, "<i", 5000)
CASH = 0x400000 + 0x41A04C0
put(CASH, "<i", 338783)
put(PED + 0x2C, "<B", 0x39)
put(INFO + 0x280, "<I", 0x4)
put(INFO + 0xD14, "<f", 40.0)
put(INFO + 0xD18, "<f", 55.0)



STATBASE = 0x210000000
STATOBJ = 0x210000000 + 0x4000
stat_objs = {}
idx = 0
for sp in ts.CHARACTERS:
    for sk in ts.SKILLS:
        obj = STATOBJ + idx * 0x20
        entry = STATBASE + idx * 0x10
        h = ts.joaat("%s_%s" % (sp, sk))
        put(entry, "<I", h)
        put(entry + 8, "<Q", obj)
        put(obj, "<Q", 0x400100)
        val = 10 + idx
        enc = (val ^ ((obj + 0x0C) & 0xFFFFFFFF)) & 0xFFFFFFFF
        put(obj + 0x0C, "<I", enc)
        stat_objs[(sp, sk)] = obj
        idx += 1


WM = HEAP + 0x440000
WI = HEAP + 0x450000
WI2 = HEAP + 0x451000
HAND = HEAP + 0x460000
put(PED + 0x1098, "<Q", WM)
put(WM + 0x20, "<Q", WI)
put(WI + 0xB0, "<f", 32.0)
put(WI + 0x74, "<f", 3.0)
put(WI + 0x28C, "<f", 120.0)
put(WI + 0x2F4, "<f", 0.333)
put(WI2 + 0xB0, "<f", 25.0)
put(WI2 + 0x74, "<f", 1.5)
put(WI2 + 0x28C, "<f", 80.0)
put(WI2 + 0x2F4, "<f", 0.5)
put(VEH + 0x930, "<Q", HAND)
put(VEH + 0xC6C, "<f", 9.8)
put(HAND + 0x4C, "<f", 0.3)
put(HAND + 0x6C, "<f", 1.0)
put(HAND + 0xC8, "<f", 0.7)
put(HAND + 0xF0, "<f", 1.5)
put(HAND + 0xF4, "<f", 0.5)
put(HAND + 0xF8, "<f", 3.0)

# vehicle the player sits in
put(PED + 0xCF0, "<Q", VEH)
put(VEH + 0x250, "<f", 640.0)
put(VEH + 0x254, "<f", 1000.0)
put(VEH + 0x158, "<I", 0)
put(VEH + 0x30, "<Q", VNAV)
put(VEH + 0x90, "<fff", -200.5, -800.0, 31.0)
put(VNAV + 0x50, "<fff", -200.5, -800.0, 31.0)

# start trainer HTTP
srv = ts.ThreadingHTTPServer(("127.0.0.1", 0), ts.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = "http://127.0.0.1:%d" % srv.server_address[1]

def call(path, body=None):
    if body is None and path.startswith("/api/state") or path.startswith("/api/maps"):
        return json.loads(urllib.request.urlopen(base + path).read())
    req = urllib.request.Request(base + path, data=json.dumps(body or {}).encode(), headers={"Content-Type": "application/json"})
    try:
        return json.loads(urllib.request.urlopen(req).read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read())

page = urllib.request.urlopen(base + "/").read()
check("index.html served", b"GTA" in page)

r = call("/api/connect", {"ip": "127.0.0.1", "port": mock.port})
check("connect", r.get("ok"), r)
res = r.get("result", {})
check("firmware 1442 + branding", res.get("firmware") == 1442 and "v1.3.4" in res.get("branding", ""), res.get("branding"))
check("connect locates player", res.get("located") is True and (res.get("player") or {}).get("ped") == "0x%X" % PED, res.get("player"))
check("auto-detect eboot.bin pid + PPSA01721", res.get("pid") == 123 and res.get("titleId") == "PPSA01721", (res.get("pid"), res.get("titleId")))
check("RW regions counted (data+root+cash+heap)", res.get("rwRegions") == 5, res.get("rwRegions"))

m = call("/api/maps")
check("maps listed", len(m.get("maps", [])) == 8, len(m.get("maps", [])))

r = call("/api/locate")
check("locate call", r.get("ok"), r.get("error"))
pl = (r.get("result") or {}).get("selected")
check("auto-located CPed", pl and pl.get("ped") == "0x%X" % PED, pl)
check("locate used playerRoot chain", (r.get("result") or {}).get("method") == "playerRoot", r.get("result"))
check("max health 238 accepted", pl and abs(pl.get("maxHealth", 0) - 238) < 0.1, pl)
check("player position read", pl and pl.get("pos") and abs(pl["pos"][0] + 200) < 0.1, pl and pl.get("pos"))

# XOM safety: direct memory guard
mem = ts.TRAINER.mem
check("guard refuses .text", not mem.is_rw(0x400100, 4))
check("guard refuses read-only", not mem.is_rw(0x3000010, 4))
check("guard refuses sigtramp", not mem.is_rw(0x800000000, 4))
check("guard refuses range crossing end", not mem.is_rw(HEAP + 0x600000 - 2, 8))
try:
    mem.write(0x400100, b"\x90"); refused = False
except ts.TrainerError:
    refused = True
check("write to .text refused before sending", refused and not any(w[0] == "REJECTED" for w in mock.writes))

r = call("/api/god", {"on": True})
flags = struct.unpack("<I", mock.peek(PED + 0x158, 4))[0]
check("god mode sets invincible bit, keeps other bits", r.get("ok") and flags == 0x120, hex(flags))
check("god mode heals to max", struct.unpack("<f", mock.peek(PED + 0x250, 4))[0] == 238.0)
mock.poke(PED + 0x250, struct.pack("<f", 40.0))
time.sleep(1.3)
check("freeze restores health", struct.unpack("<f", mock.peek(PED + 0x250, 4))[0] == 238.0)
r = call("/api/god", {"on": False})
flags = struct.unpack("<I", mock.peek(PED + 0x158, 4))[0]
check("god off clears only invincible bit", r.get("ok") and flags == 0x20, hex(flags))
mock.poke(PED + 0x250, struct.pack("<f", 120.0))
r = call("/api/heal")
check("heal", r.get("ok") and struct.unpack("<f", mock.peek(PED + 0x250, 4))[0] == 238.0)

r = call("/api/vehicle", {"repair": True})
check("vehicle repair", r.get("ok") and struct.unpack("<f", mock.peek(VEH + 0x250, 4))[0] == 1000.0, r)
before_flags = struct.unpack("<I", mock.peek(VEH + 0x158, 4))[0]
r = call("/api/vehicle", {"god": True})
check("car god mode does not write vehicle +0x158", struct.unpack("<I", mock.peek(VEH + 0x158, 4))[0] == before_flags, r)
check("car god mode sets health to 1000", r.get("ok") and struct.unpack("<f", mock.peek(VEH + 0x250, 4))[0] == 1000.0, r)
mock.poke(VEH + 0x250, struct.pack("<f", 200.0))
mock.poke(VEH + 0x254, struct.pack("<f", 800.0))
time.sleep(0.6)
check("car god health lock restores 1000", struct.unpack("<f", mock.peek(VEH + 0x250, 4))[0] == 1000.0, struct.unpack("<f", mock.peek(VEH + 0x250, 4))[0])
check("car god raises max health below 1000", struct.unpack("<f", mock.peek(VEH + 0x254, 4))[0] == 1000.0)
r = call("/api/vehicle", {"god": False})
check("car god off", r.get("ok") and call("/api/state")["freeze"].get("cargod") is False, r)

r = call("/api/teleport", {"x": -75.0, "y": -818.6, "z": 326.2})
navp = struct.unpack("<fff", mock.peek(NAV + 0x50, 12))
entp = struct.unpack("<fff", mock.peek(PED + 0x90, 12))
check("teleport writes nav + entity position", r.get("ok") and abs(navp[2] - 326.2) < 0.01 and abs(entp[0] + 75) < 0.01, (r, navp, entp))
r = call("/api/save_spot")
check("save spot", r.get("ok"), r)
call("/api/teleport", {"x": 501.7, "y": 5604.0, "z": 797.9})
r = call("/api/teleport_back")
navp = struct.unpack("<fff", mock.peek(NAV + 0x50, 12))
check("teleport back", r.get("ok") and abs(navp[0] - 501.7) > 1 and abs(navp[2] - 326.2) < 0.01, navp)
r = call("/api/teleport", {"x": 99999, "y": 0, "z": 0})
check("teleport outside map refused", not r.get("ok"))

# guided scan money
r = call("/api/scan/first", {"type": "int32", "value": 5000})
check("money first scan finds it", r.get("ok") and r["result"]["count"] >= 1, r.get("result", {}).get("count"))
mock.poke(MONEY, struct.pack("<i", 4500))
r = call("/api/scan/next", {"mode": "exact", "value": 4500})
addrs = [x["addr"] for x in r["result"]["results"]]
check("money filter narrows to money", "0x%X" % MONEY in addrs and r["result"]["count"] <= 3, r["result"])
r = call("/api/lock", {"name": "money", "addr": "0x%X" % MONEY, "type": "int32"})
check("lock money", r.get("ok"), r)
before_cash = mock.peek(CASH, 4)
r = call("/api/money/add", {"amount": 100000})
check("money add is refused", not r.get("ok"), r)
r = call("/api/money/set", {"value": 1})
check("money set is refused", not r.get("ok"), r)
check("HUD cash cache unchanged", mock.peek(CASH, 4) == before_cash)

r = call("/api/stats/read")
stats = (r.get("result") or {}).get("stats") or {}
check("stat locator reads 24 skills", r.get("ok") and sum(len(stats.get(sp, {})) for sp in ts.CHARACTERS) == 24, r)
check("stat XOR decode matches seeded Michael stamina", stats.get("SP0", {}).get("STAMINA") == 10, stats.get("SP0"))
obj = stat_objs[("SP0", "STAMINA")]
raw = struct.unpack("<I", mock.peek(obj + 0x0C, 4))[0]
check("stat XOR encode roundtrip", (raw ^ ((obj + 0x0C) & 0xFFFFFFFF)) == 10, raw)

r = call("/api/stats/max", {"who": "SP0"})
stats = (r.get("result") or {}).get("stats") or {}
check("max Michael sets 8 skills to 100", r.get("ok") and all(stats.get("SP0", {}).get(sk) == 100 for sk in ts.SKILLS), stats.get("SP0"))
check("max Michael leaves Franklin unchanged", stats.get("SP1", {}).get("STAMINA") == 18, stats.get("SP1"))
r = call("/api/stats/max", {"who": "SP1"})
stats = (r.get("result") or {}).get("stats") or {}
check("max Franklin", r.get("ok") and all(stats.get("SP1", {}).get(sk) == 100 for sk in ts.SKILLS), stats.get("SP1"))
r = call("/api/stats/max", {"who": "SP2"})
stats = (r.get("result") or {}).get("stats") or {}
check("max Trevor", r.get("ok") and all(stats.get("SP2", {}).get(sk) == 100 for sk in ts.SKILLS), stats.get("SP2"))
for sp in ts.CHARACTERS:
    for sk in ts.SKILLS:
        obj = stat_objs[(sp, sk)]
        enc = (40 ^ ((obj + 0x0C) & 0xFFFFFFFF)) & 0xFFFFFFFF
        mock.poke(obj + 0x0C, struct.pack("<I", enc))
r = call("/api/stats/max", {"who": "all"})
stats = (r.get("result") or {}).get("stats") or {}
check("max all 3", r.get("ok") and all(stats.get(sp, {}).get(sk) == 100 for sp in ts.CHARACTERS for sk in ts.SKILLS), stats)

mock.poke(WEAP + 0x71, bytes([0xF0]))
r = call("/api/ammo", {"ammo": True})
check("infinite ammo sets bit 0 only", r.get("ok") and mock.peek(WEAP + 0x71, 1)[0] == 0xF1, mock.peek(WEAP + 0x71, 1)[0])
r = call("/api/ammo", {"clip": True})
check("infinite clip sets bit 1 only", r.get("ok") and mock.peek(WEAP + 0x71, 1)[0] == 0xF3, mock.peek(WEAP + 0x71, 1)[0])
r = call("/api/ammo", {"ammo": False})
check("infinite ammo clears bit 0 only", mock.peek(WEAP + 0x71, 1)[0] == 0xF2, mock.peek(WEAP + 0x71, 1)[0])
r = call("/api/ammo", {"clip": False})
check("infinite clip clears bit 1 only", mock.peek(WEAP + 0x71, 1)[0] == 0xF0, mock.peek(WEAP + 0x71, 1)[0])

for name, bit in (("superjump", 0x4000), ("fireammo", 0x1000)):
    mock.poke(INFO + 0x280, struct.pack("<I", 0x4))
    r = call("/api/frame", {"name": name, "on": True})
    got = struct.unpack("<I", mock.peek(INFO + 0x280, 4))[0]
    check(name + " ORs its bit and keeps others", r.get("ok") and got == (0x4 | bit), hex(got))
    mock.poke(INFO + 0x280, struct.pack("<I", 0x4))
    time.sleep(0.4)
    got = struct.unpack("<I", mock.peek(INFO + 0x280, 4))[0]
    check(name + " is reapplied after the game clears it", got == (0x4 | bit), hex(got))
    r = call("/api/frame", {"name": name, "on": False})
    got = struct.unpack("<I", mock.peek(INFO + 0x280, 4))[0]
    check(name + " off clears only its bit", got == 0x4, hex(got))

r = call("/api/stamina", {"on": True})
st = struct.unpack("<ff", mock.peek(INFO + 0xD14, 8))
check("infinite stamina sets 100", r.get("ok") and st == (100.0, 100.0), st)
mock.poke(INFO + 0xD14, struct.pack("<ff", 10.0, 12.0))
time.sleep(0.4)
st = struct.unpack("<ff", mock.peek(INFO + 0xD14, 8))
check("infinite stamina is refilled", st == (100.0, 100.0), st)
r = call("/api/stamina", {"on": False})
check("stamina toggle off", r.get("ok") and call("/api/state")["freeze"].get("stamina") is False, r)

before_vis = mock.peek(PED + 0x2C, 1)
r = call("/api/invisible", {"on": True})
check("invisibility is refused", not r.get("ok") and mock.peek(PED + 0x2C, 1) == before_vis, r)
r = call("/api/frame", {"name": "explosiveammo", "on": True})
check("explosive ammo is refused", not r.get("ok"), r)
r = call("/api/frame", {"name": "explosivemelee", "on": True})
check("explosive melee is refused", not r.get("ok"), r)
r = call("/api/lock", {"name": "money", "addr": "0x400100", "type": "int32"})
check("locking .text address refused", not r.get("ok"))

# wanted writes are disabled
before = (mock.peek(WANTED_FLAG, 4), mock.peek(WANTED, 4), mock.peek(WANTED_DISPLAY, 4))
r = call("/api/wanted", {"level": 5})
after = (mock.peek(WANTED_FLAG, 4), mock.peek(WANTED, 4), mock.peek(WANTED_DISPLAY, 4))
check("set wanted 5 is refused", not r.get("ok"), r)
check("set wanted 5 does not write wanted fields", before == after, (before, after))
r = call("/api/wanted", {"never": True})
after = (mock.peek(WANTED_FLAG, 4), mock.peek(WANTED, 4), mock.peek(WANTED_DISPLAY, 4))
check("never wanted is refused", not r.get("ok"), r)
check("never wanted does not write wanted fields", before == after, (before, after))
r = call("/api/lock", {"name": "wanted", "addr": "0x%X" % WANTED, "type": "int32"})
check("locking wanted is refused", not r.get("ok"), r)

# speed via CPlayerInfo + 0xD10
r = call("/api/speed", {"value": 1.5})
check("run speed 1.5x", r.get("ok") and abs(struct.unpack("<f", mock.peek(INFO + 0xD10, 4))[0] - 1.5) < 1e-6, r)

call("/api/frame", {"name": "superjump", "on": True})
call("/api/ammo", {"ammo": True})
call("/api/stamina", {"on": True})
call("/api/invisible", {"on": True})

r = call("/api/teleports/save", {"name": "Test Spot"})
spots = (r.get("result") or {}).get("spots") or []
check("save named teleport", r.get("ok") and any(s.get("name") == "Test Spot" for s in spots), r)
r = call("/api/teleports/list")
check("list named teleports", r.get("ok") and any(s.get("name") == "Test Spot" for s in (r.get("result") or {}).get("spots") or []), r)
call("/api/teleport", {"x": 501.7, "y": 5604.0, "z": 797.9})
r = call("/api/teleports/go", {"name": "Test Spot"})
navp = struct.unpack("<fff", mock.peek(NAV + 0x50, 12))
check("teleport to named spot", r.get("ok") and abs(navp[2] - 326.2) < 1.0, (r, navp))
r = call("/api/teleports/delete", {"name": "Test Spot"})
check("delete named teleport", r.get("ok") and not any(s.get("name") == "Test Spot" for s in (r.get("result") or {}).get("spots") or []), r)
if os.path.exists(ts.SAVED_TELEPORTS_PATH):
    os.remove(ts.SAVED_TELEPORTS_PATH)
check("saved teleports file removed", not os.path.exists(ts.SAVED_TELEPORTS_PATH))


r = call("/api/weapon", {"name": "oneshot", "on": True})
check("one-shot writes damage 1000", r.get("ok") and abs(struct.unpack("<f", mock.peek(WI + 0xB0, 4))[0] - 1000.0) < 0.01, r)
r = call("/api/weapon", {"name": "nospread", "on": True})
check("no spread writes 0", r.get("ok") and abs(struct.unpack("<f", mock.peek(WI + 0x74, 4))[0]) < 0.001, r)
r = call("/api/weapon", {"name": "norecoil", "on": True})
check("no recoil writes 0", r.get("ok") and abs(struct.unpack("<f", mock.peek(WI + 0x2F4, 4))[0]) < 0.001, r)
r = call("/api/weapon", {"name": "maxrange", "on": True})
check("max range writes 500", r.get("ok") and abs(struct.unpack("<f", mock.peek(WI + 0x28C, 4))[0] - 500.0) < 0.01, r)
mock.poke(WM + 0x20, struct.pack("<Q", WI2))
time.sleep(0.5)
check("weapon swap applies one-shot to new weapon", abs(struct.unpack("<f", mock.peek(WI2 + 0xB0, 4))[0] - 1000.0) < 0.01, struct.unpack("<f", mock.peek(WI2 + 0xB0, 4))[0])
check("weapon swap applies no spread to new weapon", abs(struct.unpack("<f", mock.peek(WI2 + 0x74, 4))[0]) < 0.001)
r = call("/api/weapon", {"name": "oneshot", "on": False})
check("one-shot off restores current weapon damage", abs(struct.unpack("<f", mock.peek(WI2 + 0xB0, 4))[0] - 25.0) < 0.01, struct.unpack("<f", mock.peek(WI2 + 0xB0, 4))[0])
r = call("/api/weapon/restore")
check("restore weapon puts originals back", r.get("ok") and abs(struct.unpack("<f", mock.peek(WI + 0xB0, 4))[0] - 32.0) < 0.01 and abs(struct.unpack("<f", mock.peek(WI2 + 0x74, 4))[0] - 1.5) < 0.01 and abs(struct.unpack("<f", mock.peek(WI2 + 0x2F4, 4))[0] - 0.5) < 0.01 and abs(struct.unpack("<f", mock.peek(WI + 0x28C, 4))[0] - 120.0) < 0.01, r)
mock.poke(WM + 0x20, struct.pack("<Q", WI))

r = call("/api/gravity", {"value": 2.5})
check("moon gravity", r.get("ok") and abs(struct.unpack("<f", mock.peek(VEH + 0xC6C, 4))[0] - 2.5) < 0.01, r)
r = call("/api/gravity", {"value": 9.8})
check("normal gravity", r.get("ok") and abs(struct.unpack("<f", mock.peek(VEH + 0xC6C, 4))[0] - 9.8) < 0.01, r)
r = call("/api/handling", {"name": "nodamage", "on": True})
check("no car damage zeros multipliers", r.get("ok") and all(abs(struct.unpack("<f", mock.peek(HAND + off, 4))[0]) < 0.001 for off in (0xC8, 0xF0, 0xF4, 0xF8)), r)
r = call("/api/handling", {"name": "superbrakes", "on": True})
check("super brakes multiplies brake", r.get("ok") and abs(struct.unpack("<f", mock.peek(HAND + 0x6C, 4))[0] - 2.5) < 0.01, struct.unpack("<f", mock.peek(HAND + 0x6C, 4))[0])
r = call("/api/handling", {"name": "driveboost", "on": True})
check("drive boost multiplies drive force", r.get("ok") and abs(struct.unpack("<f", mock.peek(HAND + 0x4C, 4))[0] - 0.6) < 0.01, struct.unpack("<f", mock.peek(HAND + 0x4C, 4))[0])
r = call("/api/handling", {"name": "nodamage", "on": False})
check("no car damage off restores multipliers", abs(struct.unpack("<f", mock.peek(HAND + 0xC8, 4))[0] - 0.7) < 0.01 and abs(struct.unpack("<f", mock.peek(HAND + 0xF8, 4))[0] - 3.0) < 0.01)
r = call("/api/handling/restore")
check("restore handling", r.get("ok") and abs(struct.unpack("<f", mock.peek(HAND + 0x4C, 4))[0] - 0.3) < 0.01 and abs(struct.unpack("<f", mock.peek(HAND + 0x6C, 4))[0] - 1.0) < 0.01, r)

# ---------- session-exit auto reset ----------
T = ts.TRAINER
T.stop.set()  # drive the checks manually through /api/state so the background loop cannot add polls
ROOTSLOT = 0x400000 + 0x56BEFA8
def auto_leave(): put(ROOTSLOT, "<Q", 0)
def auto_enter(): put(ROOTSLOT, "<Q", WORLD)
def auto_state(): return call("/api/state")
def auto_active(st): return any(bool(v) for v in (st.get("freeze") or {}).values())


r = call("/api/god", {"on": False})
T.reset_all()
st = auto_state()
check("auto-reset: status reports inWorld + counters", st.get("inWorld") is True and st.get("autoResetCount") == 0 and "lastAutoReset" in st, {k: st.get(k) for k in ("inWorld", "autoResetCount", "lastAutoReset")})
st2 = json.loads(urllib.request.urlopen(base + "/api/status").read())
check("auto-reset: /api/status alias works", st2.get("autoResetCount") == 0, st2.get("autoResetCount"))

# transient single miss
call("/api/god", {"on": True})
call("/api/ammo", {"ammo": True})
auto_state()
auto_leave()
auto_state()
auto_enter()
st = auto_state()
check("auto-reset: single transient out-of-world poll does not reset", st["freeze"]["god"] and st["freeze"]["ammo"] and st["autoResetCount"] == 0, (st["freeze"], st["autoResetCount"]))

# leave session: two consecutive misses
auto_leave()
st = auto_state()
check("auto-reset: first out-of-world poll does not reset yet", st["autoResetCount"] == 0, st["autoResetCount"])
st = auto_state()
check("auto-reset: leaving session resets toggles", st["autoResetCount"] == 1 and not auto_active(st), (st["autoResetCount"], st["freeze"]))
check("auto-reset: message says left session", st.get("lastAutoReset") == "Left session — toggles reset", st.get("lastAutoReset"))
flags = struct.unpack("<I", mock.peek(PED + 0x158, 4))[0]
check("auto-reset: god invincible bit cleared", not (flags & 0x100), hex(flags))
check("auto-reset: infinite ammo bit cleared", not (mock.peek(WEAP + 0x71, 1)[0] & 0x01), mock.peek(WEAP + 0x71, 1)[0])
for _ in range(3):
    st = auto_state()
check("auto-reset: staying out of session does not reset again", st["autoResetCount"] == 1, st["autoResetCount"])

# lobby: never in session, toggles left alone
T.freeze["stamina"] = True
for _ in range(3):
    st = auto_state()
check("auto-reset: staying out (never in session) does not trigger reset", st["freeze"]["stamina"] and st["autoResetCount"] == 1, (st["freeze"], st["autoResetCount"]))
T.freeze["stamina"] = False

# back in session, then PID change
auto_enter()
st = auto_state()
check("auto-reset: back in session", st["inWorld"] is True, st.get("inWorld"))
call("/api/god", {"on": True})
auto_state()
old_pid = T.pid
T.pid = old_pid + 9
st = auto_state()
check("auto-reset: PID change clears toggles", not st["freeze"]["god"], st["freeze"])
T.pid = old_pid
auto_state()

# disconnect clears
call("/api/ammo", {"ammo": True})
auto_state()
call("/api/disconnect")
st = auto_state()
check("auto-reset: disconnect clears toggles and tracking", not auto_active(st) and not T._was_in_match and T._out_of_match_misses == 0, st.get("freeze"))
call("/api/connect", {"ip": "127.0.0.1", "port": mock.port})
auto_state()

call("/api/weapon", {"name": "oneshot", "on": True})
call("/api/handling", {"name": "driveboost", "on": True})
r = call("/api/disconnect")
fr = call("/api/state").get("freeze") or {}
check("disconnect closes connection", r.get("ok") and call("/api/state").get("connected") is False, r)
check("disconnect restores weapon damage", abs(struct.unpack("<f", mock.peek(WI + 0xB0, 4))[0] - 32.0) < 0.01, struct.unpack("<f", mock.peek(WI + 0xB0, 4))[0])
check("disconnect restores drive force", abs(struct.unpack("<f", mock.peek(HAND + 0x4C, 4))[0] - 0.3) < 0.01, struct.unpack("<f", mock.peek(HAND + 0x4C, 4))[0])
check("disconnect stops every toggle", all(not fr.get(k) for k in ("god","wanted","speed","ammo","clip","superjump","fireammo","stamina","cargod")), fr)

import os
check("profile saved", os.path.exists(ts.PROFILE_PATH))
prof = json.load(open(ts.PROFILE_PATH))
check("profile has money", "money" in prof.get("locks", {}), prof.get("locks"))

bad = [w for w in mock.writes if w[0] == "REJECTED"]
check("no write ever reached non-RW memory", not bad, bad)
check("mock saw no reads of XOM pages", not mock.bad_reads, mock.bad_reads)
written = [w[0] for w in mock.writes]
check("all writes inside RW data/heap", all(isinstance(a, int) and (0x2000000 <= a < 0x2100000 or HEAP <= a < HEAP + 0x600000 or CASH <= a < CASH + 0x1000 or STATBASE <= a < STATBASE + 0x20000) for a in written))

if os.path.exists(ts.PROFILE_PATH):
    os.remove(ts.PROFILE_PATH)
check("mock profile removed", not os.path.exists(ts.PROFILE_PATH))

fails = [n for n, ok, _ in results if not ok]
print("\n%d/%d passed" % (len(results) - len(fails), len(results)))
sys.exit(1 if fails else 0)
