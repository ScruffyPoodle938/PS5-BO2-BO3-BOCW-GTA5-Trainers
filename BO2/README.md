# Black Ops II (PPSA34502) Web Trainer

![Black Ops II trainer web UI](../assets/screenshots/bo2.png)

PC web trainer for Black Ops II on a jailbroken PS5. Talks to ps5debug-NG on TCP port 744 and serves the control page on port 8760.

Title ID: **PPSA34502**  
Version shown in the UI: **v01.011.000**  
Web port: **8760**

## Features

- God Mode (player health lock) once you are spawned in a match
- Zombies points: 50,000 / 999,999 / custom
- Infinite Ammo, Unlimited Sprint, Super Speed, Super Jump, 5x Clip Size, Super Melee, Super Perks
- Freeze Zombies (Disable AI / `g_ai 0`), No Zombie Spawns
- Third Person, No Fog, Pro Mod
- Multiplayer extras: UAV, enemy names through walls, aim assist, no recoil, low gravity, knockback, fast handling, sniper breath, disable bot grenades, fullbright, FPS counter
- FOV presets from 65 to 120
- Timescale from 0.5x to 2.0x
- Re-Scan, Reset All, Connect / Disconnect
- Writes check live memory first and restore the original values when a toggle is turned off

## Setup

1. Jailbreak the PS5 and load **ps5debug-NG** so it is listening on port **744**.
2. Install Python 3.10 or newer on a Windows PC on the same network.
3. Edit `Launch-BO2-Trainer.bat` and set `PS5_IP` to your console's address.

## Launch

1. Start Black Ops II and enter Zombies (`codzm.elf`) or Multiplayer (`codmp.elf`).
2. Double-click `Launch-BO2-Trainer.bat`. It opens `http://127.0.0.1:8760` and prints the phone LAN URL.
3. Dvar cheats work once you are in Zombies or Multiplayer. God Mode and points activate after you spawn into a match.
4. Click **Disconnect** and close the trainer before closing or switching games.

## Known limitations / not working yet

- Most cheats are host-side. They work on the console that is hosting the match.
- As a LAN or online client, the trainer shows **Not spawned**, and spawn-only tools such as God Mode and Zombies points do not activate.
- A per-player LAN lobby version exists, but it is not included in this release.
- Dvar cheats need Zombies or Multiplayer. God Mode and points need you spawned into a match. Points are Zombies only.
- Multiplayer extras stay hidden and refuse to apply in Zombies.

Offsets used by this trainer are listed in [OFFSETS.md](OFFSETS.md).

## Tests

```
python test_bo2_trainer.py
```
