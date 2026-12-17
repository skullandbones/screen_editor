/*---------------------------------------------------------------------------/
/  Read-Only FatFs Configuration for GREP.COM (RomWBW CP/M SD/CF U2/U4)
/---------------------------------------------------------------------------*/

#ifndef FFCONF_DEF
#define FFCONF_DEF 80286

/* Function Configurations (Read-Only for minimal TPA footprint) */
#define FF_FS_READONLY    1
#define FF_FS_MINIMIZE    0
#define FF_USE_FIND       0
#define FF_USE_MKFS       0
#define FF_USE_FASTSEEK   0
#define FF_USE_EXPAND     0
#define FF_USE_CHMOD      0
#define FF_USE_LABEL      0
#define FF_USE_FORWARD    0
#define FF_USE_STRFUNC    0
#define FF_PRINT_LLI      0
#define FF_PRINT_FLOAT    0
#define FF_STRF_ENCODE    0

/* Locale and Namespace (LFN enabled with compact ASCII helpers) */
#define FF_CODE_PAGE      437
#define FF_USE_LFN        1
#define FF_MAX_LFN        127
#define FF_LFN_UNICODE    0
#define FF_LFN_BUF        127
#define FF_SFN_BUF        12
#define FF_FS_RPATH       0

/* Drive/Volume Configurations */
#define FF_VOLUMES        1
#define FF_STR_VOLUME_ID  0
#define FF_MULTI_PARTITION 1
#define FF_MIN_SS         512
#define FF_MAX_SS         512
#define FF_LBA64          0
#define FF_MIN_GPT        0x10000000
#define FF_USE_TRIM       0

/* System Configurations */
#define FF_FS_TINY        1
#define FF_FS_EXFAT       0
#define FF_FS_NORTC       1
#define FF_NORTC_MON      12
#define FF_NORTC_MDAY     17
#define FF_NORTC_YEAR     2026
#define FF_FS_NOFSINFO    3
#define FF_FS_LOCK        0
#define FF_FS_REENTRANT   0
#define FF_FS_TIMEOUT     1000

#endif /* FFCONF_DEF */
