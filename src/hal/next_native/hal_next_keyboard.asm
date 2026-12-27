;==============================================================================
; HAL_NEXT_KEYBOARD.ASM: Hardware Abstraction Layer - Native Next Keyboard
;
; Purpose:
;   Implements direct keyboard scanning, key status polling, and scan code
;   translation for Profile 3 (Native ZX Spectrum Next / NextZXOS).
;   Directly scans the 8x5 Sinclair keyboard matrix (ports 0xFEFE..0x7FFE)
;   without relying on Sinclair ROM system variables or interrupts.
;   Supports dedicated arrow keys, Break (ESC), Edit (Ctrl+W), Delete (BS),
;   EXTEND+Delete (DEL), True/Inv Video, Graph, and Next keyboard layouts.
;
; Part of SE.COM / ZX Spectrum Next Modular Screen Editor Architecture
;==============================================================================

;------------------------------------------------------------------------------
; ZX Spectrum System Variables & Keyboard Equates
;------------------------------------------------------------------------------
SYSVAR_LAST_K		EQU	05C08H	; Spectrum sysvar: last pressed key
KEY_PORT_ULA		EQU	000FEH	; ULA keyboard row port

; Dedicated Navigation & Control Key Equates
KEY_ESCAPE		EQU	01BH	; ESC (ASCII 27)
KEY_DELETE		EQU	07FH	; Delete under cursor (ASCII 127)
KEY_CODE_LEFT		EQU	081H	; Internal token for Arrow Left
KEY_CODE_RIGHT		EQU	082H	; Internal token for Arrow Right
KEY_CODE_UP		EQU	083H	; Internal token for Arrow Up
KEY_CODE_DOWN		EQU	084H	; Internal token for Arrow Down
KEY_CODE_CAPSLOCK	EQU	085H	; Internal token for Caps Lock toggle

; Escape sequence generator buffer for dedicated arrow keys
KEY_SEQ_BUF:		DB	0, 0
KEY_SEQ_LEN:		DB	0
KEY_SEQ_PTR:		DW	KEY_SEQ_BUF
NEXT_CAPS_LOCK_FLAG:	DB	0	; 1 when Caps Lock is active

;------------------------------------------------------------------------------
; HAL_KEYBOARD_INIT: Initialize native keyboard subsystem
;
; Purpose:
;   Resets last key buffer variable to ensure no stale keystrokes are pending.
;
; Preserves / Modifies:
;   Preserves BC, DE, HL; clobbers AF.
;------------------------------------------------------------------------------
HAL_KEYBOARD_INIT:
	XOR A
	LD (KEY_SEQ_LEN),A
HKI_WAIT_RELEASE:
	CALL HKP_POLL_HARDWARE
	JR NZ,HKI_WAIT_RELEASE
	RET

;------------------------------------------------------------------------------
; HAL_KEYBOARD_POLL: Non-blocking check for keyboard input
;
; Purpose:
;   Directly reads port 0x00FE to test if any key is pressed across all
;   matrix rows simultaneously. If any key is down, confirms a non-modifier
;   key is pressed.
;
; Outputs:
;   A = 0xFF and Z=0 if non-modifier key ready; A = 0x00 and Z=1 if no key.
;
; Preserves / Modifies:
;   Preserves BC, DE, HL; modifies AF.
;------------------------------------------------------------------------------
HAL_KEYBOARD_POLL:
	; Check if escape sequence buffer has pending bytes
	LD A,(KEY_SEQ_LEN)
	OR A
	JR Z,HKP_POLL_HARDWARE
	LD A,0FFH
	OR A
	RET

HKP_POLL_HARDWARE:
	XOR A
	IN A,(KEY_PORT_ULA)		; Select all 8 rows simultaneously
	CPL
	AND 01FH			; Any key in bits 0..4?
	RET Z				; Zero flag set = no key pressed

	; Key detected. Filter out standalone modifier keys (Caps/Sym Shift)
	PUSH BC
	LD BC,0FEFEH			; Row 0: CapsShift (bit 0), Z, X, C, V
	IN A,(C)
	CPL
	AND 01EH			; Check Z, X, C, V only
	JR NZ,HKP_KEY_READY

	LD BC,07FFEH		; Row 7: Space, SymShift (bit 1), M, N, B
	IN A,(C)
	CPL
	AND 01DH			; Check Space, M, N, B only
	JR NZ,HKP_KEY_READY

	; Check rows 1..6 (all 5 bits are characters/numbers)
	LD BC,0FDFEH			; Row 1: A, S, D, F, G
	IN A,(C)
	CPL
	AND 01FH
	JR NZ,HKP_KEY_READY

	LD BC,0FBFEH			; Row 2: Q, W, E, R, T
	IN A,(C)
	CPL
	AND 01FH
	JR NZ,HKP_KEY_READY

	LD BC,0F7FEH			; Row 3: 1, 2, 3, 4, 5
	IN A,(C)
	CPL
	AND 01FH
	JR NZ,HKP_KEY_READY

	LD BC,0EFFEH			; Row 4: 0, 9, 8, 7, 6
	IN A,(C)
	CPL
	AND 01FH
	JR NZ,HKP_KEY_READY

	LD BC,0DFFEH			; Row 5: P, O, I, U, Y
	IN A,(C)
	CPL
	AND 01FH
	JR NZ,HKP_KEY_READY

	LD BC,0BFFEH			; Row 6: Enter, L, K, J, H
	IN A,(C)
	CPL
	AND 01FH
	JR NZ,HKP_KEY_READY

	; Only a shift key was held
	POP BC
	XOR A
	RET

HKP_KEY_READY:
	POP BC
	LD A,0FFH
	OR A
	RET

;------------------------------------------------------------------------------
; HAL_KEYBOARD_GETKEY: Blocking keyboard read primitive
;
; Purpose:
;   Waits for a non-modifier key to be pressed, samples shift states,
;   decodes the 8x5 matrix position into an ASCII or control code,
;   and waits for key release with debounce.
;
; Outputs:
;   A = Normalized editor keycode.
;
; Preserves / Modifies:
;   Preserves BC, DE, HL; clobbers AF.
;------------------------------------------------------------------------------
HAL_KEYBOARD_GETKEY:
	; Check if escape sequence buffer has pending bytes
	LD A,(KEY_SEQ_LEN)
	OR A
	JR Z,HKG_READ_HARDWARE

	; Consume next pending escape sequence byte
	PUSH HL
	LD HL,(KEY_SEQ_PTR)
	LD A,(HL)
	INC HL
	LD (KEY_SEQ_PTR),HL
	LD HL,KEY_SEQ_LEN
	DEC (HL)
	POP HL
	RET

HKG_READ_HARDWARE:
	PUSH BC
	PUSH DE
	PUSH HL

HKG_WAIT_LOOP:
	CALL HKP_POLL_HARDWARE
	JR Z,HKG_WAIT_LOOP

	; Hardware membrane chord settle debounce (~11ms @ 28MHz)
	CALL HKG_DEBOUNCE_DELAY
	CALL HKP_POLL_HARDWARE
	JR Z,HKG_WAIT_LOOP

	; Check Caps Shift (Row 0, bit 0 == 0)
	LD BC,0FEFEH
	IN A,(C)
	RRA
	LD D,0				; D = Caps Shift flag
	JR C,HKG_NO_CAPS
	LD D,1
HKG_NO_CAPS:

	; Check Symbol Shift (Row 7, bit 1 == 0)
	LD BC,07FFEH
	IN A,(C)
	BIT 1,A
	LD E,0				; E = Symbol Shift flag
	JR NZ,HKG_NO_SYM
	LD E,1
HKG_NO_SYM:

	; Find which row and bit is pressed
	LD HL,MATRIX_ROW_TABLE
	LD B,8				; 8 rows
	LD C,0				; Row counter (0..7)
HKG_ROW_LOOP:
	PUSH BC
	LD B,(HL)			; High byte of port
	LD C,0FEH			; Port $FE
	IN A,(C)
	CPL
	AND 01FH
	POP BC
	PUSH AF
	LD A,C
	OR A
	JR NZ,HKG_NOT_ROW0
	POP AF
	AND 01EH			; Mask out Caps Shift (bit 0)
	JR HKG_CHECK_BITS
HKG_NOT_ROW0:
	CP 7				; Row 7?
	JR NZ,HKG_NOT_ROW7
	POP AF
	AND 01DH			; Mask out Symbol Shift (bit 1)
	JR HKG_CHECK_BITS
HKG_NOT_ROW7:
	POP AF
HKG_CHECK_BITS:
	OR A
	JR NZ,HKG_FOUND_ROW
	INC HL
	INC C
	DJNZ HKG_ROW_LOOP

	; If no character key found on this pass, re-poll
	JR HKG_WAIT_LOOP

HKG_FOUND_ROW:
	; A has bits 0..4 with pressed key bit set (1).
	; C has row index (0..7).
	; Find bit index (0..4) in A:
	LD B,0				; Bit counter
HKG_BIT_LOOP:
	RRA
	JR C,HKG_BIT_FOUND
	INC B
	JR HKG_BIT_LOOP

HKG_BIT_FOUND:
	; Key index = C * 5 + B (0..39)
	LD A,C
	ADD A,A				; * 2
	ADD A,A				; * 4
	ADD A,C				; * 5
	ADD A,B				; + B -> 0..39

	; Select table:
	; If D != 0 AND E != 0: EXTEND mode -> Ctrl+A..Z (0x01..0x1A)
	; Else if E != 0: Symbol shifted table
	; Else if D != 0: Caps shifted table
	; Else: Unshifted table (with Caps Lock applied to a..z)
	LD C,A
	LD B,0
	LD A,D
	AND E
	JR Z,HKG_NOT_EXTEND
	; EXTEND mode (Caps Shift + Symbol Shift):
	;   '0' (EXTEND+DELETE) -> 0x7F (forward DEL / delete block)
	;   'a'..'z'            -> Ctrl+A..Z (0x01..0x1A)
	LD HL,KEY_TABLE_UNSHIFTED
	ADD HL,BC
	LD A,(HL)
	CP '0'
	JR Z,HKG_EXTEND_DEL
	CP 'a'
	JR C,HKG_EXTEND_FALLBACK
	CP 'z'+1
	JR NC,HKG_EXTEND_FALLBACK
	SUB 060H			; 'a'..'z' -> 0x01..0x1A
	JP HKG_RETURN_KEY
HKG_EXTEND_DEL:
	LD A,KEY_DELETE			; EXTEND+DELETE -> 0x7F (DEL)
	JP HKG_RETURN_KEY
HKG_EXTEND_FALLBACK:
	LD HL,KEY_TABLE_SYMBOL
	JR HKG_LOOKUP

HKG_NOT_EXTEND:
	LD HL,KEY_TABLE_UNSHIFTED
	LD A,E
	OR A
	JR Z,HKG_CHECK_CAPS_TABLE
	LD HL,KEY_TABLE_SYMBOL
	JR HKG_LOOKUP
HKG_CHECK_CAPS_TABLE:
	LD A,D
	OR A
	JR Z,HKG_UNSHIFTED_CAPS
	LD HL,KEY_TABLE_CAPS
	ADD HL,BC
	LD A,(HL)
	CP KEY_CODE_CAPSLOCK
	JR Z,HKG_TOGGLE_CAPSLOCK
	LD E,A
	LD A,(NEXT_CAPS_LOCK_FLAG)
	OR A
	LD A,E
	JR Z,HKG_AFTER_LOOKUP
	CP 'A'
	JR C,HKG_AFTER_LOOKUP
	CP 'Z'+1
	JR NC,HKG_AFTER_LOOKUP
	ADD A,020H			; Invert A..Z -> a..z when Caps Lock
	JR HKG_AFTER_LOOKUP

HKG_TOGGLE_CAPSLOCK:
	LD A,(NEXT_CAPS_LOCK_FLAG)
	XOR 1
	LD (NEXT_CAPS_LOCK_FLAG),A
HKG_CAPS_REL_WAIT:
	CALL HKP_POLL_HARDWARE
	JR NZ,HKG_CAPS_REL_WAIT
	CALL HKG_DEBOUNCE_DELAY
	CALL HKP_POLL_HARDWARE
	JR NZ,HKG_CAPS_REL_WAIT
	JP HKG_WAIT_LOOP

HKG_UNSHIFTED_CAPS:
	ADD HL,BC
	LD A,(HL)
	LD E,A
	LD A,(NEXT_CAPS_LOCK_FLAG)
	OR A
	LD A,E
	JR Z,HKG_AFTER_LOOKUP
	CP 'a'
	JR C,HKG_AFTER_LOOKUP
	CP 'z'+1
	JR NC,HKG_AFTER_LOOKUP
	SUB 020H			; Convert a..z -> A..Z when Caps Lock
	JR HKG_AFTER_LOOKUP

HKG_LOOKUP:
	ADD HL,BC
	LD A,(HL)			; A = decoded keycode
HKG_AFTER_LOOKUP:
	; Ignore unmapped chords (0x00) cleanly without returning NUL
	OR A
	JR Z,HKG_CAPS_REL_WAIT

	; Check if decoded key is an arrow key to map to ANSI VT100 sequence
	CP KEY_CODE_LEFT
	JR Z,HKG_SET_SEQ_LEFT
	CP KEY_CODE_RIGHT
	JR Z,HKG_SET_SEQ_RIGHT
	CP KEY_CODE_UP
	JR Z,HKG_SET_SEQ_UP
	CP KEY_CODE_DOWN
	JR Z,HKG_SET_SEQ_DOWN
	JR HKG_RETURN_KEY

HKG_SET_SEQ_LEFT:
	LD A,'D'
	JR HKG_QUEUE_CSI
HKG_SET_SEQ_RIGHT:
	LD A,'C'
	JR HKG_QUEUE_CSI
HKG_SET_SEQ_UP:
	LD A,'A'
	JR HKG_QUEUE_CSI
HKG_SET_SEQ_DOWN:
	LD A,'B'

HKG_QUEUE_CSI:
	; Queue '[' and final char in sequence buffer
	LD (KEY_SEQ_BUF+1),A
	LD A,'['
	LD (KEY_SEQ_BUF),A
	LD A,2
	LD (KEY_SEQ_LEN),A
	LD HL,KEY_SEQ_BUF
	LD (KEY_SEQ_PTR),HL
	LD A,KEY_ESCAPE

HKG_RETURN_KEY:
	; Save decoded key in stack temp
	PUSH AF

	; Wait for physical key release with settle debounce
HKG_RELEASE_WAIT:
	CALL HKP_POLL_HARDWARE
	JR NZ,HKG_RELEASE_WAIT
	CALL HKG_DEBOUNCE_DELAY
	CALL HKP_POLL_HARDWARE
	JR NZ,HKG_RELEASE_WAIT

	POP AF
	POP HL
	POP DE
	POP BC
	RET

;------------------------------------------------------------------------------
; HKG_DEBOUNCE_DELAY: ~11ms settle delay at 28MHz for membrane switch chords
;------------------------------------------------------------------------------
HKG_DEBOUNCE_DELAY:
	PUSH BC
	LD BC,12000
HKG_DEB_LOOP:
	DEC BC
	LD A,B
	OR C
	JR NZ,HKG_DEB_LOOP
	POP BC
	RET

;------------------------------------------------------------------------------
; HAL_KEYBOARD_TRANSLATE: Translate raw Spectrum Next keycode to editor command
;
; Inputs:
;   A = Raw ASCII character / scan code.
;
; Outputs:
;   A = Normalized editor keycode.
;
; Preserves / Modifies:
;   Preserves BC, DE, HL; modifies AF.
;------------------------------------------------------------------------------
HAL_KEYBOARD_TRANSLATE:
	RET

;------------------------------------------------------------------------------
; Keyboard Row Port Table & Key Mapping Lookup Tables (40 keys each)
;------------------------------------------------------------------------------
MATRIX_ROW_TABLE:
	DB	0FEH, 0FDH, 0FBH, 0F7H, 0EFH, 0DFH, 0BFH, 07FH

; Unshifted table (40 bytes)
KEY_TABLE_UNSHIFTED:
	; Row 0: Caps, Z, X, C, V
	DB	0, 'z', 'x', 'c', 'v'
	; Row 1: A, S, D, F, G
	DB	'a', 's', 'd', 'f', 'g'
	; Row 2: Q, W, E, R, T
	DB	'q', 'w', 'e', 'r', 't'
	; Row 3: 1, 2, 3, 4, 5
	DB	'1', '2', '3', '4', '5'
	; Row 4: 0, 9, 8, 7, 6
	DB	'0', '9', '8', '7', '6'
	; Row 5: P, O, I, U, Y
	DB	'p', 'o', 'i', 'u', 'y'
	; Row 6: Enter, L, K, J, H
	DB	13, 'l', 'k', 'j', 'h'
	; Row 7: Space, Sym, M, N, B
	DB	' ', 0, 'm', 'n', 'b'

; Caps Shifted table (40 bytes) - matches NextCPM / SE_NEXT.COM (HELPNEXT.OVL)
KEY_TABLE_CAPS:
	; Row 0: Caps, Z, X, C, V
	DB	0, 'Z', 'X', 'C', 'V'
	; Row 1: A, S, D, F, G
	DB	'A', 'S', 'D', 'F', 'G'
	; Row 2: Q, W, E, R, T
	DB	'Q', 'W', 'E', 'R', 'T'
	; Row 3: Edit(^W), CapsLock, TrueVid(Tab), InvVid(PgUp), Left(Arrow)
	DB	KEY_CTRL_W, KEY_CODE_CAPSLOCK, KEY_TAB, KEY_CTRL_U
	DB	KEY_CODE_LEFT
	; Row 4: Delete(Backspace 0x08), Graph(PgDn), Right, Up, Down
	DB	KEY_BACKSPACE, KEY_CTRL_V, KEY_CODE_RIGHT
	DB	KEY_CODE_UP, KEY_CODE_DOWN
	; Row 5: P, O, I, U, Y
	DB	'P', 'O', 'I', 'U', 'Y'
	; Row 6: Enter, L, K, J, H
	DB	13, 'L', 'K', 'J', 'H'
	; Row 7: Break(ESC 0x1B), Sym, M, N, B
	DB	KEY_ESCAPE, 0, 'M', 'N', 'B'

; Symbol Shifted table (40 bytes) - standard ZX Spectrum Next ASCII legends
KEY_TABLE_SYMBOL:
	; Row 0: Caps, :, `, ?, /
	DB	0, ':', 060H, '?', '/'
	; Row 1: ~, |, \, {, }
	DB	'~', '|', '\\', '{', '}'
	; Row 2: (unmapped Q/W/E), <, >
	DB	0, 0, 0, '<', '>'
	; Row 3: !, @, #, $, %
	DB	'!', '@', '#', '$', '%'
	; Row 4: _, ), (, ', &
	DB	'_', ')', '(', 39, '&'
	; Row 5: ", ;, (unmapped I), ], [
	DB	'"', ';', 0, ']', '['
	; Row 6: Enter, =, +, -, ^
	DB	13, '=', '+', '-', '^'
	; Row 7: Space, Sym, ., ,, *
	DB	' ', 0, '.', ',', '*'

; End of HAL_NEXT_KEYBOARD.ASM
