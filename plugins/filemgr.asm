;==============================================================================
; FILEMGR.ASM - Split-Pane Tree File Manager Plugin for SE.COM / SEC.COM
; Digital Research CP/M 3 Page-Relocatable (.PRL) Format - 16KB Far RAM Class
;
; Features (Phase 1 - CP/M 2.2 / 3.0):
;   - 80x24 two-pane (Tree | Files) and 120x40 three-pane (Tree | Files | Stats)
;   - Drive & User-Area tree pane (BDOS 24 Login Vector + active User Areas)
;   - Sortable (Name / Ext / Size), filterable (*.*), multi-tag file list
;   - Direct [E]dit into SE.COM via Host API +119 (TRAMP_OPEN_FILE_TARGET)
;   - Built-in [V]iew ASCII & 16-byte Hex+ASCII quick-viewer
;   - [C]opy, [M]ove, [R]ename, [D]elete (single or tagged batch)
;   - Strict 1-column sanitizer (PUTC_FM_CHAR) locking all vertical dividers
;
; Entry:
;   IX / IY = Pointer to PLUGIN_HOST_API vector (Upper Common RAM)
; Returns:
;   A = 3 (New file loaded via +119) or 0 (Clean exit), CY = 0
;==============================================================================

	ORG	0100H

;------------------------------------------------------------------------------
; Standard 3-Entry Plugin Jump Table
;------------------------------------------------------------------------------
ENTRY:
	JP	DO_FILEMGR_EXEC		; +0: Action 0 (Main Execution)
	JP	DO_FILEMGR_ABOUT	; +3: Action 1 (About Modal)
	SCF				; +6: Action 2 (Config - N/A)
	RET
	NOP

;------------------------------------------------------------------------------
; Host API Vector Offsets
;------------------------------------------------------------------------------
OFF_MAGIC		EQU	0
OFF_COLS		EQU	14
OFF_ROWS		EQU	16
OFF_PUTC		EQU	24
OFF_GET_KEY		EQU	30
OFF_CHECK_KEY		EQU	46
OFF_LOCATE_RC		EQU	52
OFF_HIDE_CURSOR		EQU	76
OFF_SHOW_CURSOR		EQU	79
OFF_NEXTCPM_USERF	EQU	82
OFF_BDOS		EQU	91
OFF_FAR_DMA		EQU	94
OFF_FAR_FCB		EQU	96
OFF_VFS_EXEC		EQU	101
OFF_OPEN_TARGET		EQU	119

;------------------------------------------------------------------------------
; Constants & Entry Record Layout
;------------------------------------------------------------------------------
MAX_TREE		EQU	32	; Up to 32 tree nodes (2B each)
MAX_FILES		EQU	128	; Up to 128 files/pane (2,304B x 2)
FENT_SIZE		EQU	18
FENT_FLAGS		EQU	11	; bit0=TAG, bit1=RO, bit2=SYS, bit3=DIR
FENT_IS_DIR		EQU	8
FENT_REC_LO		EQU	12	; 16-bit record count
FENT_KB_LO		EQU	14	; 16-bit KB size
FENT_LFN_IDX		EQU	16	; 0..107 LFN index (0FFH=none)
VFS_LFN_MAX		EQU	108	; Matches SE_NEXT DIR_LFN_MAX_ENTRIES
VFS_LFN_STRIDE		EQU	24	; 23 visible chars + NUL

;==============================================================================
; Action 0: Main Execution
;==============================================================================
DO_FILEMGR_EXEC:
	CALL	INIT_HOST_API
	JP	C,FM_INIT_ERR

	; Save caller CP/M drive & user area and redirect DMA to FAR_BDOS_DMA
	CALL	GET_FAR_PTRS
	LD	DE,(FAR_DMA_PTR)
	LD	C,26			; BDOS Set DMA Address (Common RAM)
	CALL	HOST_BDOS
	LD	C,25			; BDOS Get Current Disk
	CALL	HOST_BDOS
	LD	(ORIG_DRIVE),A
	LD	(CUR_DRIVE),A
	LD	(DST_DRIVE),A
	LD	E,0FFH
	LD	C,32			; BDOS Get User Area
	CALL	HOST_BDOS
	LD	(ORIG_USER),A
	LD	(CUR_USER),A
	LD	(DST_USER),A

	; Query CP/M Login Vector (BDOS 24) to seed KNOWN_DRIVES_MASK
	LD	C,24
	CALL	HOST_BDOS
	LD	A,L
	OR	01H			; Always include Drive A: (bit 0)
	LD	L,A
	LD	(KNOWN_DRIVES_MASK),HL
	LD	A,(ORIG_DRIVE)
	CALL	SET_KNOWN_DRIVE_BIT

	; Initialize Source & Destination file & LFN table pointers
	LD	HL,FILE_TABLE
	LD	(CUR_FILE_TBL),HL
	LD	HL,VFS_LFN_TABLE
	LD	(CUR_LFN_TBL),HL
	LD	HL,DST_FILE_TABLE
	LD	(DST_FILE_TBL),HL
	LD	HL,DST_VFS_LFN_TABLE
	LD	(DST_LFN_TBL),HL

	; Reset UI & VFS state (symmetric Source and Destination panes)
	XOR	A
	LD	(IN_VFS_MODE),A
	LD	(DST_VFS_MODE),A
	LD	(VFS_AVAIL),A
	LD	(CPNET_STATE),A
	LD	(VFS_DEF_UNIT),A
	LD	(VFS_UNIT),A
	LD	(DST_VFS_UNIT),A
	LD	(UI_READY),A
	LD	(SPIN_ACTIVE),A
	LD	A,1
	LD	(ACTIVE_PANE),A		; Start in Source Pane (1)
	LD	(LAST_FILE_PANE),A
	XOR	A
	LD	(SORT_MODE),A		; 0=Name, 1=Ext, 2=Size
	LD	(TREE_CUR),A
	LD	(TREE_TOP),A
	LD	(FILE_CUR),A
	LD	(FILE_TOP),A
	LD	(DST_FILE_CUR),A
	LD	(DST_FILE_TOP),A
	LD	(DST_FILE_COUNT),A
	LD	(RETURN_CODE),A
	LD	HL,VFS_PATH
	LD	(HL),'/'
	INC	HL
	LD	(HL),0
	LD	HL,DST_VFS_PATH
	LD	(HL),'/'
	INC	HL
	LD	(HL),0

	; Default filter mask = "*.*" -> 11 '?' bytes
	LD	HL,FILTER_STR
	LD	(HL),'*'
	INC	HL
	LD	(HL),'.'
	INC	HL
	LD	(HL),'*'
	INC	HL
	LD	(HL),0
	CALL	BUILD_FILTER_FCB

	CALL	PROBE_VFS_PROVIDER
	CALL	BUILD_TREE_NODES
	CALL	SCAN_CUR_DIR
	CALL	SCAN_DST_DIR
	CALL	HOST_HIDE_CURSOR

FM_MAIN_LOOP:
	CALL	RENDER_ALL
	CALL	HOST_GETKEY

	; Handle ESC / VT100 escape sequences
	CP	27
	JR	NZ,FM_NOT_ESC
	CALL	WAIT_KEY_BRIEF
	JP	C,FM_EXIT_CLEAN		; Standalone ESC -> exit
	JP	HANDLE_VT100_SEQ

FM_NOT_ESC:
	CP	'q'
	JP	Z,FM_EXIT_CLEAN
	CP	'Q'
	JP	Z,FM_EXIT_CLEAN
	CP	3			; Ctrl+C
	JP	Z,FM_EXIT_CLEAN

	CP	9			; TAB -> toggle Tree / File pane
	JP	Z,ACT_TOGGLE_PANE
	CP	13			; Enter
	JP	Z,ACT_ENTER
	CP	10
	JP	Z,ACT_ENTER
	CP	11			; Ctrl+K -> Help overlay
	JP	Z,ACT_HELP
	CP	20			; Ctrl+T -> Tag all
	JP	Z,ACT_TAG_ALL
	CP	21			; Ctrl+U -> Untag all
	JP	Z,ACT_UNTAG_ALL
	CP	2			; Ctrl+B -> Page Up
	JP	Z,ACT_PGUP
	CP	22			; Ctrl+V -> Page Down
	JP	Z,ACT_PGDN

	; Fold lowercase to uppercase for command keys
	CALL	TO_UPPER_A
	CP	'T'
	JP	Z,ACT_TAG_TOGGLE
	CP	' '
	JP	Z,ACT_TAG_TOGGLE
	CP	'S'
	JP	Z,ACT_SORT_CYCLE
	CP	'F'
	JP	Z,ACT_FILTER
	CP	'L'
	JP	Z,ACT_LOG_DRIVE
	CP	'V'
	JP	Z,ACT_VIEW_FILE
	CP	'E'
	JP	Z,ACT_EDIT_FILE
	CP	'R'
	JP	Z,ACT_RENAME_FILE
	CP	'D'
	JP	Z,ACT_DELETE_FILES
	CP	'C'
	JP	Z,ACT_COPY_FILES
	CP	'M'
	JP	Z,ACT_MOVE_FILES
	CP	'X'
	JP	Z,ACT_SWAP_PANES
	CP	'J'
	JP	Z,ACT_NAV_DOWN
	CP	'K'
	JP	Z,ACT_NAV_UP
	JP	FM_MAIN_LOOP

FM_EXIT_CLEAN:
	CALL	RESTORE_ORIG_DU
	CALL	HOST_SHOW_CURSOR
	LD	A,(RETURN_CODE)
	OR	A
	RET

FM_INIT_ERR:
	XOR	A
	SCF
	RET

;------------------------------------------------------------------------------
; INIT_HOST_API: Validate 'SE' magic in IX or IY and cache geometry
;------------------------------------------------------------------------------
INIT_HOST_API:
	LD	A,(IX+OFF_MAGIC)
	CP	'S'
	JR	Z,IHA_OK
	PUSH	IY
	POP	IX
	LD	A,(IX+OFF_MAGIC)
	CP	'S'
	JR	NZ,IHA_FAIL
IHA_OK:
	LD	A,(IX+OFF_MAGIC+1)
	CP	'E'
	JR	NZ,IHA_FAIL
	PUSH	IX
	POP	HL
	LD	(HOST_API_PTR),HL

	; Detect NextCPM host (SE_NEXT.COM installs JP opcode 0xC3 at +82)
	XOR	A
	LD	(IS_NEXTCPM),A
	LD	A,(IX+OFF_NEXTCPM_USERF)
	CP	0C3H
	JR	NZ,IHA_NOT_NEXT
	LD	A,1
	LD	(IS_NEXTCPM),A
IHA_NOT_NEXT:

	LD	A,(IX+OFF_COLS)
	OR	A
	JR	NZ,IHA_COLS
	LD	A,80
IHA_COLS:
	LD	(HOST_COLS),A
	LD	A,(IX+OFF_ROWS)
	OR	A
	JR	NZ,IHA_ROWS
	LD	A,24
IHA_ROWS:
	LD	(HOST_ROWS),A

	; Compute layout metrics: 80x24 (Tree|Src|Dst) vs 120x40 (+Stats)
	LD	A,(HOST_COLS)
	CP	100
	JR	C,IHA_80
	LD	A,16
	LD	(TREE_W),A
	LD	A,37
	LD	(FILE_W),A
	LD	A,27
	LD	(STAT_W),A
	LD	A,1
	LD	(IS_WIDE),A
	JR	IHA_ROWS_CALC
IHA_80:
	LD	A,12
	LD	(TREE_W),A
	LD	A,33
	LD	(FILE_W),A
	XOR	A
	LD	(STAT_W),A
	LD	(IS_WIDE),A
IHA_ROWS_CALC:
	LD	A,(HOST_ROWS)
	SUB	3			; Row1=hdr, Row2=sep, R=stat
	LD	(DATA_ROWS),A
	OR	A
	RET
IHA_FAIL:
	SCF
	RET

;------------------------------------------------------------------------------
; RESTORE_ORIG_DU: Restore caller CP/M drive & user area
;------------------------------------------------------------------------------
RESTORE_ORIG_DU:
	LD	DE,0080H
	LD	C,26			; Restore default CP/M DMA (0080H)
	CALL	HOST_BDOS
	LD	A,(ORIG_DRIVE)
	LD	E,A
	LD	C,14			; BDOS Select Disk
	CALL	HOST_BDOS
	LD	A,(ORIG_USER)
	LD	E,A
	LD	C,32			; BDOS Set User Area
	JP	HOST_BDOS

;==============================================================================
; Action 1: About Modal Screen
;==============================================================================
DO_FILEMGR_ABOUT:
	CALL	INIT_HOST_API
	JP	C,FM_INIT_ERR
	CALL	HOST_HIDE_CURSOR
	LD	DE,STR_ABOUT_TITLE
	LD	HL,STR_ABOUT_L1
	LD	BC,STR_ABOUT_L2
	CALL	SHOW_MSG_MODAL
	CALL	HOST_SHOW_CURSOR
	XOR	A
	RET

;==============================================================================
; Tree Builder & Directory Scanner
;==============================================================================
BUILD_TREE_NODES:
	XOR	A
	LD	(TREE_COUNT),A
	LD	(TREE_CUR),A
	LD	(TREE_TOP),A

	; Always include user 0 and CUR_USER in 16-bit USER_BITMASK
	LD	HL,0001H		; Bit 0 = User 0
	LD	(USER_BITMASK),HL
	LD	A,(CUR_USER)
	CALL	SET_USER_BIT

	; Select CUR_DRIVE so FCB[0]='?' scans all user areas in 1 pass
	CALL	SET_FAR_DMA
	LD	A,(CUR_DRIVE)
	LD	E,A
	LD	C,14			; BDOS Select Disk
	CALL	HOST_BDOS

	; Single-pass CP/M BDOS 17/18 scan with FCB[0] = '?'
	LD	A,'?'
	CALL	PREP_WILDCARD_FCB
	LD	DE,(FAR_FCB_PTR)
	LD	C,17			; BDOS Find First (all user areas)
	CALL	HOST_BDOS
BTN_SCAN:
	CP	0FFH
	JR	Z,BTN_EMIT
	AND	3
	RRCA
	RRCA
	RRCA				; A = A * 32 (0, 32, 64, 96)
	LD	E,A
	LD	D,0
	LD	HL,(FAR_DMA_PTR)
	ADD	HL,DE
	LD	A,(HL)			; Directory entry user byte (0..15)
	CP	16
	JR	NC,BTN_NEXT_ENT		; Skip 0xE5 deleted / CP/M 3 metadata
	CALL	SET_USER_BIT
BTN_NEXT_ENT:
	LD	DE,(FAR_FCB_PTR)
	LD	C,18			; BDOS Find Next
	CALL	HOST_BDOS
	JR	BTN_SCAN

BTN_EMIT:
	; Ensure CUR_DRIVE and DST_DRIVE are marked in KNOWN_DRIVES_MASK
	LD	A,(CUR_DRIVE)
	CALL	SET_KNOWN_DRIVE_BIT
	LD	A,(DST_DRIVE)
	CALL	SET_KNOWN_DRIVE_BIT

	; Iterate all 16 CP/M drives (0..15) in KNOWN_DRIVES_MASK
	LD	HL,(KNOWN_DRIVES_MASK)
	LD	B,0			; B = drive index 0..15
BTN_DRV_LOOP:
	SRL	H
	RR	L			; Carry = bit B of KNOWN_DRIVES_MASK
	JR	NC,BTN_NEXT_DRV
	PUSH	HL
	PUSH	BC
	LD	A,(CUR_DRIVE)
	CP	B
	JR	Z,BTN_EMIT_CUR
	; Non-current known drive: emit (B, 0)
	LD	E,0
	CALL	ADD_TREE_NODE_CLEAN
	; If also DST_DRIVE with DST_USER > 0, emit (B, DST_USER)
	LD	A,(DST_DRIVE)
	CP	B
	JR	NZ,BTN_DRV_POP
	LD	A,(DST_USER)
	OR	A
	JR	Z,BTN_DRV_POP
	LD	E,A
	CALL	ADD_TREE_NODE_CLEAN
	JR	BTN_DRV_POP

BTN_EMIT_CUR:
	; Emit tree nodes for every set bit in USER_BITMASK (users 0..15)
	LD	HL,(USER_BITMASK)
	LD	C,0			; C = user area 0..15
BTN_USR_LOOP:
	SRL	H
	RR	L			; Carry = bit C of USER_BITMASK
	JR	NC,BTN_NEXT_USR
	LD	A,(CUR_USER)
	CP	C
	JR	NZ,BTN_NOT_SEL
	LD	A,(TREE_COUNT)
	LD	(TREE_CUR),A
BTN_NOT_SEL:
	LD	E,C
	CALL	ADD_TREE_NODE_CLEAN
BTN_NEXT_USR:
	INC	C
	LD	A,C
	CP	16
	JR	C,BTN_USR_LOOP

BTN_DRV_POP:
	POP	BC
	POP	HL
BTN_NEXT_DRV:
	INC	B
	LD	A,B
	CP	16
	JR	C,BTN_DRV_LOOP

	; Append VFS root node (0xFF, VFS_DEF_UNIT) if a VFS provider is loaded
	LD	A,(VFS_AVAIL)
	OR	A
	JR	Z,BTN_CHK_CPN
	CALL	GET_ACTIVE_VFS_MODE
	CP	1
	JR	NZ,BTN_ADD_VFS
	LD	A,(TREE_COUNT)
	LD	(TREE_CUR),A
BTN_ADD_VFS:
	LD	B,0FFH
	LD	A,(VFS_DEF_UNIT)
	LD	E,A
	CALL	ADD_TREE_NODE_CLEAN

BTN_CHK_CPN:
	; Append CPNET: root node (0xFE, CPNET_UNIT) if installed (RES/DYN)
	LD	A,(CPNET_STATE)
	OR	A
	RET	Z
	CALL	GET_ACTIVE_VFS_MODE
	CP	2
	JR	NZ,BTN_ADD_CPN
	LD	A,(TREE_COUNT)
	LD	(TREE_CUR),A
BTN_ADD_CPN:
	LD	B,0FEH
	LD	A,(CPNET_UNIT)
	LD	E,A
	JP	ADD_TREE_NODE_CLEAN

; IS_TARGET_PANE_DST: Returns Z=1 if Dest pane (2) is the active target
; (ACTIVE_PANE == 2, or ACTIVE_PANE == 0 with LAST_FILE_PANE == 2).
IS_TARGET_PANE_DST:
	LD	A,(ACTIVE_PANE)
	CP	2
	RET	Z
	OR	A
	RET	NZ
	LD	A,(LAST_FILE_PANE)
	CP	2
	RET

; GET_ACTIVE_VFS_MODE: Returns active target pane's VFS mode (0/1/2) in A.
GET_ACTIVE_VFS_MODE:
	CALL	IS_TARGET_PANE_DST
	JR	Z,GAVM_DST
	LD	A,(IN_VFS_MODE)
	RET
GAVM_DST:
	LD	A,(DST_VFS_MODE)
	RET

; SET_KNOWN_DRIVE_BIT: Set bit A (0..15) in KNOWN_DRIVES_MASK
SET_KNOWN_DRIVE_BIT:
	PUSH	HL
	PUSH	BC
	LD	HL,0001H
	AND	0FH
	JR	Z,SKDB_OR
	LD	B,A
SKDB_SH:
	ADD	HL,HL
	DJNZ	SKDB_SH
SKDB_OR:
	LD	A,(KNOWN_DRIVES_MASK)
	OR	L
	LD	(KNOWN_DRIVES_MASK),A
	LD	A,(KNOWN_DRIVES_MASK+1)
	OR	H
	LD	(KNOWN_DRIVES_MASK+1),A
	POP	BC
	POP	HL
	RET

; SWAP_SRC_DST_STATE: Swap 79-byte Source <-> Destination pane state blocks
SWAP_SRC_DST_STATE:
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	HL,SRC_STATE_BLK
	LD	DE,DST_STATE_BLK
	LD	B,PANE_STATE_LEN
SSDS_LP:
	LD	A,(DE)
	LD	C,(HL)
	LD	(HL),A
	LD	A,C
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	SSDS_LP
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

; SCAN_DST_DIR: Scan Destination pane directory into DST_FILE_TABLE
SCAN_DST_DIR:
	CALL	SWAP_SRC_DST_STATE
	CALL	SCAN_CUR_DIR
	JP	SWAP_SRC_DST_STATE

; DISPATCH_ACTIVE_PANE: Execute subroutine HL against active file pane.
; If ACTIVE_PANE == 2 (Dst), swaps Src<->Dst state blocks (including VFS/CPNET)
; so Dest pane actions operate symmetrically on Dest without mutating Src.
; Resyncs peer pane if DAP_SYNC_NEEDED is set and both view same CP/M (D, U).
DISPATCH_ACTIVE_PANE:
	XOR	A
	LD	(DAP_SYNC_NEEDED),A
	LD	A,(ACTIVE_PANE)
	CP	2
	JR	NZ,DAP_DIRECT
	CALL	SWAP_SRC_DST_STATE
	CALL	CALL_HL
	CALL	SWAP_SRC_DST_STATE
	JR	DAP_POST
DAP_DIRECT:
	CALL	CALL_HL
DAP_POST:
	LD	A,(RETURN_CODE)
	OR	A
	JP	NZ,FM_EXIT_CLEAN
	LD	A,(DAP_SYNC_NEEDED)
	OR	A
	JP	Z,FM_MAIN_LOOP
	LD	A,(IN_VFS_MODE)
	OR	A
	JP	NZ,FM_MAIN_LOOP
	LD	A,(DST_VFS_MODE)
	OR	A
	JP	NZ,FM_MAIN_LOOP
	LD	A,(CUR_DRIVE)
	LD	B,A
	LD	A,(DST_DRIVE)
	CP	B
	JP	NZ,FM_MAIN_LOOP
	LD	A,(CUR_USER)
	LD	B,A
	LD	A,(DST_USER)
	CP	B
	JP	NZ,FM_MAIN_LOOP
	LD	A,(ACTIVE_PANE)
	CP	2
	JR	NZ,DAP_SYNC_DST
	CALL	SCAN_CUR_DIR
	JP	FM_MAIN_LOOP
DAP_SYNC_DST:
	CALL	SCAN_DST_DIR
	JP	FM_MAIN_LOOP

; SET_USER_BIT: Set bit A (0..15) in USER_BITMASK
SET_USER_BIT:
	PUSH	HL
	PUSH	BC
	LD	HL,0001H
	AND	0FH
	JR	Z,SUB_OR
	LD	B,A
SUB_SH:
	ADD	HL,HL
	DJNZ	SUB_SH
SUB_OR:
	LD	A,(USER_BITMASK)
	OR	L
	LD	(USER_BITMASK),A
	LD	A,(USER_BITMASK+1)
	OR	H
	LD	(USER_BITMASK+1),A
	POP	BC
	POP	HL
	RET

;------------------------------------------------------------------------------
; Clean ADD_TREE_NODE_CLEAN: B = drive (0..15), E = user (0..15)
;------------------------------------------------------------------------------
ADD_TREE_NODE_CLEAN:
	PUSH	HL
	PUSH	DE
	LD	A,(TREE_COUNT)
	CP	MAX_TREE
	JR	NC,ATNC_DONE
	LD	L,A
	LD	H,0
	ADD	HL,HL
	LD	DE,TREE_TABLE
	ADD	HL,DE
	POP	DE
	PUSH	DE
	LD	(HL),B
	INC	HL
	LD	(HL),E
	LD	A,(TREE_COUNT)
	INC	A
	LD	(TREE_COUNT),A
ATNC_DONE:
	POP	DE
	POP	HL
	RET

;------------------------------------------------------------------------------
; PREP_WILDCARD_FCB: Populate FAR_FCB with drive A (1..16) and 11 '?' bytes
;------------------------------------------------------------------------------
PREP_WILDCARD_FCB:
	PUSH	AF
	CALL	GET_FAR_PTRS
	LD	HL,(FAR_FCB_PTR)
	POP	AF
	LD	(HL),A
	INC	HL
	LD	B,11
PWF_Q:
	LD	(HL),'?'
	INC	HL
	DJNZ	PWF_Q
	LD	B,24
PWF_Z:
	LD	(HL),0
	INC	HL
	DJNZ	PWF_Z
	RET

;------------------------------------------------------------------------------
; SCAN_CUR_DIR: Enumerate files on (CUR_DRIVE, CUR_USER) matching FILTER_FCB
;------------------------------------------------------------------------------
SCAN_CUR_DIR:
	LD	A,(IN_VFS_MODE)
	OR	A
	JP	NZ,SCAN_VFS_DIR
	LD	DE,STR_SPIN_SCAN
	CALL	SPIN_START
	XOR	A
	LD	(FILE_COUNT),A
	LD	(FILE_CUR),A
	LD	(FILE_TOP),A
	LD	HL,0
	LD	(TOTAL_KB),HL
	LD	(TAG_COUNT),HL
	LD	(TAG_KB),HL

	; Select CUR_USER
	CALL	SET_FAR_DMA
	LD	A,(CUR_USER)
	LD	E,A
	LD	C,32
	CALL	HOST_BDOS

	; Build search FCB in FAR_FCB using FILTER_FCB (11 bytes)
	CALL	GET_FAR_PTRS
	LD	HL,(FAR_FCB_PTR)
	LD	A,(CUR_DRIVE)
	INC	A
	LD	(HL),A
	INC	HL
	EX	DE,HL
	LD	HL,FILTER_FCB
	LD	BC,11
	LDIR
	LD	B,24
SCD_Z:
	XOR	A
	LD	(DE),A
	INC	DE
	DJNZ	SCD_Z

	; Find First (BDOS 17)
	LD	DE,(FAR_FCB_PTR)
	LD	C,17
	CALL	HOST_BDOS
SCD_LOOP:
	CP	0FFH
	JR	Z,SCD_SIZES
	; Directory entry is at FAR_DMA + A*32
	AND	3
	RRCA
	RRCA
	RRCA				; A = A * 32 (0, 32, 64, 96)
	LD	E,A
	LD	D,0
	LD	HL,(FAR_DMA_PTR)
	ADD	HL,DE
	; Verify user matches CUR_USER and not deleted (0E5H)
	LD	A,(HL)
	LD	E,A
	LD	A,(CUR_USER)
	CP	E
	JR	NZ,SCD_NEXT
	INC	HL			; HL -> 11-byte name+ext in DMA
	; Compute record count from CP/M dir entry EX(+12), S2(+14), RC(+15)
	; HL currently points to entry+1 (11-byte name). Push HL while reading.
	PUSH	HL
	LD	DE,11
	ADD	HL,DE			; HL -> EX (+12 from dir start)
	LD	A,(HL)
	AND	1FH
	LD	E,A			; E = EX (0..31)
	INC	HL
	INC	HL			; HL -> S2 (+14)
	LD	A,(HL)
	AND	07H
	RRCA
	RRCA
	RRCA				; A = S2 << 5
	OR	E			; A = extent_num (0..255)
	INC	HL			; HL -> RC (+15)
	LD	C,(HL)			; C = RC (0..128)
	; rec_count = (extent_num * 128) + RC
	LD	L,A
	LD	H,0
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL
	ADD	HL,HL			; HL = extent_num * 128
	LD	B,0
	ADD	HL,BC			; HL = total records for this extent
	LD	(TMP_REC),HL
	POP	HL
	CALL	ADD_UNIQUE_FILE
SCD_NEXT:
	CALL	SPIN_TICK_DIV
	LD	DE,(FAR_FCB_PTR)
	LD	C,18			; BDOS Find Next
	CALL	HOST_BDOS
	JR	SCD_LOOP

SCD_SIZES:
	; Accumulate TOTAL_KB from precomputed per-entry SIZE_KB
	LD	A,(FILE_COUNT)
	OR	A
	JR	Z,SCD_SORT
	LD	B,A
	LD	C,0
SCD_SZ_LOOP:
	PUSH	BC
	LD	A,C
	CALL	GET_FILE_PTR
	PUSH	HL
	POP	IX
	LD	E,(IX+FENT_KB_LO)
	LD	D,(IX+FENT_KB_LO+1)
	LD	HL,(TOTAL_KB)
	ADD	HL,DE
	LD	(TOTAL_KB),HL
	POP	BC
	INC	C
	DJNZ	SCD_SZ_LOOP

SCD_SORT:
	CALL	SORT_FILES
	JP	SPIN_STOP

;------------------------------------------------------------------------------
; ADD_UNIQUE_FILE: HL -> 11-byte CP/M dir name+ext in Common RAM DMA
;------------------------------------------------------------------------------
ADD_UNIQUE_FILE:
	; Copy 11 bytes + extract RO/SYS flags into TMP_NAME (strip bit 7)
	LD	DE,TMP_NAME
	XOR	A
	LD	(TMP_FLAGS),A
	LD	B,11
AUF_CP:
	LD	A,(HL)
	BIT	7,A
	JR	Z,AUF_NO_HI
	; B==3 is t1 (RO), B==2 is t2 (SYS)
	LD	C,A
	LD	A,B
	CP	3
	JR	NZ,AUF_CHK_SYS
	LD	A,(TMP_FLAGS)
	OR	2			; RO
	LD	(TMP_FLAGS),A
	JR	AUF_MASK
AUF_CHK_SYS:
	CP	2
	JR	NZ,AUF_MASK
	LD	A,(TMP_FLAGS)
	OR	4			; SYS
	LD	(TMP_FLAGS),A
AUF_MASK:
	LD	A,C
	AND	7FH
AUF_NO_HI:
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	AUF_CP

	; Check duplicates in active FILE_TABLE[0..FILE_COUNT-1] via pointer
	LD	A,(FILE_COUNT)
	OR	A
	JR	Z,AUF_INSERT
	LD	B,A
	LD	HL,(CUR_FILE_TBL)
AUF_DUP_LOOP:
	PUSH	BC
	PUSH	HL
	LD	DE,TMP_NAME
	LD	B,11
AUF_CMP:
	LD	A,(DE)
	CP	(HL)
	JR	NZ,AUF_DIFF
	INC	HL
	INC	DE
	DJNZ	AUF_CMP
	; Duplicate extent -> update max record count & KB!
	POP	HL			; HL -> matching FILE_ENTRY
	POP	BC
	JP	UPDATE_ENTRY_SIZE
AUF_DIFF:
	POP	HL
	LD	DE,FENT_SIZE
	ADD	HL,DE
	POP	BC
	DJNZ	AUF_DUP_LOOP

AUF_INSERT:
	LD	A,(FILE_COUNT)
	CP	MAX_FILES
	RET	NC
	CALL	GET_FILE_PTR		; HL -> new slot
	PUSH	HL
	EX	DE,HL
	LD	HL,TMP_NAME
	LD	BC,11
	LDIR
	LD	A,(TMP_FLAGS)
	LD	(DE),A			; +11: flags
	INC	DE
	XOR	A
	LD	(DE),A			; +12: rec_lo
	INC	DE
	LD	(DE),A			; +13: rec_hi
	INC	DE
	LD	(DE),A			; +14: kb_lo
	INC	DE
	LD	(DE),A			; +15: kb_hi
	INC	DE
	LD	A,0FFH
	LD	(DE),A			; +16: FENT_LFN_IDX = none
	INC	DE
	XOR	A
	LD	(DE),A			; +17: reserved
	LD	A,(FILE_COUNT)
	INC	A
	LD	(FILE_COUNT),A
	POP	HL
	; Fall through to UPDATE_ENTRY_SIZE

UPDATE_ENTRY_SIZE:
	; HL -> FILE_ENTRY; update REC/KB if TMP_REC > existing REC
	PUSH	HL
	POP	IX
	LD	E,(IX+FENT_REC_LO)
	LD	D,(IX+FENT_REC_LO+1)
	LD	HL,(TMP_REC)
	OR	A
	SBC	HL,DE
	RET	C			; Existing >= TMP_REC
	LD	HL,(TMP_REC)
	LD	(IX+FENT_REC_LO),L
	LD	(IX+FENT_REC_LO+1),H
	LD	BC,7
	ADD	HL,BC
	SRL	H
	RR	L
	SRL	H
	RR	L
	SRL	H
	RR	L
	LD	(IX+FENT_KB_LO),L
	LD	(IX+FENT_KB_LO+1),H
	RET

;------------------------------------------------------------------------------
; GET_FILE_PTR: Input A = index (0..MAX_FILES-1), Output HL = FILE_TABLE + A*18
;------------------------------------------------------------------------------
GET_FILE_PTR:
	PUSH	DE
	LD	L,A
	LD	H,0
	ADD	HL,HL			; *2
	LD	D,H
	LD	E,L			; DE = *2
	ADD	HL,HL			; *4
	ADD	HL,HL			; *8
	ADD	HL,HL			; *16
	ADD	HL,DE			; *18
	LD	DE,(CUR_FILE_TBL)
	ADD	HL,DE
	POP	DE
	RET

;------------------------------------------------------------------------------
; GET_LFN_PTR_A: Input A = index (0..107), Output HL = CUR_LFN_TBL + A*24
;------------------------------------------------------------------------------
GET_LFN_PTR_A:
	PUSH	DE
	LD	L,A
	LD	H,0
	ADD	HL,HL			; *2
	LD	D,H
	LD	E,L			; DE = *2
	ADD	HL,HL			; *4
	ADD	HL,DE			; *6
	ADD	HL,HL			; *12
	ADD	HL,HL			; *24
	LD	DE,(CUR_LFN_TBL)
	ADD	HL,DE
	POP	DE
	RET

;------------------------------------------------------------------------------
; COPY_ENTRY_TO_FCB: HL -> FILE_ENTRY, populates FAR_FCB with CUR_DRIVE+1
;------------------------------------------------------------------------------
COPY_ENTRY_TO_FCB:
	PUSH	HL
	CALL	GET_FAR_PTRS
	LD	DE,(FAR_FCB_PTR)
	LD	A,(CUR_DRIVE)
	INC	A
	LD	(DE),A
	INC	DE
	POP	HL
	LD	BC,11
	LDIR
	LD	B,24
	XOR	A
CETF_Z:
	LD	(DE),A
	INC	DE
	DJNZ	CETF_Z
	RET

;------------------------------------------------------------------------------
; SORT_FILES: Pointer-stepped selection sort on FILE_TABLE[0..FILE_COUNT-1]
;   At most (N-1) 18-byte swaps -> finishes in < 0.15s even for 160 files!
;------------------------------------------------------------------------------
SORT_FILES:
	LD	A,(FILE_COUNT)
	CP	2
	RET	C
	DEC	A
	LD	(SORT_OUTER),A		; i remaining (N-1 .. 1)
	LD	HL,(CUR_FILE_TBL)
	LD	(PTR_I),HL
SF_OUTER:
	LD	A,(SORT_OUTER)
	OR	A
	RET	Z
	; min_ptr = PTR_I; j_ptr = PTR_I + 18; j_cnt = SORT_OUTER
	LD	HL,(PTR_I)
	LD	(PTR_A),HL		; PTR_A = best (min) so far
	LD	DE,FENT_SIZE
	ADD	HL,DE
	LD	(PTR_B),HL		; PTR_B = current candidate j
	LD	B,A			; B = remaining candidates
SF_INNER:
	PUSH	BC
	CALL	CMP_ENTRIES		; Carry=1 if PTR_B should precede PTR_A
	JR	NC,SF_KEEP
	LD	HL,(PTR_B)
	LD	(PTR_A),HL		; New best = PTR_B
SF_KEEP:
	LD	HL,(PTR_B)
	LD	DE,FENT_SIZE
	ADD	HL,DE
	LD	(PTR_B),HL
	POP	BC
	DJNZ	SF_INNER

	; If PTR_A != PTR_I, swap 18 bytes between PTR_I and PTR_A
	LD	HL,(PTR_I)
	LD	DE,(PTR_A)
	OR	A
	SBC	HL,DE
	JR	Z,SF_NEXT_I
	LD	HL,(PTR_I)
	LD	B,FENT_SIZE
SF_SWP:
	LD	A,(DE)
	LD	C,(HL)
	LD	(HL),A
	LD	A,C
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	SF_SWP
SF_NEXT_I:
	LD	HL,(PTR_I)
	LD	DE,FENT_SIZE
	ADD	HL,DE
	LD	(PTR_I),HL
	LD	A,(SORT_OUTER)
	DEC	A
	LD	(SORT_OUTER),A
	JR	SF_OUTER

; Compare PTR_A vs PTR_B per SORT_MODE (0=Name, 1=Ext, 2=Size Desc)
; Returns Carry=1 if swap needed.
CMP_ENTRIES:
	LD	A,(SORT_MODE)
	CP	1
	JR	Z,CE_EXT
	CP	2
	JR	Z,CE_SIZE
	; Mode 0: Case-insensitive LFN sort when both entries carry valid LFN
	LD	A,(IN_VFS_MODE)
	CP	1
	JR	NZ,CE_NAME_83
	LD	IX,(PTR_A)
	LD	IY,(PTR_B)
	LD	A,(IX+FENT_LFN_IDX)
	CP	VFS_LFN_MAX
	JR	NC,CE_NAME_83
	LD	B,A
	LD	A,(IY+FENT_LFN_IDX)
	CP	VFS_LFN_MAX
	JR	NC,CE_NAME_83
	CALL	GET_LFN_PTR_A		; HL = LFN(PTR_B)
	EX	DE,HL			; DE = LFN(PTR_B)
	LD	A,B
	CALL	GET_LFN_PTR_A		; HL = LFN(PTR_A)
	LD	A,(HL)
	OR	A
	JR	Z,CE_NAME_83
	LD	A,(DE)
	OR	A
	JR	Z,CE_NAME_83
	JR	CE_LFNCMP
CE_NAME_83:
	; Mode 0 fallback: Compare 11 bytes (name+ext ascending)
	LD	HL,(PTR_A)
	LD	DE,(PTR_B)
	LD	B,11
	JR	CE_MEMCMP
CE_EXT:
	; Mode 1: Compare ext (3 bytes at +8), then name (8 bytes at +0)
	LD	HL,(PTR_A)
	LD	DE,8
	ADD	HL,DE
	PUSH	HL
	LD	HL,(PTR_B)
	ADD	HL,DE
	EX	DE,HL
	POP	HL
	LD	B,3
	CALL	CE_MEMCMP
	RET	C
	RET	NZ
	LD	HL,(PTR_A)
	LD	DE,(PTR_B)
	LD	B,8
	JR	CE_MEMCMP
CE_SIZE:
	; Mode 2: Size descending (swap if A.rec < B.rec)
	LD	IX,(PTR_A)
	LD	IY,(PTR_B)
	LD	L,(IX+FENT_REC_LO)
	LD	H,(IX+FENT_REC_LO+1)
	LD	E,(IY+FENT_REC_LO)
	LD	D,(IY+FENT_REC_LO+1)
	OR	A
	SBC	HL,DE			; Carry=1 if A < B -> swap!
	RET

; Compare B bytes: (DE) - (HL)? Swap if (DE) < (HL) -> A=(DE), CP (HL) -> CY=1
CE_MEMCMP:
	LD	A,(DE)
	CP	(HL)
	RET	NZ
	INC	HL
	INC	DE
	DJNZ	CE_MEMCMP
	OR	A
	RET

; Case-insensitive compare null-terminated LFN(DE) vs LFN(HL)
; Returns CY=1 if LFN(DE) < LFN(HL) (candidate PTR_B precedes PTR_A).
CE_LFNCMP:
	LD	A,(HL)
	CALL	TO_UPPER_A
	LD	C,A
	LD	A,(DE)
	CALL	TO_UPPER_A
	CP	C
	RET	NZ
	OR	A
	RET	Z
	INC	HL
	INC	DE
	JR	CE_LFNCMP

;==============================================================================
; Screen Renderer (80x24 Two-Pane & 120x40 Three-Pane)
;==============================================================================
RENDER_ALL:
	CALL	SET_INV_OFF
	; Row 1: Pane-Aligned Header Bar (geometry-dependent columns)
	;   80x24 : TREE(12) | SRC(33) | DST(33)
	;   120x40: TREE(16) | SRC(37) | DST(37) | STATS(27)
	LD	H,1
	LD	L,1
	CALL	HOST_LOCATE
	CALL	SET_INV_ON

	; Segment 1 (Tree Pane column: width TREE_W)
	LD	A,(TREE_W)
	LD	(COL_REM),A
	LD	DE,STR_HDR_PFX
	CALL	EMIT_BUDGET_STR
	CALL	PAD_BUDGET_SPACES
	LD	A,'|'
	CALL	HOST_PUTC

	; Segment 2 (Source Pane column: width FILE_W)
	LD	A,(FILE_W)
	LD	(COL_REM),A
	LD	DE,STR_HDR_SRC
	CALL	EMIT_BUDGET_STR
	LD	A,(IN_VFS_MODE)
	OR	A
	JR	Z,RA_HDR_CPM
	CALL	EMIT_VFS_PREFIX
	LD	DE,VFS_PATH
	CALL	EMIT_BUDGET_STR
	JR	RA_HDR_MSK
RA_HDR_CPM:
	LD	A,(CUR_DRIVE)
	ADD	A,'A'
	CALL	EMIT_BUDGET_CHAR
	LD	A,(CUR_USER)
	CALL	EMIT_BUDGET_DEC2
	LD	A,':'
	CALL	EMIT_BUDGET_CHAR
RA_HDR_MSK:
	LD	DE,STR_HDR_MASK
	CALL	EMIT_BUDGET_STR
	LD	DE,FILTER_STR
	CALL	EMIT_BUDGET_STR
	LD	DE,STR_HDR_SORT
	CALL	EMIT_BUDGET_STR
	LD	A,(SORT_MODE)
	OR	A
	LD	DE,STR_SORT_NAME
	JR	Z,RA_SOK
	CP	1
	LD	DE,STR_SORT_EXT
	JR	Z,RA_SOK
	LD	DE,STR_SORT_SIZE
RA_SOK:
	CALL	EMIT_BUDGET_STR
	CALL	PAD_BUDGET_SPACES
	LD	A,'|'
	CALL	HOST_PUTC

	; Segment 3 (Destination Pane column: width FILE_W)
	LD	A,(FILE_W)
	LD	(COL_REM),A
	LD	DE,STR_HDR_DST
	CALL	EMIT_BUDGET_STR
	LD	A,(DST_VFS_MODE)
	OR	A
	JR	Z,RA_DST_CPM
	CALL	SWAP_SRC_DST_STATE
	CALL	EMIT_VFS_PREFIX
	LD	DE,VFS_PATH
	CALL	EMIT_BUDGET_STR
	CALL	SWAP_SRC_DST_STATE
	JR	RA_DST_PANE
RA_DST_CPM:
	LD	A,(DST_DRIVE)
	ADD	A,'A'
	CALL	EMIT_BUDGET_CHAR
	LD	A,(DST_USER)
	CALL	EMIT_BUDGET_DEC2
	LD	A,':'
	CALL	EMIT_BUDGET_CHAR
RA_DST_PANE:
	LD	DE,STR_HDR_PANE
	CALL	EMIT_BUDGET_STR
	LD	A,(ACTIVE_PANE)
	OR	A
	LD	DE,STR_PANE_TREE
	JR	Z,RA_POK
	CP	1
	LD	DE,STR_PANE_SRC
	JR	Z,RA_POK
	LD	DE,STR_PANE_DST
RA_POK:
	CALL	EMIT_BUDGET_STR
	CALL	PAD_BUDGET_SPACES

	; Segment 4 (120x40 Stats Pane column: width STAT_W)
	LD	A,(IS_WIDE)
	OR	A
	JR	Z,RA_HDR_DONE
	LD	A,'|'
	CALL	HOST_PUTC
	LD	A,(STAT_W)
	LD	(COL_REM),A
	LD	DE,STR_HDR_STAT
	CALL	EMIT_BUDGET_STR
	CALL	PAD_BUDGET_SPACES
RA_HDR_DONE:
	CALL	SET_INV_OFF

	; Row 2: Horizontal Separator with '+' at exact divider column(s)
	LD	H,2
	LD	L,1
	CALL	HOST_LOCATE
	LD	A,(TREE_W)
	CALL	EMIT_DASHES
	LD	A,'+'
	CALL	HOST_PUTC
	LD	A,(FILE_W)
	CALL	EMIT_DASHES
	LD	A,'+'
	CALL	HOST_PUTC
	LD	A,(FILE_W)
	CALL	EMIT_DASHES
	LD	A,(IS_WIDE)
	OR	A
	JR	Z,RA_DATA
	LD	A,'+'
	CALL	HOST_PUTC
	LD	A,(STAT_W)
	CALL	EMIT_DASHES

RA_DATA:
	; Rows 3 .. (HOST_ROWS - 1): Tree | Source | Dest [| Stats on 120x40]
	LD	A,(DATA_ROWS)
	LD	B,A
	LD	C,0			; C = screen row offset 0..DATA_ROWS-1
RA_ROW_LOOP:
	PUSH	BC
	LD	A,C
	ADD	A,3
	LD	H,A
	LD	L,1
	CALL	HOST_LOCATE
	CALL	RENDER_TREE_CELL
	CALL	SET_INV_OFF
	LD	A,'|'
	CALL	HOST_PUTC
	LD	A,1
	LD	(RENDER_PANE_ID),A
	CALL	RENDER_FILE_CELL
	CALL	SET_INV_OFF
	LD	A,'|'
	CALL	HOST_PUTC
	LD	A,2
	LD	(RENDER_PANE_ID),A
	CALL	SWAP_SRC_DST_STATE
	CALL	RENDER_FILE_CELL
	CALL	SWAP_SRC_DST_STATE
	LD	A,(IS_WIDE)
	OR	A
	JR	Z,RA_ROW_NEXT
	CALL	SET_INV_OFF
	LD	A,'|'
	CALL	HOST_PUTC
	CALL	RENDER_STAT_CELL
RA_ROW_NEXT:
	POP	BC
	INC	C
	DJNZ	RA_ROW_LOOP

	; Row HOST_ROWS: Inverse Status Bar
	LD	A,(HOST_ROWS)
	LD	H,A
	LD	L,1
	CALL	HOST_LOCATE
	CALL	SET_INV_ON
	LD	A,(HOST_COLS)
	LD	(COL_REM),A
	LD	A,(IS_WIDE)
	OR	A
	JR	Z,RA_ST80
	LD	B,20
RA_ST_LPAD:
	LD	A,' '
	CALL	EMIT_BUDGET_CHAR
	DJNZ	RA_ST_LPAD
RA_ST80:
	LD	DE,STR_STAT_PFX
	CALL	EMIT_BUDGET_STR
	LD	A,(IS_WIDE)
	OR	A
	LD	DE,STR_GEOM_80
	JR	Z,RA_ST_G
	LD	DE,STR_GEOM_120
RA_ST_G:
	CALL	EMIT_BUDGET_STR
	LD	A,(ACTIVE_PANE)
	CP	2
	JR	Z,RA_ST_DST
	LD	A,(IN_VFS_MODE)
	OR	A
	LD	DE,STR_STAT_MID
	JR	Z,RA_ST_M
	CP	2
	LD	DE,STR_STAT_VFS
	JR	NZ,RA_ST_M
	LD	DE,STR_STAT_CPN
RA_ST_M:
	CALL	EMIT_BUDGET_STR
	LD	A,(FILE_COUNT)
	LD	L,A
	LD	H,0
	CALL	EMIT_BUDGET_DEC16
	LD	DE,STR_STAT_FLS
	CALL	EMIT_BUDGET_STR
	LD	HL,(TAG_COUNT)
	JR	RA_ST_TAG_OUT
RA_ST_DST:
	LD	A,(DST_VFS_MODE)
	OR	A
	LD	DE,STR_STAT_MID
	JR	Z,RA_ST_DM
	CP	2
	LD	DE,STR_STAT_VFS
	JR	NZ,RA_ST_DM
	LD	DE,STR_STAT_CPN
RA_ST_DM:
	CALL	EMIT_BUDGET_STR
	LD	A,(DST_FILE_COUNT)
	LD	L,A
	LD	H,0
	CALL	EMIT_BUDGET_DEC16
	LD	DE,STR_STAT_FLS
	CALL	EMIT_BUDGET_STR
	LD	HL,(DST_TAG_COUNT)
RA_ST_TAG_OUT:
	CALL	EMIT_BUDGET_DEC16
	LD	DE,STR_STAT_TAG
	CALL	EMIT_BUDGET_STR
	CALL	PAD_BUDGET_SPACES
	CALL	SET_INV_OFF
	LD	A,1
	LD	(UI_READY),A
	XOR	A
	LD	(SPIN_ACTIVE),A
	RET

;------------------------------------------------------------------------------
; RENDER_TREE_CELL: Render Tree Pane row C (exact width TREE_W)
;------------------------------------------------------------------------------
RENDER_TREE_CELL:
	PUSH	BC
	LD	A,(TREE_W)
	LD	(COL_REM),A
	LD	A,(TREE_TOP)
	ADD	A,C
	LD	E,A			; E = tree index
	LD	A,(TREE_COUNT)
	CP	E
	JP	Z,RTC_EMPTY
	JP	C,RTC_EMPTY

	; Highlight if E == TREE_CUR
	LD	A,(TREE_CUR)
	CP	E
	JR	NZ,RTC_NORM
	LD	A,(ACTIVE_PANE)
	OR	A
	JR	NZ,RTC_NORM		; Only invert if Tree Pane active
	CALL	SET_INV_ON
RTC_NORM:
	; Look up (drive, user) at TREE_TABLE + E*2
	LD	L,E
	LD	H,0
	ADD	HL,HL
	LD	BC,TREE_TABLE
	ADD	HL,BC
	LD	D,(HL)			; D = drive 0..15 or 0xFF (VFS)
	INC	HL
	LD	E,(HL)			; E = user 0..15 or VFS unit

	; Check if VFS root node (D == 0xFF) or CPNET root node (D == 0xFE)
	LD	A,D
	CP	0FEH
	JR	Z,RTC_CPN_NODE
	CP	0FFH
	JR	NZ,RTC_CPM_NODE
	CALL	GET_ACTIVE_VFS_MODE
	CP	1
	LD	A,' '
	JR	NZ,RTC_VMK
	LD	A,'>'
RTC_VMK:
	CALL	EMIT_BUDGET_CHAR
	LD	A,(IS_NEXTCPM)
	OR	A
	JR	Z,RTC_VFS_ROMWBW
	LD	A,' '
	CALL	EMIT_BUDGET_CHAR
	LD	A,E
	ADD	A,'A'
	CALL	EMIT_BUDGET_CHAR
	LD	A,':'
	CALL	EMIT_BUDGET_CHAR
	JR	RTC_VFS_SLASH
RTC_VFS_ROMWBW:
	PUSH	DE
	LD	DE,STR_TREE_VFS
	CALL	EMIT_BUDGET_STR
	POP	DE
	LD	A,E
	ADD	A,'0'
	CALL	EMIT_BUDGET_CHAR
RTC_VFS_SLASH:
	LD	A,'/'
	CALL	EMIT_BUDGET_CHAR
	CALL	PAD_BUDGET_SPACES
	CALL	SET_INV_OFF
	POP	BC
	RET

RTC_CPN_NODE:
	CALL	GET_ACTIVE_VFS_MODE
	CP	2
	LD	A,' '
	JR	NZ,RTC_CMK
	LD	A,'>'
RTC_CMK:
	CALL	EMIT_BUDGET_CHAR
	LD	DE,STR_TREE_CPN
	CALL	EMIT_BUDGET_STR
	CALL	PAD_BUDGET_SPACES
	CALL	SET_INV_OFF
	POP	BC
	RET

RTC_CPM_NODE:
	; Marker: '>' if target pane is CP/M and matches (drive, user)
	CALL	GET_ACTIVE_VFS_MODE
	OR	A
	JR	NZ,RTC_SP
	CALL	IS_TARGET_PANE_DST
	JR	Z,RTC_CMP_DST
	LD	A,(CUR_DRIVE)
	CP	D
	JR	NZ,RTC_SP
	LD	A,(CUR_USER)
	CP	E
	JR	NZ,RTC_SP
	JR	RTC_IS_MATCH
RTC_CMP_DST:
	LD	A,(DST_DRIVE)
	CP	D
	JR	NZ,RTC_SP
	LD	A,(DST_USER)
	CP	E
	JR	NZ,RTC_SP
RTC_IS_MATCH:
	LD	A,'>'
	JR	RTC_MARK
RTC_SP:
	LD	A,' '
RTC_MARK:
	CALL	EMIT_BUDGET_CHAR
	; Indent user > 0 under current drive
	LD	A,E
	OR	A
	JR	Z,RTC_NO_IND
	LD	A,' '
	CALL	EMIT_BUDGET_CHAR
	LD	A,'+'
	CALL	EMIT_BUDGET_CHAR
	LD	A,'-'
	CALL	EMIT_BUDGET_CHAR
	JR	RTC_PRT_DU
RTC_NO_IND:
	LD	A,' '
	CALL	EMIT_BUDGET_CHAR
RTC_PRT_DU:
	LD	A,D
	ADD	A,'A'
	CALL	EMIT_BUDGET_CHAR
	LD	A,E
	CALL	EMIT_BUDGET_DEC2
	LD	A,':'
	CALL	EMIT_BUDGET_CHAR
	CALL	PAD_BUDGET_SPACES
	CALL	SET_INV_OFF
	POP	BC
	RET

RTC_EMPTY:
	CALL	SET_INV_OFF
	CALL	PAD_BUDGET_SPACES
	POP	BC
	RET

;------------------------------------------------------------------------------
; RENDER_FILE_CELL: Render File Pane row C (exact width FILE_W)
;------------------------------------------------------------------------------
RENDER_FILE_CELL:
	PUSH	BC
	LD	A,(FILE_W)
	LD	(COL_REM),A
	LD	A,(FILE_TOP)
	ADD	A,C
	LD	E,A			; E = file index
	LD	A,(FILE_COUNT)
	CP	E
	JP	Z,RFC_EMPTY
	JP	C,RFC_EMPTY

	; Highlight if E == FILE_CUR and ACTIVE_PANE == RENDER_PANE_ID
	LD	A,(FILE_CUR)
	CP	E
	JR	NZ,RFC_NORM
	LD	A,(RENDER_PANE_ID)
	LD	B,A
	LD	A,(ACTIVE_PANE)
	CP	B
	JR	NZ,RFC_NORM
	CALL	SET_INV_ON
RFC_NORM:
	LD	A,E
	CALL	GET_FILE_PTR		; HL -> FILE_ENTRY
	PUSH	HL
	POP	IX			; IX -> FILE_ENTRY

	; Col 0: space, Col 1: '*' if tagged else ' ', Col 2: space
	LD	A,' '
	CALL	EMIT_BUDGET_CHAR
	LD	A,(IX+FENT_FLAGS)
	AND	1
	LD	A,' '
	JR	Z,RFC_NTAG
	LD	A,'*'
RFC_NTAG:
	CALL	EMIT_BUDGET_CHAR
	LD	A,' '
	CALL	EMIT_BUDGET_CHAR

	; Display mixed-case LFN on NextCPM VFS (Src or Dst pane) when available
	LD	A,(IN_VFS_MODE)
	CP	1
	JR	NZ,RFC_83
	LD	A,(IX+FENT_LFN_IDX)
	CP	VFS_LFN_MAX
	JR	NC,RFC_83
	CALL	GET_LFN_PTR_A		; HL -> 24B null-terminated LFN
	LD	A,(HL)
	OR	A
	JR	Z,RFC_83
	LD	B,0
RFC_LFN_LP:
	LD	A,(HL)
	OR	A
	JR	Z,RFC_LFN_END
	CALL	EMIT_BUDGET_CHAR
	INC	HL
	INC	B
	LD	A,B
	CP	23
	JR	C,RFC_LFN_LP
RFC_LFN_END:
	LD	A,(IX+FENT_FLAGS)
	AND	FENT_IS_DIR
	JR	Z,RFC_LFN_DONE
RFC_LFN_PAD:
	LD	A,B
	CP	24
	JR	NC,RFC_LFN_DIR
	LD	A,' '
	CALL	EMIT_BUDGET_CHAR
	INC	B
	JR	RFC_LFN_PAD
RFC_LFN_DIR:
	LD	DE,STR_LFN_DIR
	CALL	EMIT_BUDGET_STR
RFC_LFN_DONE:
	CALL	PAD_BUDGET_SPACES
	CALL	SET_INV_OFF
	POP	BC
	RET

RFC_83:
	; 8-char filename
	PUSH	IX
	POP	HL
	LD	B,8
RFC_FN:
	LD	A,(HL)
	CALL	EMIT_BUDGET_CHAR
	INC	HL
	DJNZ	RFC_FN
	; Check if VFS directory entry (FENT_IS_DIR)
	LD	A,(IX+FENT_FLAGS)
	AND	FENT_IS_DIR
	JR	Z,RFC_REG_FILE
	LD	DE,STR_DIR_TAG
	CALL	EMIT_BUDGET_STR
	CALL	PAD_BUDGET_SPACES
	CALL	SET_INV_OFF
	POP	BC
	RET
RFC_REG_FILE:
	LD	A,'.'
	CALL	EMIT_BUDGET_CHAR
	LD	B,3
RFC_EXT:
	LD	A,(HL)
	CALL	EMIT_BUDGET_CHAR
	INC	HL
	DJNZ	RFC_EXT

	; Spacing + Size in KB
	LD	A,' '
	CALL	EMIT_BUDGET_CHAR
	LD	A,' '
	CALL	EMIT_BUDGET_CHAR
	LD	L,(IX+FENT_KB_LO)
	LD	H,(IX+FENT_KB_LO+1)
	CALL	EMIT_BUDGET_DEC5
	LD	DE,STR_KB_SFX
	CALL	EMIT_BUDGET_STR

	; Attributes: R/O or R/W
	LD	A,(IX+FENT_FLAGS)
	AND	2
	LD	DE,STR_ATTR_RW
	JR	Z,RFC_AT
	LD	DE,STR_ATTR_RO
RFC_AT:
	CALL	EMIT_BUDGET_STR
	CALL	PAD_BUDGET_SPACES
	CALL	SET_INV_OFF
	POP	BC
	RET

RFC_EMPTY:
	CALL	SET_INV_OFF
	; On row 0 if FILE_COUNT == 0, show "(No matching files)"
	LD	A,C
	OR	A
	JR	NZ,RFC_PAD
	LD	A,(FILE_COUNT)
	OR	A
	JR	NZ,RFC_PAD
	LD	DE,STR_NO_FILES
	CALL	EMIT_BUDGET_STR
RFC_PAD:
	CALL	PAD_BUDGET_SPACES
	POP	BC
	RET

;------------------------------------------------------------------------------
; RENDER_STAT_CELL: Render 120x40 right-side Stats Panel row C (width 28)
;------------------------------------------------------------------------------
RENDER_STAT_CELL:
	PUSH	BC
	LD	A,(STAT_W)
	LD	(COL_REM),A
	LD	A,C
	OR	A
	JR	Z,RSC_R0
	CP	1
	JR	Z,RSC_R1
	CP	2
	JR	Z,RSC_SEP
	CP	3
	JR	Z,RSC_R3
	CP	4
	JR	Z,RSC_R4
	CP	5
	JR	Z,RSC_SEP
	CP	6
	JP	Z,RSC_R6
	CP	7
	JP	Z,RSC_R7
	CP	8
	JR	Z,RSC_SEP
	CP	9
	JP	Z,RSC_R9
	CP	10
	JP	Z,RSC_R10
	CALL	PAD_BUDGET_SPACES
	POP	BC
	RET

RSC_R0:
	LD	DE,STR_ST_DRV
	CALL	EMIT_BUDGET_STR
	LD	A,(IN_VFS_MODE)
	OR	A
	JR	Z,RSC_R0_CPM
	CALL	EMIT_VFS_PREFIX
	LD	DE,VFS_PATH
	CALL	EMIT_BUDGET_STR
	JP	RSC_END
RSC_R0_CPM:
	LD	A,(CUR_DRIVE)
	ADD	A,'A'
	CALL	EMIT_BUDGET_CHAR
	LD	A,(CUR_USER)
	CALL	EMIT_BUDGET_DEC2
	LD	A,':'
	CALL	EMIT_BUDGET_CHAR
	JR	RSC_END
RSC_R1:
	LD	DE,STR_ST_MSK
	CALL	EMIT_BUDGET_STR
	LD	DE,FILTER_STR
	CALL	EMIT_BUDGET_STR
	JR	RSC_END
RSC_SEP:
	LD	A,(STAT_W)
	CALL	EMIT_DASHES
	POP	BC
	RET
RSC_R3:
	LD	DE,STR_ST_FLS
	CALL	EMIT_BUDGET_STR
	LD	A,(FILE_COUNT)
	LD	L,A
	LD	H,0
	CALL	EMIT_BUDGET_DEC16
	JR	RSC_END
RSC_R4:
	LD	DE,STR_ST_TKB
	CALL	EMIT_BUDGET_STR
	LD	HL,(TOTAL_KB)
	CALL	EMIT_BUDGET_DEC16
	LD	DE,STR_KB_ONLY
	CALL	EMIT_BUDGET_STR
	JR	RSC_END
RSC_R6:
	LD	DE,STR_ST_TAG
	CALL	EMIT_BUDGET_STR
	LD	HL,(TAG_COUNT)
	CALL	EMIT_BUDGET_DEC16
	JR	RSC_END
RSC_R7:
	LD	DE,STR_ST_GKB
	CALL	EMIT_BUDGET_STR
	LD	HL,(TAG_KB)
	CALL	EMIT_BUDGET_DEC16
	LD	DE,STR_KB_ONLY
	CALL	EMIT_BUDGET_STR
	JR	RSC_END
RSC_R9:
	LD	DE,STR_ST_H1
	CALL	EMIT_BUDGET_STR
	JR	RSC_END
RSC_R10:
	LD	DE,STR_ST_H2
	CALL	EMIT_BUDGET_STR
RSC_END:
	CALL	PAD_BUDGET_SPACES
	POP	BC
	RET

;==============================================================================
; Navigation & Command Handlers
;==============================================================================
HANDLE_VT100_SEQ:
	CP	'['
	JP	NZ,FM_MAIN_LOOP
	CALL	WAIT_KEY_BRIEF
	JP	C,FM_MAIN_LOOP
	CP	'A'
	JP	Z,ACT_NAV_UP
	CP	'B'
	JP	Z,ACT_NAV_DOWN
	CP	'C'
	JR	Z,HVS_RIGHT
	CP	'D'
	JR	Z,HVS_LEFT
	CP	'5'
	JR	Z,HVS_PGUP
	CP	'6'
	JR	Z,HVS_PGDN
	JP	FM_MAIN_LOOP
HVS_RIGHT:
	LD	A,(ACTIVE_PANE)
	CP	2
	JP	NC,FM_MAIN_LOOP
	INC	A
	LD	(ACTIVE_PANE),A
	LD	(LAST_FILE_PANE),A
	JP	FM_MAIN_LOOP
HVS_LEFT:
	LD	A,(ACTIVE_PANE)
	OR	A
	JP	Z,FM_MAIN_LOOP
	DEC	A
	LD	(ACTIVE_PANE),A
	OR	A
	JP	Z,FM_MAIN_LOOP
	LD	(LAST_FILE_PANE),A
	JP	FM_MAIN_LOOP
HVS_PGUP:
	CALL	WAIT_KEY_BRIEF		; Consume '~'
	JP	ACT_PGUP
HVS_PGDN:
	CALL	WAIT_KEY_BRIEF		; Consume '~'
	JP	ACT_PGDN

ACT_TOGGLE_PANE:
	LD	A,(ACTIVE_PANE)
	INC	A
	CP	3
	JR	C,ATP_OK
	XOR	A
ATP_OK:
	LD	(ACTIVE_PANE),A
	OR	A
	JP	Z,FM_MAIN_LOOP
	LD	(LAST_FILE_PANE),A
	JP	FM_MAIN_LOOP

ACT_SWAP_PANES:
	CALL	SWAP_SRC_DST_STATE
	CALL	BUILD_TREE_NODES
	JP	FM_MAIN_LOOP

ACT_NAV_UP:
	LD	A,(ACTIVE_PANE)
	OR	A
	JR	Z,ANU_TREE
	CP	2
	JR	NZ,ANU_FILE
	CALL	SWAP_SRC_DST_STATE
	CALL	ANU_DO_FILE
	CALL	SWAP_SRC_DST_STATE
	JP	FM_MAIN_LOOP
ANU_FILE:
	CALL	ANU_DO_FILE
	JP	FM_MAIN_LOOP
ANU_DO_FILE:
	LD	A,(FILE_CUR)
	OR	A
	RET	Z
	DEC	A
	LD	(FILE_CUR),A
	JP	ADJUST_FILE_SCROLL
ANU_TREE:
	LD	A,(TREE_CUR)
	OR	A
	JP	Z,FM_MAIN_LOOP
	DEC	A
	LD	(TREE_CUR),A
	CALL	ADJUST_TREE_SCROLL
	JP	FM_MAIN_LOOP

ACT_NAV_DOWN:
	LD	A,(ACTIVE_PANE)
	OR	A
	JR	Z,AND_TREE
	CP	2
	JR	NZ,AND_FILE
	CALL	SWAP_SRC_DST_STATE
	CALL	AND_DO_FILE
	CALL	SWAP_SRC_DST_STATE
	JP	FM_MAIN_LOOP
AND_FILE:
	CALL	AND_DO_FILE
	JP	FM_MAIN_LOOP
AND_DO_FILE:
	LD	A,(FILE_COUNT)
	OR	A
	RET	Z
	DEC	A
	LD	B,A
	LD	A,(FILE_CUR)
	CP	B
	RET	NC
	INC	A
	LD	(FILE_CUR),A
	JP	ADJUST_FILE_SCROLL
AND_TREE:
	LD	A,(TREE_COUNT)
	OR	A
	JP	Z,FM_MAIN_LOOP
	DEC	A
	LD	B,A
	LD	A,(TREE_CUR)
	CP	B
	JP	NC,FM_MAIN_LOOP
	INC	A
	LD	(TREE_CUR),A
	CALL	ADJUST_TREE_SCROLL
	JP	FM_MAIN_LOOP

ACT_PGUP:
	LD	A,(ACTIVE_PANE)
	OR	A
	JR	Z,APU_TREE
	LD	HL,DO_PGUP_FILE
	JP	DISPATCH_ACTIVE_PANE
DO_PGUP_FILE:
	LD	A,(DATA_ROWS)
	LD	B,A
	LD	A,(FILE_CUR)
	SUB	B
	JR	NC,APU_FOK
	XOR	A
APU_FOK:
	LD	(FILE_CUR),A
	JP	ADJUST_FILE_SCROLL
APU_TREE:
	LD	A,(DATA_ROWS)
	LD	B,A
	LD	A,(TREE_CUR)
	SUB	B
	JR	NC,APU_TOK
	XOR	A
APU_TOK:
	LD	(TREE_CUR),A
	CALL	ADJUST_TREE_SCROLL
	JP	FM_MAIN_LOOP

ACT_PGDN:
	LD	A,(ACTIVE_PANE)
	OR	A
	JR	Z,APD_TREE
	LD	HL,DO_PGDN_FILE
	JP	DISPATCH_ACTIVE_PANE
DO_PGDN_FILE:
	LD	A,(DATA_ROWS)
	LD	B,A
	LD	A,(FILE_COUNT)
	OR	A
	RET	Z
	DEC	A
	LD	C,A
	LD	A,(FILE_CUR)
	ADD	A,B
	JR	C,APD_FCLAMP
	CP	C
	JR	C,APD_FOK
APD_FCLAMP:
	LD	A,C
APD_FOK:
	LD	(FILE_CUR),A
	JP	ADJUST_FILE_SCROLL
APD_TREE:
	LD	A,(DATA_ROWS)
	LD	B,A
	LD	A,(TREE_COUNT)
	OR	A
	JP	Z,FM_MAIN_LOOP
	DEC	A
	LD	C,A
	LD	A,(TREE_CUR)
	ADD	A,B
	JR	C,APD_TCLAMP
	CP	C
	JR	C,APD_TOK
APD_TCLAMP:
	LD	A,C
APD_TOK:
	LD	(TREE_CUR),A
	CALL	ADJUST_TREE_SCROLL
	JP	FM_MAIN_LOOP

ADJUST_FILE_SCROLL:
	LD	A,(FILE_CUR)
	LD	B,A
	LD	A,(FILE_TOP)
	CP	B
	JR	C,AFS_CHK_BOT
	JR	Z,AFS_CHK_BOT
	LD	A,B
	LD	(FILE_TOP),A
	RET
AFS_CHK_BOT:
	LD	A,(DATA_ROWS)
	LD	C,A
	LD	A,(FILE_TOP)
	ADD	A,C
	DEC	A
	CP	B
	RET	NC
	LD	A,B
	SUB	C
	INC	A
	LD	(FILE_TOP),A
	RET

ADJUST_TREE_SCROLL:
	LD	A,(TREE_CUR)
	LD	B,A
	LD	A,(TREE_TOP)
	CP	B
	JR	C,ATS_CHK_BOT
	JR	Z,ATS_CHK_BOT
	LD	A,B
	LD	(TREE_TOP),A
	RET
ATS_CHK_BOT:
	LD	A,(DATA_ROWS)
	LD	C,A
	LD	A,(TREE_TOP)
	ADD	A,C
	DEC	A
	CP	B
	RET	NC
	LD	A,B
	SUB	C
	INC	A
	LD	(TREE_TOP),A
	RET

;------------------------------------------------------------------------------
; ACT_ENTER: Select Drive/User in Tree Pane, or Quick-View in File Pane
;------------------------------------------------------------------------------
ACT_ENTER:
	LD	A,(ACTIVE_PANE)
	OR	A
	JP	NZ,AE_FILE_PANE
	LD	A,(TREE_COUNT)
	OR	A
	JP	Z,FM_MAIN_LOOP
	LD	A,(TREE_CUR)
	LD	L,A
	LD	H,0
	ADD	HL,HL
	LD	DE,TREE_TABLE
	ADD	HL,DE
	LD	A,(HL)
	INC	HL
	LD	E,(HL)
	CP	0FEH
	JP	Z,TRY_ACTIVATE_CPNET
	CP	0FFH
	JR	NZ,AE_TREE_CPM
	; Select VFS volume root for LAST_FILE_PANE (Src or Dst)
	LD	A,E
	LD	(VFS_DEF_UNIT),A
	LD	A,(LAST_FILE_PANE)
	CP	2
	JR	NZ,AE_VFS_SRC
	LD	A,1
	LD	(DST_VFS_MODE),A
	LD	A,E
	LD	(DST_VFS_UNIT),A
	LD	HL,DST_VFS_PATH
	LD	(HL),'/'
	INC	HL
	LD	(HL),0
	CALL	BUILD_TREE_NODES
	CALL	SCAN_DST_DIR
	LD	A,2
	LD	(ACTIVE_PANE),A
	JP	FM_MAIN_LOOP
AE_VFS_SRC:
	LD	A,1
	LD	(IN_VFS_MODE),A
	LD	A,E
	LD	(VFS_UNIT),A
	LD	HL,VFS_PATH
	LD	(HL),'/'
	INC	HL
	LD	(HL),0
	CALL	BUILD_TREE_NODES
	CALL	SCAN_CUR_DIR
	LD	A,1
	LD	(ACTIVE_PANE),A
	JP	FM_MAIN_LOOP
AE_TREE_CPM:
	LD	B,A			; B = drive, E = user
	CALL	SET_KNOWN_DRIVE_BIT
	LD	A,(LAST_FILE_PANE)
	CP	2
	JR	NZ,AE_TREE_SRC
	LD	A,B
	LD	(DST_DRIVE),A
	LD	A,E
	LD	(DST_USER),A
	XOR	A
	LD	(DST_VFS_MODE),A
	CALL	BUILD_TREE_NODES
	CALL	SCAN_DST_DIR
	LD	A,2
	LD	(ACTIVE_PANE),A
	JP	FM_MAIN_LOOP
AE_TREE_SRC:
	LD	A,B
	LD	(CUR_DRIVE),A
	LD	A,E
	LD	(CUR_USER),A
	XOR	A
	LD	(IN_VFS_MODE),A
	CALL	BUILD_TREE_NODES
	CALL	SCAN_CUR_DIR
	LD	A,1
	LD	(ACTIVE_PANE),A
	JP	FM_MAIN_LOOP

AE_FILE_PANE:
	LD	HL,DO_FILE_ENTER
	JP	DISPATCH_ACTIVE_PANE
DO_FILE_ENTER:
	LD	A,(IN_VFS_MODE)
	OR	A
	JP	Z,DO_VIEW_FILE
	LD	A,(FILE_COUNT)
	OR	A
	RET	Z
	LD	A,(FILE_CUR)
	CALL	GET_FILE_PTR
	PUSH	HL
	POP	IX
	LD	A,(IX+FENT_FLAGS)
	AND	FENT_IS_DIR
	JP	Z,DO_VIEW_FILE
	; Directory entry in VFS: ".." ascends, otherwise descend
	LD	A,(IX+0)
	CP	'.'
	JR	NZ,AE_VFS_PUSH
	LD	A,(IX+1)
	CP	'.'
	JR	NZ,AE_VFS_PUSH
	CALL	VFS_PATH_POP
	JP	SCAN_CUR_DIR
AE_VFS_PUSH:
	PUSH	IX
	POP	HL
	CALL	VFS_PATH_PUSH
	JP	SCAN_CUR_DIR

;------------------------------------------------------------------------------
; Tagging: Toggle, Tag All, Untag All
;------------------------------------------------------------------------------
ACT_TAG_TOGGLE:
	LD	HL,DO_TAG_TOGGLE
	JP	DISPATCH_ACTIVE_PANE
DO_TAG_TOGGLE:
	LD	A,(FILE_COUNT)
	OR	A
	RET	Z
	LD	A,(FILE_CUR)
	CALL	GET_FILE_PTR
	PUSH	HL
	POP	IX
	LD	A,(IX+FENT_FLAGS)
	XOR	1
	LD	(IX+FENT_FLAGS),A
	CALL	RECALC_TAG_STATS
	; Advance cursor by 1 row if not at bottom
	LD	A,(FILE_COUNT)
	DEC	A
	LD	B,A
	LD	A,(FILE_CUR)
	CP	B
	RET	NC
	INC	A
	LD	(FILE_CUR),A
	JP	ADJUST_FILE_SCROLL

ACT_TAG_ALL:
	LD	HL,DO_TAG_ALL
	JP	DISPATCH_ACTIVE_PANE
DO_TAG_ALL:
	LD	A,(FILE_COUNT)
	OR	A
	RET	Z
	LD	B,A
	LD	C,0
ATA_LOOP:
	PUSH	BC
	LD	A,C
	CALL	GET_FILE_PTR
	LD	DE,FENT_FLAGS
	ADD	HL,DE
	LD	A,(HL)
	OR	1
	LD	(HL),A
	POP	BC
	INC	C
	DJNZ	ATA_LOOP
	JP	RECALC_TAG_STATS

ACT_UNTAG_ALL:
	LD	HL,DO_UNTAG_ALL
	JP	DISPATCH_ACTIVE_PANE
DO_UNTAG_ALL:
	LD	A,(FILE_COUNT)
	OR	A
	RET	Z
	LD	B,A
	LD	C,0
AUA_LOOP:
	PUSH	BC
	LD	A,C
	CALL	GET_FILE_PTR
	LD	DE,FENT_FLAGS
	ADD	HL,DE
	LD	A,(HL)
	AND	0FEH
	LD	(HL),A
	POP	BC
	INC	C
	DJNZ	AUA_LOOP
	JP	RECALC_TAG_STATS

RECALC_TAG_STATS:
	LD	HL,0
	LD	(TAG_COUNT),HL
	LD	(TAG_KB),HL
	LD	A,(FILE_COUNT)
	OR	A
	RET	Z
	LD	B,A
	LD	C,0
RTS_LOOP:
	PUSH	BC
	LD	A,C
	CALL	GET_FILE_PTR
	PUSH	HL
	POP	IX
	LD	A,(IX+FENT_FLAGS)
	AND	1
	JR	Z,RTS_NEXT
	LD	HL,(TAG_COUNT)
	INC	HL
	LD	(TAG_COUNT),HL
	LD	E,(IX+FENT_KB_LO)
	LD	D,(IX+FENT_KB_LO+1)
	LD	HL,(TAG_KB)
	ADD	HL,DE
	LD	(TAG_KB),HL
RTS_NEXT:
	POP	BC
	INC	C
	DJNZ	RTS_LOOP
	RET

;------------------------------------------------------------------------------
; ACT_SORT_CYCLE: Cycle 0=Name -> 1=Ext -> 2=Size
;------------------------------------------------------------------------------
ACT_SORT_CYCLE:
	LD	A,(SORT_MODE)
	INC	A
	CP	3
	JR	C,ASC_OK
	XOR	A
ASC_OK:
	LD	(SORT_MODE),A
	CALL	SORT_FILES
	CALL	SWAP_SRC_DST_STATE
	CALL	SORT_FILES
	CALL	SWAP_SRC_DST_STATE
	JP	FM_MAIN_LOOP

;------------------------------------------------------------------------------
; ACT_FILTER: Prompt for wildcard mask (e.g. *.PRL) and re-scan
;------------------------------------------------------------------------------
ACT_FILTER:
	LD	DE,STR_PRM_FILT
	LD	HL,INPUT_BUF
	LD	B,12
	CALL	PROMPT_LINE_MODAL
	JP	C,FM_MAIN_LOOP
	LD	A,(INPUT_BUF)
	OR	A
	JR	NZ,AF_COPY
	; Empty -> reset to "*.*"
	LD	HL,FILTER_STR
	LD	(HL),'*'
	INC	HL
	LD	(HL),'.'
	INC	HL
	LD	(HL),'*'
	INC	HL
	LD	(HL),0
	JR	AF_APPLY
AF_COPY:
	LD	HL,INPUT_BUF
	LD	DE,FILTER_STR
	LD	BC,13
	LDIR
AF_APPLY:
	CALL	BUILD_FILTER_FCB
	CALL	SCAN_CUR_DIR
	CALL	SCAN_DST_DIR
	JP	FM_MAIN_LOOP

;------------------------------------------------------------------------------
; BUILD_FILTER_FCB: Parse FILTER_STR into 11-byte CP/M wildcard FILTER_FCB
;------------------------------------------------------------------------------
BUILD_FILTER_FCB:
	LD	HL,FILTER_FCB
	LD	B,11
	LD	A,' '
BFF_CLR:
	LD	(HL),A
	INC	HL
	DJNZ	BFF_CLR

	LD	HL,FILTER_STR
	LD	DE,FILTER_FCB
	LD	B,8
BFF_N:
	LD	A,(HL)
	OR	A
	RET	Z
	INC	HL
	CP	'.'
	JR	Z,BFF_EXT_START
	CP	'*'
	JR	Z,BFF_N_STAR
	CALL	TO_UPPER_A
	LD	(DE),A
	INC	DE
	DJNZ	BFF_N
	; Skip until '.' or null
BFF_SKIP:
	LD	A,(HL)
	OR	A
	RET	Z
	INC	HL
	CP	'.'
	JR	Z,BFF_EXT_START
	JR	BFF_SKIP
BFF_N_STAR:
	LD	A,'?'
BFF_NS_LP:
	LD	(DE),A
	INC	DE
	DJNZ	BFF_NS_LP
	JR	BFF_SKIP
BFF_EXT_START:
	LD	DE,FILTER_FCB+8
	LD	B,3
BFF_E:
	LD	A,(HL)
	OR	A
	RET	Z
	INC	HL
	CP	'*'
	JR	Z,BFF_E_STAR
	CALL	TO_UPPER_A
	LD	(DE),A
	INC	DE
	DJNZ	BFF_E
	RET
BFF_E_STAR:
	LD	A,'?'
BFF_ES_LP:
	LD	(DE),A
	INC	DE
	DJNZ	BFF_ES_LP
	RET

;------------------------------------------------------------------------------
; ACT_LOG_DRIVE: Prompt for drive letter A..P (and optional user 0..15)
;------------------------------------------------------------------------------
ACT_LOG_DRIVE:
	LD	DE,STR_PRM_DRV
	LD	HL,INPUT_BUF
	LD	B,10
	CALL	PROMPT_LINE_MODAL
	JP	C,FM_MAIN_LOOP
	LD	A,(INPUT_BUF)
	OR	A
	JP	Z,FM_MAIN_LOOP
	CALL	TO_UPPER_A
	; Check CPNET: volume switch ("CPN..." / "CPNET" / "CPNET:")
	CP	'C'
	JR	NZ,ALD_CHK_VFS
	LD	A,(INPUT_BUF+1)
	CALL	TO_UPPER_A
	CP	'P'
	JR	NZ,ALD_RESTORE_C
	LD	A,(INPUT_BUF+2)
	CALL	TO_UPPER_A
	CP	'N'
	JP	Z,TRY_ACTIVATE_CPNET
ALD_RESTORE_C:
	LD	A,'C'
ALD_CHK_VFS:
	; Check VFS volume switch ("VFS" or "U<0..7>")
	CP	'V'
	JR	Z,ALD_VFS
	CP	'U'
	JR	NZ,ALD_CPM
ALD_VFS:
	LD	B,A
	LD	A,(VFS_AVAIL)
	OR	A
	JP	Z,FM_MAIN_LOOP
	LD	A,(VFS_DEF_UNIT)
	LD	C,A			; C = default VFS unit
	LD	A,B
	CP	'U'
	JR	NZ,ALD_VFS_GO_C
	LD	A,(INPUT_BUF+1)
	CP	'0'
	JR	C,ALD_VFS_GO_C
	CP	'8'
	JR	NC,ALD_VFS_GO_C
	SUB	'0'
	LD	C,A
ALD_VFS_GO_C:
	LD	A,C
	LD	(VFS_DEF_UNIT),A
	CALL	IS_TARGET_PANE_DST
	JR	Z,ALD_VFS_DST
	LD	A,1
	LD	(IN_VFS_MODE),A
	LD	(ACTIVE_PANE),A
	LD	(LAST_FILE_PANE),A
	LD	A,C
	LD	(VFS_UNIT),A
	LD	HL,VFS_PATH
	LD	(HL),'/'
	INC	HL
	LD	(HL),0
	CALL	BUILD_TREE_NODES
	CALL	SCAN_CUR_DIR
	JP	FM_MAIN_LOOP
ALD_VFS_DST:
	LD	A,1
	LD	(DST_VFS_MODE),A
	LD	A,2
	LD	(ACTIVE_PANE),A
	LD	(LAST_FILE_PANE),A
	LD	A,C
	LD	(DST_VFS_UNIT),A
	LD	HL,DST_VFS_PATH
	LD	(HL),'/'
	INC	HL
	LD	(HL),0
	CALL	BUILD_TREE_NODES
	CALL	SCAN_DST_DIR
	JP	FM_MAIN_LOOP
ALD_CPM:
	CP	'A'
	JP	C,FM_MAIN_LOOP
	CP	'P'+1
	JP	NC,FM_MAIN_LOOP
	SUB	'A'
	; On NextCPM, route native NextZXOS drives (C:, D:, M:) via NEXTFS VFS
	LD	C,A
	LD	A,(IS_NEXTCPM)
	OR	A
	LD	A,C
	JR	Z,ALD_CPM_STD
	CP	2			; C: (SD card slot 0)
	JR	Z,ALD_NEXT_VFS
	CP	3			; D: (SD card slot 1)
	JR	Z,ALD_NEXT_VFS
	CP	12			; M: (RAM disk)
	JR	NZ,ALD_CPM_STD
ALD_NEXT_VFS:
	LD	C,A
	LD	A,(VFS_AVAIL)
	OR	A
	JP	Z,FM_MAIN_LOOP		; Avoid CP/M BDOS select error
	JR	ALD_VFS_GO_C
ALD_CPM_STD:
	LD	(TMP_LOG_DRV),A
	CALL	SET_KNOWN_DRIVE_BIT
	; Optional user digits after drive letter (e.g. J1)
	LD	HL,INPUT_BUF+1
	LD	A,(HL)
	CP	'0'
	JR	C,ALD_U0
	CP	'9'+1
	JR	NC,ALD_U0
	SUB	'0'
	LD	B,A
	INC	HL
	LD	A,(HL)
	CP	'0'
	JR	C,ALD_SETU
	CP	'9'+1
	JR	NC,ALD_SETU
	SUB	'0'
	LD	C,A
	LD	A,B
	ADD	A,A			; *2
	LD	B,A
	ADD	A,A			; *4
	ADD	A,A			; *8
	ADD	A,B			; *10
	ADD	A,C
	CP	16
	JR	NC,ALD_U0
	LD	B,A
	JR	ALD_SETU
ALD_U0:
	LD	B,0
ALD_SETU:
	CALL	IS_TARGET_PANE_DST
	JR	NZ,ALD_TO_SRC
	LD	A,(TMP_LOG_DRV)
	LD	(DST_DRIVE),A
	LD	A,B
	LD	(DST_USER),A
	XOR	A
	LD	(DST_VFS_MODE),A
	LD	A,2
	LD	(ACTIVE_PANE),A
	LD	(LAST_FILE_PANE),A
	CALL	BUILD_TREE_NODES
	CALL	SCAN_DST_DIR
	JP	FM_MAIN_LOOP
ALD_TO_SRC:
	LD	A,(TMP_LOG_DRV)
	LD	(CUR_DRIVE),A
	LD	A,B
	LD	(CUR_USER),A
	XOR	A
	LD	(IN_VFS_MODE),A
	LD	A,1
	LD	(ACTIVE_PANE),A
	LD	(LAST_FILE_PANE),A
	CALL	BUILD_TREE_NODES
	CALL	SCAN_CUR_DIR
	JP	FM_MAIN_LOOP

;------------------------------------------------------------------------------
; ACT_EDIT_FILE: Open highlighted file directly in SE.COM via Host API +119
;------------------------------------------------------------------------------
ACT_EDIT_FILE:
	LD	HL,DO_EDIT_FILE
	JP	DISPATCH_ACTIVE_PANE
DO_EDIT_FILE:
	LD	A,(FILE_COUNT)
	OR	A
	RET	Z
	LD	A,(IN_VFS_MODE)
	OR	A
	JR	Z,AEF_CPM
	; VFS file edit via Host API +119 (A=1, B=VFS_UNIT, path in FAR_DMA)
	LD	A,(FILE_CUR)
	CALL	GET_FILE_PTR
	PUSH	HL
	POP	IX
	LD	A,(IX+FENT_FLAGS)
	AND	FENT_IS_DIR
	RET	NZ
	CALL	BUILD_VFS_FULL_PATH
	LD	A,(VFS_UNIT)
	LD	B,A
	LD	A,1			; A = 1 (VFS file)
	CALL	HOST_OPEN_TARGET
	JR	NC,AEF_OK
	LD	DE,(FAR_DMA_PTR)
	LD	C,26
	JP	HOST_BDOS
AEF_CPM:
	; Format "D<user>:NAME.EXT\0" into FAR_BDOS_DMA (Common RAM)
	CALL	GET_FAR_PTRS
	LD	DE,(FAR_DMA_PTR)
	LD	A,(CUR_DRIVE)
	ADD	A,'A'
	LD	(DE),A
	INC	DE
	LD	A,(CUR_USER)
	CALL	WRITE_DEC_TO_DE
	LD	A,':'
	LD	(DE),A
	INC	DE
	LD	A,(FILE_CUR)
	CALL	GET_FILE_PTR		; HL -> FILE_ENTRY
	CALL	WRITE_FNAME_TO_DE
	XOR	A
	LD	(DE),A			; Null terminator

	; Invoke Host API +119 (TRAMP_OPEN_FILE_TARGET)
	XOR	A			; A = 0 (CP/M file)
	CALL	HOST_OPEN_TARGET
	JR	NC,AEF_OK
	; Restore Common RAM DMA for FILEMGR if cancelled or failed
	LD	DE,(FAR_DMA_PTR)
	LD	C,26
	JP	HOST_BDOS
AEF_OK:
	; Success! Return A = 3 (EPT_DOC_LOADED) to enter Editor Mode!
	LD	A,3
	LD	(RETURN_CODE),A
	RET

;------------------------------------------------------------------------------
; ACT_VIEW_FILE: Built-in ASCII / 16-Byte Hex Quick Viewer
;------------------------------------------------------------------------------
ACT_VIEW_FILE:
	LD	HL,DO_VIEW_FILE
	JP	DISPATCH_ACTIVE_PANE
DO_VIEW_FILE:
	LD	A,(FILE_COUNT)
	OR	A
	RET	Z
	LD	A,(IN_VFS_MODE)
	OR	A
	JP	NZ,VFS_VIEW_FILE
	LD	A,(CUR_USER)
	LD	E,A
	LD	C,32
	CALL	HOST_BDOS
	LD	A,(FILE_CUR)
	CALL	GET_FILE_PTR
	CALL	COPY_ENTRY_TO_FCB
	LD	DE,(FAR_FCB_PTR)
	LD	C,15			; BDOS Open File
	CALL	HOST_BDOS
	CP	0FFH
	RET	Z

	; Read up to 24 sectors (3,072 bytes) into VIEW_BUF
	LD	HL,VIEW_BUF
	LD	(VIEW_LEN),HL		; Temp save start
	LD	B,24
AVF_READ:
	PUSH	BC
	PUSH	HL
	LD	DE,(FAR_FCB_PTR)
	LD	C,20			; BDOS Read Sequential
	CALL	HOST_BDOS
	POP	DE
	POP	BC
	OR	A
	JR	NZ,AVF_EOF
	PUSH	BC
	LD	HL,(FAR_DMA_PTR)
	LD	BC,128
	LDIR
	EX	DE,HL
	POP	BC
	DJNZ	AVF_READ
AVF_EOF:
	LD	DE,VIEW_BUF
	OR	A
	SBC	HL,DE
	LD	(VIEW_LEN),HL
	LD	DE,(FAR_FCB_PTR)
	LD	C,16			; BDOS Close
	CALL	HOST_BDOS

	XOR	A
	LD	(VIEW_HEX),A
	LD	HL,0
	LD	(VIEW_OFF),HL

AVF_LOOP:
	CALL	RENDER_VIEWER
	CALL	HOST_GETKEY
	CP	27
	JR	NZ,AVF_K2
	CALL	WAIT_KEY_BRIEF
	RET	C			; ESC exits viewer
	CP	'['
	JR	NZ,AVF_LOOP
	CALL	WAIT_KEY_BRIEF
	JR	C,AVF_LOOP
	CP	'A'
	JR	Z,AVF_UP
	CP	'B'
	JR	Z,AVF_DOWN
	JR	AVF_LOOP
AVF_K2:
	CALL	TO_UPPER_A
	CP	'Q'
	RET	Z
	CP	'H'
	JR	Z,AVF_TOG_HEX
	CP	' '
	JR	Z,AVF_DOWN
	JR	AVF_LOOP

AVF_TOG_HEX:
	LD	A,(VIEW_HEX)
	XOR	1
	LD	(VIEW_HEX),A
	LD	HL,0
	LD	(VIEW_OFF),HL
	JR	AVF_LOOP

AVF_UP:
	LD	HL,(VIEW_OFF)
	LD	DE,128
	OR	A
	SBC	HL,DE
	JR	NC,AVF_UOK
	LD	HL,0
AVF_UOK:
	LD	(VIEW_OFF),HL
	JR	AVF_LOOP

AVF_DOWN:
	LD	HL,(VIEW_OFF)
	LD	DE,128
	ADD	HL,DE
	LD	DE,(VIEW_LEN)
	OR	A
	SBC	HL,DE
	JR	NC,AVF_LOOP
	ADD	HL,DE
	LD	(VIEW_OFF),HL
	JR	AVF_LOOP

RENDER_VIEWER:
	CALL	SET_INV_OFF
	LD	H,1
	LD	L,1
	CALL	HOST_LOCATE
	CALL	SET_INV_ON
	LD	A,(HOST_COLS)
	LD	(COL_REM),A
	LD	DE,STR_VIEW_HDR
	CALL	EMIT_BUDGET_STR
	LD	A,(VIEW_HEX)
	OR	A
	LD	DE,STR_MODE_ASC
	JR	Z,RV_M
	LD	DE,STR_MODE_HEX
RV_M:
	CALL	EMIT_BUDGET_STR
	CALL	PAD_BUDGET_SPACES
	CALL	SET_INV_OFF

	LD	A,(HOST_ROWS)
	SUB	2
	LD	B,A			; Visible lines
	LD	C,2			; Screen row 2..HOST_ROWS-1
	LD	HL,VIEW_BUF
	LD	DE,(VIEW_OFF)
	ADD	HL,DE
	LD	(VIEW_PTR),HL
	LD	HL,(VIEW_LEN)
	OR	A
	SBC	HL,DE
	JR	NC,RV_REM_OK
	LD	HL,0
RV_REM_OK:
	LD	(VIEW_REM),HL

RV_LINE_LOOP:
	PUSH	BC
	LD	H,C
	LD	L,1
	CALL	HOST_LOCATE
	LD	A,(HOST_COLS)
	LD	(COL_REM),A
	LD	A,(VIEW_HEX)
	OR	A
	JR	NZ,RV_HEX_ROW
	; ASCII row: emit up to HOST_COLS or until LF
	LD	HL,(VIEW_PTR)
	LD	DE,(VIEW_REM)
RV_ASC_CH:
	LD	A,D
	OR	E
	JR	Z,RV_ASC_DONE
	LD	A,(COL_REM)
	OR	A
	JR	Z,RV_ASC_SKIP_EOL
	LD	A,(HL)
	INC	HL
	DEC	DE
	CP	1AH			; CP/M EOF
	JR	Z,RV_ASC_EOF
	CP	13
	JR	Z,RV_ASC_CH
	CP	10
	JR	Z,RV_ASC_DONE
	CALL	EMIT_BUDGET_CHAR
	JR	RV_ASC_CH
RV_ASC_SKIP_EOL:
	LD	A,D
	OR	E
	JR	Z,RV_ASC_DONE
	LD	A,(HL)
	INC	HL
	DEC	DE
	CP	10
	JR	NZ,RV_ASC_SKIP_EOL
	JR	RV_ASC_DONE
RV_ASC_EOF:
	LD	DE,0
RV_ASC_DONE:
	LD	(VIEW_PTR),HL
	LD	(VIEW_REM),DE
	CALL	PAD_BUDGET_SPACES
	POP	BC
	INC	C
	DJNZ	RV_LINE_LOOP
	JR	RV_FOOTER

RV_HEX_ROW:
	; 16 bytes per row: "XXXX: HH HH ...  |................|"
	LD	DE,(VIEW_REM)
	LD	A,D
	OR	E
	JR	Z,RV_HEX_PAD
	LD	HL,(VIEW_PTR)
	LD	DE,VIEW_BUF
	OR	A
	SBC	HL,DE
	CALL	EMIT_BUDGET_HEX16
	LD	A,':'
	CALL	EMIT_BUDGET_CHAR
	LD	A,' '
	CALL	EMIT_BUDGET_CHAR
	LD	HL,(VIEW_PTR)
	LD	DE,(VIEW_REM)
	PUSH	HL
	PUSH	DE
	LD	B,16
RV_HX_B:
	LD	A,D
	OR	E
	JR	Z,RV_HX_SP
	LD	A,(HL)
	INC	HL
	DEC	DE
	CALL	EMIT_BUDGET_HEX8
	LD	A,' '
	CALL	EMIT_BUDGET_CHAR
	DJNZ	RV_HX_B
	JR	RV_HX_ASC
RV_HX_SP:
	LD	A,' '
	CALL	EMIT_BUDGET_CHAR
	LD	A,' '
	CALL	EMIT_BUDGET_CHAR
	LD	A,' '
	CALL	EMIT_BUDGET_CHAR
	DJNZ	RV_HX_SP
RV_HX_ASC:
	LD	A,'|'
	CALL	EMIT_BUDGET_CHAR
	POP	DE
	POP	HL
	LD	B,16
RV_HX_C:
	LD	A,D
	OR	E
	JR	Z,RV_HX_CDONE
	LD	A,(HL)
	INC	HL
	DEC	DE
	CALL	EMIT_BUDGET_CHAR
	DJNZ	RV_HX_C
RV_HX_CDONE:
	LD	(VIEW_PTR),HL
	LD	(VIEW_REM),DE
	LD	A,'|'
	CALL	EMIT_BUDGET_CHAR
RV_HEX_PAD:
	CALL	PAD_BUDGET_SPACES
	POP	BC
	INC	C
	DEC	B
	JP	NZ,RV_LINE_LOOP

RV_FOOTER:
	LD	A,(HOST_ROWS)
	LD	H,A
	LD	L,1
	CALL	HOST_LOCATE
	CALL	SET_INV_ON
	LD	A,(HOST_COLS)
	LD	(COL_REM),A
	LD	DE,STR_VIEW_FTR
	CALL	EMIT_BUDGET_STR
	CALL	PAD_BUDGET_SPACES
	CALL	SET_INV_OFF
	RET

;------------------------------------------------------------------------------
; ACT_RENAME_FILE: Rename highlighted file via BDOS 23
;------------------------------------------------------------------------------
ACT_RENAME_FILE:
	LD	HL,DO_RENAME_FILE
	JP	DISPATCH_ACTIVE_PANE
DO_RENAME_FILE:
	LD	A,(IN_VFS_MODE)
	CP	2
	JP	Z,CPNET_RENAME_FILE
	OR	A
	RET	NZ
	LD	A,(FILE_COUNT)
	OR	A
	RET	Z
	; Guard: refuse renaming CP/M Read-Only (R/O) file before BDOS 23
	LD	A,(FILE_CUR)
	CALL	GET_FILE_PTR
	PUSH	HL
	POP	IX
	LD	A,(IX+FENT_FLAGS)
	AND	2
	JR	Z,ARF_NOT_RO
	LD	DE,STR_RO_TITLE
	LD	HL,STR_RO_L1
	LD	BC,STR_RO_L2
	JP	SHOW_MSG_MODAL
ARF_NOT_RO:
	LD	DE,STR_PRM_REN
	LD	HL,INPUT_BUF
	LD	B,12
	CALL	PROMPT_LINE_MODAL
	RET	C
	LD	A,(INPUT_BUF)
	OR	A
	RET	Z

	LD	A,(CUR_USER)
	LD	E,A
	LD	C,32
	CALL	HOST_BDOS
	LD	A,(FILE_CUR)
	CALL	GET_FILE_PTR
	CALL	COPY_ENTRY_TO_FCB
	; Populate new 11-byte name at FAR_FCB + 17 (drive at +16 = 0)
	LD	HL,(FAR_FCB_PTR)
	LD	DE,16
	ADD	HL,DE
	LD	(HL),0
	INC	HL
	EX	DE,HL
	LD	HL,INPUT_BUF
	CALL	PARSE_83_TO_DE
	LD	DE,STR_SPIN_REN
	CALL	SPIN_START
	LD	DE,(FAR_FCB_PTR)
	LD	C,23			; BDOS Rename File
	CALL	HOST_BDOS
	CALL	SPIN_TICK
	CALL	SPIN_STOP
	CP	0FFH
	JR	NZ,ARF_REN_OK
	LD	DE,STR_REN_ERR_T
	LD	HL,STR_REN_ERR_1
	LD	BC,STR_REN_ERR_2
	CALL	SHOW_MSG_MODAL
ARF_REN_OK:
	LD	A,1
	LD	(DAP_SYNC_NEEDED),A
	JP	SCAN_CUR_DIR

;------------------------------------------------------------------------------
; ACT_DELETE_FILES: Delete tagged files (or highlighted file) with confirm
;------------------------------------------------------------------------------
ACT_DELETE_FILES:
	LD	HL,DO_DELETE_FILES
	JP	DISPATCH_ACTIVE_PANE
DO_DELETE_FILES:
	LD	A,(IN_VFS_MODE)
	CP	2
	JP	Z,CPNET_DELETE_FILE
	OR	A
	RET	NZ
	LD	A,(FILE_COUNT)
	OR	A
	RET	Z
	LD	DE,STR_DEL_TITLE
	LD	HL,STR_DEL_MSG
	CALL	CONFIRM_YN_MODAL
	RET	C

	LD	A,(CUR_USER)
	LD	E,A
	LD	C,32
	CALL	HOST_BDOS
	LD	HL,(TAG_COUNT)
	LD	A,H
	OR	L
	JR	NZ,ADF_BATCH
	; Delete single highlighted file (guard R/O before BDOS 19)
	LD	A,(FILE_CUR)
	CALL	GET_FILE_PTR
	PUSH	HL
	POP	IX
	LD	A,(IX+FENT_FLAGS)
	AND	2
	JR	Z,ADF_SGL_RW
	LD	DE,STR_RO_TITLE
	LD	HL,STR_RO_L1
	LD	BC,STR_RO_L2
	CALL	SHOW_MSG_MODAL
	JR	ADF_DONE
ADF_SGL_RW:
	LD	DE,STR_SPIN_DEL
	CALL	SPIN_START
	CALL	COPY_ENTRY_TO_FCB
	LD	DE,(FAR_FCB_PTR)
	LD	C,19			; BDOS Delete File
	CALL	HOST_BDOS
	CALL	SPIN_TICK
	CALL	SPIN_STOP
	JR	ADF_DONE

ADF_BATCH:
	LD	DE,STR_SPIN_DEL
	CALL	SPIN_START
	XOR	A
	LD	(FM_RO_SKIPPED),A
	LD	A,(FILE_COUNT)
	LD	B,A
	LD	C,0
ADF_LP:
	PUSH	BC
	LD	A,C
	CALL	GET_FILE_PTR
	PUSH	HL
	POP	IX
	LD	A,(IX+FENT_FLAGS)
	AND	1
	JR	Z,ADF_SKIP
	LD	A,(IX+FENT_FLAGS)
	AND	2
	JR	Z,ADF_BATCH_RW
	LD	A,(FM_RO_SKIPPED)
	INC	A
	LD	(FM_RO_SKIPPED),A
	JR	ADF_SKIP
ADF_BATCH_RW:
	CALL	SPIN_TICK
	CALL	COPY_ENTRY_TO_FCB
	LD	DE,(FAR_FCB_PTR)
	LD	C,19
	CALL	HOST_BDOS
ADF_SKIP:
	POP	BC
	INC	C
	DJNZ	ADF_LP
	CALL	SPIN_STOP
	LD	A,(FM_RO_SKIPPED)
	OR	A
	JR	Z,ADF_DONE
	LD	DE,STR_RO_TITLE
	LD	HL,STR_RO_BATCH_1
	LD	BC,STR_RO_L2
	CALL	SHOW_MSG_MODAL

ADF_DONE:
	LD	A,1
	LD	(DAP_SYNC_NEEDED),A
	JP	SCAN_CUR_DIR

;------------------------------------------------------------------------------
; ACT_COPY_FILES / ACT_MOVE_FILES: Copy (or Move) single file to new name
;------------------------------------------------------------------------------
ACT_COPY_FILES:
	XOR	A
	LD	(IS_MOVE_OP),A
	LD	DE,STR_PRM_COPY
	JR	ACM_START
ACT_MOVE_FILES:
	LD	A,1
	LD	(IS_MOVE_OP),A
	LD	DE,STR_PRM_MOVE
ACM_START:
	; If Dest pane is active, temporarily swap so active pane is Source
	LD	A,(ACTIVE_PANE)
	CP	2
	LD	A,0
	JR	NZ,ACM_NSW
	CALL	SWAP_SRC_DST_STATE
	LD	A,1
ACM_NSW:
	LD	(ACM_SWAPPED),A
	LD	A,(FILE_COUNT)
	OR	A
	JP	Z,ACM_RESTORE_EXIT
	LD	A,(IN_VFS_MODE)
	OR	A
	JP	NZ,VFS_COPY_TO_CPM
	; Active pane is CP/M: if opposite pane is CPNET:, copy -> CPNET:
	LD	A,(DST_VFS_MODE)
	CP	2
	JP	Z,CPM_COPY_TO_CPNET
ACM_CPM_PROMPT:
	CALL	PREFILL_DST_DU
	LD	HL,INPUT_BUF
	LD	B,22
	CALL	PROMPT_LINE_MODAL_PREFILL
	JP	C,ACM_RESTORE_EXIT
	; Check explicit "CPNET:" prefix at start of destination
	LD	HL,INPUT_BUF
	CALL	CHECK_HL_CPNET_PFX
	JP	Z,CPM_COPY_TO_CPNET_HL
	; Parse optional "<D>[<U>]:" target drive/user prefix
	CALL	PARSE_COPY_TARGET
	JP	C,ACM_RESTORE_EXIT
	; Also allow "<D><U>:CPNET:<name>" without clearing prefix
	CALL	CHECK_HL_CPNET_PFX
	JP	Z,CPM_COPY_TO_CPNET_HL
	LD	(COPY_NAME_PTR),HL

	; Build SRC_FCB from (CUR_DRIVE, CUR_USER)
	LD	A,(CUR_DRIVE)
	INC	A
	LD	(SRC_FCB),A
	LD	A,(FILE_CUR)
	CALL	GET_FILE_PTR
	LD	DE,SRC_FCB+1
	LD	BC,11
	LDIR
	LD	HL,SRC_FCB+12
	LD	B,24
	XOR	A
ACM_ZS:
	LD	(HL),A
	INC	HL
	DJNZ	ACM_ZS

	; Build DST_FCB on (TARGET_DRIVE, TARGET_USER)
	LD	A,(TARGET_DRIVE)
	INC	A
	LD	(DST_FCB),A
	LD	HL,(COPY_NAME_PTR)
	LD	A,(HL)
	OR	A
	JR	NZ,ACM_PARSE_IN
	; No explicit filename: keep source 8.3 filename on target drive/user
	LD	HL,SRC_FCB+1
	LD	DE,DST_FCB+1
	LD	BC,11
	LDIR
	JR	ACM_ZERO_D
ACM_PARSE_IN:
	LD	DE,DST_FCB+1
	CALL	PARSE_83_TO_DE
ACM_ZERO_D:
	LD	HL,DST_FCB+12
	LD	B,24
	XOR	A
ACM_ZD:
	LD	(HL),A
	INC	HL
	DJNZ	ACM_ZD

	; Guard against explicit self-copy / self-move onto identical target
	LD	A,(CUR_DRIVE)
	LD	B,A
	LD	A,(TARGET_DRIVE)
	CP	B
	JR	NZ,ACM_NOT_SELF
	LD	A,(CUR_USER)
	LD	B,A
	LD	A,(TARGET_USER)
	CP	B
	JR	NZ,ACM_NOT_SELF
	LD	HL,SRC_FCB+1
	LD	DE,DST_FCB+1
	LD	B,11
ACM_CMP_SELF:
	LD	A,(DE)
	AND	7FH
	LD	C,A
	LD	A,(HL)
	AND	7FH
	CP	C
	JR	NZ,ACM_NOT_SELF
	INC	HL
	INC	DE
	DJNZ	ACM_CMP_SELF
	LD	DE,STR_SELF_T
	LD	HL,STR_SELF_1
	LD	BC,STR_SELF_2
	CALL	SHOW_MSG_MODAL
	JP	ACM_RESTORE_EXIT

ACM_NOT_SELF:
	; If Move, guard against R/O source file before copying or deleting
	LD	A,(IS_MOVE_OP)
	OR	A
	JR	Z,ACM_SRC_RO_OK
	LD	A,(FILE_CUR)
	CALL	GET_FILE_PTR
	PUSH	HL
	POP	IX
	LD	A,(IX+FENT_FLAGS)
	AND	2
	JR	Z,ACM_SRC_RO_OK
	LD	DE,STR_RO_TITLE
	LD	HL,STR_RO_L1
	LD	BC,STR_RO_L2
	CALL	SHOW_MSG_MODAL
	JP	ACM_RESTORE_EXIT

ACM_SRC_RO_OK:
	LD	A,(IS_MOVE_OP)
	OR	A
	LD	DE,STR_SPIN_COPY
	JR	Z,ACM_SP_GO
	LD	DE,STR_SPIN_MOVE
ACM_SP_GO:
	CALL	SPIN_START
	; Open source on CUR_USER
	LD	A,(CUR_USER)
	LD	E,A
	LD	C,32
	CALL	HOST_BDOS
	LD	HL,SRC_FCB
	CALL	BDOS_WITH_LOCAL_FCB_OPEN
	CP	0FFH
	JR	NZ,ACM_OPEN_OK
	CALL	SPIN_STOP
	JP	ACM_RESTORE_EXIT
ACM_OPEN_OK:

	; Guard destination R/O before BDOS Delete on TARGET_USER
	LD	A,(TARGET_USER)
	LD	E,A
	LD	C,32
	CALL	HOST_BDOS
	LD	HL,DST_FCB
	CALL	CHECK_LOCAL_FCB_RO
	JR	NC,ACM_DST_RW_OK
	CALL	SPIN_STOP
	LD	A,(CUR_USER)
	LD	E,A
	LD	C,32
	CALL	HOST_BDOS
	LD	HL,SRC_FCB
	LD	C,16			; Close Src
	CALL	BDOS_LOCAL_FCB
	LD	DE,STR_RO_TITLE
	LD	HL,STR_RO_DST_1
	LD	BC,STR_RO_L2
	CALL	SHOW_MSG_MODAL
	JP	ACM_RESTORE_EXIT

ACM_DST_RW_OK:
	CALL	ZERO_DST_FCB_TAIL
	LD	HL,DST_FCB
	LD	C,19
	CALL	BDOS_LOCAL_FCB
	CALL	ZERO_DST_FCB_TAIL
	LD	HL,DST_FCB
	LD	C,22			; BDOS Make File
	CALL	BDOS_LOCAL_FCB
	CP	0FFH
	JR	NZ,ACM_MAKE_OK
	CALL	SPIN_STOP
	; Directory full on dest: close source, show error, preserve source
	LD	A,(CUR_USER)
	LD	E,A
	LD	C,32
	CALL	HOST_BDOS
	LD	HL,SRC_FCB
	LD	C,16			; Close Src
	CALL	BDOS_LOCAL_FCB
	LD	DE,STR_WR_ERR_T
	LD	HL,STR_WR_ERR_1
	LD	BC,STR_WR_ERR_2
	CALL	SHOW_MSG_MODAL
	JP	ACM_DONE

ACM_MAKE_OK:
	XOR	A
	LD	(COPY_WRITE_ERR),A
	CALL	SET_FAR_DMA

ACM_CP_LOOP:
	LD	A,(CUR_USER)
	LD	E,A
	LD	C,32
	CALL	HOST_BDOS
	LD	HL,SRC_FCB
	LD	C,20			; Read Sequential into FAR_DMA
	CALL	BDOS_LOCAL_FCB
	OR	A
	JR	NZ,ACM_CP_EOF
	LD	A,(TARGET_USER)
	LD	E,A
	LD	C,32
	CALL	HOST_BDOS
	LD	HL,DST_FCB
	LD	C,21			; Write Sequential from FAR_DMA
	CALL	BDOS_LOCAL_FCB
	CALL	SPIN_TICK_DIV
	OR	A
	JR	Z,ACM_CP_LOOP
	LD	(COPY_WRITE_ERR),A	; Latch disk/dir-full write error

ACM_CP_EOF:
	LD	A,(TARGET_USER)
	LD	E,A
	LD	C,32
	CALL	HOST_BDOS
	LD	HL,DST_FCB
	LD	C,16			; Close Dest
	CALL	BDOS_LOCAL_FCB
	CP	0FFH
	JR	NZ,ACM_CHK_WERR
	LD	(COPY_WRITE_ERR),A
ACM_CHK_WERR:
	LD	A,(COPY_WRITE_ERR)
	OR	A
	JR	Z,ACM_CLOSE_SRC
	; Write/close failed: delete incomplete dest file on DST_USER
	CALL	ZERO_DST_FCB_TAIL
	LD	HL,DST_FCB
	LD	C,19			; BDOS Delete File
	CALL	BDOS_LOCAL_FCB

ACM_CLOSE_SRC:
	LD	A,(CUR_USER)
	LD	E,A
	LD	C,32
	CALL	HOST_BDOS
	LD	HL,SRC_FCB
	LD	C,16			; Close Src
	CALL	BDOS_LOCAL_FCB

	; If write error occurred, NEVER delete source; report failure
	LD	A,(COPY_WRITE_ERR)
	OR	A
	JR	Z,ACM_CHK_MOVE
	CALL	SPIN_STOP
	LD	DE,STR_WR_ERR_T
	LD	HL,STR_WR_ERR_1
	LD	BC,STR_WR_ERR_2
	CALL	SHOW_MSG_MODAL
	JR	ACM_DONE

ACM_CHK_MOVE:
	; If Move, delete source file on CUR_USER
	LD	A,(IS_MOVE_OP)
	OR	A
	JR	Z,ACM_END_SPIN
	CALL	SPIN_TICK
	LD	HL,SRC_FCB+12
	LD	B,24
	XOR	A
ACM_ZSM:
	LD	(HL),A
	INC	HL
	DJNZ	ACM_ZSM
	LD	HL,SRC_FCB
	LD	C,19
	CALL	BDOS_LOCAL_FCB

ACM_END_SPIN:
	CALL	SPIN_STOP
ACM_DONE:
	CALL	SCAN_CUR_DIR
	CALL	SCAN_DST_DIR
ACM_RESTORE_EXIT:
	LD	A,(ACM_SWAPPED)
	OR	A
	JR	Z,ACM_NO_UNSW
	CALL	SWAP_SRC_DST_STATE
ACM_NO_UNSW:
	JP	FM_MAIN_LOOP

CHECK_LOCAL_FCB_RO:
	; HL = local 36B FCB (BDOS user already selected).
	; Returns: Carry = 1 if matching file has R/O bit 7 set; else 0.
	PUSH	HL
	CALL	SET_FAR_DMA
	POP	HL
	LD	C,17			; BDOS Search First
	CALL	BDOS_LOCAL_FCB
	CP	4
	JR	NC,CLFR_NOT_RO
	RRCA
	RRCA
	RRCA				; A = A * 32 (A in 0..3)
	ADD	A,9			; T1' offset (R/O bit 7)
	LD	E,A
	LD	D,0
	LD	HL,(FAR_DMA_PTR)
	ADD	HL,DE
	BIT	7,(HL)
	JR	Z,CLFR_NOT_RO
	SCF
	RET
CLFR_NOT_RO:
	OR	A
	RET

BDOS_WITH_LOCAL_FCB_OPEN:
	LD	C,15
BDOS_LOCAL_FCB:
	; HL = local 36B FCB, C = BDOS func. Copies to FAR_FCB and copies back!
	PUSH	HL
	PUSH	BC
	CALL	GET_FAR_PTRS
	LD	DE,(FAR_FCB_PTR)
	LD	BC,36
	LDIR
	POP	BC
	LD	DE,(FAR_FCB_PTR)
	CALL	HOST_BDOS
	POP	DE
	PUSH	AF
	LD	HL,(FAR_FCB_PTR)
	LD	BC,36
	LDIR
	POP	AF
	RET

;------------------------------------------------------------------------------
; ACT_HELP: Full-Screen Geometry-Aware Keybindings & Usage Guide (Ctrl+K)
; Renders 80x24 compact verbose layout or 120x40 wide verbose layout across
; all HOST_COLS x HOST_ROWS rows, then waits for any key (draining ESC seqs).
;------------------------------------------------------------------------------
ACT_HELP:
	CALL	SET_INV_OFF
	; Select 120x40 wide help when HOST_COLS >= 100 and HOST_ROWS >= 40
	LD	A,(HOST_COLS)
	CP	100
	JR	C,AH_USE_80
	LD	A,(HOST_ROWS)
	CP	40
	JR	C,AH_USE_80
	LD	DE,STR_HLP_HDR120
	LD	HL,HELP_BODY_120
	JR	AH_DRAW
AH_USE_80:
	LD	DE,STR_HLP_HDR80
	LD	HL,HELP_BODY_80

AH_DRAW:
	PUSH	HL			; Save packed help body pointer
	; Row 1: Full-width inverse header bar
	PUSH	DE
	LD	H,1
	LD	L,1
	CALL	HOST_LOCATE
	CALL	SET_INV_ON
	LD	A,(HOST_COLS)
	LD	(COL_REM),A
	POP	DE
	CALL	EMIT_BUDGET_STR
	CALL	PAD_BUDGET_SPACES
	CALL	SET_INV_OFF

	; Row 2: Full-width '=' horizontal rule
	LD	H,2
	LD	L,1
	CALL	HOST_LOCATE
	CALL	AH_DRAW_RULE

	; Rows 3 .. (HOST_ROWS - 2): Packed NUL-terminated help body lines
	POP	HL			; HL = help body pointer
	LD	A,(HOST_ROWS)
	SUB	4			; Count of body rows (20 or 36)
	JR	Z,AH_BOT_RULE
	JR	C,AH_BOT_RULE
	LD	B,A			; B = remaining body rows
	LD	C,3			; C = current 1-based screen row
AH_ROW_LP:
	PUSH	BC
	PUSH	HL
	LD	H,C
	LD	L,1
	CALL	HOST_LOCATE
	LD	A,(HOST_COLS)
	LD	(COL_REM),A
	POP	HL
	LD	A,(HL)
	CP	0FFH
	JR	Z,AH_ROW_PAD
AH_CH_LP:
	LD	A,(HL)
	INC	HL
	OR	A
	JR	Z,AH_ROW_PAD
	PUSH	HL
	CALL	EMIT_BUDGET_CHAR
	POP	HL
	JR	AH_CH_LP
AH_ROW_PAD:
	PUSH	HL
	CALL	PAD_BUDGET_SPACES
	POP	HL
	POP	BC
	INC	C
	DJNZ	AH_ROW_LP

AH_BOT_RULE:
	; Row (HOST_ROWS - 1): Full-width '=' horizontal rule
	LD	A,(HOST_ROWS)
	DEC	A
	LD	H,A
	LD	L,1
	CALL	HOST_LOCATE
	CALL	AH_DRAW_RULE

	; Row HOST_ROWS: Full-width inverse footer prompt
	LD	A,(HOST_ROWS)
	LD	H,A
	LD	L,1
	CALL	HOST_LOCATE
	CALL	SET_INV_ON
	LD	A,(HOST_COLS)
	LD	(COL_REM),A
	LD	DE,STR_HLP_FTR
	CALL	EMIT_BUDGET_STR
	CALL	PAD_BUDGET_SPACES
	CALL	SET_INV_OFF

	; Wait for dismiss key; drain trailing CSI/SS3 bytes if ESC pressed
	CALL	HOST_GETKEY
	CP	27
	JP	NZ,FM_MAIN_LOOP
	LD	B,16
AH_ESC_DR:
	PUSH	BC
	CALL	WAIT_KEY_BRIEF
	POP	BC
	JP	C,FM_MAIN_LOOP
	CP	40H
	JR	C,AH_ESC_NX
	CP	7FH
	JP	C,FM_MAIN_LOOP
AH_ESC_NX:
	DJNZ	AH_ESC_DR
	JP	FM_MAIN_LOOP

AH_DRAW_RULE:
	LD	A,(HOST_COLS)
	LD	B,A
AH_RL_LP:
	PUSH	BC
	LD	A,'='
	CALL	HOST_PUTC
	POP	BC
	DJNZ	AH_RL_LP
	RET

;==============================================================================
; Modal Dialog Helpers (Centered for 80x24 & 120x40)
;==============================================================================
SHOW_MSG_MODAL:
	; DE=title, HL=line1, BC=line2
	PUSH	BC
	PUSH	HL
	PUSH	DE
	CALL	CALC_MODAL_ORIGIN	; H=row, L=col (50-col box)
	PUSH	HL
	CALL	DRAW_MODAL_BORDER
	POP	HL
	INC	H
	PUSH	HL
	POP	BC			; BC = row/col
	POP	DE			; title
	CALL	DRAW_MODAL_LINE
	INC	B
	LD	H,B
	LD	L,C
	CALL	DRAW_MODAL_BORDER
	INC	B
	POP	DE			; line1
	CALL	DRAW_MODAL_LINE
	INC	B
	POP	DE			; line2
	CALL	DRAW_MODAL_LINE
	INC	B
	LD	DE,STR_PRESS_KEY
	CALL	DRAW_MODAL_LINE
	INC	B
	LD	H,B
	LD	L,C
	CALL	DRAW_MODAL_BORDER
	CALL	HOST_GETKEY
	RET

CONFIRM_YN_MODAL:
	; DE=title, HL=msg. Returns CY=0 on Y, CY=1 on N/ESC
	PUSH	HL
	PUSH	DE
	CALL	CALC_MODAL_ORIGIN
	PUSH	HL
	CALL	DRAW_MODAL_BORDER
	POP	HL
	INC	H
	PUSH	HL
	POP	BC
	POP	DE
	CALL	DRAW_MODAL_LINE
	INC	B
	LD	H,B
	LD	L,C
	CALL	DRAW_MODAL_BORDER
	INC	B
	POP	DE
	CALL	DRAW_MODAL_LINE
	INC	B
	LD	DE,STR_YN_KEYS
	CALL	DRAW_MODAL_LINE
	INC	B
	LD	H,B
	LD	L,C
	CALL	DRAW_MODAL_BORDER
CYN_WAIT:
	CALL	HOST_GETKEY
	CP	27
	JR	Z,CYN_NO
	CALL	TO_UPPER_A
	CP	'Y'
	JR	Z,CYN_YES
	CP	'N'
	JR	Z,CYN_NO
	JR	CYN_WAIT
CYN_YES:
	OR	A
	RET
CYN_NO:
	SCF
	RET

PROMPT_LINE_MODAL:
	; DE=prompt title, HL=dest buf, B=max_len. Clears buf. CY=0 Enter/1 ESC
	LD	(HL),0
PROMPT_LINE_MODAL_PREFILL:
	; DE=prompt title, HL=pre-filled NUL-term buf, B=max_len.
	LD	(PLM_BUF),HL
	LD	A,B
	LD	(PLM_MAX),A
	LD	C,0
PLM_STRLEN:
	LD	A,(HL)
	OR	A
	JR	Z,PLM_SL_DONE
	LD	A,C
	CP	B
	JR	NC,PLM_SL_TRUNC
	INC	HL
	INC	C
	JR	PLM_STRLEN
PLM_SL_TRUNC:
	LD	(HL),0
PLM_SL_DONE:
	LD	A,C
	LD	(PLM_LEN),A

	PUSH	DE
	CALL	CALC_MODAL_ORIGIN
	PUSH	HL
	CALL	DRAW_MODAL_BORDER
	POP	HL
	INC	H
	PUSH	HL
	POP	BC
	POP	DE
	CALL	DRAW_MODAL_LINE
	INC	B
	LD	H,B
	LD	L,C
	CALL	DRAW_MODAL_BORDER
	INC	B
	LD	(PLM_ROW),BC		; C=col, B=row
	LD	DE,STR_BLANK_48
	CALL	DRAW_MODAL_LINE
	INC	B
	LD	H,B
	LD	L,C
	CALL	DRAW_MODAL_BORDER

PLM_LOOP:
	CALL	HOST_HIDE_CURSOR
	LD	BC,(PLM_ROW)
	LD	H,B
	LD	L,C
	INC	L
	INC	L
	CALL	HOST_LOCATE
	LD	A,'['
	CALL	HOST_PUTC
	LD	HL,(PLM_BUF)
	CALL	FM_PRINT_STR
	; Pad remaining fixed field width: PLM_MAX - PLM_LEN spaces
	LD	A,(PLM_MAX)
	LD	HL,PLM_LEN
	SUB	(HL)
	JR	Z,PLM_CLOSE_BRK
	LD	B,A
PLM_PAD_LP:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	PLM_PAD_LP
PLM_CLOSE_BRK:
	LD	A,']'
	CALL	HOST_PUTC
	; Position cursor inside [ ] at C + 3 + min(PLM_LEN, PLM_MAX - 1)
	LD	A,(PLM_MAX)
	DEC	A
	LD	D,A
	LD	A,(PLM_LEN)
	CP	D
	JR	C,PLM_CUR_OK
	LD	A,D
PLM_CUR_OK:
	LD	BC,(PLM_ROW)
	LD	H,B
	LD	L,C
	ADD	A,3
	ADD	A,L
	LD	L,A
	CALL	HOST_LOCATE
	CALL	HOST_SHOW_CURSOR

	CALL	HOST_GETKEY
	CP	27
	JR	Z,PLM_CHK_ESC
	CP	13
	JR	Z,PLM_OK
	CP	21			; Ctrl+U: clear input field
	JR	Z,PLM_CLR
	CP	8
	JR	Z,PLM_BS
	CP	127
	JR	Z,PLM_BS
	CP	20H
	JP	C,PLM_LOOP
	CP	7FH
	JP	NC,PLM_LOOP
	LD	C,A
	LD	A,(PLM_MAX)
	LD	B,A
	LD	A,(PLM_LEN)
	CP	B
	JP	NC,PLM_LOOP
	LD	E,A
	LD	D,0
	LD	HL,(PLM_BUF)
	ADD	HL,DE
	LD	(HL),C
	INC	HL
	LD	(HL),0
	INC	A
	LD	(PLM_LEN),A
	JP	PLM_LOOP
PLM_CHK_ESC:
	CALL	WAIT_KEY_BRIEF
	JR	C,PLM_CANCEL
	; Drain CSI/SS3 escape sequence bytes so arrows do not leak
	LD	B,12
PLM_ESC_DR:
	PUSH	BC
	CALL	WAIT_KEY_BRIEF
	POP	BC
	JP	C,PLM_LOOP
	CP	40H
	JR	C,PLM_ESC_NX
	CP	7FH
	JP	C,PLM_LOOP
PLM_ESC_NX:
	DJNZ	PLM_ESC_DR
	JP	PLM_LOOP
PLM_CLR:
	XOR	A
	LD	(PLM_LEN),A
	LD	HL,(PLM_BUF)
	LD	(HL),A
	JP	PLM_LOOP
PLM_BS:
	LD	A,(PLM_LEN)
	OR	A
	JP	Z,PLM_LOOP
	DEC	A
	LD	(PLM_LEN),A
	LD	E,A
	LD	D,0
	LD	HL,(PLM_BUF)
	ADD	HL,DE
	LD	(HL),0
	JP	PLM_LOOP
PLM_OK:
	CALL	HOST_HIDE_CURSOR
	OR	A
	RET
PLM_CANCEL:
	CALL	HOST_HIDE_CURSOR
	SCF
	RET

;------------------------------------------------------------------------------
; PREFILL_DST_DU: Write "<DST_DRIVE+'A'><DST_USER>:\0" to INPUT_BUF.
; Preserves DE (prompt string pointer).
;------------------------------------------------------------------------------
PREFILL_DST_DU:
	PUSH	DE
	LD	DE,INPUT_BUF
	LD	A,(DST_DRIVE)
	ADD	A,'A'
	LD	(DE),A
	INC	DE
	LD	A,(DST_USER)
	CALL	WRITE_DEC_TO_DE
	LD	A,':'
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A
	POP	DE
	RET

;------------------------------------------------------------------------------
; PARSE_COPY_TARGET: Parse optional CP/M "<D>[<U>]:" prefix in INPUT_BUF.
; Outputs:
;   TARGET_DRIVE = parsed drive (0..15) or DST_DRIVE if no ':' prefix
;   TARGET_USER  = parsed user  (0..15) or DST_USER  if no ':' prefix
;   HL           = pointer to filename portion (after ':' or INPUT_BUF)
;   Carry = 0 valid, Carry = 1 invalid drive/user prefix before ':'
;------------------------------------------------------------------------------
PARSE_COPY_TARGET:
	LD	A,(DST_DRIVE)
	LD	(TARGET_DRIVE),A
	LD	A,(DST_USER)
	LD	(TARGET_USER),A
	LD	HL,INPUT_BUF
	LD	B,0
PCT_FIND:
	LD	A,(HL)
	OR	A
	JR	Z,PCT_NO_COLON
	CP	':'
	JR	Z,PCT_GOT_COLON
	INC	HL
	INC	B
	JR	PCT_FIND
PCT_NO_COLON:
	LD	HL,INPUT_BUF
	OR	A
	RET
PCT_GOT_COLON:
	LD	A,B
	OR	A
	JR	Z,PCT_BAD
	CP	4
	JR	NC,PCT_BAD
	INC	HL			; HL -> filename portion after ':'
	PUSH	HL
	LD	HL,INPUT_BUF
	LD	A,(HL)
	CALL	TO_UPPER_A
	CP	'A'
	JR	C,PCT_BAD_POP
	CP	'P'+1
	JR	NC,PCT_BAD_POP
	SUB	'A'
	; On NextCPM, guard against BDOS writes to NextZXOS drives C:/D:/M:
	LD	C,A
	LD	A,(IS_NEXTCPM)
	OR	A
	LD	A,C
	JR	Z,PCT_DRV_OK
	CP	2			; C:
	JR	Z,PCT_BAD_POP
	CP	3			; D:
	JR	Z,PCT_BAD_POP
	CP	12			; M:
	JR	Z,PCT_BAD_POP
PCT_DRV_OK:
	LD	(TARGET_DRIVE),A
	LD	A,B
	CP	1
	JR	NZ,PCT_U1
	XOR	A
	LD	(TARGET_USER),A
	POP	HL
	OR	A
	RET
PCT_U1:
	INC	HL
	LD	A,(HL)
	CP	'0'
	JR	C,PCT_BAD_POP
	CP	'9'+1
	JR	NC,PCT_BAD_POP
	SUB	'0'
	LD	C,A
	LD	A,B
	CP	2
	JR	NZ,PCT_U2
	LD	A,C
	LD	(TARGET_USER),A
	POP	HL
	OR	A
	RET
PCT_U2:
	INC	HL
	LD	A,(HL)
	CP	'0'
	JR	C,PCT_BAD_POP
	CP	'9'+1
	JR	NC,PCT_BAD_POP
	SUB	'0'
	LD	D,A
	LD	A,C
	ADD	A,A			; *2
	LD	E,A
	ADD	A,A			; *4
	ADD	A,A			; *8
	ADD	A,E			; *10
	ADD	A,D
	CP	16
	JR	NC,PCT_BAD_POP
	LD	(TARGET_USER),A
	POP	HL
	OR	A
	RET
PCT_BAD_POP:
	POP	HL
PCT_BAD:
	SCF
	RET

CALC_MODAL_ORIGIN:
	LD	A,(HOST_COLS)
	SUB	50
	SRL	A
	INC	A
	LD	L,A
	LD	A,(HOST_ROWS)
	SUB	7
	SRL	A
	INC	A
	LD	H,A
	RET

DRAW_MODAL_BORDER:
	PUSH	BC
	PUSH	HL
	CALL	HOST_LOCATE
	LD	A,'+'
	CALL	HOST_PUTC
	LD	A,48
	CALL	EMIT_DASHES
	LD	A,'+'
	CALL	HOST_PUTC
	POP	HL
	POP	BC
	RET

DRAW_MODAL_LINE:
	; B=row, C=col, DE=string
	PUSH	BC
	LD	H,B
	LD	L,C
	CALL	HOST_LOCATE
	LD	A,'|'
	CALL	HOST_PUTC
	LD	A,48
	LD	(COL_REM),A
	LD	A,' '
	CALL	EMIT_BUDGET_CHAR
	CALL	EMIT_BUDGET_STR
	CALL	PAD_BUDGET_SPACES
	LD	A,'|'
	CALL	HOST_PUTC
	POP	BC
	RET

;==============================================================================
; Parsing, Formatting, & Strict 1-Column Sanitizer Helpers
;==============================================================================
PARSE_83_TO_DE:
	; HL = null-terminated filename, DE = 11-byte FCB name+ext dest
	PUSH	DE
	LD	B,11
	LD	A,' '
P83_CLR:
	LD	(DE),A
	INC	DE
	DJNZ	P83_CLR
	POP	DE
	PUSH	DE
	LD	B,8
P83_N:
	LD	A,(HL)
	OR	A
	JR	Z,P83_DONE
	INC	HL
	CP	'.'
	JR	Z,P83_EXT
	CALL	TO_UPPER_A
	LD	(DE),A
	INC	DE
	DJNZ	P83_N
P83_SK:
	LD	A,(HL)
	OR	A
	JR	Z,P83_DONE
	INC	HL
	CP	'.'
	JR	Z,P83_EXT
	JR	P83_SK
P83_EXT:
	POP	DE
	PUSH	DE
	LD	A,E
	ADD	A,8
	LD	E,A
	JR	NC,P83_E0
	INC	D
P83_E0:
	LD	B,3
P83_E:
	LD	A,(HL)
	OR	A
	JR	Z,P83_DONE
	INC	HL
	CALL	TO_UPPER_A
	LD	(DE),A
	INC	DE
	DJNZ	P83_E
P83_DONE:
	POP	DE
	RET

WRITE_FNAME_TO_DE:
	; HL -> FILE_ENTRY (11 bytes), DE -> dest buffer (trimmed NAME.EXT)
	LD	B,8
WFD_N:
	LD	A,(HL)
	INC	HL
	CP	' '
	JR	Z,WFD_NS
	LD	(DE),A
	INC	DE
WFD_NS:
	DJNZ	WFD_N
	; Check if ext has non-space
	LD	A,(HL)
	CP	' '
	RET	Z
	LD	A,'.'
	LD	(DE),A
	INC	DE
	LD	B,3
WFD_E:
	LD	A,(HL)
	INC	HL
	CP	' '
	JR	Z,WFD_ES
	LD	(DE),A
	INC	DE
WFD_ES:
	DJNZ	WFD_E
	RET

WRITE_DEC_TO_DE:
	; A = 0..15 -> write 1 or 2 ASCII digits to (DE)
	CP	10
	JR	C,WDD_1
	PUSH	AF
	LD	A,'1'
	LD	(DE),A
	INC	DE
	POP	AF
	SUB	10
WDD_1:
	ADD	A,'0'
	LD	(DE),A
	INC	DE
	RET

TO_UPPER_A:
	CP	'a'
	RET	C
	CP	'z'+1
	RET	NC
	SUB	32
	RET

;------------------------------------------------------------------------------
; PUTC_FM_CHAR: Strict 1-column sanitizer (TAB -> ' ', non-print -> '.')
;------------------------------------------------------------------------------
PUTC_FM_CHAR:
	CP	09H
	JR	NZ,PFC_NT
	LD	A,' '
	JP	HOST_PUTC
PFC_NT:
	CP	20H
	JR	C,PFC_DOT
	CP	7FH
	JR	C,PFC_GO
PFC_DOT:
	LD	A,'.'
PFC_GO:
	JP	HOST_PUTC

EMIT_BUDGET_CHAR:
	PUSH	AF
	LD	A,(COL_REM)
	OR	A
	JR	Z,EBC_SKIP
	DEC	A
	LD	(COL_REM),A
	POP	AF
	JP	PUTC_FM_CHAR
EBC_SKIP:
	POP	AF
	RET

EMIT_BUDGET_STR:
	LD	A,(DE)
	OR	A
	RET	Z
	CALL	EMIT_BUDGET_CHAR
	INC	DE
	JR	EMIT_BUDGET_STR

PAD_BUDGET_SPACES:
	LD	A,(COL_REM)
	OR	A
	RET	Z
	LD	B,A
	XOR	A
	LD	(COL_REM),A
PBS_LP:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	PBS_LP
	RET

EMIT_DASHES:
	OR	A
	RET	Z
	LD	B,A
ED_LP:
	LD	A,'-'
	CALL	HOST_PUTC
	DJNZ	ED_LP
	RET

EMIT_BUDGET_DEC2:
	; A = 0..15
	CP	10
	JR	C,EBD2_1
	PUSH	AF
	LD	A,'1'
	CALL	EMIT_BUDGET_CHAR
	POP	AF
	SUB	10
EBD2_1:
	ADD	A,'0'
	JP	EMIT_BUDGET_CHAR

EMIT_BUDGET_DEC5:
	; Right-aligned 5-digit unsigned HL
	LD	DE,DEC_BUF
	CALL	FORMAT_U16
	LD	DE,DEC_BUF
	JP	EMIT_BUDGET_STR

EMIT_BUDGET_DEC16:
	; Trimmed unsigned HL
	LD	DE,DEC_BUF
	CALL	FORMAT_U16
	LD	DE,DEC_BUF
EBD16_SK:
	LD	A,(DE)
	CP	' '
	JR	NZ,EBD16_GO
	INC	DE
	JR	EBD16_SK
EBD16_GO:
	JP	EMIT_BUDGET_STR

FORMAT_U16:
	; HL = value, DE = 6-byte output buffer (5 digits + null, space-padded)
	PUSH	BC
	LD	A,0
	LD	(DEC_STARTED),A
	LD	BC,10000
	CALL	FU16_DIG
	LD	BC,1000
	CALL	FU16_DIG
	LD	BC,100
	CALL	FU16_DIG
	LD	BC,10
	CALL	FU16_DIG
	LD	A,L
	ADD	A,'0'
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A
	POP	BC
	RET

FU16_DIG:
	LD	A,'0'
FU16_SUB:
	OR	A
	SBC	HL,BC
	JR	C,FU16_ADD
	INC	A
	JR	FU16_SUB
FU16_ADD:
	ADD	HL,BC
	CP	'0'
	JR	NZ,FU16_EMIT
	LD	A,(DEC_STARTED)
	OR	A
	LD	A,' '
	JR	Z,FU16_ST
	LD	A,'0'
	JR	FU16_ST
FU16_EMIT:
	PUSH	AF
	LD	A,1
	LD	(DEC_STARTED),A
	POP	AF
FU16_ST:
	LD	(DE),A
	INC	DE
	RET

EMIT_BUDGET_HEX16:
	LD	A,H
	CALL	EMIT_BUDGET_HEX8
	LD	A,L
EMIT_BUDGET_HEX8:
	PUSH	AF
	RRCA
	RRCA
	RRCA
	RRCA
	CALL	EBH_NIB
	POP	AF
EBH_NIB:
	AND	0FH
	ADD	A,'0'
	CP	'9'+1
	JR	C,EBH_GO
	ADD	A,7
EBH_GO:
	JP	EMIT_BUDGET_CHAR

FM_PRINT_STR:
	LD	A,(HL)
	OR	A
	RET	Z
	CALL	HOST_PUTC
	INC	HL
	JR	FM_PRINT_STR

SET_INV_ON:
	LD	A,(CUR_INV)
	OR	A
	RET	NZ
	LD	A,1
	LD	(CUR_INV),A
	LD	HL,STR_INV_ON
	JP	FM_PRINT_STR

SET_INV_OFF:
	LD	A,(CUR_INV)
	OR	A
	RET	Z
	XOR	A
	LD	(CUR_INV),A
	LD	HL,STR_INV_OFF
	JP	FM_PRINT_STR

;------------------------------------------------------------------------------
; XTreeGold-Style Busy Spinner (Row 1 Top-Right Header Bar)
;   SPIN_START    : DE = 7-char op label -> draws "<label> [|]" at (1, COLS-11)
;   SPIN_TICK     : rotates spinner frame | / - \ at (1, COLS-2)
;   SPIN_TICK_DIV : ticks once every 4 calls (tight sector/dir loops)
;   SPIN_STOP     : restores 11 inverse spaces at (1, COLS-11)
; All preserve AF, BC, DE, HL, IX, IY.
;------------------------------------------------------------------------------
SPIN_START:
	PUSH	AF
	LD	A,(UI_READY)
	OR	A
	JR	Z,SP_RET_AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	PUSH	DE			; Save label ptr across HIDE_CURSOR
	CALL	HOST_HIDE_CURSOR
	XOR	A
	LD	(SPIN_IDX),A
	LD	(SPIN_DIV),A
	INC	A
	LD	(SPIN_ACTIVE),A
	LD	A,(HOST_COLS)
	SUB	11
	LD	L,A
	LD	H,1
	CALL	HOST_LOCATE
	CALL	SET_INV_ON
	POP	HL
	CALL	FM_PRINT_STR
	LD	HL,STR_SPIN_BOX
	CALL	FM_PRINT_STR
	CALL	SET_INV_OFF
	POP	HL
	POP	DE
	POP	BC
SP_RET_AF:
	POP	AF
	RET

SPIN_TICK_DIV:
	PUSH	AF
	LD	A,(SPIN_ACTIVE)
	OR	A
	JR	Z,SP_RET_AF
	LD	A,(SPIN_DIV)
	INC	A
	LD	(SPIN_DIV),A
	AND	03H
	JR	NZ,SP_RET_AF
	JR	SPIN_TICK_GO

SPIN_TICK:
	PUSH	AF
	LD	A,(SPIN_ACTIVE)
	OR	A
	JR	Z,SP_RET_AF
SPIN_TICK_GO:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	A,(SPIN_IDX)
	INC	A
	AND	03H
	LD	(SPIN_IDX),A
	LD	E,A
	LD	D,0
	LD	HL,STR_SPIN_CH
	ADD	HL,DE
	LD	A,(HL)
	PUSH	AF			; Save frame char across LOCATE/INV
	LD	A,(HOST_COLS)
	SUB	2
	LD	L,A
	LD	H,1
	CALL	HOST_LOCATE
	CALL	SET_INV_ON
	POP	AF
	CALL	HOST_PUTC
	CALL	SET_INV_OFF
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

SPIN_STOP:
	PUSH	AF
	LD	A,(SPIN_ACTIVE)
	OR	A
	JR	Z,SP_RET_AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	XOR	A
	LD	(SPIN_ACTIVE),A
	LD	A,(HOST_COLS)
	SUB	11
	LD	L,A
	LD	H,1
	CALL	HOST_LOCATE
	CALL	SET_INV_ON
	LD	B,11
SPST_LP:
	LD	A,' '
	CALL	HOST_PUTC
	DJNZ	SPST_LP
	CALL	SET_INV_OFF
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

;==============================================================================
; Host API Trampoline Wrappers
;==============================================================================
GET_FAR_PTRS:
	PUSH	HL
	PUSH	IX
	LD	IX,(HOST_API_PTR)
	LD	L,(IX+OFF_FAR_DMA)
	LD	H,(IX+OFF_FAR_DMA+1)
	LD	(FAR_DMA_PTR),HL
	LD	L,(IX+OFF_FAR_FCB)
	LD	H,(IX+OFF_FAR_FCB+1)
	LD	(FAR_FCB_PTR),HL
	POP	IX
	POP	HL
	RET

HOST_PUTC:
	PUSH	HL
	PUSH	BC
	PUSH	DE
	LD	HL,(HOST_API_PTR)
	LD	BC,OFF_PUTC
	ADD	HL,BC
	CALL	CALL_HL
	POP	DE
	POP	BC
	POP	HL
	RET

HOST_GETKEY:
	PUSH	HL
	PUSH	BC
	PUSH	DE
	LD	HL,(HOST_API_PTR)
	LD	BC,OFF_GET_KEY
	ADD	HL,BC
	CALL	CALL_HL
	POP	DE
	POP	BC
	POP	HL
	RET

HOST_CHECK_KEY:
	PUSH	HL
	PUSH	BC
	PUSH	DE
	LD	HL,(HOST_API_PTR)
	LD	BC,OFF_CHECK_KEY
	ADD	HL,BC
	CALL	CALL_HL
	POP	DE
	POP	BC
	POP	HL
	RET

WAIT_KEY_BRIEF:
	LD	BC,4000
WKB_LP:
	PUSH	BC
	CALL	HOST_CHECK_KEY
	POP	BC
	JR	NZ,WKB_GOT
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,WKB_LP
	SCF
	RET
WKB_GOT:
	CALL	HOST_GETKEY
	OR	A
	RET

HOST_LOCATE:
	PUSH	HL
	PUSH	BC
	PUSH	DE
	PUSH	IX
	LD	IX,(HOST_API_PTR)
	LD	DE,OFF_LOCATE_RC
	ADD	IX,DE
	CALL	CALL_IX
	POP	IX
	POP	DE
	POP	BC
	POP	HL
	RET

CALL_IX:
	JP	(IX)

HOST_HIDE_CURSOR:
	PUSH	HL
	PUSH	BC
	LD	HL,(HOST_API_PTR)
	LD	BC,OFF_HIDE_CURSOR
	ADD	HL,BC
	CALL	CALL_HL
	POP	BC
	POP	HL
	RET

HOST_SHOW_CURSOR:
	PUSH	HL
	PUSH	BC
	LD	HL,(HOST_API_PTR)
	LD	BC,OFF_SHOW_CURSOR
	ADD	HL,BC
	CALL	CALL_HL
	POP	BC
	POP	HL
	RET

HOST_BDOS:
	PUSH	IX
	PUSH	IY
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,OFF_BDOS
	ADD	HL,BC
	POP	BC
	CALL	CALL_HL
	POP	IY
	POP	IX
	RET

HOST_OPEN_TARGET:
	PUSH	IX
	PUSH	IY
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,OFF_OPEN_TARGET
	ADD	HL,BC
	POP	BC
	CALL	CALL_HL
	POP	IY
	POP	IX
	RET

HOST_VFS_EXEC:
	PUSH	IX
	PUSH	IY
	LD	HL,(HOST_API_PTR)
	PUSH	BC
	LD	BC,OFF_VFS_EXEC
	ADD	HL,BC
	POP	BC
	CALL	CALL_HL
	POP	IY
	POP	IX
	RET

;==============================================================================
; Phase 2: VFS-Provider-Agnostic Subsystem (via Host API +101 TRAMP_VFS_EXEC)
;==============================================================================
; EMIT_VFS_PREFIX: Emit "CPNET:", "<D>:" (NextCPM VFS), or "VFS:" (RomWBW)
EMIT_VFS_PREFIX:
	LD	A,(IN_VFS_MODE)
	CP	2
	JR	NZ,EVP_NOT_CPN
	LD	DE,STR_CPN_PFX
	JP	EMIT_BUDGET_STR
EVP_NOT_CPN:
	LD	A,(IS_NEXTCPM)
	OR	A
	JR	Z,EVP_ROMWBW
	LD	A,(VFS_UNIT)
	ADD	A,'A'
	CALL	EMIT_BUDGET_CHAR
	LD	A,':'
	JP	EMIT_BUDGET_CHAR
EVP_ROMWBW:
	LD	DE,STR_VFS_PFX
	JP	EMIT_BUDGET_STR

PROBE_VFS_PROVIDER:
	; Auto-probe & mount active VFS unit via VFS_CMD_PROBE_MOUNT (0, 0xFF)
	CALL	ZERO_VFS_PKT
	LD	A,0FFH
	LD	(VFS_PKT+1),A
	LD	DE,VFS_PKT
	CALL	HOST_VFS_EXEC
	JR	C,PVP_FALLBACK_DEF
	LD	A,(VFS_PKT+2)		; status
	OR	A
	JR	NZ,PVP_FALLBACK_DEF
	LD	A,(VFS_PKT+1)		; NEXTFS leaves 0xFF -> query def unit
	CP	16
	JR	C,PVP_FOUND
PVP_FALLBACK_DEF:
	; Query default unit when mount left 0xFF (NEXTFS) or no FAT mounted
	CALL	ZERO_VFS_PKT
	LD	A,8			; VFS_CMD_GET_DEF_UNIT
	LD	(VFS_PKT+0),A
	LD	A,0FFH
	LD	(VFS_PKT+1),A
	LD	DE,VFS_PKT
	CALL	HOST_VFS_EXEC
	JR	C,PROBE_CPNET_PROVIDER
	LD	A,(VFS_PKT+2)		; status
	OR	A
	JR	NZ,PROBE_CPNET_PROVIDER
PVP_FOUND:
	LD	A,1
	LD	(VFS_AVAIL),A
	LD	A,(VFS_PKT+1)
	CP	16
	JR	C,PVP_SETU
	XOR	A
PVP_SETU:
	LD	(VFS_DEF_UNIT),A
	LD	(VFS_UNIT),A
	LD	(DST_VFS_UNIT),A

; Probe optional CPNET.PRL VFS provider (VFS_FLAG_CPNET = 0x80)
PROBE_CPNET_PROVIDER:
	CALL	ZERO_VFS_PKT
	LD	A,8			; VFS_CMD_GET_DEF_UNIT
	LD	(VFS_PKT+0),A
	LD	A,0FFH
	LD	(VFS_PKT+1),A
	LD	A,80H			; VFS_FLAG_CPNET (bit 7)
	LD	(VFS_PKT+3),A
	LD	DE,VFS_PKT
	CALL	HOST_VFS_EXEC
	JR	C,PCP_ERR
	LD	A,(VFS_PKT+2)
	OR	A
	JR	NZ,PCP_CHK_STAT
	LD	A,2			; CPNET.PRL RESIDENT & ready
	LD	(CPNET_STATE),A
	LD	A,(VFS_PKT+1)
	LD	(CPNET_UNIT),A
	RET
PCP_ERR:
	LD	A,(VFS_PKT+2)
PCP_CHK_STAT:
	CP	0FDH			; VFS_STAT_NEED_RESIDENT
	JR	NZ,PCP_NONE
	LD	A,1			; CPNET.PRL installed as DYNAMIC
	LD	(CPNET_STATE),A
	RET
PCP_NONE:
	XOR	A
	LD	(CPNET_STATE),A
	RET

ZERO_VFS_PKT:
	LD	HL,VFS_PKT
	LD	B,16
	XOR	A
ZVP_LP:
	LD	(HL),A
	INC	HL
	DJNZ	ZVP_LP
	LD	A,(IN_VFS_MODE)
	CP	2
	RET	NZ
	LD	A,80H			; VFS_FLAG_CPNET (bit 7)
	LD	(VFS_PKT+3),A
	RET

;------------------------------------------------------------------------------
; SCAN_VFS_DIR: Enumerate VFS directory at VFS_PATH into FILE_TABLE
;------------------------------------------------------------------------------
SCAN_VFS_DIR:
	LD	DE,STR_SPIN_SCAN
	CALL	SPIN_START
	XOR	A
	LD	(FILE_COUNT),A
	LD	(FILE_CUR),A
	LD	(FILE_TOP),A
	LD	HL,0
	LD	(TOTAL_KB),HL
	LD	(TAG_COUNT),HL
	LD	(TAG_KB),HL

	; Copy VFS_PATH into Common RAM FAR_BDOS_DMA
	CALL	GET_FAR_PTRS
	LD	HL,VFS_PATH
	LD	DE,(FAR_DMA_PTR)
	CALL	COPY_ZSTR_HL_DE

	; Issue VFS_CMD_LIST_DIR (1) -> bounced via DIR_NAMES_BUF into VIEW_BUF
	CALL	ZERO_VFS_PKT
	LD	A,1			; VFS_CMD_LIST_DIR
	LD	(VFS_PKT+0),A
	LD	A,(VFS_UNIT)
	LD	(VFS_PKT+1),A
	LD	HL,(FAR_DMA_PTR)
	LD	(VFS_PKT+4),HL		; path
	LD	HL,VIEW_BUF
	LD	(VFS_PKT+6),HL		; buffer (Far RAM -> bounced)
	; Enable parallel 24B LFN bounce on NextCPM native VFS (IN_VFS_MODE==1)
	XOR	A
	LD	(VFS_USE_LFN),A
	LD	(VFS_RAW_IDX),A
	LD	HL,MAX_FILES
	LD	A,(IS_NEXTCPM)
	OR	A
	JR	Z,SVD_NO_LFN_REQ
	LD	A,(IN_VFS_MODE)
	CP	1
	JR	NZ,SVD_NO_LFN_REQ
	LD	HL,(CUR_LFN_TBL)
	LD	D,H
	LD	E,L
	INC	DE
	LD	BC,(VFS_LFN_MAX * VFS_LFN_STRIDE) - 1
	LD	(HL),0
	LDIR
	LD	A,1
	LD	(VFS_USE_LFN),A
	LD	(VFS_PKT+3),A		; VFS_FLAG_LFN (bit 0)
	LD	HL,(CUR_LFN_TBL)
	LD	(VFS_PKT+12),HL		; LFN buffer (Far RAM -> bounced)
	LD	HL,VFS_LFN_MAX		; Cap at 108 entries for DIR_LFN_BUF
SVD_NO_LFN_REQ:
	LD	(VFS_PKT+8),HL		; buffer_size (max entries)
	LD	DE,VFS_PKT
	CALL	HOST_VFS_EXEC
	JP	C,SPIN_STOP
	LD	A,(VFS_PKT+2)
	OR	A
	JP	NZ,SPIN_STOP
	LD	HL,(VFS_PKT+10)		; count
	LD	A,H
	OR	L
	JP	Z,SPIN_STOP
	LD	A,(VFS_USE_LFN)
	OR	A
	LD	C,MAX_FILES
	JR	Z,SVD_MAX_SET
	LD	C,VFS_LFN_MAX
SVD_MAX_SET:
	LD	A,L
	CP	C
	JR	C,SVD_CNT_OK
	LD	A,C
SVD_CNT_OK:
	LD	B,A			; B = remaining 13B records
	LD	HL,VIEW_BUF		; HL -> current 13B VFS record
SVD_LOOP:
	PUSH	BC
	PUSH	HL
	; Copy 8-char name + 3-char ext into TMP_NAME (skip sep at +8)
	LD	DE,TMP_NAME
	LD	BC,8
	LDIR
	LD	A,(HL)			; +8: '/' = dir, '.' = file
	INC	HL
	PUSH	AF
	LD	BC,3
	LDIR
	POP	AF
	CP	'/'
	JR	Z,SVD_IS_DIR
	; Regular file: check FILTER_FCB wildcard match
	CALL	VFS_MATCH_FILTER
	JR	C,SVD_SKIP
	XOR	A
	JR	SVD_ADD
SVD_IS_DIR:
	LD	A,FENT_IS_DIR
SVD_ADD:
	LD	(TMP_FLAGS),A
	LD	A,(FILE_COUNT)
	CP	MAX_FILES
	JR	NC,SVD_SKIP
	CALL	GET_FILE_PTR		; HL -> new FILE_ENTRY
	EX	DE,HL
	LD	HL,TMP_NAME
	LD	BC,11
	LDIR
	LD	A,(TMP_FLAGS)
	LD	(DE),A			; +11: flags
	INC	DE
	XOR	A
	LD	(DE),A			; +12: rec_lo
	INC	DE
	LD	(DE),A			; +13: rec_hi
	INC	DE
	LD	(DE),A			; +14: kb_lo
	INC	DE
	LD	(DE),A			; +15: kb_hi
	INC	DE
	LD	A,(VFS_USE_LFN)
	OR	A
	LD	A,0FFH
	JR	Z,SVD_NO_LIDX
	LD	A,(VFS_RAW_IDX)
SVD_NO_LIDX:
	LD	(DE),A			; +16: FENT_LFN_IDX
	INC	DE
	XOR	A
	LD	(DE),A			; +17: reserved
	LD	A,(FILE_COUNT)
	INC	A
	LD	(FILE_COUNT),A
SVD_SKIP:
	LD	HL,VFS_RAW_IDX
	INC	(HL)
	CALL	SPIN_TICK_DIV
	POP	HL
	LD	DE,13
	ADD	HL,DE
	POP	BC
	DJNZ	SVD_LOOP
	CALL	SORT_FILES
	JP	SPIN_STOP

; Match TMP_NAME (11B) against FILTER_FCB (11B, '?' wildcard). CY=1 mismatch.
VFS_MATCH_FILTER:
	LD	HL,TMP_NAME
	LD	DE,FILTER_FCB
	LD	B,11
VMF_LP:
	LD	A,(DE)
	CP	'?'
	JR	Z,VMF_OK
	CP	(HL)
	JR	NZ,VMF_NO
VMF_OK:
	INC	HL
	INC	DE
	DJNZ	VMF_LP
	OR	A
	RET
VMF_NO:
	SCF
	RET

;------------------------------------------------------------------------------
; VFS_PATH_PUSH: Append trimmed 8-char dir name at HL to VFS_PATH
;------------------------------------------------------------------------------
VFS_PATH_PUSH:
	PUSH	HL
	LD	DE,VFS_PATH
VPP_END:
	LD	A,(DE)
	OR	A
	JR	Z,VPP_AT_END
	INC	DE
	JR	VPP_END
VPP_AT_END:
	; Add '/' unless VFS_PATH is already "/"
	DEC	DE
	LD	A,(DE)
	INC	DE
	CP	'/'
	JR	Z,VPP_CPY
	LD	A,'/'
	LD	(DE),A
	INC	DE
VPP_CPY:
	POP	HL
	CALL	WRITE_FNAME_TO_DE
	XOR	A
	LD	(DE),A
	RET

;------------------------------------------------------------------------------
; VFS_PATH_POP: Ascend one directory level in VFS_PATH (stops at "/")
;------------------------------------------------------------------------------
VFS_PATH_POP:
	LD	HL,VFS_PATH
	LD	DE,VFS_PATH		; Last '/' pointer
VPO_SCAN:
	LD	A,(HL)
	OR	A
	JR	Z,VPO_CUT
	CP	'/'
	JR	NZ,VPO_NX
	LD	D,H
	LD	E,L
VPO_NX:
	INC	HL
	JR	VPO_SCAN
VPO_CUT:
	; If last '/' is at VFS_PATH[0], keep "/"
	LD	HL,VFS_PATH
	OR	A
	SBC	HL,DE
	JR	NZ,VPO_TRUNC
	INC	DE
VPO_TRUNC:
	XOR	A
	LD	(DE),A
	RET

;------------------------------------------------------------------------------
; BUILD_VFS_FULL_PATH: Format VFS_PATH + "/" + FILE_ENTRY(HL) into FAR_DMA_PTR
;------------------------------------------------------------------------------
BUILD_VFS_FULL_PATH:
	PUSH	HL			; Save FILE_ENTRY ptr
	CALL	GET_FAR_PTRS
	LD	HL,VFS_PATH
	LD	DE,(FAR_DMA_PTR)
	CALL	COPY_ZSTR_HL_DE		; DE -> NUL terminator
	DEC	DE
	LD	A,(DE)
	INC	DE
	CP	'/'
	JR	Z,BVFP_FN
	LD	A,'/'
	LD	(DE),A
	INC	DE
BVFP_FN:
	POP	HL			; HL -> FILE_ENTRY
	CALL	WRITE_FNAME_TO_DE
	XOR	A
	LD	(DE),A
	RET

COPY_ZSTR_HL_DE:
	LD	A,(HL)
	LD	(DE),A
	OR	A
	RET	Z
	INC	HL
	INC	DE
	JR	COPY_ZSTR_HL_DE

;------------------------------------------------------------------------------
; VFS_VIEW_FILE: Read up to 3,072 bytes from VFS file into VIEW_BUF & display
;------------------------------------------------------------------------------
VFS_VIEW_FILE:
	LD	A,(FILE_CUR)
	CALL	GET_FILE_PTR
	PUSH	HL
	POP	IX
	LD	A,(IX+FENT_FLAGS)
	AND	FENT_IS_DIR
	RET	NZ
	CALL	BUILD_VFS_FULL_PATH
	CALL	ZERO_VFS_PKT
	LD	A,5			; VFS_CMD_OPEN_FILE
	LD	(VFS_PKT+0),A
	LD	A,(VFS_UNIT)
	LD	(VFS_PKT+1),A
	LD	HL,(FAR_DMA_PTR)
	LD	(VFS_PKT+4),HL
	LD	DE,VFS_PKT
	CALL	HOST_VFS_EXEC
	RET	C
	LD	A,(VFS_PKT+2)
	OR	A
	RET	NZ

	LD	HL,VIEW_BUF
	LD	B,24
VVF_RD:
	PUSH	BC
	PUSH	HL
	CALL	ZERO_VFS_PKT
	LD	A,6			; VFS_CMD_READ_CHUNK
	LD	(VFS_PKT+0),A
	LD	A,(VFS_UNIT)
	LD	(VFS_PKT+1),A
	LD	HL,(FAR_DMA_PTR)
	LD	(VFS_PKT+6),HL
	LD	HL,128
	LD	(VFS_PKT+8),HL
	LD	DE,VFS_PKT
	CALL	HOST_VFS_EXEC
	POP	DE			; DE -> VIEW_BUF dest
	POP	BC
	JR	C,VVF_EOF
	LD	HL,(VFS_PKT+10)		; bytes read
	LD	A,H
	OR	L
	JR	Z,VVF_EOF
	PUSH	BC
	LD	B,H
	LD	C,L
	LD	HL,(FAR_DMA_PTR)
	LDIR
	EX	DE,HL			; HL -> updated VIEW_BUF ptr
	POP	BC
	DJNZ	VVF_RD
VVF_EOF:
	PUSH	HL
	CALL	ZERO_VFS_PKT
	LD	A,7			; VFS_CMD_CLOSE_FILE
	LD	(VFS_PKT+0),A
	LD	A,(VFS_UNIT)
	LD	(VFS_PKT+1),A
	LD	DE,VFS_PKT
	CALL	HOST_VFS_EXEC
	POP	HL
	LD	DE,VIEW_BUF
	OR	A
	SBC	HL,DE
	LD	(VIEW_LEN),HL
	XOR	A
	LD	(VIEW_HEX),A
	LD	HL,0
	LD	(VIEW_OFF),HL
	JP	AVF_LOOP

;------------------------------------------------------------------------------
; VFS_COPY_TO_CPM: Stream highlighted VFS file -> CP/M (CUR_DRIVE, CUR_USER)
;------------------------------------------------------------------------------
VFS_COPY_TO_CPM:
	LD	A,(IS_MOVE_OP)
	OR	A
	JP	NZ,ACM_RESTORE_EXIT	; Move not supported from VFS
	LD	A,(FILE_CUR)
	CALL	GET_FILE_PTR
	PUSH	HL
	POP	IX
	LD	A,(IX+FENT_FLAGS)
	AND	FENT_IS_DIR
	JP	NZ,ACM_RESTORE_EXIT
	CALL	PREFILL_DST_DU
	LD	DE,STR_PRM_COPY
	LD	HL,INPUT_BUF
	LD	B,22
	CALL	PROMPT_LINE_MODAL_PREFILL
	JP	C,ACM_RESTORE_EXIT
	CALL	PARSE_COPY_TARGET
	JP	C,ACM_RESTORE_EXIT
	LD	(COPY_NAME_PTR),HL

	; Open VFS source
	LD	DE,STR_SPIN_COPY
	CALL	SPIN_START
	LD	A,(FILE_CUR)
	CALL	GET_FILE_PTR
	CALL	BUILD_VFS_FULL_PATH
	CALL	ZERO_VFS_PKT
	LD	A,5			; VFS_CMD_OPEN_FILE
	LD	(VFS_PKT+0),A
	LD	A,(VFS_UNIT)
	LD	(VFS_PKT+1),A
	LD	HL,(FAR_DMA_PTR)
	LD	(VFS_PKT+4),HL
	LD	DE,VFS_PKT
	CALL	HOST_VFS_EXEC
	JR	C,VCTC_FAIL
	LD	A,(VFS_PKT+2)
	OR	A
	JR	Z,VCTC_OPEN_OK
VCTC_FAIL:
	CALL	SPIN_STOP
	JP	ACM_RESTORE_EXIT
VCTC_OPEN_OK:

	; Create CP/M destination on (TARGET_DRIVE, TARGET_USER)
	LD	A,(TARGET_USER)
	LD	E,A
	LD	C,32
	CALL	HOST_BDOS
	LD	A,(TARGET_DRIVE)
	INC	A
	LD	(DST_FCB),A
	LD	HL,(COPY_NAME_PTR)
	LD	A,(HL)
	OR	A
	JR	NZ,VCTC_PARSE_IN
	LD	A,(FILE_CUR)
	CALL	GET_FILE_PTR
	LD	DE,DST_FCB+1
	LD	BC,11
	LDIR
	JR	VCTC_ZERO_D
VCTC_PARSE_IN:
	LD	DE,DST_FCB+1
	CALL	PARSE_83_TO_DE
VCTC_ZERO_D:
	CALL	ZERO_DST_FCB_TAIL
	LD	HL,DST_FCB
	LD	C,19			; BDOS Delete
	CALL	BDOS_LOCAL_FCB
	CALL	ZERO_DST_FCB_TAIL
	LD	HL,DST_FCB
	LD	C,22			; BDOS Make
	CALL	BDOS_LOCAL_FCB
	CP	0FFH
	JR	Z,VCTC_CLS_VFS
	CALL	SET_FAR_DMA

VCTC_LP:
	CALL	ZERO_VFS_PKT
	LD	A,6			; VFS_CMD_READ_CHUNK
	LD	(VFS_PKT+0),A
	LD	A,(VFS_UNIT)
	LD	(VFS_PKT+1),A
	LD	HL,(FAR_DMA_PTR)
	LD	(VFS_PKT+6),HL
	LD	HL,128
	LD	(VFS_PKT+8),HL
	LD	DE,VFS_PKT
	CALL	HOST_VFS_EXEC
	JR	C,VCTC_DONE
	LD	HL,(VFS_PKT+10)		; bytes read
	LD	A,H
	OR	L
	JR	Z,VCTC_DONE
	; Pad partial record (< 128B) with 0x1A (CP/M EOF)
	LD	A,L
	CP	128
	JR	NC,VCTC_WR
	LD	B,A
	LD	A,128
	SUB	B
	LD	B,A
	LD	DE,(FAR_DMA_PTR)
	ADD	HL,DE
VCTC_PAD:
	LD	(HL),1AH
	INC	HL
	DJNZ	VCTC_PAD
VCTC_WR:
	LD	A,(TARGET_USER)
	LD	E,A
	LD	C,32
	CALL	HOST_BDOS
	CALL	SET_FAR_DMA
	LD	HL,DST_FCB
	LD	C,21			; BDOS Write Sequential
	CALL	BDOS_LOCAL_FCB
	CALL	SPIN_TICK_DIV
	OR	A
	JR	Z,VCTC_LP
VCTC_DONE:
	LD	A,(TARGET_USER)
	LD	E,A
	LD	C,32
	CALL	HOST_BDOS
	LD	HL,DST_FCB
	LD	C,16			; BDOS Close
	CALL	BDOS_LOCAL_FCB
VCTC_CLS_VFS:
	CALL	ZERO_VFS_PKT
	LD	A,7			; VFS_CMD_CLOSE_FILE
	LD	(VFS_PKT+0),A
	LD	A,(VFS_UNIT)
	LD	(VFS_PKT+1),A
	LD	DE,VFS_PKT
	CALL	HOST_VFS_EXEC
	CALL	SPIN_STOP
	CALL	SCAN_DST_DIR
	JP	ACM_RESTORE_EXIT

ZERO_DST_FCB_TAIL:
	LD	HL,DST_FCB+12
	LD	B,24
	XOR	A
ZDFT_LP:
	LD	(HL),A
	INC	HL
	DJNZ	ZDFT_LP
	RET

SET_FAR_DMA:
	CALL	GET_FAR_PTRS
	LD	DE,(FAR_DMA_PTR)
	LD	C,26			; BDOS Set DMA Address
	JP	HOST_BDOS

;------------------------------------------------------------------------------
; TRY_ACTIVATE_CPNET: Mount CPNET: or show RESIDENT/missing guidance modal
;------------------------------------------------------------------------------
TRY_ACTIVATE_CPNET:
	LD	A,(CPNET_STATE)
	CP	2
	JR	Z,TAC_MOUNT
	CP	1
	JR	Z,TAC_NEED_RES
	LD	DE,STR_CPN_NOT_T
	LD	HL,STR_CPN_NOT_1
	LD	BC,STR_CPN_NOT_2
	CALL	SHOW_MSG_MODAL
	JP	FM_MAIN_LOOP
TAC_NEED_RES:
	CALL	SHOW_CPNET_RESIDENT_MODAL
	JP	FM_MAIN_LOOP
TAC_MOUNT:
	CALL	IS_TARGET_PANE_DST
	JR	Z,TAC_MOUNT_DST
	LD	A,2
	LD	(IN_VFS_MODE),A
	LD	A,(CPNET_UNIT)
	LD	(VFS_UNIT),A
	LD	HL,VFS_PATH
	LD	(HL),'/'
	INC	HL
	LD	(HL),0
	LD	A,1
	LD	(ACTIVE_PANE),A
	LD	(LAST_FILE_PANE),A
	CALL	BUILD_TREE_NODES
	CALL	SCAN_CUR_DIR
	JP	FM_MAIN_LOOP
TAC_MOUNT_DST:
	LD	A,2
	LD	(DST_VFS_MODE),A
	LD	A,(CPNET_UNIT)
	LD	(DST_VFS_UNIT),A
	LD	HL,DST_VFS_PATH
	LD	(HL),'/'
	INC	HL
	LD	(HL),0
	LD	A,2
	LD	(ACTIVE_PANE),A
	LD	(LAST_FILE_PANE),A
	CALL	BUILD_TREE_NODES
	CALL	SCAN_DST_DIR
	JP	FM_MAIN_LOOP

SHOW_CPNET_RESIDENT_MODAL:
	LD	DE,STR_CPN_RES_T
	LD	HL,STR_CPN_RES_1
	LD	BC,STR_CPN_RES_2
	JP	SHOW_MSG_MODAL

; CHECK_HL_CPNET_PFX: Z=1 if (HL) starts with "CPNET:" (case-insensitive).
; On match (Z=1), HL is advanced past "CPNET:" (+6). On mismatch, HL preserved.
CHECK_HL_CPNET_PFX:
	PUSH	HL
	LD	DE,STR_CPN_PFX
	LD	B,6
CHCP_LP:
	LD	A,(HL)
	CALL	TO_UPPER_A
	EX	DE,HL
	CP	(HL)
	EX	DE,HL
	JR	NZ,CHCP_NO
	INC	HL
	INC	DE
	DJNZ	CHCP_LP
	POP	DE			; Drop saved HL; keep HL = orig + 6
	XOR	A			; Z = 1
	RET
CHCP_NO:
	POP	HL
	OR	1			; Z = 0
	RET

;------------------------------------------------------------------------------
; CPM_COPY_TO_CPNET: Copy highlighted CP/M file -> CPNET: (bidirectional)
; Entry CPM_COPY_TO_CPNET: pre-fills "CPNET:" and prompts for target name.
; Entry CPM_COPY_TO_CPNET_HL: HL already points to target name after "CPNET:".
;------------------------------------------------------------------------------
CPM_COPY_TO_CPNET:
	LD	A,(IS_MOVE_OP)
	OR	A
	JP	NZ,ACM_RESTORE_EXIT
	LD	HL,STR_CPN_PFX
	LD	DE,INPUT_BUF
	CALL	COPY_ZSTR_HL_DE
	LD	DE,STR_PRM_COPY
	LD	HL,INPUT_BUF
	LD	B,22
	CALL	PROMPT_LINE_MODAL_PREFILL
	JP	C,ACM_RESTORE_EXIT
	LD	HL,INPUT_BUF
	CALL	CHECK_HL_CPNET_PFX
	JR	CCTC_GO

CPM_COPY_TO_CPNET_HL:
	LD	A,(IS_MOVE_OP)
	OR	A
	JP	NZ,ACM_RESTORE_EXIT

CCTC_GO:
	PUSH	HL			; Save target name ptr
	LD	A,(CPNET_STATE)
	CP	2
	JR	Z,CCTC_READY
	POP	HL
	CP	1
	JR	NZ,CCTC_NOT_INST
	CALL	SHOW_CPNET_RESIDENT_MODAL
	JP	ACM_RESTORE_EXIT
CCTC_NOT_INST:
	LD	DE,STR_CPN_NOT_T
	LD	HL,STR_CPN_NOT_1
	LD	BC,STR_CPN_NOT_2
	CALL	SHOW_MSG_MODAL
	JP	ACM_RESTORE_EXIT

CCTC_READY:
	; Build SRC_FCB from active CP/M pane (CUR_DRIVE, CUR_USER)
	LD	A,(CUR_DRIVE)
	INC	A
	LD	(SRC_FCB),A
	LD	A,(FILE_CUR)
	CALL	GET_FILE_PTR
	LD	DE,SRC_FCB+1
	LD	BC,11
	LDIR
	LD	HL,SRC_FCB+12
	LD	B,24
	XOR	A
CCTC_ZS:
	LD	(HL),A
	INC	HL
	DJNZ	CCTC_ZS

	; Format target filename into FAR_DMA_PTR (empty -> source 8.3 name)
	POP	HL
	CALL	GET_FAR_PTRS
	LD	A,(HL)
	OR	A
	JR	NZ,CCTC_CPY_NM
	LD	A,(FILE_CUR)
	CALL	GET_FILE_PTR
	LD	DE,(FAR_DMA_PTR)
	CALL	FORMAT_FCB11_TO_DE
	JR	CCTC_OPEN_SRC
CCTC_CPY_NM:
	LD	DE,(FAR_DMA_PTR)
	CALL	COPY_ZSTR_HL_DE

CCTC_OPEN_SRC:
	LD	DE,STR_SPIN_COPY
	CALL	SPIN_START
	LD	A,(CUR_USER)
	LD	E,A
	LD	C,32
	CALL	HOST_BDOS
	LD	HL,SRC_FCB
	CALL	BDOS_WITH_LOCAL_FCB_OPEN
	CP	0FFH
	JR	NZ,CCTC_SRC_OK
	CALL	SPIN_STOP
	JP	ACM_RESTORE_EXIT
CCTC_SRC_OK:

	; Create remote file on CPNET: via VFS_CMD_CREATE_FILE (9)
	CALL	ZERO_CPNET_PKT
	LD	A,9			; VFS_CMD_CREATE_FILE
	LD	(VFS_PKT+0),A
	LD	HL,(FAR_DMA_PTR)
	LD	(VFS_PKT+4),HL
	LD	DE,VFS_PKT
	CALL	HOST_VFS_EXEC
	JR	C,CCTC_CLS_SRC
	LD	A,(VFS_PKT+2)
	OR	A
	JR	NZ,CCTC_CLS_SRC

CCTC_RD_LP:
	LD	A,(CUR_USER)
	LD	E,A
	LD	C,32
	CALL	HOST_BDOS
	CALL	SET_FAR_DMA
	LD	HL,SRC_FCB
	LD	C,20			; BDOS Read Sequential -> FAR_DMA_PTR
	CALL	BDOS_LOCAL_FCB
	OR	A
	JR	NZ,CCTC_CLS_REM
	CALL	ZERO_CPNET_PKT
	LD	A,10			; VFS_CMD_WRITE_CHUNK
	LD	(VFS_PKT+0),A
	LD	HL,(FAR_DMA_PTR)
	LD	(VFS_PKT+6),HL
	LD	HL,128
	LD	(VFS_PKT+8),HL
	LD	DE,VFS_PKT
	CALL	HOST_VFS_EXEC
	CALL	SPIN_TICK
	JR	C,CCTC_CLS_REM
	LD	A,(VFS_PKT+2)
	OR	A
	JR	Z,CCTC_RD_LP

CCTC_CLS_REM:
	CALL	ZERO_CPNET_PKT
	LD	A,7			; VFS_CMD_CLOSE_FILE
	LD	(VFS_PKT+0),A
	LD	DE,VFS_PKT
	CALL	HOST_VFS_EXEC
CCTC_CLS_SRC:
	LD	A,(CUR_USER)
	LD	E,A
	LD	C,32
	CALL	HOST_BDOS
	LD	HL,SRC_FCB
	LD	C,16			; BDOS Close
	CALL	BDOS_LOCAL_FCB
	CALL	SPIN_STOP
	LD	A,(DST_VFS_MODE)
	CP	2
	JR	NZ,CCTC_DONE
	CALL	SCAN_DST_DIR		; Refresh CPNET: opposite pane
CCTC_DONE:
	JP	ACM_RESTORE_EXIT

; ZERO_CPNET_PKT: Zero VFS_PKT and stamp VFS_FLAG_CPNET + CPNET_UNIT
ZERO_CPNET_PKT:
	LD	HL,VFS_PKT
	LD	B,16
	XOR	A
ZCP_LP:
	LD	(HL),A
	INC	HL
	DJNZ	ZCP_LP
	LD	A,(CPNET_UNIT)
	LD	(VFS_PKT+1),A
	LD	A,80H			; VFS_FLAG_CPNET (bit 7)
	LD	(VFS_PKT+3),A
	RET

; FORMAT_FCB11_TO_DE: Convert 11-byte FCB name at HL into "NAME.EXT\0" at DE
FORMAT_FCB11_TO_DE:
	LD	B,8
FF11_N:
	LD	A,(HL)
	INC	HL
	CP	' '
	JR	Z,FF11_NN
	LD	(DE),A
	INC	DE
FF11_NN:
	DJNZ	FF11_N
	LD	A,(HL)
	CP	' '
	JR	Z,FF11_END
	LD	A,'.'
	LD	(DE),A
	INC	DE
	LD	B,3
FF11_E:
	LD	A,(HL)
	INC	HL
	CP	' '
	JR	Z,FF11_EN
	LD	(DE),A
	INC	DE
FF11_EN:
	DJNZ	FF11_E
FF11_END:
	XOR	A
	LD	(DE),A
	RET

;------------------------------------------------------------------------------
; CPNET_DELETE_FILE: Delete highlighted file on CPNET: via VFS_CMD_DELETE (11)
;------------------------------------------------------------------------------
CPNET_DELETE_FILE:
	LD	A,(FILE_COUNT)
	OR	A
	RET	Z
	LD	A,(FILE_CUR)
	CALL	GET_FILE_PTR
	PUSH	HL
	POP	IX
	LD	A,(IX+FENT_FLAGS)
	AND	FENT_IS_DIR
	RET	NZ
	LD	DE,STR_DEL_TITLE
	LD	HL,STR_DEL_MSG
	CALL	CONFIRM_YN_MODAL
	RET	C
	LD	A,(FILE_CUR)
	CALL	GET_FILE_PTR
	CALL	BUILD_VFS_FULL_PATH
	CALL	ZERO_CPNET_PKT
	LD	A,11			; VFS_CMD_DELETE_FILE
	LD	(VFS_PKT+0),A
	LD	HL,(FAR_DMA_PTR)
	LD	(VFS_PKT+4),HL
	LD	DE,STR_SPIN_DEL
	CALL	SPIN_START
	LD	DE,VFS_PKT
	CALL	HOST_VFS_EXEC
	CALL	SPIN_TICK
	CALL	SPIN_STOP
	JP	SCAN_CUR_DIR

;------------------------------------------------------------------------------
; CPNET_RENAME_FILE: Rename highlighted file on CPNET: via VFS_CMD_RENAME (12)
;------------------------------------------------------------------------------
CPNET_RENAME_FILE:
	LD	A,(FILE_COUNT)
	OR	A
	RET	Z
	LD	A,(FILE_CUR)
	CALL	GET_FILE_PTR
	PUSH	HL
	POP	IX
	LD	A,(IX+FENT_FLAGS)
	AND	FENT_IS_DIR
	RET	NZ
	LD	DE,STR_PRM_REN
	LD	HL,INPUT_BUF
	LD	B,12
	CALL	PROMPT_LINE_MODAL
	RET	C
	LD	A,(INPUT_BUF)
	OR	A
	RET	Z
	LD	A,(FILE_CUR)
	CALL	GET_FILE_PTR
	CALL	GET_FAR_PTRS
	LD	DE,(FAR_DMA_PTR)
	CALL	FORMAT_FCB11_TO_DE
	LD	HL,(FAR_DMA_PTR)
	LD	DE,32
	ADD	HL,DE
	EX	DE,HL			; DE = FAR_DMA_PTR + 32 (new name)
	LD	HL,INPUT_BUF
	CALL	COPY_ZSTR_HL_DE
	CALL	ZERO_CPNET_PKT
	LD	A,12			; VFS_CMD_RENAME_FILE
	LD	(VFS_PKT+0),A
	LD	HL,(FAR_DMA_PTR)
	LD	(VFS_PKT+4),HL
	LD	DE,32
	ADD	HL,DE
	LD	(VFS_PKT+6),HL
	LD	DE,STR_SPIN_REN
	CALL	SPIN_START
	LD	DE,VFS_PKT
	CALL	HOST_VFS_EXEC
	CALL	SPIN_TICK
	CALL	SPIN_STOP
	JP	SCAN_CUR_DIR

CALL_HL:
	JP	(HL)

;==============================================================================
; Strings & Read-Only Data
;==============================================================================
STR_INV_ON:	DB	27,"[7m",0
STR_INV_OFF:	DB	27,"[0m",0
STR_HDR_PFX:	DB	" [FILEMGR] ",0
STR_HDR_SRC:	DB	" Src:",0
STR_HDR_MASK:	DB	" Mask:",0
STR_HDR_SORT:	DB	" Sort:",0
STR_SORT_NAME:	DB	"Name",0
STR_SORT_EXT:	DB	"Ext ",0
STR_SORT_SIZE:	DB	"Size",0
STR_HDR_PANE:	DB	"  Pane:",0
STR_PANE_TREE:	DB	"Tree",0
STR_PANE_SRC:	DB	"Src ",0
STR_PANE_DST:	DB	"Dst ",0
STR_HDR_DST:	DB	" Dst:",0
STR_HDR_STAT:	DB	" Stats",0
STR_STAT_PFX:	DB	" | FILEMGR.PRL    | ",0
STR_GEOM_80:	DB	" 80x24",0
STR_GEOM_120:	DB	"120x40",0
STR_STAT_MID:	DB	" | CP/M  | ^K: Help        | Files:",0
STR_STAT_VFS:	DB	" | VFS   | ^K: Help        | Files:",0
STR_STAT_CPN:	DB	" | CPNET | ^K: Help        | Files:",0
STR_VFS_PFX:	DB	"VFS:",0
STR_CPN_PFX:	DB	"CPNET:",0
STR_TREE_CPN:	DB	"CPNET:/",0
STR_CPN_RES_T:	DB	"CP/NET Requires RESIDENT Mode",0
STR_CPN_RES_1:	DB	"Set CPNET.PRL to RESIDENT in PLUGIN.CFG",0
STR_CPN_RES_2:	DB	"(or Ctrl+P -> Config) to use CPNET: here",0
STR_CPN_NOT_T:	DB	"CPNET.PRL Not Installed",0
STR_CPN_NOT_1:	DB	"Add CPNET.PRL as RESIDENT in PLUGIN.CFG",0
STR_CPN_NOT_2:	DB	"to browse and copy CPNET: virtual files",0
STR_TREE_VFS:	DB	" VFS:U",0
STR_DIR_TAG:	DB	"      <DIR>    ",0
STR_LFN_DIR:	DB	"<DIR>",0
STR_STAT_FLS:	DB	" Tag:",0
STR_STAT_TAG:	DB	" | ",0
STR_SPIN_BOX:	DB	" [|]",0
STR_SPIN_CH:	DB	'|','/','-',5CH
STR_SPIN_COPY:	DB	"Copying",0
STR_SPIN_MOVE:	DB	"Moving ",0
STR_SPIN_DEL:	DB	"Delete ",0
STR_SPIN_REN:	DB	"Rename ",0
STR_SPIN_SCAN:	DB	"Scan   ",0
STR_KB_SFX:	DB	" KB  ",0
STR_KB_ONLY:	DB	" KB",0
STR_ATTR_RW:	DB	"R/W",0
STR_ATTR_RO:	DB	"R/O",0
STR_NO_FILES:	DB	"  (No matching files)",0
STR_ST_DRV:	DB	" DRIVE : ",0
STR_ST_MSK:	DB	" MASK  : ",0
STR_ST_FLS:	DB	" FILES : ",0
STR_ST_TKB:	DB	" TOTAL : ",0
STR_ST_TAG:	DB	" TAGGED: ",0
STR_ST_GKB:	DB	" TAG KB: ",0
STR_ST_H1:	DB	" [E] Open in SE.COM",0
STR_ST_H2:	DB	" [V] ASCII/Hex View",0
STR_VIEW_HDR:	DB	" [FILEMGR VIEW]  Mode: ",0
STR_MODE_ASC:	DB	"ASCII  ([H]=Hex [Space]=Next [Q]=Back)",0
STR_MODE_HEX:	DB	"HEX    ([H]=ASC [Space]=Next [Q]=Back)",0
STR_VIEW_FTR:	DB	" | FILEMGR VIEWER | [H]=Toggle Hex/ASCII "
		DB	"[Up/Down/Space]=Scroll [Q/ESC]=Return | ",0
STR_ABOUT_TITLE:
	DB	"FILEMGR.PRL v"
	INCLUDE	"ver_gen/ver_filemgr_raw.inc"
	DB	" - Split-Pane File Manager", 0
STR_ABOUT_L1:	DB	"Tree/File Manager, Tagging & Hex Viewer.",0
STR_ABOUT_L2:	DB	"Supports 80x24 & 120x40, Edit via API +119.",0
STR_HLP_HDR80:	DB	" FILEMGR.PRL - Keyboard Reference & Usage "
		DB	"Guide (80x24)",0
STR_HLP_HDR120:	DB	" FILEMGR.PRL - Full Keyboard Reference & "
		DB	"Usage Guide (120x40 Wide Mode)",0
STR_HLP_FTR:	DB	" Press any key (or ESC / Q) to return to "
		DB	"File Manager",0
STR_PRESS_KEY:	DB	"Press any key to continue...",0

; Packed NUL-terminated lines for 80x24 full-screen help (20 rows, <= 78 cols)
HELP_BODY_80:
	DB	" NAVIGATION & PANES",0
	DB	"  Up / Down or K / J     Move highlight up or down in "
	DB	"active pane",0
	DB	"  PgUp / PgDn (^B / ^V)  Scroll active pane up or down "
	DB	"one full page",0
	DB	"  TAB / Left / Right     Cycle active pane (Tree -> "
	DB	"Source -> Dest)",0
	DB	"  Enter                  Select tree node, open dir, or "
	DB	"view file",0
	DB	"  X                      Swap Source and Destination "
	DB	"panes",0
	DB	" LOGGING DRIVES & VOLUMES (Press L)",0
	DB	"  L  Log Drive / User    Changes active pane (Source, or "
	DB	"Dest in Dst)",0
	DB	"     CP/M examples:      J -> J0:   J1 -> J1: (Drive J, "
	DB	"User 1) 0..15",0
	DB	"     Other volumes:      VFS or U0..U7 (FATFS)    CPNET "
	DB	"(CP/NET host)",0
	DB	" FILE ACTIONS & TAGGING",0
	DB	"  E  Edit in SE.COM      Open highlighted file directly "
	DB	"in SE editor",0
	DB	"  V  View File           Full-screen viewer (H=Hex/ASCII "
	DB	"Q/ESC=Exit)",0
	DB	"  C  Copy  /  M  Move    Copy or Move file(s) from "
	DB	"Source -> Dest",0
	DB	"  R  Rename  /  D  Del   Rename highlighted file; Delete "
	DB	"selected/tag",0
	DB	"  T or Space             Tag / untag highlighted file "
	DB	"and move down",0
	DB	"  Ctrl+T  /  Ctrl+U      Tag all files  /  Untag all "
	DB	"files in pane",0
	DB	"  F  Filter  /  S  Sort  Set mask (e.g. *.ASM, *.*); "
	DB	"Name/Ext/Size",0
	DB	"  Ctrl+K  /  Q or ESC    Show this help screen; Exit "
	DB	"back to SE.COM",0
	DB	" Tip: Press TAB into Dest pane, then press L and type "
	DB	"J1 + Enter -> J1:",0
	DB	0FFH

; Packed NUL-terminated lines for 120x40 full-screen help (36 rows, <= 116 cols)
HELP_BODY_120:
	DB	0
	DB	" NAVIGATION & PANE FOCUS",0
	DB	"  Up / Down  (or K / J)     Move selection bar up or "
	DB	"down within the active pane",0
	DB	"  PgUp / PgDn (^B / ^V)     Scroll the active pane up "
	DB	"or down by one full page",0
	DB	"  TAB                       Cycle focus across panes: "
	DB	"Tree -> Source Pane -> Destination Pane",0
	DB	"  Left / Right Arrows       Move focus directly between "
	DB	"Tree, Source, and Destination panes",0
	DB	"  Enter                     In Tree: log drive/user; "
	DB	"in File Pane: open directory or view file",0
	DB	"  X                         Swap Source and Destination "
	DB	"panes (swaps drives, users, and paths)",0
	DB	0
	DB	" LOGGING DRIVES, USER AREAS & VOLUMES  (Press L)",0
	DB	"  L  Log Drive / Volume     Opens prompt to change the "
	DB	"active pane (Source, or Dest when in Dest)",0
	DB	"     CP/M Drive & User:     Type drive A..P with "
	DB	"optional user 0..15 (default user 0), press Enter:",0
	DB	"                              J    -> logs J0: (Drive J,"
	DB	" User 0)     B   -> logs B0: (Drive B, User 0)",0
	DB	"                              J1   -> logs J1: (Drive J,"
	DB	" User 1)     J15 -> logs J15: (Drive J, User 15)",0
	DB	"     FATFS / SD Volumes:    Type VFS (active unit) or "
	DB	"U0..U7 (HBIOS unit) when FATFS.PRL is loaded",0
	DB	"     CP/NET Host Volume:    Type CPNET (or CPN) to "
	DB	"browse and transfer files with the CP/NET host",0
	DB	"     Dual-Pane Tip:         Press TAB until the "
	DB	"Destination pane is active, press L, then type J1",0
	DB	"                            + Enter to copy/move files "
	DB	"directly from Source (J0:) to Dest (J1:)",0
	DB	0
	DB	" FILE VIEWING, EDITING & MANAGEMENT",0
	DB	"  E  Edit in SE.COM         Open the highlighted file "
	DB	"directly in SE.COM (CP/M, FATFS, or CPNET)",0
	DB	"  V  View File              Open built-in full-screen "
	DB	"viewer (H=Hex/ASCII, Space/PgDn, Q/ESC=Exit)",0
	DB	"  C  Copy  (Src -> Dst)     Copy highlighted file (or "
	DB	"all tagged files) from Source to Destination",0
	DB	"  M  Move  (Src -> Dst)     Move highlighted file (or "
	DB	"all tagged files) from Source to Destination",0
	DB	"  R  Rename File            Prompt for a new CP/M 8.3 "
	DB	"(or VFS/CPNET) name for the highlighted file",0
	DB	"  D  Delete File(s)         Delete highlighted file or "
	DB	"all tagged files (prompts Y/N to confirm)",0
	DB	0
	DB	" BATCH TAGGING, FILTERING & SORTING",0
	DB	"  T  or  Space              Toggle tag marker (*) on "
	DB	"highlighted file and advance to next entry",0
	DB	"  Ctrl+T  /  Ctrl+U         Tag all files in the active "
	DB	"pane  /  Untag all files in the active pane",0
	DB	"  F  Filter Wildcard        Filter files by CP/M mask "
	DB	"(e.g. *.ASM, *.C, SE*.*, or *.* to show all)",0
	DB	"  S  Cycle Sort Order       Cycle file sort order: "
	DB	"Name (ascending) -> Extension -> Size (desc)",0
	DB	0
	DB	" HELP & EXIT",0
	DB	"  Ctrl+K                    Display this full-screen "
	DB	"keyboard reference and usage guide",0
	DB	"  Q,  ESC,  or  Ctrl+C      Exit FILEMGR.PRL and return "
	DB	"cleanly to SE.COM (restores drive/user)",0
	DB	0FFH
STR_DEL_TITLE:	DB	"Confirm File Deletion",0
STR_DEL_MSG:	DB	"Delete selected / tagged file(s)?",0
STR_YN_KEYS:	DB	"[Y]es to delete   [N]o / [ESC] to cancel",0
STR_PRM_FILT:	DB	"Filter Mask (e.g. *.PRL, *.*):",0
STR_PRM_DRV:	DB	"Log Drive & User (e.g. J0, J1, CPNET):",0
STR_PRM_REN:	DB	"Rename To (8.3 filename):",0
STR_PRM_COPY:	DB	"Copy To (e.g. J1: or J1:NAME.EXT):",0
STR_PRM_MOVE:	DB	"Move To (e.g. J1: or J1:NAME.EXT):",0
STR_RO_TITLE:	DB	"File Is Read-Only (R/O)",0
STR_RO_L1:	DB	"Target file has CP/M R/O attribute set.",0
STR_RO_DST_1:	DB	"Destination file has CP/M R/O attribute.",0
STR_RO_BATCH_1:	DB	"One or more R/O files were skipped.",0
STR_RO_L2:	DB	"Use STAT $R/W to unlock before modifying.",0
STR_SELF_T:	DB	"Cannot Copy/Move Onto Self",0
STR_SELF_1:	DB	"Source and destination refer to the same",0
STR_SELF_2:	DB	"file. Operation cancelled; file intact.",0
STR_WR_ERR_T:	DB	"Copy / Move Failed",0
STR_WR_ERR_1:	DB	"Destination disk or directory is full.",0
STR_WR_ERR_2:	DB	"Source file preserved; partial removed.",0
STR_REN_ERR_T:	DB	"Rename Failed",0
STR_REN_ERR_1:	DB	"Could not rename file on CP/M drive.",0
STR_REN_ERR_2:	DB	"Check filename or target availability.",0
STR_BLANK_48:	DB	" ",0

;==============================================================================
; Variables & Workspace (In-Bank Far RAM)
;==============================================================================
HOST_API_PTR:	DW	0
FAR_DMA_PTR:	DW	0
FAR_FCB_PTR:	DW	0
HOST_COLS:	DB	80
HOST_ROWS:	DB	24
TREE_W:		DB	12
FILE_W:		DB	33
STAT_W:		DB	0
DATA_ROWS:	DB	21
IS_WIDE:	DB	0
IS_NEXTCPM:	DB	0
CUR_INV:	DB	0
COL_REM:	DB	0
ORIG_DRIVE:	DB	0
ORIG_USER:	DB	0
ACTIVE_PANE:	DB	1
LAST_FILE_PANE:	DB	1
RENDER_PANE_ID:	DB	1
TMP_LOG_DRV:	DB	0
ACM_SWAPPED:	DB	0
DAP_SYNC_NEEDED: DB	0
SORT_MODE:	DB	0
RETURN_CODE:	DB	0
KNOWN_DRIVES_MASK: DW	0
USER_BITMASK:	DW	0
TREE_COUNT:	DB	0
TREE_CUR:	DB	0
TREE_TOP:	DB	0

; Contiguous 81-byte Source & Destination Pane State Blocks (swapped in-place)
PANE_STATE_LEN	EQU	81
SRC_STATE_BLK:
CUR_DRIVE:	DB	0
CUR_USER:	DB	0
FILE_COUNT:	DB	0
FILE_CUR:	DB	0
FILE_TOP:	DB	0
TOTAL_KB:	DW	0
TAG_COUNT:	DW	0
TAG_KB:		DW	0
CUR_FILE_TBL:	DW	0
CUR_LFN_TBL:	DW	0
IN_VFS_MODE:	DB	0
VFS_UNIT:	DB	0
VFS_PATH:	DS	64

DST_STATE_BLK:
DST_DRIVE:	DB	0
DST_USER:	DB	0
DST_FILE_COUNT:	DB	0
DST_FILE_CUR:	DB	0
DST_FILE_TOP:	DB	0
DST_TOTAL_KB:	DW	0
DST_TAG_COUNT:	DW	0
DST_TAG_KB:	DW	0
DST_FILE_TBL:	DW	0
DST_LFN_TBL:	DW	0
DST_VFS_MODE:	DB	0
DST_VFS_UNIT:	DB	0
DST_VFS_PATH:	DS	64
TMP_FLAGS:	DB	0
TMP_REC:	DW	0
SORT_OUTER:	DB	0
PTR_I:		DW	0
PTR_A:		DW	0
PTR_B:		DW	0
IS_MOVE_OP:	DB	0
COPY_WRITE_ERR:	DB	0
FM_RO_SKIPPED:	DB	0
VIEW_HEX:	DB	0
VIEW_OFF:	DW	0
VIEW_LEN:	DW	0
VIEW_PTR:	DW	0
VIEW_REM:	DW	0
DEC_STARTED:	DB	0
PLM_BUF:	DW	0
PLM_MAX:	DB	0
PLM_LEN:	DB	0
PLM_ROW:	DW	0
TARGET_DRIVE:	DB	0
TARGET_USER:	DB	0
COPY_NAME_PTR:	DW	0
VFS_AVAIL:	DB	0
VFS_DEF_UNIT:	DB	0
CPNET_STATE:	DB	0
CPNET_UNIT:	DB	1
VFS_USE_LFN:	DB	0
VFS_RAW_IDX:	DB	0
UI_READY:	DB	0
SPIN_ACTIVE:	DB	0
SPIN_IDX:	DB	0
SPIN_DIV:	DB	0
VFS_PKT:	DS	16

FILTER_STR:	DS	16
FILTER_FCB:	DS	11
TMP_NAME:	DS	11
DEC_BUF:	DS	8
INPUT_BUF:	DS	24
SRC_FCB:	DS	36
DST_FCB:	DS	36
FM_BSS_BASE:
TREE_TABLE	EQU	FM_BSS_BASE
FILE_TABLE	EQU	TREE_TABLE + (MAX_TREE * 2)
DST_FILE_TABLE	EQU	FILE_TABLE + (MAX_FILES * FENT_SIZE)
VIEW_BUF	EQU	DST_FILE_TABLE + (MAX_FILES * FENT_SIZE)
VFS_LFN_TABLE	EQU	VIEW_BUF + 3072
DST_VFS_LFN_TABLE EQU	VFS_LFN_TABLE + (VFS_LFN_MAX * VFS_LFN_STRIDE)
