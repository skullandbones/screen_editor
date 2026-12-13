; sys_fd.asm - CP/M File Descriptor table & random-record BDOS helpers
; Slot layout (176 bytes = 0B0H, fds 3..7):
;   +0  flags (bit0:USED, bit1:RD, bit2:WR, bit3:APP, bit4:DIRTY, bit5:VALID)
;   +1  pad
;   +2  pos[4]  (32-bit LE byte offset)
;   +6  size[4] (32-bit LE file size)
;   +10 cur_rec (16-bit cached 128B record)
;   +12 fcb[36] (r0=+45, r1=+46, r2=+47)
;   +48 buf[128]
	.SECTION	CODE
	.PUBLIC	__cz_mkfcb
	.PUBLIC	__cz_fd_tbl
	.PUBLIC	__cz_fd_slot
	.PUBLIC	__cz_fd_alloc
	.PUBLIC	__cz_fd_flush
	.PUBLIC	__cz_fd_load
	.PUBLIC	__cz_fd_rec
	.PUBLIC	__cz_fd_adv
	.PUBLIC	__cz_fd_avail
	.PUBLIC	__cz_fd_tpad
	.EXTERN	__cz_set_err

; __cz_mkfcb: DE=path, HL=fcb(36B) -> A=1 (NZ) OK, A=0 (Z) invalid
__cz_mkfcb:
	PUSH	HL
	PUSH	DE
	LD	B, 36
	XOR	A
_mf_z:
	LD	(HL), A
	INC	HL
	DJNZ	_mf_z
	POP	DE
	POP	HL
	PUSH	HL
	INC	HL
	LD	B, 11
	LD	A, 20H
_mf_sp:
	LD	(HL), A
	INC	HL
	DJNZ	_mf_sp
	POP	HL
	LD	A, (DE)
	OR	A
	RET	Z
	INC	DE
	LD	A, (DE)
	DEC	DE
	CP	3AH
	JR	NZ, _mf_nodrv
	LD	A, (DE)
	CALL	_mf_up
	SUB	41H
	JR	C, _mf_bad
	CP	16
	JR	NC, _mf_bad
	INC	A
	LD	(HL), A
	INC	DE
	INC	DE
_mf_nodrv:
	LD	A, (DE)
	CP	2FH
	JR	Z, _mf_sksl
	CP	5CH
	JR	NZ, _mf_n0
_mf_sksl:
	INC	DE
	JR	_mf_nodrv
_mf_n0:
	LD	A, (DE)
	OR	A
	JR	Z, _mf_bad
	CP	2EH
	JR	Z, _mf_bad
	INC	HL
	LD	B, 8
	LD	C, 0
_mf_nlp:
	LD	A, (DE)
	OR	A
	JR	Z, _mf_ndn
	CP	2EH
	JR	Z, _mf_ext
	CALL	_mf_chk
	JR	C, _mf_bad
	LD	C, 1
	LD	A, B
	OR	A
	JR	Z, _mf_nsk
	LD	A, (DE)
	CALL	_mf_up
	LD	(HL), A
	INC	HL
	DEC	B
_mf_nsk:
	INC	DE
	JR	_mf_nlp
_mf_ext:
	LD	A, C
	OR	A
	JR	Z, _mf_bad
	LD	A, B
	OR	A
	JR	Z, _mf_e0
_mf_eadv:
	INC	HL
	DJNZ	_mf_eadv
_mf_e0:
	INC	DE
	LD	B, 3
_mf_elp:
	LD	A, (DE)
	OR	A
	JR	Z, _mf_ok
	CALL	_mf_chk
	JR	C, _mf_bad
	LD	A, B
	OR	A
	JR	Z, _mf_esk
	LD	A, (DE)
	CALL	_mf_up
	LD	(HL), A
	INC	HL
	DEC	B
_mf_esk:
	INC	DE
	JR	_mf_elp
_mf_ndn:
	LD	A, C
	OR	A
	JR	Z, _mf_bad
_mf_ok:
	LD	A, 1
	OR	A
	RET
_mf_bad:
	XOR	A
	RET
_mf_up:
	CP	61H
	RET	C
	CP	7BH
	RET	NC
	SUB	20H
	RET
_mf_chk:
	CP	21H
	RET	C
	CP	2AH
	JR	Z, _mf_cb
	CP	3FH
	JR	Z, _mf_cb
	CP	3AH
	JR	Z, _mf_cb
	CP	2FH
	JR	Z, _mf_cb
	CP	5CH
	JR	Z, _mf_cb
	OR	A
	RET
_mf_cb:
	SCF
	RET

; __cz_fd_slot: HL=fd(3..7) -> IX=slot, CF=0 if open; CF=1 if invalid
__cz_fd_slot:
	LD	A, H
	OR	A
	JR	NZ, _fs_bad
	LD	A, L
	SUB	3
	JR	C, _fs_bad
	CP	5
	JR	NC, _fs_bad
	LD	IX, __cz_fd_tbl
	OR	A
	JR	Z, _fs_chk
	LD	B, A
	LD	DE, 176
_fs_add:
	ADD	IX, DE
	DJNZ	_fs_add
_fs_chk:
	BIT	0, (IX+0)
	JR	Z, _fs_bad
	OR	A
	RET
_fs_bad:
	SCF
	RET

; __cz_fd_alloc: -> A=fd(3..7), IX=slot, CF=0; or CF=1 if full
__cz_fd_alloc:
	LD	IX, __cz_fd_tbl
	LD	B, 5
	LD	A, 3
	LD	DE, 176
_fa_lp:
	BIT	0, (IX+0)
	JR	Z, _fa_ok
	ADD	IX, DE
	INC	A
	DJNZ	_fa_lp
	SCF
	RET
_fa_ok:
	OR	A
	RET

; __cz_fd_flush: IX=slot -> CF=0 OK, CF=1 ENOSPC
__cz_fd_flush:
	BIT	4, (IX+0)
	JR	NZ, _fl_go
	OR	A
	RET
_fl_go:
	LD	A, (IX+10)
	LD	(IX+45), A
	LD	A, (IX+11)
	LD	(IX+46), A
	LD	(IX+47), 0
	PUSH	IX
	POP	HL
	LD	DE, 48
	ADD	HL, DE
	EX	DE, HL
	LD	C, 26
	PUSH	IY
	CALL	0005H
	POP	IY
	PUSH	IX
	POP	HL
	LD	DE, 12
	ADD	HL, DE
	EX	DE, HL
	LD	C, 34
	PUSH	IY
	CALL	0005H
	POP	IY
	OR	A
	JR	NZ, _fl_err
	RES	4, (IX+0)
	OR	A
	RET
_fl_err:
	LD	A, 28
	CALL	__cz_set_err
	SCF
	RET

; __cz_fd_load: IX=slot, DE=rec -> CF=0 OK, CF=1 EIO/ENOSPC
__cz_fd_load:
	BIT	5, (IX+0)
	JR	Z, _ld_miss
	LD	A, (IX+10)
	CP	E
	JR	NZ, _ld_miss
	LD	A, (IX+11)
	CP	D
	JR	NZ, _ld_miss
	OR	A
	RET
_ld_miss:
	PUSH	DE
	CALL	__cz_fd_flush
	POP	DE
	RET	C
	LD	(IX+10), E
	LD	(IX+11), D
	LD	(IX+45), E
	LD	(IX+46), D
	LD	(IX+47), 0
	PUSH	IX
	POP	HL
	LD	DE, 48
	ADD	HL, DE
	EX	DE, HL
	LD	C, 26
	PUSH	IY
	CALL	0005H
	POP	IY
	PUSH	IX
	POP	HL
	LD	DE, 12
	ADD	HL, DE
	EX	DE, HL
	LD	C, 33
	PUSH	IY
	CALL	0005H
	POP	IY
	OR	A
	JR	Z, _ld_ok
	CP	1
	JR	Z, _ld_zf
	CP	4
	JR	Z, _ld_zf
	CP	6
	JR	Z, _ld_zf
	LD	A, 5
	CALL	__cz_set_err
	SCF
	RET
_ld_zf:
	PUSH	IX
	POP	HL
	LD	DE, 48
	ADD	HL, DE
	LD	(HL), 0
	LD	D, H
	LD	E, L
	INC	DE
	LD	BC, 127
	LDIR
_ld_ok:
	SET	5, (IX+0)
	RES	4, (IX+0)
	OR	A
	RET

; __cz_fd_rec: IX=slot -> DE = pos >> 7, A = pos & 7FH
__cz_fd_rec:
	LD	A, (IX+2)
	RLA
	LD	E, (IX+3)
	RL	E
	LD	D, (IX+4)
	RL	D
	LD	A, (IX+2)
	AND	7FH
	RET

; __cz_fd_adv: IX=slot, BC=delta -> pos += BC; if (pos > size) size = pos
__cz_fd_adv:
	LD	A, (IX+2)
	ADD	A, C
	LD	(IX+2), A
	LD	A, (IX+3)
	ADC	A, B
	LD	(IX+3), A
	LD	A, (IX+4)
	ADC	A, 0
	LD	(IX+4), A
	LD	A, (IX+5)
	ADC	A, 0
	LD	(IX+5), A
; Compare size - pos (unsigned 32-bit); if borrow, size = pos
	LD	A, (IX+6)
	SUB	(IX+2)
	LD	A, (IX+7)
	SBC	A, (IX+3)
	LD	A, (IX+8)
	SBC	A, (IX+4)
	LD	A, (IX+9)
	SBC	A, (IX+5)
	RET	NC
	LD	A, (IX+2)
	LD	(IX+6), A
	LD	A, (IX+3)
	LD	(IX+7), A
	LD	A, (IX+4)
	LD	(IX+8), A
	LD	A, (IX+5)
	LD	(IX+9), A
	RET

; __cz_fd_avail: IX=slot -> A = readable bytes in cur sector (0..128)
__cz_fd_avail:
	LD	A, (IX+6)
	SUB	(IX+2)
	LD	C, A
	LD	A, (IX+7)
	SBC	A, (IX+3)
	LD	B, A
	LD	A, (IX+8)
	SBC	A, (IX+4)
	LD	E, A
	LD	A, (IX+9)
	SBC	A, (IX+5)
	JR	C, _av_zero
	OR	E
	OR	B
	LD	D, A
	LD	A, (IX+2)
	AND	7FH
	LD	L, A
	LD	A, 80H
	SUB	L
	LD	L, A
	LD	A, D
	OR	A
	JR	NZ, _av_sec
	LD	A, C
	CP	L
	RET	C
_av_sec:
	LD	A, L
	RET
_av_zero:
	XOR	A
	RET

; __cz_fd_tpad: IX=slot -> pad partial tail sector with 1AH if pos==size
__cz_fd_tpad:
	LD	A, (IX+2)
	AND	7FH
	RET	Z
	LD	A, (IX+2)
	CP	(IX+6)
	RET	NZ
	LD	A, (IX+3)
	CP	(IX+7)
	RET	NZ
	LD	A, (IX+4)
	CP	(IX+8)
	RET	NZ
	LD	A, (IX+5)
	CP	(IX+9)
	RET	NZ
	CALL	__cz_fd_rec
	PUSH	AF
	CALL	__cz_fd_load
	POP	BC
	RET	C
	LD	A, 80H
	SUB	B
	RET	Z
	LD	C, A
	LD	A, B
	ADD	A, 48
	LD	E, A
	LD	D, 0
	PUSH	IX
	POP	HL
	ADD	HL, DE
	LD	B, C
	LD	A, 1AH
_tp_lp:
	LD	(HL), A
	INC	HL
	DJNZ	_tp_lp
	SET	4, (IX+0)
	RET

	.SECTION	BSS
__cz_fd_tbl:
	DS	880
