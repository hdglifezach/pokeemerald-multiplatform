# Follower sprites

`mon/NNN.bin` (national dex number; `_f` = female form, `_NN` = Unown letter) are the
HeartGold/SoulSilver-style overworld Pokémon sprites used by `src/rt_combat.c` for the
following and wild Pokémon. Format FMN1: "FMN1", width, height, 8 frames, flags, normal and
shiny 16-colour palettes, then 8 frames of 4bpp tiles (up, up, down, down, left, left, right, right).

Copied from pokeemerald-vita-3ds `assets/followers/mon`, which built them from Emerald 3DS
(ZallaxDev/emerald-3ds, poke-corpus, pokeheartgold). Those files are CC BY-NC-SA 4.0:
credit "Zallax and Emerald 3DS contributors", non-commercial use only.
