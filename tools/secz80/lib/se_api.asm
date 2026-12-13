; se_api.asm - SE.COM Host API C wrappers for C-authored .PRL / .OVL plugins
	.SECTION	CODE
	.PUBLIC	_se_cols
	.PUBLIC	_se_rows
	.PUBLIC	_se_cur_row
	.PUBLIC	_se_total_lines
	.PUBLIC	_se_active_line
	.PUBLIC	_se_active_len
	.PUBLIC	_se_set_active_len
	.PUBLIC	_se_putc
	.PUBLIC	_se_puts
	.PUBLIC	_se_get_key
	.PUBLIC	_se_locate
	.PUBLIC	_se_set_status
	.PUBLIC	_se_checkout_line
	.PUBLIC	_se_commit_line
	.EXTERN	___se_api

; Internal helper: JP (HL)
_se_jphl:
	JP	(HL)

; unsigned int se_cols(void)
_se_cols:
	LD	HL, (___se_api)
	LD	DE, 14
	ADD	HL, DE
	LD	L, (HL)
	LD	H, 0
	RET

; unsigned int se_rows(void)
_se_rows:
	LD	HL, (___se_api)
	LD	DE, 16
	ADD	HL, DE
	LD	L, (HL)
	LD	H, 0
	RET

; unsigned int se_cur_row(void)
_se_cur_row:
	LD	HL, (___se_api)
	LD	DE, 8
	ADD	HL, DE
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	EX	DE, HL
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	EX	DE, HL
	RET

; unsigned int se_total_lines(void)
_se_total_lines:
	LD	HL, (___se_api)
	LD	DE, 10
	ADD	HL, DE
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	EX	DE, HL
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	EX	DE, HL
	RET

; char *se_active_line(void) -> returns Common RAM PTR_ACTIVE_LINE
_se_active_line:
	LD	HL, (___se_api)
	LD	DE, 4
	ADD	HL, DE
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	EX	DE, HL
	RET

; unsigned int se_active_len(void)
_se_active_len:
	LD	HL, (___se_api)
	LD	DE, 6
	ADD	HL, DE
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	EX	DE, HL
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	EX	DE, HL
	RET

; void __fastcall se_set_active_len(unsigned int len)
_se_set_active_len:
	PUSH	HL
	LD	HL, (___se_api)
	LD	DE, 6
	ADD	HL, DE
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	POP	HL
	EX	DE, HL
	LD	(HL), E
	INC	HL
	LD	(HL), D
	RET

; void __fastcall se_putc(int c)
_se_putc:
	PUSH	IY
	LD	A, L
	LD	HL, (___se_api)
	LD	DE, 24
	ADD	HL, DE
	CALL	_se_jphl
	POP	IY
	RET

; void __fastcall se_puts(const char *s)
_se_puts:
	PUSH	IY
_sp_lp:
	LD	A, (HL)
	OR	A
	JR	Z, _sp_dn
	PUSH	HL
	LD	HL, (___se_api)
	LD	DE, 24
	ADD	HL, DE
	CALL	_se_jphl
	POP	HL
	INC	HL
	JR	_sp_lp
_sp_dn:
	POP	IY
	RET

; int se_get_key(void)
_se_get_key:
	PUSH	IY
	LD	HL, (___se_api)
	LD	DE, 30
	ADD	HL, DE
	CALL	_se_jphl
	LD	L, A
	LD	H, 0
	POP	IY
	RET

; void se_locate(unsigned int row, unsigned int col)
_se_locate:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	PUSH	IY
	LD	HL, (___se_api)
	LD	DE, 52
	ADD	HL, DE
	LD	(_se_vec), HL
	LD	H, (IX+6)
	LD	L, (IX+4)
	CALL	_se_call_vec
	POP	IY
	POP	IX
	RET

; void __fastcall se_set_status(const char *msg)
; Copies msg to host FAR_BDOS_DMA (Common RAM > 0x8000) so Far plugins work!
_se_set_status:
	PUSH	IY
	PUSH	HL
	LD	HL, (___se_api)
	LD	DE, 94
	ADD	HL, DE
	LD	E, (HL)
	INC	HL
	LD	D, (HL)
	POP	HL
	PUSH	DE
	LD	B, 31
_ss_cp:
	LD	A, (HL)
	LD	(DE), A
	OR	A
	JR	Z, _ss_z
	INC	HL
	INC	DE
	DJNZ	_ss_cp
	XOR	A
	LD	(DE), A
_ss_z:
	POP	DE
	LD	HL, (___se_api)
	LD	BC, 33
	ADD	HL, BC
	CALL	_se_jphl
	POP	IY
	RET

; int se_checkout_line(unsigned int row, char *common_buf) -> len or -1
_se_checkout_line:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	PUSH	IY
	LD	HL, (___se_api)
	LD	DE, 18
	ADD	HL, DE
	LD	(_se_vec), HL
	LD	L, (IX+6)
	LD	H, (IX+7)
	LD	E, (IX+4)
	LD	D, (IX+5)
	CALL	_se_call_vec
	JR	C, _sc_err
	LD	H, B
	LD	L, C
	POP	IY
	POP	IX
	RET
_sc_err:
	LD	HL, 0FFFFH
	POP	IY
	POP	IX
	RET

; int se_commit_line(unsigned int row, const char *common_buf, unsigned int len)
_se_commit_line:
	PUSH	IX
	LD	IX, 0
	ADD	IX, SP
	PUSH	IY
	LD	HL, (___se_api)
	LD	DE, 21
	ADD	HL, DE
	LD	(_se_vec), HL
	LD	L, (IX+8)
	LD	H, (IX+9)
	LD	E, (IX+6)
	LD	D, (IX+7)
	LD	C, (IX+4)
	LD	B, (IX+5)
	CALL	_se_call_vec
	LD	HL, 0
	JR	NC, _sm_ok
	DEC	HL
_sm_ok:
	POP	IY
	POP	IX
	RET

_se_call_vec:
	PUSH	HL
	LD	HL, (_se_vec)
	EX	(SP), HL
	RET

	.SECTION	BSS
_se_vec:	DS	2
