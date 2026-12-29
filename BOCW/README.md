# Black Ops Cold War (PPSA02050) Zombies Web Trainer

![Black Ops Cold War trainer web UI](../assets/screenshots/bocw.png)

PC web trainer for Call of Duty: Black Ops Cold War Zombies on a jailbroken PS5. Talks to ps5debug-NG on TCP port 744 and serves the control page on port 8762.

Title ID: **PPSA02050**  
Version: **v01.042.000**  
Web port: **8762**  
Scope: **offline Zombies only**

## Features

- Connect with PS5 IP and port 744
- Live player name, health, points (Essence), run speed, and position
- God Mode and Infinite Health
- Full Heal
- Run Speed 1.0x / 1.5x / 2.0x / 3.0x
- Infinite Ammo (tops up active slots only; empty slots are left alone)
- Points: +10,000 / +50,000 / +100,000 / set custom (0 to 9,999,999)
- One-Shot Zombies (entity slots 4-96 set to 1 health; player slots 0-3 are never touched)
- Teleport by X/Y/Z, fill from current position
- Save named teleport spots
- Activity log
- Disconnect restores God Mode and run speed

Reads and writes stay in read/write memory pages. Code pages are not patched.

## Setup

1. Jailbreak the PS5 and load **ps5debug-NG** so it is listening on port **744**.
2. Install Python 3.10 or newer on a Windows PC on the same network.
3. Edit `Launch-BOCW-Trainer.bat` and set `PS5_IP` to your console's address. The page IP field defaults to `192.168.1.100`.

## Launch

1. Start Black Ops Cold War and load an offline Zombies match.
2. Double-click `Launch-BOCW-Trainer.bat`. Open `http://127.0.0.1:8762` if the browser does not come up on its own.
3. Enter your PS5 IP, keep port 744, and click **Connect**.
4. Click **Disconnect** and close the trainer before closing or switching games.

## Known limitations / not working yet

- Offline Zombies only. Campaign and Multiplayer are not supported.
- Player tools need a live Zombies match. If the client struct is not readable, the trainer asks you to load into a match first.
- Infinite Ammo only tops up slots that already have ammo. Empty slots stay empty.
- One-Shot Zombies only touches entity slots 4-96. Player slots 0-3 are left alone.
- There is no Campaign, Multiplayer, or round/skip cheat set.

Offsets used by this trainer are listed in [OFFSETS.md](OFFSETS.md).

## Tests

```
python test_bocw_trainer.py
```
