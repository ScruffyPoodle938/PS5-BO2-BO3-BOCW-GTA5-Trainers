# Credits

ps5debug-NG v1.3.4 (official, firmware support through 14.42)
  https://github.com/Pharaoh2k/ps5debug-NG/releases/download/1.3.4/ps5debug-NG_v1.3.4.elf
  SHA-256 befc55b6209ebb3b51b820fe251a6ac6f7fb60f93ec20b3bda9c63a2b37cdc9d
  ELF magic 7F 45 4C 46, branding "ps5debug-NG by Pharaoh2k v1.3.4 [81ba2994a00813f8]"

Wire protocol: https://github.com/Pharaoh2k/ps5debug-NG/blob/main/PROTOCOL.md
  cross-checked with https://github.com/alfizari/PS5Debug-studio (ps5debug_client.py)

PS5 GTA V offsets: https://github.com/GronedWaffel/gta-v-ps5-menu
  health +0x250, max health +0x254, invincible +0x158 bit 0x100,
  CPlayerInfo* +0x1088, weapons* +0x1090, player = *(playerRoot + 8)
  run multiplier in CPlayerInfo: 0xCB0 (01.000.000), 0xD00 (01.005.000), 0xD10 (01.010.002)
