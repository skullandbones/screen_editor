;==============================================================================
; HELLO.ASM: Minimal Real-Hardware Diagnostic .NEX for ZX Spectrum Next
;
; Runs cleanly from default Bank 2 ($8000..$BFFF) with DI, zero MMU slot
; remapping, zero ROM font dependence, and zero overwrites of Bank 5 system
; variables ($5B00..$5FFF). Exercises 80x32 Hardware Tilemap Text Mode
; (NextReg 0x6B = 0xC9) using Bank 5 upper half ($6000..$7FFF) plus direct
; Sinclair keyboard matrix polling.
;==============================================================================

	ORG	08000H

NEXT_REG_SEL	EQU	0243BH
NEXT_REG_DAT	EQU	0253BH
TILEMAP_BASE	EQU	06000H		; Bank 5 offset $2000 (NextReg 0x6E=20h)
TILEDEF_BASE	EQU	07800H		; Bank 5 offset $3800 (NextReg 0x6F=38h)
TILEMAP_BYTES	EQU	5120		; 80 cols x 32 rows x 2 bytes/tile

ATTR_NORM	EQU	000H		; Pair 0: White on Blue
ATTR_INV	EQU	002H		; Pair 1: Black on White
ATTR_YEL	EQU	004H		; Pair 2: Yellow on Blue
ATTR_GRN	EQU	006H		; Pair 3: Green on Blue

START:
	DI
	LD	SP,0BFFEH

	; Immediate visible proof-of-life: Blue border
	LD	A,1
	OUT	(0FEH),A

	; Zero 2KB tile definition area ($7800..$7FFF) in Bank 5 Page 11
	LD	HL,TILEDEF_BASE
	LD	DE,TILEDEF_BASE + 1
	LD	BC,2047
	LD	(HL),0
	LDIR

	; Copy embedded 96 printable ASCII 8x8 glyphs (0x20..0x7F) to $7900
	LD	HL,FONT_8X8_DATA
	LD	DE,TILEDEF_BASE + (32 * 8)
	LD	BC,96 * 8
	LDIR

	; Clear 80x32 tilemap ($6000..$73FF) to spaces with ATTR_NORM
	LD	HL,TILEMAP_BASE
	LD	BC,80 * 32
CLR_LOOP:
	LD	(HL),' '
	INC	HL
	LD	(HL),ATTR_NORM
	INC	HL
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,CLR_LOOP

	; Configure Next hardware registers for 80x32 Tilemap Text Mode
	LD	DE,06900H		; 0x69: Layer 2 off, Bank 5 active
	CALL	WRITE_NREG
	LD	DE,06880H		; 0x68: Disable ULA layer
	CALL	WRITE_NREG
	LD	DE,01500H		; 0x15: Default layer order, sprites off
	CALL	WRITE_NREG
	LD	DE,014E3H		; 0x14: Global transparency = magenta
	CALL	WRITE_NREG
	LD	DE,04A02H		; 0x4A: Fallback color = deep blue
	CALL	WRITE_NREG
	LD	DE,04C0FH		; 0x4C: Tilemap transparency index = 15
	CALL	WRITE_NREG

	; Tilemap Clip Window: full 640x256 (X1=0, X2=159, Y1=0, Y2=255)
	LD	DE,01C08H
	CALL	WRITE_NREG
	LD	DE,01B00H
	CALL	WRITE_NREG
	LD	DE,01B9FH
	CALL	WRITE_NREG
	LD	DE,01B00H
	CALL	WRITE_NREG
	LD	DE,01BFFH
	CALL	WRITE_NREG

	; Zero tilemap X/Y scroll registers
	LD	DE,02F00H
	CALL	WRITE_NREG
	LD	DE,03000H
	CALL	WRITE_NREG
	LD	DE,03100H
	CALL	WRITE_NREG

	; Load Tilemap First Palette (4 paper/ink pairs = 8 bytes)
	LD	DE,04330H		; Tilemap palette 0, auto-increment
	CALL	WRITE_NREG
	LD	DE,04000H		; Start at palette index 0
	CALL	WRITE_NREG
	LD	HL,PAL_DATA
	LD	B,8
PAL_LOOP:
	LD	D,041H
	LD	E,(HL)
	CALL	WRITE_NREG
	INC	HL
	DJNZ	PAL_LOOP

	; Tilemap at Bank 5 + $2000 ($6000), Tile defs at Bank 5 + $3800 ($7800)
	LD	DE,06E20H
	CALL	WRITE_NREG
	LD	DE,06F38H
	CALL	WRITE_NREG
	LD	DE,06C00H		; Default tile attribute = 0
	CALL	WRITE_NREG
	LD	DE,06BC9H		; Enable 80x32 Text Mode Tilemap
	CALL	WRITE_NREG

	; Draw inverse title bar on row 0
	LD	HL,TILEMAP_BASE
	LD	B,80
BAR_LOOP:
	LD	(HL),' '
	INC	HL
	LD	(HL),ATTR_INV
	INC	HL
	DJNZ	BAR_LOOP

	LD	B,0
	LD	C,2
	LD	A,ATTR_INV
	LD	HL,STR_TITLE
	CALL	PRINT_AT

	; Draw Hello World greeting & hardware register diagnostics
	LD	B,2
	LD	C,2
	LD	A,ATTR_YEL
	LD	HL,STR_HELLO
	CALL	PRINT_AT

	LD	B,4
	LD	C,2
	LD	A,ATTR_GRN
	LD	HL,STR_OK
	CALL	PRINT_AT

	; Machine ID (NextReg 0x00) & Core Version (NextReg 0x01 / 0x0E)
	LD	B,6
	LD	C,2
	LD	A,ATTR_NORM
	LD	HL,STR_REG00
	CALL	PRINT_AT
	LD	A,000H
	CALL	READ_NREG
	LD	C,ATTR_YEL
	CALL	PRINT_HEX_CUR

	LD	B,7
	LD	C,2
	LD	A,ATTR_NORM
	LD	HL,STR_REG01
	CALL	PRINT_AT
	LD	A,001H
	CALL	READ_NREG
	LD	C,ATTR_YEL
	CALL	PRINT_HEX_CUR

	LD	B,8
	LD	C,2
	LD	A,ATTR_NORM
	LD	HL,STR_REG0E
	CALL	PRINT_AT
	LD	A,00EH
	CALL	READ_NREG
	LD	C,ATTR_YEL
	CALL	PRINT_HEX_CUR

	LD	B,9
	LD	C,2
	LD	A,ATTR_NORM
	LD	HL,STR_REG07
	CALL	PRINT_AT
	LD	A,007H
	CALL	READ_NREG
	LD	C,ATTR_YEL
	CALL	PRINT_HEX_CUR

	; ASCII font sanity strip
	LD	B,11
	LD	C,2
	LD	A,ATTR_NORM
	LD	HL,STR_ASCII1
	CALL	PRINT_AT

	LD	B,12
	LD	C,2
	LD	A,ATTR_NORM
	LD	HL,STR_ASCII2
	CALL	PRINT_AT

	; Interactive controls help
	LD	B,15
	LD	C,2
	LD	A,ATTR_YEL
	LD	HL,STR_KEYS1
	CALL	PRINT_AT

	LD	B,16
	LD	C,2
	LD	A,ATTR_NORM
	LD	HL,STR_KEYS2
	CALL	PRINT_AT

	LD	B,18
	LD	C,2
	LD	A,ATTR_GRN
	LD	HL,STR_ALIVE
	CALL	PRINT_AT

;------------------------------------------------------------------------------
; MAIN_LOOP: Animate live spinner and poll 0..7 border keys + R soft reset
;------------------------------------------------------------------------------
MAIN_LOOP:
	; Advance spinner every 32,768 iterations (~0.2s @ 28MHz, ~1.6s @ 3.5MHz)
	LD	HL,(SPIN_DELAY)
	INC	HL
	BIT	7,H
	JR	Z,STORE_SPIN
	LD	HL,0
	LD	(SPIN_DELAY),HL

	LD	A,(SPIN_IDX)
	INC	A
	AND	003H
	LD	(SPIN_IDX),A
	LD	E,A
	LD	D,0
	LD	HL,SPIN_CHARS
	ADD	HL,DE
	LD	A,(HL)
	LD	(TILEMAP_BASE + (18 * 160) + (21 * 2)),A
	JR	POLL_KEYS
STORE_SPIN:
	LD	(SPIN_DELAY),HL

POLL_KEYS:
	; Row 3 (0xF7FE): 1, 2, 3, 4, 5
	LD	BC,0F7FEH
	IN	A,(C)
	BIT	0,A
	JR	Z,SET_B1
	BIT	1,A
	JR	Z,SET_B2
	BIT	2,A
	JR	Z,SET_B3
	BIT	3,A
	JR	Z,SET_B4
	BIT	4,A
	JR	Z,SET_B5

	; Row 4 (0xEFFE): 0, 9, 8, 7, 6
	LD	BC,0EFFEH
	IN	A,(C)
	BIT	0,A
	JR	Z,SET_B0
	BIT	3,A
	JR	Z,SET_B7
	BIT	4,A
	JR	Z,SET_B6

	; Row 2 (0xFBFE): Q, W, E, R, T -> R triggers soft reset to NextZXOS
	LD	BC,0FBFEH
	IN	A,(C)
	BIT	3,A
	JR	Z,DO_SOFT_RESET

	JP	MAIN_LOOP

SET_B0:	LD	A,0
	JR	APPLY_B
SET_B1:	LD	A,1
	JR	APPLY_B
SET_B2:	LD	A,2
	JR	APPLY_B
SET_B3:	LD	A,3
	JR	APPLY_B
SET_B4:	LD	A,4
	JR	APPLY_B
SET_B5:	LD	A,5
	JR	APPLY_B
SET_B6:	LD	A,6
	JR	APPLY_B
SET_B7:	LD	A,7
APPLY_B:
	OUT	(0FEH),A		; Set standard ULA border register
	LD	E,A
	LD	D,0
	LD	HL,BORDER_RGB
	ADD	HL,DE
	LD	E,(HL)
	LD	D,04AH			; NextReg 0x4A: Fallback border color
	CALL	WRITE_NREG
	ADD	A,'0'
	LD	(TILEMAP_BASE + (18 * 160) + (35 * 2)),A
	JP	MAIN_LOOP

DO_SOFT_RESET:
	LD	DE,00201H		; NextReg 0x02 = 1 (Soft Reset)
	CALL	WRITE_NREG
HALT_LP:
	JR	HALT_LP

;------------------------------------------------------------------------------
; WRITE_NREG: Write E to NextReg D (preserves BC, DE, HL)
;------------------------------------------------------------------------------
WRITE_NREG:
	PUSH	BC
	LD	BC,NEXT_REG_SEL
	OUT	(C),D
	INC	B
	OUT	(C),E
	POP	BC
	RET

;------------------------------------------------------------------------------
; READ_NREG: Read NextReg A into A (preserves BC, DE, HL)
;------------------------------------------------------------------------------
READ_NREG:
	PUSH	BC
	LD	BC,NEXT_REG_SEL
	OUT	(C),A
	INC	B
	IN	A,(C)
	POP	BC
	RET

;------------------------------------------------------------------------------
; PRINT_AT: Write zero-terminated string HL at row B, col C with attr A
; Output: DE points to next tilemap cell after printed string
;------------------------------------------------------------------------------
PRINT_AT:
	PUSH	AF
	PUSH	HL
	; Compute DE = TILEMAP_BASE + B * 160 + C * 2
	LD	L,B
	LD	H,0
	ADD	HL,HL			; *2
	ADD	HL,HL			; *4
	ADD	HL,HL			; *8
	ADD	HL,HL			; *16
	ADD	HL,HL			; *32
	LD	D,H
	LD	E,L			; DE = B * 32
	ADD	HL,HL			; *64
	ADD	HL,HL			; *128
	ADD	HL,DE			; *160
	LD	E,C
	LD	D,0
	ADD	HL,DE
	ADD	HL,DE			; + C * 2
	LD	DE,TILEMAP_BASE
	ADD	HL,DE
	EX	DE,HL			; DE = destination in tilemap
	POP	HL
	POP	AF
	LD	C,A			; C = attribute byte
PA_LP:
	LD	A,(HL)
	OR	A
	RET	Z
	LD	(DE),A
	INC	DE
	LD	A,C
	LD	(DE),A
	INC	DE
	INC	HL
	JR	PA_LP

;------------------------------------------------------------------------------
; PRINT_HEX_CUR: Write hex byte A at tilemap pointer DE with attr C
;------------------------------------------------------------------------------
PRINT_HEX_CUR:
	LD	B,A
	LD	A,'$'
	LD	(DE),A
	INC	DE
	LD	A,C
	LD	(DE),A
	INC	DE
	LD	A,B
	RRCA
	RRCA
	RRCA
	RRCA
	CALL	PHC_NIB
	LD	A,B
PHC_NIB:
	AND	00FH
	ADD	A,'0'
	CP	'9' + 1
	JR	C,PHC_OUT
	ADD	A,7
PHC_OUT:
	LD	(DE),A
	INC	DE
	LD	A,C
	LD	(DE),A
	INC	DE
	RET

;------------------------------------------------------------------------------
; Data & Embedded 8x8 ASCII Font
;------------------------------------------------------------------------------
PAL_DATA:
	DB	002H, 0FFH		; Pair 0: White on Deep Blue
	DB	0FFH, 000H		; Pair 1: Black on White (Inverse)
	DB	002H, 0FCH		; Pair 2: Yellow on Deep Blue
	DB	002H, 01CH		; Pair 3: Green on Deep Blue

; RGB332 border colors for keys 0..7 (Black..White) via NextReg 0x4A
BORDER_RGB:
	DB	000H, 002H, 0A0H, 0A2H, 014H, 016H, 0B4H, 0DBH

SPIN_DELAY:	DW	0
SPIN_IDX:	DB	0
SPIN_CHARS:	DB	'|', '/', '-', 92

STR_TITLE:
	DB	"ZX SPECTRUM NEXT - HELLO.NEX HARDWARE DIAGNOSTIC (80x32 TILEMAP)",0
STR_HELLO:
	DB	"HELLO WORLD FROM REAL ZX SPECTRUM NEXT HARDWARE!",0
STR_OK:
	DB	"Status: Bank 2 ($8000) + Tilemap ($6000) + Embedded Font OK!",0
STR_REG00:
	DB	"NextReg 0x00 (Machine ID)  : ",0
STR_REG01:
	DB	"NextReg 0x01 (Core Ver)    : ",0
STR_REG0E:
	DB	"NextReg 0x0E (Core SubVer) : ",0
STR_REG07:
	DB	"NextReg 0x07 (CPU Speed)   : ",0
STR_ASCII1:
	DB	"ASCII 1: !",34,"#$%&'()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMN"
	DB	"OPQRSTUVWXYZ",0
STR_ASCII2:
	DB	"ASCII 2: [",92,"]^_`abcdefghijklmnopqrstuvwxyz{|}~",0
STR_KEYS1:
	DB	"Interactive Test: Press keys 0..7 to change border color.",0
STR_KEYS2:
	DB	"Press R for clean soft reset back to NextZXOS.",0
STR_ALIVE:
	DB	"CPU Live Spinner: [|]   Border: [1]",0

	INCLUDE	"font8x8.inc"
