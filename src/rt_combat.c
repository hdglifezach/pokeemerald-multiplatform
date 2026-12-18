#include "global.h"
#include <stdio.h>
char *getenv(const char *name);
#include "rt_combat.h"
#include "battle.h"
#include "battle_anim.h"
#include "battle_main.h"
#include "data.h"
#include "decompress.h"
#include "event_data.h"
#include "event_object_movement.h"
#include "field_player_avatar.h"
#include "field_screen_effect.h"
#include "field_weather.h"
#include "fieldmap.h"
#include "main.h"
#include "menu.h"
#include "overworld.h"
#include "palette.h"
#include "pokedex.h"
#include "pokemon.h"
#include "pokemon_icon.h"
#include "random.h"
#include "safari_zone.h"
#include "script.h"
#include "sound.h"
#include "sprite.h"
#include "string_util.h"
#include "text.h"
#include "window.h"
#include "constants/battle_anim.h"
#include "constants/battle_move_effects.h"
#include "constants/flags.h"
#include "constants/maps.h"
#include "constants/moves.h"
#include "constants/pokemon_icon.h"
#include "constants/rgb.h"
#include "constants/songs.h"
#include "constants/species.h"
#include "data/rt_minisprites.h"

// Positions are in the overworld sprite frame (the one object event sprites
// live in; screen = sprite.x + gSpriteCoordOffsetX), in 1/16 pixel units.
#define FX(px) ((s32)(px) << 4)
#define PX(fx) ((s16)((fx) >> 4))

#define MAX_PROJECTILES 6
#define MAX_MESSAGES 4
#define MESSAGE_FRAMES 80
#define FOLLOW_DIST 18
#define TELEPORT_DIST 120
#define ESCAPE_DIST 176
#define CHASE_DIST 112
#define ENEMY_REACH 22
#define CONTACT_RANGE 64
#define HIT_RADIUS 14
#define GLOBAL_COOLDOWN 18
#define LUNGE_FRAMES 16

// HUD lives on BG0 in tiles the overworld leaves free (0x220-0x3BF)
#define HUD_PALETTE 13
#define HUD_BASE_BLOCK 0x220

enum {
    WIN_ENEMY,
    WIN_ALLY,
    WIN_MOVES,
    WIN_MESSAGE,
    WIN_COUNT,
};

enum {
    COL_CLEAR,
    COL_WHITE,
    COL_SHADOW,
    COL_GRAY,
    COL_GREEN,
    COL_YELLOW,
    COL_RED,
    COL_EXP,
    COL_PANEL,
    COL_COOLDOWN,
    COL_BAR_BG,
    COL_BORDER,
};

enum {
    COMBAT_NONE,
    COMBAT_FIGHT,
    COMBAT_ENEMY_FAINTING,
    COMBAT_WRAP_UP,     // showing the last messages
    COMBAT_WHITEOUT,
};

enum {
    AI_WANDER,
    AI_CHASE,
    AI_FLEE,
};

struct RtcActor
{
    s32 x, y;
    u8 spriteId;
    u16 species;
    u32 personality;
    bool8 faceRight;
    u8 hurtTimer;
    s8 atkStage;
    s8 defStage;
    // contact-move lunge
    u8 lungeTimer;
    s32 lungeDx, lungeDy;
    u16 lungeMove;
    bool8 lungeResolved;
    bool8 moving;
    u8 walkFrame;
    u8 slot;        // 0 = ally, 1 = enemy (picks the sprite tags)
    bool8 usesMini;
    bool8 usesFmn;  // HGSS-style walking sprite from followers/mon
    u8 dir;         // DIR_SOUTH/NORTH/WEST/EAST
    u8 fmnSize;     // 32 or 64
    u8 shownFrame;
};

struct RtcProjectile
{
    bool8 active;
    bool8 fromAlly;
    u8 spriteId;
    u8 life;
    u16 move;
    u16 tag;
    s32 x, y, vx, vy;
};

struct RtcFxTag
{
    u16 tag;
    u8 size; // 8, 16 or 32
};

bool8 gRtCombatDebugRequest;

static u8 sCombatState;
static u8 sAiState;
static u8 sAiTimer;
static u8 sEnemyCooldown;
static u8 sFaintTimer;
static s32 sHomeX, sHomeY, sWanderX, sWanderY;
static u8 sMapGroup, sMapNum;
static struct Pokemon sEnemyMon;
static struct RtcActor sAlly = {.spriteId = SPRITE_NONE};
static struct RtcActor sEnemy = {.spriteId = SPRITE_NONE, .slot = 1};
static u8 sAllyPartyId = PARTY_SIZE;
static bool8 sAllyPlaced;
static u8 sMoveCooldown[MAX_MON_MOVES];
static u8 sMoveCooldownMax[MAX_MON_MOVES];
static u8 sGlobalCooldown;
static u8 sPrevKeys;
static struct RtcProjectile sProjectiles[MAX_PROJECTILES];
static u8 sImpactSpriteId = SPRITE_NONE;
static u8 sImpactTimer;
static u8 sMessages[MAX_MESSAGES][48];
static u8 sMessageCount;
static u8 sMessageTimer;
static u8 sWindowIds[WIN_COUNT] = {WINDOW_NONE, WINDOW_NONE, WINDOW_NONE, WINDOW_NONE};
static bool8 sHudShown;
static bool8 sHudDirty;
static bool8 sViewBuilt;
static u8 sHudTick;

static const u16 sHudPalette[16] =
{
    [COL_CLEAR]    = RGB(0, 0, 0),
    [COL_WHITE]    = RGB(31, 31, 31),
    [COL_SHADOW]   = RGB(5, 5, 7),
    [COL_GRAY]     = RGB(21, 22, 25),
    [COL_GREEN]    = RGB(6, 28, 10),
    [COL_YELLOW]   = RGB(30, 25, 3),
    [COL_RED]      = RGB(30, 6, 6),
    [COL_EXP]      = RGB(8, 20, 31),
    [COL_PANEL]    = RGB(3, 4, 9),
    [COL_COOLDOWN] = RGB(9, 11, 21),
    [COL_BAR_BG]   = RGB(11, 11, 13),
    [COL_BORDER]   = RGB(16, 18, 26),
};

static const u8 sTextColors[3] = {TEXT_COLOR_TRANSPARENT, COL_WHITE, COL_SHADOW};
static const u8 sDimTextColors[3] = {TEXT_COLOR_TRANSPARENT, COL_GRAY, COL_SHADOW};

static const struct WindowTemplate sHudWindowTemplates[WIN_COUNT] =
{
    [WIN_ENEMY]   = {.bg = 0, .tilemapLeft = 0,  .tilemapTop = 0,  .width = 11, .height = 3, .paletteNum = HUD_PALETTE, .baseBlock = HUD_BASE_BLOCK},
    [WIN_ALLY]    = {.bg = 0, .tilemapLeft = 19, .tilemapTop = 16, .width = 11, .height = 4, .paletteNum = HUD_PALETTE, .baseBlock = HUD_BASE_BLOCK + 33},
    [WIN_MOVES]   = {.bg = 0, .tilemapLeft = 0,  .tilemapTop = 14, .width = 12, .height = 6, .paletteNum = HUD_PALETTE, .baseBlock = HUD_BASE_BLOCK + 33 + 44},
    [WIN_MESSAGE] = {.bg = 0, .tilemapLeft = 12, .tilemapTop = 0,  .width = 18, .height = 2, .paletteNum = HUD_PALETTE, .baseBlock = HUD_BASE_BLOCK + 33 + 44 + 72},
};

static const u8 sText_KeyLB[] = _("LB");
static const u8 sText_KeyLT[] = _("LT");
static const u8 sText_KeyRB[] = _("RB");
static const u8 sText_KeyRT[] = _("RT");
static const u8 *const sKeyNames[MAX_MON_MOVES] = {sText_KeyLB, sText_KeyLT, sText_KeyRB, sText_KeyRT};
static const u8 sMoveKeyBits[MAX_MON_MOVES] = {RTC_KEY_LB, RTC_KEY_LT, RTC_KEY_RB, RTC_KEY_RT};

static const u8 sText_Lv[] = _("{LV}");
static const u8 sText_Wild[] = _("Wild ");
static const u8 sText_Appeared[] = _(" appeared!");
static const u8 sText_Fainted[] = _(" fainted!");
static const u8 sText_Fled[] = _(" fled!");
static const u8 sText_GotAway[] = _("Got away safely!");
static const u8 sText_Gained[] = _(" gained ");
static const u8 sText_Exp[] = _(" EXP!");
static const u8 sText_GrewTo[] = _(" grew to {LV}");
static const u8 sText_Learned[] = _(" learned ");
static const u8 sText_Go[] = _("Go! ");
static const u8 sText_NoPP[] = _("No PP left!");
static const u8 sText_Super[] = _("It's super effective!");
static const u8 sText_NotVery[] = _("It's not very effective...");
static const u8 sText_NoEffect[] = _("It doesn't affect ");
static const u8 sText_Critical[] = _("A critical hit!");
static const u8 sText_Missed[] = _("The attack missed!");
static const u8 sText_Rose[] = _(" rose!");
static const u8 sText_Fell[] = _(" fell!");
static const u8 sText_Attack[] = _("'s ATTACK");
static const u8 sText_Defense[] = _("'s DEFENSE");
static const u8 sText_Nothing[] = _("But nothing happened!");
static const u8 sText_NoMons[] = _("No more usable POKéMON!");
static const u8 sText_Bang[] = _("!");
static const u8 sText_Slash[] = _("/");
static const u8 sText_PP[] = _("PP");
static const u8 sText_Dash[] = _("-");

static const struct OamData sOam8 = {.shape = SPRITE_SHAPE(8x8), .size = SPRITE_SIZE(8x8)};
static const struct OamData sOam16 = {.shape = SPRITE_SHAPE(16x16), .size = SPRITE_SIZE(16x16)};
static const struct OamData sOam32 = {.shape = SPRITE_SHAPE(32x32), .size = SPRITE_SIZE(32x32)};
static const struct OamData sOam64 = {.shape = SPRITE_SHAPE(64x64), .size = SPRITE_SIZE(64x64)};

static void DestroyView(void);
static void ResetTrail(void);
static void EndCombat(void);

// ---------------------------------------------------------------------------
// Small helpers

static u32 ISqrt(u32 n)
{
    u32 r = 0, bit = 1u << 30;
    while (bit > n)
        bit >>= 2;
    while (bit != 0)
    {
        if (n >= r + bit)
        {
            n -= r + bit;
            r = (r >> 1) + bit;
        }
        else
        {
            r >>= 1;
        }
        bit >>= 2;
    }
    return r;
}

// Distance in whole pixels between two fixed-point points
static s32 DistPx(s32 ax, s32 ay, s32 bx, s32 by)
{
    s32 dx = PX(bx - ax), dy = PX(by - ay);
    return ISqrt(dx * dx + dy * dy);
}

// Moves (x,y) toward (tx,ty) by at most speed (fixed point)
static void StepToward(s32 *x, s32 *y, s32 tx, s32 ty, s32 speed)
{
    s32 dx = tx - *x, dy = ty - *y;
    s32 dist = ISqrt((u32)((dx >> 4) * (dx >> 4) + (dy >> 4) * (dy >> 4))) << 4;
    if (dist <= speed || dist == 0)
    {
        *x = tx;
        *y = ty;
        return;
    }
    *x += dx * speed / dist;
    *y += dy * speed / dist;
}

static struct Sprite *GetPlayerSprite(void)
{
    return &gSprites[gPlayerAvatar.spriteId];
}

static bool8 IsPointWalkable(s32 x, s32 y)
{
    s16 baseX, baseY;
    s32 mapX, mapY;

    SetSpritePosToMapCoords(0, 0, &baseX, &baseY);
    // The actor's feet sit in the tile whose top is at sprite.y
    mapX = (PX(x) - baseX);
    mapY = (PX(y) + 8 - baseY);
    mapX = (mapX < 0) ? (mapX - 15) / 16 : mapX / 16;
    mapY = (mapY < 0) ? (mapY - 15) / 16 : mapY / 16;
    return MapGridGetCollisionAt(mapX, mapY) == 0;
}

static struct Pokemon *GetAllyMon(void)
{
    if (sAllyPartyId >= PARTY_SIZE)
        return NULL;
    return &gPlayerParty[sAllyPartyId];
}

static u8 FindFirstAblePartyMon(void)
{
    u8 i;
    for (i = 0; i < PARTY_SIZE; i++)
    {
        u16 species = GetMonData(&gPlayerParty[i], MON_DATA_SPECIES);
        if (species != SPECIES_NONE
         && !GetMonData(&gPlayerParty[i], MON_DATA_IS_EGG)
         && GetMonData(&gPlayerParty[i], MON_DATA_HP) != 0)
            return i;
    }
    return PARTY_SIZE;
}

static void GetMonDisplayName(struct Pokemon *mon, u8 *dest)
{
    GetMonData(mon, MON_DATA_NICKNAME, dest);
    StringGet_Nickname(dest);
}

static void QueueMessage(const u8 *str)
{
    if (sMessageCount >= MAX_MESSAGES)
    {
        // drop the oldest one
        memmove(sMessages[0], sMessages[1], sizeof(sMessages[0]) * (MAX_MESSAGES - 1));
        sMessageCount = MAX_MESSAGES - 1;
    }
    StringCopyN(sMessages[sMessageCount], str, sizeof(sMessages[0]) - 1);
    sMessages[sMessageCount][sizeof(sMessages[0]) - 1] = EOS;
    if (sMessageCount == 0)
        sMessageTimer = MESSAGE_FRAMES;
    sMessageCount++;
    sHudDirty = TRUE;
}

// Builds "<a><b><c>" into a temp buffer and queues it
static void QueueMessage3(const u8 *a, const u8 *b, const u8 *c)
{
    u8 buf[64];
    StringCopy(buf, a);
    if (b != NULL)
        StringAppend(buf, b);
    if (c != NULL)
        StringAppend(buf, c);
    QueueMessage(buf);
}

// ---------------------------------------------------------------------------
// Damage (a lean Gen 3 formula that doesn't need the battle globals)

static u16 StatWithStage(u16 stat, s8 stage)
{
    if (stage >= 0)
        return stat * (2 + stage) / 2;
    return stat * 2 / (2 - stage);
}

static u16 GetTypeMultiplier(u8 moveType, u16 defSpecies)
{
    u16 mult = 10; // 10 = 1x
    s32 i = 0;
    u8 type1 = gSpeciesInfo[defSpecies].types[0];
    u8 type2 = gSpeciesInfo[defSpecies].types[1];

    while (TYPE_EFFECT_ATK_TYPE(i) != TYPE_ENDTABLE)
    {
        if (TYPE_EFFECT_ATK_TYPE(i) == TYPE_FORESIGHT)
        {
            i += 3;
            continue;
        }
        if (TYPE_EFFECT_ATK_TYPE(i) == moveType)
        {
            if (TYPE_EFFECT_DEF_TYPE(i) == type1)
                mult = mult * TYPE_EFFECT_MULTIPLIER(i) / 10;
            if (TYPE_EFFECT_DEF_TYPE(i) == type2 && type1 != type2)
                mult = mult * TYPE_EFFECT_MULTIPLIER(i) / 10;
        }
        i += 3;
    }
    return mult;
}

// Returns damage; *mult gets the type multiplier (10 = 1x), *crit is set on a critical hit
static u16 CalcDamage(struct Pokemon *atk, struct RtcActor *atkActor, struct Pokemon *def, struct RtcActor *defActor, u16 move, u16 *mult, bool8 *crit)
{
    const struct BattleMove *bm = &gBattleMoves[move];
    u16 atkSpecies = GetMonData(atk, MON_DATA_SPECIES);
    u16 defSpecies = GetMonData(def, MON_DATA_SPECIES);
    u8 level = GetMonData(atk, MON_DATA_LEVEL);
    u32 a, d, damage;

    *crit = FALSE;
    *mult = GetTypeMultiplier(bm->type, defSpecies);
    if (*mult == 0)
        return 0;

    switch (bm->effect)
    {
    case EFFECT_LEVEL_DAMAGE:
        return level;
    case EFFECT_SONICBOOM:
        return 20;
    case EFFECT_DRAGON_RAGE:
        return 40;
    }

    if (IS_TYPE_PHYSICAL(bm->type))
    {
        a = StatWithStage(GetMonData(atk, MON_DATA_ATK), atkActor->atkStage);
        d = StatWithStage(GetMonData(def, MON_DATA_DEF), defActor->defStage);
    }
    else
    {
        a = GetMonData(atk, MON_DATA_SPATK);
        d = GetMonData(def, MON_DATA_SPDEF);
    }
    if (d == 0)
        d = 1;

    damage = ((2 * level / 5 + 2) * bm->power * a / d) / 50 + 2;
    if ((Random() % 16) == 0)
    {
        *crit = TRUE;
        damage *= 2;
    }
    if (gSpeciesInfo[atkSpecies].types[0] == bm->type || gSpeciesInfo[atkSpecies].types[1] == bm->type)
        damage = damage * 15 / 10;
    damage = damage * *mult / 10;
    damage = damage * (85 + Random() % 16) / 100;
    if (damage == 0)
        damage = 1;
    return damage;
}

// ---------------------------------------------------------------------------
// Sprite palettes: the overworld leaves only slots 12-15 to tagged palettes and
// field effects (tall grass, sand...) often hold them, so make room when needed.

static bool8 IsPaletteSlotDrawn(u8 slot)
{
    u32 i;
    for (i = 0; i < MAX_SPRITES; i++)
    {
        if (gSprites[i].inUse && gSprites[i].oam.paletteNum == slot)
            return TRUE;
    }
    return FALSE;
}

// Frees one tagged palette no sprite is drawing with; FALSE if there is none
static bool8 FreeIdleSpritePalette(void)
{
    u8 slot;
    for (slot = gReservedSpritePaletteCount; slot < 16; slot++)
    {
        u16 tag = GetSpritePaletteTagByPaletteNum(slot);
        if (tag != TAG_NONE && !IsPaletteSlotDrawn(slot))
        {
            FreeSpritePaletteByTag(tag);
            return TRUE;
        }
    }
    return FALSE;
}

// Loads a palette under its tag, making room if the tagged slots are full.
// As a last resort it borrows an object-event slot no sprite is using
// (those are untagged, so the caller must set oam.paletteNum itself).
static u8 LoadActorPalette(const u16 *data, u16 tag)
{
    struct SpritePalette palette = {data, tag};
    u8 slot = LoadSpritePalette(&palette);

    while (slot == 0xFF && FreeIdleSpritePalette())
        slot = LoadSpritePalette(&palette);
    if (slot != 0xFF)
        return slot;
    for (slot = gReservedSpritePaletteCount - 1; slot > 1; slot--)
    {
        if (!IsPaletteSlotDrawn(slot))
        {
            LoadPalette(data, OBJ_PLTT_ID(slot), PLTT_SIZE_4BPP);
            return slot;
        }
    }
    return 0xFF;
}

// ---------------------------------------------------------------------------
// Effect sprites (battle animation graphics reused on the map)

static struct RtcFxTag GetMoveFx(u16 move)
{
    struct RtcFxTag fx;
    switch (gBattleMoves[move].type)
    {
    case TYPE_FIRE:     fx.tag = ANIM_TAG_SMALL_EMBER;   fx.size = 32; break;
    case TYPE_WATER:    fx.tag = ANIM_TAG_WATER_ORB;     fx.size = 16; break;
    case TYPE_ELECTRIC: fx.tag = ANIM_TAG_SPARK_2;       fx.size = 16; break;
    case TYPE_GRASS:    fx.tag = ANIM_TAG_LEAF;          fx.size = 16; break;
    case TYPE_POISON:   fx.tag = ANIM_TAG_POISON_BUBBLE; fx.size = 16; break;
    case TYPE_ROCK:
    case TYPE_GROUND:   fx.tag = ANIM_TAG_ROCKS;         fx.size = 32; break;
    case TYPE_ICE:      fx.tag = ANIM_TAG_ICE_CRYSTALS;  fx.size = 8;  break;
    case TYPE_GHOST:
    case TYPE_DARK:
    case TYPE_PSYCHIC:  fx.tag = ANIM_TAG_SHADOW_BALL;   fx.size = 32; break;
    default:            fx.tag = ANIM_TAG_IMPACT;        fx.size = 32; break;
    }
    return fx;
}

static bool8 LoadFxGfx(u16 tag)
{
    if (GetSpriteTileStartByTag(tag) == 0xFFFF)
    {
        LoadCompressedSpriteSheetUsingHeap(&gBattleAnimPicTable[GET_TRUE_SPRITE_INDEX(tag)]);
        if (GetSpriteTileStartByTag(tag) == 0xFFFF)
            return FALSE;
    }
    if (IndexOfSpritePaletteTag(tag) == 0xFF)
    {
        LoadCompressedSpritePaletteUsingHeap(&gBattleAnimPaletteTable[GET_TRUE_SPRITE_INDEX(tag)]);
        if (IndexOfSpritePaletteTag(tag) == 0xFF && FreeIdleSpritePalette())
            LoadCompressedSpritePaletteUsingHeap(&gBattleAnimPaletteTable[GET_TRUE_SPRITE_INDEX(tag)]);
        if (IndexOfSpritePaletteTag(tag) == 0xFF)
            return FALSE;
        UpdateSpritePaletteWithWeather(IndexOfSpritePaletteTag(tag));
    }
    return TRUE;
}

static u8 CreateFxSprite(u16 tag, u8 size, s32 x, s32 y)
{
    struct SpriteTemplate template;
    u8 spriteId;

    if (!LoadFxGfx(tag))
        return SPRITE_NONE;

    template.tileTag = tag;
    template.paletteTag = tag;
    template.oam = (size == 8) ? &sOam8 : (size == 16) ? &sOam16 : &sOam32;
    template.anims = gDummySpriteAnimTable;
    template.images = NULL;
    template.affineAnims = gDummySpriteAffineAnimTable;
    template.callback = SpriteCallbackDummy;

    spriteId = CreateSprite(&template, PX(x), PX(y) - 6, 1);
    if (spriteId == MAX_SPRITES)
        return SPRITE_NONE;
    gSprites[spriteId].coordOffsetEnabled = TRUE;
    gSprites[spriteId].oam.priority = GetPlayerSprite()->oam.priority;
    return spriteId;
}

static void FreeFxGfx(void)
{
    static const u16 sTags[] = {
        ANIM_TAG_SMALL_EMBER, ANIM_TAG_WATER_ORB, ANIM_TAG_SPARK_2, ANIM_TAG_LEAF, ANIM_TAG_POISON_BUBBLE,
        ANIM_TAG_ROCKS, ANIM_TAG_ICE_CRYSTALS, ANIM_TAG_SHADOW_BALL, ANIM_TAG_IMPACT,
    };
    u8 i;
    for (i = 0; i < ARRAY_COUNT(sTags); i++)
    {
        if (GetSpriteTileStartByTag(sTags[i]) != 0xFFFF)
            FreeSpriteTilesByTag(sTags[i]);
        if (IndexOfSpritePaletteTag(sTags[i]) != 0xFF)
            FreeSpritePaletteByTag(sTags[i]);
    }
}

static void ShowImpact(s32 x, s32 y)
{
    if (sImpactSpriteId != SPRITE_NONE)
        DestroySprite(&gSprites[sImpactSpriteId]);
    sImpactSpriteId = CreateFxSprite(ANIM_TAG_IMPACT, 32, x, y);
    sImpactTimer = 10;
}

static void DestroyProjectile(struct RtcProjectile *p)
{
    if (p->spriteId != SPRITE_NONE)
        DestroySprite(&gSprites[p->spriteId]);
    p->spriteId = SPRITE_NONE;
    p->active = FALSE;
}

static void FireProjectile(bool8 fromAlly, struct RtcActor *from, struct RtcActor *to, u16 move)
{
    u8 i;
    struct RtcFxTag fx = GetMoveFx(move);
    s32 dist;

    for (i = 0; i < MAX_PROJECTILES; i++)
    {
        if (!sProjectiles[i].active)
            break;
    }
    if (i == MAX_PROJECTILES)
        return;

    sProjectiles[i].active = TRUE;
    sProjectiles[i].fromAlly = fromAlly;
    sProjectiles[i].move = move;
    sProjectiles[i].tag = fx.tag;
    sProjectiles[i].x = from->x;
    sProjectiles[i].y = from->y;
    sProjectiles[i].life = 60;
    dist = DistPx(from->x, from->y, to->x, to->y);
    if (dist == 0)
        dist = 1;
    // 3 px per frame
    sProjectiles[i].vx = (to->x - from->x) * 3 / dist;
    sProjectiles[i].vy = (to->y - from->y) * 3 / dist;
    sProjectiles[i].spriteId = CreateFxSprite(fx.tag, fx.size, from->x, from->y);
}

// ---------------------------------------------------------------------------
// Mon sprites

// Follower sprite files (followers/mon/NNN.bin, FMN1): "FMN1", width, height,
// 8 frames, flags, normal + shiny palettes, then the frames as 4bpp tiles in
// the order up, up, down, down, left, left, right, right.
#define FMN_HEADER   8
#define FMN_PALETTES (2 * 16 * 2)
#define FMN_FRAMES   8
#define FMN_MAX_SIZE (FMN_HEADER + FMN_PALETTES + FMN_FRAMES * 64 * 64 / 2)

static u8 sFmnFiles[2][FMN_MAX_SIZE];

static bool8 ReadFmnFile(u8 *buf, const char *key)
{
    char path[48];
    FILE *f;
    size_t size;
    u8 w, h;

    snprintf(path, sizeof(path), "followers/mon/%s.bin", key);
    f = fopen(path, "rb");
    if (f == NULL)
        return FALSE;
    size = fread(buf, 1, FMN_MAX_SIZE, f);
    fclose(f);
    if (size < FMN_HEADER + FMN_PALETTES || memcmp(buf, "FMN1", 4) != 0 || buf[6] != FMN_FRAMES)
        return FALSE;
    w = buf[4];
    h = buf[5];
    if (!((w == 32 && h == 32) || (w == 64 && h == 64)))
        return FALSE;
    return size >= FMN_HEADER + FMN_PALETTES + FMN_FRAMES * (u32)w * h / 2;
}

static bool8 LoadFmn(struct RtcActor *actor)
{
    u8 *buf = sFmnFiles[actor->slot];
    u16 national;
    char key[12];

    if (actor->species == SPECIES_NONE || actor->species >= NUM_SPECIES)
        return FALSE;
    national = SpeciesToNationalPokedexNum(actor->species);
    if (national == 0)
        return FALSE;
    if (actor->species == SPECIES_UNOWN && GET_UNOWN_LETTER(actor->personality) != 0)
    {
        snprintf(key, sizeof(key), "%03u_%02u", national, (unsigned)GET_UNOWN_LETTER(actor->personality));
        if (ReadFmnFile(buf, key))
            goto loaded;
    }
    if (GetGenderFromSpeciesAndPersonality(actor->species, actor->personality) == MON_FEMALE)
    {
        snprintf(key, sizeof(key), "%03u_f", national);
        if (ReadFmnFile(buf, key))
            goto loaded;
    }
    snprintf(key, sizeof(key), "%03u", national);
    if (!ReadFmnFile(buf, key))
        return FALSE;
loaded:
    actor->fmnSize = buf[4];
    return TRUE;
}

static u8 FmnFrameFor(struct RtcActor *actor)
{
    u8 base;
    switch (actor->dir)
    {
    case DIR_NORTH: base = 0; break;
    case DIR_WEST:  base = 4; break;
    case DIR_EAST:  base = 6; break;
    default:        base = 2; break;
    }
    // two frames a direction, both shown while walking
    return base + (actor->moving ? ((actor->walkFrame >> 3) & 1) : 0);
}

static const u8 *FmnFrameData(struct RtcActor *actor, u8 frame)
{
    u32 frameBytes = (u32)actor->fmnSize * actor->fmnSize / 2;
    return sFmnFiles[actor->slot] + FMN_HEADER + FMN_PALETTES + frame * frameBytes;
}

#define MINI_TAG_BASE 0x5200

static void DestroyActorSprite(struct RtcActor *actor)
{
    if (actor->spriteId != SPRITE_NONE)
    {
        if (actor->usesMini || actor->usesFmn)
        {
            u16 tag = MINI_TAG_BASE + actor->slot;
            DestroySprite(&gSprites[actor->spriteId]);
            FreeSpriteTilesByTag(tag);
            FreeSpritePaletteByTag(tag);
        }
        else
        {
            FreeAndDestroyMonIconSprite(&gSprites[actor->spriteId]);
        }
    }
    actor->spriteId = SPRITE_NONE;
}

static u8 CreateTaggedSprite(struct RtcActor *actor, const void *gfx, u16 gfxSize, const u16 *pal, const struct OamData *oam)
{
    u16 tag = MINI_TAG_BASE + actor->slot;
    struct SpriteSheet sheet = {gfx, gfxSize, tag};
    struct SpriteTemplate template = {
        .tileTag = tag,
        .paletteTag = TAG_NONE,
        .oam = oam,
        .anims = gDummySpriteAnimTable,
        .images = NULL,
        .affineAnims = gDummySpriteAffineAnimTable,
        .callback = SpriteCallbackDummy,
    };

    u8 spriteId, palSlot;

    FreeSpriteTilesByTag(tag);
    FreeSpritePaletteByTag(tag);
    LoadSpriteSheet(&sheet);
    palSlot = LoadActorPalette(pal, tag);
    spriteId = CreateSprite(&template, PX(actor->x), PX(actor->y), 3);
    if (spriteId != MAX_SPRITES && palSlot != 0xFF)
        gSprites[spriteId].oam.paletteNum = palSlot;
    return spriteId;
}

static void CreateActorSprite(struct RtcActor *actor)
{
    u8 spriteId;
    struct Pokemon *mon = (actor->slot == 0) ? GetAllyMon() : &sEnemyMon;

    actor->usesFmn = LoadFmn(actor);
    actor->usesMini = !actor->usesFmn && actor->species < NUM_SPECIES && sMiniSprites[actor->species].gfx != NULL;
    if (actor->usesFmn)
    {
        // the overworld walking sprite, with its shiny palette when it is one
        const u16 *pal = (const u16 *)(sFmnFiles[actor->slot] + FMN_HEADER + ((mon != NULL && IsMonShiny(mon)) ? 32 : 0));
        actor->shownFrame = FmnFrameFor(actor);
        spriteId = CreateTaggedSprite(actor, FmnFrameData(actor, actor->shownFrame), actor->fmnSize * actor->fmnSize / 2, pal,
                                      actor->fmnSize == 64 ? &sOam64 : &sOam32);
    }
    else if (actor->usesMini)
    {
        // real-colour 32x32 sprite made from the battle art (tools/rt_minisprites.py)
        spriteId = CreateTaggedSprite(actor, sMiniSprites[actor->species].gfx, 32 * 32 / 2, sMiniSprites[actor->species].pal, &sOam32);
    }
    else
    {
        LoadMonIconPalette(actor->species);
        spriteId = CreateMonIcon(actor->species, SpriteCB_MonIcon, PX(actor->x), PX(actor->y), 3, actor->personality, TRUE);
    }
    if (spriteId == MAX_SPRITES)
    {
        actor->spriteId = SPRITE_NONE;
        return;
    }
    gSprites[spriteId].coordOffsetEnabled = TRUE;
    gSprites[spriteId].oam.priority = GetPlayerSprite()->oam.priority;
    actor->spriteId = spriteId;
}

// Faces the way (dx, dy) points
static void FaceToward(struct RtcActor *actor, s32 dx, s32 dy)
{
    if (dx == 0 && dy == 0)
        return;
    if ((dx < 0 ? -dx : dx) > (dy < 0 ? -dy : dy))
        actor->dir = (dx > 0) ? DIR_EAST : DIR_WEST;
    else
        actor->dir = (dy > 0) ? DIR_SOUTH : DIR_NORTH;
    if (dx != 0)
        actor->faceRight = (dx > 0);
}

static void SyncActorSprite(struct RtcActor *actor, bool8 visible)
{
    struct Sprite *sprite, *player = GetPlayerSprite();

    if (actor->spriteId == SPRITE_NONE)
        return;

    sprite = &gSprites[actor->spriteId];
    sprite->x = PX(actor->x);
    sprite->y = PX(actor->y);
    sprite->x2 = 0;
    sprite->y2 = 0;
    if (actor->usesFmn)
    {
        u8 frame = FmnFrameFor(actor);
        if (actor->fmnSize == 64)
            sprite->y -= 16; // keep the feet on the same tile as a 32x32 one
        if (frame != actor->shownFrame)
        {
            u16 tileStart = GetSpriteTileStartByTag(MINI_TAG_BASE + actor->slot);
            if (tileStart != 0xFFFF)
                CpuCopy16(FmnFrameData(actor, frame), (u8 *)OBJ_VRAM0 + tileStart * TILE_SIZE_4BPP, actor->fmnSize * actor->fmnSize / 2);
            actor->shownFrame = frame;
        }
    }
    if (actor->lungeTimer != 0)
    {
        // out and back: peak at the middle of the lunge
        s32 t = (actor->lungeTimer > LUNGE_FRAMES / 2) ? (LUNGE_FRAMES - actor->lungeTimer) : actor->lungeTimer;
        sprite->x2 = PX(actor->lungeDx * t / (LUNGE_FRAMES / 2));
        sprite->y2 = PX(actor->lungeDy * t / (LUNGE_FRAMES / 2));
    }
    if (!actor->moving && actor->usesMini && actor->lungeTimer == 0)
        sprite->y2 += ((gMain.vblankCounter1 >> 4) & 1) ? -1 : 0;
    if (actor->moving && actor->lungeTimer == 0 && !actor->usesFmn)
    {
        // little hop while walking: the icons only have a 2-frame idle bob
        static const s8 sHop[8] = {0, -1, -2, -3, -3, -2, -1, 0};
        sprite->y2 += sHop[(actor->walkFrame >> 1) & 7];
    }
    sprite->oam.priority = player->oam.priority;
    sprite->subpriority = (sprite->y + sprite->y2 >= player->y) ? player->subpriority - 1 : player->subpriority + 1;
    // walking sprites have real left/right frames; the others are flipped
    sprite->hFlip = actor->usesFmn ? FALSE : actor->faceRight;
    sprite->oam.matrixNum = sprite->hFlip ? ST_OAM_HFLIP : 0;
    sprite->invisible = !visible || player->invisible || (actor->hurtTimer & 2);
}

// ---------------------------------------------------------------------------
// HUD

static void DrawBar(u8 windowId, u16 x, u16 y, u16 width, u16 height, u32 value, u32 max, u8 color)
{
    u32 filled = (max == 0) ? 0 : value * width / max;
    if (value != 0 && filled == 0)
        filled = 1;
    FillWindowPixelRect(windowId, PIXEL_FILL(COL_BAR_BG), x, y, width, height);
    if (filled != 0)
        FillWindowPixelRect(windowId, PIXEL_FILL(color), x, y, filled, height);
}

static u8 HpColor(u32 hp, u32 maxHp)
{
    if (hp * 2 > maxHp)
        return COL_GREEN;
    if (hp * 5 > maxHp)
        return COL_YELLOW;
    return COL_RED;
}

static void PrintNameAndLevel(u8 windowId, const u8 *name, u8 level)
{
    u8 buf[24];
    u8 *end;

    AddTextPrinterParameterized3(windowId, FONT_SMALL, 3, 0, sTextColors, TEXT_SKIP_DRAW, name);
    end = StringCopy(buf, sText_Lv);
    ConvertIntToDecimalStringN(end, level, STR_CONV_MODE_LEFT_ALIGN, 3);
    AddTextPrinterParameterized3(windowId, FONT_SMALL, 62, 0, sTextColors, TEXT_SKIP_DRAW, buf);
}

static void DrawPanelFrame(u8 windowId)
{
    u16 w = gWindows[windowId].window.width * 8, h = gWindows[windowId].window.height * 8;
    FillWindowPixelBuffer(windowId, PIXEL_FILL(COL_PANEL));
    FillWindowPixelRect(windowId, PIXEL_FILL(COL_BORDER), 0, 0, w, 1);
    FillWindowPixelRect(windowId, PIXEL_FILL(COL_BORDER), 0, h - 1, w, 1);
    FillWindowPixelRect(windowId, PIXEL_FILL(COL_BORDER), 0, 0, 1, h);
    FillWindowPixelRect(windowId, PIXEL_FILL(COL_BORDER), w - 1, 0, 1, h);
}

static void DrawEnemyWindow(void)
{
    u8 win = sWindowIds[WIN_ENEMY];
    u16 hp = GetMonData(&sEnemyMon, MON_DATA_HP), maxHp = GetMonData(&sEnemyMon, MON_DATA_MAX_HP);

    DrawPanelFrame(win);
    PrintNameAndLevel(win, gSpeciesNames[sEnemy.species], GetMonData(&sEnemyMon, MON_DATA_LEVEL));
    DrawBar(win, 4, 15, 80, 4, hp, maxHp, HpColor(hp, maxHp));
}

static void DrawAllyWindow(void)
{
    u8 win = sWindowIds[WIN_ALLY];
    struct Pokemon *mon = GetAllyMon();
    u8 name[POKEMON_NAME_LENGTH + 2];
    u8 buf[24];
    u8 *end;
    u16 hp, maxHp, species;
    u8 level;
    u32 expNow, expLo, expHi;

    DrawPanelFrame(win);
    if (mon == NULL)
        return;
    species = GetMonData(mon, MON_DATA_SPECIES);
    level = GetMonData(mon, MON_DATA_LEVEL);
    hp = GetMonData(mon, MON_DATA_HP);
    maxHp = GetMonData(mon, MON_DATA_MAX_HP);
    GetMonDisplayName(mon, name);
    PrintNameAndLevel(win, name, level);
    DrawBar(win, 4, 14, 80, 4, hp, maxHp, HpColor(hp, maxHp));

    end = ConvertIntToDecimalStringN(buf, hp, STR_CONV_MODE_RIGHT_ALIGN, 3);
    end = StringCopy(end, sText_Slash);
    ConvertIntToDecimalStringN(end, maxHp, STR_CONV_MODE_LEFT_ALIGN, 3);
    AddTextPrinterParameterized3(win, FONT_SMALL, 40, 17, sTextColors, TEXT_SKIP_DRAW, buf);

    expNow = GetMonData(mon, MON_DATA_EXP);
    if (level < MAX_LEVEL)
    {
        expLo = gExperienceTables[gSpeciesInfo[species].growthRate][level];
        expHi = gExperienceTables[gSpeciesInfo[species].growthRate][level + 1];
        DrawBar(win, 4, 28, 80, 2, expNow - expLo, expHi - expLo, COL_EXP);
    }
}

static void DrawMovesWindow(void)
{
    u8 win = sWindowIds[WIN_MOVES];
    struct Pokemon *mon = GetAllyMon();
    u8 i;
    u8 buf[16];

    DrawPanelFrame(win);
    if (mon == NULL)
        return;
    for (i = 0; i < MAX_MON_MOVES; i++)
    {
        u16 move = GetMonData(mon, MON_DATA_MOVE1 + i);
        u8 pp = GetMonData(mon, MON_DATA_PP1 + i);
        u16 y = 1 + i * 12;
        const u8 *colors = (sMoveCooldown[i] != 0 || pp == 0) ? sDimTextColors : sTextColors;

        if (sMoveCooldown[i] != 0 && sMoveCooldownMax[i] != 0)
            FillWindowPixelRect(win, PIXEL_FILL(COL_COOLDOWN), 1, y, 94 * sMoveCooldown[i] / sMoveCooldownMax[i], 11);

        AddTextPrinterParameterized3(win, FONT_SMALL, 3, y - 1, sDimTextColors, TEXT_SKIP_DRAW, sKeyNames[i]);
        if (move == MOVE_NONE)
        {
            AddTextPrinterParameterized3(win, FONT_SMALL, 17, y - 1, sDimTextColors, TEXT_SKIP_DRAW, sText_Dash);
            continue;
        }
        AddTextPrinterParameterized3(win, FONT_SMALL, 17, y - 1, colors, TEXT_SKIP_DRAW, gMoveNames[move]);
        ConvertIntToDecimalStringN(buf, pp, STR_CONV_MODE_RIGHT_ALIGN, 2);
        AddTextPrinterParameterized3(win, FONT_SMALL, 80, y - 1, colors, TEXT_SKIP_DRAW, buf);
    }
}

static void DrawMessageWindow(void)
{
    u8 win = sWindowIds[WIN_MESSAGE];
    if (sMessageCount == 0)
    {
        FillWindowPixelBuffer(win, PIXEL_FILL(COL_CLEAR));
        return;
    }
    DrawPanelFrame(win);
    AddTextPrinterParameterized3(win, FONT_SMALL, 4, 1, sTextColors, TEXT_SKIP_DRAW, sMessages[0]);
}

static bool8 IsOurWindow(u8 id, u8 which)
{
    return id != WINDOW_NONE
        && gWindows[id].tileData != NULL
        && gWindows[id].window.bg == sHudWindowTemplates[which].bg
        && gWindows[id].window.baseBlock == sHudWindowTemplates[which].baseBlock;
}

static void CreateHudWindows(void)
{
    u8 i;
    LoadPalette(sHudPalette, BG_PLTT_ID(HUD_PALETTE), PLTT_SIZE_4BPP);
    for (i = 0; i < WIN_COUNT; i++)
    {
        if (!IsOurWindow(sWindowIds[i], i))
            sWindowIds[i] = AddWindow(&sHudWindowTemplates[i]);
    }
    sHudShown = FALSE;
    sHudDirty = TRUE;
}

static void RemoveHudWindows(void)
{
    u8 i;
    for (i = 0; i < WIN_COUNT; i++)
    {
        if (IsOurWindow(sWindowIds[i], i))
        {
            ClearWindowTilemap(sWindowIds[i]);
            CopyWindowToVram(sWindowIds[i], COPYWIN_MAP);
            RemoveWindow(sWindowIds[i]);
        }
        sWindowIds[i] = WINDOW_NONE;
    }
    sHudShown = FALSE;
}

static void SetHudShown(bool8 show)
{
    u8 i;
    if (show == sHudShown)
        return;
    for (i = 0; i < WIN_COUNT; i++)
    {
        if (!IsOurWindow(sWindowIds[i], i))
            continue;
        if (show)
            PutWindowTilemap(sWindowIds[i]);
        else
            ClearWindowTilemap(sWindowIds[i]);
        CopyWindowToVram(sWindowIds[i], COPYWIN_MAP);
    }
    sHudShown = show;
    sHudDirty = TRUE;
}

static void RedrawHud(void)
{
    u8 i;
    for (i = 0; i < WIN_COUNT; i++)
    {
        if (!IsOurWindow(sWindowIds[i], i))
            return;
    }
    DrawEnemyWindow();
    DrawAllyWindow();
    DrawMovesWindow();
    DrawMessageWindow();
    for (i = 0; i < WIN_COUNT; i++)
        CopyWindowToVram(sWindowIds[i], COPYWIN_GFX);
    sHudDirty = FALSE;
}

// ---------------------------------------------------------------------------
// View: everything that is wiped when the map reloads (sprites, windows)

static void DestroyView(void)
{
    u8 i;
    DestroyActorSprite(&sAlly);
    DestroyActorSprite(&sEnemy);
    for (i = 0; i < MAX_PROJECTILES; i++)
        DestroyProjectile(&sProjectiles[i]);
    if (sImpactSpriteId != SPRITE_NONE)
        DestroySprite(&gSprites[sImpactSpriteId]);
    sImpactSpriteId = SPRITE_NONE;
    RemoveHudWindows();
    sViewBuilt = FALSE;
}

void RtCombat_OnSpritesReset(void)
{
    u8 i;
    // the sprites are already gone; just forget their ids
    sAlly.spriteId = SPRITE_NONE;
    sEnemy.spriteId = SPRITE_NONE;
    sImpactSpriteId = SPRITE_NONE;
    for (i = 0; i < MAX_PROJECTILES; i++)
    {
        sProjectiles[i].spriteId = SPRITE_NONE;
        sProjectiles[i].active = FALSE;
    }
    sViewBuilt = FALSE;
    sAllyPlaced = FALSE;
    ResetTrail();
}

static void BuildView(void)
{
    if (sAllyPartyId < PARTY_SIZE && sAlly.spriteId == SPRITE_NONE)
        CreateActorSprite(&sAlly);
    if (sCombatState != COMBAT_NONE && sEnemy.spriteId == SPRITE_NONE)
        CreateActorSprite(&sEnemy);
    if (sCombatState != COMBAT_NONE)
        CreateHudWindows();
    sViewBuilt = TRUE;
}

// ---------------------------------------------------------------------------
// Ally (the follower)

static void RefreshAlly(void)
{
    u8 partyId = FindFirstAblePartyMon();
    u16 species = SPECIES_NONE;
    u32 personality = 0;

    if (partyId < PARTY_SIZE)
    {
        species = GetMonData(&gPlayerParty[partyId], MON_DATA_SPECIES);
        personality = GetMonData(&gPlayerParty[partyId], MON_DATA_PERSONALITY);
    }
    if (partyId == sAllyPartyId && species == sAlly.species && personality == sAlly.personality)
        return;

    DestroyActorSprite(&sAlly);
    sAllyPartyId = partyId;
    sAlly.species = species;
    sAlly.personality = personality;
    sAlly.hurtTimer = 0;
    sAlly.lungeTimer = 0;
    sAlly.atkStage = sAlly.defStage = 0;
    memset(sMoveCooldown, 0, sizeof(sMoveCooldown));
    sHudDirty = TRUE;
    if (partyId < PARTY_SIZE && sViewBuilt)
        CreateActorSprite(&sAlly);
}

// The follower walks the player's own path one tile behind, like in HGSS
#define TRAIL_LEN 64

static s32 sTrailX[TRAIL_LEN], sTrailY[TRAIL_LEN];
static u8 sTrailHead, sTrailCount;

static void ResetTrail(void)
{
    sTrailCount = 0;
}

static void RecordTrail(s32 x, s32 y)
{
    if (sTrailCount != 0)
    {
        s32 lx = sTrailX[sTrailHead], ly = sTrailY[sTrailHead];
        if (lx == x && ly == y)
            return;
        // a jump (map connection, warp) breaks the path
        if (DistPx(lx, ly, x, y) > 24)
            sTrailCount = 0;
    }
    sTrailHead = (sTrailHead + 1) % TRAIL_LEN;
    sTrailX[sTrailHead] = x;
    sTrailY[sTrailHead] = y;
    if (sTrailCount < TRAIL_LEN)
        sTrailCount++;
}

// The point FOLLOW_DIST pixels back along the trail; FALSE if it is too short
static bool8 GetTrailPoint(s32 *x, s32 *y)
{
    s32 walked = 0;
    u8 i, idx = sTrailHead;

    for (i = 1; i < sTrailCount; i++)
    {
        u8 prev = (idx + TRAIL_LEN - 1) % TRAIL_LEN;
        walked += DistPx(sTrailX[idx], sTrailY[idx], sTrailX[prev], sTrailY[prev]);
        idx = prev;
        if (walked >= FOLLOW_DIST)
        {
            *x = sTrailX[idx];
            *y = sTrailY[idx];
            return TRUE;
        }
    }
    return FALSE;
}

static void GetFollowTarget(s32 *x, s32 *y)
{
    struct Sprite *player = GetPlayerSprite();
    s32 px = FX(player->x), py = FX(player->y);

    RecordTrail(px, py);
    if (GetTrailPoint(x, y))
        return;
    // no path yet: stand behind the player
    switch (gObjectEvents[gPlayerAvatar.objectEventId].facingDirection)
    {
    case DIR_NORTH: py += FX(FOLLOW_DIST); break;
    case DIR_WEST:  px += FX(FOLLOW_DIST); break;
    case DIR_EAST:  px -= FX(FOLLOW_DIST); break;
    default:        py -= FX(FOLLOW_DIST); break;
    }
    *x = px;
    *y = py;
}

static void UpdateAllyMovement(void)
{
    s32 tx, ty, oldX = sAlly.x, oldY = sAlly.y;

    GetFollowTarget(&tx, &ty);
    if (!sAllyPlaced || DistPx(sAlly.x, sAlly.y, tx, ty) > TELEPORT_DIST)
    {
        sAlly.x = tx;
        sAlly.y = ty;
        sAlly.dir = gObjectEvents[gPlayerAvatar.objectEventId].facingDirection;
        sAllyPlaced = TRUE;
        sAlly.moving = FALSE;
        return;
    }
    if (sAlly.lungeTimer != 0)
        return;
    // the trail point moves at the player's speed, so just step onto it
    StepToward(&sAlly.x, &sAlly.y, tx, ty, FX(4));

    sAlly.moving = (sAlly.x != oldX || sAlly.y != oldY);
    if (sAlly.moving)
    {
        sAlly.walkFrame++;
        FaceToward(&sAlly, sAlly.x - oldX, sAlly.y - oldY);
    }
    else if (sCombatState != COMBAT_NONE && sEnemy.spriteId != SPRITE_NONE)
    {
        FaceToward(&sAlly, sEnemy.x - sAlly.x, sEnemy.y - sAlly.y);
    }
}

// ---------------------------------------------------------------------------
// Hits

static void OnEnemyFainted(void);
static void OnAllyFainted(void);

static void ApplyStatusMove(bool8 fromAlly, u16 move)
{
    struct RtcActor *user = fromAlly ? &sAlly : &sEnemy;
    struct RtcActor *foe = fromAlly ? &sEnemy : &sAlly;
    u8 userName[POKEMON_NAME_LENGTH + 8];
    u8 foeName[POKEMON_NAME_LENGTH + 8];
    struct Pokemon *ally = GetAllyMon();

    if (fromAlly)
    {
        GetMonDisplayName(ally, userName);
        StringCopy(foeName, sText_Wild);
        StringAppend(foeName, gSpeciesNames[sEnemy.species]);
    }
    else
    {
        StringCopy(userName, sText_Wild);
        StringAppend(userName, gSpeciesNames[sEnemy.species]);
        GetMonDisplayName(ally, foeName);
    }

    switch (gBattleMoves[move].effect)
    {
    case EFFECT_ATTACK_DOWN:
    case EFFECT_ATTACK_DOWN_2:
        if (foe->atkStage > -6)
            foe->atkStage--;
        QueueMessage3(foeName, sText_Attack, sText_Fell);
        break;
    case EFFECT_DEFENSE_DOWN:
    case EFFECT_DEFENSE_DOWN_2:
        if (foe->defStage > -6)
            foe->defStage--;
        QueueMessage3(foeName, sText_Defense, sText_Fell);
        break;
    case EFFECT_ATTACK_UP:
    case EFFECT_ATTACK_UP_2:
        if (user->atkStage < 6)
            user->atkStage++;
        QueueMessage3(userName, sText_Attack, sText_Rose);
        break;
    case EFFECT_DEFENSE_UP:
    case EFFECT_DEFENSE_UP_2:
    case EFFECT_DEFENSE_CURL:
        if (user->defStage < 6)
            user->defStage++;
        QueueMessage3(userName, sText_Defense, sText_Rose);
        break;
    default:
        QueueMessage(sText_Nothing);
        break;
    }
}

static void ResolveHit(bool8 fromAlly, u16 move, s32 x, s32 y)
{
    struct Pokemon *ally = GetAllyMon();
    struct Pokemon *atk = fromAlly ? ally : &sEnemyMon;
    struct Pokemon *def = fromAlly ? &sEnemyMon : ally;
    struct RtcActor *defActor = fromAlly ? &sEnemy : &sAlly;
    u16 mult, damage, hp;
    bool8 crit;

    if (ally == NULL || sCombatState != COMBAT_FIGHT)
        return;

    ShowImpact(x, y);
    damage = CalcDamage(atk, fromAlly ? &sAlly : &sEnemy, def, defActor, move, &mult, &crit);
    if (mult == 0)
    {
        u8 name[POKEMON_NAME_LENGTH + 8];
        if (fromAlly)
            StringCopy(name, gSpeciesNames[sEnemy.species]);
        else
            GetMonDisplayName(ally, name);
        QueueMessage3(sText_NoEffect, name, sText_Bang);
        PlaySE(SE_FAILURE);
        return;
    }

    hp = GetMonData(def, MON_DATA_HP);
    hp = (damage >= hp) ? 0 : hp - damage;
    SetMonData(def, MON_DATA_HP, &hp);
    defActor->hurtTimer = 16;
    sHudDirty = TRUE;

    if (mult > 10)
    {
        PlaySE(SE_SUPER_EFFECTIVE);
        QueueMessage(sText_Super);
    }
    else if (mult < 10)
    {
        PlaySE(SE_NOT_EFFECTIVE);
        QueueMessage(sText_NotVery);
    }
    else
    {
        PlaySE(SE_EFFECTIVE);
    }
    if (crit)
        QueueMessage(sText_Critical);

    if (hp == 0)
    {
        if (fromAlly)
            OnEnemyFainted();
        else
            OnAllyFainted();
    }
}

static void UpdateLunge(bool8 fromAlly)
{
    struct RtcActor *actor = fromAlly ? &sAlly : &sEnemy;
    struct RtcActor *target = fromAlly ? &sEnemy : &sAlly;

    if (actor->lungeTimer == 0)
        return;
    actor->lungeTimer--;
    if (!actor->lungeResolved && actor->lungeTimer <= LUNGE_FRAMES / 2)
    {
        s32 hx = actor->x + actor->lungeDx, hy = actor->y + actor->lungeDy;
        actor->lungeResolved = TRUE;
        if (DistPx(hx, hy, target->x, target->y) <= HIT_RADIUS
         && (gBattleMoves[actor->lungeMove].accuracy == 0 || (Random() % 100) < gBattleMoves[actor->lungeMove].accuracy))
            ResolveHit(fromAlly, actor->lungeMove, target->x, target->y);
        else if (fromAlly)
            QueueMessage(sText_Missed);
    }
}

static void StartLunge(struct RtcActor *actor, struct RtcActor *target, u16 move)
{
    s32 dist = DistPx(actor->x, actor->y, target->x, target->y);
    s32 reach = min(dist, CONTACT_RANGE);

    if (dist == 0)
        dist = 1;
    actor->lungeDx = (target->x - actor->x) * reach / dist;
    actor->lungeDy = (target->y - actor->y) * reach / dist;
    actor->lungeTimer = LUNGE_FRAMES;
    actor->lungeMove = move;
    actor->lungeResolved = FALSE;
    FaceToward(actor, target->x - actor->x, target->y - actor->y);
}

static void UseMove(bool8 fromAlly, u16 move)
{
    struct RtcActor *user = fromAlly ? &sAlly : &sEnemy;
    struct RtcActor *target = fromAlly ? &sEnemy : &sAlly;
    const struct BattleMove *bm = &gBattleMoves[move];

    if (bm->power == 0)
    {
        PlaySE(SE_M_SWAGGER2);
        ApplyStatusMove(fromAlly, move);
        return;
    }
    if (bm->flags & FLAG_MAKES_CONTACT)
    {
        PlaySE(SE_M_SCRATCH);
        StartLunge(user, target, move);
    }
    else
    {
        PlaySE(bm->type == TYPE_FIRE ? SE_M_EMBER : SE_M_SWIFT);
        FireProjectile(fromAlly, user, target, move);
    }
}

static void UpdateProjectiles(void)
{
    u8 i;
    for (i = 0; i < MAX_PROJECTILES; i++)
    {
        struct RtcProjectile *p = &sProjectiles[i];
        struct RtcActor *target;
        s32 dist;

        if (!p->active)
            continue;
        target = p->fromAlly ? &sEnemy : &sAlly;
        // gentle homing so moving targets can still be hit, but not always
        dist = DistPx(p->x, p->y, target->x, target->y);
        if (dist > 0)
        {
            p->vx += ((target->x - p->x) * 3 / dist - p->vx) / 8;
            p->vy += ((target->y - p->y) * 3 / dist - p->vy) / 8;
        }
        p->x += p->vx;
        p->y += p->vy;
        if (p->spriteId != SPRITE_NONE)
        {
            gSprites[p->spriteId].x = PX(p->x);
            gSprites[p->spriteId].y = PX(p->y) - 6;
            gSprites[p->spriteId].subpriority = 0;
        }
        if (DistPx(p->x, p->y, target->x, target->y) <= HIT_RADIUS - 2)
        {
            u16 move = p->move;
            bool8 fromAlly = p->fromAlly;
            s32 x = p->x, y = p->y;
            DestroyProjectile(p);
            if (gBattleMoves[move].accuracy == 0 || (Random() % 100) < gBattleMoves[move].accuracy)
                ResolveHit(fromAlly, move, x, y);
            else if (fromAlly)
                QueueMessage(sText_Missed);
            continue;
        }
        if (--p->life == 0)
            DestroyProjectile(p);
    }
}

// ---------------------------------------------------------------------------
// Player input

static void HandleMoveInput(void)
{
    u8 keys = Platform_GetCombatKeys();
    u8 newKeys = keys & ~sPrevKeys;
    struct Pokemon *mon = GetAllyMon();
    u8 i;

    sPrevKeys = keys;
    if (mon == NULL || sCombatState != COMBAT_FIGHT || sGlobalCooldown != 0 || sAlly.lungeTimer != 0)
        return;

    for (i = 0; i < MAX_MON_MOVES; i++)
    {
        u16 move;
        u8 pp;

        if (!(newKeys & sMoveKeyBits[i]))
            continue;
        move = GetMonData(mon, MON_DATA_MOVE1 + i);
        if (move == MOVE_NONE || sMoveCooldown[i] != 0)
            return;
        pp = GetMonData(mon, MON_DATA_PP1 + i);
        if (pp == 0)
        {
            PlaySE(SE_FAILURE);
            QueueMessage(sText_NoPP);
            return;
        }
        pp--;
        SetMonData(mon, MON_DATA_PP1 + i, &pp);
        sMoveCooldownMax[i] = sMoveCooldown[i] = 30 + gBattleMoves[move].power / 2;
        sGlobalCooldown = GLOBAL_COOLDOWN;
        sHudDirty = TRUE;
        UseMove(TRUE, move);
        return;
    }
}

// ---------------------------------------------------------------------------
// Wild mon AI

static u16 PickEnemyMove(void)
{
    u16 moves[MAX_MON_MOVES];
    u8 count = 0, i;

    for (i = 0; i < MAX_MON_MOVES; i++)
    {
        u16 move = GetMonData(&sEnemyMon, MON_DATA_MOVE1 + i);
        if (move != MOVE_NONE)
            moves[count++] = move;
    }
    if (count == 0)
        return MOVE_STRUGGLE;
    return moves[Random() % count];
}

static void MoveEnemy(s32 tx, s32 ty, s32 speed)
{
    s32 nx = sEnemy.x, ny = sEnemy.y;
    sEnemy.moving = TRUE;
    sEnemy.walkFrame++;
    StepToward(&nx, &ny, tx, ty, speed);
    FaceToward(&sEnemy, nx - sEnemy.x, ny - sEnemy.y);
    // slide along walls
    if (IsPointWalkable(nx, ny))
    {
        sEnemy.x = nx;
        sEnemy.y = ny;
    }
    else if (IsPointWalkable(nx, sEnemy.y))
    {
        sEnemy.x = nx;
    }
    else if (IsPointWalkable(sEnemy.x, ny))
    {
        sEnemy.y = ny;
    }
}

static void UpdateEnemyAi(void)
{
    u16 hp = GetMonData(&sEnemyMon, MON_DATA_HP), maxHp = GetMonData(&sEnemyMon, MON_DATA_MAX_HP);
    s32 speed = 8 + gSpeciesInfo[sEnemy.species].baseSpeed / 8;
    s32 distAlly = DistPx(sEnemy.x, sEnemy.y, sAlly.x, sAlly.y);

    sEnemy.moving = FALSE;
    if (sEnemyCooldown != 0)
        sEnemyCooldown--;
    if (sEnemy.lungeTimer != 0)
        return;

    if (hp * 5 < maxHp)
        sAiState = AI_FLEE;
    else if (distAlly < CHASE_DIST)
        sAiState = AI_CHASE;
    else
        sAiState = AI_WANDER;

    switch (sAiState)
    {
    case AI_WANDER:
        if (sAiTimer == 0 || DistPx(sEnemy.x, sEnemy.y, sWanderX, sWanderY) < 2)
        {
            sWanderX = sHomeX + FX((s32)(Random() % 65) - 32);
            sWanderY = sHomeY + FX((s32)(Random() % 65) - 32);
            sAiTimer = 60 + Random() % 60;
        }
        sAiTimer--;
        MoveEnemy(sWanderX, sWanderY, speed / 2);
        break;
    case AI_CHASE:
        if (distAlly > ENEMY_REACH - 4)
            MoveEnemy(sAlly.x, sAlly.y, speed);
        else
            FaceToward(&sEnemy, sAlly.x - sEnemy.x, sAlly.y - sEnemy.y);
        if (sEnemyCooldown == 0 && distAlly <= ENEMY_REACH + 40)
        {
            u16 move = PickEnemyMove();
            bool8 contact = (gBattleMoves[move].flags & FLAG_MAKES_CONTACT) != 0;
            if (!contact || distAlly <= ENEMY_REACH)
            {
                UseMove(FALSE, move);
                sEnemyCooldown = max(45, 110 - gSpeciesInfo[sEnemy.species].baseSpeed / 2);
            }
        }
        break;
    case AI_FLEE:
        MoveEnemy(sEnemy.x + (sEnemy.x - sAlly.x), sEnemy.y + (sEnemy.y - sAlly.y), speed);
        break;
    }
}

// ---------------------------------------------------------------------------
// Start / end

bool8 RtCombat_IsActive(void)
{
    return sCombatState != COMBAT_NONE;
}

static bool8 FindSpawnPoint(s32 *x, s32 *y)
{
    static const s8 sTries[][2] = {{3, 0}, {2, 0}, {3, 1}, {3, -1}, {2, 1}, {2, -1}, {1, 1}, {1, -1}};
    struct Sprite *player = GetPlayerSprite();
    s32 fx = 0, fy = 1;
    u8 i;

    switch (gObjectEvents[gPlayerAvatar.objectEventId].facingDirection)
    {
    case DIR_NORTH: fx = 0;  fy = -1; break;
    case DIR_WEST:  fx = -1; fy = 0;  break;
    case DIR_EAST:  fx = 1;  fy = 0;  break;
    default:        fx = 0;  fy = 1;  break;
    }
    for (i = 0; i < ARRAY_COUNT(sTries); i++)
    {
        // forward along facing, then sideways
        s32 tx = FX(player->x) + FX(16) * (fx * sTries[i][0] - fy * sTries[i][1]);
        s32 ty = FX(player->y) + FX(16) * (fy * sTries[i][0] + fx * sTries[i][1]);
        if (IsPointWalkable(tx, ty))
        {
            *x = tx;
            *y = ty;
            return TRUE;
        }
    }
    return FALSE;
}

static void BeginCombat(void)
{
    u8 name[POKEMON_NAME_LENGTH + 8];
    s32 x, y;

    if (!FindSpawnPoint(&x, &y))
    {
        x = FX(GetPlayerSprite()->x) + FX(32);
        y = FX(GetPlayerSprite()->y);
    }

    sEnemy.x = sHomeX = sWanderX = x;
    sEnemy.y = sHomeY = sWanderY = y;
    sEnemy.species = GetMonData(&sEnemyMon, MON_DATA_SPECIES);
    sEnemy.personality = GetMonData(&sEnemyMon, MON_DATA_PERSONALITY);
    FaceToward(&sEnemy, sAlly.x - sEnemy.x, sAlly.y - sEnemy.y);
    sEnemy.hurtTimer = 0;
    sEnemy.lungeTimer = 0;
    sEnemy.atkStage = sEnemy.defStage = 0;
    sAlly.atkStage = sAlly.defStage = 0;
    sAiState = AI_WANDER;
    sAiTimer = 0;
    sEnemyCooldown = 60;
    sGlobalCooldown = 0;
    sFaintTimer = 0;
    sMessageCount = 0;
    sMapGroup = gSaveBlock1Ptr->location.mapGroup;
    sMapNum = gSaveBlock1Ptr->location.mapNum;
    sCombatState = COMBAT_FIGHT;

    GetSetPokedexFlag(SpeciesToNationalPokedexNum(sEnemy.species), FLAG_SET_SEEN);
    Overworld_ChangeMusicTo(MUS_VS_WILD);
    PlayCry_Normal(sEnemy.species, 0);

    StringCopy(name, gSpeciesNames[sEnemy.species]);
    QueueMessage3(sText_Wild, name, sText_Appeared);

    if (sViewBuilt)
    {
        CreateActorSprite(&sEnemy);
        CreateHudWindows();
    }
}

bool8 RtCombat_TryStart(void)
{
    if (sCombatState != COMBAT_NONE)
        return TRUE;
    if (GetSafariZoneFlag())
        return FALSE;
    if (TestPlayerAvatarFlags(PLAYER_AVATAR_FLAG_SURFING | PLAYER_AVATAR_FLAG_UNDERWATER))
        return FALSE;
    RefreshAlly();
    if (sAllyPartyId >= PARTY_SIZE)
        return FALSE;

    sEnemyMon = gEnemyParty[0];
    BeginCombat();
    return TRUE;
}

static void EndCombat(void)
{
    u8 i;

    DestroyActorSprite(&sEnemy);
    for (i = 0; i < MAX_PROJECTILES; i++)
        DestroyProjectile(&sProjectiles[i]);
    if (sImpactSpriteId != SPRITE_NONE)
        DestroySprite(&gSprites[sImpactSpriteId]);
    sImpactSpriteId = SPRITE_NONE;
    FreeFxGfx();
    RemoveHudWindows();
    sCombatState = COMBAT_NONE;
    sMessageCount = 0;
    sAlly.lungeTimer = 0;
    memset(sMoveCooldown, 0, sizeof(sMoveCooldown));
}

static void GiveExp(void)
{
    struct Pokemon *mon = GetAllyMon();
    u8 name[POKEMON_NAME_LENGTH + 2];
    u8 buf[16];
    u32 exp, gained;
    u8 oldLevel, newLevel;

    if (mon == NULL)
        return;
    gained = gSpeciesInfo[sEnemy.species].expYield * GetMonData(&sEnemyMon, MON_DATA_LEVEL) / 7;
    if (gained == 0)
        gained = 1;
    oldLevel = GetMonData(mon, MON_DATA_LEVEL);
    if (oldLevel >= MAX_LEVEL)
        return;

    GetMonDisplayName(mon, name);
    ConvertIntToDecimalStringN(buf, gained, STR_CONV_MODE_LEFT_ALIGN, 5);
    {
        u8 msg[64];
        StringCopy(msg, name);
        StringAppend(msg, sText_Gained);
        StringAppend(msg, buf);
        StringAppend(msg, sText_Exp);
        QueueMessage(msg);
    }
    PlaySE(SE_EXP);

    exp = GetMonData(mon, MON_DATA_EXP) + gained;
    SetMonData(mon, MON_DATA_EXP, &exp);
    CalculateMonStats(mon);
    newLevel = GetMonData(mon, MON_DATA_LEVEL);
    if (newLevel > oldLevel)
    {
        u16 move;
        bool8 first = TRUE;

        PlayFanfare(MUS_LEVEL_UP);
        ConvertIntToDecimalStringN(buf, newLevel, STR_CONV_MODE_LEFT_ALIGN, 3);
        QueueMessage3(name, sText_GrewTo, buf);
        while ((move = MonTryLearningNewMove(mon, first)) != MOVE_NONE)
        {
            first = FALSE;
            if (move == MON_HAS_MAX_MOVES || move == MON_ALREADY_KNOWS_MOVE)
                continue;
            {
                u8 msg[64];
                StringCopy(msg, name);
                StringAppend(msg, sText_Learned);
                StringAppend(msg, gMoveNames[move]);
                StringAppend(msg, sText_Bang);
                QueueMessage(msg);
            }
        }
    }
}

static void OnEnemyFainted(void)
{
    u8 name[POKEMON_NAME_LENGTH + 8];

    StringCopy(name, gSpeciesNames[sEnemy.species]);
    QueueMessage3(sText_Wild, name, sText_Fainted);
    PlayCry_Normal(sEnemy.species, 0);
    sCombatState = COMBAT_ENEMY_FAINTING;
    sFaintTimer = 40;
}

static void OnAllyFainted(void)
{
    u8 name[POKEMON_NAME_LENGTH + 2];
    struct Pokemon *mon = GetAllyMon();
    u8 next;

    GetMonDisplayName(mon, name);
    QueueMessage3(name, sText_Fainted, NULL);
    PlaySE(SE_FAINT);
    next = FindFirstAblePartyMon();
    if (next >= PARTY_SIZE)
    {
        QueueMessage(sText_NoMons);
        sCombatState = COMBAT_WHITEOUT;
        sFaintTimer = 120;
        return;
    }
    RefreshAlly();
    GetMonDisplayName(GetAllyMon(), name);
    QueueMessage3(sText_Go, name, sText_Bang);
    PlayCry_Normal(sAlly.species, 0);
}

// ---------------------------------------------------------------------------
// Debug start (F5): gives a starter if the party is empty and warps to Route 102's grass

static void DoDebugStart(void)
{
    gRtCombatDebugRequest = FALSE;
    if (CalculatePlayerPartyCount() == 0)
    {
        CreateMon(&gPlayerParty[0], SPECIES_MUDKIP, 10, USE_RANDOM_IVS, FALSE, 0, OT_ID_PLAYER_ID, 0);
        CalculatePlayerPartyCount();
        FlagSet(FLAG_SYS_POKEMON_GET);
    }
    if (sCombatState != COMBAT_NONE)
        EndCombat();
    SetWarpDestination(MAP_GROUP(MAP_ROUTE102), MAP_NUM(MAP_ROUTE102), WARP_ID_NONE, 21, 9);
    DoWarp();
}

// ---------------------------------------------------------------------------
// Per-frame update, called from CB2_Overworld

static void UpdateMessages(void)
{
    if (sMessageCount == 0)
        return;
    if (sMessageTimer != 0)
        sMessageTimer--;
    if (sMessageTimer == 0)
    {
        sMessageCount--;
        memmove(sMessages[0], sMessages[1], sizeof(sMessages[0]) * sMessageCount);
        sMessageTimer = MESSAGE_FRAMES;
        sHudDirty = TRUE;
    }
}

static void UpdateCombat(void)
{
    u8 i;

    if (sGlobalCooldown != 0)
        sGlobalCooldown--;
    for (i = 0; i < MAX_MON_MOVES; i++)
    {
        if (sMoveCooldown[i] != 0)
        {
            sMoveCooldown[i]--;
            if ((sMoveCooldown[i] & 3) == 0)
                sHudDirty = TRUE;
        }
    }
    if (sAlly.hurtTimer != 0)
        sAlly.hurtTimer--;
    if (sEnemy.hurtTimer != 0)
        sEnemy.hurtTimer--;
    if (sImpactTimer != 0 && --sImpactTimer == 0 && sImpactSpriteId != SPRITE_NONE)
    {
        DestroySprite(&gSprites[sImpactSpriteId]);
        sImpactSpriteId = SPRITE_NONE;
    }

    switch (sCombatState)
    {
    case COMBAT_FIGHT:
        HandleMoveInput();
        UpdateLunge(TRUE);
        UpdateLunge(FALSE);
        UpdateEnemyAi();
        UpdateProjectiles();
        if (sCombatState == COMBAT_FIGHT
         && DistPx(sEnemy.x, sEnemy.y, FX(GetPlayerSprite()->x), FX(GetPlayerSprite()->y)) > ESCAPE_DIST)
        {
            u8 name[POKEMON_NAME_LENGTH + 8];
            u16 hp = GetMonData(&sEnemyMon, MON_DATA_HP), maxHp = GetMonData(&sEnemyMon, MON_DATA_MAX_HP);
            if (hp * 5 < maxHp)
            {
                StringCopy(name, gSpeciesNames[sEnemy.species]);
                QueueMessage3(sText_Wild, name, sText_Fled);
            }
            else
            {
                QueueMessage(sText_GotAway);
            }
            PlaySE(SE_FLEE);
            DestroyActorSprite(&sEnemy);
            sCombatState = COMBAT_WRAP_UP;
            Overworld_ChangeMusicToDefault();
        }
        break;
    case COMBAT_ENEMY_FAINTING:
        UpdateLunge(TRUE);
        UpdateProjectiles();
        if (sEnemy.spriteId != SPRITE_NONE)
        {
            gSprites[sEnemy.spriteId].y2 = (40 - sFaintTimer) / 2;
            gSprites[sEnemy.spriteId].invisible = (sFaintTimer & 2);
        }
        if (--sFaintTimer == 0)
        {
            DestroyActorSprite(&sEnemy);
            Overworld_ChangeMusicToDefault();
            GiveExp();
            sCombatState = COMBAT_WRAP_UP;
        }
        break;
    case COMBAT_WRAP_UP:
        UpdateProjectiles();
        if (sMessageCount == 0)
            EndCombat();
        break;
    case COMBAT_WHITEOUT:
        if (sFaintTimer != 0 && --sFaintTimer == 0)
        {
            BeginNormalPaletteFade(PALETTES_ALL, 0, 0, 16, RGB_BLACK);
            LockPlayerFieldControls();
        }
        break;
    }
}

void RtCombat_Update(void)
{
    bool8 paused;

    if (sCombatState == COMBAT_WHITEOUT && sFaintTimer == 0)
    {
        if (!gPaletteFade.active)
        {
            EndCombat();
            DestroyView();
            UnlockPlayerFieldControls();
            gMain.state = 0;
            SetMainCallback2(CB2_WhiteOut);
        }
        return;
    }

    if (gPlayerAvatar.spriteId >= MAX_SPRITES || !gSprites[gPlayerAvatar.spriteId].inUse)
        return;

    paused = ArePlayerFieldControlsLocked() || ScriptContext_IsEnabled() || gPaletteFade.active;

    if (gRtCombatDebugRequest && !paused)
    {
        DoDebugStart();
        return;
    }
    gRtCombatDebugRequest = FALSE;

    // leaving the map ends the fight
    if (sCombatState != COMBAT_NONE
     && (sMapGroup != gSaveBlock1Ptr->location.mapGroup || sMapNum != gSaveBlock1Ptr->location.mapNum))
    {
        EndCombat();
        Overworld_ChangeMusicToDefault();
    }

    if (sCombatState == COMBAT_NONE || sCombatState == COMBAT_WRAP_UP)
        RefreshAlly();
    if (!sViewBuilt)
        BuildView();

    if (!paused)
    {
        if (sAllyPartyId < PARTY_SIZE)
            UpdateAllyMovement();
        if (sCombatState != COMBAT_NONE)
        {
            UpdateCombat();
            UpdateMessages();
        }
    }

    // the HUD hides while menus and scripts run
    if (sCombatState != COMBAT_NONE && sCombatState != COMBAT_WHITEOUT)
    {
        SetHudShown(!paused);
        if (!paused && (sHudDirty || (++sHudTick & 7) == 0))
            RedrawHud();
    }

    SyncActorSprite(&sAlly, !TestPlayerAvatarFlags(PLAYER_AVATAR_FLAG_SURFING | PLAYER_AVATAR_FLAG_UNDERWATER));
    if (sCombatState != COMBAT_ENEMY_FAINTING)
        SyncActorSprite(&sEnemy, TRUE);
    else if (sEnemy.spriteId != SPRITE_NONE)
    {
        gSprites[sEnemy.spriteId].x = PX(sEnemy.x);
        gSprites[sEnemy.spriteId].y = PX(sEnemy.y);
    }
}

// ---------------------------------------------------------------------------
// Autoplay (env RTC_AUTOPLAY=1): drives the game from the title screen into a
// real-time fight on Route 102 and saves screenshots, for testing without a pad.

u8 gRtcAutoCombatKeys;

static u32 sAutoFrame;
static u32 sAutoCombatFrames;
static u8 sAutoShotNum;
static bool8 sAutoWasInCombat;

static void AutoplayShot(const char *label)
{
    const char *dir = getenv("RTC_SHOTDIR");
    if (dir == NULL)
        dir = ".";
    snprintf(gRtcShotRequest, sizeof(gRtcShotRequest), "%s/rtc_%02d_%s.bmp", dir, sAutoShotNum++, label);
}

u16 RtCombat_AutoplayKeys(bool8 *fast)
{
    u16 keys = 0;
    u32 f = ++sAutoFrame;

    gRtcAutoCombatKeys = 0;
    *fast = TRUE;

    if (gMain.callback2 != CB2_Overworld)
    {
        // intro, naming screen, menus: mash A, and START now and then to jump to OK
        if ((f % 16) < 3)
            keys |= A_BUTTON;
        else if ((f % 400) == 200)
            keys |= START_BUTTON;
        return keys;
    }

    if (ScriptContext_IsEnabled() || ArePlayerFieldControlsLocked())
    {
        if ((f % 16) < 3)
            keys |= A_BUTTON;
        return keys;
    }

    if (CalculatePlayerPartyCount() == 0 || gSaveBlock1Ptr->location.mapGroup != MAP_GROUP(MAP_ROUTE102)
     || gSaveBlock1Ptr->location.mapNum != MAP_NUM(MAP_ROUTE102))
    {
        gRtCombatDebugRequest = TRUE;
        return 0;
    }

    if (sCombatState == COMBAT_NONE)
    {
        if (sAutoWasInCombat)
        {
            AutoplayShot("after");
            sAutoWasInCombat = FALSE;
        }
        // pace back and forth in the grass until something jumps out
        keys |= ((f / 40) & 1) ? DPAD_LEFT : DPAD_RIGHT;
        if ((f % 300) == 150 && sAutoShotNum < 40)
            AutoplayShot("walk");
        return keys;
    }

    // in a fight: play at normal speed, use moves 1-4 in turn, step around a bit
    *fast = FALSE;
    if (!sAutoWasInCombat)
    {
        sAutoWasInCombat = TRUE;
        sAutoCombatFrames = 0;
    }
    sAutoCombatFrames++;
    if (sAutoCombatFrames == 20)
        AutoplayShot("appeared");
    if (sAutoCombatFrames % 150 == 75 && sAutoShotNum < 40)
        AutoplayShot("fight");
    if ((sAutoCombatFrames % 45) < 4)
        gRtcAutoCombatKeys = sMoveKeyBits[(sAutoCombatFrames / 45) % 2 == 0 ? 0 : ((sAutoCombatFrames / 90) % 3) + 1];
    if (sCombatState == COMBAT_FIGHT && sEnemy.spriteId != SPRITE_NONE
     && DistPx(sEnemy.x, sEnemy.y, sAlly.x, sAlly.y) > 40 && (sAutoCombatFrames % 60) < 16)
        keys |= (sEnemy.x > FX(GetPlayerSprite()->x)) ? DPAD_RIGHT : DPAD_LEFT;
    return keys;
}
