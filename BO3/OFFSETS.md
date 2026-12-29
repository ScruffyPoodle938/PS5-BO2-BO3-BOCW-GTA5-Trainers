# Black Ops III offsets

These offsets are shared so others can use them to build their own trainers or menus. They were tested on PS5 firmware 14.42 with Black Ops III **CUSA02624** version **01.33**. If you use them, please credit this repo.

Patch offsets are the hex values from the published CUSA02624 01.33 tables. The trainer tries three conventions and keeps one only when the original or already-patched bytes match:

- relative: `address = base + offset`
- absolute: `address = offset`
- absolute relocated: `address = base + (offset - 0x400000)`

`PS4_PREFERRED_BASE` is `0x400000`. `index.html` has no extra offsets.

## Player patches

| Name | Offset/Address | Type/size | What it does | How it is resolved |
| --- | --- | --- | --- | --- |
| `infinite_health` | `0x9A2F1F` | 8 code bytes | Infinite Health | d01v table; off `43898435C8020000`, on `9090909090909090` |
| `all_client_godmode` | `0xDA1E30` | 1 code byte | All Client Godmode | DeathRGH table; off `55`, on `C3` |

## Ammo patches

| Name | Offset/Address | Type/size | What it does | How it is resolved |
| --- | --- | --- | --- | --- |
| `infinite_ammo` | `0x1193E2A` | 3 code bytes | Infinite Ammo (no reload) | d01v table; off `448928`, on `909090` |
| `infinite_stack_ammo` | `0x1193AAC` | 2 code bytes | Infinite Stack Ammo | d01v table; off `8908`, on `9090` |
| `all_client_infinite_ammo` site 1 | `0x1593E2A` | 3 code bytes | All Client Infinite Ammo | DeathRGH table; off `448928`, on `909090` |
| `all_client_infinite_ammo` site 2 | `0xDADC88` | 2 code bytes | All Client Infinite Ammo | DeathRGH table; off `8918`, on `9090` |
| `grenade_99` cave | `0x151F800` | 22 code bytes | Grenade x99 + Ammo cave | d01v table; off zeros, on `41C6848E8406000063418B848E84060000E96737C7FF` |
| `grenade_99` hook | `0x1192F75` | 8 code bytes | Grenade x99 + Ammo hook | d01v table; off `418B848E84060000`, on `E986C83800909090` |

## Score patches and scoreboard

| Name | Offset/Address | Type/size | What it does | How it is resolved |
| --- | --- | --- | --- | --- |
| `max_score` cave | `0x151F820` | 16 code bytes | Max Score cave | d01v table; off zeros, on `B89F8601008983A46E0100E9F8F645FF`. Custom points rewrite the immediate at cave+1 |
| `max_score` hook | `0x97EF22` | 6 code bytes | Max Score hook | d01v table; off `8983A46E0100`, on `E9F908BA0090` |
| `SCOREBOARD_NAME_OFF` | `0x2FE8208` | eboot-relative | Zombies scoreboard names | `base + SCOREBOARD_NAME_OFF` |
| `SCOREBOARD_STRIDE` | `0xB0` | entry size | Distance between scoreboard slots | Slot `n` is name base + `n * 0xB0` |
| `SCOREBOARD_SLOTS` | `8` | count | Scoreboard slots read | One block of `8 * 0xB0` bytes |
| name field | `+0x00` in each slot | ASCII, up to 24 bytes | Player name | First 24 bytes of the slot, NUL-terminated |
| `SCOREBOARD_SCORE_DELTA` | `0x34` | int32 | Points / score | `name address + 0x34` |
| `LOCAL_PLAYER_NAMES` | n/a | name bytes | Local player match | Compared to scoreboard names; defaults `Player1`, `PlayerOne` |

## Movement and display patches

| Name | Offset/Address | Type/size | What it does | How it is resolved |
| --- | --- | --- | --- | --- |
| `super_jump` | `0x16B5FBC` | 4 code bytes | Super Jump | DeathRGH table; off `00001C42`, on `00C07944` |
| `fps_counter` | `0x9EEFCB` | 6 code bytes | FPS Counter | DeathRGH table; off `0F843A180000`, on `909090909090` |
| `lagometer` site 1 | `0x9F4B6F` | 2 code bytes | Lagometer | DeathRGH table; off `7415`, on `9090` |
| `lagometer` site 2 | `0x9F4B84` | 2 code bytes | Lagometer | DeathRGH table; off `740D`, on `EB0D` |

## Target

| Name | Offset/Address | Type/size | What it does | How it is resolved |
| --- | --- | --- | --- | --- |
| `TARGET_TITLE_ID` | `CUSA02624` | title ID string | Selects BO3 | `PROC_INFO` on `eboot.bin` |
| `TARGET_VERSION` | `01.33` | version string | Patch set version | Documented target; live bytes must match |
