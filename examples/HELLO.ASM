;==============================================================================
; HELLO.ASM - CP/M 2.2 / 3.0 Z80 "Hello, World!" Demo for SE.COM Z80ASM.PRL
;
; Build inside SE.COM:
;   1. Open HELLO.ASM in SE.COM
;   2. Press Ctrl+P -> select Z80ASM -> produces HELLO.COM (0 errors)
;   3. Exit SE.COM (Ctrl+Q) and run: HELLO
;==============================================================================

        ORG     0100H

BDOS    EQU     0005H           ; CP/M BDOS entry point
CONOUT  EQU     2               ; BDOS Function 2: Console Output (E=char)
PRNSTR  EQU     9               ; BDOS Function 9: Print '$'-terminated string
CR      EQU     0DH             ; Carriage Return
LF      EQU     0AH             ; Line Feed

START:
        ; Print greeting banner via BDOS Function 9
        LD      DE, MSG_HELLO
        LD      C, PRNSTR
        CALL    BDOS

        ; Short loop printing "3 2 1 " via BDOS Function 2
        LD      B, 3
        LD      A, '3'
COUNT_LOOP:
        PUSH    BC
        PUSH    AF
        LD      E, A
        LD      C, CONOUT
        CALL    BDOS
        LD      E, ' '
        LD      C, CONOUT
        CALL    BDOS
        POP     AF
        DEC     A
        POP     BC
        DJNZ    COUNT_LOOP

        ; Print completion message and return cleanly to CP/M
        LD      DE, MSG_DONE
        LD      C, PRNSTR
        CALL    BDOS
        RET

MSG_HELLO:
        DB      CR, LF
        DB      "Hello, World! Assembled in SE.COM with Z80ASM.PRL"
        DB      CR, LF
        DB      "Countdown: $"

MSG_DONE:
        DB      "Go!", CR, LF, "$"
