;==============================================================================
; NEXTFS.ASM - NextZXOS Host Filesystem VFS Plugin for SE_NEXT.COM
; Digital Research CP/M 3 Page-Relocatable (.PRL) Format
;
; Provides transparent Headless VFS access (Action 3 at ENTRY+9) to NextZXOS
; native host drives (FAT32 SD card C:, RAM drive M:, etc.) under NextCPM
; without triggering CP/M BDOS Select Errors or crashes to the prompt.
;
; Utilizes NextCPM BIOS USERF API (BIOS Function 30):
;   - C=1: NextZXOS / +3DOS kernel file services (DOS_OPEN $0106,
;          DOS_READ $0112, DOS_WRITE $0115, DOS_CLOSE $0109,
;          DOS_CATALOG $011E) with buffers in Upper Memory ($8000..$BFFF).
;   - C=2: NextZXOS dynamic drive mapping tables.
;
; Host API Bridge:
;   Resolves Host API vector via IX/IY pointer passed at entry.
;   Dispatches USERF calls through host trampoline TRAMP_NEXTCPM_USERF (at
;   HOST_API+82) to maintain memory bank consistency during inter-mode calls.
;==============================================================================

	ORG	0100H

;------------------------------------------------------------------------------
; Standard 4-Entry Jump Table
;------------------------------------------------------------------------------
ENTRY:
	JP	DO_RUN			; +0: Action 0 (Main Execution / Info)
	JP	DO_ABOUT		; +3: Action 1 (About Screen)
	JP	DO_PING			; +6: Action 2 (Ping Routine / Config)
	JP	DO_VFS			; +9: Action 3 (Headless VFS Operations)

;------------------------------------------------------------------------------
; Fixed Plugin Signatures (for integrity and truncation verification)
;------------------------------------------------------------------------------
; +12 (010Ch): Pointer to trailer signature
SIG_PTR_TAIL:	DW	SIG_TAIL
; +14 (010Eh): 15-byte header signature
SIG_HEAD:	DB	"NEXTFS_HEAD_OK",0

;------------------------------------------------------------------------------
; VFS Command Codes
;------------------------------------------------------------------------------
VFS_CMD_PROBE_MOUNT	EQU	0
VFS_CMD_LIST_DIR	EQU	1
VFS_CMD_LOAD_FILE	EQU	2
VFS_CMD_SAVE_FILE	EQU	3
VFS_CMD_SAVE_RANGE	EQU	4
VFS_CMD_OPEN_FILE	EQU	5
VFS_CMD_READ_CHUNK	EQU	6
VFS_CMD_CLOSE_FILE	EQU	7
VFS_CMD_GET_DEF_UNIT	EQU	8
VFS_CMD_SET_DEF_UNIT	EQU	9
VFS_CMD_WRITE_CHUNK	EQU	10
VFS_CMD_PING		EQU	11

;------------------------------------------------------------------------------
; VFS Status Codes
;------------------------------------------------------------------------------
VFS_STAT_OK		EQU	0
VFS_STAT_NOT_FOUND	EQU	1
VFS_STAT_DISK_ERR	EQU	2
VFS_STAT_BUFFER_FULL	EQU	3
VFS_STAT_INV_UNIT	EQU	4
VFS_STAT_READ_ONLY	EQU	5
VFS_STAT_EOF		EQU	6
VFS_STAT_UNSUPPORTED	EQU	0FFH

;------------------------------------------------------------------------------
; NextZXOS / +3DOS Call IDs
;------------------------------------------------------------------------------
DOS_OPEN		EQU	0106H
DOS_CLOSE		EQU	0109H
DOS_READ		EQU	0112H
DOS_WRITE		EQU	0115H
DOS_CATALOG		EQU	011EH
IDE_GET_LFN		EQU	01B7H

VFS_FLAG_LFN		EQU	01H
CAT_LFN_STRIDE		EQU	24		; 23 visible chars + NUL
CAT_LFN_TMP_OFF		EQU	640		; LFN tmp in ACTIVE_LINE_BUF
CAT_BATCH_SIZE		EQU	32
CAT_BUF_ENTRIES		EQU	CAT_BATCH_SIZE + 1	; 33 entries (429 bytes)

;------------------------------------------------------------------------------
; Action 0: Main Execution / Info
;------------------------------------------------------------------------------
DO_RUN:
	CALL	SAVE_HOST_API
	JP	SHOW_ABOUT_MODAL

;------------------------------------------------------------------------------
; Action 1: About Screen
;------------------------------------------------------------------------------
DO_ABOUT:
	CALL	SAVE_HOST_API
	JP	SHOW_ABOUT_MODAL

;------------------------------------------------------------------------------
; Action 2: Ping Routine (ENTRY+6) - Verify Far RAM execution and return
; Inputs:
;   A = ping token (e.g. 0x55)
; Outputs:
;   A = pong token (~A, e.g. 0xAA)
;   BC = Plugin ABI Version (0117H for v1.1.7)
;   Carry = 0 (Success)
;------------------------------------------------------------------------------
DO_PING:
DO_CONFIG:
	CPL				; Invert A: pong = ~ping
	LD	BC,0117H		; BC = Plugin ABI Version v1.1.7
	OR	A			; Clear Carry flag
	RET

;------------------------------------------------------------------------------
; SAVE_HOST_API: Resolve and validate host API pointer from IX or IY
;------------------------------------------------------------------------------
SAVE_HOST_API:
	PUSH	DE
	LD	A,(IX+0)
	CP	'S'
	JR	NZ,SHA_TRY_IY
	LD	A,(IX+1)
	CP	'E'
	JR	Z,SHA_GOT_IX
SHA_TRY_IY:
	PUSH	IY
	POP	IX
	LD	A,(IX+0)
	CP	'S'
	JR	NZ,SHA_ERR
	LD	A,(IX+1)
	CP	'E'
	JR	NZ,SHA_ERR
SHA_GOT_IX:
	; Verify Host API Version >= 0115H (for USERF gate at +82)
	LD	L,(IX+2)
	LD	H,(IX+3)
	LD	DE,0115H
	AND	A
	SBC	HL,DE
	JR	C,SHA_ERR
	LD	(HOST_API_PTR),IX
	POP	DE
	OR	A			; Clear Carry (Success)
	RET
SHA_ERR:
	POP	DE
	SCF				; Carry = 1 (Host ABI incompatible)
	RET

;------------------------------------------------------------------------------
; SHOW_ABOUT_MODAL: Display informative modal banner for NEXTFS plugin
;------------------------------------------------------------------------------
SHOW_ABOUT_MODAL:
	LD	HL,(HOST_API_PTR)
	LD	DE,27			; Offset to CALL_PRINT_STR
	ADD	HL,DE
	LD	DE,STR_ABOUT_MSG
	CALL	CALL_INDIRECT_HL
	LD	HL,(HOST_API_PTR)
	LD	DE,30			; Offset to CALL_GET_KEY
	ADD	HL,DE
	CALL	CALL_INDIRECT_HL
	XOR	A			; Return clean (no doc modification)
	RET

CALL_INDIRECT_HL:
	JP	(HL)

STR_ABOUT_MSG:
	DB	13,10
	DB	"+--------------------------------------------------+",13,10
	DB	"|      NEXTFS.PRL - NextZXOS Host VFS Driver       |",13,10
	DB	"+--------------------------------------------------+",13,10
	DB	"| Version: "
	INCLUDE	"ver_gen/ver_nextfs.inc"
	DB	" ("
	INCLUDE	"ver_gen/date_nextfs.inc"
	DB	")                     |",13,10
	DB	"| Transparent access to NextZXOS native host       |",13,10
	DB	"| drives (FAT32 SD card C:, RAM disk M:, etc.)     |",13,10
	DB	"| for SE_NEXT.COM without CP/M BDOS errors.        |",13,10
	DB	"| Uses NextCPM BIOS USERF (Func 30) call gate.     |",13,10
	DB	"+--------------------------------------------------+",13,10
	DB	"Press any key to return...",13,10,0

;------------------------------------------------------------------------------
; Action 3: Headless VFS Dispatcher (ENTRY+9)
; Inputs:
;   DE = Pointer to VFS_REQ_PKT in Upper Common RAM (> 0x8000)
;   IX / IY = Host API Table Pointer
; Outputs:
;   Carry = 0 on success, Carry = 1 on error
;   (DE+2) = VFS_REQ_STATUS
;------------------------------------------------------------------------------
DO_VFS:
	LD	(SAVED_SP),SP
	LD	(REQ_PKT_PTR),DE
	CALL	SAVE_HOST_API
	JR	C,DO_VFS_ABI_ERR

	; Read command opcode at (DE+0)
	LD	DE,(REQ_PKT_PTR)
	LD	A,(DE)

	CP	VFS_CMD_PROBE_MOUNT
	JP	Z,VFS_PROBE_MOUNT

	CP	VFS_CMD_LIST_DIR
	JP	Z,VFS_LIST_DIR

	CP	VFS_CMD_LOAD_FILE
	JP	Z,VFS_LOAD_FILE

	CP	VFS_CMD_SAVE_FILE
	JP	Z,VFS_SAVE_FILE

	CP	VFS_CMD_SAVE_RANGE
	JP	Z,VFS_SAVE_RANGE

	CP	VFS_CMD_OPEN_FILE
	JP	Z,VFS_OPEN_FILE

	CP	VFS_CMD_READ_CHUNK
	JP	Z,VFS_READ_CHUNK

	CP	VFS_CMD_CLOSE_FILE
	JP	Z,VFS_CLOSE_FILE

	CP	VFS_CMD_GET_DEF_UNIT
	JP	Z,VFS_GET_DEF_UNIT

	CP	VFS_CMD_SET_DEF_UNIT
	JP	Z,VFS_SET_DEF_UNIT

	CP	VFS_CMD_PING
	JP	Z,VFS_PING

	; Unsupported opcode
	LD	A,VFS_STAT_UNSUPPORTED
	JP	VFS_SET_STATUS_ERR

DO_VFS_ABI_ERR:
	LD	A,VFS_STAT_UNSUPPORTED
	JP	VFS_SET_STATUS_ERR

;------------------------------------------------------------------------------
; VFS_PROBE_MOUNT: Verify filesystem availability
;------------------------------------------------------------------------------
VFS_PROBE_MOUNT:
	XOR	A
	JP	VFS_SET_STATUS_OK

;------------------------------------------------------------------------------
; VFS_GET_DEF_UNIT: Query default drive unit
;------------------------------------------------------------------------------
VFS_GET_DEF_UNIT:
	LD	HL,(REQ_PKT_PTR)
	INC	HL			; +1: VFS_REQ_UNIT
	LD	A,(DEF_DRV_UNIT)
	LD	(HL),A
	XOR	A
	JP	VFS_SET_STATUS_OK

;------------------------------------------------------------------------------
; VFS_SET_DEF_UNIT: Set default drive unit
;------------------------------------------------------------------------------
VFS_SET_DEF_UNIT:
	LD	HL,(REQ_PKT_PTR)
	INC	HL			; +1: VFS_REQ_UNIT
	LD	A,(HL)
	LD	(DEF_DRV_UNIT),A
	XOR	A
	JP	VFS_SET_STATUS_OK

;------------------------------------------------------------------------------
; VFS_PING: Verify Headless VFS execution in Far RAM (VFS_CMD_PING = 11)
; Inputs:
;   req->count = ping input token (e.g. 0xAA55)
; Outputs:
;   req->count = pong output token (e.g. 0x55AA)
;   req->status = VFS_STAT_OK (0)
;   Carry = 0 (Success)
;------------------------------------------------------------------------------
VFS_PING:
	LD	HL,(REQ_PKT_PTR)
	LD	DE,10			; +10: req->count
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = input token
	LD	A,D
	OR	E
	JR	NZ,VP_INVERT		; Non-zero -> invert token
	; Zero input token: return Plugin ABI Version (0117H)
	LD	(HL),01H
	DEC	HL
	LD	(HL),17H
	JR	VP_DONE
VP_INVERT:
	LD	A,E
	CPL
	LD	E,A
	LD	A,D
	CPL
	LD	D,A
	LD	(HL),D
	DEC	HL
	LD	(HL),E
VP_DONE:
	LD	BC,0117H		; BC = Plugin ABI Version (v1.1.7)
	XOR	A
	JP	VFS_SET_STATUS_OK

;------------------------------------------------------------------------------
; VFS Status Return Helpers
;------------------------------------------------------------------------------
VFS_SET_STATUS_OK:
	PUSH	AF
	LD	A,'O'
	POP	AF
	LD	HL,(REQ_PKT_PTR)
	INC	HL
	INC	HL			; +2: VFS_REQ_STATUS
	LD	(HL),0
	OR	A			; Carry = 0 (Success)
	RET

VFS_SET_STATUS_ERR:
	PUSH	BC
	LD	B,A
	LD	A,'E'
	LD	A,B
	POP	BC
	LD	HL,(REQ_PKT_PTR)
	INC	HL
	INC	HL			; +2: VFS_REQ_STATUS
	LD	(HL),A
	SCF				; Carry = 1 (Error)
	RET

;------------------------------------------------------------------------------
; CALL_USERF_GATE: Call NextCPM BIOS USERF via host trampoline at HOST_API+82
; Inputs:
;   IY = Call ID (e.g. DOS_OPEN, DOS_READ, DOS_CATALOG, etc.)
;   Registers prepared for inter-mode call (AF, BC, DE, HL)
; Outputs:
;   Results returned from NextZXOS / BIOS
; Preserves:
;   All input registers passed through cleanly to NextZXOS
;------------------------------------------------------------------------------
CALL_USERF_GATE:
	PUSH	DE			; Preserve DE
	PUSH	HL			; Preserve HL
	LD	HL,(HOST_API_PTR)
	LD	DE,82			; Offset to JP TRAMP_NEXTCPM_USERF
	ADD	HL,DE			; HL = target address
	POP	DE			; DE = original HL
	EX	(SP),HL			; (SP) = target, HL = original DE
	EX	DE,HL			; DE = original DE, HL = original HL
	RET				; Jump to trampoline with registers OK

;------------------------------------------------------------------------------
; NORMALIZE_DRV_UNIT: Extract 0-based drive index (0..15 for A..P)
; Inputs:
;   A = Unit from request packet (0..15 or 'A'..'P' or 'a'..'p' or 0xFF)
; Outputs:
;   A = 0-based drive index (0=A..15=P)
;------------------------------------------------------------------------------
NORMALIZE_DRV_UNIT:
	CP	'a'
	JR	C,NDU_NOT_LOWER
	CP	'p'+1
	JR	NC,NDU_NOT_LOWER
	SUB	'a'
	RET
NDU_NOT_LOWER:
	CP	'A'
	JR	C,NDU_NOT_UPPER
	CP	'P'+1
	JR	NC,NDU_NOT_UPPER
	SUB	'A'
	RET
NDU_NOT_UPPER:
	CP	16
	RET	C			; Already 0..15
	LD	A,(DEF_DRV_UNIT)	; Fall back to default
	RET

;------------------------------------------------------------------------------
; PREPARE_PATH: Format filespec into Upper Memory buffer (ACTIVE_LINE_BUF)
; Inputs:
;   req->path, req->unit
; Outputs:
;   HL = Pointer to null-terminated filespec in Upper Memory
;------------------------------------------------------------------------------
PREPARE_PATH:
	LD	HL,(REQ_PKT_PTR)
	INC	HL			; +1: unit
	LD	A,(HL)
	CALL	NORMALIZE_DRV_UNIT
	ADD	A,'A'
	LD	C,A			; C = Drive letter 'A'..'P'

	; Retrieve req->path at +4
	INC	HL
	INC	HL
	INC	HL			; +4: req->path pointer
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = Path string pointer

	; Destination: ACTIVE_LINE_BUF via HOST_API+4
	LD	HL,(HOST_API_PTR)
	INC	HL
	INC	HL
	INC	HL
	INC	HL			; +4: Pointer to ACTIVE_LINE_BUF
	LD	A,(HL)
	INC	HL
	LD	H,(HL)
	LD	L,A			; HL = ACTIVE_LINE_BUF
	PUSH	HL			; Save start of destination

	; Check if path already starts with drive letter and colon
	LD	A,(DE)
	OR	A
	JR	Z,PP_EMPTY
	INC	DE
	LD	A,(DE)
	DEC	DE
	CP	':'
	JR	NZ,PP_NEEDS_DRIVE

	; Path already has drive prefix (e.g. "C:FOO.TXT" or "C:/FOO.TXT")
PP_COPY_EXISTING:
	LD	A,(DE)			; Drive letter
	LD	(HL),A
	INC	DE
	INC	HL
	LD	A,(DE)			; Colon
	LD	(HL),A
	INC	DE
	INC	HL
	LD	A,(DE)
	CP	'/'
	JR	Z,PP_COPY_REST
	CP	'\\'
	JR	Z,PP_COPY_REST
	LD	(HL),'/'		; Ensure leading slash after drive colon
	INC	HL
	JR	PP_COPY_REST

PP_NEEDS_DRIVE:
	LD	(HL),C			; Drive letter
	INC	HL
	LD	(HL),':'		; Colon
	INC	HL
	LD	A,(DE)
	CP	'/'
	JR	Z,PP_COPY_REST
	CP	'\\'
	JR	Z,PP_COPY_REST
	LD	(HL),'/'		; Prepend '/' if missing
	INC	HL

PP_COPY_REST:
	LD	A,(DE)
	OR	A
	JR	Z,PP_DONE
	LD	(HL),A
	INC	DE
	INC	HL
	JR	PP_COPY_REST

PP_DONE:
	LD	(HL),0FFH
	INC	HL
	LD	(HL),0
	DEC	HL
	POP	HL
	RET

PP_EMPTY:
	; Empty path -> "C:/"
	LD	(HL),C
	INC	HL
	LD	(HL),':'
	INC	HL
	LD	(HL),'/'
	INC	HL
	LD	(HL),0FFH
	INC	HL
	LD	(HL),0
	DEC	HL
	POP	HL
	RET

;------------------------------------------------------------------------------
; VFS_LIST_DIR: Enumerate directory records into 13-byte VFS entries
; Inputs:
;   req->path, req->unit, req->buffer, req->buffer_size
; Outputs:
;   req->count = Number of entries; req->status = VFS_STAT_OK / NOT_FOUND
;------------------------------------------------------------------------------
VFS_LIST_DIR:
	; Format target drive index
	LD	HL,(REQ_PKT_PTR)
	INC	HL			; +1: unit
	LD	A,(HL)
	CALL	NORMALIZE_DRV_UNIT
	LD	(CAT_DRV_IDX),A

	; Read VFS_REQ_FLAGS at +3 (bit 0 = VFS_FLAG_LFN)
	INC	HL
	INC	HL			; +3: req->flags
	LD	A,(HL)
	AND	VFS_FLAG_LFN
	LD	(CAT_LFN_ENABLED),A

	; Read buffer pointer at +6
	INC	HL
	INC	HL
	INC	HL			; +6: req->buffer
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = Output buffer (DIR_NAMES_BUF)
	LD	(CAT_OUT_PTR),DE

	; Read buffer_size at +8
	INC	HL			; +8: req->buffer_size
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = Buffer capacity
	LD	A,D
	OR	A
	JR	Z,VLD_USE_DEF_MAX
	LD	A,255
	JR	VLD_GOT_MAX
VLD_USE_DEF_MAX:
	LD	A,E
	OR	A
	JR	NZ,VLD_GOT_MAX
	LD	A,255
VLD_GOT_MAX:
	LD	(CAT_MAX_ENTRIES),A

	; Read parallel LFN buffer pointer at +12 (VFS_REQ_START_LINE)
	LD	A,(CAT_LFN_ENABLED)
	OR	A
	JR	Z,VLD_NO_LFN_PTR
	LD	HL,(REQ_PKT_PTR)
	LD	DE,12
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	LD	(CAT_LFN_OUT_PTR),DE
VLD_NO_LFN_PTR:
	XOR	A
	LD	(CAT_CUR_COUNT),A
	LD	(CAT_HAS_WILDCARD),A

	; Check if path represents subdirectory to synthesize ".." entry
	LD	HL,(REQ_PKT_PTR)
	LD	DE,4
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = req->path
	LD	A,(DE)
	OR	A
	JR	Z,VLD_START_CAT
	CP	'/'
	JR	NZ,VLD_SYNTH_PARENT
	INC	DE
	LD	A,(DE)
	OR	A
	JR	Z,VLD_START_CAT

VLD_SYNTH_PARENT:
	; Emit "..      /   \0" into output buffer
	LD	HL,STR_PARENT_DIR_REC
	LD	DE,(CAT_OUT_PTR)
	LD	BC,13
	LDIR
	LD	(CAT_OUT_PTR),DE
	LD	A,(CAT_LFN_ENABLED)
	OR	A
	JR	Z,VLD_SP_DONE
	; Emit "../\0" into parallel 24-byte LFN display slot
	LD	HL,(CAT_LFN_OUT_PTR)
	LD	(HL),'.'
	INC	HL
	LD	(HL),'.'
	INC	HL
	LD	(HL),'/'
	INC	HL
	LD	(HL),0
	LD	HL,(CAT_LFN_OUT_PTR)
	LD	DE,CAT_LFN_STRIDE
	ADD	HL,DE
	LD	(CAT_LFN_OUT_PTR),HL
VLD_SP_DONE:
	LD	A,1
	LD	(CAT_CUR_COUNT),A

VLD_START_CAT:
	; Staging buffer for catalog entries in Upper Memory: ACTIVE_LINE_BUF
	LD	HL,(HOST_API_PTR)
	LD	DE,4
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = ACTIVE_LINE_BUF
	LD	(CAT_BUF_PTR),DE

	; Initialize entire catalog buffer (512 bytes) with zeroes
	LD	HL,(CAT_BUF_PTR)
	LD	E,L
	LD	D,H
	INC	DE
	LD	BC,511
	LD	(HL),0
	LDIR

	; Set CAT_FILESPEC_PTR to CAT_BUF_PTR + 512, LFN tmp at +640
	LD	HL,(CAT_BUF_PTR)
	LD	DE,CAT_LFN_TMP_OFF
	ADD	HL,DE
	LD	(CAT_LFN_TMP_PTR),HL
	LD	HL,(CAT_BUF_PTR)
	LD	DE,512
	ADD	HL,DE
	LD	(CAT_FILESPEC_PTR),HL

	; Construct filespec at CAT_FILESPEC_PTR: "<Drive>:<path>/*.*"
	EX	DE,HL			; DE = destination in Upper Memory
	LD	A,(CAT_DRV_IDX)
	ADD	A,'A'
	LD	(DE),A
	INC	DE
	LD	A,':'
	LD	(DE),A
	INC	DE

	; Read req->path pointer from REQ_PKT_PTR + 4
	LD	HL,(REQ_PKT_PTR)
	INC	HL
	INC	HL
	INC	HL
	INC	HL			; HL = &req->path
	LD	A,(HL)
	INC	HL
	LD	H,(HL)
	LD	L,A			; HL = req->path

	; Skip drive prefix if present in req->path (e.g. "C:")
	LD	A,(HL)
	OR	A
	JR	Z,VLD_FMT_EMPTY_PATH
	INC	HL
	LD	A,(HL)
	DEC	HL
	CP	':'
	JR	NZ,VLD_FMT_CHECK_SLASH
	INC	HL
	INC	HL			; Skip "<Drive>:"

VLD_FMT_CHECK_SLASH:
	; Ensure path starts with '/'
	LD	A,(HL)
	OR	A
	JR	Z,VLD_FMT_EMPTY_PATH
	CP	'/'
	JR	Z,VLD_FMT_COPY_PATH
	CP	'\\'
	JR	Z,VLD_FMT_COPY_PATH
	LD	A,'/'
	LD	(DE),A
	INC	DE

VLD_FMT_COPY_PATH:
	LD	A,(HL)
	OR	A
	JR	Z,VLD_FMT_PATH_DONE
	CP	' '
	JR	Z,VLD_FMT_PATH_DONE
	CP	'*'
	JR	Z,VLD_HAS_WILDCARD
	CP	'?'
	JR	NZ,VLD_NOT_WILDCARD
VLD_HAS_WILDCARD:
	PUSH	AF
	LD	A,1
	LD	(CAT_HAS_WILDCARD),A
	POP	AF
VLD_NOT_WILDCARD:
	LD	(DE),A
	INC	HL
	INC	DE
	JR	VLD_FMT_COPY_PATH

VLD_FMT_EMPTY_PATH:
	LD	A,'/'
	LD	(DE),A
	INC	DE

VLD_FMT_PATH_DONE:
	; Check if path already contained a wildcard pattern
	LD	A,(CAT_HAS_WILDCARD)
	OR	A
	JR	NZ,VLD_FMT_WILDCARD_DONE

	; No wildcard: ensure trailing '/' and append "*.*"
	DEC	DE
	LD	A,(DE)
	INC	DE
	CP	'/'
	JR	Z,VLD_FMT_APPEND_STAR
	LD	A,'/'
	LD	(DE),A
	INC	DE

VLD_FMT_APPEND_STAR:
	; Append "*.*"
	LD	A,'*'
	LD	(DE),A
	INC	DE
	LD	A,'.'
	LD	(DE),A
	INC	DE
	LD	A,'*'
	LD	(DE),A
	INC	DE

VLD_FMT_WILDCARD_DONE:
	LD	A,0FFH
	LD	(DE),A			; 0xFF-terminate filespec for NextZXOS

VLD_REQ_BATCH:
	; Set up DOS_CATALOG ($011E) parameters:
	;   DE = Pointer to catalog buffer (Entry 0 at CAT_BUF_PTR)
	;   HL = Pointer to filespec string (CAT_FILESPEC_PTR)
	;   B  = CAT_BUF_ENTRIES (33 entries: Entry 0 parameter + 32 entries)
	;   C  = Search flags (bit 0=sys, bit 1=LFN flag, bit 2=dirs -> 7)
	;   IY = DOS_CATALOG ($011E)
	LD	DE,(CAT_BUF_PTR)
	LD	HL,(CAT_FILESPEC_PTR)
	LD	C,7
	LD	B,CAT_BUF_ENTRIES
	LD	IY,DOS_CATALOG
	CALL	CALL_USERF_GATE
	JP	NC,VLD_CHECK_EMPTY
	LD	(CAT_DIR_HANDLE),HL	; Save directory handle for IDE_GET_LFN

VLD_PROCESS_BATCH:
	; DOS_CATALOG returns Carry=1 on success.
	; B = completed entries in buffer including Entry 0 (1..CAT_BUF_ENTRIES)
	LD	A,B
	CP	2
	JP	C,VLD_FINISH
	DEC	A			; New entries = B - 1 (1..32)
	LD	B,A
	LD	(CAT_BATCH_COUNT),A

	; Returned catalog entries start at Entry 1 (CAT_BUF_PTR + 13)
	LD	HL,(CAT_BUF_PTR)
	LD	DE,13
	ADD	HL,DE			; HL = First returned entry

VLD_ENTRY_LOOP:
	; Check if maximum entries reached
	LD	A,(CAT_CUR_COUNT)
	LD	C,A
	LD	A,(CAT_MAX_ENTRIES)
	CP	C
	JP	Z,VLD_FINISH

	; Inspect entry at HL (13 bytes: 8 name + 3 ext + attributes)
	LD	A,(HL)
	OR	A
	JP	Z,VLD_FINISH		; 0x00 indicates end of catalog entries
	CP	0E5H
	JR	Z,VLD_SKIP_ENTRY
	CP	'.'
	JR	Z,VLD_SKIP_ENTRY
	CP	' '
	JR	Z,VLD_SKIP_ENTRY

	; Check if directory:
	;   NextZXOS: bit 7 of char 7 (HL + 7) is AM_DIR
	PUSH	BC
	PUSH	HL
	LD	DE,7
	ADD	HL,DE			; HL = entry + 7
	BIT	7,(HL)			; NextZXOS AM_DIR
	JR	NZ,VLD_IS_DIR

	; File: separator '.'
	LD	A,'.'
	JR	VLD_SET_SEP

VLD_IS_DIR:
	; Directory: separator '/'
	LD	A,'/'

VLD_SET_SEP:
	LD	(CAT_DIR_SEP),A
	POP	HL			; HL = start of entry (byte 0)
	PUSH	HL

	LD	DE,(CAT_OUT_PTR)

	; Copy 8 bytes filename, stripping high attribute bits (RES 7, A)
	LD	B,8
VLD_CP_NAME:
	LD	A,(HL)
	RES	7,A			; Strip directory bit on byte 7
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	VLD_CP_NAME

	; Emit directory/file separator
	LD	A,(CAT_DIR_SEP)
	LD	(DE),A
	INC	DE

	; Copy 3 bytes extension, stripping high attribute bits
	LD	B,3
VLD_CP_EXT_LOOP:
	LD	A,(HL)
	RES	7,A			; Strip +3DOS read-only/system bits
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	VLD_CP_EXT_LOOP

	; Null-terminate 13-byte record
	XOR	A
	LD	(DE),A
	INC	DE
	LD	(CAT_OUT_PTR),DE

	; Populate parallel 24-byte LFN display slot when requested
	LD	A,(CAT_LFN_ENABLED)
	OR	A
	JR	Z,VLD_NO_LFN_SLOT
	POP	HL			; HL = raw 13-byte catalog entry
	PUSH	HL
	CALL	VLD_EMIT_LFN
VLD_NO_LFN_SLOT:

	; Increment count
	LD	HL,CAT_CUR_COUNT
	INC	(HL)

	POP	HL			; HL = start of entry (byte 0)
	POP	BC			; BC = loop counter

VLD_SKIP_ENTRY:
	LD	DE,13
	ADD	HL,DE			; Next catalog entry
	DEC	B
	JP	NZ,VLD_ENTRY_LOOP

VLD_BATCH_DONE:
	; If fewer than CAT_BATCH_SIZE entries returned, end reached
	LD	A,(CAT_BATCH_COUNT)
	CP	CAT_BATCH_SIZE
	JR	NZ,VLD_FINISH

	; Batch was full (CAT_BATCH_SIZE entries returned).
	; Copy Entry 32 (at offset CAT_BATCH_SIZE * 13 = 416) into Entry 0
	LD	HL,(CAT_BUF_PTR)
	LD	DE,416			; CAT_BATCH_SIZE * 13
	ADD	HL,DE			; HL = Last returned entry (Entry 32)
	LD	DE,(CAT_BUF_PTR)	; DE = Entry 0
	LD	BC,13
	LDIR

	; Check if maximum entries reached
	LD	A,(CAT_CUR_COUNT)
	LD	C,A
	LD	A,(CAT_MAX_ENTRIES)
	CP	C
	JR	Z,VLD_FINISH

	; Request next batch from NextZXOS
	JP	VLD_REQ_BATCH

VLD_FINISH:
	; Store total count into req->count at +10
	LD	HL,(REQ_PKT_PTR)
	LD	DE,10
	ADD	HL,DE
	LD	A,(CAT_CUR_COUNT)
	LD	(HL),A
	INC	HL
	LD	(HL),0
	XOR	A
	JP	VFS_SET_STATUS_OK

VLD_CHECK_EMPTY:
	LD	A,(CAT_CUR_COUNT)
	OR	A
	JR	NZ,VLD_FINISH
	; Return empty directory with success
	XOR	A
	JR	VLD_FINISH

STR_PARENT_DIR_REC:
	DB	"..      /   ",0

;------------------------------------------------------------------------------
; VLD_EMIT_LFN: Populate 24-byte display name slot for current catalog entry
; Inputs:
;   HL = Pointer to raw 13-byte entry inside CAT_BUF_PTR
;   CAT_DIR_SEP = '/' for directory, '.' for file
;   CAT_OUT_PTR = Points 13 bytes past the just-emitted 8.3 record
; Outputs:
;   24-byte null-terminated display name written at CAT_LFN_OUT_PTR;
;   CAT_LFN_OUT_PTR advanced by CAT_LFN_STRIDE (24).
; Preserves:
;   IX
;------------------------------------------------------------------------------
VLD_EMIT_LFN:
	; Check bit 7 of byte 6 (NextZXOS LFN availability flag from C=7)
	PUSH	HL
	LD	DE,6
	ADD	HL,DE
	BIT	7,(HL)
	POP	HL			; HL = raw 13-byte entry ptr
	JR	Z,VEL_FALLBACK_83

	; Query IDE_GET_LFN ($01B7) via USERF C=1
	PUSH	IX
	EX	DE,HL			; DE = raw 13-byte entry in CAT_BUF_PTR
	LD	HL,(CAT_FILESPEC_PTR)	; HL = filespec used in DOS_CATALOG
	LD	BC,(CAT_LFN_TMP_PTR)	; BC = 261-byte LFN destination
	LD	IX,(CAT_DIR_HANDLE)	; IX = directory handle from HL
	LD	IY,IDE_GET_LFN
	CALL	CALL_USERF_GATE
	POP	IX
	JR	NC,VEL_FALLBACK_83

	; Measure $FF-terminated LFN length (capped at 24 -> >23 triggers trunc)
	LD	HL,(CAT_LFN_TMP_PTR)
	LD	B,0
VEL_LEN_LOOP:
	LD	A,(HL)
	CP	0FFH
	JR	Z,VEL_LEN_DONE
	OR	A
	JR	Z,VEL_LEN_DONE
	INC	HL
	INC	B
	LD	A,B
	CP	24
	JR	C,VEL_LEN_LOOP
VEL_LEN_DONE:
	LD	A,B
	OR	A
	JR	Z,VEL_FALLBACK_83

	; Determine visible char budget C (23 for files, 22 for dirs + '/')
	LD	C,23
	LD	A,(CAT_DIR_SEP)
	CP	'/'
	JR	NZ,VEL_BUDGET_OK
	LD	C,22
VEL_BUDGET_OK:
	LD	HL,(CAT_LFN_TMP_PTR)
	LD	DE,(CAT_LFN_OUT_PTR)
	LD	A,C
	CP	B			; Carry set if B > C (needs truncation)
	JR	C,VEL_TRUNC_COPY

	; Fits cleanly without truncation: copy B chars
	CALL	VEL_COPY_SANITIZED
	JR	VEL_APPEND_DIR_TERM

VEL_TRUNC_COPY:
	; Exceeds budget: copy (C - 2) chars then ".."
	LD	A,C
	SUB	2
	LD	B,A
	CALL	VEL_COPY_SANITIZED
	LD	A,'.'
	LD	(DE),A
	INC	DE
	LD	(DE),A
	INC	DE

VEL_APPEND_DIR_TERM:
	LD	A,(CAT_DIR_SEP)
	CP	'/'
	JR	NZ,VEL_TERM_ONLY
	LD	(DE),A
	INC	DE
VEL_TERM_ONLY:
	XOR	A
	LD	(DE),A
	JR	VEL_ADVANCE_PTR

; Copy B bytes from HL to DE, replacing non-printable bytes with '?'
VEL_COPY_SANITIZED:
	LD	A,(HL)
	CP	20H
	JR	C,VEL_CS_BAD
	CP	7FH
	JR	C,VEL_CS_OK
VEL_CS_BAD:
	LD	A,'?'
VEL_CS_OK:
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	VEL_COPY_SANITIZED
	RET

VEL_FALLBACK_83:
	; Format clean 8.3 string from the just-emitted record (CAT_OUT_PTR-13)
	LD	HL,(CAT_OUT_PTR)
	LD	DE,13
	OR	A
	SBC	HL,DE			; HL = 13-byte 8.3 record
	LD	DE,(CAT_LFN_OUT_PTR)
	LD	B,8
VEL_F83_NAME:
	LD	A,(HL)
	CP	' '
	JR	Z,VEL_F83_NSP
	LD	(DE),A
	INC	DE
VEL_F83_NSP:
	INC	HL
	DJNZ	VEL_F83_NAME

	; Byte 8 is '/' (dir) or '.' (file)
	LD	A,(HL)
	CP	'/'
	JR	NZ,VEL_F83_EXT
	LD	(DE),A
	INC	DE
	JR	VEL_F83_DONE

VEL_F83_EXT:
	INC	HL			; Skip '.'
	LD	A,(HL)
	CP	' '
	JR	Z,VEL_F83_DONE
	LD	A,'.'
	LD	(DE),A
	INC	DE
	LD	B,3
VEL_F83_ELOOP:
	LD	A,(HL)
	CP	' '
	JR	Z,VEL_F83_ESP
	LD	(DE),A
	INC	DE
VEL_F83_ESP:
	INC	HL
	DJNZ	VEL_F83_ELOOP

VEL_F83_DONE:
	XOR	A
	LD	(DE),A

VEL_ADVANCE_PTR:
	LD	HL,(CAT_LFN_OUT_PTR)
	LD	DE,CAT_LFN_STRIDE
	ADD	HL,DE
	LD	(CAT_LFN_OUT_PTR),HL
	RET

;------------------------------------------------------------------------------
; VFS_LOAD_FILE: Load NextZXOS file into host editor document
; Inputs:
;   req->path, req->unit
; Outputs:
;   req->count = lines loaded; req->status = VFS_STAT_OK / NOT_FOUND
;------------------------------------------------------------------------------
VFS_LOAD_FILE:
	CALL	PREPARE_PATH		; HL = Filespec in Upper Memory
	LD	DE,0002H		; Open existing raw (E=2)
	LD	BC,0001H		; File 0, mode read
	LD	IY,DOS_OPEN
	CALL	CALL_USERF_GATE
	JR	C,VLF_OPEN_OK

	; Failed to open file
	LD	HL,(REQ_PKT_PTR)
	LD	DE,10
	ADD	HL,DE
	LD	(HL),0
	INC	HL
	LD	(HL),0
	LD	A,VFS_STAT_NOT_FOUND
	JP	VFS_SET_STATUS_ERR

VLF_OPEN_OK:
	; Reset host document lines via CALL_CLEAR_DOCUMENT (HOST_API+49)
	LD	HL,(HOST_API_PTR)
	LD	DE,49
	ADD	HL,DE
	CALL	CALL_INDIRECT_HL

	LD	HL,0
	LD	(LOAD_LINE_NUM),HL
	LD	(LOAD_LINE_POS),HL

	; Staging buffers in Upper Memory:
	; Line accumulator: ACTIVE_LINE_BUF (HOST_API+4)
	; Chunk read buffer: ACTIVE_LINE_BUF + 512
	LD	HL,(HOST_API_PTR)
	LD	DE,4
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = ACTIVE_LINE_BUF
	LD	(LOAD_LINE_BUF),DE
	LD	HL,512
	ADD	HL,DE
	LD	(LOAD_CHUNK_BUF),HL

VLF_READ_LOOP:
	LD	HL,(LOAD_CHUNK_BUF)
	LD	DE,128			; Request 128 bytes
	LD	BC,0003H		; File 0, page 3
	LD	IY,DOS_READ
	CALL	CALL_USERF_GATE
	JR	NC,VLF_READ_PARTIAL	; Carry clear -> EOF or error
	LD	A,128			; Carry set -> all 128B read (DE undef)
	JR	VLF_HAVE_CHUNK

VLF_READ_PARTIAL:
	; Carry clear: check if EOF reached (NextZXOS error 0x19)
	CP	019H
	JR	NZ,VLF_READ_DONE	; Other error -> abort
	; On RC_EOF, DE = unread bytes remaining (0..128)
	LD	A,D
	OR	A
	JR	NZ,VLF_READ_DONE	; Defensive: DE >= 256 -> 0 bytes
	LD	A,128
	SUB	E
	JR	C,VLF_READ_DONE		; Defensive: E > 128 -> 0 bytes
	JR	Z,VLF_READ_DONE		; 0 bytes read -> EOF

VLF_HAVE_CHUNK:
	LD	(LOAD_CHUNK_BYTES),A	; Save chunk byte count
	LD	B,A			; B = Byte loop counter
	LD	HL,(LOAD_CHUNK_BUF)

VLF_BYTE_LOOP:
	LD	A,(HL)
	INC	HL
	CP	01AH			; CP/M EOF
	JR	Z,VLF_READ_DONE
	CP	13			; CR
	JR	Z,VLF_NEXT_BYTE
	CP	10			; LF
	JR	Z,VLF_COMMIT_LINE

	; Append character to line accumulator (max 511B before +512 chunk buf)
	PUSH	HL
	LD	HL,(LOAD_LINE_POS)
	LD	A,H
	CP	2
	JR	NC,VLF_SKIP_CHAR
	CP	1
	JR	NZ,VLF_POS_OK
	LD	A,L
	CP	0FFH
	JR	NC,VLF_SKIP_CHAR
VLF_POS_OK:
	LD	DE,(LOAD_LINE_BUF)
	ADD	HL,DE
	POP	DE			; DE = Source HL
	DEC	DE
	LD	A,(DE)
	INC	DE
	PUSH	DE			; Re-save source HL
	LD	(HL),A
	LD	HL,(LOAD_LINE_POS)
	INC	HL
	LD	(LOAD_LINE_POS),HL

VLF_SKIP_CHAR:
	POP	HL
	JR	VLF_NEXT_BYTE

VLF_COMMIT_LINE:
	; Commit current line to host editor
	PUSH	BC
	PUSH	HL
	LD	HL,(LOAD_LINE_POS)
	LD	DE,(LOAD_LINE_BUF)
	ADD	HL,DE
	LD	(HL),0			; Null-terminate line
	LD	BC,(LOAD_LINE_POS)	; BC = Length
	LD	HL,(LOAD_LINE_NUM)	; HL = Line number
	LD	DE,(LOAD_LINE_BUF)	; DE = Buffer
	CALL	COMMIT_LINE_HOST
	LD	HL,(LOAD_LINE_NUM)
	INC	HL
	LD	(LOAD_LINE_NUM),HL
	LD	HL,0
	LD	(LOAD_LINE_POS),HL
	POP	HL
	POP	BC

VLF_NEXT_BYTE:
	DJNZ	VLF_BYTE_LOOP

	; Check if last chunk was full (128 bytes)
	LD	A,(LOAD_CHUNK_BYTES)
	CP	128
	JP	Z,VLF_READ_LOOP		; Full chunk -> read more

VLF_READ_DONE:
	; Check if trailing line pending
	LD	HL,(LOAD_LINE_POS)
	LD	A,H
	OR	L
	JR	NZ,VLF_COMMIT_FINAL
	LD	HL,(LOAD_LINE_NUM)
	LD	A,H
	OR	L
	JR	NZ,VLF_CLOSE_FILE

VLF_COMMIT_FINAL:
	LD	HL,(LOAD_LINE_POS)
	LD	DE,(LOAD_LINE_BUF)
	ADD	HL,DE
	LD	(HL),0
	LD	BC,(LOAD_LINE_POS)
	LD	HL,(LOAD_LINE_NUM)
	LD	DE,(LOAD_LINE_BUF)
	CALL	COMMIT_LINE_HOST
	LD	HL,(LOAD_LINE_NUM)
	INC	HL
	LD	(LOAD_LINE_NUM),HL

VLF_CLOSE_FILE:
	LD	B,0
	LD	IY,DOS_CLOSE
	CALL	CALL_USERF_GATE

	; Set req->count = total lines loaded
	LD	HL,(REQ_PKT_PTR)
	LD	DE,10
	ADD	HL,DE
	LD	DE,(LOAD_LINE_NUM)
	LD	(HL),E
	INC	HL
	LD	(HL),D
	XOR	A
	JP	VFS_SET_STATUS_OK

;------------------------------------------------------------------------------
; COMMIT_LINE_HOST: Invoke TRAMP_COMMIT_LINE (HOST_API+21)
; Inputs:
;   HL = Line number, DE = Buffer pointer, BC = Line length
;------------------------------------------------------------------------------
COMMIT_LINE_HOST:
	PUSH	IX
	PUSH	IY
	LD	IX,(HOST_API_PTR)
	LD	IY,(HOST_API_PTR)
	PUSH	DE
	LD	DE,21
	ADD	IY,DE
	POP	DE
	CALL	CALL_INDIRECT_IY
	POP	IY
	POP	IX
	RET

CALL_INDIRECT_IY:
	JP	(IY)

;------------------------------------------------------------------------------
; VFS_SAVE_FILE: Save entire document
;------------------------------------------------------------------------------
VFS_SAVE_FILE:
	LD	HL,(REQ_PKT_PTR)
	LD	DE,12
	ADD	HL,DE
	LD	(HL),0
	INC	HL
	LD	(HL),0			; start_line = 0
	INC	HL
	LD	(HL),0FFH
	INC	HL
	LD	(HL),0FFH		; end_line = 0xFFFF
	JR	VFS_SAVE_RANGE

;------------------------------------------------------------------------------
; VFS_SAVE_RANGE: Export host editor line range to NextZXOS file
; Inputs:
;   req->path, req->unit, req->start_line, req->end_line
; Outputs:
;   req->count = lines written; req->status = VFS_STAT_OK / DISK_ERR
;------------------------------------------------------------------------------
VFS_SAVE_RANGE:
	CALL	PREPARE_PATH		; HL = Filespec in Upper Memory
	LD	DE,0204H		; Replace if exists, create if not
	LD	BC,0002H		; File 0, mode write
	LD	IY,DOS_OPEN
	CALL	CALL_USERF_GATE
	JR	C,VSR_OPEN_OK

	LD	A,VFS_STAT_DISK_ERR
	JP	VFS_SET_STATUS_ERR

VSR_OPEN_OK:
	; Query DOC_TOTAL_LINES via HOST_API+10
	LD	HL,(HOST_API_PTR)
	LD	DE,10
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = Pointer to DOC_TOTAL_LINES
	LD	A,(DE)
	LD	L,A
	INC	DE
	LD	A,(DE)
	LD	H,A			; HL = Total lines count
	LD	(SAVE_TOTAL_LINES),HL

	; Check if empty document
	LD	A,H
	OR	L
	JP	Z,VSR_CLOSE_FILE

	; Read start_line (+12) and end_line (+14)
	LD	HL,(REQ_PKT_PTR)
	LD	DE,12
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = start_line
	LD	(SAVE_CUR_LINE),DE

	INC	HL			; +14: end_line
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	LD	HL,(SAVE_TOTAL_LINES)
	DEC	HL			; HL = max line index
	; Clamp end_line to max line index
	PUSH	HL
	AND	A
	SBC	HL,DE
	POP	HL
	JR	NC,VSR_END_OK
	EX	DE,HL
VSR_END_OK:
	LD	(SAVE_END_LINE),DE

	LD	HL,0
	LD	(SAVE_WRITTEN_CNT),HL

VSR_LINE_LOOP:
	LD	HL,(SAVE_CUR_LINE)
	LD	DE,(SAVE_END_LINE)
	PUSH	HL
	AND	A
	SBC	HL,DE
	POP	HL
	JR	C,VSR_DO_LINE
	JR	Z,VSR_DO_LINE
	JR	VSR_CLOSE_FILE

VSR_DO_LINE:
	; Checkout line via TRAMP_CHECKOUT_LINE (HOST_API+18)
	PUSH	IX
	PUSH	IY
	LD	IX,(HOST_API_PTR)
	LD	IY,(HOST_API_PTR)
	LD	DE,18
	ADD	IY,DE
	; Returns BC = length, ACTIVE_LINE_BUF has text
	CALL	CALL_INDIRECT_IY
	POP	IY
	POP	IX

	; Write line text if length > 0
	LD	A,B
	OR	C
	JR	Z,VSR_WRITE_CRLF

	PUSH	BC
	; HL = ACTIVE_LINE_BUF via HOST_API+4
	LD	HL,(HOST_API_PTR)
	LD	DE,4
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	EX	DE,HL			; HL = ACTIVE_LINE_BUF
	POP	DE			; DE = Byte count (BC)
	LD	BC,0003H		; File 0, page 3
	LD	IY,DOS_WRITE
	CALL	CALL_USERF_GATE

VSR_WRITE_CRLF:
	; Write "\r\n" CRLF sequence (2 bytes)
	; Prepare CRLF in ACTIVE_LINE_BUF
	LD	HL,(HOST_API_PTR)
	LD	DE,4
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)
	EX	DE,HL
	LD	(HL),13
	INC	HL
	LD	(HL),10
	DEC	HL			; HL = Buffer with CRLF
	LD	DE,2			; 2 bytes
	LD	BC,0003H
	LD	IY,DOS_WRITE
	CALL	CALL_USERF_GATE

	LD	HL,(SAVE_WRITTEN_CNT)
	INC	HL
	LD	(SAVE_WRITTEN_CNT),HL

	LD	HL,(SAVE_CUR_LINE)
	INC	HL
	LD	(SAVE_CUR_LINE),HL
	JR	VSR_LINE_LOOP

VSR_CLOSE_FILE:
	LD	B,0
	LD	IY,DOS_CLOSE
	CALL	CALL_USERF_GATE

	; Set req->count = lines written
	LD	HL,(REQ_PKT_PTR)
	LD	DE,10
	ADD	HL,DE
	LD	DE,(SAVE_WRITTEN_CNT)
	LD	(HL),E
	INC	HL
	LD	(HL),D
	XOR	A
	JP	VFS_SET_STATUS_OK

;------------------------------------------------------------------------------
; VFS_OPEN_FILE: Open stream handle
;------------------------------------------------------------------------------
VFS_OPEN_FILE:
	LD	A,(STREAM_IS_OPEN)
	OR	A
	JR	Z,VOF_DO_OPEN
	; Close active stream first
	LD	B,0
	LD	IY,DOS_CLOSE
	CALL	CALL_USERF_GATE
	XOR	A
	LD	(STREAM_IS_OPEN),A

VOF_DO_OPEN:
	CALL	PREPARE_PATH
	LD	DE,0002H		; Open existing raw (E=2)
	LD	BC,0001H		; File 0, read
	LD	IY,DOS_OPEN
	CALL	CALL_USERF_GATE
	JR	C,VOF_OPEN_OK

	LD	A,VFS_STAT_NOT_FOUND
	JP	VFS_SET_STATUS_ERR

VOF_OPEN_OK:
	LD	A,1
	LD	(STREAM_IS_OPEN),A
	XOR	A
	JP	VFS_SET_STATUS_OK

;------------------------------------------------------------------------------
; VFS_READ_CHUNK: Read raw bytes from open stream
; Inputs:
;   req->buffer, req->buffer_size
; Outputs:
;   req->count = bytes read; req->status = VFS_STAT_OK / EOF / DISK_ERR
;------------------------------------------------------------------------------
VFS_READ_CHUNK:
	LD	A,(STREAM_IS_OPEN)
	OR	A
	JR	NZ,VRC_HAVE_STREAM

	LD	A,VFS_STAT_DISK_ERR
	JP	VFS_SET_STATUS_ERR

VRC_HAVE_STREAM:
	; Destination: req->buffer at +6
	LD	HL,(REQ_PKT_PTR)
	LD	DE,6
	ADD	HL,DE
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = req->buffer
	PUSH	DE			; Save buffer pointer

	; Capacity: req->buffer_size at +8
	INC	HL
	LD	E,(HL)
	INC	HL
	LD	D,(HL)			; DE = Requested byte count
	LD	(CHUNK_REQ_SIZE),DE

	POP	HL			; HL = Destination buffer
	LD	BC,0003H		; File 0, page 3
	LD	IY,DOS_READ
	CALL	CALL_USERF_GATE
	JR	NC,VRC_READ_PARTIAL
	; Carry set -> full CHUNK_REQ_SIZE bytes read (DE undefined)
	LD	HL,(CHUNK_REQ_SIZE)
	JR	VRC_STORE_COUNT

VRC_READ_PARTIAL:
	CP	019H			; NextZXOS RC_EOF (25)?
	JR	NZ,VRC_READ_ZERO
	; On RC_EOF, DE = unread bytes remaining
	LD	HL,(CHUNK_REQ_SIZE)
	AND	A
	SBC	HL,DE			; HL = Actual bytes read
	JR	NC,VRC_STORE_COUNT
VRC_READ_ZERO:
	LD	HL,0

VRC_STORE_COUNT:
	; Set req->count at +10
	PUSH	HL
	LD	HL,(REQ_PKT_PTR)
	LD	DE,10
	ADD	HL,DE
	POP	DE
	LD	(HL),E
	INC	HL
	LD	(HL),D

	; Check if 0 bytes read -> EOF
	LD	A,D
	OR	E
	JR	Z,VRC_EOF

	XOR	A
	JP	VFS_SET_STATUS_OK

VRC_EOF:
	LD	A,VFS_STAT_EOF
	JP	VFS_SET_STATUS_OK

;------------------------------------------------------------------------------
; VFS_CLOSE_FILE: Close stream handle
;------------------------------------------------------------------------------
VFS_CLOSE_FILE:
	LD	A,(STREAM_IS_OPEN)
	OR	A
	JR	Z,VCF_DONE
	XOR	A
	LD	(STREAM_IS_OPEN),A
	LD	B,0
	LD	IY,DOS_CLOSE
	CALL	CALL_USERF_GATE
VCF_DONE:
	XOR	A
	JP	VFS_SET_STATUS_OK

;------------------------------------------------------------------------------
; Internal State & Working Variables
;------------------------------------------------------------------------------
SAVED_SP:		DW	0
HOST_API_PTR:		DW	0
REQ_PKT_PTR:		DW	0
DEF_DRV_UNIT:		DB	2	; Default C: (unit 2)
STREAM_IS_OPEN:		DB	0
CHUNK_REQ_SIZE:		DW	0

CAT_DRV_IDX:		DB	0
CAT_OUT_PTR:		DW	0
CAT_MAX_ENTRIES:	DB	0
CAT_CUR_COUNT:		DB	0
CAT_BUF_PTR:		DW	0
CAT_BATCH_COUNT:	DB	0
CAT_DIR_SEP:		DB	0
CAT_FILESPEC_PTR:	DW	0
CAT_HAS_WILDCARD:	DB	0
CAT_LFN_ENABLED:	DB	0
CAT_LFN_OUT_PTR:	DW	0
CAT_LFN_TMP_PTR:	DW	0
CAT_DIR_HANDLE:		DW	0

LOAD_LINE_NUM:		DW	0
LOAD_LINE_POS:		DW	0
LOAD_LINE_BUF:		DW	0
LOAD_CHUNK_BUF:		DW	0
LOAD_CHUNK_BYTES:	DB	0

SAVE_TOTAL_LINES:	DW	0
SAVE_CUR_LINE:		DW	0
SAVE_END_LINE:		DW	0
SAVE_WRITTEN_CNT:	DW	0

;------------------------------------------------------------------------------
; End-of-Plugin Trailer Signature (to verify full, non-truncated loading)
;------------------------------------------------------------------------------
SIG_TAIL:		DB	"NEXTFS_TAIL_OK",0
