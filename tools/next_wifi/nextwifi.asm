;==============================================================================
; NEXTWIFI.ASM - ZX Spectrum Next CP/M WiFi Tunnel & CP/NET-SEC v2.0 Keyex
;
; Standalone CP/M 3 (.COM) utility for NextCPM on ZX Spectrum Next:
;   NEXTWIFI PROBE                  - Query ESP-01 firmware (AT+GMR) & IP
;   NEXTWIFI JOIN <ssid> <pass>     - Associate ESP-01 to WiFi AP (AT+CWJAP)
;   NEXTWIFI CONNECT [host [port]]  - Open ESP-01 TCP passthrough tunnel, run
;                                     CP/NET-SEC v2.0 X25519 key agreement,
;                                     verify srv_proof, print Host ID TOFU
;                                     fingerprint, and save 64B volatile
;                                     session cache ("GIT2" at CCP_BASE-64).
;   NEXTWIFI STATUS                 - Display active encrypted session status
;                                     and ping host via encrypted FNC_EXT_PROBE
;   NEXTWIFI CLOSE                  - Wipe session keys and close TCP tunnel
;
; Optional Configuration File (WIFI.CFG on default drive, key=value lines):
;   HOST=192.168.1.50
;   PORT=7005
;   BAUD=460800          (9600..115200, 230400, 460800, or 921600)
;   PSK=<64-hex-chars>   (optional 32-byte mutual-auth Pre-Shared Key)
;==============================================================================

	ORG	0100H

BDOS		EQU	0005H
DMA_BUF		EQU	0080H

START:
	LD	(SAVED_SP),SP
	LD	SP,LOCAL_STACK
	; Copy CP/M command tail from 0080h into CMD_LINE (null-terminated)
	LD	A,(DMA_BUF)
	CP	126
	JR	C,ST_LEN_OK
	LD	A,126
ST_LEN_OK:
	LD	B,A
	LD	HL,DMA_BUF + 1
	LD	DE,CMD_LINE
	OR	A
	JR	Z,ST_EMPTY_CMD
ST_CP_CMD:
	LD	A,(HL)
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	ST_CP_CMD
ST_EMPTY_CMD:
	XOR	A
	LD	(DE),A

	; Clear uninitialized crypto state flags before seeding entropy
	XOR	A
	LD	(QS_READY),A
	LD	(SEC_ACTIVE),A
	LD	(SEC_ENT_POS),A
	LD	(SEC_ENT_CTR),A
	; Seed entropy pool with Z80 R register + command tail + BDOS ptr
	CALL	SEED_ENTROPY

	; Parse first token (subcommand)
	LD	HL,CMD_LINE
	CALL	SKIP_SPACES
	LD	A,(HL)
	OR	A
	JP	Z,DO_HELP
	LD	DE,TOK1_BUF
	LD	B,15
	CALL	READ_TOKEN_UP
	LD	(CMD_REST_PTR),HL

	LD	HL,TOK1_BUF
	LD	DE,KW_CONNECT
	CALL	STR_EQ
	JP	Z,DO_CONNECT

	LD	HL,TOK1_BUF
	LD	DE,KW_STATUS
	CALL	STR_EQ
	JP	Z,DO_STATUS

	LD	HL,TOK1_BUF
	LD	DE,KW_CLOSE
	CALL	STR_EQ
	JP	Z,DO_CLOSE

	LD	HL,TOK1_BUF
	LD	DE,KW_PROBE
	CALL	STR_EQ
	JP	Z,DO_PROBE

	LD	HL,TOK1_BUF
	LD	DE,KW_JOIN
	CALL	STR_EQ
	JP	Z,DO_JOIN

DO_HELP:
	LD	DE,MSG_USAGE
	CALL	PRINT_Z
EXIT_CPM:
	LD	SP,(SAVED_SP)
	RET

;------------------------------------------------------------------------------
; DO_PROBE: Initialize ESP-01 UART and query AT / AT+GMR / AT+CIFSR
;------------------------------------------------------------------------------
DO_PROBE:
	CALL	LOAD_WIFI_CFG
	LD	DE,MSG_PROBING
	CALL	PRINT_Z
	CALL	ESP_SETUP_BAUD
	JR	C,DP_NO_ESP
	LD	HL,AT_CMD_GMR
	CALL	ESP_SEND_SHOW
	LD	HL,AT_CMD_CIFSR
	CALL	ESP_SEND_SHOW
	JR	EXIT_CPM
DP_NO_ESP:
	LD	DE,MSG_ERR_ESP
	CALL	PRINT_Z
	JR	EXIT_CPM

;------------------------------------------------------------------------------
; DO_JOIN: Associate ESP-01 to WiFi AP (NEXTWIFI JOIN <ssid> <password>)
;------------------------------------------------------------------------------
DO_JOIN:
	CALL	LOAD_WIFI_CFG
	LD	HL,(CMD_REST_PTR)
	CALL	SKIP_SPACES
	LD	A,(HL)
	OR	A
	JR	Z,DJ_USAGE
	LD	DE,ARG1_BUF
	LD	B,47
	CALL	READ_TOKEN_RAW
	CALL	SKIP_SPACES
	LD	A,(HL)
	OR	A
	JR	Z,DJ_USAGE
	LD	DE,ARG2_BUF
	LD	B,63
	CALL	READ_TOKEN_RAW

	CALL	ESP_SETUP_BAUD
	JR	C,DP_NO_ESP
	LD	DE,MSG_JOINING
	CALL	PRINT_Z
	LD	HL,AT_CMD_CWMODE1
	CALL	ESP_CMD_OK
	; Build AT+CWJAP="<ssid>","<pass>"\r\n in AT_WORK_BUF
	LD	DE,AT_WORK_BUF
	LD	HL,AT_PFX_CWJAP
	CALL	COPY_Z_TO_DE
	LD	HL,ARG1_BUF
	CALL	COPY_Z_TO_DE
	LD	HL,AT_MID_QUOTE
	CALL	COPY_Z_TO_DE
	LD	HL,ARG2_BUF
	CALL	COPY_Z_TO_DE
	LD	HL,AT_SFX_CRLF
	CALL	COPY_Z_TO_DE
	LD	A,15
	LD	(CFG_TIMEOUT_S),A
	LD	HL,AT_WORK_BUF
	CALL	ESP_CMD_OK
	JR	C,DJ_FAIL
	LD	DE,MSG_JOIN_OK
	CALL	PRINT_Z
	LD	HL,AT_CMD_CIFSR
	CALL	ESP_SEND_SHOW
	JP	EXIT_CPM
DJ_FAIL:
	LD	DE,MSG_JOIN_FAIL
	CALL	PRINT_Z
	JP	EXIT_CPM
DJ_USAGE:
	LD	DE,MSG_JOIN_USE
	CALL	PRINT_Z
	JP	EXIT_CPM

;------------------------------------------------------------------------------
; DO_CONNECT: Open ESP-01 TCP passthrough + CP/NET-SEC v2.0 X25519 handshake
;------------------------------------------------------------------------------
DO_CONNECT:
	CALL	LOAD_WIFI_CFG
	; Optional CLI overrides: NEXTWIFI CONNECT [host [port [baud]]]
	LD	HL,(CMD_REST_PTR)
	CALL	SKIP_SPACES
	LD	A,(HL)
	OR	A
	JR	Z,DC_CHK_HOST
	LD	DE,CFG_HOST
	LD	B,47
	CALL	READ_TOKEN_RAW
	CALL	SKIP_SPACES
	LD	A,(HL)
	OR	A
	JR	Z,DC_CHK_HOST
	LD	DE,CFG_PORT
	LD	B,7
	CALL	READ_TOKEN_RAW
	CALL	SKIP_SPACES
	LD	A,(HL)
	OR	A
	JR	Z,DC_CHK_HOST
	LD	DE,ARG1_BUF
	LD	B,10
	CALL	READ_TOKEN_RAW
	CALL	PARSE_BAUD_DIV
DC_CHK_HOST:
	LD	A,(CFG_HOST)
	OR	A
	JR	NZ,DC_HAVE_HOST
	LD	DE,MSG_NO_HOST
	CALL	PRINT_Z
	JP	EXIT_CPM

DC_HAVE_HOST:
	; Wipe any prior cached session before dialing new tunnel
	CALL	NW_WIPE_SESSION
	CALL	ESP_SETUP_BAUD
	JR	NC,DC_ESP_OK
	LD	DE,MSG_ERR_ESP
	CALL	PRINT_Z
	JP	EXIT_CPM

DC_ESP_OK:
	LD	DE,MSG_DIALING
	CALL	PRINT_Z
	LD	DE,CFG_HOST
	CALL	PRINT_Z
	LD	A,':'
	CALL	PUT_CHAR
	LD	DE,CFG_PORT
	CALL	PRINT_Z
	LD	DE,MSG_AT_BAUD
	CALL	PRINT_Z
	LD	DE,CFG_BAUD_STR
	CALL	PRINT_Z
	LD	DE,MSG_BPS_END
	CALL	PRINT_Z
	LD	HL,AT_CMD_ATE0
	CALL	ESP_CMD_OK
	LD	HL,AT_CMD_CIPMODE0
	CALL	ESP_CMD_OK
	LD	HL,AT_CMD_CIPCLOSE
	CALL	ESP_CMD_OK
	LD	HL,AT_CMD_CIPMUX0
	CALL	ESP_CMD_OK
	; Build AT+CIPSTART="TCP","<host>",<port>\r\n
	LD	DE,AT_WORK_BUF
	LD	HL,AT_PFX_START
	CALL	COPY_Z_TO_DE
	LD	HL,CFG_HOST
	CALL	COPY_Z_TO_DE
	LD	HL,AT_MID_PORT
	CALL	COPY_Z_TO_DE
	LD	HL,CFG_PORT
	CALL	COPY_Z_TO_DE
	LD	HL,AT_CRLF_ONLY
	CALL	COPY_Z_TO_DE
	LD	A,8
	LD	(CFG_TIMEOUT_S),A
	LD	HL,AT_WORK_BUF
	CALL	ESP_CMD_OK
	JR	NC,DC_TCP_OK
	LD	DE,MSG_ERR_TCP
	CALL	PRINT_Z
	JP	EXIT_CPM

DC_TCP_OK:
	; Enter transparent UART passthrough (AT+CIPMODE=1, AT+CIPSEND -> '>')
	LD	A,4
	LD	(CFG_TIMEOUT_S),A
	LD	HL,AT_CMD_CIPMODE1
	CALL	ESP_CMD_OK
	JR	C,DC_MODE_ERR
	LD	HL,AT_CMD_CIPSEND
	CALL	ESP_SEND_STR
	CALL	ESP_WAIT_PROMPT
	JR	NC,DC_DO_KEYEX
DC_MODE_ERR:
	LD	DE,MSG_ERR_MODE
	CALL	PRINT_Z
	JP	EXIT_CPM

DC_DO_KEYEX:
	LD	DE,MSG_SECURING
	CALL	PRINT_Z
	CALL	NEXT_UART_DRAIN_RX
	CALL	DO_SEC_KEYEX
	JR	NC,DC_SEC_OK
	LD	DE,MSG_ERR_KEYEX
	CALL	PRINT_Z
	CALL	NW_WIPE_SESSION
	JP	EXIT_CPM

DC_SEC_OK:
	; Clear AUTH_TOKEN (Git/Term login happens inside GITNEXT if needed)
	LD	HL,AUTH_TOKEN
	LD	BC,8
	CALL	CRYPTO_WIPE
	LD	A,03H			; ENC=1, WIFI_ACTIVE=1
	LD	(SEC_CACHE_FLAGS),A
	CALL	NW_SAVE_SESSION

	; Display Host ID TOFU fingerprint
	LD	DE,MSG_HOST_ID
	CALL	PRINT_Z
	LD	DE,AT_WORK_BUF
	CALL	SEC_FMT_HOST_FP
	LD	DE,AT_WORK_BUF
	CALL	PRINT_Z
	CALL	PRINT_CRLF

	LD	DE,MSG_SEC_OK
	CALL	PRINT_Z
	LD	A,(SEC_HAS_PSK)
	OR	A
	JR	Z,DC_NO_PSK_MSG
	LD	DE,MSG_PSK_TAG
	CALL	PRINT_Z
DC_NO_PSK_MSG:
	CALL	PRINT_CRLF
	JP	EXIT_CPM

;------------------------------------------------------------------------------
; DO_STATUS: Check volatile session cache & ping host via encrypted BDOS probe
;------------------------------------------------------------------------------
DO_STATUS:
	CALL	NW_LOAD_SESSION
	JR	NC,DS_HAVE_SES
	LD	DE,MSG_NO_SES
	CALL	PRINT_Z
	JP	EXIT_CPM
DS_HAVE_SES:
	CALL	NEXT_UART_SELECT_ESP
	LD	DE,MSG_STAT_HDR
	CALL	PRINT_Z
	LD	DE,AT_WORK_BUF
	CALL	SEC_FMT_HOST_FP
	LD	DE,AT_WORK_BUF
	CALL	PRINT_Z
	CALL	PRINT_CRLF
	; Send encrypted FNC_EXT_PROBE over FNC_SEC_BDOS to verify live link
	LD	A,FNC_EXT_PROBE
	LD	HL,PKT_TX_BUF
	LD	B,0
	CALL	NW_SEC_BDOS_RPC
	JR	C,DS_LINK_DOWN
	CALL	NW_SAVE_SESSION		; Persist advanced TX/RX seq!
	LD	DE,MSG_LINK_UP
	CALL	PRINT_Z
	JP	EXIT_CPM
DS_LINK_DOWN:
	LD	DE,MSG_LINK_DOWN
	CALL	PRINT_Z
	JP	EXIT_CPM

;------------------------------------------------------------------------------
; DO_CLOSE: Wipe session keys and exit ESP-01 passthrough + AT+CIPCLOSE
;------------------------------------------------------------------------------
DO_CLOSE:
	CALL	NEXT_UART_SELECT_ESP
	; Best-effort encrypted LOGOFF if session active
	CALL	NW_LOAD_SESSION
	JR	C,DCL_SKIP_LO
	LD	A,FNC_LOGOFF
	LD	HL,PKT_TX_BUF
	LD	B,0
	CALL	NW_SEC_BDOS_RPC
DCL_SKIP_LO:
	CALL	NW_WIPE_SESSION
	LD	DE,MSG_CLOSING
	CALL	PRINT_Z
	CALL	ESP_EXIT_TRANSPARENT
	LD	HL,AT_CMD_CIPMODE0
	CALL	ESP_CMD_OK
	LD	HL,AT_CMD_CIPCLOSE
	CALL	ESP_CMD_OK
	; Restore ESP-01 and Next UART to volatile 115200 default for NextZXOS
	LD	HL,AT_CMD_UART115
	CALL	ESP_CMD_OK
	LD	DE,100
	CALL	NEXT_UART_DELAY_MS
	LD	A,1
	CALL	NEXT_UART_INIT
	LD	DE,MSG_CLOSED
	CALL	PRINT_Z
	JP	EXIT_CPM

;------------------------------------------------------------------------------
; DO_SEC_KEYEX: CP/NET-SEC v2.0 X25519 Key Agreement (FMT=0x80, FNC=0x17)
; Output: CY=0 verified session ready, CY=1 failed
;------------------------------------------------------------------------------
DO_SEC_KEYEX:
	; Save PSK state before clearing session keys
	LD	A,(CFG_HAS_PSK)
	LD	(SEC_HAS_PSK),A
	OR	A
	JR	Z,DSK_NO_PSK
	LD	HL,CFG_PSK_BIN
	LD	DE,SEC_PSK
	LD	BC,32
	LDIR
DSK_NO_PSK:
	CALL	SEC_CLEAR_KEYS
	; Re-restore PSK (SEC_CLEAR_KEYS only wipes SEC_ACTIVE..SEC_ENT_POOL)
	LD	A,(CFG_SERVER_ID)
	LD	(SEC_DID),A
	LD	A,(CFG_CLIENT_ID)
	LD	(SEC_SID),A

	CALL	X25519_INIT_QS
	; Generate 32B ephemeral client private scalar + 16B client nonce
	LD	DE,SEC_CLI_PRIV
	CALL	CRYPTO_GEN_RAND32
	LD	DE,SEC_CLI_NONCE
	CALL	CRYPTO_GEN_RAND32	; Writes 32B (covers CLI_NONCE+SRV)
	; Compute cli_pub = X25519(cli_priv, 9)
	LD	HL,SEC_CLI_PRIV
	LD	DE,X25519_BASE9
	CALL	X25519_SCALARMULT
	LD	HL,FE_OUT
	LD	DE,SEC_CLI_PUB
	LD	BC,32
	LDIR

	; Build FNC_SEC_KEYEX (0x17) request:
	;   [0, proto_ver=2, cli_flags(bit0=has_psk), cli_pub(32), cnonce(16)]
	LD	HL,PKT_TX_BUF
	XOR	A
	LD	(HL),A
	INC	HL
	LD	(HL),02H		; SEC_PROTO_VER = 2
	INC	HL
	LD	A,(SEC_HAS_PSK)
	AND	01H
	LD	(HL),A
	INC	HL
	EX	DE,HL
	LD	HL,SEC_CLI_PUB
	LD	BC,32
	LDIR
	LD	HL,SEC_CLI_NONCE
	LD	BC,16
	LDIR

	LD	A,FMT_EXT_REQ
	LD	D,FNC_SEC_KEYEX
	LD	HL,PKT_TX_BUF
	LD	B,51
	CALL	NW_SEND_PACKET
	RET	C
	CALL	NW_RECV_PACKET
	RET	C
	CP	FMT_EXT_RESP
	JP	NZ,DSK_FAIL
	LD	A,B
	CP	83			; Expected 83-byte KEYEX response
	JP	C,DSK_FAIL
	LD	A,(PKT_RX_BUF)		; status == 0 (TERM_OK)?
	OR	A
	JP	NZ,DSK_FAIL

	; Parse KEYEX response:
	; +1: sess_id, +2: srv_flags, +3: srv_pub(32), +35: srv_nonce(16),
	; +51: host_fp(8), +59: srv_proof(8), +67: user_salt(16)
	LD	A,(PKT_RX_BUF + 1)
	OR	A
	JP	Z,DSK_FAIL
	LD	(SESS_ID),A
	LD	(SEC_SESS_ID),A
	LD	(SEC_HS_SESS),A
	LD	A,(CFG_CLIENT_ID)
	LD	(SEC_HS_SID),A
	LD	A,(PKT_RX_BUF + 2)
	LD	(SEC_SRV_FLAGS),A

	LD	HL,PKT_RX_BUF + 3
	LD	DE,SEC_SRV_PUB
	LD	BC,32
	LDIR
	LD	HL,PKT_RX_BUF + 35
	LD	DE,SEC_SRV_NONCE
	LD	BC,16
	LDIR
	LD	HL,PKT_RX_BUF + 51
	LD	DE,SEC_HS_FP
	LD	BC,8
	LDIR
	LD	HL,PKT_RX_BUF + 51
	LD	DE,SEC_HOST_FP
	LD	BC,8
	LDIR

	; Compute shared secret SS = X25519(cli_priv, srv_pub)
	LD	HL,SEC_CLI_PRIV
	LD	DE,SEC_SRV_PUB
	CALL	X25519_SCALARMULT
	CALL	SEC_COMPUTE_TRANSCRIPT
	CALL	SEC_DERIVE_MASTER
	JR	C,DSK_FAIL

	; Verify 8-byte srv_proof in constant time
	LD	HL,PKT_RX_BUF + 59
	CALL	SEC_VERIFY_SRV_PROOF
	JR	NZ,DSK_FAIL

	; Wipe ephemeral private key and scratch
	CALL	SEC_WIPE_TEMP
	LD	A,1
	LD	(SEC_ACTIVE),A
	OR	A
	RET
DSK_FAIL:
	CALL	SEC_WIPE_TEMP
	SCF
	RET

;------------------------------------------------------------------------------
; ESP_PROBE_QUICK: Init Next UART to baud A, flush line, check AT -> OK (no +++)
; Output: CY=0 ESP replied OK, CY=1 no response
;------------------------------------------------------------------------------
ESP_PROBE_QUICK:
	CALL	NEXT_UART_INIT
	LD	HL,AT_CRLF_ONLY
	CALL	ESP_SEND_STR
	LD	DE,30
	CALL	NEXT_UART_DELAY_MS
	CALL	NEXT_UART_DRAIN_RX
	LD	A,2
	LD	(CFG_TIMEOUT_S),A
	LD	HL,AT_CMD_AT
	JP	ESP_CMD_OK

;------------------------------------------------------------------------------
; ESP_SETUP_BAUD: Synchronize Next UART + ESP-01 to CFG_BAUD_DIV / CFG_BAUD_STR
; Uses volatile AT+UART_CUR=<baud>,8,1,0,0 (never modifies ESP-01 flash!).
; Pass 1: Fast AT probe at target baud, then 115200 (no +++ delay).
; Pass 2: Recovery scan with +++ transparent escape across standard rates.
; Output: CY=0 ESP responding at active baud, CY=1 ESP unresponsive
;------------------------------------------------------------------------------
ESP_SETUP_BAUD:
	; Pass 1a: Fast AT probe at target baud
	LD	A,(CFG_BAUD_DIV)
	CALL	ESP_PROBE_QUICK
	RET	NC
	; Pass 1b: Fast AT probe at 115200 (common fresh-boot default)
	LD	A,(CFG_BAUD_DIV)
	CP	1
	JR	Z,ESB_PASS2
	LD	A,1
	CALL	ESP_PROBE_QUICK
	JR	C,ESB_PASS2
	LD	A,1
	LD	(ESP_OLD_BAUD),A
	JR	ESB_SWITCH_TO_CFG
ESB_PASS2:
	; Pass 2a: Escape transparent mode (+++) at target baud
	LD	A,(CFG_BAUD_DIV)
	CALL	NEXT_UART_INIT
	CALL	ESP_ENSURE_AT
	RET	NC
	; Pass 2b: Scan standard rates (115200/460800/230400/921600) w/ +++
	LD	HL,ESP_SCAN_BAUDS
ESB_SCAN_LP:
	LD	A,(HL)
	OR	A
	JP	Z,ESB_FAIL
	INC	HL
	LD	B,A
	LD	A,(CFG_BAUD_DIV)
	CP	B
	JR	Z,ESB_SCAN_LP
	PUSH	HL
	PUSH	BC
	LD	A,B
	CALL	NEXT_UART_INIT
	LD	HL,AT_CRLF_ONLY
	CALL	ESP_SEND_STR
	LD	DE,30
	CALL	NEXT_UART_DELAY_MS
	CALL	ESP_ENSURE_AT
	POP	BC
	POP	HL
	JR	C,ESB_SCAN_LP
	LD	A,B
	LD	(ESP_OLD_BAUD),A
ESB_SWITCH_TO_CFG:
	; Switch ESP-01 volatile UART rate via AT+UART_CUR=<baud>,8,1,0,0
	LD	DE,MSG_SW_BAUD
	CALL	PRINT_Z
	LD	DE,CFG_BAUD_STR
	CALL	PRINT_Z
	LD	DE,MSG_BPS_END
	CALL	PRINT_Z
	LD	DE,AT_WORK_BUF
	LD	HL,AT_PFX_UART
	CALL	COPY_Z_TO_DE
	LD	HL,CFG_BAUD_STR
	CALL	COPY_Z_TO_DE
	LD	HL,AT_SFX_UART
	CALL	COPY_Z_TO_DE
	LD	A,3
	LD	(CFG_TIMEOUT_S),A
	LD	HL,AT_WORK_BUF
	CALL	ESP_CMD_OK
	JR	NC,ESB_SWITCH_NX
	; Distinguish explicit ERROR/FAIL from early-switch timeout
	LD	HL,AT_RESP_BUF
	LD	DE,STR_AT_ERR
	CALL	FIND_SUBSTR
	JR	Z,ESB_REJECTED
	LD	HL,AT_RESP_BUF
	LD	DE,STR_AT_FAIL
	CALL	FIND_SUBSTR
	JR	Z,ESB_REJECTED
ESB_SWITCH_NX:
	LD	DE,100
	CALL	NEXT_UART_DELAY_MS
	LD	A,(CFG_BAUD_DIV)
	CALL	ESP_PROBE_QUICK
	RET	NC
	; New baud failed to lock -> check if ESP remained at 115200
	LD	A,(ESP_OLD_BAUD)
	CP	1
	JR	NZ,ESB_LOCK_ERR
	CALL	ESP_PROBE_QUICK
	JR	C,ESB_LOCK_ERR
ESB_REJECTED:
	LD	A,(ESP_OLD_BAUD)
	CP	1
	JR	NZ,ESB_LOCK_ERR
	LD	DE,MSG_BAUD_FB
	CALL	PRINT_Z
	LD	A,1
	LD	(CFG_BAUD_DIV),A
	LD	HL,DEF_BAUD_STR
	LD	DE,CFG_BAUD_STR
	LD	BC,7
	LDIR
	OR	A
	RET
ESB_LOCK_ERR:
	LD	DE,MSG_BAUD_ERR
	CALL	PRINT_Z
ESB_FAIL:
	SCF
	RET

;------------------------------------------------------------------------------
; ESP-01 AT Command Helpers
;------------------------------------------------------------------------------
ESP_ENSURE_AT:
	LD	A,2
	LD	(CFG_TIMEOUT_S),A
	CALL	NEXT_UART_DRAIN_RX
	LD	HL,AT_CMD_AT
	CALL	ESP_CMD_OK
	RET	NC
	; Possibly stuck in transparent mode -> send +++ escape and retry
	CALL	ESP_EXIT_TRANSPARENT
	CALL	NEXT_UART_DRAIN_RX
	LD	HL,AT_CMD_AT
	JP	ESP_CMD_OK

ESP_EXIT_TRANSPARENT:
	LD	DE,1100
	CALL	NEXT_UART_DELAY_MS
	LD	HL,AT_CMD_PLUS3
	CALL	ESP_SEND_STR
	LD	DE,1100
	CALL	NEXT_UART_DELAY_MS
	JP	NEXT_UART_DRAIN_RX

ESP_SEND_STR:
	LD	A,(HL)
	OR	A
	RET	Z
	CALL	NEXT_UART_TX_BYTE
	RET	C
	INC	HL
	JR	ESP_SEND_STR

; ESP_CMD_OK: Send AT command HL, wait for "OK\r\n" or "ERROR"
; Output: CY=0 OK, CY=1 ERROR/timeout
ESP_CMD_OK:
	CALL	NEXT_UART_DRAIN_RX
	CALL	ESP_SEND_STR
	RET	C
	LD	DE,AT_RESP_BUF
	XOR	A
	LD	(DE),A
	LD	BC,250
ECO_RD:
	CALL	NEXT_UART_RX_BYTE
	JR	C,ECO_FAIL
	LD	(DE),A
	INC	DE
	XOR	A
	LD	(DE),A
	; Check for "OK\r\n" or "ERROR" in buffer
	PUSH	BC
	PUSH	DE
	LD	HL,AT_RESP_BUF
	LD	DE,STR_AT_OK
	CALL	FIND_SUBSTR
	POP	DE
	POP	BC
	JR	Z,ECO_OK
	PUSH	BC
	PUSH	DE
	LD	HL,AT_RESP_BUF
	LD	DE,STR_AT_ERR
	CALL	FIND_SUBSTR
	POP	DE
	POP	BC
	JR	Z,ECO_FAIL
	PUSH	BC
	PUSH	DE
	LD	HL,AT_RESP_BUF
	LD	DE,STR_AT_FAIL
	CALL	FIND_SUBSTR
	POP	DE
	POP	BC
	JR	Z,ECO_FAIL
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,ECO_RD
ECO_FAIL:
	SCF
	RET
ECO_OK:
	OR	A
	RET

; ESP_WAIT_PROMPT: Wait for '>' prompt after AT+CIPSEND
ESP_WAIT_PROMPT:
	LD	BC,128
EWP_LP:
	CALL	NEXT_UART_RX_BYTE
	RET	C
	CP	'>'
	JR	Z,EWP_OK
	DEC	BC
	LD	A,B
	OR	C
	JR	NZ,EWP_LP
	SCF
	RET
EWP_OK:
	OR	A
	RET

; ESP_SEND_SHOW: Send AT command HL and echo response lines to console
ESP_SEND_SHOW:
	CALL	ESP_CMD_OK
	LD	DE,AT_RESP_BUF
	JP	PRINT_Z

;------------------------------------------------------------------------------
; WIFI.CFG Loader (Optional default drive file: HOST=, PORT=, BAUD=, PSK=)
;------------------------------------------------------------------------------
LOAD_WIFI_CFG:
	; Defaults: PORT="7005", BAUD_DIV=1 (115200), HOST="", HAS_PSK=0
	XOR	A
	LD	(CFG_HOST),A
	LD	(CFG_HAS_PSK),A
	LD	A,1
	LD	(CFG_BAUD_DIV),A
	LD	HL,DEF_BAUD_STR
	LD	DE,CFG_BAUD_STR
	LD	BC,7
	LDIR
	LD	HL,DEF_PORT_STR
	LD	DE,CFG_PORT
	LD	BC,5
	LDIR
	; Open WIFI.CFG via BDOS 15
	LD	DE,CFG_FCB
	LD	C,15
	CALL	BDOS
	INC	A
	RET	Z			; Not present -> keep defaults
	; Read up to 2 sectors (256 bytes) into CFG_TEXT_BUF
	LD	DE,CFG_TEXT_BUF
	LD	B,2
LWC_RD_LP:
	PUSH	BC
	PUSH	DE
	LD	C,26			; Set DMA
	CALL	BDOS
	LD	DE,CFG_FCB
	LD	C,20			; Read sequential
	CALL	BDOS
	POP	DE
	POP	BC
	OR	A
	JR	NZ,LWC_RD_DONE
	LD	HL,128
	ADD	HL,DE
	EX	DE,HL
	DJNZ	LWC_RD_LP
LWC_RD_DONE:
	XOR	A
	LD	(DE),A
	; Reset DMA to 0080h and close FCB
	LD	DE,DMA_BUF
	LD	C,26
	CALL	BDOS
	LD	DE,CFG_FCB
	LD	C,16
	CALL	BDOS

	; Parse KEY=VALUE lines in CFG_TEXT_BUF
	LD	HL,CFG_TEXT_BUF
LWC_LINE:
	LD	A,(HL)
	OR	A
	RET	Z
	CP	1AH
	RET	Z
	CP	' '
	JP	Z,LWC_SKIP_CH
	CP	09H
	JP	Z,LWC_SKIP_CH
	CP	0DH
	JP	Z,LWC_SKIP_CH
	CP	0AH
	JP	Z,LWC_SKIP_CH
	CP	'#'
	JP	Z,LWC_NEXT_LINE
	CP	';'
	JP	Z,LWC_NEXT_LINE
	; Read key up to '='
	LD	DE,TOK1_BUF
	LD	B,12
LWC_KEY_LP:
	LD	A,(HL)
	OR	A
	RET	Z
	CP	1AH
	RET	Z
	CP	'='
	JR	Z,LWC_GOT_EQ
	CP	0DH
	JR	Z,LWC_NEXT_LINE
	CP	0AH
	JR	Z,LWC_NEXT_LINE
	CALL	TO_UPPER_A
	LD	(DE),A
	INC	DE
	INC	HL
	DJNZ	LWC_KEY_LP
	JR	LWC_NEXT_LINE
LWC_GOT_EQ:
	XOR	A
	LD	(DE),A
	INC	HL			; Skip '='
	; Dispatch known keys
	PUSH	HL
	LD	HL,TOK1_BUF
	LD	DE,KEY_HOST
	CALL	STR_EQ
	POP	HL
	JR	NZ,LWC_CHK_PORT
	LD	DE,CFG_HOST
	LD	B,47
	CALL	READ_LINE_VAL
	JR	LWC_NEXT_LINE
LWC_CHK_PORT:
	PUSH	HL
	LD	HL,TOK1_BUF
	LD	DE,KEY_PORT
	CALL	STR_EQ
	POP	HL
	JR	NZ,LWC_CHK_BAUD
	LD	DE,CFG_PORT
	LD	B,7
	CALL	READ_LINE_VAL
	JR	LWC_NEXT_LINE
LWC_CHK_BAUD:
	PUSH	HL
	LD	HL,TOK1_BUF
	LD	DE,KEY_BAUD
	CALL	STR_EQ
	POP	HL
	JR	NZ,LWC_CHK_PSK
	LD	DE,ARG1_BUF
	LD	B,10
	CALL	READ_LINE_VAL
	PUSH	HL
	CALL	PARSE_BAUD_DIV
	POP	HL
	JR	LWC_NEXT_LINE
LWC_CHK_PSK:
	PUSH	HL
	LD	HL,TOK1_BUF
	LD	DE,KEY_PSK
	CALL	STR_EQ
	POP	HL
	JR	NZ,LWC_NEXT_LINE
	LD	DE,ARG2_BUF
	LD	B,64
	CALL	READ_LINE_VAL
	PUSH	HL
	CALL	PARSE_PSK_HEX
	POP	HL
LWC_NEXT_LINE:
	LD	A,(HL)
	OR	A
	RET	Z
	CP	1AH
	RET	Z
	INC	HL
	CP	0AH
	JR	NZ,LWC_NEXT_LINE
	JP	LWC_LINE
LWC_SKIP_CH:
	INC	HL
	JP	LWC_LINE

PARSE_BAUD_DIV:
	; Match ARG1_BUF against supported baud rates (9600..921600)
	LD	HL,ARG1_BUF
	LD	DE,STR_B921600
	CALL	STR_EQ
	JR	NZ,PBD_460
	LD	A,BAUD_921600
	JR	PBD_SET
PBD_460:
	LD	HL,ARG1_BUF
	LD	DE,STR_B460800
	CALL	STR_EQ
	JR	NZ,PBD_230
	LD	A,BAUD_460800
	JR	PBD_SET
PBD_230:
	LD	HL,ARG1_BUF
	LD	DE,STR_B230400
	CALL	STR_EQ
	JR	NZ,PBD_115
	LD	A,BAUD_230400
	JR	PBD_SET
PBD_115:
	LD	HL,ARG1_BUF
	LD	DE,DEF_BAUD_STR
	CALL	STR_EQ
	JR	NZ,PBD_57
	LD	A,1
	JR	PBD_SET
PBD_57:
	LD	HL,ARG1_BUF
	LD	DE,STR_B57600
	CALL	STR_EQ
	JR	NZ,PBD_38
	LD	A,2
	JR	PBD_SET
PBD_38:
	LD	HL,ARG1_BUF
	LD	DE,STR_B38400
	CALL	STR_EQ
	JR	NZ,PBD_19
	LD	A,3
	JR	PBD_SET
PBD_19:
	LD	HL,ARG1_BUF
	LD	DE,STR_B19200
	CALL	STR_EQ
	JR	NZ,PBD_96
	LD	A,6
	JR	PBD_SET
PBD_96:
	LD	HL,ARG1_BUF
	LD	DE,STR_B9600
	CALL	STR_EQ
	RET	NZ
	LD	A,12
PBD_SET:
	LD	(CFG_BAUD_DIV),A
	LD	HL,ARG1_BUF
	LD	DE,CFG_BAUD_STR
	JP	COPY_Z_TO_DE

PARSE_PSK_HEX:
	; Parse 64 hex digits from ARG2_BUF -> 32 bytes in CFG_PSK_BIN
	LD	HL,ARG2_BUF
	LD	DE,CFG_PSK_BIN
	LD	B,32
PPH_LP:
	LD	A,(HL)
	CALL	HEX_NIB
	RET	C
	ADD	A,A
	ADD	A,A
	ADD	A,A
	ADD	A,A
	LD	C,A
	INC	HL
	LD	A,(HL)
	CALL	HEX_NIB
	RET	C
	OR	C
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	PPH_LP
	LD	A,1
	LD	(CFG_HAS_PSK),A
	RET

HEX_NIB:
	CALL	TO_UPPER_A
	CP	'0'
	RET	C
	CP	'9'+1
	JR	C,HN_DIG
	CP	'A'
	RET	C
	CP	'F'+1
	CCF
	RET	C
	SUB	'A'-10
	OR	A
	RET
HN_DIG:
	SUB	'0'
	OR	A
	RET

;------------------------------------------------------------------------------
; Utility, Console & Entropy Helpers
;------------------------------------------------------------------------------
SEED_ENTROPY:
	LD	HL,CMD_LINE
	LD	B,32
SE_CMD_LP:
	LD	A,(HL)
	INC	HL
	CALL	CRYPTO_ENTROPY_MIX
	DJNZ	SE_CMD_LP
	LD	A,(0006H)
	CALL	CRYPTO_ENTROPY_MIX
	LD	A,(0007H)
	CALL	CRYPTO_ENTROPY_MIX
	LD	A,R
	JP	CRYPTO_ENTROPY_MIX

NW_CHECK_ABORT:
	LD	E,0FFH
	LD	C,6
	CALL	BDOS
	CP	1BH
	JR	Z,NCA_ABT
	CP	03H
	JR	Z,NCA_ABT
	OR	A
	RET
NCA_ABT:
	SCF
	RET

PRINT_Z:
	LD	A,(DE)
	OR	A
	RET	Z
	PUSH	DE
	CALL	PUT_CHAR
	POP	DE
	INC	DE
	JR	PRINT_Z

PRINT_CRLF:
	LD	A,0DH
	CALL	PUT_CHAR
	LD	A,0AH
PUT_CHAR:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	E,A
	LD	C,2
	CALL	BDOS
	POP	HL
	POP	DE
	POP	BC
	RET

SKIP_SPACES:
	LD	A,(HL)
	CP	' '
	JR	Z,SS_NEXT
	CP	09H
	RET	NZ
SS_NEXT:
	INC	HL
	JR	SKIP_SPACES

TO_UPPER_A:
	CP	'a'
	RET	C
	CP	'z'+1
	RET	NC
	SUB	20H
	RET

READ_TOKEN_UP:
	LD	A,(HL)
	OR	A
	JR	Z,RTU_END
	CP	' '
	JR	Z,RTU_END
	CP	09H
	JR	Z,RTU_END
	CALL	TO_UPPER_A
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	READ_TOKEN_UP
RTU_END:
	XOR	A
	LD	(DE),A
	RET

READ_TOKEN_RAW:
	LD	A,(HL)
	OR	A
	JR	Z,RTR_END
	CP	' '
	JR	Z,RTR_END
	CP	09H
	JR	Z,RTR_END
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	READ_TOKEN_RAW
RTR_END:
	XOR	A
	LD	(DE),A
	RET

READ_LINE_VAL:
	LD	A,(HL)
	OR	A
	JR	Z,RLV_END
	CP	1AH
	JR	Z,RLV_END
	CP	0DH
	JR	Z,RLV_END
	CP	0AH
	JR	Z,RLV_END
	CP	' '
	JR	Z,RLV_END
	LD	(DE),A
	INC	HL
	INC	DE
	DJNZ	READ_LINE_VAL
RLV_END:
	XOR	A
	LD	(DE),A
	RET

COPY_Z_TO_DE:
	LD	A,(HL)
	OR	A
	JR	Z,CZD_END
	LD	(DE),A
	INC	HL
	INC	DE
	JR	COPY_Z_TO_DE
CZD_END:
	XOR	A
	LD	(DE),A
	RET

STR_EQ:
	LD	A,(DE)
	CP	(HL)
	RET	NZ
	OR	A
	RET	Z
	INC	HL
	INC	DE
	JR	STR_EQ

; FIND_SUBSTR: Check if null-terminated DE occurs in null-terminated HL (Z=1)
FIND_SUBSTR:
	LD	A,(HL)
	OR	A
	JR	Z,FS_NO
	PUSH	HL
	PUSH	DE
FS_CMP:
	LD	A,(DE)
	OR	A
	JR	Z,FS_YES
	CP	(HL)
	JR	NZ,FS_NEXT
	INC	HL
	INC	DE
	JR	FS_CMP
FS_NEXT:
	POP	DE
	POP	HL
	INC	HL
	JR	FIND_SUBSTR
FS_YES:
	POP	DE
	POP	HL
	XOR	A
	RET
FS_NO:
	LD	A,1
	OR	A
	RET

;------------------------------------------------------------------------------
; Include Next ESP-01 UART + CP/NET-SEC v2.0 Crypto Library
;------------------------------------------------------------------------------
	INCLUDE	"tools/next_wifi/next_uart.inc"
	INCLUDE	"tools/cpnet_crypto/cpnet_crypto.inc"

;------------------------------------------------------------------------------
; Static Data & Strings
;------------------------------------------------------------------------------
CFG_SERVER_ID:	DB	00H
CFG_CLIENT_ID:	DB	0FFH
CFG_TIMEOUT_S:	DB	4
CFG_BAUD_DIV:	DB	1
ESP_OLD_BAUD:	DB	1
CFG_HAS_PSK:	DB	0
SESS_ID:	DB	0
SEC_CACHE_FLAGS: DB	0
SAVED_SP:	DW	0
CMD_REST_PTR:	DW	0

CFG_FCB:
	DB	0,"WIFI    CFG",0,0,0,0
	DS	20,0

DEF_PORT_STR:	DB	"7005",0
DEF_BAUD_STR:	DB	"115200",0
KW_CONNECT:	DB	"CONNECT",0
KW_STATUS:	DB	"STATUS",0
KW_CLOSE:	DB	"CLOSE",0
KW_PROBE:	DB	"PROBE",0
KW_JOIN:	DB	"JOIN",0
KEY_HOST:	DB	"HOST",0
KEY_PORT:	DB	"PORT",0
KEY_BAUD:	DB	"BAUD",0
KEY_PSK:	DB	"PSK",0
STR_B921600:	DB	"921600",0
STR_B460800:	DB	"460800",0
STR_B230400:	DB	"230400",0
STR_B57600:	DB	"57600",0
STR_B38400:	DB	"38400",0
STR_B19200:	DB	"19200",0
STR_B9600:	DB	"9600",0
ESP_SCAN_BAUDS:	DB	1, BAUD_460800, BAUD_230400, BAUD_921600, 0

AT_CMD_AT:	DB	"AT",13,10,0
AT_CMD_ATE0:	DB	"ATE0",13,10,0
AT_CMD_GMR:	DB	"AT+GMR",13,10,0
AT_CMD_CIFSR:	DB	"AT+CIFSR",13,10,0
AT_CMD_CWMODE1:	DB	"AT+CWMODE=1",13,10,0
AT_CMD_CIPMUX0:	DB	"AT+CIPMUX=0",13,10,0
AT_CMD_CIPMODE1: DB	"AT+CIPMODE=1",13,10,0
AT_CMD_CIPMODE0: DB	"AT+CIPMODE=0",13,10,0
AT_CMD_CIPSEND:	DB	"AT+CIPSEND",13,10,0
AT_CMD_CIPCLOSE: DB	"AT+CIPCLOSE",13,10,0
AT_CMD_UART115:	DB	"AT+UART_CUR=115200,8,1,0,0",13,10,0
AT_PFX_UART:	DB	"AT+UART_CUR=",0
AT_SFX_UART:	DB	",8,1,0,0",13,10,0
AT_CMD_PLUS3:	DB	"+++",0
AT_PFX_CWJAP:	DB	"AT+CWJAP=",22H,0
AT_MID_QUOTE:	DB	22H,",",22H,0
AT_SFX_CRLF:	DB	22H,13,10,0
AT_PFX_START:	DB	"AT+CIPSTART=",22H,"TCP",22H,",",22H,0
AT_MID_PORT:	DB	22H,",",0
AT_CRLF_ONLY:	DB	13,10,0
STR_AT_OK:	DB	"OK",13,10,0
STR_AT_ERR:	DB	"ERROR",0
STR_AT_FAIL:	DB	"FAIL",0

MSG_USAGE:
	DB	"NEXTWIFI v1.1 - NextCPM Encrypted CP/NET-SEC v2.0 WiFi",13,10
	DB	"Usage:",13,10
	DB	"  NEXTWIFI PROBE                     Check ESP-01 & IP",13,10
	DB	"  NEXTWIFI JOIN <ssid> <pass>        Join WiFi AP",13,10
	DB	"  NEXTWIFI CONNECT [host [pt [bd]]]  Open tunnel",13,10
	DB	"  NEXTWIFI STATUS                    Verify active link",13,10
	DB	"  NEXTWIFI CLOSE                     Wipe keys & close",13,10
	DB	"WIFI.CFG: HOST=, PORT=7005, BAUD=9600..921600, PSK=",13,10,0
MSG_PROBING:	DB	"[*] Probing ZX Spectrum Next ESP-01 UART...",13,10,0
MSG_ERR_ESP:	DB	"[-] ESP-01 did not respond to AT.",13,10,0
MSG_SW_BAUD:	DB	"[*] Switching ESP-01 UART to ",0
MSG_AT_BAUD:	DB	" @ ",0
MSG_BPS_END:	DB	" bps...",13,10,0
MSG_BAUD_FB:	DB	"[!] ESP rejected AT+UART_CUR; using 115200.",13,10,0
MSG_BAUD_ERR:	DB	"[-] UART lock failed at requested baud.",13,10,0
MSG_JOINING:	DB	"[*] Associating ESP-01 to WiFi AP...",13,10,0
MSG_JOIN_OK:	DB	"[+] WiFi association succeeded.",13,10,0
MSG_JOIN_FAIL:	DB	"[-] WiFi association failed.",13,10,0
MSG_JOIN_USE:	DB	"Usage: NEXTWIFI JOIN <ssid> <password>",13,10,0
MSG_NO_HOST:	DB	"[-] Specify host or set HOST= in WIFI.CFG.",13,10,0
MSG_DIALING:	DB	"[*] Dialing TCP ",0
MSG_ERR_TCP:	DB	"[-] TCP connection failed (check server/IP).",13,10,0
MSG_ERR_MODE:	DB	"[-] Failed to enter ESP passthrough mode.",13,10,0
MSG_SECURING:	DB	"[*] Securing link (X25519 + ChaCha20 + HMAC)...",13,10,0
MSG_ERR_KEYEX:	DB	"[-] CP/NET-SEC v2.0 handshake failed.",13,10,0
MSG_HOST_ID:	DB	"[+] Host ID : ",0
MSG_SEC_OK:	DB	"[+] Encrypted WiFi tunnel ready (CP/NET-SEC v2.0)",0
MSG_PSK_TAG:	DB	" [PSK]",0
MSG_NO_SES:	DB	"[-] No active encrypted WiFi session.",13,10,0
MSG_STAT_HDR:	DB	"[*] Active session Host ID: ",0
MSG_LINK_UP:	DB	"[+] Encrypted ping OK (tunnel live).",13,10,0
MSG_LINK_DOWN:	DB	"[-] Encrypted ping failed (re-run CONNECT).",13,10,0
MSG_CLOSING:	DB	"[*] Wiping keys and closing TCP tunnel...",13,10,0
MSG_CLOSED:	DB	"[+] Tunnel closed cleanly.",13,10,0

;------------------------------------------------------------------------------
; Runtime BSS (Not emitted to disk)
;------------------------------------------------------------------------------
BSS_BASE:
CMD_LINE	EQU	BSS_BASE		; 128B
TOK1_BUF	EQU	CMD_LINE + 128		; 16B
ARG1_BUF	EQU	TOK1_BUF + 16		; 64B
ARG2_BUF	EQU	ARG1_BUF + 64		; 80B
CFG_HOST	EQU	ARG2_BUF + 80		; 48B
CFG_PORT	EQU	CFG_HOST + 48		; 8B
CFG_BAUD_STR	EQU	CFG_PORT + 8		; 12B
CFG_PSK_BIN	EQU	CFG_BAUD_STR + 12	; 32B
AUTH_TOKEN	EQU	CFG_PSK_BIN + 32	; 8B
AT_WORK_BUF	EQU	AUTH_TOKEN + 8		; 160B
AT_RESP_BUF	EQU	AT_WORK_BUF + 160	; 256B
CFG_TEXT_BUF	EQU	AT_RESP_BUF + 256	; 260B
PKT_TX_BUF	EQU	CFG_TEXT_BUF + 260	; 260B
PKT_RX_BUF	EQU	PKT_TX_BUF + 260	; 260B
CRYPTO_BSS	EQU	PKT_RX_BUF + 260
STACK_BOT	EQU	CRYPTO_BSS + CRYPTO_BSS_SIZE
LOCAL_STACK	EQU	STACK_BOT + 512
BSS_END		EQU	LOCAL_STACK
