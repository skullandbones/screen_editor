;==============================================================================
; HAL_NEXT_STORAGE.ASM: Hardware Abstraction Layer - Native Next Storage Driver
;
; Purpose:
;   Implements native NextZXOS / ESXDOS file system services via RST 08h
;   system calls (F_OPEN, F_CLOSE, F_READ, F_WRITE, F_SEEK, F_OPENDIR).
;   Provides direct FAT16/FAT32 SD card file access for Profile 3
;   (Native ZX Spectrum Next / NextZXOS).
;
; Part of SE.COM / ZX Spectrum Next Modular Screen Editor Architecture
;==============================================================================

;------------------------------------------------------------------------------
; NextZXOS / ESXDOS RST 08h Syscall Definitions
;------------------------------------------------------------------------------
ESX_RST_SYS		EQU	008H	; RST 08h: ESXDOS system call vector

ESX_SYS_M_GETSETDRV	EQU	137	; M_GETSETDRV: Get/set current drive
ESX_SYS_F_OPEN		EQU	154	; F_OPEN: Open / create file
ESX_SYS_F_CLOSE		EQU	155	; F_CLOSE: Close file handle
ESX_SYS_F_SYNC		EQU	156	; F_SYNC: Flush cached writes
ESX_SYS_F_READ		EQU	157	; F_READ: Read byte block
ESX_SYS_F_WRITE		EQU	158	; F_WRITE: Write byte block
ESX_SYS_F_SEEK		EQU	159	; F_SEEK: Set 32-bit file position
ESX_SYS_F_FSTAT		EQU	161	; F_FSTAT: Get open file status/size
ESX_SYS_F_OPENDIR	EQU	163	; F_OPENDIR: Open directory stream
ESX_SYS_F_READDIR	EQU	164	; F_READDIR: Read directory entry
ESX_SYS_F_GETCWD	EQU	168	; F_GETCWD: Get current directory path
ESX_SYS_F_CHDIR		EQU	169	; F_CHDIR: Change directory
ESX_SYS_F_UNLINK	EQU	173	; F_UNLINK (0xAD): Delete file

; File Access Modes
ESX_MODE_READ		EQU	001H	; Open for read access
ESX_MODE_WRITE		EQU	002H	; Open for write access
ESX_MODE_OPEN_EXIST	EQU	000H	; Open existing file (error if missing)
ESX_MODE_OPEN_CREAT	EQU	008H	; Open existing or create if missing
ESX_MODE_CREAT_TRUNC	EQU	00CH	; Create new or truncate existing file

ESX_DRIVE_CURRENT	EQU	02AH	; Drive '*' = current active drive

;------------------------------------------------------------------------------
; Native Next Storage State Variables & Overlaid Buffers
;------------------------------------------------------------------------------
NATIVE_FT_ENTRIES	EQU	4
NATIVE_FILE_TABLE:	DS	12	; 4 entries (FCB DW, Handle DB)
NATIVE_DMA_ADDR:	DW	DEFAULT_DMA ; Current DMA address
NEXT_DIR_HANDLE:	DB	0	; Active directory handle
NEXT_SEEK_B0:		DB	0
NEXT_SEEK_B1:		DB	0
NEXT_SEEK_B2:		DB	0
NEXT_SEEK_B3:		DB	0
NEXT_CUR_HANDLE:	DB	0
NEXT_CS_FCB:		DW	0
NEXT_SEARCH_FCB:	DW	0
NEXT_DRV_INITED:	DB	0
NEXT_HAS_DRV_PREFIX:	DB	0	; 1 on real NextZXOS ("C:/..."), 0 leg.
NEXT_EMIT_DOTDOT:	DB	0	; 1 to emit synthetic "../" dir entry
NEXT_DIR_ESX_DRV:	DB	0	; Active esxDOS drive for dir search
NEXT_TMP_ESX_DRV:	DB	0	; Scratch esxDOS drive byte
NEXT_DIR_TMP_DRV:	DB	0	; Scratch 1-based drive (1..16)
NEXT_DIR_LAST_SLASH:	DW	0	; Last '/' pointer in NEXT_ESX_PATH_BUF

; Dedicated $8000..$BFFF buffers owned by hal_next_esx_tramp.asm
NEXT_DIR_ENTRY_BUF	EQU	NEXT_ESX_DIR_BUF	; 64 bytes
NATIVE_PATH_BUF		EQU	NEXT_ESX_PATH_BUF	; 64 bytes

;==============================================================================
; Native BDOS Compatibility Shim for NextZXOS
; Maps CP/M BDOS calls (CALL BDOS_ENTRY) to NextZXOS ESXDOS RST 08h syscalls
;==============================================================================

;------------------------------------------------------------------------------
; NATIVE_BDOS_ENTRY: Core BDOS emulation entry point
;
; Inputs:
;   C = BDOS Function Number
;   DE = Parameter (e.g. FCB address, string address, byte value in E)
;
; Outputs:
;   A = Return value (or HL for 16-bit returns like version / login vector)
;
; Preserves / Modifies:
;   Follows CP/M BDOS calling convention.
;------------------------------------------------------------------------------
NATIVE_BDOS_ENTRY:
	PUSH IX
	CALL NATIVE_BDOS_DISPATCH
	POP IX
	RET

NATIVE_BDOS_DISPATCH:
	LD A,C
	CP 26				; BDOS 26: Set DMA Address
	JR Z,NBDOS_SET_DMA
	CP 25				; BDOS 25: Return Current Disk
	JR Z,NBDOS_GET_DISK
	CP 14				; BDOS 14: Select Disk
	JR Z,NBDOS_SELECT_DISK
	CP 32				; BDOS 32: Get/Set User Area
	JP Z,NBDOS_GETSET_USER
	CP 12				; BDOS 12: Return Version
	JP Z,NBDOS_VERSION
	CP 24				; BDOS 24: Return Login Vector
	JP Z,NBDOS_LOGIN_VEC
	CP 15				; BDOS 15: Open File
	JP Z,NBDOS_OPEN_FILE
	CP 16				; BDOS 16: Close File
	JP Z,NBDOS_CLOSE_FILE
	CP 19				; BDOS 19: Delete File
	JP Z,NBDOS_DELETE_FILE
	CP 20				; BDOS 20: Read Sequential
	JP Z,NBDOS_READ_SEQ
	CP 21				; BDOS 21: Write Sequential
	JP Z,NBDOS_WRITE_SEQ
	CP 22				; BDOS 22: Make File
	JP Z,NBDOS_MAKE_FILE
	CP 33				; BDOS 33: Read Random
	JP Z,NBDOS_READ_RAND
	CP 34				; BDOS 34: Write Random
	JP Z,NBDOS_WRITE_RAND
	CP 35				; BDOS 35: Compute File Size
	JP Z,NBDOS_COMPUTE_SIZE
	CP 17				; BDOS 17: Search First
	JP Z,NBDOS_SEARCH_FIRST
	CP 18				; BDOS 18: Search Next
	JP Z,NBDOS_SEARCH_NEXT
	CP 2				; BDOS 2: Console Output
	JP Z,NBDOS_CON_OUT
	CP 6				; BDOS 6: Direct Console I/O
	JP Z,NBDOS_CON_DIRECT
	CP 9				; BDOS 9: Print String '$'
	JP Z,NBDOS_PRINT_STR
	CP 11				; BDOS 11: Console Status
	JP Z,NBDOS_CON_STATUS
	CP 1				; BDOS 1: Console Input
	JP Z,NBDOS_CON_IN
	XOR A
	RET

; Console Handlers
NBDOS_SET_DMA:
	; Remap legacy CP/M default DMA (0x0080, 48K ROM on SE.NEX) to RAM buf
	PUSH DE
	LD A,D
	OR A
	JR NZ,NSDMA_STORE
	LD A,E
	CP 080H
	JR NZ,NSDMA_STORE
	LD DE,DEFAULT_DMA_BUF
NSDMA_STORE:
	LD (NATIVE_DMA_ADDR),DE
	POP DE
	XOR A
	RET

NBDOS_GET_DISK:
	CALL NATIVE_INIT_DRIVE
	LD A,(CURRENT_DEFAULT_DRIVE)
	RET

NBDOS_SELECT_DISK:
	LD A,E
	LD (CURRENT_DEFAULT_DRIVE),A
	LD A,(NEXT_HAS_DRV_PREFIX)
	OR A
	JR Z,NSD_DONE
	PUSH BC
	PUSH DE
	PUSH HL
	PUSH IX
	LD A,E
	INC A				; 1..16
	CALL NATIVE_DRIVE_TO_ESX
	PUSH AF
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_M_GETSETDRV
	POP AF
	CALL NATIVE_REFRESH_CWD_ESX
	POP IX
	POP HL
	POP DE
	POP BC
NSD_DONE:
	XOR A
	RET

NBDOS_GETSET_USER:
	LD A,E
	CP 0FFH
	JR Z,NBDOS_GET_USER
	LD (ORIG_CPM_USER),A
	LD (CURRENT_DIR_USER),A
	RET
NBDOS_GET_USER:
	LD A,(ORIG_CPM_USER)
	RET

NBDOS_VERSION:
	LD HL,0022H			; CP/M 2.2
	LD A,022H
	RET

NBDOS_LOGIN_VEC:
	; Probe mounted NextZXOS drives A..P into 16-bit CP/M login vector HL
	PUSH BC
	PUSH DE
	CALL NATIVE_INIT_DRIVE
	LD HL,0
	LD DE,0001H			; Bit mask for current drive (0..15)
	LD B,1				; 1-based drive index (1=A .. 16=P)
NLV_LOOP:
	LD A,B
	CALL NATIVE_CHECK_DRIVE_EXISTS
	JR C,NLV_NEXT
	LD A,L
	OR E
	LD L,A
	LD A,H
	OR D
	LD H,A
NLV_NEXT:
	SLA E
	RL D
	INC B
	LD A,B
	CP 17
	JR C,NLV_LOOP
	LD A,H
	OR L
	JR NZ,NLV_DONE
	LD HL,0004H			; Fallback: Drive C:
NLV_DONE:
	POP DE
	POP BC
	RET

NBDOS_CON_OUT:
	LD A,E
	CALL PUTC
	XOR A
	RET

NBDOS_CON_DIRECT:
	LD A,E
	CP 0FFH
	JR NZ,NBDOS_CON_OUT
	CALL CHECK_KEY_READY
	OR A
	RET Z				; Z set, A = 0: no key
	CALL NATIVE_CONIN
	RET

NBDOS_PRINT_STR:
	PUSH HL
	PUSH DE
	EX DE,HL
NBDOS_PSTR_LOOP:
	LD A,(HL)
	CP '$'
	JR Z,NBDOS_PSTR_DONE
	OR A
	JR Z,NBDOS_PSTR_DONE
	CALL PUTC
	INC HL
	JR NBDOS_PSTR_LOOP
NBDOS_PSTR_DONE:
	POP DE
	POP HL
	XOR A
	RET

NBDOS_CON_STATUS:
	CALL CHECK_KEY_READY
	OR A
	RET Z
	LD A,0FFH
	RET

NBDOS_CON_IN:
	CALL NATIVE_CONIN
	RET

;------------------------------------------------------------------------------
; NATIVE_FIND_HANDLE: Find NextZXOS file handle for FCB at DE
;------------------------------------------------------------------------------
NATIVE_FIND_HANDLE:
	LD HL,NATIVE_FILE_TABLE
	LD B,NATIVE_FT_ENTRIES
NFH_LOOP:
	LD A,(HL)
	CP E
	JR NZ,NFH_NEXT
	INC HL
	LD A,(HL)
	CP D
	JR NZ,NFH_NEXT_DEC
	INC HL
	LD A,(HL)			; A = handle
	OR A				; Carry = 0
	RET
NFH_NEXT_DEC:
	DEC HL
NFH_NEXT:
	INC HL
	INC HL
	INC HL
	DJNZ NFH_LOOP
	SCF				; Carry = 1 (not found)
	RET

;------------------------------------------------------------------------------
; NATIVE_ALLOC_HANDLE: Register handle A for FCB at DE
;------------------------------------------------------------------------------
NATIVE_ALLOC_HANDLE:
	PUSH BC
	PUSH HL
	LD C,A				; Save handle in C
	LD HL,NATIVE_FILE_TABLE
	LD B,NATIVE_FT_ENTRIES
NAH_LOOP:
	LD A,(HL)
	INC HL
	OR (HL)
	DEC HL
	JR Z,NAH_FOUND
	LD A,(HL)
	CP E
	JR NZ,NAH_NEXT
	INC HL
	LD A,(HL)
	CP D
	JR NZ,NAH_NEXT_DEC
	DEC HL
	JR NAH_FOUND
NAH_NEXT_DEC:
	DEC HL
NAH_NEXT:
	INC HL
	INC HL
	INC HL
	DJNZ NAH_LOOP
	LD HL,NATIVE_FILE_TABLE
NAH_FOUND:
	LD (HL),E
	INC HL
	LD (HL),D
	INC HL
	LD (HL),C
	POP HL
	POP BC
	RET

;------------------------------------------------------------------------------
; NATIVE_FREE_HANDLE: Unregister handle for FCB at DE
;------------------------------------------------------------------------------
NATIVE_FREE_HANDLE:
	PUSH BC
	PUSH HL
	LD HL,NATIVE_FILE_TABLE
	LD B,NATIVE_FT_ENTRIES
NFREE_LOOP:
	LD A,(HL)
	CP E
	JR NZ,NFREE_NEXT
	INC HL
	LD A,(HL)
	CP D
	JR NZ,NFREE_NEXT_DEC
	DEC HL
	LD (HL),0
	INC HL
	LD (HL),0
	INC HL
	LD (HL),0
	POP HL
	POP BC
	RET
NFREE_NEXT_DEC:
	DEC HL
NFREE_NEXT:
	INC HL
	INC HL
	INC HL
	DJNZ NFREE_LOOP
	POP HL
	POP BC
	RET

;------------------------------------------------------------------------------
; FCB_TO_PATH: Convert CP/M FCB at DE to null-terminated 8.3 filename
;------------------------------------------------------------------------------
FCB_TO_PATH:
	PUSH HL
	INC DE				; Skip drive byte (byte 0)
	LD B,8
FTP_NLOOP:
	LD A,(DE)
	CP ' '
	JR Z,FTP_NSPACE
	LD (HL),A
	INC HL
	INC DE
	DJNZ FTP_NLOOP
	JR FTP_CHKEXT
FTP_NSPACE:
	INC DE
	DJNZ FTP_NSPACE

FTP_CHKEXT:
	LD A,(DE)
	CP ' '
	JR NZ,FTP_WRITEDOT
	INC DE
	LD A,(DE)
	CP ' '
	JR NZ,FTP_WRITEDOT_1
	INC DE
	LD A,(DE)
	CP ' '
	JR Z,FTP_END
	DEC DE
	DEC DE
	JR FTP_WRITEDOT

FTP_WRITEDOT_1:
	DEC DE
FTP_WRITEDOT:
	LD (HL),'.'
	INC HL
	LD B,3
FTP_EXLOOP:
	LD A,(DE)
	CP ' '
	JR Z,FTP_END
	LD (HL),A
	INC HL
	INC DE
	DJNZ FTP_EXLOOP

FTP_END:
	LD (HL),0
	POP HL
	RET

;------------------------------------------------------------------------------
; File I/O BDOS Operations
;------------------------------------------------------------------------------
NBDOS_OPEN_FILE:
	PUSH DE
	LD A,(DE)
	CALL NATIVE_DRIVE_TO_ESX
	LD (NEXT_TMP_ESX_DRV),A
	LD HL,NATIVE_PATH_BUF
	CALL FCB_TO_PATH
	PUSH HL
	POP IX
	LD A,(NEXT_TMP_ESX_DRV)
	LD B,ESX_MODE_READ | ESX_MODE_OPEN_EXIST
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_OPEN
	JP NC,NOF_OK
	; Fallback for .OVL / .PRL / .CFG in launch directory (NEXT_BOOT_CWD)
	POP DE
	PUSH DE
	CALL NATIVE_IS_APP_ASSET_FCB
	JR NC,NOF_FAIL
	LD A,(NEXT_BOOT_CWD)
	OR A
	JR Z,NOF_FAIL
	LD HL,NEXT_BOOT_CWD
	LD DE,NATIVE_PATH_BUF
	CALL NATIVE_COPY_ZSTR63
	; Ensure trailing '/' before appending 8.3 name
	LD HL,NATIVE_PATH_BUF
NOF_FB_END:
	LD A,(HL)
	OR A
	JR Z,NOF_FB_AT_END
	INC HL
	JR NOF_FB_END
NOF_FB_AT_END:
	DEC HL
	LD A,(HL)
	INC HL
	CP '/'
	JR Z,NOF_FB_CAT
	LD (HL),'/'
	INC HL
NOF_FB_CAT:
	POP DE
	PUSH DE
	CALL FCB_TO_PATH
	; Extract optional "X:" drive prefix so F_OPEN works across drives
	LD HL,NATIVE_PATH_BUF
	INC HL
	LD A,(HL)
	DEC HL
	CP ':'
	JR NZ,NOF_FB_CUR_DRV
	LD A,(HL)
	CALL TO_UPPER
	SUB 'A' - 1			; 1..16
	CALL NATIVE_DRIVE_TO_ESX
	INC HL
	INC HL				; Skip "X:"
	JR NOF_FB_OPEN
NOF_FB_CUR_DRV:
	LD A,ESX_DRIVE_CURRENT
NOF_FB_OPEN:
	PUSH HL
	POP IX
	LD B,ESX_MODE_READ | ESX_MODE_OPEN_EXIST
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_OPEN
	JR NC,NOF_OK
NOF_FAIL:
	POP DE
	LD A,0FFH			; Not found
	RET

; Return Carry=1 if FCB at DE has extension OVL, PRL, or CFG (preserves DE)
NATIVE_IS_APP_ASSET_FCB:
	PUSH BC
	PUSH DE
	PUSH HL
	LD HL,9
	ADD HL,DE
	EX DE,HL			; DE = FCB+9
	LD HL,NATIVE_ASSET_EXTS
	LD B,3
NIAA_EXT_LP:
	PUSH DE
	LD C,3
NIAA_CH_LP:
	LD A,(DE)
	CP (HL)
	JR NZ,NIAA_NEXT
	INC DE
	INC HL
	DEC C
	JR NZ,NIAA_CH_LP
	POP DE
	POP HL
	POP DE
	POP BC
	SCF
	RET
NIAA_NEXT:
	INC HL
	DEC C
	JR NZ,NIAA_NEXT
	POP DE
	DJNZ NIAA_EXT_LP
	POP HL
	POP DE
	POP BC
	OR A
	RET

NATIVE_ASSET_EXTS:
	DB	"OVLPRLCFG"

NOF_OK:
	POP DE
	CALL NATIVE_ALLOC_HANDLE
	XOR A
	LD HL,12
	ADD HL,DE
	LD (HL),A			; EX
	INC HL
	LD (HL),A			; S1
	INC HL
	LD (HL),A			; S2
	INC HL
	LD (HL),128			; RC
	LD HL,32
	ADD HL,DE
	LD (HL),A			; CR
	XOR A
	RET

NBDOS_CLOSE_FILE:
	CALL NATIVE_FIND_HANDLE
	JR C,NCF_CLOSED
	PUSH DE
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_CLOSE
	POP DE
	CALL NATIVE_FREE_HANDLE
NCF_CLOSED:
	XOR A
	RET

NBDOS_MAKE_FILE:
	PUSH DE
	LD A,(DE)
	CALL NATIVE_DRIVE_TO_ESX
	LD (NEXT_TMP_ESX_DRV),A
	LD HL,NATIVE_PATH_BUF
	CALL FCB_TO_PATH
	PUSH HL
	POP IX
	LD A,(NEXT_TMP_ESX_DRV)
	LD B,ESX_MODE_WRITE | ESX_MODE_CREAT_TRUNC
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_OPEN
	JR NC,NMF_OK
	POP DE
	LD A,0FFH
	RET

NMF_OK:
	POP DE
	CALL NATIVE_ALLOC_HANDLE
	XOR A
	LD HL,12
	ADD HL,DE
	LD (HL),A			; EX
	INC HL
	LD (HL),A			; S1
	INC HL
	LD (HL),A			; S2
	INC HL
	LD (HL),A			; RC = 0
	LD HL,32
	ADD HL,DE
	LD (HL),A			; CR = 0
	XOR A
	RET

NBDOS_DELETE_FILE:
	PUSH DE
	LD A,(DE)
	CALL NATIVE_DRIVE_TO_ESX
	LD (NEXT_TMP_ESX_DRV),A
	LD HL,NATIVE_PATH_BUF
	CALL FCB_TO_PATH
	PUSH HL
	POP IX
	LD A,(NEXT_TMP_ESX_DRV)
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_UNLINK
	POP DE
	JR C,NDEL_ERR
	XOR A
	RET
NDEL_ERR:
	LD A,0FFH
	RET

;------------------------------------------------------------------------------
; NATIVE_PAD_DMA_EOF: Pad short read (BC < 128) in NATIVE_DMA_ADDR with 0x1A
;------------------------------------------------------------------------------
NATIVE_PAD_DMA_EOF:
	LD A,B
	OR A
	RET NZ
	LD A,C
	CP 128
	RET NC
	PUSH HL
	PUSH DE
	PUSH BC
	LD HL,(NATIVE_DMA_ADDR)
	LD B,0
	ADD HL,BC
	LD A,128
	SUB C
	LD B,A
NPDE_LOOP:
	LD (HL),01AH			; Pad with CP/M ^Z EOF
	INC HL
	DJNZ NPDE_LOOP
	POP BC
	POP DE
	POP HL
	RET

;------------------------------------------------------------------------------
; NATIVE_CALC_WRITE_LEN: Trim trailing 0x1A EOF padding from 128B DMA record
; Output: BC = actual bytes to write (0..128)
;------------------------------------------------------------------------------
NATIVE_CALC_WRITE_LEN:
	PUSH HL
	LD HL,(NATIVE_DMA_ADDR)
	LD BC,127
	ADD HL,BC
	LD B,128
NCWL_LOOP:
	LD A,(HL)
	CP 01AH
	JR NZ,NCWL_DONE
	DEC HL
	DJNZ NCWL_LOOP
NCWL_DONE:
	LD C,B
	LD B,0
	POP HL
	RET

;------------------------------------------------------------------------------
; NATIVE_COPY_DMA_FROM_ESX / TO_ESX: Bounce BC bytes via $8000..$BFFF DMA buf
; Preserves BC, DE, HL.
;------------------------------------------------------------------------------
NATIVE_COPY_DMA_FROM_ESX:
	PUSH BC
	PUSH DE
	PUSH HL
	LD HL,NEXT_ESX_DMA_BUF
	LD DE,(NATIVE_DMA_ADDR)
	LDIR
	POP HL
	POP DE
	POP BC
	RET

NATIVE_COPY_DMA_TO_ESX:
	PUSH BC
	PUSH DE
	PUSH HL
	LD HL,(NATIVE_DMA_ADDR)
	LD DE,NEXT_ESX_DMA_BUF
	LDIR
	POP HL
	POP DE
	POP BC
	RET

NBDOS_READ_SEQ:
	CALL NATIVE_FIND_HANDLE
	JR C,NRD_ERR
	PUSH DE
	LD IX,NEXT_ESX_DMA_BUF
	LD BC,128
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_READ
	POP DE
	JR C,NRD_ERR
	LD A,B
	OR C
	JR Z,NRD_EOF
	CALL NATIVE_COPY_DMA_FROM_ESX
	CALL NATIVE_PAD_DMA_EOF
	LD HL,32
	ADD HL,DE
	INC (HL)			; Increment CR
	XOR A
	RET

NRD_EOF:
	LD A,1
	RET
NRD_ERR:
	LD A,1
	RET

NBDOS_WRITE_SEQ:
	CALL NATIVE_FIND_HANDLE
	JR C,NWR_ERR
	LD (NEXT_CUR_HANDLE),A
	CALL NATIVE_CALC_WRITE_LEN
	LD A,B
	OR C
	JR Z,NWR_DONE
	CALL NATIVE_COPY_DMA_TO_ESX
	PUSH DE
	LD IX,NEXT_ESX_DMA_BUF
	LD A,(NEXT_CUR_HANDLE)
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_WRITE
	POP DE
	JR C,NWR_ERR
NWR_DONE:
	LD HL,32
	ADD HL,DE
	INC (HL)
	XOR A
	RET
NWR_ERR:
	LD A,1
	RET

;------------------------------------------------------------------------------
; NATIVE_SEEK_RANDOM: Seek handle A to 128-byte record (r0, r1, r2) in FCB DE
; Preserves handle in NEXT_CUR_HANDLE and returns handle in A on success.
;------------------------------------------------------------------------------
NATIVE_SEEK_RANDOM:
	LD (NEXT_CUR_HANDLE),A
	PUSH HL
	LD HL,33
	ADD HL,DE
	LD E,(HL)			; E = r0
	INC HL
	LD D,(HL)			; D = r1
	INC HL
	LD C,(HL)			; C = r2

	; Byte 0: (r0 & 1) << 7
	LD A,E
	RRCA
	AND 080H
	LD (NEXT_SEEK_B0),A

	; Byte 1: (r0 >> 1) | ((r1 & 1) << 7)
	LD A,E
	SRL A
	LD B,A
	LD A,D
	RRCA
	AND 080H
	OR B
	LD (NEXT_SEEK_B1),A

	; Byte 2: (r1 >> 1) | ((r2 & 1) << 7)
	LD A,D
	SRL A
	LD B,A
	LD A,C
	RRCA
	AND 080H
	OR B
	LD (NEXT_SEEK_B2),A

	; Byte 3: r2 >> 1
	LD A,C
	SRL A
	LD (NEXT_SEEK_B3),A

	LD A,(NEXT_SEEK_B0)
	LD E,A
	LD A,(NEXT_SEEK_B1)
	LD D,A
	LD A,(NEXT_SEEK_B2)
	LD C,A
	LD A,(NEXT_SEEK_B3)
	LD B,A				; BCDE = 32-bit byte offset
	POP HL

	LD A,(NEXT_CUR_HANDLE)
	LD L,0				; ESX_SEEK_SET (dot command: L)
	LD IX,0				; ESX_SEEK_SET (PC > 16383: IXL)
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_SEEK
	RET C
	LD A,(NEXT_CUR_HANDLE)
	RET

NBDOS_READ_RAND:
	CALL NATIVE_FIND_HANDLE
	JR C,NRAND_ERR
	PUSH DE
	CALL NATIVE_SEEK_RANDOM
	JR C,NRAND_SEEK_ERR
	LD IX,NEXT_ESX_DMA_BUF
	LD BC,128
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_READ
	POP DE
	JR C,NRAND_ERR
	LD A,B
	OR C
	JR Z,NRAND_ERR
	CALL NATIVE_COPY_DMA_FROM_ESX
	CALL NATIVE_PAD_DMA_EOF
	XOR A
	RET
NRAND_SEEK_ERR:
	POP DE
NRAND_ERR:
	LD A,1
	RET

NBDOS_WRITE_RAND:
	CALL NATIVE_FIND_HANDLE
	JR C,NWRAND_ERR
	PUSH DE
	CALL NATIVE_SEEK_RANDOM
	JR C,NWRAND_SEEK_ERR
	CALL NATIVE_CALC_WRITE_LEN
	LD A,B
	OR C
	JR Z,NWRAND_OK
	CALL NATIVE_COPY_DMA_TO_ESX
	LD IX,NEXT_ESX_DMA_BUF
	LD A,(NEXT_CUR_HANDLE)
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_WRITE
	JR C,NWRAND_SEEK_ERR
NWRAND_OK:
	POP DE
	XOR A
	RET
NWRAND_SEEK_ERR:
	POP DE
NWRAND_ERR:
	LD A,1
	RET

NBDOS_COMPUTE_SIZE:
	LD (NEXT_CS_FCB),DE
	CALL NATIVE_FIND_HANDLE
	JR NC,NCS_OPENED
	LD A,(DE)
	CALL NATIVE_DRIVE_TO_ESX
	LD (NEXT_TMP_ESX_DRV),A
	LD HL,NATIVE_PATH_BUF
	CALL FCB_TO_PATH
	PUSH HL
	POP IX
	LD A,(NEXT_TMP_ESX_DRV)
	LD B,ESX_MODE_READ | ESX_MODE_OPEN_EXIST
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_OPEN
	JP C,NCS_ERR
	LD (NEXT_CUR_HANDLE),A
	LD IX,NEXT_ESX_STAT_BUF
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_FSTAT
	PUSH AF
	LD A,(NEXT_CUR_HANDLE)
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_CLOSE
	POP AF
	JP C,NCS_ERR
	LD DE,(NEXT_ESX_STAT_BUF + 7)
	LD BC,(NEXT_ESX_STAT_BUF + 9)
	LD HL,(NEXT_CS_FCB)
	JR NCS_CALC

NCS_OPENED:
	LD (NEXT_CUR_HANDLE),A
	LD IX,NEXT_ESX_STAT_BUF
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_FSTAT
	JP C,NCS_ERR
	LD DE,(NEXT_ESX_STAT_BUF + 7)
	LD BC,(NEXT_ESX_STAT_BUF + 9)
	LD HL,(NEXT_CS_FCB)

NCS_CALC:
	PUSH HL
	LD HL,127
	ADD HL,DE
	EX DE,HL
	JR NC,NCS_NOC
	INC BC
NCS_NOC:
	LD A,E
	RLCA
	AND 001H
	LD L,A
	LD A,D
	ADD A,A
	OR L
	LD (NEXT_SEEK_B0),A

	LD A,D
	RLCA
	AND 001H
	LD L,A
	LD A,C
	ADD A,A
	OR L
	LD (NEXT_SEEK_B1),A

	LD A,C
	RLCA
	AND 001H
	LD L,A
	LD A,B
	ADD A,A
	OR L
	LD (NEXT_SEEK_B2),A

	POP HL
	PUSH HL
	LD DE,33
	ADD HL,DE
	LD A,(NEXT_SEEK_B0)
	LD (HL),A
	INC HL
	LD A,(NEXT_SEEK_B1)
	LD (HL),A
	INC HL
	LD A,(NEXT_SEEK_B2)
	LD (HL),A
	POP HL
	XOR A
	RET

NCS_ERR:
	LD A,0FFH
	RET

NBDOS_SEARCH_FIRST:
	LD (NEXT_SEARCH_FCB),DE
	LD A,(DE)
	CALL NATIVE_DRIVE_TO_ESX
	LD (NEXT_DIR_ESX_DRV),A
	XOR A
	LD (NEXT_EMIT_DOTDOT),A
	LD A,(NEXT_DIR_HANDLE)
	OR A
	JR Z,NSF_OPEN
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_CLOSE
	XOR A
	LD (NEXT_DIR_HANDLE),A

NSF_OPEN:
	; Query CWD via F_GETCWD ($A8) on target drive and update UI path
	LD A,(NEXT_DIR_ESX_DRV)
	LD IX,NEXT_ESX_PATH_BUF
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_GETCWD
	JR C,NSF_USE_DOT
	LD HL,NEXT_ESX_PATH_BUF
	INC HL
	LD A,(HL)
	DEC HL
	CP ':'
	JR NZ,NSF_SAVE_PATH
	INC HL
	INC HL
NSF_SAVE_PATH:
	CALL NATIVE_STORE_FAT_PATH_HL
	JR NSF_OPEN_DIR
NSF_USE_DOT:
	LD IX,NEXT_DOT_PATH
NSF_OPEN_DIR:
	LD A,(NEXT_DIR_ESX_DRV)
	LD B,0
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_OPENDIR
	JP C,NSF_ERR
	LD (NEXT_DIR_HANDLE),A
	; Emit synthetic "../" entry when not at root ("/")
	LD A,(CURRENT_DIR_FAT_PATH + 1)
	OR A
	JR Z,NBDOS_SEARCH_NEXT
	LD A,1
	LD (NEXT_EMIT_DOTDOT),A

NBDOS_SEARCH_NEXT:
	LD A,(NEXT_EMIT_DOTDOT)
	OR A
	JR Z,NSN_REAL_READ
	XOR A
	LD (NEXT_EMIT_DOTDOT),A
	PUSH HL
	PUSH BC
	LD HL,(NATIVE_DMA_ADDR)
	LD A,(CURRENT_DIR_USER)
	LD (HL),A
	INC HL
	LD (HL),'.'
	INC HL
	LD (HL),'.'
	INC HL
	LD B,9
NSN_DD_SP:
	LD (HL),' '
	INC HL
	DJNZ NSN_DD_SP
	LD (HL),010H			; Byte +12 = directory flag
	INC HL
	LD B,19
NSN_DD_Z:
	LD (HL),0
	INC HL
	DJNZ NSN_DD_Z
	POP BC
	POP HL
	XOR A
	RET

NSN_REAL_READ:
	LD A,(NEXT_DIR_HANDLE)
	OR A
	JP Z,NSF_ERR

NSF_READ_ENTRY:
	LD A,(NEXT_DIR_HANDLE)
	LD IX,NEXT_DIR_ENTRY_BUF
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_READDIR
	JP C,NSF_CLOSE_ERR
	OR A				; A = 0 means end of directory
	JP Z,NSF_CLOSE_ERR

	; Skip volume labels (0x08); keep regular files and directories (0x10)
	LD A,(NEXT_DIR_ENTRY_BUF)
	AND 008H
	JR NZ,NSF_READ_ENTRY

	; Skip "." and ".." (synthesized above when not at root)
	LD A,(NEXT_DIR_ENTRY_BUF+1)
	CP '.'
	JR NZ,NSF_ENTRY_VALID
	LD A,(NEXT_DIR_ENTRY_BUF+2)
	OR A
	JR Z,NSF_READ_ENTRY
	CP '.'
	JR NZ,NSF_ENTRY_VALID
	LD A,(NEXT_DIR_ENTRY_BUF+3)
	OR A
	JR Z,NSF_READ_ENTRY
NSF_ENTRY_VALID:

	PUSH HL
	PUSH DE
	PUSH BC
	LD HL,(NATIVE_DMA_ADDR)
	LD A,(CURRENT_DIR_USER)
	LD (HL),A
	INC HL

	LD B,11
NSF_SP_LOOP:
	LD (HL),' '
	INC HL
	DJNZ NSF_SP_LOOP

	LD HL,(NATIVE_DMA_ADDR)
	INC HL

	; ESXDOS F_READDIR entry layout: +0=attr, +1=null-terminated filename
	LD DE,NEXT_DIR_ENTRY_BUF+1
	LD B,8
NSF_CP_NAME:
	LD A,(DE)
	OR A
	JR Z,NSF_FORMAT_DONE
	CP '.'
	JR Z,NSF_GOTO_EXT
	CP 'a'
	JR C,NSF_NOT_LOWER
	CP 'z'+1
	JR NC,NSF_NOT_LOWER
	SUB 020H
NSF_NOT_LOWER:
	LD (HL),A
	INC HL
	INC DE
	DJNZ NSF_CP_NAME

NSF_SKIP_TO_DOT:
	LD A,(DE)
	OR A
	JR Z,NSF_FORMAT_DONE
	CP '.'
	JR Z,NSF_GOTO_EXT
	INC DE
	JR NSF_SKIP_TO_DOT

NSF_GOTO_EXT:
	INC DE
	LD HL,(NATIVE_DMA_ADDR)
	LD BC,9
	ADD HL,BC
	LD B,3
NSF_CP_EXT:
	LD A,(DE)
	OR A
	JR Z,NSF_FORMAT_DONE
	CP 'a'
	JR C,NSF_EXT_NOT_LOWER
	CP 'z'+1
	JR NC,NSF_EXT_NOT_LOWER
	SUB 020H
NSF_EXT_NOT_LOWER:
	LD (HL),A
	INC HL
	INC DE
	DJNZ NSF_CP_EXT

NSF_FORMAT_DONE:
	LD HL,(NATIVE_DMA_ADDR)
	LD BC,12
	ADD HL,BC
	LD B,20
NSF_CLR_TAIL:
	LD (HL),0
	INC HL
	DJNZ NSF_CLR_TAIL

	; Mark directory entries at DMA+12 = 0x10 and keep visible on filters
	LD A,(NEXT_DIR_ENTRY_BUF)
	AND 010H
	JR Z,NSF_MATCH_FILE
	LD HL,(NATIVE_DMA_ADDR)
	LD BC,12
	ADD HL,BC
	LD (HL),010H
	JR NSF_MATCH_OK

NSF_MATCH_FILE:
	; Match formatted 8.3 entry against wildcard pattern in NEXT_SEARCH_FCB
	LD HL,(NEXT_SEARCH_FCB)
	LD A,H
	OR L
	JR Z,NSF_MATCH_OK
	INC HL				; Pattern bytes +1..+11
	LD DE,(NATIVE_DMA_ADDR)
	INC DE				; Candidate bytes +1..+11
	LD B,11
NSF_MATCH_LOOP:
	LD A,(HL)
	CP '?'
	JR Z,NSF_MATCH_NEXT
	EX DE,HL
	CP (HL)
	EX DE,HL
	JR NZ,NSF_NO_MATCH
NSF_MATCH_NEXT:
	INC HL
	INC DE
	DJNZ NSF_MATCH_LOOP
NSF_MATCH_OK:
	; For regular files (DMA+12 bit 4 == 0), populate CP/M EX(+12) & RC(+15)
	; from esxDOS F_READDIR 32-bit size so FILEMGR.PRL displays real KB.
	LD HL,(NATIVE_DMA_ADDR)
	LD BC,12
	ADD HL,BC
	BIT 4,(HL)
	JR NZ,NSF_RET_OK
	CALL NATIVE_FILL_DIR_SIZE
NSF_RET_OK:
	POP BC
	POP DE
	POP HL
	XOR A
	RET

; Populate CP/M EX (+12, 0..15 keeping bit 4 clear) & RC (+15, 0..128)
; from esxDOS F_READDIR 32-bit size after NUL-terminated name + 4B date/time
NATIVE_FILL_DIR_SIZE:
	LD HL,NEXT_DIR_ENTRY_BUF + 1
NFDS_SCAN_NUL:
	LD A,(HL)
	INC HL
	OR A
	JR NZ,NFDS_SCAN_NUL
	LD DE,4				; Skip 2B DOS time + 2B DOS date
	ADD HL,DE
	LD E,(HL)			; Size byte 0
	INC HL
	LD D,(HL)			; Size byte 1
	INC HL
	LD C,(HL)			; Size byte 2
	INC HL
	LD A,(HL)			; Size byte 3
	OR A
	JR NZ,NFDS_CLAMP
	LD A,C
	CP 4				; >= 256 KB?
	JR NC,NFDS_CLAMP
	OR D
	OR E
	RET Z				; 0-byte file: EX=0, RC=0
	; Add 127 to C:D:E to round up to 128-byte CP/M records
	LD HL,127
	ADD HL,DE
	EX DE,HL
	JR NC,NFDS_NOC
	INC C
NFDS_NOC:
	; Shift C:D:E right by 7 -> B = recs_hi, A = recs_lo
	LD A,E
	RLCA
	AND 01H
	LD B,A
	LD A,D
	ADD A,A
	OR B
	LD E,A				; E = recs_lo
	LD A,D
	RLCA
	AND 01H
	LD B,A
	LD A,C
	ADD A,A
	OR B
	LD D,A				; D = recs_hi
	; EX = (D << 1) | (E >> 7), RC = E & 0x7F
	LD A,E
	AND 07FH
	LD C,A				; C = RC (0..127)
	LD A,E
	RLCA
	AND 01H
	LD B,A
	LD A,D
	ADD A,A
	OR B				; A = EX
	LD B,A
	LD A,C
	OR A
	JR NZ,NFDS_CHK_CLAMP
	LD A,B
	OR A
	JR Z,NFDS_CHK_CLAMP
	DEC B
	LD C,128
NFDS_CHK_CLAMP:
	LD A,B
	CP 16
	JR C,NFDS_WRITE
NFDS_CLAMP:
	LD B,15				; Clamp EX=15 (keeps bit 4 clear!)
	LD C,128
NFDS_WRITE:
	LD HL,(NATIVE_DMA_ADDR)
	LD DE,12
	ADD HL,DE
	LD (HL),B			; DMA+12 = EX
	INC HL
	INC HL
	INC HL
	LD (HL),C			; DMA+15 = RC
	RET

NSF_NO_MATCH:
	POP BC
	POP DE
	POP HL
	JP NSF_READ_ENTRY

NSF_CLOSE_ERR:
	LD A,(NEXT_DIR_HANDLE)
	OR A
	JR Z,NSF_ERR
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_CLOSE
	XOR A
	LD (NEXT_DIR_HANDLE),A
NSF_ERR:
	LD A,0FFH
	RET

;------------------------------------------------------------------------------
; NATIVE_HANDLE_DIR_INPUT: Process directory / pathed inputs in Open & Save UI
;
; Inputs:
;   INPUT_FILENAME_BUF (may include "<drv>:", "/", "..", "DIR/", "C:/DIR/FILE")
;
; Outputs:
;   Carry=0, Z=1: Plain filename (or pathed file after chdir + buffer rewrite)
;   Carry=0, Z=0: Directory changed cleanly -> caller refreshes dir listing
;   Carry=1, A=1: Invalid/unmounted drive -> caller shows Drive Not Available
;   Carry=1, A=0: Invalid directory path -> caller shows File Not Found
;------------------------------------------------------------------------------
NATIVE_HANDLE_DIR_INPUT:
	LD HL,INPUT_FILENAME_BUF
	CALL PARSE_DRIVE_USER_PREFIX
	JR NC,NHDI_USE_CUR_DRV
	LD A,(PREFIX_DRIVE)
	OR A
	JR Z,NHDI_USE_CUR_DRV
	CALL NATIVE_CHECK_DRIVE_EXISTS
	JR NC,NHDI_DRV_OK
	LD A,1				; Invalid drive
	SCF
	RET
NHDI_USE_CUR_DRV:
	LD A,(CURRENT_DIR_DRIVE)
	JR NHDI_DRV_SET
NHDI_DRV_OK:
NHDI_DRV_SET:
	LD (NEXT_DIR_TMP_DRV),A

	; Skip leading spaces at HL (after optional drive prefix)
NHDI_SKIP_SP:
	LD A,(HL)
	CP ' '
	JR NZ,NHDI_COPY_START
	INC HL
	JR NHDI_SKIP_SP

NHDI_COPY_START:
	; Copy path to NEXT_ESX_PATH_BUF, normalizing '\' -> '/', tracking
	; C bit 0 = has_slash, bit 1 = ends_with_slash, bit 2 = dot/dotdot
	LD DE,NEXT_ESX_PATH_BUF
	LD B,0				; Length
	LD C,0				; Flags
	PUSH HL
	LD HL,0
	LD (NEXT_DIR_LAST_SLASH),HL
	POP HL
NHDI_COPY_LP:
	LD A,(HL)
	OR A
	JR Z,NHDI_COPY_DONE
	CP '\\'
	JR NZ,NHDI_CHK_SL
	LD A,'/'
NHDI_CHK_SL:
	CP '/'
	JR NZ,NHDI_STORE_CH
	SET 0,C				; has_slash = 1
	LD (NEXT_DIR_LAST_SLASH),DE
NHDI_STORE_CH:
	LD (DE),A
	INC HL
	INC DE
	INC B
	LD A,B
	CP 63
	JR C,NHDI_COPY_LP
NHDI_COPY_DONE:
	XOR A
	LD (DE),A

	; Trim trailing spaces
NHDI_TRIM:
	LD A,B
	OR A
	JP Z,NHDI_PLAIN_FILE
	DEC DE
	LD A,(DE)
	CP ' '
	JR NZ,NHDI_TRIM_DONE
	XOR A
	LD (DE),A
	DEC B
	JR NHDI_TRIM
NHDI_TRIM_DONE:
	; DE points to last non-space character; check ends_with_slash
	LD A,(DE)
	CP '/'
	JR NZ,NHDI_CHK_DOTS
	SET 1,C				; ends_with_slash = 1

NHDI_CHK_DOTS:
	; Check for "." or ".."
	LD HL,NEXT_ESX_PATH_BUF
	LD A,(HL)
	CP '.'
	JR NZ,NHDI_DECIDE
	LD A,B
	CP 1
	JR Z,NHDI_IS_DOT
	CP 2
	JR NZ,NHDI_DECIDE
	INC HL
	LD A,(HL)
	CP '.'
	JR NZ,NHDI_DECIDE
NHDI_IS_DOT:
	SET 2,C				; dot / dotdot navigation

NHDI_DECIDE:
	LD A,C
	OR A
	JR NZ,NHDI_TRY_CHDIR
	; No slash, not "."/"..": check if name matches a listed subdir
	LD A,(NEXT_DIR_TMP_DRV)
	LD HL,CURRENT_DIR_DRIVE
	CP (HL)
	JP NZ,NHDI_PLAIN_FILE
	CALL NATIVE_IS_LISTED_DIR
	JP NC,NHDI_PLAIN_FILE

NHDI_TRY_CHDIR:
	; Strip trailing '/' if length > 1
	BIT 1,C
	JR Z,NHDI_DO_CHDIR
	LD A,B
	CP 2
	JR C,NHDI_DO_CHDIR
	LD HL,NEXT_ESX_PATH_BUF
	CALL NATIVE_STRIP_TRAIL_SLASH
NHDI_DO_CHDIR:
	PUSH BC
	LD A,(NEXT_DIR_TMP_DRV)
	CALL NATIVE_DRIVE_TO_ESX
	LD IX,NEXT_ESX_PATH_BUF
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_CHDIR
	POP BC
	JR C,NHDI_CHDIR_FAIL

	; CHDIR succeeded! Update active drive and refresh CWD path
	LD A,(NEXT_DIR_TMP_DRV)
	LD (CURRENT_DIR_DRIVE),A
	ADD A,'A'-1
	LD (STR_DIR_DRIVE_CHAR),A
	LD (STR_SAVE_DRIVE_CHAR),A
	LD A,(NEXT_DIR_TMP_DRV)
	CALL NATIVE_SELECT_DRIVE_A
	LD A,1
	OR A				; Carry=0, Z=0 (directory switched)
	RET

NHDI_CHDIR_FAIL:
	; If ends_with_slash, dot-nav, or no slash -> invalid dir error
	LD A,C
	AND 006H			; bits 1 or 2?
	JR NZ,NHDI_DIR_ERR
	BIT 0,C				; has_slash?
	JR Z,NHDI_DIR_ERR

	; Pathed filename (e.g. C:/SE/README.MD or /SAMPLE.TXT or SUB/A.TXT)
	LD HL,(NEXT_DIR_LAST_SLASH)
	PUSH HL
	INC HL
	LD A,(HL)
	OR A
	JR Z,NHDI_POP_ERR
	; Copy basename (after last '/') to LOAD_LINE_TEMP (max 24 chars)
	LD DE,LOAD_LINE_TEMP
	LD B,24
NHDI_CP_BASE:
	LD A,(HL)
	OR A
	JR Z,NHDI_BASE_DONE
	LD (DE),A
	INC HL
	INC DE
	DJNZ NHDI_CP_BASE
NHDI_BASE_DONE:
	XOR A
	LD (DE),A

	; Truncate NEXT_ESX_PATH_BUF to parent directory
	POP HL
	LD DE,NEXT_ESX_PATH_BUF
	LD A,H
	CP D
	JR NZ,NHDI_TRUNC_AT_HL
	LD A,L
	CP E
	JR NZ,NHDI_TRUNC_AT_HL
	INC HL				; Leading "/" only -> keep "/"
NHDI_TRUNC_AT_HL:
	XOR A
	LD (HL),A

	; Chdir into parent directory on target drive
	LD A,(NEXT_DIR_TMP_DRV)
	CALL NATIVE_DRIVE_TO_ESX
	LD IX,NEXT_ESX_PATH_BUF
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_CHDIR
	JR C,NHDI_DIR_ERR

	; Update active drive & CWD, then rewrite INPUT_FILENAME_BUF to X:FILE
	LD A,(NEXT_DIR_TMP_DRV)
	LD (CURRENT_DIR_DRIVE),A
	ADD A,'A'-1
	LD (STR_DIR_DRIVE_CHAR),A
	LD (STR_SAVE_DRIVE_CHAR),A
	LD A,(NEXT_DIR_TMP_DRV)
	CALL NATIVE_SELECT_DRIVE_A

	LD DE,INPUT_FILENAME_BUF
	LD A,(NEXT_DIR_TMP_DRV)
	ADD A,'A'-1
	LD (DE),A
	INC DE
	LD A,':'
	LD (DE),A
	INC DE
	LD C,2
	LD HL,LOAD_LINE_TEMP
NHDI_RW_LP:
	LD A,(HL)
	OR A
	JR Z,NHDI_RW_DONE
	LD (DE),A
	INC HL
	INC DE
	INC C
	LD A,C
	CP 20
	JR C,NHDI_RW_LP
NHDI_RW_DONE:
	XOR A
	LD (DE),A
	LD A,C
	LD (INPUT_BUF_LEN),A

NHDI_PLAIN_FILE:
	XOR A				; Carry=0, Z=1 (proceed to file open)
	RET

NHDI_POP_ERR:
	POP HL
NHDI_DIR_ERR:
	XOR A				; A=0 (not found / bad path)
	SCF
	RET

;------------------------------------------------------------------------------
; NATIVE_IS_LISTED_DIR: Return Carry=1 if NEXT_ESX_PATH_BUF matches a listed
; directory entry (byte +8 == '/') in DIR_NAMES_BUF. Preserves BC.
;------------------------------------------------------------------------------
NATIVE_IS_LISTED_DIR:
	PUSH BC
	PUSH DE
	PUSH HL
	LD A,(DIR_FILE_COUNT)
	OR A
	JR Z,NILD_NO
	LD B,A
	LD HL,DIR_NAMES_BUF
NILD_ENTRY_LP:
	PUSH BC
	PUSH HL
	LD DE,8
	ADD HL,DE
	LD A,(HL)
	CP '/'
	POP HL
	JR NZ,NILD_NEXT
	; Compare up to 8 chars of entry (HL) vs NEXT_ESX_PATH_BUF (DE)
	PUSH HL
	LD DE,NEXT_ESX_PATH_BUF
	LD B,8
NILD_CMP_LP:
	LD A,(HL)
	CP ' '
	JR Z,NILD_ENTRY_END
	LD C,A
	LD A,(DE)
	OR A
	JR Z,NILD_MISMATCH
	CALL TO_UPPER
	CP C
	JR NZ,NILD_MISMATCH
	INC HL
	INC DE
	DJNZ NILD_CMP_LP
NILD_ENTRY_END:
	LD A,(DE)
	OR A
	JR NZ,NILD_MISMATCH
	POP HL
	POP BC
	POP HL
	POP DE
	POP BC
	SCF
	RET
NILD_MISMATCH:
	POP HL
NILD_NEXT:
	LD DE,13
	ADD HL,DE
	POP BC
	DJNZ NILD_ENTRY_LP
NILD_NO:
	POP HL
	POP DE
	POP BC
	OR A
	RET

;------------------------------------------------------------------------------
; NATIVE_INIT_DRIVE: Query initial NextZXOS drive & CWD once at startup
;------------------------------------------------------------------------------
NATIVE_INIT_DRIVE:
	LD A,(NEXT_DRV_INITED)
	OR A
	RET NZ
	INC A
	LD (NEXT_DRV_INITED),A
	XOR A
	LD (NEXT_BOOT_CWD),A
	LD (NEXT_DOC_CWD),A
	LD (NEXT_DOC_DRV),A
	PUSH BC
	PUSH DE
	PUSH HL
	PUSH IX
	LD A,ESX_DRIVE_CURRENT
	LD IX,NEXT_ESX_PATH_BUF
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_GETCWD
	JR C,NID_FALLBACK_C
	LD HL,NEXT_ESX_PATH_BUF
	LD DE,NEXT_BOOT_CWD
	CALL NATIVE_COPY_ZSTR63
	LD HL,NEXT_ESX_PATH_BUF
	INC HL
	LD A,(HL)
	CP ':'
	JR NZ,NID_NO_PREFIX
	DEC HL
	LD A,(HL)
	CALL TO_UPPER
	CP 'A'
	JR C,NID_NO_PREFIX
	CP 'P'+1
	JR NC,NID_NO_PREFIX
	SUB 'A'				; 0..15 (e.g. 2 for 'C')
	LD (CURRENT_DEFAULT_DRIVE),A
	LD A,1
	LD (NEXT_HAS_DRV_PREFIX),A
	INC HL
	INC HL				; Skip "C:"
	CALL NATIVE_STORE_FAT_PATH_HL
	JR NID_DONE
NID_NO_PREFIX:
	LD HL,NEXT_ESX_PATH_BUF
	CALL NATIVE_STORE_FAT_PATH_HL
NID_FALLBACK_C:
	LD A,2				; Default 'C' on legacy esxDOS handler
	LD (CURRENT_DEFAULT_DRIVE),A
	XOR A
	LD (NEXT_HAS_DRV_PREFIX),A
	LD A,(CURRENT_DIR_FAT_PATH)
	OR A
	JR NZ,NID_DONE
	LD HL,NEXT_ROOT_PATH
	CALL NATIVE_STORE_FAT_PATH_HL
NID_DONE:
	POP IX
	POP HL
	POP DE
	POP BC
	RET

; Copy null-terminated string HL -> DE (max 63 chars + NUL). Clobbers A,B,DE,HL.
NATIVE_COPY_ZSTR63:
	LD B,63
NCZ_LOOP:
	LD A,(HL)
	OR A
	JR Z,NCZ_END
	LD (DE),A
	INC HL
	INC DE
	DJNZ NCZ_LOOP
NCZ_END:
	XOR A
	LD (DE),A
	RET

; Store path HL (after optional "X:") into CURRENT_DIR_FAT_PATH (starts w/ '/')
NATIVE_STORE_FAT_PATH_HL:
	PUSH BC
	PUSH DE
	PUSH HL
	LD DE,CURRENT_DIR_FAT_PATH
	LD A,(HL)
	OR A
	JR NZ,NSFP_CHK_SL
	LD A,'/'
	LD (DE),A
	INC DE
	XOR A
	LD (DE),A
	JR NSFP_DONE
NSFP_CHK_SL:
	LD B,63
	CP '/'
	JR Z,NSFP_LOOP
	LD A,'/'
	LD (DE),A
	INC DE
	DEC B
NSFP_LOOP:
	LD A,(HL)
	OR A
	JR Z,NSFP_TERM
	LD (DE),A
	INC HL
	INC DE
	DJNZ NSFP_LOOP
NSFP_TERM:
	XOR A
	LD (DE),A
NSFP_DONE:
	POP HL
	POP DE
	POP BC
	RET

; Refresh CURRENT_DIR_FAT_PATH via F_GETCWD on esxDOS drive A (preserves A)
NATIVE_REFRESH_CWD_ESX:
	PUSH AF
	PUSH BC
	PUSH DE
	PUSH HL
	PUSH IX
	LD IX,NEXT_ESX_PATH_BUF
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_GETCWD
	JR C,NRC_DONE
	LD HL,NEXT_ESX_PATH_BUF
	INC HL
	LD A,(HL)
	DEC HL
	CP ':'
	JR NZ,NRC_STORE
	INC HL
	INC HL
NRC_STORE:
	CALL NATIVE_STORE_FAT_PATH_HL
NRC_DONE:
	POP IX
	POP HL
	POP DE
	POP BC
	POP AF
	RET

; Convert 1-based FCB drive A (0=default, 1..16=A..P) to esxDOS drive byte
NATIVE_DRIVE_TO_ESX:
	PUSH BC
	LD B,A
	LD A,(NEXT_HAS_DRV_PREFIX)
	OR A
	JR NZ,NDTE_REAL_NX
	LD A,ESX_DRIVE_CURRENT
	POP BC
	RET
NDTE_REAL_NX:
	LD A,B
	OR A
	JR NZ,NDTE_EXPLICIT
	LD A,(CURRENT_DEFAULT_DRIVE)
	JR NDTE_ENCODE
NDTE_EXPLICIT:
	DEC A				; 1..16 -> 0..15
NDTE_ENCODE:
	AND 00FH
	RLCA
	RLCA
	RLCA				; bits 7..3 = drive (0..15)
	OR 001H				; non-zero drive specifier
	POP BC
	RET

; Probe whether 1-based drive A (0=current, 1..16=A..P) is mounted on NextZXOS
; Output: Carry=0 if mounted, Carry=1 if unmounted. Preserves A, BC, DE, HL.
NATIVE_CHECK_DRIVE_EXISTS:
	OR A
	RET Z
	CP 17
	CCF
	RET C
	PUSH BC
	PUSH DE
	PUSH HL
	PUSH IX
	PUSH AF
	LD B,A
	LD A,(NEXT_HAS_DRV_PREFIX)
	OR A
	JR NZ,NCDE_PROBE_NX
	LD A,B
	CP 3				; ZEsarUX handler: C: only
	JR Z,NCDE_OK
	JR NCDE_BAD
NCDE_PROBE_NX:
	LD A,B
	CALL NATIVE_DRIVE_TO_ESX
	LD IX,NEXT_ESX_PATH_BUF
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_GETCWD
	JR C,NCDE_BAD
NCDE_OK:
	POP AF
	POP IX
	POP HL
	POP DE
	POP BC
	OR A
	RET
NCDE_BAD:
	POP AF
	POP IX
	POP HL
	POP DE
	POP BC
	SCF
	RET

; Select 1-based drive A (1..16) in NextZXOS & refresh CWD. Preserves A.
NATIVE_SELECT_DRIVE_A:
	PUSH AF
	PUSH DE
	DEC A
	LD E,A
	CALL NBDOS_SELECT_DISK
	POP DE
	POP AF
	RET

; Save active document drive & CWD after successful file load/save
NATIVE_SAVE_DOC_CWD:
	PUSH AF
	PUSH BC
	PUSH DE
	PUSH HL
	LD A,(WORK_FCB)
	OR A
	JR NZ,NSDC_HAVE_DRV
	LD A,(CURRENT_DIR_DRIVE)
NSDC_HAVE_DRV:
	LD (NEXT_DOC_DRV),A
	LD (CURRENT_DIR_DRIVE),A
	ADD A,'A'-1
	LD (STR_DIR_DRIVE_CHAR),A
	LD (STR_SAVE_DRIVE_CHAR),A
	LD A,(NEXT_DOC_DRV)
	CALL NATIVE_DRIVE_TO_ESX
	CALL NATIVE_REFRESH_CWD_ESX
	LD HL,CURRENT_DIR_FAT_PATH
	LD DE,NEXT_DOC_CWD
	CALL NATIVE_COPY_ZSTR63
	POP HL
	POP DE
	POP BC
	POP AF
	RET

; Restore active document drive & CWD on dialog cancel or direct Ctrl+S save
NATIVE_RESTORE_DOC_CWD:
	LD A,(HAS_FILE_ARG)
	OR A
	RET Z
	LD A,(NEXT_DOC_DRV)
	OR A
	RET Z
	LD A,(NEXT_DOC_CWD)
	OR A
	RET Z
	PUSH AF
	PUSH BC
	PUSH DE
	PUSH HL
	PUSH IX
	LD A,(NEXT_DOC_DRV)
	LD (CURRENT_DIR_DRIVE),A
	ADD A,'A'-1
	LD (STR_DIR_DRIVE_CHAR),A
	LD (STR_SAVE_DRIVE_CHAR),A
	LD HL,NEXT_DOC_CWD
	LD DE,NEXT_ESX_PATH_BUF
	CALL NATIVE_COPY_ZSTR63
	LD HL,NEXT_ESX_PATH_BUF
	CALL NATIVE_STRIP_TRAIL_SLASH
	LD A,(NEXT_DOC_DRV)
	CALL NATIVE_DRIVE_TO_ESX
	LD IX,NEXT_ESX_PATH_BUF
	CALL NEXT_ESX_CALL
	DEFB ESX_SYS_F_CHDIR
	LD A,(NEXT_DOC_DRV)
	CALL NATIVE_SELECT_DRIVE_A
	POP IX
	POP HL
	POP DE
	POP BC
	POP AF
	RET

; Strip trailing '/' from null-terminated path at HL if length > 1
NATIVE_STRIP_TRAIL_SLASH:
	PUSH HL
	LD B,0
NSTS_FIND:
	LD A,(HL)
	OR A
	JR Z,NSTS_CHK
	INC HL
	INC B
	JR NSTS_FIND
NSTS_CHK:
	LD A,B
	CP 2
	JR C,NSTS_DONE
	DEC HL
	LD A,(HL)
	CP '/'
	JR NZ,NSTS_DONE
	XOR A
	LD (HL),A
NSTS_DONE:
	POP HL
	RET

; End of HAL_NEXT_STORAGE.ASM
