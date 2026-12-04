/*
 * io.h - Z80 / Z180 Port I/O Declarations for CZ80 Phase 2
 */

#ifndef CZ80_IO_H
#define CZ80_IO_H

unsigned int inp(unsigned int port);
void         outp(unsigned int port, unsigned int val);

#endif
