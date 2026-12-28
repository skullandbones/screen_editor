;==============================================================================
; CPNET_CRYPTO.INC - CP/NET-SEC v2.0 Z80 Cryptographic Library
;
; Shared, position-independent (.PRL-safe) Z80 assembly implementation of:
;   - FIPS 180-4 SHA-256 (streaming Init/Update/Final + one-shot)
;   - RFC 2104   HMAC-SHA256 (streaming Init/Update/Final)
;   - RFC 8439   ChaCha20 stream cipher (20 rounds, 96-bit nonce)
;   - RFC 7748   X25519 Montgomery ladder (quarter-square accelerated)
;   - CP/NET-SEC v2.0 HKDF key schedule & FMT=0x82/0x83 Encrypt-then-MAC AEAD
;
; Includer requirements:
;   Define CRYPTO_BSS EQU <addr> (reserving CRYPTO_BSS_SIZE bytes in BSS).
;==============================================================================

FMT_SEC_REQ	EQU	82H
FMT_SEC_RESP	EQU	83H
FNC_SEC_KEYEX	EQU	17H

CAP_CRYPTO_V2	EQU	20H
CAP_CRYPTO_REQ	EQU	40H
CAP_PSK_REQ	EQU	80H

AUTH_MODE_CHAL	EQU	02H
AUTH_MODE_ENCPW	EQU	03H

SEC_PROTO_VER	EQU	02H
SEC_TAG_LEN	EQU	8

; Suppress DI/EI around shadow-register loops when caller runs permanently DI
; (RomWBW HBIOS far-RAM plugins or native ZX Spectrum Next .NEX executables).
	IFDEF	CRYPTO_FAR_RAM
	DEFINE	CRYPTO_NO_EI
	ENDIF
	IFDEF	TARGET_NEXT_NATIVE
	DEFINE	CRYPTO_NO_EI
	ENDIF

;==============================================================================
; Section 1: Generic Memory Wipe, Constant-Time Compare & Entropy Pool
;==============================================================================

; CRYPTO_WIPE: Zero BC bytes at HL
CRYPTO_WIPE:
	LD	A,B
	OR	C
	RET	Z
	XOR	A
CW_LP:
	LD	(HL),A
	INC	HL
	DEC	BC
	LD	A,B
	OR	C
	LD	A,0
	JR	NZ,CW_LP
	RET

; CRYPTO_CT_EQ: Constant-time compare B bytes at HL and DE -> Z if equal
CRYPTO_CT_EQ:
	LD	C,0
CCE_LP:
	LD	A,(DE)
	XOR	(HL)
	OR	C
	LD	C,A
	INC	HL
	INC	DE
	DJNZ	CCE_LP
	LD	A,C
	OR	A
	RET

	IFNDEF	CRYPTO_NO_X25519
; CRYPTO_ENTROPY_MIX: Mix byte A + Z80 R register into 32B SEC_ENT_POOL
CRYPTO_ENTROPY_MIX:
	PUSH	HL
	PUSH	BC
	LD	C,A
	LD	A,(SEC_ENT_POS)
	AND	1FH
	LD	L,A
	LD	H,0
	LD	DE,SEC_ENT_POOL
	ADD	HL,DE
	LD	A,R
	XOR	C
	LD	B,A
	LD	A,(HL)
	RLCA
	XOR	B
	LD	(HL),A
	LD	A,(SEC_ENT_POS)
	INC	A
	LD	(SEC_ENT_POS),A
	POP	BC
	POP	HL
	RET

; CRYPTO_GEN_RAND32: Stir SEC_ENT_POOL with SHA-256 -> 32B output at DE
CRYPTO_GEN_RAND32:
	PUSH	DE
	; Mix current R + increment counter into pool before hashing
	LD	A,(SEC_ENT_CTR)
	INC	A
	LD	(SEC_ENT_CTR),A
	CALL	CRYPTO_ENTROPY_MIX
	LD	HL,SEC_ENT_POOL
	LD	BC,32
	LD	DE,SEC_ENT_TMP
	CALL	SHA256_BUF
	; Ratchet pool forward: pool = SHA256(SEC_ENT_TMP || 0x5A)
	CALL	SHA256_INIT
	LD	HL,SEC_ENT_TMP
	LD	BC,32
	CALL	SHA256_UPDATE
	LD	HL,CRY_RATCHET_B
	LD	BC,1
	CALL	SHA256_UPDATE
	LD	DE,SEC_ENT_POOL
	CALL	SHA256_FINAL
	; Copy output to caller DE
	POP	DE
	LD	HL,SEC_ENT_TMP
	LD	BC,32
	LDIR
	RET
	ENDIF				; !CRYPTO_NO_X25519

;==============================================================================
; Section 2: FIPS 180-4 SHA-256 & RFC 2104 HMAC-SHA256
;==============================================================================

; SHA256_BUF: One-shot hash. HL=src, BC=len, DE=dst (32B)
SHA256_BUF:
	PUSH	DE
	PUSH	BC
	PUSH	HL
	CALL	SHA256_INIT
	POP	HL
	POP	BC
	CALL	SHA256_UPDATE
	POP	DE
	JP	SHA256_FINAL

; SHA256_INIT: Reset SHA-256 state
SHA256_INIT:
	LD	HL,SHA256_H0
	LD	DE,SHA_H
	LD	BC,32
	LDIR
	XOR	A
	LD	(SHA_BLEN),A
	LD	HL,0
	LD	(SHA_LEN_LO),HL
	LD	(SHA_LEN_HI),HL
	RET

; SHA256_UPDATE: Feed BC bytes from HL into SHA-256
SHA256_UPDATE:
	LD	A,B
	OR	C
	RET	Z
	; Add BC to 32-bit byte counter SHA_LEN
	PUSH	HL
	LD	HL,(SHA_LEN_LO)
	ADD	HL,BC
	LD	(SHA_LEN_LO),HL
	JR	NC,SU_NC
	LD	HL,(SHA_LEN_HI)
	INC	HL
	LD	(SHA_LEN_HI),HL
SU_NC:
	POP	HL
SU_LP:
	LD	A,(HL)
	INC	HL
	PUSH	HL
	PUSH	BC
	LD	C,A
	LD	A,(SHA_BLEN)
	LD	E,A
	LD	D,0
	LD	HL,SHA_BLK
	ADD	HL,DE
	LD	(HL),C
	INC	A
	LD	(SHA_BLEN),A
	CP	64
	JR	C,SU_NEXT
	XOR	A
	LD	(SHA_BLEN),A
	CALL	SHA256_COMPRESS
SU_NEXT:
	POP	BC
	POP	HL
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,SU_LP
	RET

; SHA256_FINAL: Pad, compress final block(s), write 32B digest to DE
SHA256_FINAL:
	PUSH	DE
	; Append 0x80 byte
	LD	A,(SHA_BLEN)
	LD	E,A
	LD	D,0
	LD	HL,SHA_BLK
	ADD	HL,DE
	LD	(HL),80H
	INC	A
	LD	(SHA_BLEN),A
	CP	57
	JR	C,SF_PAD56
	; Fill remaining bytes to 64 and compress
	LD	B,A
SF_Z64:
	LD	A,B
	CP	64
	JR	NC,SF_C1
	LD	E,A
	LD	D,0
	LD	HL,SHA_BLK
	ADD	HL,DE
	LD	(HL),0
	INC	B
	JR	SF_Z64
SF_C1:
	CALL	SHA256_COMPRESS
	XOR	A
	LD	(SHA_BLEN),A
SF_PAD56:
	LD	A,(SHA_BLEN)
SF_Z56:
	CP	56
	JR	NC,SF_WLEN
	LD	E,A
	LD	D,0
	LD	HL,SHA_BLK
	ADD	HL,DE
	LD	(HL),0
	INC	A
	JR	SF_Z56
SF_WLEN:
	; Write 64-bit big-endian bit length = SHA_LEN * 8 at SHA_BLK+56..63
	XOR	A
	LD	(SHA_BLK+56),A
	LD	(SHA_BLK+57),A
	LD	(SHA_BLK+58),A
	; Shift 32-bit SHA_LEN left by 3 into 5 bytes (b3..b0 + top 3 bits)
	LD	HL,(SHA_LEN_LO)
	LD	DE,(SHA_LEN_HI)
	LD	C,0
	LD	B,3
SF_SH3:
	ADD	HL,HL
	RL	E
	RL	D
	RL	C
	DJNZ	SF_SH3
	LD	A,C
	LD	(SHA_BLK+59),A
	LD	A,D
	LD	(SHA_BLK+60),A
	LD	A,E
	LD	(SHA_BLK+61),A
	LD	A,H
	LD	(SHA_BLK+62),A
	LD	A,L
	LD	(SHA_BLK+63),A
	CALL	SHA256_COMPRESS
	POP	DE
	LD	HL,SHA_H
	LD	BC,32
	LDIR
	RET

; SHA256_COMPRESS: Compress 64-byte big-endian block at SHA_BLK into SHA_H
SHA256_COMPRESS:
	; 1. Copy SHA_BLK (64B) into SHA_W[0..15] (big-endian 32-bit words)
	LD	HL,SHA_BLK
	LD	DE,SHA_W
	LD	BC,64
	LDIR

	; 2. Expand SHA_W[16..63]: W[i] = s1(W[i-2])+W[i-7]+s0(W[i-15])+W[i-16]
	LD	HL,SHA_W + 64		; &W[16]
	LD	B,48
SC_EXP:
	IFDEF	CRYPTO_FAR_RAM
	CALL	CRYPTO_YIELD
	ENDIF
	PUSH	BC
	PUSH	HL
	; SHA_T1 = s0(W[i-15])  (HL - 60)
	LD	DE,-60
	ADD	HL,DE
	CALL	SHA_SMALL_S0		; result in SHA_T1
	IFDEF	CRYPTO_FAR_RAM
	CALL	CRYPTO_YIELD
	ENDIF
	; SHA_T2 = s1(W[i-2])   (HL_orig - 8)
	POP	HL
	PUSH	HL
	LD	DE,-8
	ADD	HL,DE
	CALL	SHA_SMALL_S1		; result in SHA_T2
	; SHA_T1 += SHA_T2
	LD	HL,SHA_T1
	LD	DE,SHA_T2
	CALL	ADD32_BE
	; SHA_T1 += W[i-7] (HL_orig - 28)
	POP	HL
	PUSH	HL
	LD	DE,-28
	ADD	HL,DE
	EX	DE,HL
	LD	HL,SHA_T1
	CALL	ADD32_BE
	; SHA_T1 += W[i-16] (HL_orig - 64)
	POP	HL
	PUSH	HL
	LD	DE,-64
	ADD	HL,DE
	EX	DE,HL
	LD	HL,SHA_T1
	CALL	ADD32_BE
	; Store SHA_T1 into W[i]
	POP	DE			; DE = &W[i]
	PUSH	DE
	LD	HL,SHA_T1
	LD	BC,4
	LDIR
	POP	HL
	LD	DE,4
	ADD	HL,DE
	POP	BC
	DJNZ	SC_EXP

	; 3. Initialize working variables a..h = SHA_H[0..7]
	LD	HL,SHA_H
	LD	DE,SHA_V
	LD	BC,32
	LDIR

	; 4. 64 compression rounds
	LD	HL,SHA_W
	LD	(SHA_WPTR),HL
	LD	HL,SHA256_K
	LD	(SHA_KPTR),HL
	LD	B,64
SC_RND:
	IFDEF	CRYPTO_FAR_RAM
	CALL	CRYPTO_YIELD
	ENDIF
	PUSH	BC
	; SHA_T1 = h + S1(e) + Ch(e,f,g) + K[i] + W[i]
	LD	HL,SHA_V + 16		; e
	CALL	SHA_BIG_S1		; SHA_T1 = S1(e)
	; SHA_T2 = Ch(e,f,g) = (e & f) ^ (~e & g)
	CALL	SHA_CH			; SHA_T2 = Ch(e,f,g)
	LD	HL,SHA_T1
	LD	DE,SHA_T2
	CALL	ADD32_BE
	LD	HL,SHA_T1
	LD	DE,SHA_V + 28		; h
	CALL	ADD32_BE
	LD	HL,SHA_T1
	LD	DE,(SHA_KPTR)
	CALL	ADD32_BE
	LD	HL,SHA_T1
	LD	DE,(SHA_WPTR)
	CALL	ADD32_BE

	IFDEF	CRYPTO_FAR_RAM
	CALL	CRYPTO_YIELD
	ENDIF
	; SHA_T2 = S0(a) + Maj(a,b,c)
	LD	HL,SHA_V		; a
	CALL	SHA_BIG_S0		; SHA_T2 = S0(a)
	CALL	SHA_MAJ			; SHA_T3 = Maj(a,b,c)
	LD	HL,SHA_T2
	LD	DE,SHA_T3
	CALL	ADD32_BE

	; Shift working vars: h=g, g=f, f=e, e=d+T1, d=c, c=b, b=a, a=T1+T2
	; First save d + T1 into SHA_T3
	LD	HL,SHA_V + 12		; d
	LD	DE,SHA_T3
	LD	BC,4
	LDIR
	LD	HL,SHA_T3
	LD	DE,SHA_T1
	CALL	ADD32_BE
	; Compute new a = T1 + T2 in SHA_T1
	LD	HL,SHA_T1
	LD	DE,SHA_T2
	CALL	ADD32_BE
	; Shift SHA_V[0..27] right by 4 bytes (LDDR from +27 -> +31)
	LD	HL,SHA_V + 27
	LD	DE,SHA_V + 31
	LD	BC,28
	LDDR
	; Store new a (SHA_T1) -> SHA_V+0, new e (SHA_T3) -> SHA_V+16
	LD	HL,SHA_T1
	LD	DE,SHA_V
	LD	BC,4
	LDIR
	LD	HL,SHA_T3
	LD	DE,SHA_V + 16
	LD	BC,4
	LDIR

	; Advance WPTR and KPTR by 4
	LD	HL,(SHA_WPTR)
	LD	DE,4
	ADD	HL,DE
	LD	(SHA_WPTR),HL
	LD	HL,(SHA_KPTR)
	ADD	HL,DE
	LD	(SHA_KPTR),HL
	POP	BC
	DEC	B
	JP	NZ,SC_RND

	; 5. Add working vars a..h back into SHA_H[0..7]
	LD	HL,SHA_H
	LD	DE,SHA_V
	LD	B,8
SC_ADDH:
	PUSH	BC
	PUSH	HL
	PUSH	DE
	CALL	ADD32_BE
	POP	DE
	POP	HL
	LD	BC,4
	ADD	HL,BC
	EX	DE,HL
	ADD	HL,BC
	EX	DE,HL
	POP	BC
	DJNZ	SC_ADDH
	RET

; ADD32_BE: (HL) += (DE), 4-byte big-endian
ADD32_BE:
	INC	HL
	INC	HL
	INC	HL
	INC	DE
	INC	DE
	INC	DE
	OR	A
	LD	A,(DE)
	ADC	A,(HL)
	LD	(HL),A
	DEC	HL
	DEC	DE
	LD	A,(DE)
	ADC	A,(HL)
	LD	(HL),A
	DEC	HL
	DEC	DE
	LD	A,(DE)
	ADC	A,(HL)
	LD	(HL),A
	DEC	HL
	DEC	DE
	LD	A,(DE)
	ADC	A,(HL)
	LD	(HL),A
	RET

; XOR32_4B: (HL) ^= (DE), 4 bytes
XOR32_4B:
	LD	B,4
X32_LP:
	LD	A,(DE)
	XOR	(HL)
	LD	(HL),A
	INC	HL
	INC	DE
	DJNZ	X32_LP
	RET

; ROTR32_BE_N: Fast register rotate 4B BE at SHA_TMP right by B bits (1..31)
; Uses shortest bit-shift direction (<=3 bits) in registers (L,H,E,D).
; Preserves HL.
ROTR32_BE_N:
	PUSH	HL
	LD	HL,(SHA_TMP)		; L=b0(MSB), H=b1
	LD	DE,(SHA_TMP+2)		; E=b2, D=b3(LSB)
	LD	A,B
	AND	7
	CP	5
	JR	C,RR_RIGHT_DIR
	; Left direction: byte_rot = ((B + 7) >> 3) & 3, left_bits = 8 - rem
	LD	C,A
	LD	A,B
	ADD	A,7
	RRCA
	RRCA
	RRCA
	AND	3
	CALL	RR_DO_BYTES
	LD	A,8
	SUB	C
	LD	B,A
RR_L1:
	LD	A,L
	RLCA				; CY = bit 7 of L (MSB)
	RL	D
	RL	E
	RL	H
	RL	L
	DJNZ	RR_L1
	JR	RR_STORE
RR_RIGHT_DIR:
	LD	C,A			; C = rem (0..4)
	LD	A,B
	RRCA
	RRCA
	RRCA
	AND	3
	CALL	RR_DO_BYTES
	LD	A,C
	OR	A
	JR	Z,RR_STORE
	LD	B,A
RR_R1:
	LD	A,D
	RRCA				; CY = bit 0 of D (LSB)
	RR	L
	RR	H
	RR	E
	RR	D
	DJNZ	RR_R1
RR_STORE:
	LD	(SHA_TMP),HL
	LD	(SHA_TMP+2),DE
	POP	HL
	RET

; RR_DO_BYTES: Byte-rotate (L,H,E,D) right by A bytes (0..3). Preserves C.
RR_DO_BYTES:
	OR	A
	RET	Z
	DEC	A
	JR	Z,RR_B1
	DEC	A
	JR	Z,RR_B2
	; 3 bytes right = 1 byte left: (L,H,E,D) -> (H,E,D,L)
	LD	A,L
	LD	L,H
	LD	H,E
	LD	E,D
	LD	D,A
	RET
RR_B1:
	; 1 byte right: (L,H,E,D) -> (D,L,H,E)
	LD	A,D
	LD	D,E
	LD	E,H
	LD	H,L
	LD	L,A
	RET
RR_B2:
	; 2 bytes right: swap (L,H) <-> (E,D)
	EX	DE,HL
	RET

; SHR32_BE_N: Fast register logical shift right 4B BE at SHA_TMP by B bits
; Preserves HL.
SHR32_BE_N:
	PUSH	HL
	LD	HL,(SHA_TMP)		; L=b0(MSB), H=b1
	LD	DE,(SHA_TMP+2)		; E=b2, D=b3(LSB)
	LD	A,B
SR_BLOOP:
	CP	8
	JR	C,SR_BITS
	LD	D,E
	LD	E,H
	LD	H,L
	LD	L,0
	SUB	8
	JR	SR_BLOOP
SR_BITS:
	OR	A
	JR	Z,SR_STORE
	LD	B,A
SR_R1:
	SRL	L
	RR	H
	RR	E
	RR	D
	DJNZ	SR_R1
SR_STORE:
	LD	(SHA_TMP),HL
	LD	(SHA_TMP+2),DE
	POP	HL
	RET

; Copy 4B from (HL) to SHA_TMP (preserves HL)
SHA_LD_TMP:
	PUSH	HL
	LD	DE,SHA_TMP
	LD	BC,4
	LDIR
	POP	HL
	RET

; SHA_SMALL_S0: HL=word -> SHA_T1 = ROTR(7) ^ ROTR(18) ^ SHR(3)
SHA_SMALL_S0:
	CALL	SHA_LD_TMP
	LD	B,7
	CALL	ROTR32_BE_N
	PUSH	HL
	LD	HL,SHA_TMP
	LD	DE,SHA_T1
	LD	BC,4
	LDIR
	POP	HL
	CALL	SHA_LD_TMP
	LD	B,18
	CALL	ROTR32_BE_N
	PUSH	HL
	LD	HL,SHA_T1
	LD	DE,SHA_TMP
	CALL	XOR32_4B
	POP	HL
	CALL	SHA_LD_TMP
	LD	B,3
	CALL	SHR32_BE_N
	LD	HL,SHA_T1
	LD	DE,SHA_TMP
	JP	XOR32_4B

; SHA_SMALL_S1: HL=word -> SHA_T2 = ROTR(17) ^ ROTR(19) ^ SHR(10)
SHA_SMALL_S1:
	CALL	SHA_LD_TMP
	LD	B,17
	CALL	ROTR32_BE_N
	PUSH	HL
	LD	HL,SHA_TMP
	LD	DE,SHA_T2
	LD	BC,4
	LDIR
	POP	HL
	CALL	SHA_LD_TMP
	LD	B,19
	CALL	ROTR32_BE_N
	PUSH	HL
	LD	HL,SHA_T2
	LD	DE,SHA_TMP
	CALL	XOR32_4B
	POP	HL
	CALL	SHA_LD_TMP
	LD	B,10
	CALL	SHR32_BE_N
	LD	HL,SHA_T2
	LD	DE,SHA_TMP
	JP	XOR32_4B

; SHA_BIG_S0: HL=a -> SHA_T2 = ROTR(2) ^ ROTR(13) ^ ROTR(22)
SHA_BIG_S0:
	CALL	SHA_LD_TMP
	LD	B,2
	CALL	ROTR32_BE_N
	PUSH	HL
	LD	HL,SHA_TMP
	LD	DE,SHA_T2
	LD	BC,4
	LDIR
	POP	HL
	CALL	SHA_LD_TMP
	LD	B,13
	CALL	ROTR32_BE_N
	PUSH	HL
	LD	HL,SHA_T2
	LD	DE,SHA_TMP
	CALL	XOR32_4B
	POP	HL
	CALL	SHA_LD_TMP
	LD	B,22
	CALL	ROTR32_BE_N
	LD	HL,SHA_T2
	LD	DE,SHA_TMP
	JP	XOR32_4B

; SHA_BIG_S1: HL=e -> SHA_T1 = ROTR(6) ^ ROTR(11) ^ ROTR(25)
SHA_BIG_S1:
	CALL	SHA_LD_TMP
	LD	B,6
	CALL	ROTR32_BE_N
	PUSH	HL
	LD	HL,SHA_TMP
	LD	DE,SHA_T1
	LD	BC,4
	LDIR
	POP	HL
	CALL	SHA_LD_TMP
	LD	B,11
	CALL	ROTR32_BE_N
	PUSH	HL
	LD	HL,SHA_T1
	LD	DE,SHA_TMP
	CALL	XOR32_4B
	POP	HL
	CALL	SHA_LD_TMP
	LD	B,25
	CALL	ROTR32_BE_N
	LD	HL,SHA_T1
	LD	DE,SHA_TMP
	JP	XOR32_4B

; SHA_CH: SHA_T2 = (e & f) ^ (~e & g)
SHA_CH:
	LD	HL,SHA_V + 16		; e
	LD	DE,SHA_T2
	LD	B,4
SCH_LP:
	PUSH	BC
	PUSH	HL
	LD	C,(HL)			; C = e
	LD	A,4
	ADD	A,L
	LD	L,A
	JR	NC,SCH_N1
	INC	H
SCH_N1:
	LD	B,(HL)			; B = f
	LD	A,4
	ADD	A,L
	LD	L,A
	JR	NC,SCH_N2
	INC	H
SCH_N2:
	LD	H,(HL)			; H = g
	LD	A,C
	AND	B			; A = e & f
	LD	B,A
	LD	A,C
	CPL				; A = ~e
	AND	H			; A = ~e & g
	XOR	B
	LD	(DE),A
	INC	DE
	POP	HL
	INC	HL
	POP	BC
	DJNZ	SCH_LP
	RET

; SHA_MAJ: SHA_T3 = (a & b) ^ (a & c) ^ (b & c)
SHA_MAJ:
	LD	HL,SHA_V		; a
	LD	DE,SHA_T3
	LD	B,4
SMJ_LP:
	PUSH	BC
	PUSH	HL
	LD	C,(HL)			; a
	LD	A,4
	ADD	A,L
	LD	L,A
	JR	NC,SMJ_N1
	INC	H
SMJ_N1:
	LD	B,(HL)			; b
	LD	A,4
	ADD	A,L
	LD	L,A
	JR	NC,SMJ_N2
	INC	H
SMJ_N2:
	LD	A,(HL)			; c
	; (a & b) | (c & (a | b))
	LD	H,A			; H = c
	LD	A,C
	OR	B			; a | b
	AND	H			; c & (a | b)
	LD	H,A
	LD	A,C
	AND	B			; a & b
	OR	H
	LD	(DE),A
	INC	DE
	POP	HL
	INC	HL
	POP	BC
	DJNZ	SMJ_LP
	RET

;------------------------------------------------------------------------------
; Streaming HMAC-SHA256 (Key <= 64 bytes; hashes >64B keys automatically)
;------------------------------------------------------------------------------
; HMAC_INIT: HL = key ptr, BC = key len
HMAC_INIT:
	; Clear 64-byte HMAC_KPAD
	PUSH	HL
	PUSH	BC
	LD	HL,HMAC_KPAD
	LD	BC,64
	CALL	CRYPTO_WIPE
	POP	BC
	POP	HL
	; If key_len > 64, hash key into HMAC_KPAD[0..31]
	LD	A,B
	OR	A
	JR	NZ,HMI_HASH
	LD	A,C
	CP	65
	JR	C,HMI_CP
HMI_HASH:
	LD	DE,HMAC_KPAD
	CALL	SHA256_BUF
	JR	HMI_IPAD
HMI_CP:
	LD	A,C
	OR	A
	JR	Z,HMI_IPAD
	LD	DE,HMAC_KPAD
	LDIR
HMI_IPAD:
	; XOR HMAC_KPAD with 0x36 -> HMAC_PADTMP
	LD	HL,HMAC_KPAD
	LD	DE,HMAC_PADTMP
	LD	B,64
HMI_ILP:
	LD	A,(HL)
	XOR	36H
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	HMI_ILP
	CALL	SHA256_INIT
	LD	HL,HMAC_PADTMP
	LD	BC,64
	JP	SHA256_UPDATE

; HMAC_UPDATE: HL = msg chunk, BC = len
HMAC_UPDATE:
	JP	SHA256_UPDATE

; HMAC_FINAL: DE = 32B MAC output
HMAC_FINAL:
	PUSH	DE
	LD	DE,HMAC_INNER
	CALL	SHA256_FINAL
	; XOR HMAC_KPAD with 0x5C -> HMAC_PADTMP
	LD	HL,HMAC_KPAD
	LD	DE,HMAC_PADTMP
	LD	B,64
HMF_OLP:
	LD	A,(HL)
	XOR	5CH
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	HMF_OLP
	CALL	SHA256_INIT
	LD	HL,HMAC_PADTMP
	LD	BC,64
	CALL	SHA256_UPDATE
	LD	HL,HMAC_INNER
	LD	BC,32
	CALL	SHA256_UPDATE
	POP	DE
	JP	SHA256_FINAL

;==============================================================================
; Section 3: RFC 8439 ChaCha20 Stream Cipher
;==============================================================================

; CHACHA20_XOR: In-place XOR of BC bytes at HL.
; Requires CC_KEY_PTR (32B), CC_NONCE_PTR (12B), CC_CTR (4B LE) set.
CHACHA20_XOR:
	LD	A,B
	OR	C
	RET	Z
	LD	(CC_DAT_PTR),HL
	LD	(CC_DAT_REM),BC
CC_BLK_LP:
	; Build 64B CC_INIT = const(16) || key(32) || ctr(4) || nonce(12)
	LD	HL,CHACHA_CONST
	LD	DE,CC_INIT
	LD	BC,16
	LDIR
	LD	HL,(CC_KEY_PTR)
	LD	BC,32
	LDIR
	LD	HL,CC_CTR
	LD	BC,4
	LDIR
	LD	HL,(CC_NONCE_PTR)
	LD	BC,12
	LDIR
	; Copy CC_INIT -> CC_WORK
	LD	HL,CC_INIT
	LD	DE,CC_WORK
	LD	BC,64
	LDIR
	; 10 double-rounds (8 quarter-rounds each)
	LD	B,10
CC_DR_LP:
	PUSH	BC
	LD	HL,CC_QR_TBL
	LD	B,8
CC_QR_LP:
	IFDEF	CRYPTO_FAR_RAM
	CALL	CRYPTO_YIELD
	ENDIF
	PUSH	BC
	LD	A,(HL)
	INC	HL
	LD	(CC_QA),A
	LD	A,(HL)
	INC	HL
	LD	(CC_QB),A
	LD	A,(HL)
	INC	HL
	LD	(CC_QC),A
	LD	A,(HL)
	INC	HL
	LD	(CC_QD),A
	PUSH	HL
	CALL	CC_DO_QROUND
	POP	HL
	POP	BC
	DJNZ	CC_QR_LP
	POP	BC
	DJNZ	CC_DR_LP

	; CC_WORK[0..15] += CC_INIT[0..15] (little-endian 32-bit add)
	LD	HL,CC_WORK
	LD	DE,CC_INIT
	LD	B,16
CC_ADD_LP:
	PUSH	BC
	CALL	ADD32_LE_ADV
	POP	BC
	DJNZ	CC_ADD_LP

	; XOR min(64, CC_DAT_REM) bytes from CC_WORK into (CC_DAT_PTR)
	LD	DE,CC_WORK
	LD	HL,(CC_DAT_PTR)
	LD	BC,(CC_DAT_REM)
	LD	A,64
	LD	(CC_TMP_B),A
CC_XOR_LP:
	LD	A,B
	OR	C
	RET	Z
	LD	A,(DE)
	XOR	(HL)
	LD	(HL),A
	INC	HL
	INC	DE
	DEC	BC
	LD	A,(CC_TMP_B)
	DEC	A
	LD	(CC_TMP_B),A
	JR	NZ,CC_XOR_LP
	LD	(CC_DAT_PTR),HL
	LD	(CC_DAT_REM),BC
	; Increment 32-bit little-endian CC_CTR
	LD	HL,CC_CTR
	INC	(HL)
	JP	NZ,CC_BLK_LP
	INC	HL
	INC	(HL)
	JP	NZ,CC_BLK_LP
	INC	HL
	INC	(HL)
	JP	NZ,CC_BLK_LP
	INC	HL
	INC	(HL)
	JP	CC_BLK_LP

; ADD32_LE_ADV: (HL) += (DE) 4B LE, advancing HL and DE by 4
ADD32_LE_ADV:
	OR	A
	LD	A,(DE)
	ADC	A,(HL)
	LD	(HL),A
	INC	HL
	INC	DE
	LD	A,(DE)
	ADC	A,(HL)
	LD	(HL),A
	INC	HL
	INC	DE
	LD	A,(DE)
	ADC	A,(HL)
	LD	(HL),A
	INC	HL
	INC	DE
	LD	A,(DE)
	ADC	A,(HL)
	LD	(HL),A
	INC	HL
	INC	DE
	RET

; CC_WORD_PTR: A = byte offset (0..60) -> HL = CC_WORK + A (preserves DE)
CC_WORD_PTR:
	PUSH	DE
	LD	L,A
	LD	H,0
	LD	DE,CC_WORK
	ADD	HL,DE
	POP	DE
	RET

; CC_ADD_W: word(A) += word(C)
CC_ADD_W:
	PUSH	AF
	LD	A,C
	CALL	CC_WORD_PTR
	EX	DE,HL			; DE = &work[c]
	POP	AF
	CALL	CC_WORD_PTR		; HL = &work[a]
	JP	ADD32_LE_ADV

; CC_XOR_W: word(A) ^= word(C)
CC_XOR_W:
	PUSH	AF
	LD	A,C
	CALL	CC_WORD_PTR
	EX	DE,HL
	POP	AF
	CALL	CC_WORD_PTR
	JP	XOR32_4B

; CC_DO_QROUND: ChaCha20 quarter-round on (CC_QA, CC_QB, CC_QC, CC_QD)
CC_DO_QROUND:
	; 1. a += b; d ^= a; d <<<= 16
	LD	A,(CC_QB)
	LD	C,A
	LD	A,(CC_QA)
	CALL	CC_ADD_W
	LD	A,(CC_QA)
	LD	C,A
	LD	A,(CC_QD)
	CALL	CC_XOR_W
	LD	A,(CC_QD)
	CALL	CC_ROTL16

	; 2. c += d; b ^= c; b <<<= 12
	LD	A,(CC_QD)
	LD	C,A
	LD	A,(CC_QC)
	CALL	CC_ADD_W
	LD	A,(CC_QC)
	LD	C,A
	LD	A,(CC_QB)
	CALL	CC_XOR_W
	LD	A,(CC_QB)
	CALL	CC_ROTL12

	; 3. a += b; d ^= a; d <<<= 8
	LD	A,(CC_QB)
	LD	C,A
	LD	A,(CC_QA)
	CALL	CC_ADD_W
	LD	A,(CC_QA)
	LD	C,A
	LD	A,(CC_QD)
	CALL	CC_XOR_W
	LD	A,(CC_QD)
	CALL	CC_ROTL8

	; 4. c += d; b ^= c; b <<<= 7
	LD	A,(CC_QD)
	LD	C,A
	LD	A,(CC_QC)
	CALL	CC_ADD_W
	LD	A,(CC_QC)
	LD	C,A
	LD	A,(CC_QB)
	CALL	CC_XOR_W
	LD	A,(CC_QB)
	JP	CC_ROTL7

; Fast LE 32-bit left rotates on CC_WORK + A
CC_ROTL16:
	CALL	CC_WORD_PTR		; [b0,b1,b2,b3] -> [b2,b3,b0,b1]
	LD	C,(HL)
	INC	HL
	LD	B,(HL)
	INC	HL
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	LD	(HL),B
	DEC	HL
	LD	(HL),C
	DEC	HL
	LD	(HL),D
	DEC	HL
	LD	(HL),E
	RET

CC_ROTL8:
	CALL	CC_WORD_PTR		; [b0,b1,b2,b3] -> [b3,b0,b1,b2]
	LD	C,(HL)
	INC	HL
	LD	B,(HL)
	INC	HL
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	LD	(HL),E
	DEC	HL
	LD	(HL),B
	DEC	HL
	LD	(HL),C
	DEC	HL
	LD	(HL),D
	RET

CC_ROTL12:
	; Fast register ROTL8 load + 4x ROTL1 on LE (E=b0, D=b1, C=b2, B=b3)
	CALL	CC_WORD_PTR
	LD	D,(HL)			; m0 -> b1
	INC	HL
	LD	C,(HL)			; m1 -> b2
	INC	HL
	LD	B,(HL)			; m2 -> b3
	INC	HL
	LD	E,(HL)			; m3 -> b0 (already ROTL8)
	LD	A,B
	RLCA
	RL	E
	RL	D
	RL	C
	RL	B
	LD	A,B
	RLCA
	RL	E
	RL	D
	RL	C
	RL	B
	LD	A,B
	RLCA
	RL	E
	RL	D
	RL	C
	RL	B
	LD	A,B
	RLCA
	RL	E
	RL	D
	RL	C
	RL	B
	LD	(HL),B
	DEC	HL
	LD	(HL),C
	DEC	HL
	LD	(HL),D
	DEC	HL
	LD	(HL),E
	RET

CC_ROTL7:
	; Fast register ROTL8 load + 1x ROTR1 on LE (E=b0, D=b1, C=b2, B=b3)
	CALL	CC_WORD_PTR
	LD	D,(HL)			; m0 -> b1
	INC	HL
	LD	C,(HL)			; m1 -> b2
	INC	HL
	LD	B,(HL)			; m2 -> b3
	INC	HL
	LD	E,(HL)			; m3 -> b0 (already ROTL8)
	LD	A,E
	RRCA				; CY = bit 0 of E (LSB)
	RR	B
	RR	C
	RR	D
	RR	E
	LD	(HL),B
	DEC	HL
	LD	(HL),C
	DEC	HL
	LD	(HL),D
	DEC	HL
	LD	(HL),E
	RET

;==============================================================================
; Section 4: RFC 7748 X25519 Ephemeral ECDH (p = 2^255 - 19, 32B LE limbs)
;==============================================================================
	IFNDEF	CRYPTO_NO_X25519

; X25519_INIT_QS: Detect Z180/eZ80 MLT or build 1KB Quarter-Square table
; QS_READY states: 0=uninit, 1=Z80 QS table ready, 2=Z180/eZ80 MLT active
X25519_INIT_QS:
	LD	A,(QS_READY)
	OR	A
	RET	NZ
	IFNDEF	TARGET_NEXT_CPM
	; Detect Z180/eZ80 hardware MLT via RomWBW HBIOS SYSGET_CPUINFO
	IFDEF	CRYPTO_FAR_RAM
	LD	B,0F8H			; BF_SYSGET
	LD	C,0F0H			; BF_SYSGET_CPUINFO
	CALL	CALL_HBIOS
	ELSE
	LD	A,(0FFF0H)
	CP	0C3H			; RomWBW HBIOS JP vector present?
	JR	NZ,XQS_Z80
	LD	B,0F8H			; BF_SYSGET
	LD	C,0F0H			; BF_SYSGET_CPUINFO
	CALL	0FFF0H
	ENDIF
	OR	A
	JR	NZ,XQS_Z80
	; H = HB_CPUTYPE: 1=Z180, 2=Z180-K, 3=Z180-N, 5=eZ80
	LD	A,H
	CP	5
	JR	Z,XQS_CHK_MLT
	OR	A
	JR	Z,XQS_Z80
	CP	4
	JR	NC,XQS_Z80
XQS_CHK_MLT:
	; Live-verify MLT BC (2 * 3 == 6) before enabling fast path
	LD	BC,0203H
	XOR	A
	DB	0EDH,4CH		; Z180/eZ80: MLT BC -> BC = 0x0006
	LD	A,B
	OR	A
	JR	NZ,XQS_Z80
	LD	A,C
	CP	6
	JR	NZ,XQS_Z80
	LD	A,2
	LD	(QS_READY),A
	RET
	ENDIF				; !TARGET_NEXT_CPM
XQS_Z80:
	; Compute page-aligned base page inside QS_RAW (1280B BSS)
	LD	HL,QS_RAW + 255
	LD	A,H
	LD	(QS_PG),A
	LD	HL,0			; sq_lo (16-bit)
	LD	(QS_SQ_LO),HL
	XOR	A
	LD	(QS_SQ_HI),A		; sq_hi (bit 16..17)
	LD	DE,0			; x = 0..511
	LD	BC,512
XQS_LP:
	PUSH	BC
	PUSH	DE
	; Compute sq >> 2 into BC (from QS_SQ_HI:QS_SQ_LO)
	LD	HL,(QS_SQ_LO)
	LD	A,(QS_SQ_HI)
	SRL	A
	RR	H
	RR	L
	SRL	A
	RR	H
	RR	L
	LD	B,H
	LD	C,L
	; Store C -> QS_LO[x] at (QS_PG+D, E), B -> QS_HI[x] at (+2)
	LD	A,(QS_PG)
	ADD	A,D
	LD	H,A
	LD	L,E
	LD	(HL),C
	INC	H
	INC	H
	LD	(HL),B
	; sq += 2*x + 1
	EX	DE,HL			; HL = x
	ADD	HL,HL			; 2*x (0..1022)
	INC	HL			; 2*x + 1 (1..1023)
	LD	DE,(QS_SQ_LO)
	ADD	HL,DE
	LD	(QS_SQ_LO),HL
	JR	NC,XQS_NC
	LD	A,(QS_SQ_HI)
	INC	A
	LD	(QS_SQ_HI),A
XQS_NC:
	POP	DE
	INC	DE
	POP	BC
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,XQS_LP
	LD	A,1
	LD	(QS_READY),A
	RET

; X25519_SCALARMULT: HL=scalar(32B), DE=u_coord(32B), result in FE_OUT(32B)
X25519_SCALARMULT:
	PUSH	DE
	PUSH	HL
	CALL	X25519_INIT_QS
	; Copy and clamp scalar into FE_K
	POP	HL
	LD	DE,FE_K
	LD	BC,32
	LDIR
	LD	A,(FE_K)
	AND	0F8H
	LD	(FE_K),A
	LD	A,(FE_K+31)
	AND	7FH
	OR	40H
	LD	(FE_K+31),A
	; Copy u_coord into FE_X1 (clear bit 255 per RFC 7748)
	POP	HL
	LD	DE,FE_X1
	LD	BC,32
	LDIR
	LD	A,(FE_X1+31)
	AND	7FH
	LD	(FE_X1+31),A

	; Detect basepoint u == 9 ([9, 0..0]) for fast FE_MUL9 path
	XOR	A
	LD	(FE_IS_B9),A
	LD	A,(FE_X1)
	CP	9
	JR	NZ,XM_NB9
	LD	HL,FE_X1 + 1
	LD	B,31
	XOR	A
XM_CB9:
	OR	(HL)
	INC	HL
	DJNZ	XM_CB9
	OR	A
	JR	NZ,XM_NB9
	LD	A,1
	LD	(FE_IS_B9),A
XM_NB9:

	; Initialize ladder: x2=1, z2=0, x3=x1, z3=1, swap=0
	LD	HL,FE_X2
	LD	BC,32
	CALL	CRYPTO_WIPE
	LD	A,1
	LD	(FE_X2),A
	LD	HL,FE_Z2
	LD	BC,32
	CALL	CRYPTO_WIPE
	LD	HL,FE_X1
	LD	DE,FE_X3
	LD	BC,32
	LDIR
	LD	HL,FE_Z3
	LD	BC,32
	CALL	CRYPTO_WIPE
	LD	A,1
	LD	(FE_Z3),A
	XOR	A
	LD	(FE_SWAP),A

	; Ladder loop: t = 254 down to 0
	LD	A,254
	LD	(FE_BIT_T),A
XM_LADDER:
	IFDEF	GIT_ABORT_HOOK
	CALL	CHECK_USER_ABORT
	RET	C
	ENDIF
	IFDEF	KEX_PROG_HOOK
	LD	A,(FE_IS_B9)
	OR	A
	LD	A,42			; Pass 1 (u=9): ~41% across 255 steps
	JR	NZ,XM_PTK
	LD	A,51			; Pass 2 (srv_pub): ~50% across 255
XM_PTK:
	CALL	KEX_PROG_STEP
	ENDIF
	; Extract bit t of FE_K -> A (0 or 1)
	LD	A,(FE_BIT_T)
	LD	C,A
	SRL	A
	SRL	A
	SRL	A			; byte index 0..31
	LD	L,A
	LD	H,0
	LD	DE,FE_K
	ADD	HL,DE
	LD	D,(HL)
	LD	A,C
	AND	07H
	LD	B,A
	INC	B
XM_SHB:
	RR	D
	DJNZ	XM_SHB
	LD	A,0
	RLA				; A = kt (0 or 1)
	LD	(FE_KT),A
	LD	HL,FE_SWAP
	XOR	(HL)			; swap ^= kt
	CALL	FE_CSWAP_XZ
	LD	A,(FE_KT)
	LD	(FE_SWAP),A

	; A = x2 + z2
	LD	HL,FE_X2
	LD	DE,FE_Z2
	LD	BC,FE_A
	CALL	FE_ADD
	; AA = A^2
	LD	HL,FE_A
	LD	BC,FE_AA
	CALL	FE_SQ
	; B = x2 - z2
	LD	HL,FE_X2
	LD	DE,FE_Z2
	LD	BC,FE_B
	CALL	FE_SUB
	; BB = B^2
	LD	HL,FE_B
	LD	BC,FE_BB
	CALL	FE_SQ
	; E = AA - BB
	LD	HL,FE_AA
	LD	DE,FE_BB
	LD	BC,FE_E
	CALL	FE_SUB
	; C = x3 + z3
	LD	HL,FE_X3
	LD	DE,FE_Z3
	LD	BC,FE_C
	CALL	FE_ADD
	; D = x3 - z3
	LD	HL,FE_X3
	LD	DE,FE_Z3
	LD	BC,FE_D
	CALL	FE_SUB
	; DA = D * A
	LD	HL,FE_D
	LD	DE,FE_A
	LD	BC,FE_DA
	CALL	FE_MUL
	; CB = C * B
	LD	HL,FE_C
	LD	DE,FE_B
	LD	BC,FE_CB
	CALL	FE_MUL
	; x3 = (DA + CB)^2  (reuse FE_A as tmp)
	LD	HL,FE_DA
	LD	DE,FE_CB
	LD	BC,FE_A
	CALL	FE_ADD
	LD	HL,FE_A
	LD	BC,FE_X3
	CALL	FE_SQ
	; z3 = x1 * (DA - CB)^2  (reuse FE_A, FE_B as tmp)
	LD	HL,FE_DA
	LD	DE,FE_CB
	LD	BC,FE_A
	CALL	FE_SUB
	LD	HL,FE_A
	LD	BC,FE_B
	CALL	FE_SQ
	LD	A,(FE_IS_B9)
	OR	A
	JR	NZ,XM_Z3_9
	LD	HL,FE_X1
	LD	DE,FE_B
	LD	BC,FE_Z3
	CALL	FE_MUL
	JR	XM_Z3_OK
XM_Z3_9:
	; Fast z3 = 9 * FE_B = 8*FE_B + FE_B (zero FE_MUL!)
	LD	HL,FE_B
	LD	DE,FE_B
	LD	BC,FE_Z3
	CALL	FE_ADD			; 2*B
	LD	HL,FE_Z3
	LD	DE,FE_Z3
	LD	BC,FE_Z3
	CALL	FE_ADD			; 4*B
	LD	HL,FE_Z3
	LD	DE,FE_Z3
	LD	BC,FE_Z3
	CALL	FE_ADD			; 8*B
	LD	HL,FE_Z3
	LD	DE,FE_B
	LD	BC,FE_Z3
	CALL	FE_ADD			; 9*B
XM_Z3_OK:
	; x2 = AA * BB
	LD	HL,FE_AA
	LD	DE,FE_BB
	LD	BC,FE_X2
	CALL	FE_MUL
	; z2 = E * (AA + a24 * E)
	LD	HL,FE_E
	LD	DE,FE_A
	CALL	FE_MUL_A24
	LD	HL,FE_AA
	LD	DE,FE_A
	LD	BC,FE_B
	CALL	FE_ADD
	LD	HL,FE_E
	LD	DE,FE_B
	LD	BC,FE_Z2
	CALL	FE_MUL

	LD	A,(FE_BIT_T)
	OR	A
	JR	Z,XM_DONE_L
	DEC	A
	LD	(FE_BIT_T),A
	JP	XM_LADDER

XM_DONE_L:
	LD	A,(FE_SWAP)
	CALL	FE_CSWAP_XZ
	; Compute FE_OUT = x2 * z2^(p-2) mod p
	CALL	FE_INV_Z2		; result in FE_A
	LD	HL,FE_X2
	LD	DE,FE_A
	LD	BC,FE_OUT
	CALL	FE_MUL
	LD	HL,FE_OUT
	JP	FE_CANON

; FE_CSWAP_XZ: Constant-time swap (x2,x3) and (z2,z3) if A==1
FE_CSWAP_XZ:
	OR	A
	LD	C,0
	JR	Z,FCS_GO
	LD	C,0FFH
FCS_GO:
	LD	HL,FE_X2
	LD	DE,FE_X3
	CALL	FE_CSWAP_32
	LD	HL,FE_Z2
	LD	DE,FE_Z3
FE_CSWAP_32:
	LD	B,32
FCS32_LP:
	LD	A,(DE)
	XOR	(HL)
	AND	C
	LD	(FE_TMP_B),A
	XOR	(HL)
	LD	(HL),A
	LD	A,(FE_TMP_B)
	EX	DE,HL
	XOR	(HL)
	LD	(HL),A
	EX	DE,HL
	INC	HL
	INC	DE
	DJNZ	FCS32_LP
	RET

; FE_ADD: (BC) = (HL) + (DE) mod p (unreduced 32B)
FE_ADD:
	LD	(FE_DST),BC
	PUSH	BC
	POP	IX
	LD	B,32
	OR	A
FEA_LP:
	LD	A,(DE)
	ADC	A,(HL)
	LD	(IX+0),A
	INC	HL
	INC	DE
	INC	IX
	DJNZ	FEA_LP
	RET	NC
	; Fold carry out (2^256 == 38 mod p)
	LD	HL,(FE_DST)
	LD	A,38
	JP	FE_ADD_U8

; FE_SUB: (BC) = (HL) - (DE) mod p (unreduced 32B)
FE_SUB:
	LD	(FE_DST),BC
	PUSH	BC
	POP	IX
	LD	B,32
	OR	A
FES_LP:
	LD	A,(DE)
	LD	C,A
	LD	A,(HL)
	SBC	A,C
	LD	(IX+0),A
	INC	HL
	INC	DE
	INC	IX
	DJNZ	FES_LP
	RET	NC
	; Borrow -> subtract 38; if second borrow, subtract 38 once more
	LD	HL,(FE_DST)
	CALL	FE_SUB_38
	RET	NC
	LD	HL,(FE_DST)
FE_SUB_38:
	LD	A,(HL)
	SUB	38
	LD	(HL),A
	RET	NC
	INC	HL
	LD	B,31
FS38_LP:
	LD	A,(HL)
	SBC	A,0
	LD	(HL),A
	RET	NC
	INC	HL
	DJNZ	FS38_LP
	SCF
	RET

; FE_ADD_U8: Add small byte A to 32B LE at HL; fold carry*38 if needed
FE_ADD_U8:
	PUSH	HL
	ADD	A,(HL)
	LD	(HL),A
	JR	NC,FA8_OK
	INC	HL
	LD	B,31
FA8_LP:
	LD	A,(HL)
	ADC	A,0
	LD	(HL),A
	JR	NC,FA8_OK
	INC	HL
	DJNZ	FA8_LP
	POP	HL
	; Second fold cannot overflow byte 31
	LD	A,38
	ADD	A,(HL)
	LD	(HL),A
	RET	NC
	INC	HL
	LD	B,31
FA8_L2:
	INC	(HL)
	RET	NZ
	INC	HL
	DJNZ	FA8_L2
	RET
FA8_OK:
	POP	HL
	RET

;==============================================================================
; 1-Level Karatsuba Field Multiply & Square (Z180 MLT / Z80 QS + Row-Carry)
; Scratch overlays idle SHA_W (256B, wiped by SEC_WIPE_TEMP):
;   KM_S1(16), KM_S2(16), KM_P2(33), KM_CA(1), KM_CB(1), KM_DST/A/B(6) = 73B
;==============================================================================
KM_S1		EQU	SHA_W
KM_S2		EQU	SHA_W + 16
KM_P2		EQU	SHA_W + 32
KM_CA		EQU	SHA_W + 65
KM_CB		EQU	SHA_W + 66
KM_DST		EQU	SHA_W + 67
KM_A		EQU	SHA_W + 69
KM_B		EQU	SHA_W + 71

; FE_MUL: (BC) = (HL) * (DE) mod p via 1-level Karatsuba (three 16x16 muls)
FE_MUL:
	LD	(FE_DST),BC
	LD	(FE_SRC1),HL
	LD	(FE_SRC2),DE

	; P0 = A0 * B0 -> FE_PROD[0..31]
	LD	BC,FE_PROD
	CALL	MUL16

	; P1 = A1 * B1 -> FE_PROD[32..63]
	LD	HL,(FE_SRC1)
	LD	DE,16
	ADD	HL,DE
	EX	DE,HL
	LD	HL,(FE_SRC2)
	LD	BC,16
	ADD	HL,BC
	EX	DE,HL			; HL = A1, DE = B1
	LD	BC,FE_PROD + 32
	CALL	MUL16

	; S1 = A0 + A1 (16B) + carry KM_CA
	LD	HL,(FE_SRC1)
	LD	DE,KM_S1
	CALL	KM_ADD16_HALVES
	LD	(KM_CA),A

	; S2 = B0 + B1 (16B) + carry KM_CB
	LD	HL,(FE_SRC2)
	LD	DE,KM_S2
	CALL	KM_ADD16_HALVES
	LD	(KM_CB),A

	; KM_P2[0..31] = S1 * S2, KM_P2[32] = 0
	LD	HL,KM_S1
	LD	DE,KM_S2
	LD	BC,KM_P2
	CALL	MUL16
	XOR	A
	LD	(KM_P2 + 32),A

	; Apply 1-bit carries: +ca*S2*2^128 + cb*S1*2^128 + (ca&cb)*2^256
	LD	A,(KM_CA)
	OR	A
	JR	Z,KMM_NCA
	LD	HL,KM_S2
	CALL	KM_ADD16_P2HI
KMM_NCA:
	LD	A,(KM_CB)
	OR	A
	JR	Z,KM_COMBINE_FOLD
	LD	HL,KM_S1
	CALL	KM_ADD16_P2HI
	LD	A,(KM_CA)
	OR	A
	JR	Z,KM_COMBINE_FOLD
	LD	HL,KM_P2 + 32
	INC	(HL)

; Shared Karatsuba recombination:
;   KM_P2[0..32] -= P0; KM_P2[0..32] -= P1; FE_PROD[16..63] += KM_P2[0..32]
KM_COMBINE_FOLD:
	LD	HL,FE_PROD
	CALL	KM_SUB32_P2
	LD	HL,FE_PROD + 32
	CALL	KM_SUB32_P2

	; Add 33B KM_P2[0..32] into FE_PROD[16..48], ripple carry into 49..63
	LD	HL,FE_PROD + 16
	LD	DE,KM_P2
	LD	B,33
	OR	A
KMC_ADD:
	LD	A,(DE)
	ADC	A,(HL)
	LD	(HL),A
	INC	HL
	INC	DE
	DJNZ	KMC_ADD
	JP	NC,FE_FOLD_PROD
KMC_RIP:
	INC	(HL)
	JP	NZ,FE_FOLD_PROD
	INC	HL
	JR	KMC_RIP

; KM_ADD16_HALVES: (DE)[0..15] = (HL)[0..15] + (HL+16)[0..15], ret A=carry(0/1)
KM_ADD16_HALVES:
	PUSH	DE
	POP	IX
	LD	E,L
	LD	D,H
	LD	BC,16
	ADD	HL,BC			; HL = src + 16, DE = src
	LD	B,16
	OR	A
KMAH_LP:
	LD	A,(DE)
	ADC	A,(HL)
	LD	(IX+0),A
	INC	HL
	INC	DE
	INC	IX
	DJNZ	KMAH_LP
	LD	A,0
	ADC	A,0
	RET

; KM_ADD16_P2HI: KM_P2[16..31] += (HL)[0..15], carry into KM_P2[32]
KM_ADD16_P2HI:
	LD	DE,KM_P2 + 16
	LD	B,16
	OR	A
KMA2_LP:
	LD	A,(DE)
	ADC	A,(HL)
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	KMA2_LP
	RET	NC
	LD	HL,KM_P2 + 32
	INC	(HL)
	RET

; KM_SUB32_P2: KM_P2[0..32] -= (HL)[0..31]
KM_SUB32_P2:
	LD	DE,KM_P2
	LD	B,32
	OR	A
KMS_LP:
	LD	A,(DE)
	SBC	A,(HL)
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	KMS_LP
	RET	NC
	LD	A,(DE)
	DEC	A
	LD	(DE),A
	RET

; MUL16: (BC)[0..31] = (HL)[0..15] * (DE)[0..15]
MUL16:
	LD	(KM_DST),BC
	LD	(KM_A),HL
	LD	(KM_B),DE
	; Zero 32-byte destination
	LD	H,B
	LD	L,C
	LD	D,B
	LD	E,C
	INC	DE
	LD	(HL),0
	LD	BC,31
	LDIR
	LD	A,(QS_READY)
	BIT	1,A
	JR	NZ,MUL16_Z180
	JP	MUL16_Z80

; MUL16_Z180: Hardware Z180 MLT BC + 4x-unrolled register row-carry (~87T/mul)
MUL16_Z180:
	XOR	A
	LD	(FE_I),A
MZ16_I:
	LD	A,(FE_I)
	LD	E,A
	LD	D,0
	LD	HL,(KM_A)
	ADD	HL,DE
	LD	A,(HL)
	OR	A
	JR	Z,MZ16_IN
	LD	HL,(KM_DST)
	ADD	HL,DE			; HL = &dst[i]
	LD	DE,(KM_B)		; DE = &b[0]
	LD	C,16			; count = 16
	IFNDEF	CRYPTO_NO_EI
	DI
	ENDIF
	CALL	ROW_MAC_Z180
	IFNDEF	CRYPTO_NO_EI
	EI
	ENDIF
MZ16_IN:
	LD	A,(FE_I)
	INC	A
	LD	(FE_I),A
	CP	16
	JR	C,MZ16_I
	RET

; ROW_MAC_Z180: 4x-unrolled Z180 MLT BC row multiply-accumulate
; Inputs: A = multiplier byte a_i, DE = &b[0], HL = &acc[0], C = count (1..32)
; Stores final carry K into acc[count] (caller guarantees acc[count] == 0).
ROW_MAC_Z180:
	LD	(RM4_B0 + 1),A
	LD	(RM4_B1 + 1),A
	LD	(RM4_B2 + 1),A
	LD	(RM4_B3 + 1),A
	LD	(RM1_B + 1),A
	LD	A,C
	EXX
	LD	C,A
	AND	03H			; Shadow C' = count % 4
	LD	B,C
	LD	C,A
	LD	A,B
	SRL	A
	SRL	A			; A = count / 4
	LD	B,A			; Shadow B' = quad count
	EXX
	XOR	A
	EX	AF,AF'			; A' = running carry K (0..255)
	EXX
	LD	A,B
	OR	A
	JR	Z,RMZ_TAIL_CHK
RMZ_Q_LP:
	EXX
	; Byte 0 of quad
	LD	A,(DE)
	INC	DE
	LD	C,A
RM4_B0:	LD	B,0
	DB	0EDH,4CH		; MLT BC (17T)
	EX	AF,AF'
	ADD	A,C
	JR	NC,RM4_N0
	INC	B
RM4_N0:	ADD	A,(HL)
	LD	(HL),A
	INC	HL
	LD	A,B
	ADC	A,0
	EX	AF,AF'
	; Byte 1 of quad
	LD	A,(DE)
	INC	DE
	LD	C,A
RM4_B1:	LD	B,0
	DB	0EDH,4CH
	EX	AF,AF'
	ADD	A,C
	JR	NC,RM4_N1
	INC	B
RM4_N1:	ADD	A,(HL)
	LD	(HL),A
	INC	HL
	LD	A,B
	ADC	A,0
	EX	AF,AF'
	; Byte 2 of quad
	LD	A,(DE)
	INC	DE
	LD	C,A
RM4_B2:	LD	B,0
	DB	0EDH,4CH
	EX	AF,AF'
	ADD	A,C
	JR	NC,RM4_N2
	INC	B
RM4_N2:	ADD	A,(HL)
	LD	(HL),A
	INC	HL
	LD	A,B
	ADC	A,0
	EX	AF,AF'
	; Byte 3 of quad
	LD	A,(DE)
	INC	DE
	LD	C,A
RM4_B3:	LD	B,0
	DB	0EDH,4CH
	EX	AF,AF'
	ADD	A,C
	JR	NC,RM4_N3
	INC	B
RM4_N3:	ADD	A,(HL)
	LD	(HL),A
	INC	HL
	LD	A,B
	ADC	A,0
	EX	AF,AF'
	EXX
	DJNZ	RMZ_Q_LP
RMZ_TAIL_CHK:
	LD	A,C			; Shadow C' = count % 4
	OR	A
	JR	Z,RMZ_FIN
	LD	B,A
RMZ_T_LP:
	EXX
	LD	A,(DE)
	INC	DE
	LD	C,A
RM1_B:	LD	B,0
	DB	0EDH,4CH
	EX	AF,AF'
	ADD	A,C
	JR	NC,RM1_N
	INC	B
RM1_N:	ADD	A,(HL)
	LD	(HL),A
	INC	HL
	LD	A,B
	ADC	A,0
	EX	AF,AF'
	EXX
	DJNZ	RMZ_T_LP
RMZ_FIN:
	EXX				; Back to Main: HL = &acc[count]
	EX	AF,AF'			; A = final carry K
	LD	(HL),A
	RET

; MUL16_Z80: Z80 page-aligned Quarter-Square + single-register row-carry
MUL16_Z80:
	XOR	A
	LD	(FE_I),A
M816_I:
	LD	A,(FE_I)
	LD	E,A
	LD	D,0
	LD	HL,(KM_A)
	ADD	HL,DE
	LD	A,(HL)
	OR	A
	JR	Z,M816_IN
	LD	E,A			; Main E = a[i]
	LD	A,(QS_PG)
	LD	D,A			; Main D = QS_PG
	IFNDEF	CRYPTO_NO_EI
	DI
	ENDIF
	EXX
	LD	DE,(KM_B)		; Shadow DE' = &b[0]
	LD	A,(FE_I)
	LD	L,A
	LD	H,0
	LD	BC,(KM_DST)
	ADD	HL,BC			; Shadow HL' = &dst[i]
	LD	B,16			; Shadow B' = 16
	LD	C,0			; Shadow C' = row carry K (0..255)
	CALL	ROW_MAC_Z80
	LD	(HL),C			; dst[i+16] was 0 before this row
	EXX				; Restore Main
	IFNDEF	CRYPTO_NO_EI
	EI
	ENDIF
M816_IN:
	LD	A,(FE_I)
	INC	A
	LD	(FE_I),A
	CP	16
	JR	C,M816_I
	RET

; ROW_MAC_Z80: Shared Z80 QS row MAC loop (entered & exited in Shadow set)
; Shadow: DE' = &b[j], HL' = &acc[idx], B' = count, C' = carry K (0..255)
; Main:   D = QS_PG, E = multiplier byte
ROW_MAC_Z80:
RM8_J:
	LD	A,(DE)
	INC	DE
	OR	A
	JR	Z,RM8_JZ
	EXX				; Main: D=QS_PG, E=a[i]
	LD	C,A			; C = b[j]
	SUB	E
	JR	NC,RM8_DP
	NEG
RM8_DP:
	LD	L,A
	LD	H,D
	LD	B,(HL)			; B = QS_LO[diff]
	INC	H
	INC	H
	LD	A,(HL)			; A = QS_HI[diff]
	EX	AF,AF'			; A' = QS_HI[diff]
	LD	A,C
	ADD	A,E
	LD	L,A
	LD	H,D
	JR	NC,RM8_NC1
	INC	H
RM8_NC1:
	LD	A,(HL)			; QS_LO[sum]
	SUB	B			; A = prod_lo, CY = borrow
	LD	C,A			; C = prod_lo
	INC	H
	INC	H
	LD	A,(HL)			; QS_HI[sum]
	JR	NC,RM8_NB
	DEC	A
RM8_NB:
	EX	AF,AF'			; A = QS_HI[diff], A' = QS_HI[sum]-bor
	LD	B,A
	EX	AF,AF'			; A = QS_HI[sum]-bor
	SUB	B			; A = prod_hi
	EX	AF,AF'			; A' = prod_hi
	LD	A,C			; A = prod_lo
	EXX				; Shadow: HL=&acc, C=K
	ADD	A,C			; prod_lo + K
	LD	C,0
	JR	NC,RM8_NC2
	INC	C
RM8_NC2:
	ADD	A,(HL)			; + acc[idx]
	LD	(HL),A
	INC	HL
	LD	A,C
	ADC	A,0			; cy1 + cy2 (0..2)
	LD	C,A
	EX	AF,AF'			; A = prod_hi
	ADD	A,C			; next K (0..255)
	LD	C,A
	DJNZ	RM8_J
	RET
RM8_JZ:
	LD	A,C			; b[j]==0: fold K into acc[idx]
	ADD	A,(HL)
	LD	(HL),A
	INC	HL
	LD	A,0
	ADC	A,0
	LD	C,A
	DJNZ	RM8_J
	RET

; FE_FOLD_PROD: Fold FE_PROD[32..63]*38 + FE_PROD[0..31] -> (FE_DST)[0..31]
FE_FOLD_PROD:
	LD	A,(QS_READY)
	BIT	1,A
	JR	Z,FE_FOLD_Z80
	; Z180 fast fold directly into (FE_DST) using MLT BC (* 38)
	LD	HL,(FE_DST)
	LD	E,0			; E = carry (0..39)
	IFNDEF	CRYPTO_NO_EI
	DI
	ENDIF
	EXX
	LD	HL,FE_PROD		; Shadow HL' = &FE_PROD[i]
	LD	DE,FE_PROD + 32		; Shadow DE' = &FE_PROD[i+32]
	LD	B,32			; Shadow B' = 32
FFZ_LP:
	LD	A,(HL)			; lo = FE_PROD[i]
	INC	HL
	EX	AF,AF'			; A' = lo
	LD	A,(DE)			; u = FE_PROD[i+32]
	INC	DE
	EXX				; Main: HL=&dst[i], E=carry
	LD	B,38
	LD	C,A
	DB	0EDH,4CH		; Z180 MLT BC -> 38 * u (0..9690)
	LD	A,C
	ADD	A,E			; prod_lo + carry
	JR	NC,FFZ_NC1
	INC	B			; B <= 38
FFZ_NC1:
	LD	E,A
	EX	AF,AF'			; A = FE_PROD[i]
	ADD	A,E
	LD	(HL),A			; store dst[i]
	INC	HL
	LD	A,B
	ADC	A,0			; next carry (0..39)
	LD	E,A
	EXX				; Shadow
	DJNZ	FFZ_LP
	EXX				; Back to Main: E = final carry (0..39)
	IFNDEF	CRYPTO_NO_EI
	EI
	ENDIF
	LD	A,E
	JR	FE_FOLD_FINAL_C

FE_FOLD_Z80:
	; Stack-free Z80 fold: HL=&FE_PROD[i], DE=&FE_PROD[i+32]
	LD	HL,(FE_DST)
	IFNDEF	CRYPTO_NO_EI
	DI
	ENDIF
	EXX
	LD	HL,FE_PROD
	LD	DE,FE_PROD + 32
	LD	BC,32 * 256 + 0		; B'=32, C'=carry (0..39)
FF8_LP:
	LD	A,(DE)			; u = FE_PROD[i+32]
	INC	DE
	EXX				; Main: HL=&dst[i]
	PUSH	HL
	LD	L,A
	LD	H,0
	ADD	HL,HL			; 2u
	LD	D,H
	LD	E,L			; DE = 2u
	ADD	HL,HL			; 4u
	ADD	HL,DE			; 6u
	EX	DE,HL			; DE = 6u, HL = 2u
	ADD	HL,HL			; 4u
	ADD	HL,HL			; 8u
	ADD	HL,HL			; 16u
	ADD	HL,HL			; 32u
	ADD	HL,DE			; HL = 38u
	EXX				; Shadow: HL=&FE_PROD[i], C=carry
	LD	A,(HL)
	INC	HL
	EX	AF,AF'			; A' = FE_PROD[i]
	LD	A,C			; A = carry
	EXX				; Main: HL = 38u, A = carry
	LD	E,A
	LD	D,0
	ADD	HL,DE			; HL = 38u + carry
	EX	AF,AF'			; A = FE_PROD[i]
	ADD	A,L
	LD	E,A			; E = result byte
	LD	A,H
	ADC	A,0			; A = next carry (0..39)
	POP	HL			; HL = &dst[i]
	LD	(HL),E
	INC	HL
	EXX				; Shadow
	LD	C,A			; C' = next carry
	DJNZ	FF8_LP
	LD	A,C			; A = final carry (0..39)
	EXX				; Restore Main
	IFNDEF	CRYPTO_NO_EI
	EI
	ENDIF
FE_FOLD_FINAL_C:
	; Fold final carry A (0..39) * 38 into (FE_DST)[0..31]
	OR	A
	RET	Z
	LD	L,A
	LD	H,0
	ADD	HL,HL			; 2c
	LD	D,H
	LD	E,L			; DE = 2c
	ADD	HL,HL			; 4c
	ADD	HL,DE			; 6c
	EX	DE,HL			; DE = 6c, HL = 2c
	ADD	HL,HL			; 4c
	ADD	HL,HL			; 8c
	ADD	HL,HL			; 16c
	ADD	HL,HL			; 32c
	ADD	HL,DE			; HL = 38*c (0..1482)
	EX	DE,HL
	LD	HL,(FE_DST)
	LD	A,(HL)
	ADD	A,E
	LD	(HL),A
	INC	HL
	LD	A,(HL)
	ADC	A,D
	LD	(HL),A
	RET	NC
	LD	B,30
FM_FC2:
	INC	HL
	INC	(HL)
	RET	NZ
	DJNZ	FM_FC2
	LD	HL,(FE_DST)
	LD	A,38
	JP	FE_ADD_U8

; FE_MUL_A24: (DE) = (HL) * 121665 (0x01DB41) mod p
; Row 0: * 0x41, Row 1: * 0xDB, Row 2: * 0x01 (direct 32B add, zero muls!)
FE_MUL_A24:
	LD	(FE_DST),DE
	LD	(FE_SRC1),HL
	; Zero 36-byte accumulator FE_PROD[0..35]
	LD	HL,FE_PROD
	LD	DE,FE_PROD + 1
	LD	(HL),0
	LD	BC,35
	LDIR
	LD	A,(QS_READY)
	BIT	1,A
	JR	Z,FA24_Z80
	; Z180 fast A24: 2 hardware MLT rows (4x-unrolled) + 1 direct add
	IFNDEF	CRYPTO_NO_EI
	DI
	ENDIF
	LD	A,41H
	LD	HL,FE_PROD
	LD	DE,(FE_SRC1)
	LD	C,32
	CALL	ROW_MAC_Z180
	LD	A,0DBH
	LD	HL,FE_PROD + 1
	LD	DE,(FE_SRC1)
	LD	C,32
	CALL	ROW_MAC_Z180
	IFNDEF	CRYPTO_NO_EI
	EI
	ENDIF
	JR	FA24_ADD_HI
FA24_Z80:
	; Z80 fast A24: 2 QS row-carry rows + 1 direct add
	LD	A,(QS_PG)
	LD	D,A
	LD	E,41H
	IFNDEF	CRYPTO_NO_EI
	DI
	ENDIF
	EXX
	LD	DE,(FE_SRC1)
	LD	HL,FE_PROD
	LD	B,32
	LD	C,0
	CALL	ROW_MAC_Z80
	LD	(HL),C
	EXX
	LD	E,0DBH
	EXX
	LD	DE,(FE_SRC1)
	LD	HL,FE_PROD + 1
	LD	B,32
	LD	C,0
	CALL	ROW_MAC_Z80
	LD	(HL),C
	EXX
	IFNDEF	CRYPTO_NO_EI
	EI
	ENDIF
FA24_ADD_HI:
	; Row 2 (* 0x01): FE_PROD[2..33] += src[0..31], carry into FE_PROD[34]
	LD	HL,(FE_SRC1)
	LD	DE,FE_PROD + 2
	LD	B,32
	OR	A
FA24_A1:
	LD	A,(DE)
	ADC	A,(HL)
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	FA24_A1
	JR	NC,FA24_FOLD
	LD	A,(DE)
	INC	A
	LD	(DE),A
FA24_FOLD:
	; Copy FE_PROD[0..31] -> (FE_DST), fold FE_PROD[32..34] * 38
	LD	HL,FE_PROD
	LD	DE,(FE_DST)
	LD	BC,32
	LDIR
	LD	B,3
	LD	HL,FE_PROD + 32
	LD	DE,(FE_DST)
FA24_FL:
	PUSH	BC
	PUSH	HL
	PUSH	DE
	LD	A,(HL)
	LD	L,A
	LD	H,0
	ADD	HL,HL			; 2u
	LD	D,H
	LD	E,L
	ADD	HL,HL			; 4u
	ADD	HL,DE			; 6u
	EX	DE,HL
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL			; 32u
	ADD	HL,DE			; HL = 38*u
	POP	DE
	PUSH	DE
	EX	DE,HL
	LD	A,(HL)
	ADD	A,E
	LD	(HL),A
	INC	HL
	LD	A,(HL)
	ADC	A,D
	LD	(HL),A
	JR	NC,FA24_FN
FA24_FC:
	INC	HL
	PUSH	HL
	LD	DE,(FE_DST)
	OR	A
	SBC	HL,DE
	LD	A,L
	CP	32
	POP	HL
	JR	NC,FA24_WRAP
	INC	(HL)
	JR	Z,FA24_FC
	JR	FA24_FN
FA24_WRAP:
	LD	HL,(FE_DST)
	LD	A,38
	CALL	FE_ADD_U8
FA24_FN:
	POP	DE
	INC	DE
	POP	HL
	INC	HL
	POP	BC
	DJNZ	FA24_FL
	RET

; FE_SQ: (BC) = (HL)^2 mod p
; Z180: Direct 32x32 symmetric MLT square (beats Karatsuba by ~20K T-states!)
; Z80:  1-level Karatsuba (three 16x16 QS squares)
FE_SQ:
	LD	(FE_DST),BC
	LD	(FE_SRC1),HL
	LD	A,(QS_READY)
	BIT	1,A
	JP	NZ,FE_SQ_Z180

	; Z80 Karatsuba: P0 = A0^2 -> FE_PROD[0..31]
	LD	BC,FE_PROD
	CALL	SQ16_Z80_ENTRY

	; P1 = A1^2 -> FE_PROD[32..63]
	LD	HL,(FE_SRC1)
	LD	DE,16
	ADD	HL,DE
	LD	BC,FE_PROD + 32
	CALL	SQ16_Z80_ENTRY

	; S1 = A0 + A1 (16B) + carry KM_CA
	LD	HL,(FE_SRC1)
	LD	DE,KM_S1
	CALL	KM_ADD16_HALVES
	LD	(KM_CA),A

	; KM_P2[0..31] = S1^2, KM_P2[32] = 0
	LD	HL,KM_S1
	LD	BC,KM_P2
	CALL	SQ16_Z80_ENTRY
	XOR	A
	LD	(KM_P2 + 32),A

	; If KM_CA == 1: KM_P2[16..32] += 2 * S1 + 2^128
	LD	A,(KM_CA)
	OR	A
	JR	Z,FSQ_DONE_CA
	LD	HL,KM_S1
	CALL	KM_ADD16_P2HI
	LD	HL,KM_S1
	CALL	KM_ADD16_P2HI
	LD	HL,KM_P2 + 32
	INC	(HL)
FSQ_DONE_CA:
	JP	KM_COMBINE_FOLD

; FE_SQ_Z180: Direct 32x32 symmetric square with 4x-unrolled Z180 MLT BC
FE_SQ_Z180:
	; Zero 64-byte FE_PROD
	LD	HL,FE_PROD
	LD	DE,FE_PROD + 1
	LD	(HL),0
	LD	BC,63
	LDIR
	; 1. Off-diagonal rows: i = 0..30, j = i+1..31
	XOR	A
	LD	(FE_I),A
SQ32Z_I:
	LD	A,(FE_I)
	LD	E,A
	LD	D,0
	LD	HL,(FE_SRC1)
	ADD	HL,DE
	LD	A,(HL)
	OR	A
	JR	Z,SQ32Z_IN
	INC	HL			; HL = &src[i+1]
	EX	DE,HL			; DE = &src[i+1]
	LD	C,L			; C = i
	LD	L,C
	ADD	A,0			; A = a[i] (save in B temporarily)
	LD	B,A
	LD	A,C
	ADD	A,A
	INC	A			; 2*i + 1
	LD	L,A
	LD	H,0
	PUSH	DE
	LD	DE,FE_PROD
	ADD	HL,DE			; HL = &FE_PROD[2*i+1]
	POP	DE
	LD	A,31
	SUB	C
	LD	C,A			; C = 31 - i (1..31)
	LD	A,B			; A = a[i]
	IFNDEF	CRYPTO_NO_EI
	DI
	ENDIF
	CALL	ROW_MAC_Z180
	IFNDEF	CRYPTO_NO_EI
	EI
	ENDIF
SQ32Z_IN:
	LD	A,(FE_I)
	INC	A
	LD	(FE_I),A
	CP	31
	JR	C,SQ32Z_I
	; 2. Double 64-byte off-diagonal sum
	LD	HL,FE_PROD
	LD	B,64
	OR	A
SQ32Z_DBL:
	RL	(HL)
	INC	HL
	DJNZ	SQ32Z_DBL
	; 3. Add 32 diagonal squares using MLT BC
	LD	DE,(FE_SRC1)
	LD	HL,FE_PROD
	LD	A,32
	LD	(FE_I),A
SQ32Z_DIAG:
	LD	A,(DE)
	INC	DE
	OR	A
	JR	Z,SQ32Z_D0
	LD	B,A
	LD	C,A
	DB	0EDH,4CH		; Z180 MLT BC -> a[i]^2 (17T)
	LD	A,(HL)
	ADD	A,C
	LD	(HL),A
	INC	HL
	LD	A,(HL)
	ADC	A,B
	LD	(HL),A
	JR	NC,SQ32Z_D1
	PUSH	HL
SQ32Z_DC:
	INC	HL
	INC	(HL)
	JR	Z,SQ32Z_DC
	POP	HL
	JR	SQ32Z_D1
SQ32Z_D0:
	INC	HL
SQ32Z_D1:
	INC	HL
	LD	A,(FE_I)
	DEC	A
	LD	(FE_I),A
	JR	NZ,SQ32Z_DIAG
	JP	FE_FOLD_PROD

; SQ16_Z80_ENTRY: (BC)[0..31] = (HL)[0..15]^2 (Z80 QS)
SQ16_Z80_ENTRY:
	LD	(KM_DST),BC
	LD	(KM_A),HL
	LD	H,B
	LD	L,C
	LD	D,B
	LD	E,C
	INC	DE
	LD	(HL),0
	LD	BC,31
	LDIR

; SQ16_Z80: Z80 QS off-diagonal row-carry + double + QS diagonal
SQ16_Z80:
	XOR	A
	LD	(FE_I),A
SQ8_I:
	LD	A,(FE_I)
	LD	E,A
	LD	D,0
	LD	HL,(KM_A)
	ADD	HL,DE
	LD	A,(HL)
	OR	A
	JR	Z,SQ8_IN
	LD	E,A			; Main E = a[i]
	LD	A,(QS_PG)
	LD	D,A			; Main D = QS_PG
	IFNDEF	CRYPTO_NO_EI
	DI
	ENDIF
	EXX
	LD	A,(FE_I)
	INC	A
	LD	C,A			; i + 1
	LD	B,0
	LD	HL,(KM_A)
	ADD	HL,BC
	EX	DE,HL			; Shadow DE' = &a[i+1]
	LD	A,(FE_I)
	ADD	A,A
	INC	A			; 2*i + 1
	LD	L,A
	LD	H,0
	LD	BC,(KM_DST)
	ADD	HL,BC			; Shadow HL' = &dst[2*i+1]
	LD	A,(FE_I)
	LD	C,A
	LD	A,15
	SUB	C
	LD	B,A			; Shadow B' = 15 - i
	LD	C,0			; Shadow C' = carry K (0..255)
	CALL	ROW_MAC_Z80
	LD	(HL),C			; dst[i+16] was 0 before this row
	EXX
	IFNDEF	CRYPTO_NO_EI
	EI
	ENDIF
SQ8_IN:
	LD	A,(FE_I)
	INC	A
	LD	(FE_I),A
	CP	15
	JR	C,SQ8_I
	; Double 32-byte off-diagonal sum
	LD	HL,(KM_DST)
	LD	B,32
	OR	A
SQ8_DBL:
	RL	(HL)
	INC	HL
	DJNZ	SQ8_DBL
	; Add 16 diagonal squares a[i]^2 = QS[2*a[i]]
	LD	DE,(KM_A)
	LD	HL,(KM_DST)
	LD	B,16
SQ8_DIAG:
	PUSH	BC
	PUSH	HL
	LD	A,(DE)
	INC	DE
	OR	A
	JR	Z,SQ8_D0
	ADD	A,A
	LD	L,A
	LD	A,(QS_PG)
	ADC	A,0
	LD	H,A
	LD	C,(HL)
	INC	H
	INC	H
	LD	B,(HL)
	POP	HL
	PUSH	HL
	LD	A,(HL)
	ADD	A,C
	LD	(HL),A
	INC	HL
	LD	A,(HL)
	ADC	A,B
	LD	(HL),A
	JR	NC,SQ8_D0
SQ8_DC:
	INC	HL
	INC	(HL)
	JR	Z,SQ8_DC
SQ8_D0:
	POP	HL
	INC	HL
	INC	HL
	POP	BC
	DJNZ	SQ8_DIAG
	RET

; FE_SQ_N: Square FE_A in-place B times (using FE_B as temp)
FE_SQ_N:
	IFDEF	GIT_ABORT_HOOK
	LD	A,(USER_ABORT)
	OR	A
	RET	NZ
	ENDIF
	PUSH	BC
	IFDEF	GIT_ABORT_HOOK
	CALL	CHECK_USER_ABORT
	JR	C,FSN_ABORT
	ENDIF
	IFDEF	KEX_PROG_HOOK
	LD	A,5			; ~4-5% across 250 squarings in FE_INV
	CALL	KEX_PROG_STEP
	ENDIF
	LD	HL,FE_A
	LD	BC,FE_B
	CALL	FE_SQ
	LD	HL,FE_B
	LD	DE,FE_A
	LD	BC,32
	LDIR
	POP	BC
	DJNZ	FE_SQ_N
	RET
	IFDEF	GIT_ABORT_HOOK
FSN_ABORT:
	POP	BC
	RET
	ENDIF

; FE_INV_Z2: Compute FE_A = FE_Z2^(2^255 - 21) mod p (255 sq + 11 muls)
FE_INV_Z2:
	; z2 -> FE_X1 (free after ladder); compute standard Curve25519 chain
	; t0 = z^2 (FE_DA), t1 = t0^4 * z = z^9 (FE_CB), t2 = z^11 (FE_E)
	LD	HL,FE_Z2
	LD	BC,FE_DA		; z^2
	CALL	FE_SQ
	LD	HL,FE_DA
	LD	BC,FE_B			; z^4
	CALL	FE_SQ
	LD	HL,FE_B
	LD	BC,FE_A			; z^8
	CALL	FE_SQ
	LD	HL,FE_A
	LD	DE,FE_Z2
	LD	BC,FE_CB		; t1 = z^9
	CALL	FE_MUL
	LD	HL,FE_CB
	LD	DE,FE_DA
	LD	BC,FE_E			; t2 = z^11
	CALL	FE_MUL
	; z_2_5_0 = t2^2 * t1 = z^(2^5 - 1) -> FE_C
	LD	HL,FE_E
	LD	BC,FE_A
	CALL	FE_SQ
	LD	HL,FE_A
	LD	DE,FE_CB
	LD	BC,FE_C			; 2^5 - 1
	CALL	FE_MUL
	; z_2_10_0 = (2^5-1)^(2^5) * (2^5-1) -> FE_D
	LD	HL,FE_C
	LD	DE,FE_A
	LD	BC,32
	LDIR
	LD	B,5
	CALL	FE_SQ_N
	LD	HL,FE_A
	LD	DE,FE_C
	LD	BC,FE_D			; 2^10 - 1
	CALL	FE_MUL
	; z_2_20_0 = (2^10-1)^(2^10) * (2^10-1) -> FE_AA
	LD	HL,FE_D
	LD	DE,FE_A
	LD	BC,32
	LDIR
	LD	B,10
	CALL	FE_SQ_N
	LD	HL,FE_A
	LD	DE,FE_D
	LD	BC,FE_AA		; 2^20 - 1
	CALL	FE_MUL
	; z_2_40_0 = (2^20-1)^(2^20) * (2^20-1) -> FE_BB
	LD	HL,FE_AA
	LD	DE,FE_A
	LD	BC,32
	LDIR
	LD	B,20
	CALL	FE_SQ_N
	LD	HL,FE_A
	LD	DE,FE_AA
	LD	BC,FE_BB		; 2^40 - 1
	CALL	FE_MUL
	; z_2_50_0 = (2^40-1)^(2^10) * (2^10-1) -> FE_D
	LD	HL,FE_BB
	LD	DE,FE_A
	LD	BC,32
	LDIR
	LD	B,10
	CALL	FE_SQ_N
	LD	HL,FE_A
	LD	DE,FE_D
	LD	BC,FE_D			; 2^50 - 1
	CALL	FE_MUL
	; z_2_100_0 = (2^50-1)^(2^50) * (2^50-1) -> FE_AA
	LD	HL,FE_D
	LD	DE,FE_A
	LD	BC,32
	LDIR
	LD	B,50
	CALL	FE_SQ_N
	LD	HL,FE_A
	LD	DE,FE_D
	LD	BC,FE_AA		; 2^100 - 1
	CALL	FE_MUL
	; z_2_200_0 = (2^100-1)^(2^100) * (2^100-1) -> FE_BB
	LD	HL,FE_AA
	LD	DE,FE_A
	LD	BC,32
	LDIR
	LD	B,100
	CALL	FE_SQ_N
	LD	HL,FE_A
	LD	DE,FE_AA
	LD	BC,FE_BB		; 2^200 - 1
	CALL	FE_MUL
	; z_2_250_0 = (2^200-1)^(2^50) * (2^50-1) -> FE_A
	LD	HL,FE_BB
	LD	DE,FE_A
	LD	BC,32
	LDIR
	LD	B,50
	CALL	FE_SQ_N
	LD	HL,FE_A
	LD	DE,FE_D
	LD	BC,FE_B			; 2^250 - 1
	CALL	FE_MUL
	; Final: (2^250-1)^(2^5) * z^11 = z^(2^255 - 21) -> FE_A
	LD	HL,FE_B
	LD	DE,FE_A
	LD	BC,32
	LDIR
	LD	B,5
	CALL	FE_SQ_N
	LD	HL,FE_A
	LD	DE,FE_E
	LD	BC,FE_A
	JP	FE_MUL

; FE_CANON: Reduce 32B LE field element at HL strictly into [0, 2^255 - 19)
FE_CANON:
	LD	(FE_DST),HL
	; Fold bit 255 -> +19 (twice handles carry back into bit 255)
	LD	B,2
FCN_F2:
	PUSH	BC
	LD	HL,(FE_DST)
	LD	DE,31
	ADD	HL,DE
	BIT	7,(HL)
	JR	Z,FCN_NF
	RES	7,(HL)
	LD	HL,(FE_DST)
	LD	A,19
	CALL	FE_ADD_U8
FCN_NF:
	POP	BC
	DJNZ	FCN_F2
	; Check if >= 2^255 - 19 (byte 31 == 7FH, bytes 1..30 == FFH, b0 >= EDH)
	LD	HL,(FE_DST)
	LD	DE,31
	ADD	HL,DE
	LD	A,(HL)
	CP	7FH
	RET	NZ
	LD	B,30
FCN_CHK:
	DEC	HL
	LD	A,(HL)
	CP	0FFH
	RET	NZ
	DJNZ	FCN_CHK
	DEC	HL
	LD	A,(HL)
	CP	0EDH
	RET	C
	; Subtract p: add 19 then clear bit 7 of byte 31
	LD	HL,(FE_DST)
	LD	A,19
	CALL	FE_ADD_U8
	LD	HL,(FE_DST)
	LD	DE,31
	ADD	HL,DE
	RES	7,(HL)
	RET
	ENDIF				; !CRYPTO_NO_X25519

;==============================================================================
; Section 5: CP/NET-SEC v2.0 Key Schedule & FMT=0x82/0x83 AEAD Helpers
;==============================================================================

; HMAC_INIT_MID: Initialize SHA-256 from precomputed 32B ipad/opad midstate HL
HMAC_INIT_MID:
	LD	DE,SHA_H
	LD	BC,32
	LDIR
	XOR	A
	LD	(SHA_BLEN),A
	LD	HL,64
	LD	(SHA_LEN_LO),HL
	LD	HL,0
	LD	(SHA_LEN_HI),HL
	RET

; HMAC_FINAL_MID: Finish HMAC using precomputed 32B opad midstate HL -> DE
HMAC_FINAL_MID:
	PUSH	DE
	PUSH	HL
	LD	DE,HMAC_INNER
	CALL	SHA256_FINAL
	POP	HL
	CALL	HMAC_INIT_MID
	LD	HL,HMAC_INNER
	LD	BC,32
	CALL	SHA256_UPDATE
	POP	DE
	JP	SHA256_FINAL

; SEC_PRECOMP_ONE: Precompute SHA256(key32 ^ pad_byte) -> 32B midstate at DE
; Input: HL = 32B key, A = pad byte (36H=ipad, 5CH=opad), DE = 32B dst
SEC_PRECOMP_ONE:
	PUSH	DE
	PUSH	AF
	PUSH	HL
	CALL	SHA256_INIT
	POP	HL
	POP	AF
	LD	C,A
	LD	DE,SHA_BLK
	LD	B,32
SPO_KLP:
	LD	A,(HL)
	XOR	C
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	SPO_KLP
	LD	B,32
	LD	A,C
SPO_PLP:
	LD	(DE),A
	INC	DE
	DJNZ	SPO_PLP
	CALL	SHA256_COMPRESS
	POP	DE
	LD	HL,SHA_H
	LD	BC,32
	LDIR
	RET

; SEC_DERIVE_SUBKEYS: Derive 4 directional 32B subkeys + HMAC midstate cache
SEC_DERIVE_SUBKEYS:
	LD	HL,LBL_C2S_ENC
	LD	DE,SEC_K_ENC_C2S
	CALL	SEC_DER_ONE
	LD	HL,LBL_S2C_ENC
	LD	DE,SEC_K_ENC_S2C
	CALL	SEC_DER_ONE
	LD	HL,LBL_C2S_MAC
	LD	DE,SEC_K_MAC_C2S
	CALL	SEC_DER_ONE
	LD	HL,SEC_K_MAC_C2S
	LD	A,36H
	LD	DE,SEC_C2S_IPAD
	CALL	SEC_PRECOMP_ONE
	LD	HL,SEC_K_MAC_C2S
	LD	A,5CH
	LD	DE,SEC_C2S_OPAD
	CALL	SEC_PRECOMP_ONE
	LD	HL,LBL_S2C_MAC
	LD	DE,SEC_K_MAC_S2C
	CALL	SEC_DER_ONE
	LD	HL,SEC_K_MAC_S2C
	LD	A,36H
	LD	DE,SEC_S2C_IPAD
	CALL	SEC_PRECOMP_ONE
	LD	HL,SEC_K_MAC_S2C
	LD	A,5CH
	LD	DE,SEC_S2C_OPAD
	JP	SEC_PRECOMP_ONE
SEC_DER_ONE:
	PUSH	DE
	PUSH	HL
	LD	HL,SEC_K_SESS
	LD	BC,32
	CALL	HMAC_INIT
	POP	HL
	LD	BC,8
	CALL	HMAC_UPDATE
	POP	DE
	JP	HMAC_FINAL

; SEC_BUILD_NONCE: A=1 (C2S) or 0 (S2C), HL=ptr to 4B seq, C=sess_id
; Writes 12B nonce into SEC_NONCE12
SEC_BUILD_NONCE:
	PUSH	BC
	PUSH	HL
	OR	A
	LD	HL,LBL_DIR_C2S
	JR	NZ,SBN_C
	LD	HL,LBL_DIR_S2C
SBN_C:
	LD	DE,SEC_NONCE12
	LD	BC,4
	LDIR
	POP	HL
	LD	BC,4
	LDIR
	POP	BC
	LD	A,C
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A
	INC	DE
	LD	(DE),A
	INC	DE
	LD	(DE),A
	RET

; SEC_INC_SEQ: Increment 32-bit LE sequence counter at HL
SEC_INC_SEQ:
	INC	(HL)
	RET	NZ
	INC	HL
	INC	(HL)
	RET	NZ
	INC	HL
	INC	(HL)
	RET	NZ
	INC	HL
	INC	(HL)
	RET

; SEC_SEAL_C2S: Encrypt & MAC client->host request into SEC_WIRE_BUF.
; Input:  A = inner_fnc, HL = inner_payload, B = inner_len (<=112)
;         SEC_SESS_ID, SEC_DID, SEC_SID set.
; Output: A = wire_len (inner_len + 14) at SEC_WIRE_BUF.
SEC_SEAL_C2S:
	LD	(SEC_TMP_FNC),A
	LD	A,B
	LD	(SEC_TMP_LEN),A
	PUSH	HL
	; Increment TX seq
	LD	HL,SEC_TX_SEQ
	CALL	SEC_INC_SEQ
	; Header: [sess_id, tx_seq(4)] at SEC_WIRE_BUF
	LD	HL,SEC_WIRE_BUF
	LD	A,(SEC_SESS_ID)
	LD	(HL),A
	INC	HL
	EX	DE,HL
	LD	HL,SEC_TX_SEQ
	LD	BC,4
	LDIR
	; Plaintext: [inner_fnc || inner_payload] at SEC_WIRE_BUF+5
	LD	A,(SEC_TMP_FNC)
	LD	(DE),A
	INC	DE
	POP	HL
	LD	A,(SEC_TMP_LEN)
	OR	A
	JR	Z,SSC_NOPY
	LD	C,A
	LD	B,0
	LDIR
SSC_NOPY:
	; Encrypt (1 + inner_len) bytes at SEC_WIRE_BUF+5 with ChaCha20 ctr=1
	LD	A,(SEC_SESS_ID)
	LD	C,A
	LD	A,1			; C2S
	LD	HL,SEC_TX_SEQ
	CALL	SEC_BUILD_NONCE
	LD	HL,SEC_K_ENC_C2S
	LD	(CC_KEY_PTR),HL
	LD	HL,SEC_NONCE12
	LD	(CC_NONCE_PTR),HL
	LD	HL,1
	LD	(CC_CTR),HL
	LD	HL,0
	LD	(CC_CTR+2),HL
	LD	HL,SEC_WIRE_BUF + 5
	LD	A,(SEC_TMP_LEN)
	INC	A
	LD	C,A
	LD	B,0
	CALL	CHACHA20_XOR
	; Compute 8B HMAC-SHA256(K_mac_c2s, AAD || ciphertext)
	LD	A,FMT_SEC_REQ
	LD	(SEC_AAD),A
	LD	A,(SEC_DID)
	LD	(SEC_AAD+1),A
	LD	A,(SEC_SID)
	LD	(SEC_AAD+2),A
	LD	A,(SEC_SESS_ID)
	LD	(SEC_AAD+3),A
	LD	HL,SEC_TX_SEQ
	LD	DE,SEC_AAD+4
	LD	BC,4
	LDIR
	LD	HL,SEC_C2S_IPAD
	CALL	HMAC_INIT_MID
	LD	HL,SEC_AAD
	LD	BC,8
	CALL	HMAC_UPDATE
	LD	HL,SEC_WIRE_BUF + 5
	LD	A,(SEC_TMP_LEN)
	INC	A
	LD	C,A
	LD	B,0
	CALL	HMAC_UPDATE
	LD	HL,SEC_C2S_OPAD
	LD	DE,SEC_MAC_TMP
	CALL	HMAC_FINAL_MID
	; Append 8-byte tag at SEC_WIRE_BUF + 6 + inner_len
	LD	A,(SEC_TMP_LEN)
	ADD	A,6
	LD	E,A
	LD	D,0
	LD	HL,SEC_WIRE_BUF
	ADD	HL,DE
	EX	DE,HL
	LD	HL,SEC_MAC_TMP
	LD	BC,8
	LDIR
	LD	A,(SEC_TMP_LEN)
	ADD	A,14
	RET

; SEC_OPEN_S2C: Verify MAC, replay-check, and decrypt host->client response.
; Input:  HL = wire_buf, B = wire_len (from FMT_SEC_RESP).
;         SEC_SESS_ID, SEC_DID (server_id), SEC_SID (client_id) set.
; Output: CY=0 OK: A = inner_fnc, B = inner_len, decrypted payload at HL+6.
;         CY=1 FAIL (invalid MAC, session, or replayed seq).
SEC_OPEN_S2C:
	LD	A,B
	CP	14
	JP	C,SOS_FAIL
	LD	(SEC_W_PTR),HL
	SUB	14
	LD	(SEC_TMP_LEN),A		; inner_len
	; Verify sess_id
	LD	A,(SEC_SESS_ID)
	CP	(HL)
	JP	NZ,SOS_FAIL
	; Verify seq > SEC_RX_SEQ (unsigned 32-bit LE comparison)
	INC	HL			; HL = &pkt_seq
	CALL	SEC_CMP_SEQ_GT
	JP	NC,SOS_FAIL		; CY=1 iff pkt_seq > SEC_RX_SEQ
	; Build AAD: [FMT_SEC_RESP, did=SEC_SID, sid=SEC_DID, sess_id, seq]
	LD	A,FMT_SEC_RESP
	LD	(SEC_AAD),A
	LD	A,(SEC_SID)
	LD	(SEC_AAD+1),A
	LD	A,(SEC_DID)
	LD	(SEC_AAD+2),A
	LD	A,(SEC_SESS_ID)
	LD	(SEC_AAD+3),A
	LD	HL,(SEC_W_PTR)
	INC	HL
	LD	DE,SEC_AAD+4
	LD	BC,4
	LDIR
	; Compute expected HMAC-SHA256(K_mac_s2c, AAD || ciphertext)
	LD	HL,SEC_S2C_IPAD
	CALL	HMAC_INIT_MID
	LD	HL,SEC_AAD
	LD	BC,8
	CALL	HMAC_UPDATE
	LD	HL,(SEC_W_PTR)
	LD	DE,5
	ADD	HL,DE
	LD	A,(SEC_TMP_LEN)
	INC	A
	LD	C,A
	LD	B,0
	CALL	HMAC_UPDATE
	LD	HL,SEC_S2C_OPAD
	LD	DE,SEC_MAC_TMP
	CALL	HMAC_FINAL_MID
	; Constant-time compare 8-byte tag
	LD	HL,(SEC_W_PTR)
	LD	A,(SEC_TMP_LEN)
	ADD	A,6
	LD	E,A
	LD	D,0
	ADD	HL,DE
	LD	DE,SEC_MAC_TMP
	LD	B,8
	CALL	CRYPTO_CT_EQ
	JR	NZ,SOS_FAIL
	; Update SEC_RX_SEQ = pkt_seq
	LD	HL,(SEC_W_PTR)
	INC	HL
	LD	DE,SEC_RX_SEQ
	LD	BC,4
	LDIR
	; Decrypt (1 + inner_len) bytes in-place at wire_buf+5
	LD	A,(SEC_SESS_ID)
	LD	C,A
	XOR	A			; S2C
	LD	HL,SEC_RX_SEQ
	CALL	SEC_BUILD_NONCE
	LD	HL,SEC_K_ENC_S2C
	LD	(CC_KEY_PTR),HL
	LD	HL,SEC_NONCE12
	LD	(CC_NONCE_PTR),HL
	LD	HL,1
	LD	(CC_CTR),HL
	LD	HL,0
	LD	(CC_CTR+2),HL
	LD	HL,(SEC_W_PTR)
	LD	DE,5
	ADD	HL,DE
	LD	A,(SEC_TMP_LEN)
	INC	A
	LD	C,A
	LD	B,0
	CALL	CHACHA20_XOR
	; Return A = inner_fnc, B = inner_len, CY=0
	LD	A,(SEC_TMP_LEN)
	LD	B,A
	LD	HL,(SEC_W_PTR)
	LD	DE,5
	ADD	HL,DE
	LD	A,(HL)
	OR	A
	RET
SOS_FAIL:
	SCF
	RET

; SEC_CMP_SEQ_GT: HL = &pkt_seq(4B LE) -> CY=1 iff pkt_seq > SEC_RX_SEQ
SEC_CMP_SEQ_GT:
	; Compare from MSB (byte +3) down to LSB (byte +0)
	LD	DE,SEC_RX_SEQ + 3
	INC	HL
	INC	HL
	INC	HL
	LD	B,4
SCSG_LP:
	LD	A,(DE)
	CP	(HL)
	RET	C			; rx < pkt -> CY=1 (strictly greater!)
	JR	NZ,SCSG_NO		; rx > pkt -> CY=0
	DEC	HL
	DEC	DE
	DJNZ	SCSG_LP
SCSG_NO:
	OR	A			; equal or less -> CY=0
	RET

; SEC_WIPE_TEMP: Scrub ephemeral crypto scratch buffers (never leaves keys)
	IFNDEF	CRYPTO_NO_X25519
SEC_WIPE_TEMP:
	LD	HL,SHA_H
	LD	BC,SEC_SCRATCH_END - SHA_H
	JP	CRYPTO_WIPE
	ENDIF

; SEC_CLEAR_KEYS: Wipe active session key material (preserves entropy pool)
SEC_CLEAR_KEYS:
	LD	HL,SEC_ACTIVE
	LD	BC,SEC_KEYS_END - SEC_ACTIVE
	JP	CRYPTO_WIPE

	IFNDEF	CRYPTO_NO_X25519
; SEC_COMPUTE_TRANSCRIPT:
;   SEC_TRANS = SHA256("CPNET-SEC-v2" || cli_pub(32) || srv_pub(32)
;                      || cli_nonce(16) || srv_nonce(16) || host_fp(8)
;                      || sid(1) || sess_id(1))
; Requires SEC_CLI_PUB..SEC_HS_SESS (106 contiguous bytes) populated.
SEC_COMPUTE_TRANSCRIPT:
	CALL	SHA256_INIT
	LD	HL,LBL_TRANS_PFX
	LD	BC,12
	CALL	SHA256_UPDATE
	LD	HL,SEC_CLI_PUB
	LD	BC,106
	CALL	SHA256_UPDATE
	LD	DE,SEC_TRANS
	JP	SHA256_FINAL

; SEC_DERIVE_MASTER:
;   Input: FE_OUT = 32B X25519 shared secret, SEC_TRANS = 32B transcript,
;          SEC_HAS_PSK (0/1), SEC_PSK (32B if SEC_HAS_PSK != 0).
;   Output: CY=1 if FE_OUT is all-zero (low-order point rejected).
;           CY=0: SEC_K_SESS = HMAC(key=SEC_TRANS, msg=SS||[PSK]) + subkeys.
SEC_DERIVE_MASTER:
	; Reject all-zero shared secret (RFC 7748 Section 6.1)
	LD	HL,FE_OUT
	LD	B,32
	XOR	A
SDM_ZCHK:
	OR	(HL)
	INC	HL
	DJNZ	SDM_ZCHK
	OR	A
	JR	NZ,SDM_OK
	SCF
	RET
SDM_OK:
	LD	HL,SEC_TRANS
	LD	BC,32
	CALL	HMAC_INIT
	LD	HL,FE_OUT
	LD	BC,32
	CALL	HMAC_UPDATE
	LD	A,(SEC_HAS_PSK)
	OR	A
	JR	Z,SDM_NOPSK
	LD	HL,SEC_PSK
	LD	BC,32
	CALL	HMAC_UPDATE
SDM_NOPSK:
	LD	DE,SEC_K_SESS
	CALL	HMAC_FINAL
	CALL	SEC_DERIVE_SUBKEYS
	OR	A
	RET

; SEC_VERIFY_SRV_PROOF: HL = ptr to 8B srv_proof from host KEYEX response.
;   Computes HMAC(K_mac_s2c, "srv-confirm" || SEC_TRANS)[:8] vs (HL).
;   Output: Z=1 valid, Z=0 invalid.
SEC_VERIFY_SRV_PROOF:
	PUSH	HL
	LD	HL,SEC_S2C_IPAD
	CALL	HMAC_INIT_MID
	LD	HL,LBL_SRV_CFM
	LD	BC,11
	CALL	HMAC_UPDATE
	LD	HL,SEC_TRANS
	LD	BC,32
	CALL	HMAC_UPDATE
	LD	HL,SEC_S2C_OPAD
	LD	DE,SEC_MAC_TMP
	CALL	HMAC_FINAL_MID
	POP	HL
	LD	DE,SEC_MAC_TMP
	LD	B,8
	JP	CRYPTO_CT_EQ

; SEC_COMPUTE_CHAL_MAC:
;   Input: SEC_USER_SALT(16B), DE=pass_ptr, C=pass_len,
;          SEC_SRV_NONCE(16B), SEC_HS_SID(1B), SEC_HS_SESS(1B).
;   Output: SEC_CHAL_RESP(32B) =
;           HMAC(SHA256(salt16||pass), srv_nonce16||sid||sess_id).
SEC_COMPUTE_CHAL_MAC:
	PUSH	DE
	PUSH	BC
	CALL	SHA256_INIT
	LD	HL,SEC_USER_SALT
	LD	BC,16
	CALL	SHA256_UPDATE
	POP	BC
	POP	HL
	LD	B,0
	CALL	SHA256_UPDATE
	LD	DE,SEC_MAC_TMP
	CALL	SHA256_FINAL
	LD	HL,SEC_MAC_TMP
	LD	BC,32
	CALL	HMAC_INIT
	LD	HL,SEC_SRV_NONCE
	LD	BC,16
	CALL	HMAC_UPDATE
	LD	HL,SEC_HS_SID
	LD	BC,2
	CALL	HMAC_UPDATE
	LD	DE,SEC_CHAL_RESP
	CALL	HMAC_FINAL
	LD	HL,SEC_MAC_TMP
	LD	BC,32
	JP	CRYPTO_WIPE
	ENDIF				; !CRYPTO_NO_X25519

; SEC_FMT_HOST_FP: Format 8B SEC_HOST_FP -> "XXXX-XXXX-XXXX-XXXX\0" at DE
SEC_FMT_HOST_FP:
	LD	HL,SEC_HOST_FP
	LD	B,4
SFH_GRP:
	PUSH	BC
	LD	A,(HL)
	INC	HL
	CALL	SFH_BYTE
	LD	A,(HL)
	INC	HL
	CALL	SFH_BYTE
	POP	BC
	LD	A,B
	CP	1
	JR	Z,SFH_END
	LD	A,'-'
	LD	(DE),A
	INC	DE
	DJNZ	SFH_GRP
SFH_END:
	XOR	A
	LD	(DE),A
	RET
SFH_BYTE:
	PUSH	AF
	RRCA
	RRCA
	RRCA
	RRCA
	CALL	SFH_NIB
	POP	AF
SFH_NIB:
	AND	0FH
	ADD	A,'0'
	CP	'9'+1
	JR	C,SFH_ST
	ADD	A,7
SFH_ST:
	LD	(DE),A
	INC	DE
	RET

;==============================================================================
; Read-Only Constants
;==============================================================================
	IFNDEF	CRYPTO_NO_X25519
CRY_RATCHET_B:	DB	5AH
LBL_TRANS_PFX:	DB	"CPNET-SEC-v2"
LBL_SRV_CFM:	DB	"srv-confirm"
	ENDIF
LBL_C2S_ENC:	DB	"c2s-enc",01H
LBL_C2S_MAC:	DB	"c2s-mac",01H
LBL_S2C_ENC:	DB	"s2c-enc",01H
LBL_S2C_MAC:	DB	"s2c-mac",01H
LBL_DIR_C2S:	DB	"C2S",00H
LBL_DIR_S2C:	DB	"S2C",00H

CHACHA_CONST:	DB	"expand 32-byte k"
	IFNDEF	CRYPTO_NO_X25519
CONST_A24:	DB	41H,0DBH,01H
X25519_BASE9:	DB	9,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
		DB	0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
	ENDIF

SHA256_H0:
	DB	6AH,09H,0E6H,67H, 0BBH,67H,0AEH,85H
	DB	3CH,6EH,0F3H,72H, 0A5H,4FH,0F5H,3AH
	DB	51H,0EH,52H,7FH, 9BH,05H,68H,8CH
	DB	1FH,83H,0D9H,0ABH, 5BH,0E0H,0CDH,19H

SHA256_K:
	DB	42H,8AH,2FH,98H, 71H,37H,44H,91H, 0B5H,0C0H,0FBH,0CFH
	DB	0E9H,0B5H,0DBH,0A5H, 39H,56H,0C2H,5BH, 59H,0F1H,11H,0F1H
	DB	92H,3FH,82H,0A4H, 0ABH,1CH,5EH,0D5H, 0D8H,07H,0AAH,98H
	DB	12H,83H,5BH,01H, 24H,31H,85H,0BEH, 55H,0CH,7DH,0C3H
	DB	72H,0BEH,5DH,74H, 80H,0DEH,0B1H,0FEH, 9BH,0DCH,06H,0A7H
	DB	0C1H,9BH,0F1H,74H, 0E4H,9BH,69H,0C1H, 0EFH,0BEH,47H,86H
	DB	0FH,0C1H,9DH,0C6H, 24H,0CH,0A1H,0CCH, 2DH,0E9H,2CH,6FH
	DB	4AH,74H,84H,0AAH, 5CH,0B0H,0A9H,0DCH, 76H,0F9H,88H,0DAH
	DB	98H,3EH,51H,52H, 0A8H,31H,0C6H,6DH, 0B0H,03H,27H,0C8H
	DB	0BFH,59H,7FH,0C7H, 0C6H,0E0H,0BH,0F3H, 0D5H,0A7H,91H,47H
	DB	06H,0CAH,63H,51H, 14H,29H,29H,67H, 27H,0B7H,0AH,85H
	DB	2EH,1BH,21H,38H, 4DH,2CH,6DH,0FCH, 53H,38H,0DH,13H
	DB	65H,0AH,73H,54H, 76H,6AH,0AH,0BBH, 81H,0C2H,0C9H,2EH
	DB	92H,72H,2CH,85H, 0A2H,0BFH,0E8H,0A1H, 0A8H,1AH,66H,4BH
	DB	0C2H,4BH,8BH,70H, 0C7H,6CH,51H,0A3H, 0D1H,92H,0E8H,19H
	DB	0D6H,99H,06H,24H, 0F4H,0EH,35H,85H, 10H,6AH,0A0H,70H
	DB	19H,0A4H,0C1H,16H, 1EH,37H,6CH,08H, 27H,48H,77H,4CH
	DB	34H,0B0H,0BCH,0B5H, 39H,1CH,0CH,0B3H, 4EH,0D8H,0AAH,4AH
	DB	5BH,9CH,0CAH,4FH, 68H,2EH,6FH,0F3H, 74H,8FH,82H,0EEH
	DB	78H,0A5H,63H,6FH, 84H,0C8H,78H,14H, 8CH,0C7H,02H,08H
	DB	90H,0BEH,0FFH,0FAH, 0A4H,50H,6CH,0EBH, 0BEH,0F9H,0A3H,0F7H
	DB	0C6H,71H,78H,0F2H

CC_QR_TBL:
	DB	0,16,32,48,  4,20,36,52,  8,24,40,56, 12,28,44,60
	DB	0,20,40,60,  4,24,44,48,  8,28,32,52, 12,16,36,56

;==============================================================================
; Crypto BSS Layout (Defined relative to CRYPTO_BSS, zero on-disk footprint)
;==============================================================================
SEC_ACTIVE	EQU	CRYPTO_BSS		; 1B
SEC_SESS_ID	EQU	SEC_ACTIVE + 1		; 1B
SEC_DID		EQU	SEC_SESS_ID + 1		; 1B
SEC_SID		EQU	SEC_DID + 1		; 1B
SEC_TX_SEQ	EQU	SEC_SID + 1		; 4B
SEC_RX_SEQ	EQU	SEC_TX_SEQ + 4		; 4B
SEC_HOST_FP	EQU	SEC_RX_SEQ + 4		; 8B
SEC_K_SESS	EQU	SEC_HOST_FP + 8		; 32B
SEC_K_ENC_C2S	EQU	SEC_K_SESS + 32		; 32B
	IFNDEF	CRYPTO_NO_X25519
SEC_K_MAC_C2S	EQU	SEC_K_ENC_C2S + 32	; 32B
SEC_K_ENC_S2C	EQU	SEC_K_MAC_C2S + 32	; 32B
SEC_K_MAC_S2C	EQU	SEC_K_ENC_S2C + 32	; 32B
SEC_C2S_IPAD	EQU	SEC_K_MAC_S2C + 32	; 32B HMAC-SHA256 midstate
	ELSE
SEC_K_ENC_S2C	EQU	SEC_K_ENC_C2S + 32	; 32B
SEC_C2S_IPAD	EQU	SEC_K_ENC_S2C + 32	; 32B HMAC-SHA256 midstate
	ENDIF
SEC_C2S_OPAD	EQU	SEC_C2S_IPAD + 32	; 32B HMAC-SHA256 midstate
SEC_S2C_IPAD	EQU	SEC_C2S_OPAD + 32	; 32B HMAC-SHA256 midstate
SEC_S2C_OPAD	EQU	SEC_S2C_IPAD + 32	; 32B HMAC-SHA256 midstate
SEC_KEYS_END	EQU	SEC_S2C_OPAD + 32
	IFNDEF	CRYPTO_NO_X25519
SEC_ENT_POOL	EQU	SEC_KEYS_END		; 32B
SEC_ENT_POS	EQU	SEC_ENT_POOL + 32	; 1B
SEC_ENT_CTR	EQU	SEC_ENT_POS + 1		; 1B
QS_READY	EQU	SEC_ENT_CTR + 1		; 1B
QS_PG		EQU	QS_READY + 1		; 1B
SEC_TRANS	EQU	QS_PG + 1		; 32B
SEC_ENT_TMP	EQU	SEC_TRANS + 32		; 32B
SHA_H		EQU	SEC_ENT_TMP + 32	; 32B
	ELSE
SHA_H		EQU	SEC_KEYS_END		; 32B
	ENDIF
SHA_V		EQU	SHA_H + 32		; 32B
SHA_W		EQU	SHA_V + 32		; 256B
SHA_BLK		EQU	SHA_W + 256		; 64B
SHA_BLEN	EQU	SHA_BLK + 64		; 1B
SHA_LEN_LO	EQU	SHA_BLEN + 1		; 2B
SHA_LEN_HI	EQU	SHA_LEN_LO + 2		; 2B
SHA_T1		EQU	SHA_LEN_HI + 2		; 4B
SHA_T2		EQU	SHA_T1 + 4		; 4B
SHA_T3		EQU	SHA_T2 + 4		; 4B
SHA_TMP		EQU	SHA_T3 + 4		; 4B
SHA_WPTR	EQU	SHA_TMP + 4		; 2B
SHA_KPTR	EQU	SHA_WPTR + 2		; 2B

	IFNDEF	CRYPTO_NO_X25519
HMAC_KPAD	EQU	SHA_KPTR + 2		; 64B
HMAC_PADTMP	EQU	HMAC_KPAD + 64		; 64B
HMAC_INNER	EQU	HMAC_PADTMP + 64	; 32B
CC_INIT		EQU	HMAC_INNER + 32		; 64B
	ELSE
; Under CRYPTO_NO_X25519: HMAC_KPAD/PADTMP only run during key derivation
; (when SEC_WIRE_BUF is idle); ChaCha20 never overlaps SHA_W (256B).
HMAC_INNER	EQU	SHA_KPTR + 2		; 32B
CC_INIT		EQU	SHA_W			; 64B (inside SHA_W)
	ENDIF
CC_WORK		EQU	CC_INIT + 64		; 64B
CC_KEY_PTR	EQU	CC_WORK + 64		; 2B
CC_NONCE_PTR	EQU	CC_KEY_PTR + 2		; 2B
CC_CTR		EQU	CC_NONCE_PTR + 2	; 4B
CC_DAT_PTR	EQU	CC_CTR + 4		; 2B
CC_DAT_REM	EQU	CC_DAT_PTR + 2		; 2B
CC_QA		EQU	CC_DAT_REM + 2		; 1B
CC_QB		EQU	CC_QA + 1		; 1B
CC_QC		EQU	CC_QB + 1		; 1B
CC_QD		EQU	CC_QC + 1		; 1B
CC_TMP_B	EQU	CC_QD + 1		; 1B

	IFNDEF	CRYPTO_NO_X25519
FE_K		EQU	CC_TMP_B + 1		; 32B
FE_X1		EQU	FE_K + 32		; 32B
FE_X2		EQU	FE_X1 + 32		; 32B
FE_Z2		EQU	FE_X2 + 32		; 32B
FE_X3		EQU	FE_Z2 + 32		; 32B
FE_Z3		EQU	FE_X3 + 32		; 32B
FE_A		EQU	FE_Z3 + 32		; 32B
FE_AA		EQU	FE_A + 32		; 32B
FE_B		EQU	FE_AA + 32		; 32B
FE_BB		EQU	FE_B + 32		; 32B
FE_E		EQU	FE_BB + 32		; 32B
FE_C		EQU	FE_E + 32		; 32B
FE_D		EQU	FE_C + 32		; 32B
FE_DA		EQU	FE_D + 32		; 32B
FE_CB		EQU	FE_DA + 32		; 32B
FE_OUT		EQU	FE_CB + 32		; 32B
FE_PROD		EQU	FE_OUT + 32		; 64B
FE_DST		EQU	FE_PROD + 64		; 2B
FE_SRC1		EQU	FE_DST + 2		; 2B
FE_SRC2		EQU	FE_SRC1 + 2		; 2B
FE_PJ		EQU	FE_SRC2 + 2		; 2B
FE_PACC		EQU	FE_PJ + 2		; 2B
FE_I		EQU	FE_PACC + 2		; 1B
FE_J		EQU	FE_I + 1		; 1B
FE_AI		EQU	FE_J + 1		; 1B
FE_QL		EQU	FE_AI + 1		; 1B
FE_QH		EQU	FE_QL + 1		; 1B
FE_SWAP		EQU	FE_QH + 1		; 1B
FE_KT		EQU	FE_SWAP + 1		; 1B
FE_BIT_T	EQU	FE_KT + 1		; 1B
FE_TMP_B	EQU	FE_BIT_T + 1		; 1B
FE_IS_B9	EQU	FE_TMP_B + 1		; 1B
QS_SQ_LO	EQU	FE_IS_B9 + 1		; 2B
QS_SQ_HI	EQU	QS_SQ_LO + 2		; 1B

SEC_NONCE12	EQU	QS_SQ_HI + 1		; 12B
	ELSE
SEC_NONCE12	EQU	HMAC_INNER + 32		; 12B
	ENDIF
SEC_AAD		EQU	SEC_NONCE12 + 12	; 8B
SEC_MAC_TMP	EQU	SEC_AAD + 8		; 32B
SEC_W_PTR	EQU	SEC_MAC_TMP + 32	; 2B
SEC_TMP_FNC	EQU	SEC_W_PTR + 2		; 1B
SEC_TMP_LEN	EQU	SEC_TMP_FNC + 1		; 1B
	IFNDEF	CRYPTO_NO_X25519
; Contiguous 106B handshake transcript inputs:
;   cli_pub(32) || srv_pub(32) || cli_nonce(16) || srv_nonce(16)
;   || host_fp(8) || sid(1) || sess_id(1)
SEC_CLI_PUB	EQU	SEC_TMP_LEN + 1		; 32B
SEC_SRV_PUB	EQU	SEC_CLI_PUB + 32	; 32B
SEC_CLI_NONCE	EQU	SEC_SRV_PUB + 32	; 16B
SEC_SRV_NONCE	EQU	SEC_CLI_NONCE + 16	; 16B
SEC_HS_FP	EQU	SEC_SRV_NONCE + 16	; 8B
SEC_HS_SID	EQU	SEC_HS_FP + 8		; 1B
SEC_HS_SESS	EQU	SEC_HS_SID + 1		; 1B
SEC_SRV_FLAGS	EQU	SEC_HS_SESS + 1		; 1B
SEC_USER_SALT	EQU	SEC_SRV_FLAGS + 1	; 16B
SEC_CLI_PRIV	EQU	SEC_USER_SALT + 16	; 32B
SEC_HAS_PSK	EQU	SEC_CLI_PRIV + 32	; 1B
SEC_PSK		EQU	SEC_HAS_PSK + 1		; 32B
SEC_CHAL_RESP	EQU	SEC_PSK + 32		; 32B
SEC_WIRE_BUF	EQU	SEC_CHAL_RESP + 32	; 260B
SEC_SCRATCH_END	EQU	SEC_WIRE_BUF + 260

; 1KB page-aligned quarter-square table (generated in BSS, 0B on disk)
QS_RAW		EQU	SEC_SCRATCH_END		; 1280B (align + 1024B)
CRYPTO_BSS_END	EQU	QS_RAW + 1280
	ELSE
SEC_WIRE_BUF	EQU	SEC_TMP_LEN + 1		; 260B
HMAC_KPAD	EQU	SEC_WIRE_BUF		; 64B (idle during KDF)
HMAC_PADTMP	EQU	SEC_WIRE_BUF + 64	; 64B (idle during KDF)
SEC_K_MAC_C2S	EQU	SEC_MAC_TMP		; 32B transient KDF buffer
SEC_K_MAC_S2C	EQU	SEC_MAC_TMP		; 32B transient KDF buffer
SEC_SCRATCH_END	EQU	SEC_WIRE_BUF + 260
CRYPTO_BSS_END	EQU	SEC_SCRATCH_END
	ENDIF
CRYPTO_BSS_SIZE	EQU	CRYPTO_BSS_END - CRYPTO_BSS
