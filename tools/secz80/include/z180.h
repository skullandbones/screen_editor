/*
 * z180.h - Zilog Z180 / HD64180 Hardware I/O & Block Transfer Intrinsics
 * Use with SECZ80 -Z180 / sezcc -mz180 (IN0, OUT0, OTIM/OTIMR, TST).
 */
#ifndef _CZ80_Z180_H
#define _CZ80_Z180_H

/*
 * z180_otimr: block output via Z180 OTIMR (port = C, src = HL, count = B).
 * Writes count bytes from buf to I/O port (C increments each transfer per
 * Z180 OTIMR specification; for fixed-port streaming use outp()).
 */
static void z180_otimr(unsigned char port, const unsigned char *buf,
                       unsigned char count)
{
    (void)port;
    (void)buf;
    (void)count;
#asm
	LD	C, (IX+8)
	LD	L, (IX+6)
	LD	H, (IX+7)
	LD	B, (IX+4)
	LD	A, B
	OR	A
	JR	Z, _z180_ot_dn
	OTIMR
_z180_ot_dn:
#endasm
}

#endif /* _CZ80_Z180_H */
