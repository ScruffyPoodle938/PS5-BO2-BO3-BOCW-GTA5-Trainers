# Black Ops Cold War offsets

These offsets are shared so others can use them to build their own trainers or menus. They were tested on PS5 firmware 14.42 with Black Ops Cold War **PPSA02050** version **01.042.000**. If you use them, please credit this repo.

All game offsets are fixed from the `eboot.bin` base, so they survive ASLR and restarts. `index.html` has no extra offsets.

## Target and world

| Name | Offset/Address | Type/size | What it does | How it is resolved |
| --- | --- | --- | --- | --- |
| `TARGET_TITLE_ID` | `PPSA02050` | title ID string | Selects Cold War | `PROC_INFO` on `eboot.bin` |
| `TARGET_VERSION` | `01.042.000` | version string | Offset set version | Documented target |
| `OFF_G_ENTITIES` | `0xB0466E0` | eboot-relative | `g_entities` array | `eboot_base + OFF_G_ENTITIES` |
| `ENT_STRIDE` | `0x5E8` | struct size | Entity stride | Slot `n` is `g_entities + n * ENT_STRIDE` |
| `PLAYER_SLOTS` | `4` | count | Player slots `g_entities[0..3]` | Index range |
| `ZOMBIE_LAST` | `96` | index | Last zombie slot scanned | One-Shot walks slots 4..96 |
| `OFF_G_CLIENTS` | `0xB7EBB60` | eboot-relative | `g_clients` fallback | Used when the live client pointer is invalid |
| `CLI_STRIDE` | `0xB970` | struct size | Client stride | Slot `n` is `g_clients + n * CLI_STRIDE` |
| `SIGTRAMP_START` | `0x800000000` | address | 14.x sigtramp start | Writes into this page are refused |
| `SIGTRAMP_END` | `0x800000000 + 0x4000` | address | 14.x sigtramp end | Writes into this page are refused |

## Player entity

| Name | Offset/Address | Type/size | What it does | How it is resolved |
| --- | --- | --- | --- | --- |
| `ENT_COORDS` | `0x10` | 3 floats | Player / entity position | Field of `gentity` |
| `ENT_CLIENT` | `0x2F8` | u64 pointer | Client pointer | Field of `gentity`; preferred client source |
| `ENT_HEALTH` | `0x390` | int32 | Health | Field of `gentity` |
| `ENT_MAX_HEALTH` | `0x394` | int32 | Max health | Field of `gentity` |

## Player client

| Name | Offset/Address | Type/size | What it does | How it is resolved |
| --- | --- | --- | --- | --- |
| `CLI_GOD` | `0xE67` | u8 | God Mode byte | Field of `gclient` |
| `GOD_BIT` | `0x80` | bit mask | God Mode bit | OR/AND on `CLI_GOD` |
| `CLI_NAME` | `0x5C1A` | ASCII | Player name | Field of `gclient` |
| `NAME_LEN` | `32` | bytes | Name read length | Read at `CLI_NAME` |
| `CLI_RUN_SPEED` | `0x5C70` | float | Run speed multiplier | Field of `gclient` |
| `CLI_POINTS` | `0x5D24` | int32 | Points / Essence | Field of `gclient` |

## Weapons / ammo

| Name | Offset/Address | Type/size | What it does | How it is resolved |
| --- | --- | --- | --- | --- |
| `clip1` | `0x1364` | int32 | Clip 1 ammo | `AMMO_SLOTS` field of `gclient` |
| `reserve1` | `0x136C` | int32 | Reserve 1 ammo | `AMMO_SLOTS` field of `gclient` |
| `reserve2` | `0x1374` | int32 | Reserve 2 ammo | `AMMO_SLOTS` field of `gclient` |
| `clip2` | `0x1378` | int32 | Clip 2 ammo | `AMMO_SLOTS` field of `gclient` |
| `equipment` | `0x13E4` | int32 | Equipment ammo | `AMMO_SLOTS` field of `gclient` |
