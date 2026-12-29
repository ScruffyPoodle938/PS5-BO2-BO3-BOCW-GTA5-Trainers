# GTA V (PPSA01721) Web Trainer

![GTA V trainer web UI](../assets/screenshots/gta5.png)

PC web trainer for Grand Theft Auto V on a jailbroken PS5, firmware 14.42. Talks to ps5debug-NG on TCP port 744 and serves the control page on port 8755.

Title ID: **PPSA01721**  
Web port: **8755**  
Scope: **Story Mode**

## Features

- Connect, Show maps, Auto-locate player
- God Mode / Freeze Health, Heal & Max Armor
- Run speed and swim speed sliders (1.0x-2.5x) with freeze
- Infinite Ammo, No Reload / Infinite Clip, Super Jump, Fire Ammo
- Infinite Stamina, Seatbelt, No Ragdoll
- Story Mode stats: read and max Michael, Franklin, Trevor, MP character, or all
- Teleport presets, XYZ teleport, TP to waypoint, Auto TP Waypoint, save/back
- Named saved spots
- Vehicle repair, Car God Mode, gravity presets, No Car Damage, Super Brakes, Drive Boost, Restore Handling
- Weapon mods: One-Shot Kill, No Spread, No Recoil, Max Range, Restore Weapon
- Guided Scan to lock values such as armor and ammo whose offsets are not published for this build

## Setup

1. Jailbreak the PS5 and load **ps5debug-NG v1.3.4** from the official release:  
   https://github.com/Pharaoh2k/ps5debug-NG/releases/download/1.3.4/ps5debug-NG_v1.3.4.elf  
   It supports firmware 14.00-14.42 and listens on TCP port **744**. The ELF is not bundled in this repo.
2. Install Python 3.10 or newer on a Windows PC on the same network.
3. Edit `Launch-GTA5-Trainer.bat` and set `PS5_IP` to your console's address. The page IP field defaults to `192.168.1.100`.

## Launch

1. Start GTA V and load Story Mode so your character is standing in the world.
2. Double-click `Launch-GTA5-Trainer.bat`. The trainer opens at `http://127.0.0.1:8755` (phone on the same Wi-Fi: `http://<this PC's IP>:8755`).
3. Click **Connect** (PS5 IP, port 744), then **Auto-locate player**.
4. If Auto-locate finds nothing, use Guided Scan.
5. Click **Disconnect** and close the trainer before closing GTA V or switching games.

Locks from Guided Scan are saved in `trainer_profile.json` in this folder.

## Safety

- Only reads and writes memory pages that are read/write (`prot & 3 == 3`).
- Does not use port 9021, Payload Manager writes, debugger attach, or code patches.
- Story Mode only. Do not use cheats in GTA Online.

Player-struct offsets were published by GronedWaffel/gta-v-ps5-menu for PPSA04263 / PPSA04264. PPSA01721 may lay those fields out differently. See `CREDITS.md`.

The optional on-console menu payload is `gta5-trainer-menu.elf`.

## Known limitations / not working yet

- Explosive ammo and Explosive melee were removed because they did not work.
- Auto teleport to waypoint can be a bit buggy at times.
- Weather, time of day, and health editing were left out. God Mode covers health.
- Money writes are disabled. The known cash address is only the HUD previous-balance cache.
- Wanted level set, Never Wanted, and locking wanted are disabled until a safe offset is verified.
- Invisibility is disabled.
- Direct money and wanted buttons from the console menu ELF are not on this web page.
- Teleport is refused if a validated position field is not found.
- Player-struct offsets came from other PS5 builds. If Auto-locate finds nothing, use Guided Scan.
- Story Mode only.

Offsets used by this trainer are listed in [OFFSETS.md](OFFSETS.md).

## Tests

```
python test_trainer.py
```

Offline checks run against `mock_ps5debug.py`, which speaks the ps5debug-NG wire protocol.

## Files

- `trainer_server.py` — trainer and web server (Python 3 standard library)
- `index.html` — web page
- `Launch-GTA5-Trainer.bat` — starts the trainer
- `gta5-trainer-menu.elf` — optional console menu payload
- `CREDITS.md` — sources and credits
- `test_trainer.py`, `mock_ps5debug.py` — offline tests
