# GTA V offsets

These offsets are shared so others can use them to build their own trainers or menus. They were tested on PS5 firmware 14.42 with GTA V **PPSA01721**. Some player-struct fields were first published for other PS5 builds and then checked on this title. If you use them, please credit this repo.

`index.html` has no extra offsets. Guided Scan locks (money, armor, ammo, and similar) are runtime addresses, not fixed offsets.

## Target and world

| Name | Offset/Address | Type/size | What it does | How it is resolved |
| --- | --- | --- | --- | --- |
| title ID | `PPSA01721` | title ID string | Selects GTA V | `PROC_INFO` on `eboot.bin` |
| `OFF_PLAYER_ROOT` | `0x56BEFA8` | eboot-relative pointer | World pointer slot | `eboot_base + OFF_PLAYER_ROOT` -> world |
| `OFF_WORLD_PED` | `0x08` | pointer | Player ped | `*(world + OFF_WORLD_PED)` |
| `OFF_WAYPOINT` | `0x50B5D50` | 3 floats | `g_WaypointPos` | `eboot_base + OFF_WAYPOINT` on PPSA01721 01.011.001 |
| `OFF_MONEY` | `0x41A04C0` | int32 | Story cash read | `eboot_base + OFF_MONEY`. Writes are disabled; this is the HUD previous-balance cache |
| `WORLD` | map bounds | floats | Teleport sanity box | X -4500..4500, Y -4500..8000, Z -200..1500 |
| `SIGTRAMP_START` | `0x800000000` | address | 14.x sigtramp start | Reads/writes of this page are refused |
| `SIGTRAMP_END` | `0x800000000 + 0x4000` | address | 14.x sigtramp end | Reads/writes of this page are refused |

## Player ped

| Name | Offset/Address | Type/size | What it does | How it is resolved |
| --- | --- | --- | --- | --- |
| `PED_READ_LEN` | `0x1098` | bytes | Ped blob length | Read from the located CPed |
| `OFF_VISIBLE` | `0x2C` | byte | Visibility | Ped field; `VISIBLE_BIT` `0x01` set while visible. Invisibility writes are disabled |
| `VISIBLE_BIT` | `0x01` | bit mask | Visible flag | Bit on `OFF_VISIBLE` |
| `OFF_NAV_GUESS` | `0x30` | pointer | `CNavigation*` | Ped field; live-verified on PPSA01721 01.011.001. Probe also walks `0x20`..`0x60` step 8 |
| `OFF_NAV_POS` | `0x50` | 3 floats | Position in navigation | `CNavigation + OFF_NAV_POS` |
| `OFF_POS_GUESS` | `0x90` | 3 floats | Entity position fallback | Ped field; live-verified |
| `OFF_FLAGS` | `0x158` | u32 | Entity flags | Ped field |
| `INVINCIBLE_BIT` | `0x100` | bit mask | God Mode / invincible | Bit on `OFF_FLAGS` |
| `OFF_HEALTH` | `0x250` | float | Health | Ped field; also used on the vehicle |
| `OFF_MAX_HEALTH` | `0x254` | float | Max health | Ped field; also used on the vehicle |
| `OFF_VEHICLE` | `0xCF0` | pointer | Current vehicle | Ped field; live-verified |
| `OFF_PLAYER_INFO` | `0x1088` | pointer | `CPlayerInfo*` | Ped field |
| `OFF_WEAPONS` | `0x1090` | pointer | Weapon inventory / manager | Ped field |
| `OFF_SEATBELT` | `0x141C` | byte | Seatbelt | Ped field; `SEATBELT_BIT` `0x01` |
| `SEATBELT_BIT` | `0x01` | bit mask | Seatbelt on | Bit on `OFF_SEATBELT` |
| `OFF_CFG_FLAGS` | `0x1424` | bitfield | `CPedConfigFlags` | Ped field; `-0x20` from PC b3095/b3258 `0x1444` |
| `NORAGDOLL_OFF1` | `OFF_CFG_FLAGS + 0x0D` (`0x1431`) | byte | No Ragdoll flags 106..110 | Ped field |
| `NORAGDOLL_MASK1` | `0x7C` | bit mask | vehicle/bullet/explosion/fire/elec | Mask on `NORAGDOLL_OFF1` |
| `NORAGDOLL_OFF2` | `OFF_CFG_FLAGS + 0x14` (`0x1438`) | byte | No Ragdoll flags 161,162,164,165 | Ped field |
| `NORAGDOLL_MASK2` | `0x36` | bit mask | melee/water/falling/rubber | Mask on `NORAGDOLL_OFF2` |
| armor | scan-derived | float | Armor | `ped + offset` only after Guided Scan lock sits inside the player struct (`0 < off < 0x2000`) |

## CPlayerInfo

| Name | Offset/Address | Type/size | What it does | How it is resolved |
| --- | --- | --- | --- | --- |
| `OFF_FRAME_FLAGS` | `0x280` | u32 | Frame flags | `CPlayerInfo` field; GronedWaffel 01.010.002 profile |
| `superjump` | `0x4000` | bit mask | Super Jump | Bit in `FRAME_BITS` |
| `fireammo` | `0x1000` | bit mask | Fire Ammo | Bit in `FRAME_BITS` |
| `OFF_WANTED_FLAG` | `0x8A0` | field | Wanted flag | `CPlayerInfo` field; writes disabled |
| `OFF_WANTED` | `0x8A4` | int32 | Wanted value | `CPlayerInfo` field; writes disabled |
| `OFF_WANTED_DISPLAY` | `0x8A8` | field | Wanted display | `CPlayerInfo` field; writes disabled |
| `KNOWN_RUN_OFFSETS` | `0xCB0`, `0xD00`, `0xD10` | float | Run multiplier candidates | `CPlayerInfo` field; differs per build |
| `OFF_SWIM_SPEED` | `0xCEC` | float | Swim multiplier | `CPlayerInfo` field; live-verified 1.0 |
| `OFF_RUN_SPEED` | `0xD10` | float | Run multiplier | `CPlayerInfo` field; read as 1.0 |
| `OFF_STAMINA` | `0xD14` | float | Stamina | `CPlayerInfo` field; read as 100.0 |
| `OFF_STAMINA_MAX` | `0xD18` | float | Max stamina | `CPlayerInfo` field; read as 100.0 |

## Weapons

| Name | Offset/Address | Type/size | What it does | How it is resolved |
| --- | --- | --- | --- | --- |
| `OFF_AMMO_FLAGS` | `0x71` | byte | Infinite ammo / clip flags | `*(ped + OFF_WEAPONS) + 0x71` |
| `AMMO_BIT` | `0x01` | bit mask | Infinite Ammo | Bit 0 of `OFF_AMMO_FLAGS` |
| `CLIP_BIT` | `0x02` | bit mask | No Reload / Infinite Clip | Bit 1 of `OFF_AMMO_FLAGS` |
| weapon manager | `ped + 0x1098` | pointer | Weapon manager | Pointer chain start used by weapon mods |
| weapon info | `weapon manager + 0x20` | pointer | Current weapon info | Second step of the chain; needs `0x2F8` readable bytes |
| spread | `0x74` | float | Weapon spread | Field of weapon info |
| damage | `0xB0` | float | Weapon damage | Field of weapon info |
| range | `0x28C` | float | Weapon range | Field of weapon info |
| recoil | `0x2F4` | float | Weapon recoil | Field of weapon info |

## Vehicle and handling

| Name | Offset/Address | Type/size | What it does | How it is resolved |
| --- | --- | --- | --- | --- |
| vehicle pointer | `ped + 0xCF0` | pointer | Current vehicle | Same as `OFF_VEHICLE` |
| vehicle health | `+0x250` / `+0x254` | float | Vehicle health / max | Same layout as the ped health fields |
| gravity | `veh + 0xC6C` | float | Car gravity | Field of `CVehicle` |
| handling pointer | `veh + 0x930` | pointer | Handling data | `CVehicle` field; needs `0xFC` readable bytes |
| drive | `handling + 0x4C` | float | Drive force | Handling field |
| brake | `handling + 0x6C` | float | Brake force | Handling field |
| deform | `handling + 0xC8` | float | Deformation damage | Handling field |
| collision | `handling + 0xF0` | float | Collision damage | Handling field |
| weapon | `handling + 0xF4` | float | Weapon damage to vehicle | Handling field |
| engine | `handling + 0xF8` | float | Engine damage | Handling field |

## Story Mode stats

| Name | Offset/Address | Type/size | What it does | How it is resolved |
| --- | --- | --- | --- | --- |
| `STAT_HASHES` | joaat(`SP0_STAMINA`) etc. | u32 hash | Stat table keys | Scan RW maps for the hash, then read the pointer at `hash + 8` |
| stat object vtable | `obj + 0x00` | pointer | Stat object check | Must point into `executable` / `eboot.bin` |
| encoded value | `obj + 0x0C` | u32 | Skill value | Decode/encode with XOR of `(obj + 0x0C) & 0xFFFFFFFF` |
| `SKILLS` | names | strings | Stamina, Shooting, Strength, Stealth, Flying, Driving, Lung Capacity, Special Ability | Combined with `CHARACTERS` |
| `CHARACTERS` | `SP0`, `SP1`, `SP2`, `MP0` | strings | Michael, Franklin, Trevor, MP Character | Combined with `SKILLS` |
