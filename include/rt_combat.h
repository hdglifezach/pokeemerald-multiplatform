#ifndef GUARD_RT_COMBAT_H
#define GUARD_RT_COMBAT_H

// Real-time on-map combat: the lead party mon follows the player and wild
// mons are fought on the field instead of on the battle screen.

// Bits returned by Platform_GetCombatKeys (moves 1-4)
#define RTC_KEY_LB (1 << 0)
#define RTC_KEY_LT (1 << 1)
#define RTC_KEY_RB (1 << 2)
#define RTC_KEY_RT (1 << 3)

extern bool8 gRtCombatDebugRequest;

bool8 RtCombat_IsActive(void);
bool8 RtCombat_TryStart(void);
void RtCombat_Update(void);
void RtCombat_OnSpritesReset(void);

u8 Platform_GetCombatKeys(void);

// Self-driving test mode (env RTC_AUTOPLAY=1, screenshots go to env RTC_SHOTDIR)
extern bool8 gRtcAutoplay;
extern u8 gRtcAutoCombatKeys;
extern char gRtcShotRequest[260];
u16 RtCombat_AutoplayKeys(bool8 *fast);

#endif // GUARD_RT_COMBAT_H
