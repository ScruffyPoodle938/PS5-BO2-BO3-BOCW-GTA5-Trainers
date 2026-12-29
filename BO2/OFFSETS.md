# Black Ops II offsets

These offsets are shared so others can use them to build their own trainers or menus. They were tested on PS5 firmware 14.42 with Black Ops II **PPSA34502** (UI version **v01.011.000**). If you use them, please credit this repo.

Addresses below are relative to the live process unless noted. Dvar objects are found by name at runtime; they are not fixed addresses. `index.html` has no extra offsets.

## Process and discovery

| Name | Offset/Address | Type/size | What it does | How it is resolved |
| --- | --- | --- | --- | --- |
| `TARGET_TITLE_ID` | `PPSA34502` | title ID string | Selects the BO2 process | `PROC_INFO` title ID on `codzm.elf`, `codmp.elf`, or `eboot.bin` |
| dvar pool window | `base + 0x2800000` .. `base + 0x2980000` | scan range | Fast path for dvar objects | Clamped to the live `.bss` map; falls back to full `.bss` |
| player scan window | `base + 0x16E0000` .. `base + 0x17A0000` | scan range | Fallback search for `g_entities` | Clamped to `.bss` when known bases miss |
| `KNOWN_GENTITIES` | `0x1738740`, `0x1739830`, `0x173D4D0`, `0x173C3E0` | eboot/module-relative | Candidate `g_entities` bases for Zombies | Tried as `base + offset` in `codzm.elf` |
| `KNOWN_GENTITIES_MP` | `0x173C3C0` | module-relative | Live 01.011 `codmp.elf` `g_entities[0]` | Tried as `base + offset` in Multiplayer |

## Dvar object (`DVAR_STRIDE` = `0x70`)

| Name | Offset/Address | Type/size | What it does | How it is resolved |
| --- | --- | --- | --- | --- |
| `DVAR_STRIDE` | `0x70` | struct size | Distance between dvar objects | Used after a name pointer hit |
| `DVAR_OFF_NAME` | `0x00` | pointer | Name string pointer | Field of the dvar object |
| `DVAR_OFF_FLAGS` | `0x18` | u32 | Dvar flags | Field of the dvar object |
| `DVAR_OFF_TYPE` | `0x1C` | u32 | Type tag | Must match `DVAR_TYPE_*` |
| `DVAR_OFF_CURRENT` | `0x28` | 4 bytes | Current value | Written on toggle; restored on OFF |
| `DVAR_OFF_LATCHED` | `0x38` | 4 bytes | Latched value | Written with current; restored on OFF |
| `DVAR_TYPE_BOOL` | `1` | type id | Bool dvar | Compared at `DVAR_OFF_TYPE` |
| `DVAR_TYPE_FLOAT` | `2` | type id | Float dvar | Compared at `DVAR_OFF_TYPE` |
| `DVAR_TYPE_INT` | `6` | type id | Int dvar | Compared at `DVAR_OFF_TYPE` |
| `DVAR_TYPE_ENUM` | `7` | type id | Enum dvar | Compared at `DVAR_OFF_TYPE` |

## Dvars (`DVAR_SPECS` / `MP_DVAR_SPECS`)

Each name is looked up in the live dvar pool. Zombies uses `DVAR_SPECS`. Multiplayer also scans `MP_DVAR_SPECS`.

| Name | Offset/Address | Type/size | What it does | How it is resolved |
| --- | --- | --- | --- | --- |
| `cg_fov` | name lookup | float | Field of view | Dvar pool scan |
| `cg_fovScale` | name lookup | float | FOV scale | Dvar pool scan |
| `player_sustainAmmo` | name lookup | bool | Infinite Ammo | Dvar pool scan |
| `player_sprintUnlimited` | name lookup | bool | Unlimited Sprint | Dvar pool scan |
| `player_clipSizeMultiplier` | name lookup | float | Clip size | Dvar pool scan |
| `player_meleeRange` | name lookup | float | Melee range | Dvar pool scan |
| `player_sprintSpeedScale` | name lookup | float | Sprint speed scale | Dvar pool scan |
| `g_speed` | name lookup | int | Player speed | Dvar pool scan |
| `jump_height` | name lookup | float | Jump height | Dvar pool scan |
| `bg_fallDamageMinHeight` | name lookup | float | Fall damage min | Dvar pool scan |
| `bg_fallDamageMaxHeight` | name lookup | float | Fall damage max | Dvar pool scan |
| `timescale` | name lookup | float | Game speed | Dvar pool scan |
| `r_fog` | name lookup | bool | Fog | Dvar pool scan |
| `perk_weapRateMultiplier` | name lookup | float | Fire rate perk | Dvar pool scan |
| `perk_weapReloadMultiplier` | name lookup | float | Reload perk | Dvar pool scan |
| `perk_weapSpreadMultiplier` | name lookup | float | Spread perk | Dvar pool scan |
| `g_ai` | name lookup | bool | Freeze Zombies (`g_ai 0`) | Dvar pool scan |
| `ai_disableSpawn` | name lookup | bool | No zombie spawns | Dvar pool scan |
| `cg_thirdPerson` | name lookup | int | Third person | Dvar pool scan |
| `bg_weaponBobMax` | name lookup | float | Weapon bob | Dvar pool scan |
| `cg_gun_x` | name lookup | float | Gun X position | Dvar pool scan |
| `g_compassShowEnemies` | name lookup | bool | Always-on UAV | MP dvar pool scan |
| `cg_drawThroughWalls` | name lookup | bool | Names through walls | MP dvar pool scan |
| `cg_enemyNameFadeIn` | name lookup | int | Enemy name fade in | MP dvar pool scan |
| `cg_enemyNameFadeOut` | name lookup | int | Enemy name fade out | MP dvar pool scan |
| `cg_overheadNamesMaxDist` | name lookup | float | Overhead name distance | MP dvar pool scan |
| `aim_lockon_enabled` | name lookup | bool | Lock-on enable | MP dvar pool scan |
| `aim_lockon_strength` | name lookup | float | Lock-on strength | MP dvar pool scan |
| `aim_lockon_region_width` | name lookup | float | Lock-on width | MP dvar pool scan |
| `aim_lockon_region_height` | name lookup | float | Lock-on height | MP dvar pool scan |
| `aim_autoaim_enabled` | name lookup | bool | Autoaim enable | MP dvar pool scan |
| `aim_autoaim_lerp` | name lookup | float | Autoaim lerp | MP dvar pool scan |
| `bg_viewKickScale` | name lookup | float | View kick scale | MP dvar pool scan |
| `bg_viewKickMax` | name lookup | float | View kick max | MP dvar pool scan |
| `jump_spreadAdd` | name lookup | float | Jump spread | MP dvar pool scan |
| `jump_slowdownEnable` | name lookup | bool | Jump slowdown | MP dvar pool scan |
| `bg_gravity` | name lookup | float | Gravity | MP dvar pool scan |
| `g_knockback` | name lookup | float | Knockback | MP dvar pool scan |
| `perk_weapAdsMultiplier` | name lookup | float | ADS speed | MP dvar pool scan |
| `perk_weapSwitchMultiplier` | name lookup | float | Weapon switch | MP dvar pool scan |
| `perk_bulletPenetrationMultiplier` | name lookup | float | Penetration | MP dvar pool scan |
| `perk_armorPiercing` | name lookup | float | Armor piercing | MP dvar pool scan |
| `player_breath_hold_time` | name lookup | float | Sniper breath | MP dvar pool scan |
| `perk_extraBreath` | name lookup | float | Extra breath | MP dvar pool scan |
| `bot_AllowGrenades` | name lookup | bool | Bot grenades | MP dvar pool scan |
| `r_fullbright` | name lookup | bool | Fullbright | MP dvar pool scan |
| `cg_drawFPS` | name lookup | enum | FPS counter | MP dvar pool scan |

## Player entity (`gentity`)

| Name | Offset/Address | Type/size | What it does | How it is resolved |
| --- | --- | --- | --- | --- |
| `GENTITY_SIZE` | `0x368` | struct size | `g_entities` stride | Slot `n` is `g_entities + n * GENTITY_SIZE` |
| `GENTITY_OFF_NUMBER` | `0x00` | int | Entity number | Field of `gentity` |
| `GENTITY_OFF_CLIENT` | `0x158` | pointer | `gclient` pointer | Field of `gentity` |
| `GENTITY_OFF_HEALTH` | `0x1C4` | int32 | Player health | Field of `gentity`; God Mode writes `GOD_HEALTH` |
| `MAX_PLAYER_SLOTS` | `18` | count | Player slots scanned | Walked from the chosen `g_entities` base |
| `GOD_HEALTH` | `10000` | int32 value | God Mode health lock | Written to `GENTITY_OFF_HEALTH` |

## Player client (`gclient`)

| Name | Offset/Address | Type/size | What it does | How it is resolved |
| --- | --- | --- | --- | --- |
| `GCLIENT_SIZE` | `0x57F8` | struct size | Live `g_clients` stride in `codzm.elf` | Used to validate neighbouring client pointers |
| `GCLIENT_OFF_CLIENTNUM` | `0x1A0` | int32 | Client number | Field of `gclient`; should match the entity slot |
| `GCLIENT_OFF_SCORE` | `0x55C8` | int32 | Zombies points | Field of `gclient`; verified from the live `codzm.elf` field table |
