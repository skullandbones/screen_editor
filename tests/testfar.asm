;==============================================================================
; testfar.asm: Test NEXTFS.PRL running in Far Memory Bank
;==============================================================================
	ORG	0100H

NEXT_REG_SEL	EQU	243BH
NEXT_REG_DAT	EQU	253BH
FAR_PAGE	EQU	020H		; 8KB page 32 (256 KB)

; Common Memory Addresses (Slot 6: Bank 6, resident across ALL bank switches)
HOST_API_ADDR	EQU	0C000H
TRAMP_ADDR	EQU	0C052H
VEC_ADDR	EQU	0C058H
TRAMP_ENTRY	EQU	0C060H
HELPER_ADDR	EQU	0C0A0H
CAT_BUF_ADDR	EQU	8200H
VFS_REQ_ADDR	EQU	0C100H
DIR_NAMES_ADDR	EQU	8600H
OUT_DIR_BUF	EQU	8600H

START:
	; Force Slot 0 to Bank 0 (CP/M System Bank)
	DI
	PUSH	BC
	LD	BC,NEXT_REG_SEL
	LD	A,050H
	OUT	(C),A
	LD	BC,NEXT_REG_DAT
	XOR	A
	OUT	(C),A
	POP	BC
	EI

	LD	DE,STR_TITLE
	CALL	PRINTS

	; Print Markers at C0F0H from previous run
	LD	DE,STR_MARKERS
	CALL	PRINTS
	LD	HL,0C0F0H
	LD	B,6
PTM_LOOP:
	LD	A,(HL)
	CP	32
	JR	C,PTM_DASH
	CP	127
	JR	C,PTM_CHAR
PTM_DASH:
	LD	A,'-'
PTM_CHAR:
	CALL	PRINTC
	INC	HL
	DJNZ	PTM_LOOP
	CALL	PRINTCRLF

	; 1. Resolve NextCPM BIOS USERF vector: (0001H) + 87
	LD	HL,(0001H)
	LD	DE,87
	ADD	HL,DE
	; Validate vector is in BIOS range (>= 0xF000), fallback to 0xF85A
	LD	A,H
	CP	0F0H
	JR	NC,VEC_RESOLVED
	LD	HL,0F85AH
VEC_RESOLVED:
	LD	(USERF_VEC),HL

	LD	DE,STR_VEC
	CALL	PRINTS
	LD	HL,(USERF_VEC)
	CALL	PRINTHEX16
	CALL	PRINTCRLF

	; 2. Open NEXTFS.PRL from disk
	LD	DE,STR_OPENING
	CALL	PRINTS

	; Zero FCB extent and record fields (bytes 12..35)
	LD	HL,FCB_NEXTFS+12
	LD	B,24
	XOR	A
CLR_FCB_LOOP:
	LD	(HL),A
	INC	HL
	DJNZ	CLR_FCB_LOOP

	LD	DE,FCB_NEXTFS
	LD	C,15			; BDOS Open
	CALL	0005H
	CP	0FFH
	JR	NZ,FILE_OPEN_OK
	LD	DE,STR_OPEN_FAIL
	CALL	PRINTS
	JP	0000H

PRL_LOAD_BUF	EQU	2000H

FILE_OPEN_OK:
	; 3. Read entire NEXTFS.PRL into PRL_LOAD_BUF (2000H) via BDOS
	LD	DE,PRL_LOAD_BUF
	LD	(LOAD_PTR),DE

LOAD_FILE_LOOP:
	LD	DE,(LOAD_PTR)
	LD	C,26			; BDOS Set DMA
	CALL	0005H

	LD	DE,FCB_NEXTFS
	LD	C,20			; BDOS Read Seq
	CALL	0005H
	OR	A
	JR	NZ,LOAD_FILE_DONE	; EOF reached

	; Advance LOAD_PTR by 128
	LD	HL,(LOAD_PTR)
	LD	DE,128
	ADD	HL,DE
	LD	(LOAD_PTR),HL
	JR	LOAD_FILE_LOOP

LOAD_FILE_DONE:
	LD	DE,STR_LOAD_PTR
	CALL	PRINTS
	LD	HL,(LOAD_PTR)
	CALL	PRINTHEX16
	CALL	PRINTCRLF

	; Read code payload size from PRL Header bytes 1-2
	LD	HL,(PRL_LOAD_BUF + 1)
	LD	(PAYLOAD_SIZE),HL

	LD	DE,STR_COPY_BYTES
	CALL	PRINTS
	LD	HL,(PAYLOAD_SIZE)
	CALL	PRINTHEX16
	CALL	PRINTCRLF

	LD	DE,STR_FIRST_BYTES
	CALL	PRINTS
	LD	HL,PRL_LOAD_BUF + 256
	LD	B,8
P8B:
	LD	A,(HL)
	CALL	PRINTHEX8
	LD	A,' '
	CALL	PRINTC
	INC	HL
	DJNZ	P8B
	CALL	PRINTCRLF

	; 4. Relocate payload in PRL_LOAD_BUF + 256 for base 0x6100
	LD	HL,(PAYLOAD_SIZE)
	LD	B,H
	LD	C,L			; BC = PAYLOAD_SIZE
	LD	HL,PRL_LOAD_BUF + 256
	ADD	HL,BC			; HL = start of relocation bitmap
	EX	DE,HL			; DE = bitmap start
	LD	HL,PRL_LOAD_BUF + 256	; HL = payload start
	LD	A,060H			; Bias = 0x60 (relocate 0100H -> 6100H)
	LD	(RELOC_BIAS),A
	CALL	RELOCATE_PRL_LOOP

	; Map FAR_PAGE into Slot 3 ($6000..$7FFF) to copy payload to $6100
	DI
	LD	BC,NEXT_REG_SEL
	LD	A,053H
	OUT	(C),A
	LD	BC,NEXT_REG_DAT
	LD	A,FAR_PAGE
	OUT	(C),A

	; Copy BC bytes from (PRL_LOAD_BUF + 256) to $6100
	LD	BC,(PAYLOAD_SIZE)
	LD	HL,PRL_LOAD_BUF + 256
	LD	DE,6100H
	LDIR

	; Read back first 8 bytes from Far RAM 6100H
	LD	HL,6100H
	LD	DE,BUF_FAR_HEAD_BYTES
	LD	BC,8
	LDIR

	; Read 14-byte Header Signature from Far RAM 610EH
	LD	HL,610EH
	LD	DE,BUF_HEAD_READ
	LD	BC,14
	LDIR

	; Read Trailer Pointer from Far RAM 610CH
	; (Since payload was relocated for 6100H, pointer is already 68xxH)
	LD	HL,(610CH)
	LD	(TRAILER_PTR),HL

	; Read 14-byte Trailer Signature from Far RAM at TRAILER_PTR
	LD	DE,BUF_TAIL_READ
	LD	BC,14
	LDIR

	; Restore Slot 3 back to Page 11 (0x0B)
	LD	BC,NEXT_REG_SEL
	LD	A,053H
	OUT	(C),A
	LD	BC,NEXT_REG_DAT
	LD	A,00BH
	OUT	(C),A
	EI

	LD	DE,STR_LOADED
	CALL	PRINTS

	; Print Far RAM readback bytes at 0x0100
	LD	DE,STR_FAR_READ_HEX
	CALL	PRINTS
	LD	HL,BUF_FAR_HEAD_BYTES
	LD	B,8
P8F:
	LD	A,(HL)
	CALL	PRINTHEX8
	LD	A,' '
	CALL	PRINTC
	INC	HL
	DJNZ	P8F
	CALL	PRINTCRLF

	; Verify Header Signature: BUF_HEAD_READ vs STR_EXPECT_HEAD
	LD	HL,BUF_HEAD_READ
	LD	DE,STR_EXPECT_HEAD
	LD	B,14
	CALL	CMP_STR_B
	JR	Z,HEAD_SIG_OK
	LD	DE,STR_HEAD_FAIL
	CALL	PRINTS
	JR	CHECK_TAIL
HEAD_SIG_OK:
	LD	DE,STR_HEAD_OK
	CALL	PRINTS

CHECK_TAIL:
	; Print Trailer Pointer
	LD	DE,STR_TAIL_PTR_MSG
	CALL	PRINTS
	LD	HL,(TRAILER_PTR)
	CALL	PRINTHEX16
	CALL	PRINTCRLF

	; Verify Trailer Signature: BUF_TAIL_READ vs STR_EXPECT_TAIL
	LD	HL,BUF_TAIL_READ
	LD	DE,STR_EXPECT_TAIL
	LD	B,14
	CALL	CMP_STR_B
	JR	Z,TAIL_SIG_OK
	LD	DE,STR_TAIL_FAIL
	CALL	PRINTS
	JR	CHECK_TRUNC
TAIL_SIG_OK:
	LD	DE,STR_TAIL_OK
	CALL	PRINTS

CHECK_TRUNC:
	; Truncation Check:
	; Tail pointer must not exceed PAYLOAD_SIZE + 0x6100 - 14
	LD	HL,(TRAILER_PTR)
	LD	DE,6100H
	OR	A
	SBC	HL,DE			; HL = offset of tail in payload
	LD	DE,14
	ADD	HL,DE			; HL = min bytes required
	EX	DE,HL			; DE = min bytes required
	LD	HL,(PAYLOAD_SIZE)
	OR	A
	SBC	HL,DE
	JP	C,TRUNC_FAIL

	; Also require trailer signature matched
	LD	HL,BUF_TAIL_READ
	LD	DE,STR_EXPECT_TAIL
	LD	B,14
	CALL	CMP_STR_B
	JR	NZ,TRUNC_FAIL

	LD	DE,STR_TRUNC_OK
	CALL	PRINTS
	JR	INTEGRITY_DONE

TRUNC_FAIL:
	LD	DE,STR_TRUNC_FAIL
	CALL	PRINTS

INTEGRITY_DONE:

	; 5. Test Direct Far RAM Ping Routine (DO_PING at 0x6106 in Far RAM)
	CALL	TEST_FAR_PING

	; 6. Test VFS_CMD_LIST_DIR on Drive C: (DO_VFS at 0x6109 in Far RAM)
	CALL	TEST_VFS_DIR_C

	LD	DE,STR_DONE
	CALL	PRINTS
	JP	0000H

;------------------------------------------------------------------------------
; TEST_FAR_PING: Direct Call to Far RAM Action 2 (DO_PING at 0x6106 in Slot 3)
;------------------------------------------------------------------------------
TEST_FAR_PING:
	LD	DE,STR_PING_START
	CALL	PRINTS

	; Reset telemetry markers at C0F0H..C0F5H to '-'
	LD	HL,0C0F0H
	LD	B,6
	LD	A,'-'
CLR_MK_LOOP:
	LD	(HL),A
	INC	HL
	DJNZ	CLR_MK_LOOP

	; Call DO_PING in Far RAM with input A = 0x55
	LD	A,055H
	CALL	CALL_FAR_PING_SLOT3
	LD	(PING_RETURN_A),A

	; Print telemetry markers
	LD	DE,STR_PING_TELEM
	CALL	PRINTS
	LD	HL,0C0F0H
	LD	B,6
PTM_HEX:
	LD	A,(HL)
	CALL	PRINTHEX8
	LD	A,' '
	CALL	PRINTC
	INC	HL
	DJNZ	PTM_HEX
	CALL	PRINTCRLF

	; Check results: return A should be 0xAA (inverted 0x55)
	LD	A,(PING_RETURN_A)
	CP	0AAH
	JR	NZ,TFP_FAIL

	; Verify Plugin ABI Version in BC (0x0117)
	LD	HL,(PING_RETURN_BC)
	LD	DE,0117H
	AND	A
	SBC	HL,DE
	JR	NZ,TFP_ABI_FAIL

	LD	DE,STR_PING_PASS
	CALL	PRINTS
	RET

TFP_ABI_FAIL:
	LD	DE,STR_ABI_FAIL
	CALL	PRINTS
	LD	DE,STR_ABI_RET
	CALL	PRINTS
	LD	HL,(PING_RETURN_BC)
	CALL	PRINTHEX16
	CALL	PRINTCRLF
	RET

TFP_FAIL:
	LD	DE,STR_PING_FAIL
	CALL	PRINTS
	LD	DE,STR_PING_RET
	CALL	PRINTS
	LD	A,(PING_RETURN_A)
	CALL	PRINTHEX8
	CALL	PRINTCRLF
	RET

CALL_FAR_PING_SLOT3:
	DI
	PUSH	AF
	PUSH	BC
	LD	BC,NEXT_REG_SEL
	LD	A,053H
	OUT	(C),A
	LD	BC,NEXT_REG_DAT
	LD	A,FAR_PAGE
	OUT	(C),A
	POP	BC
	POP	AF
	EI

	; Call DO_PING at 6106H in Far RAM (Slot 3)
	CALL	6106H
	LD	(PING_RETURN_BC),BC

	; Restore Slot 3 back to Page 11 (0x0B)
	PUSH	AF
	PUSH	BC
	LD	BC,NEXT_REG_SEL
	LD	A,053H
	OUT	(C),A
	LD	BC,NEXT_REG_DAT
	LD	A,00BH
	OUT	(C),A
	POP	BC
	POP	AF
	EI
	RET

;------------------------------------------------------------------------------
; TEST_VFS_DIR_C: Directory Listing of C: Drive via Far RAM NEXTFS.PRL
;------------------------------------------------------------------------------
TEST_VFS_DIR_C:
	LD	DE,STR_DIR_START
	CALL	PRINTS

	; Install Upper Memory HOST_API ($C000) and TRAMP_ENTRY ($C060)
	CALL	INSTALL_UPPER_MEM

	; Reset telemetry markers at C0F0H..C0F5H to '-'
	LD	HL,0C0F0H
	LD	B,6
	LD	A,'-'
CLR_MK_DIR:
	LD	(HL),A
	INC	HL
	DJNZ	CLR_MK_DIR

	; Clear 1024 bytes of OUT_DIR_BUF ($C600) with zeroes
	LD	HL,OUT_DIR_BUF
	LD	DE,OUT_DIR_BUF+1
	LD	BC,1023
	LD	(HL),0
	LDIR

	; Set up VFS_REQ_PKT at $C100
	LD	HL,VFS_REQ_ADDR
	LD	(HL),1			; +0: VFS_CMD_LIST_DIR
	INC	HL
	LD	(HL),2			; +1: Unit 2 (Drive C:)
	INC	HL
	LD	(HL),0FFH		; +2: initial status 0xFF
	INC	HL
	LD	(HL),0			; +3: flags
	INC	HL
	LD	DE,STR_FAT_PATH		; "/"
	LD	(HL),E			; +4: req->path low
	INC	HL
	LD	(HL),D			; +5: req->path high
	INC	HL
	LD	DE,OUT_DIR_BUF		; $C600
	LD	(HL),E			; +6: req->buffer low
	INC	HL
	LD	(HL),D			; +7: req->buffer high
	INC	HL
	LD	DE,1024
	LD	(HL),E			; +8: req->buffer_size low
	INC	HL
	LD	(HL),D			; +9: req->buffer_size high
	INC	HL
	LD	(HL),0			; +10: req->count low
	INC	HL
	LD	(HL),0			; +11: req->count high

	; Clear OUT_DIR_BUF (1024 bytes)
	LD	HL,OUT_DIR_BUF
	LD	DE,OUT_DIR_BUF+1
	LD	BC,1023
	LD	(HL),0
	LDIR

	; Call DO_VFS in Far RAM (Slot 3)
	CALL	CALL_FAR_VFS_DIR_SLOT3

	; Check status == 0
	LD	A,(VFS_REQ_ADDR+2)
	OR	A
	JR	NZ,TVD_FAIL

	; Print success message with entry count
	LD	DE,STR_DIR_PASS
	CALL	PRINTS
	LD	HL,(VFS_REQ_ADDR+10)
	LD	(DIR_ENTRY_COUNT),HL
	CALL	PRINTHEX16
	LD	DE,STR_DIR_ENTRIES_LBL
	CALL	PRINTS

	; Loop through entries in OUT_DIR_BUF
	LD	HL,(DIR_ENTRY_COUNT)
	LD	A,H
	OR	L
	JR	Z,TVD_DONE

	LD	A,L
	LD	(DIR_LOOP_CNT),A
	XOR	A
	LD	(DIR_INDEX),A

	LD	HL,OUT_DIR_BUF
	LD	(DIR_BUF_PTR),HL

PRINT_DIR_LOOP:
	LD	A,(DIR_LOOP_CNT)
	OR	A
	JR	Z,TVD_DONE

	; Increment 1-based index
	LD	HL,DIR_INDEX
	INC	(HL)

	LD	DE,STR_DIR_PREFIX
	CALL	PRINTS

	LD	A,(DIR_INDEX)
	CALL	PRINT_DEC2
	LD	DE,STR_DIR_COLON
	CALL	PRINTS

	LD	HL,(DIR_BUF_PTR)
	CALL	PRINTS_HL
	CALL	PRINTCRLF

	LD	HL,(DIR_BUF_PTR)
	LD	DE,13
	ADD	HL,DE
	LD	(DIR_BUF_PTR),HL

	LD	HL,DIR_LOOP_CNT
	DEC	(HL)
	JR	PRINT_DIR_LOOP

TVD_DONE:
	RET

TVD_FAIL:
	LD	DE,STR_DIR_FAIL
	CALL	PRINTS
	LD	DE,STR_DIR_STAT_LBL
	CALL	PRINTS
	LD	A,(VFS_REQ_ADDR+2)
	CALL	PRINTHEX8
	CALL	PRINTCRLF
	RET

CALL_FAR_VFS_DIR_SLOT3:
	DI
	PUSH	BC
	LD	BC,NEXT_REG_SEL
	LD	A,053H
	OUT	(C),A
	LD	BC,NEXT_REG_DAT
	LD	A,FAR_PAGE
	OUT	(C),A
	POP	BC
	EI

	; Inputs to Action 3 (DO_VFS at 6109H in Slot 3):
	;   DE = Pointer to VFS_REQ_PKT (0C100H)
	;   IX = Pointer to HOST_API (0C000H)
	;   IY = Pointer to HOST_API (0C000H)
	LD	DE,VFS_REQ_ADDR
	LD	IX,HOST_API_ADDR
	LD	IY,HOST_API_ADDR
	CALL	6109H

	; Restore Slot 3 back to Page 11 (0x0B)
	PUSH	AF
	PUSH	BC
	LD	BC,NEXT_REG_SEL
	LD	A,053H
	OUT	(C),A
	LD	BC,NEXT_REG_DAT
	LD	A,00BH
	OUT	(C),A
	POP	BC
	POP	AF
	EI
	RET

;------------------------------------------------------------------------------
; INSTALL_UPPER_MEM: Set up HOST_API table and Common Memory routines ($C000)
;------------------------------------------------------------------------------
INSTALL_UPPER_MEM:
	; Clear $C000..$C05F (Preserve telemetry markers at $C0F0..$C0FF)
	LD	HL,HOST_API_ADDR
	LD	DE,HOST_API_ADDR+1
	LD	BC,95
	LD	(HL),0
	LDIR

	; +0: Magic "SE"
	LD	HL,HOST_API_ADDR
	LD	(HL),'S'
	INC	HL
	LD	(HL),'E'

	; +2: Host Version 0x0117 (v1.1.7)
	INC	HL
	LD	(HL),17H
	INC	HL
	LD	(HL),01H

	; +4: ACTIVE_LINE_BUF at $8200 (catalog staging buffer)
	INC	HL
	LD	(HL),00H
	INC	HL
	LD	(HL),82H

	; Save USERF vector at VEC_ADDR ($C058)
	LD	HL,(USERF_VEC)
	LD	(VEC_ADDR),HL

	; Install $C052 (HOST_API + 82): JP TRAMP_ENTRY ($C060)
	LD	A,0C3H
	LD	(TRAMP_ADDR),A
	LD	HL,TRAMP_ENTRY
	LD	(TRAMP_ADDR+1),HL

	; Install $C055: JP (HL) = 0xE9
	LD	A,0E9H
	LD	(0C055H),A

	; Copy UM_TRAMP_USERF code to $C060
	LD	HL,CODE_TRAMP_START
	LD	DE,TRAMP_ENTRY
	LD	BC,CODE_TRAMP_LEN
	LDIR
	RET

CODE_TRAMP_START:
	PUSH	AF
	LD	A,'T'
	LD	(0C0F1H),A
	POP	AF

	EI
	EXX
	EX	AF,AF'
	LD	C,1			; USERF Function 1 (inter-mode call)
	LD	HL,(VEC_ADDR)		; F85AH
	CALL	0C055H			; 0C055H contains JP (HL)
	DI

	; Check if BIOS USERF succeeded (A == 0)
	AND	A
	JR	Z,CTS_OK
	EX	AF,AF'
	EXX
	OR	A			; Carry = 0 (BIOS error)
	JR	CTS_RESTORE_SLOT3

CTS_OK:
	EX	AF,AF'
	EXX

CTS_RESTORE_SLOT3:
	PUSH	AF
	PUSH	BC
	LD	BC,NEXT_REG_SEL
	LD	A,053H
	OUT	(C),A
	LD	BC,NEXT_REG_DAT
	LD	A,FAR_PAGE
	OUT	(C),A
	POP	BC
	POP	AF
	EI
	RET
CODE_TRAMP_END:
CODE_TRAMP_LEN	EQU	CODE_TRAMP_END - CODE_TRAMP_START

;------------------------------------------------------------------------------
; RELOCATE_PRL_LOOP: Apply CP/M 3 PRL relocation bitmap to code payload
; Inputs:
;   HL = Pointer to payload code in memory.
;   DE = Pointer to relocation bitmap stream.
;   BC = Payload byte count.
;   RELOC_BIAS = Relocation page offset to add.
;------------------------------------------------------------------------------
RELOCATE_PRL_LOOP:
	LD	A,B
	OR	C
	RET	Z
	LD	A,(DE)
	INC	DE
	LD	(RELOC_CUR_BYTE),A
	LD	A,8
RPL_BIT:
	PUSH	AF
	LD	A,(RELOC_CUR_BYTE)
	RLA
	LD	(RELOC_CUR_BYTE),A
	JR	NC,RPL_SKIP
	LD	A,(RELOC_BIAS)
	ADD	A,(HL)
	LD	(HL),A
RPL_SKIP:
	INC	HL
	DEC	BC
	LD	A,B
	OR	C
	JR	Z,RPL_DONE
	POP	AF
	DEC	A
	JR	NZ,RPL_BIT
	JR	RELOCATE_PRL_LOOP
RPL_DONE:
	POP	AF
	RET

PRINTS_HL:
	LD	A,(HL)
	OR	A
	RET	Z
	CALL	PRINTC
	INC	HL
	JR	PRINTS_HL

PRINT_DEC2:
	PUSH	AF
	LD	B,0
PD2_TENS:
	CP	10
	JR	C,PD2_TENS_DONE
	SUB	10
	INC	B
	JR	PD2_TENS
PD2_TENS_DONE:
	PUSH	AF
	LD	A,B
	ADD	A,'0'
	CALL	PRINTC
	POP	AF
	ADD	A,'0'
	CALL	PRINTC
	POP	AF
	RET

;------------------------------------------------------------------------------
; Helper I/O Routines (Run only when Slot 0 is CP/M Bank 0)
;------------------------------------------------------------------------------
WRITE_NEXTREG:
	PUSH	BC
	LD	BC,NEXT_REG_SEL
	OUT	(C),A
	LD	BC,NEXT_REG_DAT
	OUT	(C),L
	POP	BC
	RET

PRINTS:
	LD	C,9
	CALL	0005H
	RET

PRINTC:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	E,A
	LD	C,2
	CALL	0005H
	POP	HL
	POP	DE
	POP	BC
	RET

PRINTCRLF:
	LD	A,13
	CALL	PRINTC
	LD	A,10
	CALL	PRINTC
	RET

PRINTHEX8:
	PUSH	AF
	RRA
	RRA
	RRA
	RRA
	CALL	PRINTHEXNIB
	POP	AF
	CALL	PRINTHEXNIB
	RET

PRINTHEX16:
	LD	A,H
	CALL	PRINTHEX8
	LD	A,L
	CALL	PRINTHEX8
	RET

PRINTHEXNIB:
	AND	0FH
	ADD	A,'0'
	CP	'9'+1
	JR	C,PHN_OK
	ADD	A,7
PHN_OK:
	CALL	PRINTC
	RET

CMP_STR_B:
CSB_LOOP:
	LD	A,(DE)
	CP	(HL)
	RET	NZ
	INC	HL
	INC	DE
	DJNZ	CSB_LOOP
	XOR	A			; Set Z flag for match
	RET

;------------------------------------------------------------------------------
; Data Area
;------------------------------------------------------------------------------
USERF_VEC:		DW	0
ORIG_SLOT3_PAGE:	DB	0
LOAD_PTR:		DW	0
PAYLOAD_SIZE:		DW	0
TRAILER_PTR:		DW	0
PING_RETURN_A:		DB	0
PING_RETURN_BC:		DW	0
RELOC_BIAS:		DB	0
RELOC_CUR_BYTE:		DB	0
DIR_ENTRY_COUNT:	DW	0
DIR_LOOP_CNT:		DB	0
DIR_INDEX:		DB	0
DIR_BUF_PTR:		DW	0

BUF_HEAD_READ:		DS	16,0
BUF_TAIL_READ:		DS	16,0
BUF_FAR_HEAD_BYTES:	DS	8,0

STR_EXPECT_HEAD:	DB	"NEXTFS_HEAD_OK"
STR_EXPECT_TAIL:	DB	"NEXTFS_TAIL_OK"

STR_HEAD_OK:
	DB	"[+] Far RAM Header Sig: PASS ('NEXTFS_HEAD_OK')",13,10,'$'
STR_HEAD_FAIL:	DB	"[-] Far RAM Header Sig: FAIL (mismatch at 0x010E)"
		DB	13,10,'$'
STR_TAIL_PTR_MSG: DB	"Far RAM Trailer Ptr: 0x",'$'
STR_TAIL_OK:
	DB	"[+] Far RAM Trailer Sig: PASS ('NEXTFS_TAIL_OK')",13,10,'$'
STR_TAIL_FAIL:	DB	"[-] Far RAM Trailer Sig: FAIL (mismatch)",13,10,'$'
STR_TRUNC_OK:	DB	"[+] PRL Integrity: PASS (Full load, no truncation)"
		DB	13,10,'$'
STR_TRUNC_FAIL:
	DB	"[-] PRL Integrity: FAIL (Truncated PRL load!)",13,10,'$'
STR_FAR_READ_HEX: DB	"Far RAM 0x0100 hex: ",'$'
STR_TELEM_HEX:	DB	"Telemetry (hex)   : ",'$'

STR_PING_START:
	DB	"[*] Calling Far RAM PING (0x0106) with input 0x55...",13,10,'$'
STR_PING_TELEM:
	DB	"  | Telemetry markers: ",'$'
STR_PING_PASS:
	DB	"[+] Far RAM PING: pong = 0xAA, ABI = 0x0117 (PASS!)",13,10,'$'
STR_ABI_FAIL:
	DB	"[-] Far RAM ABI Version Mismatch (expected 0x0117)",13,10,'$'
STR_ABI_RET:
	DB	"  | Returned ABI: 0x",'$'
STR_PING_FAIL:
	DB	"[-] Far RAM PING FAILED (did not return expected 0xAA)"
	DB	13,10,'$'
STR_PING_RET:
	DB	"  | Returned A: 0x",'$'

STR_VFS_PING_START:
	DB	"[*] Calling Far RAM VFS_CMD_PING (0x0109) with token 0xAA55..."
	DB	13,10,'$'
STR_VFS_PING_TELEM:
	DB	"  | Telemetry markers: ",'$'
STR_VFS_PING_PASS:
	DB	"[+] Far RAM VFS_CMD_PING: pong=0x55AA, stat=0x00 (PASS!)"
	DB	13,10,'$'
STR_VFS_PING_FAIL:
	DB	"[-] Far RAM VFS_CMD_PING FAILED",13,10,'$'

STR_TITLE:	DB	"--- TESTFAR START: NEXTFS.PRL in Far RAM ---",13,10,'$'
STR_MARKERS:	DB	"Entry Markers     : ",'$'
STR_VEC:	DB	"BIOS USERF Vector : 0x",'$'
STR_OPENING:	DB	"Opening NEXTFS.PRL from Drive A...",13,10,'$'
STR_LOAD_PTR:	DB	"LOAD_PTR end      : 0x",'$'
STR_COPY_BYTES:	DB	"Payload bytes     : 0x",'$'
STR_FIRST_BYTES: DB	"Payload head hex  : ",'$'
STR_OPEN_FAIL:	DB	"[-] Error: Could not open NEXTFS.PRL",13,10,'$'
STR_READ_FAIL:	DB	"[-] Error reading NEXTFS.PRL sectors",13,10,'$'
STR_LOADED:
	DB	"[+] Loaded NEXTFS.PRL payload into Far Page 0x20",13,10,'$'
STR_EXEC:
	DB	"[*] Calling NEXTFS.PRL (VFS_LIST_DIR) in Far RAM...",13,10,'$'
STR_TELEM:	DB	"Telemetry (txt)   : ",'$'
STR_RESULTS:	DB	"=== VFS_LIST_DIR RESULTS ===",13,10,'$'
STR_STATUS:	DB	"Return Status : 0x",'$'
STR_COUNT:	DB	"File Count    : 0x",'$'
STR_DIR_START:	DB	"[*] Calling Far RAM VFS_CMD_LIST_DIR on Drive C:..."
		DB	13,10,'$'
STR_DIR_TELEM:	DB	"  | Telemetry markers: ",'$'
STR_DIR_PASS:
	DB	"[+] Far RAM VFS_CMD_LIST_DIR succeeded! Entries: 0x",'$'
STR_DIR_ENTRIES_LBL: DB	13,10,"=== DRIVE C: ROOT DIRECTORY ===",13,10,'$'
STR_DIR_FAIL:	DB	"[-] Far RAM VFS_CMD_LIST_DIR FAILED",13,10,'$'
STR_DIR_STAT_LBL: DB	"  | Status: 0x",'$'
STR_DIR_PREFIX:	DB	"  | ",'$'
STR_DIR_COLON:	DB	": ",'$'
STR_FS_LBL:		DB	"  | Filespec at C400H : ",'$'
STR_MAIN_LBL:		DB	"  | USERF Main AF BC DE: ",'$'
STR_ALT_LBL:		DB	"  | NextZXOS AF BC DE : ",'$'
STR_CB0_LBL:		DB	"  | CATBUF Entry 0 hex : ",'$'
STR_CB1_LBL:		DB	"  | CATBUF Entry 1 hex : ",'$'
STR_DONE:	DB	"--- TESTFAR COMPLETE ---",13,10,'$'

STR_FAT_PATH:	DB	"/",0

FCB_NEXTFS:
	DB	0			; Default drive
	DB	"NEXTFS  "		; 8 chars filename
	DB	"PRL"			; 3 chars extension
	DB	0,0,0,0			; EX, S1, S2, RC
	DS	16,0			; Allocation records
	DB	0,0,0,0			; CR, R0, R1, R2

SCRATCH_BUF:	DS	128,0
