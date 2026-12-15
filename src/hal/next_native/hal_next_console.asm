;==============================================================================
; HAL_NEXT_CONSOLE.ASM: Hardware Abstraction Layer - Native Next Console Driver
;
; Purpose:
;   Implements a native 80x24 Hardware Tilemap Text Mode console driver for
;   Profile 3 (Native ZX Spectrum Next / NextZXOS). Uses NextReg 0x6B 80x32
;   Text Mode (640x256, 1bpp 8x8 glyphs) stored in physical Bank 5 (8KB page
;   10), accessed via a conflict-free Slot 0 ($0000..$1FFF) aperture under DI.
;
; Part of SE.COM / ZX Spectrum Next Modular Screen Editor Architecture
;==============================================================================

;------------------------------------------------------------------------------
; ZX Spectrum Next Hardware Register Ports & Constants
;------------------------------------------------------------------------------
NEXT_REG_TURBO_MODE	EQU	007H	; NextReg 0x07: CPU Turbo Mode (0..3)
NEXT_TURBO_28MHZ	EQU	003H	; 28 MHz CPU clock frequency setting
NEXT_TILEMAP_PAGE	EQU	00AH	; Physical Bank 5 low 8KB page (10)
NEXT_TILEMAP_COLS	EQU	80	; 80 hardware text columns
NEXT_TILEMAP_ROWS	EQU	24	; 24 active editor rows (of 32)
NEXT_TILE_ATTR_NORM	EQU	000H	; Palette offset 0 (white on black)
NEXT_TILE_ATTR_INV	EQU	002H	; Palette offset 1 (black on white)
NEXT_TILE_ATTR_CUR	EQU	004H	; Palette offset 2 (black on green)

;------------------------------------------------------------------------------
; HAL Console Entry Point Aliases & Vectors
;------------------------------------------------------------------------------
HAL_CONSOLE_POLLKEY	EQU	CHECK_KEY_READY
HAL_CONSOLE_LOCATE	EQU	LOCATE_RC

;------------------------------------------------------------------------------
; NEXT_WRITE_REG: Write value E to NextReg D (preserves BC, DE, HL)
;------------------------------------------------------------------------------
NEXT_WRITE_REG:
	PUSH BC
	LD BC,NEXT_PORT_REG_SELECT
	OUT (C),D
	INC B				; 0x253B NextReg Data
	OUT (C),E
	POP BC
	RET

;------------------------------------------------------------------------------
; NEXT_TILE_MAP_SLOT0: Disable interrupts, save Slot 0, map Bank 5 page 10
;------------------------------------------------------------------------------
NEXT_TILE_MAP_SLOT0:
	DI
	PUSH BC
	LD BC,NEXT_PORT_REG_SELECT
	LD A,050H			; NextReg 0x50 = MMU Slot 0
	OUT (C),A
	INC B
	IN A,(C)
	LD (NEXT_CONS_SAVED_S0),A
	LD A,NEXT_TILEMAP_PAGE
	OUT (C),A
	POP BC
	RET

;------------------------------------------------------------------------------
; NEXT_TILE_RESTORE_SLOT0: Restore Slot 0 page and re-enable interrupts
;------------------------------------------------------------------------------
NEXT_TILE_RESTORE_SLOT0:
	PUSH BC
	LD BC,NEXT_PORT_REG_SELECT
	LD A,050H
	OUT (C),A
	INC B
	LD A,(NEXT_CONS_SAVED_S0)
	OUT (C),A
	POP BC
	EI
	RET

;------------------------------------------------------------------------------
; NEXT_INIT_TILEMAP_HW: One-time hardware setup for 80x24 Tilemap Text Mode
;
; Purpose:
;   Copies the 8x8 ASCII font from Spectrum ROM ($3D00..$3FFF) into Bank 5
;   page 10 offset $1900..$1BFF (patching '^' and '`'), loads the tilemap
;   palette, disables ULA, and enables 80x32 Text Mode (NextReg 0x6B = 0xC9).
;------------------------------------------------------------------------------
NEXT_INIT_TILEMAP_HW:
	DI
	; Save Slot 0 and Slot 1 pages
	LD BC,NEXT_PORT_REG_SELECT
	LD A,050H
	OUT (C),A
	INC B
	IN A,(C)
	LD (NEXT_CONS_SAVED_S0),A
	LD A,NEXT_TILEMAP_PAGE		; Map Bank 5 page 10 to Slot 0
	OUT (C),A

	DEC B
	LD A,051H
	OUT (C),A
	INC B
	IN A,(C)
	LD (NEXT_CONS_SAVED_S1),A
	LD A,0FFH			; Map Spectrum ROM 1 to Slot 1
	OUT (C),A

	; Zero 2KB tile definition area ($1800..$1FFF)
	LD HL,01800H
	LD DE,01801H
	LD BC,2047
	LD (HL),0
	LDIR

	; Copy 96 printable ASCII glyphs (0x20..0x7F) from ROM $3D00
	LD HL,03D00H
	LD DE,01900H			; $1800 + 32 * 8
	LD BC,768
	LDIR

	; Patch '^' (0x5E), '`' (0x60), and '~' (0x7E) glyphs
	LD HL,NEXT_GLYPH_CARET
	LD DE,01AF0H
	LD BC,8
	LDIR
	LD HL,NEXT_GLYPH_BACKTICK
	LD DE,01B00H
	LD BC,8
	LDIR
	LD HL,NEXT_GLYPH_TILDE
	LD DE,01BF0H
	LD BC,8
	LDIR

	; Restore Slot 1 and Slot 0 pages
	LD BC,NEXT_PORT_REG_SELECT
	LD A,051H
	OUT (C),A
	INC B
	LD A,(NEXT_CONS_SAVED_S1)
	OUT (C),A

	DEC B
	LD A,050H
	OUT (C),A
	INC B
	LD A,(NEXT_CONS_SAVED_S0)
	OUT (C),A
	EI

	; Black border
	XOR A
	OUT (0FEH),A

	; Disable ULA display so Bank 5 ULA does not bleed over tilemap
	LD DE,06880H			; NextReg 0x68 = 0x80 (ULA disable)
	CALL NEXT_WRITE_REG

	; Default layer priority, sprites off
	LD DE,01500H
	CALL NEXT_WRITE_REG

	; Tilemap Clip Window: full 640x256 (0, 159, 0, 255)
	LD DE,01C08H			; Reset tilemap clip index
	CALL NEXT_WRITE_REG
	LD DE,01B00H			; X1 = 0
	CALL NEXT_WRITE_REG
	LD DE,01B9FH			; X2 = 159 (320px / 640px)
	CALL NEXT_WRITE_REG
	LD DE,01B00H			; Y1 = 0
	CALL NEXT_WRITE_REG
	LD DE,01BFFH			; Y2 = 255
	CALL NEXT_WRITE_REG

	; Zero X scroll; Y scroll = 224 (-32 px) centers 24 rows in 32 rows
	LD DE,02F00H
	CALL NEXT_WRITE_REG
	LD DE,03000H
	CALL NEXT_WRITE_REG
	LD DE,031E0H
	CALL NEXT_WRITE_REG

	; Fallback color = black, Tilemap transparency index = 15 (unused)
	LD DE,04A00H
	CALL NEXT_WRITE_REG
	LD DE,04C0FH
	CALL NEXT_WRITE_REG

	; Load Tilemap First Palette (8 entries: Norm, Inv, Cursor, InvCur)
	LD DE,04330H			; Select Tilemap Palette 0, auto-inc
	CALL NEXT_WRITE_REG
	LD DE,04000H			; Start at palette index 0
	CALL NEXT_WRITE_REG
	LD HL,NEXT_TILE_PALETTE
	LD B,8
NITH_PAL_LOOP:
	LD D,041H
	LD E,(HL)
	CALL NEXT_WRITE_REG
	INC HL
	DJNZ NITH_PAL_LOOP

	; Tilemap Base = $0000 in Bank 5, Tile Defs Base = $1800 in Bank 5
	LD DE,06E00H
	CALL NEXT_WRITE_REG
	LD DE,06F18H
	CALL NEXT_WRITE_REG
	LD DE,06C00H			; Default tile attribute = 0
	CALL NEXT_WRITE_REG

	; Enable 80x32 Text Mode Tilemap over ULA: 1100 1001 = 0xC9
	LD DE,06BC9H
	CALL NEXT_WRITE_REG

	LD A,1
	LD (NEXT_TILEMAP_READY),A
	RET

NEXT_GLYPH_CARET:
	DB	010H, 028H, 044H, 000H, 000H, 000H, 000H, 000H
NEXT_GLYPH_BACKTICK:
	DB	020H, 010H, 008H, 000H, 000H, 000H, 000H, 000H
NEXT_GLYPH_TILDE:
	DB	000H, 000H, 076H, 0DCH, 000H, 000H, 000H, 000H
NEXT_TILE_PALETTE:
	DB	000H, 0FFH		; Offset 0: Normal (White on Black)
	DB	0FFH, 000H		; Offset 1: Inverse (Black on White)
	DB	01CH, 000H		; Offset 2: Cursor (Black on Green)
	DB	01CH, 000H		; Offset 3: Inv+Cur (Black on Green)

;------------------------------------------------------------------------------
; HAL_CONSOLE_INIT / TERM_INIT: Initialize Next hardware console and screen
;------------------------------------------------------------------------------
HAL_CONSOLE_INIT:
TERM_INIT:
	; Set CPU speed to 28 MHz for instantaneous redraws
	LD DE,00703H			; NextReg 0x07 = 3 (28 MHz)
	CALL NEXT_WRITE_REG

	; Initialize console vectors
	CALL INIT_BIOS_JUMPS

	; Perform one-time 80x24 hardware tilemap & font setup
	LD A,(NEXT_TILEMAP_READY)
	OR A
	CALL Z,NEXT_INIT_TILEMAP_HW

	; Reset ANSI decoder and cursor state
	XOR A
	LD (ANSI_STATE),A
	LD (ANSI_PARAM1),A
	LD (ANSI_PARAM2),A
	LD (ANSI_PARAM_IDX),A
	LD (ANSI_IS_PRIV),A
	LD (CONS_ROW),A
	LD (CONS_COL),A
	LD (CONS_ATTR),A
	LD (CONS_CUR_DRAWN),A
	LD A,1
	LD (CONS_CUR_VIS),A

	; Clear display and home cursor
	JP TERM_CLEAR_SCREEN

;------------------------------------------------------------------------------
; Centralized ANSI Terminal Escape Sequences for Native ZX Spectrum Next
;------------------------------------------------------------------------------
HAL_CONSOLE_INVERSE_ON:
TERM_INVERSE_ON:
	LD DE,STR_INVERSE_ON
	JP PRINT_STR

HAL_CONSOLE_INVERSE_OFF:
TERM_INVERSE_OFF:
	LD DE,STR_INVERSE_OFF
	JP PRINT_STR

HAL_CONSOLE_HIDE_CURSOR:
TERM_HIDE_CURSOR:
	LD DE,STR_HIDE_CURSOR
	JP PRINT_STR

HAL_CONSOLE_SHOW_CURSOR:
TERM_SHOW_CURSOR:
	LD DE,STR_SHOW_CURSOR
	JP PRINT_STR

HAL_CONSOLE_CLEAR:
TERM_CLEAR_SCREEN:
	LD DE,STR_CLEAR_SCREEN
	JP PRINT_STR

HAL_CONSOLE_CLEAR_EOL:
TERM_CLEAR_EOL:
	LD DE,STR_CLEAR_EOL
	JP PRINT_STR

TERM_HOME:
	LD DE,STR_HOME
	JP PRINT_STR

;------------------------------------------------------------------------------
; INIT_BIOS_JUMPS: Initialize native console jump table vectors
;------------------------------------------------------------------------------
INIT_BIOS_JUMPS:
	LD HL,NATIVE_CONST
	LD (BIOS_CONST_VEC),HL
	LD HL,NATIVE_CONIN
	LD (BIOS_CONIN_VEC),HL
	LD HL,NATIVE_CONOUT
	LD (BIOS_CONOUT_VEC),HL
	RET

;------------------------------------------------------------------------------
; TILE_CALC_ADDR: Compute Slot 0 byte offset for (D=row, E=col)
; Output: HL = D * 160 + E * 2
; Preserves: BC, DE
;------------------------------------------------------------------------------
TILE_CALC_ADDR:
	LD A,D
	ADD A,A				; * 2
	ADD A,A				; * 4
	ADD A,D				; * 5 (max 23*5 = 115)
	LD L,A
	LD H,0
	ADD HL,HL			; * 10
	ADD HL,HL			; * 20
	ADD HL,HL			; * 40
	ADD HL,HL			; * 80
	ADD HL,HL			; * 160
	LD A,E
	ADD A,A				; E * 2
	ADD A,L
	LD L,A
	RET NC
	INC H
	RET

;------------------------------------------------------------------------------
; TILE_ERASE_CURSOR: Restore attribute under software block cursor if drawn
;------------------------------------------------------------------------------
TILE_ERASE_CURSOR:
	LD A,(CONS_CUR_DRAWN)
	OR A
	RET Z
	PUSH DE
	PUSH HL
	LD A,(CONS_CUR_ROW)
	LD D,A
	LD A,(CONS_CUR_COL)
	LD E,A
	CALL TILE_CALC_ADDR
	INC HL				; Attribute byte
	CALL NEXT_TILE_MAP_SLOT0
	LD A,(CONS_CUR_SAVED_ATTR)
	LD (HL),A
	CALL NEXT_TILE_RESTORE_SLOT0
	XOR A
	LD (CONS_CUR_DRAWN),A
	POP HL
	POP DE
	RET

;------------------------------------------------------------------------------
; TILE_DRAW_CURSOR: Paint software block cursor at (CONS_ROW, CONS_COL)
;------------------------------------------------------------------------------
TILE_DRAW_CURSOR:
	LD A,(CONS_CUR_VIS)
	OR A
	RET Z
	LD A,(CONS_CUR_DRAWN)
	OR A
	RET NZ
	PUSH DE
	PUSH HL
	LD A,(CONS_ROW)
	LD (CONS_CUR_ROW),A
	LD D,A
	LD A,(CONS_COL)
	LD (CONS_CUR_COL),A
	LD E,A
	CALL TILE_CALC_ADDR
	INC HL				; Attribute byte
	CALL NEXT_TILE_MAP_SLOT0
	LD A,(HL)
	LD (CONS_CUR_SAVED_ATTR),A
	LD (HL),NEXT_TILE_ATTR_CUR
	CALL NEXT_TILE_RESTORE_SLOT0
	LD A,1
	LD (CONS_CUR_DRAWN),A
	POP HL
	POP DE
	RET

;------------------------------------------------------------------------------
; TILE_SCROLL_UP: Scroll rows 0..23 up by one line and clear row 23
;------------------------------------------------------------------------------
TILE_SCROLL_UP:
	CALL NEXT_TILE_MAP_SLOT0
	LD HL,160			; Row 1
	LD DE,0				; Row 0
	LD BC,23 * 160			; 23 rows * 160 bytes = 3,680 bytes
	LDIR
	; Clear row 23 (offset 23 * 160 = 3680 = 0x0E60)
	LD HL,23 * 160
	LD B,80
TSU_CLR:
	LD (HL),' '
	INC HL
	LD (HL),NEXT_TILE_ATTR_NORM
	INC HL
	DJNZ TSU_CLR
	JP NEXT_TILE_RESTORE_SLOT0

;------------------------------------------------------------------------------
; ANSI Terminal Sequence Parser State Definitions
;------------------------------------------------------------------------------
ANSI_STATE_NORMAL	EQU	0
ANSI_STATE_ESC		EQU	1
ANSI_STATE_CSI		EQU	2

;------------------------------------------------------------------------------
; NATIVE_CONOUT: Emit character in C to 80x24 Hardware Tilemap with ANSI decode
;------------------------------------------------------------------------------
NATIVE_CONOUT:
	PUSH BC
	PUSH DE
	PUSH HL

	IFDEF TEST_UART_BRIDGE
	CALL HAL_NEXT_UART_TX
	POP HL
	POP DE
	POP BC
	RET
	ENDIF

	LD A,(ANSI_STATE)
	CP ANSI_STATE_ESC
	JP Z,ACO_STATE_ESC
	CP ANSI_STATE_CSI
	JP Z,ACO_STATE_CSI

	;----------------------------------------------------------------------
	; ANSI_STATE_NORMAL
	;----------------------------------------------------------------------
	LD A,C
	CP 27				; ESC byte?
	JR NZ,ACO_NORMAL_CHAR

	LD A,ANSI_STATE_ESC
	LD (ANSI_STATE),A
	JP ACO_DONE_NO_CUR

ACO_NORMAL_CHAR:
	CALL TILE_ERASE_CURSOR
	LD A,C
	CP 13				; Carriage Return
	JR Z,ACO_DO_CR
	CP 10				; Line Feed
	JR Z,ACO_DO_LF
	CP 8				; Backspace
	JR Z,ACO_DO_BS
	CP 32				; Ignore other control codes
	JP C,ACO_DONE
	CP 127
	JP NC,ACO_DONE

	; Printable ASCII (0x20..0x7E): write (char, attr) to Bank 5 tilemap
	LD A,(CONS_ROW)
	LD D,A
	LD A,(CONS_COL)
	LD E,A
	CALL TILE_CALC_ADDR
	CALL NEXT_TILE_MAP_SLOT0
	LD (HL),C
	INC HL
	LD A,(CONS_ATTR)
	LD (HL),A
	CALL NEXT_TILE_RESTORE_SLOT0

	; Advance column; clamp at col 79 (VT100 deferred wrap prevents double
	; newline when 80-char rules are followed by CR/LF)
	LD A,(CONS_COL)
	INC A
	CP NEXT_TILEMAP_COLS
	JR C,ACO_STORE_COL
	LD A,NEXT_TILEMAP_COLS - 1
ACO_STORE_COL:
	LD (CONS_COL),A
	JP ACO_DONE

ACO_DO_CR:
	XOR A
	LD (CONS_COL),A
	JP ACO_DONE

ACO_DO_LF:
	LD A,(CONS_ROW)
	CP NEXT_TILEMAP_ROWS - 1
	JR C,ACO_LF_INC
	CALL TILE_SCROLL_UP
	JP ACO_DONE
ACO_LF_INC:
	INC A
	LD (CONS_ROW),A
	JP ACO_DONE

ACO_DO_BS:
	LD A,(CONS_COL)
	OR A
	JP Z,ACO_DONE
	DEC A
	LD (CONS_COL),A
	JP ACO_DONE

	;----------------------------------------------------------------------
	; ANSI_STATE_ESC: Expecting '['
	;----------------------------------------------------------------------
ACO_STATE_ESC:
	LD A,C
	CP '['
	JP NZ,ACO_RESET_STATE

	LD A,ANSI_STATE_CSI
	LD (ANSI_STATE),A
	XOR A
	LD (ANSI_PARAM1),A
	LD (ANSI_PARAM2),A
	LD (ANSI_PARAM_IDX),A
	LD (ANSI_IS_PRIV),A
	JP ACO_DONE_NO_CUR

	;----------------------------------------------------------------------
	; ANSI_STATE_CSI: Parameter parsing & command dispatch
	;----------------------------------------------------------------------
ACO_STATE_CSI:
	LD A,C
	CP '?'
	JR NZ,ACO_CSI_NOT_PRIV
	LD A,1
	LD (ANSI_IS_PRIV),A
	JP ACO_DONE_NO_CUR

ACO_CSI_NOT_PRIV:
	CP ';'
	JR NZ,ACO_CSI_NOT_SEMI
	LD A,1
	LD (ANSI_PARAM_IDX),A
	JP ACO_DONE_NO_CUR

ACO_CSI_NOT_SEMI:
	CP '0'
	JR C,ACO_CSI_CMD
	CP '9'+1
	JR NC,ACO_CSI_CMD

	SUB '0'
	LD D,A
	LD A,(ANSI_PARAM_IDX)
	OR A
	JR NZ,ACO_ACCUM_P2

	LD A,(ANSI_PARAM1)
	LD E,A
	ADD A,A
	ADD A,A
	ADD A,E
	ADD A,A
	ADD A,D
	LD (ANSI_PARAM1),A
	JP ACO_DONE_NO_CUR

ACO_ACCUM_P2:
	LD A,(ANSI_PARAM2)
	LD E,A
	ADD A,A
	ADD A,A
	ADD A,E
	ADD A,A
	ADD A,D
	LD (ANSI_PARAM2),A
	JP ACO_DONE_NO_CUR

ACO_CSI_CMD:
	CP 'H'
	JP Z,ACO_CMD_LOCATE
	CP 'f'
	JP Z,ACO_CMD_LOCATE
	CP 'J'
	JP Z,ACO_CMD_CLEAR
	CP 'K'
	JP Z,ACO_CMD_CLEAR_EOL
	CP 'm'
	JP Z,ACO_CMD_SGR
	CP 'l'
	JP Z,ACO_CMD_RESET_MODE
	CP 'h'
	JP Z,ACO_CMD_SET_MODE

ACO_RESET_STATE:
	XOR A
	LD (ANSI_STATE),A
	JP ACO_DONE

;------------------------------------------------------------------------------
; ACO_CMD_LOCATE: Position cursor (1-based row/col -> 0..23, 0..79)
;------------------------------------------------------------------------------
ACO_CMD_LOCATE:
	XOR A
	LD (ANSI_STATE),A
	CALL TILE_ERASE_CURSOR

	LD A,(ANSI_PARAM1)
	OR A
	JR NZ,ACL_R_NZ
	INC A
ACL_R_NZ:
	DEC A
	CP NEXT_TILEMAP_ROWS
	JR C,ACL_R_OK
	LD A,NEXT_TILEMAP_ROWS - 1
ACL_R_OK:
	LD (CONS_ROW),A

	LD A,(ANSI_PARAM2)
	OR A
	JR NZ,ACL_C_NZ
	INC A
ACL_C_NZ:
	DEC A
	CP NEXT_TILEMAP_COLS
	JR C,ACL_C_OK
	LD A,NEXT_TILEMAP_COLS - 1
ACL_C_OK:
	LD (CONS_COL),A
	JP ACO_DONE

;------------------------------------------------------------------------------
; ACO_CMD_CLEAR: Clear entire 80x32 tilemap and home cursor
;------------------------------------------------------------------------------
ACO_CMD_CLEAR:
	XOR A
	LD (ANSI_STATE),A
	LD (CONS_ROW),A
	LD (CONS_COL),A
	LD (CONS_CUR_DRAWN),A

	CALL NEXT_TILE_MAP_SLOT0
	LD HL,0
	LD BC,80 * 32			; 2,560 cells
ACC_LOOP:
	LD (HL),' '
	INC HL
	LD (HL),NEXT_TILE_ATTR_NORM
	INC HL
	DEC BC
	LD A,B
	OR C
	JR NZ,ACC_LOOP
	CALL NEXT_TILE_RESTORE_SLOT0
	JP ACO_DONE

;------------------------------------------------------------------------------
; ACO_CMD_CLEAR_EOL: Clear from CONS_COL to col 79 on CONS_ROW
;------------------------------------------------------------------------------
ACO_CMD_CLEAR_EOL:
	XOR A
	LD (ANSI_STATE),A
	CALL TILE_ERASE_CURSOR

	LD A,(CONS_COL)
	CP NEXT_TILEMAP_COLS
	JP NC,ACO_DONE
	LD B,A
	LD A,NEXT_TILEMAP_COLS
	SUB B
	LD B,A				; B = columns remaining (1..80)

	LD A,(CONS_ROW)
	LD D,A
	LD A,(CONS_COL)
	LD E,A
	CALL TILE_CALC_ADDR
	CALL NEXT_TILE_MAP_SLOT0
	LD A,(CONS_ATTR)
	LD E,A
ACE_LOOP:
	LD (HL),' '
	INC HL
	LD (HL),E
	INC HL
	DJNZ ACE_LOOP
	CALL NEXT_TILE_RESTORE_SLOT0
	JP ACO_DONE

;------------------------------------------------------------------------------
; ACO_CMD_SGR: Select Graphic Rendition (Inverse / Normal)
;------------------------------------------------------------------------------
ACO_CMD_SGR:
	XOR A
	LD (ANSI_STATE),A
	LD A,(ANSI_PARAM1)
	CP 7
	JR Z,ACS_INV_ON
	XOR A				; Normal video (0x00)
	LD (CONS_ATTR),A
	JP ACO_DONE
ACS_INV_ON:
	LD A,NEXT_TILE_ATTR_INV
	LD (CONS_ATTR),A
	JP ACO_DONE

;------------------------------------------------------------------------------
; ACO_CMD_RESET_MODE / ACO_CMD_SET_MODE: Handle ESC [ ? 25 l / h
;------------------------------------------------------------------------------
ACO_CMD_RESET_MODE:
	XOR A
	LD (ANSI_STATE),A
	LD A,(ANSI_IS_PRIV)
	OR A
	JR Z,ACO_DONE
	LD A,(ANSI_PARAM1)
	CP 25
	JR NZ,ACO_DONE
	XOR A
	LD (CONS_CUR_VIS),A
	CALL TILE_ERASE_CURSOR
	JR ACO_DONE_NO_CUR

ACO_CMD_SET_MODE:
	XOR A
	LD (ANSI_STATE),A
	LD A,(ANSI_IS_PRIV)
	OR A
	JR Z,ACO_DONE
	LD A,(ANSI_PARAM1)
	CP 25
	JR NZ,ACO_DONE
	LD A,1
	LD (CONS_CUR_VIS),A
	; Fall through to ACO_DONE to paint cursor

ACO_DONE:
	CALL TILE_DRAW_CURSOR
ACO_DONE_NO_CUR:
	POP HL
	POP DE
	POP BC
	RET

	IFDEF TEST_UART_BRIDGE
HAL_NEXT_UART_TX:
	PUSH AF
	PUSH BC
	PUSH DE
	LD E,C
	LD BC,0CF3BH
	LD A,6
	OUT (C),A
	LD BC,0DF3BH
	OUT (C),E
	POP DE
	POP BC
	POP AF
	RET
	ENDIF

; Console & ANSI parser state variables
NEXT_TILEMAP_READY:	DB	0
NEXT_CONS_SAVED_S0:	DB	0FFH
NEXT_CONS_SAVED_S1:	DB	010H
CONS_ROW:		DB	0
CONS_COL:		DB	0
CONS_ATTR:		DB	0
CONS_CUR_VIS:		DB	1
CONS_CUR_DRAWN:		DB	0
CONS_CUR_ROW:		DB	0
CONS_CUR_COL:		DB	0
CONS_CUR_SAVED_ATTR:	DB	0
ANSI_STATE:		DB	0
ANSI_PARAM1:		DB	0
ANSI_PARAM2:		DB	0
ANSI_PARAM_IDX:		DB	0
ANSI_IS_PRIV:		DB	0

;------------------------------------------------------------------------------
; NATIVE_CONST / NATIVE_CONIN: Keyboard bridge vectors
;------------------------------------------------------------------------------
NATIVE_CONST:
	JP HAL_KEYBOARD_POLL

NATIVE_CONIN:
	JP HAL_KEYBOARD_GETKEY

;------------------------------------------------------------------------------
; HAL_CONSOLE_PUTS / PRINT_STR: Print string to native Next console
;------------------------------------------------------------------------------
HAL_CONSOLE_PUTS:
PRINT_STR:
	PUSH BC
	PUSH DE
	PUSH HL
	EX DE,HL
PRINT_STR_LOOP:
	LD A,(HL)
	OR A
	JR Z,PRINT_STR_DONE
	CP '$'
	JR Z,PRINT_STR_DONE
	CALL PUTC_RLE
	INC HL
	JR PRINT_STR_LOOP
PRINT_STR_DONE:
	POP HL
	POP DE
	POP BC
	RET

; Emit char A; 0x81..0xBF = (A & 3FH) spaces; 0xC0..0xFF = dict token.
PUTC_RLE:
	BIT 7,A
	JP Z,PUTC
	PUSH AF
	PUSH BC
	CP 0C0H
	JR NC,PUTC_RLE_TOK
	AND 3FH
	LD B,A
	LD A,' '
PUTC_RLE_SP:
	CALL PUTC
	DJNZ PUTC_RLE_SP
PUTC_RLE_DONE:
	POP BC
	POP AF
	RET
PUTC_RLE_TOK:
	PUSH HL
	SUB 0C0H
	LD B,A
	LD HL,STR_RLE_DICT
	OR A
	JR Z,PUTC_RLE_EMIT
PUTC_RLE_SKIP:
	LD A,(HL)
	INC HL
	OR A
	JR NZ,PUTC_RLE_SKIP
	DJNZ PUTC_RLE_SKIP
PUTC_RLE_EMIT:
	LD A,(HL)
	OR A
	JR Z,PUTC_RLE_TOK_END
	CALL PUTC
	INC HL
	JR PUTC_RLE_EMIT
PUTC_RLE_TOK_END:
	POP HL
	JR PUTC_RLE_DONE

;------------------------------------------------------------------------------
; HAL_CONSOLE_PUTC / PUTC: Emit single character to native Next console
;------------------------------------------------------------------------------
HAL_CONSOLE_PUTC:
PUTC:
	PUSH AF
	PUSH BC
	PUSH DE
	PUSH HL
	LD C,A
	LD HL,(BIOS_CONOUT_VEC)
	CALL CALL_HL
	POP HL
	POP DE
	POP BC
	POP AF
	RET

;------------------------------------------------------------------------------
; HAL_CONSOLE_GETKEY / GET_KEY: Read single keystroke from native keyboard
;------------------------------------------------------------------------------
HAL_CONSOLE_GETKEY:
GET_KEY:
	PUSH BC
	PUSH DE
	PUSH HL
	LD HL,(BIOS_CONIN_VEC)
	CALL CALL_HL
	POP HL
	POP DE
	POP BC
	RET

;------------------------------------------------------------------------------
; CALL_HL: Indirect subroutine call to address in HL
;------------------------------------------------------------------------------
CALL_HL:
	JP (HL)

; End of HAL_NEXT_CONSOLE.ASM
