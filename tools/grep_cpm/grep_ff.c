/*---------------------------------------------------------------------------/
/  grep_ff.c - Read-only Elm-Chan FatFs + RomWBW HBIOS diskio wrapper
/---------------------------------------------------------------------------*/

/* Pre-load GREP.COM's read-only FF_USE_LFN=1 ffconf.h before ff.h */
#include "ffconf.h"
#include "../../plugins/fat/source/ff.c"
#include "../../plugins/fat/source/diskio.c"
