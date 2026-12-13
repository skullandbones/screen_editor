/*
 * cpm.h - CP/M-80 BDOS Declarations for CZ80 Phase 1
 */

#ifndef CZ80_CPM_H
#define CZ80_CPM_H

#define BDOS_RESET      0
#define BDOS_CONIN      1
#define BDOS_CONOUT     2
#define BDOS_RAWIO      6
#define BDOS_PRTSTR     9
#define BDOS_CONSTAT    11
#define BDOS_GETVER     12
#define BDOS_SELDSK     14
#define BDOS_OPEN       15
#define BDOS_CLOSE      16
#define BDOS_SFIRST     17
#define BDOS_SNEXT      18
#define BDOS_DELETE     19
#define BDOS_READSEQ    20
#define BDOS_WRITESEQ   21
#define BDOS_MAKE       22
#define BDOS_RENAME     23
#define BDOS_GETLOG     24
#define BDOS_GETDSK     25
#define BDOS_SETDMA     26
#define BDOS_SETUSR     32
#define BDOS_WRITERND   34

#ifdef __CPM__
#ifdef __SECZ80__
#ifndef bdos
__callee int _bdos_c(int fn, int de);
#define bdos(f, d) _bdos_c((f), (d))
#endif
#else
int bdos(int fn, int de);
#endif
#else
int bdos(int fn, int de);
#endif

#endif
