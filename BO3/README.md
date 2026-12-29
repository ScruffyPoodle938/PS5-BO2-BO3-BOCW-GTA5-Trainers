# Black Ops III (CUSA02624 01.33) Web Trainer

![Black Ops III trainer web UI](../assets/screenshots/bo3.png)

PC web trainer for Black Ops III on a jailbroken PS5. Talks to ps5debug-NG on TCP port 744 and serves the control page on port 8761.

Title ID: **CUSA02624**  
Version: **01.33**  
Web port: **8761**

## Features

- Infinite Health, All Client Godmode
- Infinite Ammo (no reload), Infinite Stack Ammo, All Client Infinite Ammo
- Grenade x99 + Ammo
- Max Score, plus live points: +10,000 / +50,000 / +100,000 / set custom
- Super Jump
- FPS Counter, Lagometer
- Re-Scan, Reset All, Connect / Disconnect
- Each toggle checks the live original bytes first. If they do not match this version, nothing is written.

Points and in-match detection look up the local player on the Zombies scoreboard. The names in `LOCAL_PLAYER_NAMES` default to `Player1` / `PlayerOne`. Set those to the name shown on your scoreboard.

## Setup

1. Jailbreak the PS5 and load **ps5debug-NG** so it is listening on port **744**.
2. Install Python 3.10 or newer on a Windows PC on the same network.
3. Edit `Launch-BO3-Trainer.bat` and set `PS5_IP` to your console's address.

## Launch

1. Close Black Ops II first, then start Black Ops III. This trainer uses port 8761 and does not share the BO2 trainer on 8760.
2. Double-click `Launch-BO3-Trainer.bat`. It opens `http://127.0.0.1:8761` and prints the phone LAN URL.
3. Click a cheat to turn it on or off. **Re-Scan** finds the game again. **Reset All** restores every original byte.
4. Click **Disconnect** and close the trainer before closing or switching games.

Patch tables used by this trainer are credited to d01v_9.00 and DeathRGH (CUSA02624 01.33 GoldHEN/etaHEN JSON).

## Known limitations / not working yet

- Built for CUSA02624 version 01.33 only. If live bytes do not match, that cheat stays unavailable and nothing is written.
- If a patch site reads back as zeros (execute-only or wrong address), the trainer refuses to write.
- Live points and in-match detection only work in Zombies, and only when the local name on the scoreboard matches `LOCAL_PLAYER_NAMES` (`Player1` / `PlayerOne` by default).
- There is no Campaign or Multiplayer points panel. The player readout shows **Not in match** until the Zombies scoreboard lists the local name.

Offsets used by this trainer are listed in [OFFSETS.md](OFFSETS.md).

## Tests

```
python test_bo3_trainer.py
```
