;==============================================================================
; NEXT_UART.INC - Shared ZX Spectrum Next ESP-01 UART & CP/NET-SEC v2.0 Wire
;
; Hardware I/O Ports (Official ZX Spectrum Next Core Spec):
;   $133B (NEXT_UART_TX)  : Write = TX byte; Read = status
;                           bit 0 (0x01) = RX FIFO non-empty
;                           bit 1 (0x02) = TX busy / FIFO full
;                           bit 2 (0x04) = RX FIFO full
;   $143B (NEXT_UART_RX)  : Read = pop RX byte; Write = 14-bit baud prescaler
;                           1st write (bit 7=0): bits 6..0
;                           2nd write (bit 7=1): bits 13..7
;   $153B (NEXT_UART_CTL) : Write bit 6=0 selects ESP UART; bit 4=1 sets
;                           prescaler bits 16..14 from bits 2..0 (0x10 = ESP)
;   $163B (NEXT_UART_FRM) : Frame format (0x18 = 8N1, no parity, 1 stop)
;   $243B / $253B         : NextReg select / data ($11 bits 2:0 = video timing)
;
; Shared Volatile Session Cache ("GIT2", 64 bytes at ((0x0007)-9)*256 + 0xC0):
;   Compatible with NEXTWIFI.COM, GITNEXT.COM, CPNETW.COM, and CPNETW.PRL.
;
; Caller must provide:
;   - CFG_SERVER_ID (1B), CFG_CLIENT_ID (1B), CFG_TIMEOUT_S (1B)
;   - SESS_ID (1B), AUTH_TOKEN (8B), SEC_CACHE_FLAGS (1B)
;   - NW_CHECK_ABORT routine (returns CY=1 if user pressed ESC/Ctrl+C)
;   - CP/NET-SEC crypto symbols from cpnet_crypto.inc
;   - PKT_RX_BUF (260B) and PKT_TX_BUF (260B)
;==============================================================================

NEXT_UART_TX	EQU	133BH
NEXT_UART_RX	EQU	143BH
NEXT_UART_CTL	EQU	153BH
NEXT_UART_FRM	EQU	163BH
NEXTREG_SEL	EQU	243BH
NEXTREG_DAT	EQU	253BH

CPN_SOH		EQU	01H
CPN_STX		EQU	02H
CPN_ETX		EQU	03H
CPN_EOT		EQU	04H
CPN_ENQ		EQU	05H
CPN_ACK		EQU	06H
CPN_NAK		EQU	15H

FMT_REQUEST	EQU	00H
FMT_RESPONSE	EQU	01H
FMT_EXT_REQ	EQU	80H
FMT_EXT_RESP	EQU	81H

FNC_SELDSK	EQU	14
FNC_OPEN	EQU	15
FNC_CLOSE	EQU	16
FNC_SFIRST	EQU	17
FNC_SNEXT	EQU	18
FNC_DELETE	EQU	19
FNC_READSEQ	EQU	20
FNC_WRITESEQ	EQU	21
FNC_MAKE	EQU	22
FNC_RENAME	EQU	23
FNC_LOGIN	EQU	64
FNC_LOGOFF	EQU	65
FNC_EXT_PROBE	EQU	80H
FNC_EXT_CHDIR	EQU	81H
FNC_EXT_GETCWD	EQU	82H
FNC_EXT_LISTDIR	EQU	83H

FNC_SEC_BDOS	EQU	30H

BAUD_230400	EQU	80H
BAUD_460800	EQU	81H
BAUD_921600	EQU	82H

	IFNDEF	NW_MINIMAL
;------------------------------------------------------------------------------
; NEXT_UART_INIT: Select ESP-01 UART, configure 8N1 & prescaler
; Input: A = baud selector:
;            0 or 1 = 115200, 2 = 57600, 3 = 38400, 6 = 19200, 12 = 9600
;            80H = 230400, 81H = 460800, 82H = 921600 bps
;------------------------------------------------------------------------------
NEXT_UART_INIT:
	OR	A
	JR	NZ,NUI_MUL_OK
	LD	A,1
NUI_MUL_OK:
	PUSH	AF
	; Select ESP UART (bit 6=0) and zero prescaler bits 16..14 (bit 4=1)
	LD	BC,NEXT_UART_CTL
	LD	A,10H
	OUT	(C),A
	; Frame: 8N1, no parity, 1 stop bit
	LD	BC,NEXT_UART_FRM
	LD	A,18H
	OUT	(C),A
	; Read NextReg $11 (video timing 0..7) for accurate baud prescaler
	LD	BC,NEXTREG_SEL
	LD	A,11H
	OUT	(C),A
	LD	BC,NEXTREG_DAT
	IN	A,(C)
	AND	07H
	LD	E,A			; E = video timing index (0..7)
	POP	AF
	BIT	7,A
	JR	NZ,NUI_FAST
	; Slow/standard divisor: DE = NEXT_PRESCALE_TBL[timing], HL = DE * A
	PUSH	AF
	LD	A,E
	ADD	A,A
	LD	E,A
	LD	D,0
	LD	HL,NEXT_PRESCALE_TBL
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = 115200 base prescaler
	POP	AF
	LD	B,A
	LD	HL,0
NUI_MUL_LP:
	ADD	HL,DE
	DJNZ	NUI_MUL_LP
	JR	NUI_PROG
NUI_FAST:
	; High-baud exact table: index = ((A & 03H) * 8) + timing
	AND	03H
	ADD	A,A
	ADD	A,A
	ADD	A,A
	ADD	A,E
	LD	E,A
	LD	D,0
	LD	HL,NEXT_FAST_PRESC_TBL
	ADD	HL,DE
	LD	L,(HL)
	LD	H,0
NUI_PROG:
	; Program 14-bit prescaler to $143B
	LD	BC,NEXT_UART_RX
	LD	A,L
	AND	7FH			; Low 7 bits (bit 7 = 0)
	OUT	(C),A
	ADD	HL,HL			; Shift bit 7 of L into bit 0 of H
	LD	A,H
	AND	7FH
	OR	80H			; High 7 bits (bit 7 = 1)
	OUT	(C),A
	RET

; Exact 115,200 bps prescalers for NextReg $11 video timings 0..7:
; VGA0(28M)=243, VGA1=248, VGA2=256, VGA3=260, VGA4=269, VGA5=278,
; VGA6=286, HDMI(27M)=234.
NEXT_PRESCALE_TBL:
	DW	243, 248, 256, 260, 269, 278, 286, 234

; Exact high-baud prescalers (8 bytes per rate, NextReg $11 timings 0..7):
;   +0..7  : 230,400 bps (<0.4% error across all 8 timings)
;   +8..15 : 460,800 bps (<0.7% error across all 8 timings)
;   +16..23: 921,600 bps (<1.4% error across all 8 timings)
NEXT_FAST_PRESC_TBL:
	DB	122, 124, 128, 130, 135, 139, 143, 117
	DB	 61,  62,  64,  65,  67,  69,  72,  59
	DB	 30,  31,  32,  33,  34,  35,  36,  29
	ENDIF				; !NW_MINIMAL

;------------------------------------------------------------------------------
; NEXT_UART_SELECT_ESP: Ensure ESP UART is selected without resetting baud
;------------------------------------------------------------------------------
NEXT_UART_SELECT_ESP:
	LD	BC,NEXT_UART_CTL
	XOR	A			; bit 6=0 (ESP), bit 4=0 (keep presc)
	OUT	(C),A
	RET

;------------------------------------------------------------------------------
; NEXT_UART_DRAIN_RX: Drain up to 512 stale bytes from ESP RX FIFO
;------------------------------------------------------------------------------
NEXT_UART_DRAIN_RX:
	LD	DE,512
NUDR_LP:
	LD	BC,NEXT_UART_TX
	IN	A,(C)
	BIT	0,A
	RET	Z
	LD	BC,NEXT_UART_RX
	IN	A,(C)
	DEC	DE
	LD	A,D
	OR	E
	JR	NZ,NUDR_LP
	RET

;------------------------------------------------------------------------------
; NEXT_UART_TX_BYTE: Send byte A over Next ESP UART ($133B)
; Output: CY=0 sent, CY=1 timeout or user abort
; Preserves: BC, DE, HL
;------------------------------------------------------------------------------
NEXT_UART_TX_BYTE:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	PUSH	AF
	LD	BC,NEXT_UART_TX
	IN	A,(C)
	BIT	1,A			; TX busy?
	JR	Z,NUTB_SEND
	LD	DE,60000
NUTB_WAIT:
	LD	BC,NEXT_UART_TX
	IN	A,(C)
	BIT	1,A
	JR	Z,NUTB_SEND
	LD	A,E
	AND	7FH
	JR	NZ,NUTB_DEC
	PUSH	DE
	CALL	NW_CHECK_ABORT
	POP	DE
	JR	C,NUTB_ERR
NUTB_DEC:
	DEC	DE
	LD	A,D
	OR	E
	JR	NZ,NUTB_WAIT
NUTB_ERR:
	POP	AF
	POP	HL
	POP	DE
	POP	BC
	SCF
	RET
NUTB_SEND:
	POP	AF
	LD	BC,NEXT_UART_TX
	OUT	(C),A
	POP	HL
	POP	DE
	POP	BC
	OR	A
	RET

;------------------------------------------------------------------------------
; NEXT_UART_RX_BYTE: Receive byte from Next ESP UART ($143B) with timeout
; Input:  CFG_TIMEOUT_S (1..15 seconds approx at 28MHz Z80N)
; Output: CY=0 -> A = received byte; CY=1 -> timeout or ESC abort
; Preserves: BC, DE, HL
;------------------------------------------------------------------------------
NEXT_UART_RX_BYTE:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	; Fast path: check RX avail immediately
	LD	BC,NEXT_UART_TX
	IN	A,(C)
	BIT	0,A
	JR	NZ,NURB_GOT
	LD	A,(CFG_TIMEOUT_S)
	OR	A
	JR	NZ,NURB_OK
	LD	A,4
NURB_OK:
	LD	H,A			; Outer seconds counter
NURB_OUTER:
	LD	DE,55000		; ~0.25s..1.0s inner spin per outer
NURB_INNER:
	LD	BC,NEXT_UART_TX
	IN	A,(C)
	BIT	0,A
	JR	NZ,NURB_GOT
	LD	A,E
	AND	7FH
	JR	NZ,NURB_DEC
	PUSH	HL
	PUSH	DE
	IFDEF	NW_SPIN_HOOK
	LD	A,D
	AND	3FH
	OR	E
	CALL	Z,NW_SPIN_TICK
	ENDIF
	CALL	NW_CHECK_ABORT
	POP	DE
	POP	HL
	JR	C,NURB_TMO
NURB_DEC:
	DEC	DE
	LD	A,D
	OR	E
	JR	NZ,NURB_INNER
	DEC	H
	JR	NZ,NURB_OUTER
NURB_TMO:
	POP	HL
	POP	DE
	POP	BC
	SCF
	RET
NURB_GOT:
	LD	BC,NEXT_UART_RX
	IN	A,(C)
	POP	HL
	POP	DE
	POP	BC
	OR	A
	RET

	IFNDEF	NW_MINIMAL
;------------------------------------------------------------------------------
; NEXT_UART_DELAY_MS: Busy delay (~DE * 1ms at 28MHz Z80N)
;------------------------------------------------------------------------------
NEXT_UART_DELAY_MS:
	PUSH	BC
	PUSH	DE
NUDM_OUT:
	IFDEF	NW_SPIN_HOOK
	LD	A,E
	AND	7FH
	JR	NZ,NUDM_NO_SP
	CALL	NW_SPIN_TICK
	CALL	NW_CHECK_ABORT
	JR	C,NUDM_DONE
NUDM_NO_SP:
	ENDIF
	LD	BC,1000
NUDM_IN:
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,NUDM_IN
	DEC	DE
	LD	A,D
	OR	E
	JR	NZ,NUDM_OUT
NUDM_DONE:
	POP	DE
	POP	BC
	RET
	ENDIF				; !NW_MINIMAL

;------------------------------------------------------------------------------
; DRI CP/NET 1.2 Wire Framing over Next ESP-01 UART
;------------------------------------------------------------------------------
NW_WRITE_CKS:
	PUSH	AF
	ADD	A,C
	LD	C,A
	POP	AF
	JP	NEXT_UART_TX_BYTE

NW_READ_CKS:
	CALL	NEXT_UART_RX_BYTE
	RET	C
	PUSH	AF
	ADD	A,C
	LD	C,A
	POP	AF
	OR	A
	RET

NW_EXPECT_ACK:
	CALL	NEXT_UART_RX_BYTE
	RET	C
	CP	CPN_ACK
	RET	Z
	SCF
	RET

; NW_SEND_PACKET: Send DRI CP/NET 1.2 packet over ESP UART
; Input:  A = FMT, D = FNC, HL = payload ptr, B = payload len (1..255; 0=256)
; Output: CY=0 ACKed, CY=1 error/timeout
NW_SEND_PACKET:
	LD	(NW_HDR_BUF + 1),A	; FMT
	LD	A,(CFG_SERVER_ID)
	LD	(NW_HDR_BUF + 2),A	; DID
	LD	A,(CFG_CLIENT_ID)
	LD	(NW_HDR_BUF + 3),A	; SID
	LD	A,D
	LD	(NW_HDR_BUF + 4),A	; FNC
	LD	A,B
	LD	(NW_TX_LEN),A
	DEC	A
	LD	(NW_HDR_BUF + 5),A	; SIZ = len - 1
	LD	A,CPN_SOH
	LD	(NW_HDR_BUF),A
	LD	(NW_TX_PTR),HL
	LD	A,3			; Up to 3 retries
	LD	(NW_RETRIES),A
NWSP_TRY:
	LD	A,CPN_ENQ
	CALL	NEXT_UART_TX_BYTE
	JR	C,NWSP_RETRY
	CALL	NW_EXPECT_ACK
	JR	C,NWSP_RETRY
	; Send SOH + 5-byte header + HCS
	LD	HL,NW_HDR_BUF
	LD	B,6
	LD	C,0
NWSP_HDR:
	LD	A,(HL)
	INC	HL
	CALL	NW_WRITE_CKS
	JR	C,NWSP_RETRY
	DJNZ	NWSP_HDR
	XOR	A
	SUB	C			; HCS = (-sum) & 0xFF
	CALL	NEXT_UART_TX_BYTE
	JR	C,NWSP_RETRY
	CALL	NW_EXPECT_ACK
	JR	C,NWSP_RETRY
	; Send STX + payload + ETX + CKS + EOT
	LD	C,0
	LD	A,CPN_STX
	CALL	NW_WRITE_CKS
	JR	C,NWSP_RETRY
	LD	HL,(NW_TX_PTR)
	LD	A,(NW_TX_LEN)
	LD	B,A
NWSP_PAY:
	LD	A,(HL)
	INC	HL
	CALL	NW_WRITE_CKS
	JR	C,NWSP_RETRY
	DJNZ	NWSP_PAY
	LD	A,CPN_ETX
	CALL	NW_WRITE_CKS
	JR	C,NWSP_RETRY
	XOR	A
	SUB	C
	CALL	NEXT_UART_TX_BYTE
	JR	C,NWSP_RETRY
	LD	A,CPN_EOT
	CALL	NEXT_UART_TX_BYTE
	JR	C,NWSP_RETRY
	CALL	NW_EXPECT_ACK
	JR	NC,NWSP_OK
NWSP_RETRY:
	LD	HL,NW_RETRIES
	DEC	(HL)
	JR	NZ,NWSP_TRY
	SCF
	RET
NWSP_OK:
	OR	A
	RET

; NW_RECV_PACKET: Receive DRI CP/NET 1.2 packet into PKT_RX_BUF
; Output: CY=0 OK -> A = FMT, D = FNC, B = payload len, HL = PKT_RX_BUF
;         CY=1 timeout or protocol error
NW_RECV_PACKET:
	LD	A,3
	LD	(NW_RETRIES),A
NWRP_ENQ:
	CALL	NEXT_UART_RX_BYTE
	RET	C
	CP	CPN_ENQ
	JR	NZ,NWRP_ENQ
	LD	A,CPN_ACK
	CALL	NEXT_UART_TX_BYTE
	RET	C
	; Expect SOH + 5-byte header + HCS (7 bytes into NW_HDR_BUF)
	LD	HL,NW_HDR_BUF
	LD	B,7
	LD	C,0
NWRP_HDR:
	CALL	NW_READ_CKS
	RET	C
	LD	(HL),A
	INC	HL
	DJNZ	NWRP_HDR
	LD	A,(NW_HDR_BUF)
	CP	CPN_SOH
	JR	NZ,NWRP_NAK
	LD	A,C
	OR	A
	JR	NZ,NWRP_NAK
	LD	A,CPN_ACK
	CALL	NEXT_UART_TX_BYTE
	RET	C
	; Expect STX + payload + ETX + CKS + EOT
	LD	C,0
	CALL	NW_READ_CKS
	RET	C
	CP	CPN_STX
	JR	NZ,NWRP_NAK
	LD	HL,PKT_RX_BUF
	LD	A,(NW_HDR_BUF + 5)
	INC	A
	LD	(NW_TX_LEN),A		; Reuse for RX payload len
	LD	B,A
NWRP_PAY:
	CALL	NW_READ_CKS
	RET	C
	LD	(HL),A
	INC	HL
	DJNZ	NWRP_PAY
	CALL	NW_READ_CKS		; ETX
	RET	C
	CP	CPN_ETX
	JR	NZ,NWRP_NAK
	CALL	NW_READ_CKS		; CKS
	RET	C
	LD	A,C
	OR	A
	JR	NZ,NWRP_NAK
	CALL	NEXT_UART_RX_BYTE	; EOT
	RET	C
	LD	A,CPN_ACK
	CALL	NEXT_UART_TX_BYTE
	RET	C
	LD	A,(NW_HDR_BUF + 1)	; FMT
	LD	HL,NW_HDR_BUF + 4
	LD	D,(HL)			; FNC
	LD	HL,NW_TX_LEN
	LD	B,(HL)			; payload len
	LD	HL,PKT_RX_BUF
	OR	A
	RET
NWRP_NAK:
	LD	A,CPN_NAK
	CALL	NEXT_UART_TX_BYTE
	LD	HL,NW_RETRIES
	DEC	(HL)
	JR	NZ,NWRP_ENQ
	SCF
	RET

;------------------------------------------------------------------------------
; NW_SEC_BDOS_RPC: Send encrypted CP/NET 1.2 BDOS request over CP/NET-SEC v2.0
; Input:  A = orig CP/NET BDOS FNC (e.g. FNC_LOGIN, FNC_OPEN, FNC_READSEQ...)
;         HL = orig BDOS payload ptr, B = orig BDOS payload len (0..240)
; Output: CY=0 OK -> HL = decrypted BDOS response payload (at PKT_RX_BUF+6),
;                    B = response payload length
;         CY=1 error (transport, MAC tamper, or replay failure)
;------------------------------------------------------------------------------
	IFNDEF	NW_MINIMAL
NW_SEC_BDOS_RPC:
	; Build [orig_bdos_fnc || orig_bdos_payload] in PKT_TX_BUF
	LD	DE,PKT_TX_BUF
	LD	(DE),A
	INC	DE
	LD	A,B
	OR	A
	JR	Z,NSBR_NO_PL
	PUSH	BC
	LD	C,B
	LD	B,0
	LDIR
	POP	BC
NSBR_NO_PL:
	JR	NSBR_SEAL
	ENDIF

; NW_SEC_BDOS_INPLACE: Zero-copy variant when payload is already at PKT_TX_BUF+1
; Input: A = orig BDOS FNC, B = orig payload len (0..240)
NW_SEC_BDOS_INPLACE:
	LD	(PKT_TX_BUF),A
NSBR_SEAL:
	INC	B			; inner_len = 1 + orig_len
	LD	A,FNC_SEC_BDOS
	LD	HL,PKT_TX_BUF
	CALL	SEC_SEAL_C2S		; Output: A = wire_len at SEC_WIRE_BUF
	LD	B,A
	LD	A,FMT_SEC_REQ
	LD	D,0			; Outer FNC = 0 (hidden in ciphertext)
	LD	HL,SEC_WIRE_BUF
	CALL	NW_SEND_PACKET
	RET	C
	CALL	NW_RECV_PACKET
	RET	C
	CP	FMT_SEC_RESP
	JR	NZ,NSBR_FAIL
	; HL = PKT_RX_BUF, B = wire_len
	CALL	SEC_OPEN_S2C		; CY=0 -> A=inner_fnc, B=inner_len
	RET	C
	CP	FNC_SEC_BDOS
	JR	NZ,NSBR_FAIL
	LD	HL,PKT_RX_BUF + 6	; Decrypted BDOS response payload
	OR	A
	RET
NSBR_FAIL:
	SCF
	RET

;------------------------------------------------------------------------------
; Volatile Session Cache ("GIT2", 64B at ((0x0007)-9)*256 + 0xC0)
; Shared seamlessly across NEXTWIFI.COM, GITNEXT.COM, CPNETW.COM, CPNETW.PRL
;------------------------------------------------------------------------------
NW_GET_SES_ADDR:
	LD	A,(0007H)
	CP	30H
	RET	C
	SUB	9
	LD	H,A
	LD	L,0C0H
	OR	A
	RET

NW_LOAD_SESSION:
	CALL	NW_GET_SES_ADDR
	RET	C
	PUSH	HL
	LD	B,64
	XOR	A
NLS_CK:
	ADD	A,(HL)
	INC	HL
	DJNZ	NLS_CK
	POP	HL
	OR	A
	JR	NZ,NLS_BAD
	LD	A,(HL)
	CP	'G'
	JR	NZ,NLS_BAD
	INC	HL
	LD	A,(HL)
	CP	'I'
	JR	NZ,NLS_BAD
	INC	HL
	LD	A,(HL)
	CP	'T'
	JR	NZ,NLS_BAD
	INC	HL
	LD	A,(HL)
	CP	'2'
	JR	NZ,NLS_BAD
	INC	HL
	LD	A,(HL)			; SESS_ID
	OR	A
	JR	Z,NLS_BAD
	LD	(SESS_ID),A
	LD	(SEC_SESS_ID),A
	INC	HL
	LD	A,(HL)			; SEC_FLAGS
	LD	(SEC_CACHE_FLAGS),A
	AND	01H
	JR	Z,NLS_BAD		; Must have ENC=1
	LD	(SEC_ACTIVE),A
	INC	HL
	LD	DE,SEC_TX_SEQ
	LD	BC,4
	LDIR
	LD	DE,SEC_RX_SEQ
	LD	BC,4
	LDIR
	LD	DE,AUTH_TOKEN
	LD	BC,8
	LDIR
	LD	DE,SEC_K_SESS
	LD	BC,32
	LDIR
	LD	DE,SEC_HOST_FP
	LD	BC,8
	LDIR
	LD	A,(HL)			; Byte 62: CFG_SERVER_ID
	LD	(CFG_SERVER_ID),A
	LD	(SEC_DID),A
	LD	A,(CFG_CLIENT_ID)
	LD	(SEC_SID),A
	CALL	SEC_DERIVE_SUBKEYS
	OR	A
	RET
NLS_BAD:
	SCF
	RET

NW_SAVE_SESSION:
	CALL	NW_GET_SES_ADDR
	RET	C
	PUSH	HL
	LD	(HL),'G'
	INC	HL
	LD	(HL),'I'
	INC	HL
	LD	(HL),'T'
	INC	HL
	LD	(HL),'2'
	INC	HL
	LD	A,(SESS_ID)
	LD	(HL),A
	INC	HL
	LD	A,(SEC_CACHE_FLAGS)
	OR	03H			; bit0=ENC, bit1=WIFI_ACTIVE
	LD	(HL),A
	INC	HL
	EX	DE,HL
	LD	HL,SEC_TX_SEQ
	LD	BC,4
	LDIR
	LD	HL,SEC_RX_SEQ
	LD	BC,4
	LDIR
	LD	HL,AUTH_TOKEN
	LD	BC,8
	LDIR
	LD	HL,SEC_K_SESS
	LD	BC,32
	LDIR
	LD	HL,SEC_HOST_FP
	LD	BC,8
	LDIR
	EX	DE,HL
	LD	A,(CFG_SERVER_ID)
	LD	(HL),A			; Byte 62: server DID
	INC	HL
	XOR	A
	LD	(HL),A			; Byte 63: checksum
	POP	HL
	LD	B,63
	XOR	A
NSS_CK:
	ADD	A,(HL)
	INC	HL
	DJNZ	NSS_CK
	NEG
	LD	(HL),A
	RET

	IFNDEF	NW_MINIMAL
NW_WIPE_SESSION:
	CALL	NW_GET_SES_ADDR
	JR	C,NWS_MEM
	LD	BC,64
	CALL	CRYPTO_WIPE
NWS_MEM:
	JP	SEC_CLEAR_KEYS
	ENDIF				; !NW_MINIMAL

; Wire framing scratch state
NW_HDR_BUF:	DS	7
NW_TX_LEN:	DB	0
NW_TX_PTR:	DW	0
NW_RETRIES:	DB	0
