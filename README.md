<p align="center">
  <img src="assets/banner.svg" alt="PS5 Trainers — BO2, BO3, Black Ops Cold War, GTA V" width="1280">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/PS5%20FIRMWARE%2014.42-FFD000?style=for-the-badge&labelColor=FFD000&color=FFD000" alt="PS5 FIRMWARE 14.42">
</p>

> [!IMPORTANT]
> Tested on PS5 firmware 14.42 only. May work on older firmware, but untested.

<p align="center">
  <img src="https://img.shields.io/badge/platform-PS5-003791?style=for-the-badge" alt="Platform: PS5">
  <img src="https://img.shields.io/badge/firmware-14.42-0070d1?style=for-the-badge" alt="Firmware 14.42">
  <img src="https://img.shields.io/badge/python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/license-MIT-2ea44f?style=for-the-badge" alt="License: MIT">
</p>

# PS5 Trainers

Fully open source under the MIT licence - code, UI and offsets.

PC web trainers that connect to a jailbroken PS5 running ps5debug (port 744) and give live cheats for Black Ops II, Black Ops III, Black Ops Cold War and GTA V.

Each trainer is a small Python server plus a browser page. Open the launcher on a Windows PC on the same network, then use the page on the PC or a phone.

## Notice

All games used for development and testing are retail copies owned under a valid licence. No piracy was used at any point, and this project does not support or condone piracy.

These trainers have only been tested on PS5 firmware 14.42. They may work on older firmware, but this has not been tested.

Use them offline, in single-player, or in a private lobby only. Do not use them against other players online. Use at your own risk. The author is not responsible for bans, crashes or data loss. This project is not affiliated with Sony, Activision or Rockstar.

## Trainers

| Game | Title ID / version | Firmware | Folder | Default web port |
| --- | --- | --- | --- | --- |
| Black Ops II | PPSA34502 (v01.011.000) | 14.42 | [BO2/](BO2/) | 8760 |
| Black Ops III | CUSA02624 v01.33 | 14.42 | [BO3/](BO3/) | 8761 |
| Black Ops Cold War | PPSA02050 v01.042.000 | 14.42 | [BOCW/](BOCW/) | 8762 |
| GTA V | PPSA01721 | 14.42 | [GTA5/](GTA5/) | 8755 |

## Screenshots

These are the real trainer pages, captured from the shipped `index.html` while each server was talking to a local mock of ps5debug.

| Black Ops II | Black Ops III |
| --- | --- |
| ![Black Ops II trainer connected in Zombies](assets/screenshots/bo2.png) | ![Black Ops III trainer connected with Player1 in match](assets/screenshots/bo3.png) |
| BO2 web UI, connected in Zombies | BO3 web UI, connected with live points |

| Black Ops Cold War | GTA V |
| --- | --- |
| ![Black Ops Cold War Zombies trainer connected](assets/screenshots/bocw.png) | ![GTA V trainer connected in Story Mode](assets/screenshots/gta5.png) |
| BOCW web UI, connected in offline Zombies | GTA V web UI, connected with the player located |

Full-page captures: [BO2](assets/screenshots/bo2-full.png), [BO3](assets/screenshots/bo3-full.png), [BOCW](assets/screenshots/bocw-full.png), [GTA V](assets/screenshots/gta5-full.png).

## Requirements

- Jailbroken PS5 on firmware 14.42
- [ps5debug-NG v1.3.4](https://github.com/Pharaoh2k/ps5debug-NG/releases/download/1.3.4/ps5debug-NG_v1.3.4.elf) loaded and listening on port 744
- Windows PC with Python 3.10+ on the same network as the PS5

The ps5debug-NG ELF is third-party and is not included in this repo. Download it from the official release above.

## Quick start

1. Clone this repository.
2. Load ps5debug-NG on the PS5.
3. Open the trainer folder you want and edit `PS5_IP` in the `.bat` launcher so it matches your console.
4. Start the game on the PS5.
5. Run the `.bat` file.
6. Open the browser page (the launcher opens it, or use the port in the table above).

Python standard library only. No extra packages are required.

## Feature highlights

### Black Ops II

- God Mode and Zombies points after spawn
- Infinite Ammo, sprint, speed, jump, clip size, melee, perks
- Freeze Zombies, no spawns, third person, no fog, Pro Mod
- Multiplayer extras such as UAV, names through walls, aim assist, no recoil
- FOV and timescale controls

### Black Ops III

- Infinite Health and All Client Godmode
- Infinite Ammo variants and Grenade x99
- Max Score and live points
- Super Jump, FPS Counter, Lagometer
- Byte-checked patches for CUSA02624 01.33

### Black Ops Cold War

- Offline Zombies: God Mode, Infinite Health, Full Heal
- Run speed, Infinite Ammo, Essence / points
- One-Shot Zombies
- Teleport and named saved spots

### GTA V

- God Mode, Heal, run/swim speed, stamina, seatbelt, no ragdoll
- Infinite Ammo, infinite clip, Super Jump, Fire Ammo
- Story Mode stats, teleport presets, waypoint teleport, saved spots
- Vehicle repair, car god mode, gravity, handling mods
- Weapon mods and Guided Scan

## Known limitations / not working yet

### Black Ops II

- Most cheats are host-side. They work on the console that is hosting the match.
- As a LAN or online client, the trainer shows **Not spawned**, and spawn-only tools such as God Mode and Zombies points do not activate.
- A per-player LAN lobby version exists, but it is not included in this release.
- Dvar cheats need Zombies or Multiplayer. God Mode and points need you spawned into a match. Points are Zombies only.

### Black Ops III

- Built for CUSA02624 version 01.33 only. If live bytes do not match, that cheat stays unavailable and nothing is written.
- Live points and in-match detection only work in Zombies, and only when the local scoreboard name matches `LOCAL_PLAYER_NAMES` in the server.
- There is no Campaign or Multiplayer points panel.

### Black Ops Cold War

- Offline Zombies only. Campaign and Multiplayer are not supported.
- Infinite Ammo only tops up slots that already have ammo.
- One-Shot Zombies only touches zombie slots, not player slots 0-3.

### GTA V

- Explosive ammo and Explosive melee were removed because they did not work.
- Auto teleport to waypoint can be a bit buggy at times.
- Weather, time of day, and health editing were left out. God Mode covers health.
- Money writes are disabled. Wanted level controls are disabled until a safe offset is verified.
- Invisibility is disabled.
- Teleport is refused if a validated position field is not found.
- Story Mode only.

## Offsets for developers

These offsets are shared so others can use them to build their own trainers or menus. They were tested on firmware 14.42 with the listed game version. If you use them, please credit this repo.

- [BO2/OFFSETS.md](BO2/OFFSETS.md) — Black Ops II PPSA34502 v01.011.000
- [BO3/OFFSETS.md](BO3/OFFSETS.md) — Black Ops III CUSA02624 01.33
- [BOCW/OFFSETS.md](BOCW/OFFSETS.md) — Black Ops Cold War PPSA02050 v01.042.000
- [GTA5/OFFSETS.md](GTA5/OFFSETS.md) — GTA V PPSA01721

## Open source and contributing

This project is fully open source under the MIT licence - code, UI and offsets. Forks, pull requests and new offsets are welcome. Please credit the repo if you reuse the code, UI or offsets.

See [CONTRIBUTING.md](CONTRIBUTING.md).

## Safety tips

- Always click **Disconnect** and close the trainer before closing or switching games.
- Do not disconnect or drop port 744 mid-game. Leave ps5debug running until you have disconnected the trainer.
- If a write is refused, the trainer is protecting the game. Re-scan or reload the match instead of forcing it.

## Credits

- [ps5debug-NG](https://github.com/Pharaoh2k/ps5debug-NG) by Pharaoh2k, including the wire protocol notes
- [PS5Debug-studio](https://github.com/alfizari/PS5Debug-studio) (`ps5debug_client.py`) for protocol cross-checks
- [gta-v-ps5-menu](https://github.com/GronedWaffel/gta-v-ps5-menu) by GronedWaffel for PS5 GTA V offsets
- BO3 patch tables: d01v_9.00 and DeathRGH (CUSA02624 01.33 GoldHEN/etaHEN JSON)

Full GTA V source notes are in [GTA5/CREDITS.md](GTA5/CREDITS.md).

## License

[MIT](LICENSE) © 2026 ScruffyPoodle938
