; sec_hal_tramp.asm - SECZ80 Plugin Host API Table & Far-RAM Trampolines
; Placed last on the link line so all trampolines reside in Upper Common RAM.
	.SECTION	CODE

	.PUBLIC	_G_g_plugin_host_api
	.PUBLIC	_G_g_host_api_cols
	.PUBLIC	_G_g_host_api_context
	.PUBLIC	_G_g_host_api_rows
	.PUBLIC	_G_g_host_api_mgr_slot
	.PUBLIC	_tramp_far_bdos
	.PUBLIC	_G_tramp_far_bdos
	.PUBLIC	_tramp_save_plugin_ui
	.PUBLIC	_G_tramp_save_plugin_ui
	.PUBLIC	_tramp_vfs_exec
	.PUBLIC	_G_tramp_vfs_exec
	.PUBLIC	_G_g_cpm_work_fcb
	.PUBLIC	_G_g_far_save_fcb
	.PUBLIC	_G_g_cpm_dma_buf
	.PUBLIC	_G_g_cpm_fcb
	.PUBLIC	_hal_far_exec_call

	.EXTERN	_G_g_active_line_buf
	.EXTERN	_G_g_active_line_len
	.EXTERN	_G_g_cur_doc_row
	.EXTERN	_G_g_doc_total_lines
	.EXTERN	_G_g_cur_col
	.EXTERN	_G_g_block_mode
	.EXTERN	_G_g_norm_start_row
	.EXTERN	_G_g_norm_end_row
	.EXTERN	_G_g_config
	.EXTERN	_G_g_plugin_registry
	.EXTERN	_G_g_scratch_line_buf
	.EXTERN	_G_g_doc_is_fat
	.EXTERN	_G_g_doc_fat_unit
	.EXTERN	_G_g_doc_fat_path
	.EXTERN	_G_g_plugin_is_far_exec
	.EXTERN	_G_g_cpm_user_bank
	.EXTERN	_G_g_plugin_far_bank
	.EXTERN	_G_g_tramp_hl_arg
	.EXTERN	_G_g_tramp_de_arg
	.EXTERN	_G_g_tramp_bc_arg
	.EXTERN	_G_g_tramp_a_arg
	.EXTERN	_G_g_far_entry_addr
	.EXTERN	_G_g_far_de_arg
	.EXTERN	_G_g_far_ret_a
	.EXTERN	_G_g_far_ret_c
	.EXTERN	_G_g_far_ret_carry
	.EXTERN	_host_c_checkout_line
	.EXTERN	_host_c_commit_line
	.EXTERN	_host_c_putc
	.EXTERN	_host_c_getkey
	.EXTERN	_host_c_check_key
	.EXTERN	_host_c_set_status_msg
	.EXTERN	_host_c_clear_document
	.EXTERN	_host_c_locate_rc
	.EXTERN	_host_c_load_plugin
	.EXTERN	_host_c_unload_slot
	.EXTERN	_host_c_redraw_base
	.EXTERN	_host_c_open_plugin_ui
	.EXTERN	_host_c_cfg_open
	.EXTERN	_host_c_cfg_rw_sec
	.EXTERN	_host_c_cfg_close
	.EXTERN	_render_status_bar
	.EXTERN	_hal_console_hide_cursor
	.EXTERN	_hal_console_show_cursor
	.EXTERN	_host_c_save_plugin_ui
	.EXTERN	_host_c_compare_plugin_ui
	.EXTERN	_host_c_save_active_file
	.EXTERN	_host_c_open_file_target

_G_g_cpm_dma_buf	EQU	0080H
_G_g_cpm_fcb		EQU	005CH

_G_g_cpm_work_fcb:
_G_g_far_save_fcb:
	DB	0
	DB	"OUTPUT  TXT"
	DS	24, 0

_G_g_plugin_host_api:
	DB	'S', 'E'
	DW	0140H
	DW	_G_g_active_line_buf
	DW	_G_g_active_line_len
	DW	_G_g_cur_doc_row
	DW	_G_g_doc_total_lines
	DW	_G_g_cur_col
_G_g_host_api_cols:
	DB	80
_G_g_host_api_context:
	DB	0
_G_g_host_api_rows:
	DB	24
_G_g_host_api_mgr_slot:
	DB	0FFH
	JP	_tramp_checkout_line
	JP	_tramp_commit_line
	JP	_tramp_putc
	JP	_tramp_print_str
	JP	_tramp_get_key
	JP	_tramp_set_status_msg
	DW	_G_g_block_mode
	DW	_G_g_norm_start_row
	DW	_G_g_norm_end_row
	DW	_G_g_config + 3
	DW	_G_g_plugin_registry
	JP	_tramp_check_key
	JP	_tramp_clear_document
	JP	_tramp_locate_rc
	JP	_tramp_load_plugin
	JP	_tramp_unload_slot
	JP	_tramp_redraw_base
	JP	_tramp_open_plugin_ui
	JP	_tramp_save_plugin_cfg
	JP	_tramp_load_plugin_cfg
	JP	_tramp_render_status_bar
	JP	_tramp_hide_cursor
	JP	_tramp_show_cursor
	DS	7, 0
	DW	_G_g_cpm_work_fcb
	JP	_tramp_far_bdos
	DW	_G_g_scratch_line_buf
	DW	_G_g_far_save_fcb
	JP	_tramp_save_plugin_ui
	JP	_tramp_vfs_exec
	DW	_G_g_doc_is_fat
	DW	_G_g_doc_fat_unit
	DW	_G_g_doc_fat_path
	JP	_tramp_compare_plugin_ui
	JP	_tramp_save_active_file
	JP	_tramp_hbios
	JP	_tramp_open_file_target

_tramp_enter_user_bank:
	LD	A, (_G_g_plugin_is_far_exec)
	OR	A
	RET	Z
	LD	A, (_G_g_cpm_user_bank)
	CALL	0FFF3H
	EI
	RET

_tramp_exit_user_bank:
	LD	A, (_G_g_plugin_is_far_exec)
	OR	A
	RET	Z
	DI
	LD	A, (_G_g_plugin_far_bank)
	CALL	0FFF3H
	RET

_tramp_call_hl:
	JP	(HL)

_tramp_common_void:
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	PUSH	IX
	PUSH	IY
	CALL	_tramp_enter_user_bank
	CALL	_tramp_call_hl
	CALL	_tramp_exit_user_bank
	POP	IY
	POP	IX
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

_tramp_common_int:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	PUSH	IX
	PUSH	IY
	CALL	_tramp_enter_user_bank
	CALL	_tramp_call_hl
	LD	A, H
	LD	C, L
	PUSH	AF
	PUSH	BC
	CALL	_tramp_exit_user_bank
	POP	BC
	POP	AF
	BIT	7, A
	JR	NZ, tci_err
	LD	A, C
	OR	A
	JR	tci_ret
tci_err:
	SCF
tci_ret:
	POP	IY
	POP	IX
	POP	HL
	POP	DE
	POP	BC
	RET

_tramp_checkout_line:
	PUSH	AF
	PUSH	DE
	PUSH	HL
	PUSH	IX
	PUSH	IY
	LD	(_G_g_tramp_hl_arg), HL
	CALL	_tramp_enter_user_bank
	CALL	_host_c_checkout_line
	LD	B, H
	LD	C, L
	CALL	_tramp_exit_user_bank
	POP	IY
	POP	IX
	POP	HL
	POP	DE
	POP	AF
	RET

_tramp_commit_line:
	LD	(_G_g_tramp_hl_arg), HL
	LD	(_G_g_tramp_de_arg), DE
	LD	(_G_g_tramp_bc_arg), BC
	LD	HL, _host_c_commit_line
	JR	_tramp_common_int

_tramp_putc:
	LD	(_G_g_tramp_a_arg), A
	PUSH	HL
	LD	HL, _host_c_putc
	JR	_tramp_common_void_pop_hl

_tramp_common_void_pop_hl:
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	IX
	PUSH	IY
	CALL	_tramp_enter_user_bank
	CALL	_tramp_call_hl
	CALL	_tramp_exit_user_bank
	POP	IY
	POP	IX
	POP	DE
	POP	BC
	POP	AF
	POP	HL
	RET

_tramp_print_str:
	PUSH	AF
	PUSH	BC
	PUSH	DE
	PUSH	HL
	EX	DE, HL
tps_loop:
	LD	A, (HL)
	OR	A
	JR	Z, tps_done
	CP	'$'
	JR	Z, tps_done
	PUSH	HL
	CALL	_tramp_putc
	POP	HL
	INC	HL
	JR	tps_loop
tps_done:
	POP	HL
	POP	DE
	POP	BC
	POP	AF
	RET

_tramp_get_key:
	PUSH	BC
	LD	HL, _host_c_getkey
	CALL	_tramp_common_int
	POP	BC
	RET

_tramp_check_key:
	PUSH	BC
	LD	HL, _host_c_check_key
	CALL	_tramp_common_int
	OR	A
	POP	BC
	RET

_tramp_copy_de_str:
	LD	HL, _G_g_scratch_line_buf + 88
	LD	B, 62
tcds_loop:
	LD	A, (DE)
	OR	A
	JR	Z, tcds_done
	CP	'$'
	JR	Z, tcds_done
	LD	(HL), A
	INC	DE
	INC	HL
	DJNZ	tcds_loop
tcds_done:
	XOR	A
	LD	(HL), A
	RET

_tramp_set_status_msg:
	PUSH	AF
	LD	A, D
	OR	E
	JR	Z, tssm_skip
	POP	AF
	PUSH	HL
	PUSH	DE
	PUSH	BC
	PUSH	AF
	CALL	_tramp_copy_de_str
	POP	AF
	POP	BC
	POP	DE
	LD	HL, _host_c_set_status_msg
	JP	_tramp_common_void_pop_hl
tssm_skip:
	POP	AF
	RET

_tramp_clear_document:
	PUSH	HL
	LD	HL, _host_c_clear_document
	JP	_tramp_common_void_pop_hl

_tramp_locate_rc:
	LD	(_G_g_tramp_hl_arg), HL
	PUSH	HL
	LD	HL, _host_c_locate_rc
	JP	_tramp_common_void_pop_hl

_tramp_load_plugin:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	CALL	_tramp_copy_de_str
	POP	HL
	POP	DE
	POP	BC
	LD	HL, _host_c_load_plugin
	JP	_tramp_common_int

_tramp_unload_slot:
	LD	(_G_g_tramp_a_arg), A
	PUSH	HL
	LD	HL, _host_c_unload_slot
	JP	_tramp_common_void_pop_hl

_tramp_redraw_base:
	LD	(_G_g_tramp_a_arg), A
	PUSH	HL
	LD	HL, _host_c_redraw_base
	JP	_tramp_common_void_pop_hl

_tramp_open_plugin_ui:
	LD	HL, _host_c_open_plugin_ui
	JP	_tramp_common_int

_tramp_cfg_call:
	LD	(_G_g_tramp_a_arg), A
	JP	_tramp_common_int

_tramp_cfg_close_ok:
	LD	HL, _host_c_cfg_close
	CALL	_tramp_common_void
	OR	A
	JR	_tramp_cfg_ret
_tramp_cfg_close_err:
	LD	HL, _host_c_cfg_close
	CALL	_tramp_common_void
	SCF
_tramp_cfg_ret:
	POP	HL
	POP	DE
	POP	BC
	RET

_tramp_save_plugin_cfg:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	LD	A, 1
	LD	HL, _host_c_cfg_open
	CALL	_tramp_cfg_call
	JR	C, _tramp_cfg_ret
	LD	H, D
	LD	L, E
	LD	B, 4
tspc_loop:
	PUSH	BC
	LD	DE, _G_g_scratch_line_buf
	LD	BC, 128
	LDIR
	PUSH	HL
	LD	A, 21
	LD	HL, _host_c_cfg_rw_sec
	CALL	_tramp_cfg_call
	POP	HL
	POP	BC
	JR	C, _tramp_cfg_close_err
	DJNZ	tspc_loop
	JR	_tramp_cfg_close_ok

_tramp_load_plugin_cfg:
	PUSH	BC
	PUSH	DE
	PUSH	HL
	XOR	A
	LD	HL, _host_c_cfg_open
	CALL	_tramp_cfg_call
	JR	C, _tramp_cfg_ret
	PUSH	DE
	LD	H, D
	LD	L, E
	LD	(HL), 1AH
	INC	DE
	LD	BC, 511
	LDIR
	POP	DE
	LD	BC, 0400H
tlpc_loop:
	PUSH	BC
	PUSH	DE
	LD	A, 20
	LD	HL, _host_c_cfg_rw_sec
	CALL	_tramp_cfg_call
	POP	DE
	POP	BC
	JR	C, tlpc_eof
	PUSH	BC
	LD	HL, _G_g_scratch_line_buf
	LD	BC, 128
	LDIR
	POP	BC
	INC	C
	DJNZ	tlpc_loop
	JR	_tramp_cfg_close_ok
tlpc_eof:
	LD	A, C
	OR	A
	JR	NZ, _tramp_cfg_close_ok
	JR	_tramp_cfg_close_err

_tramp_render_status_bar:
	PUSH	HL
	LD	HL, _render_status_bar
	JP	_tramp_common_void_pop_hl

_tramp_hide_cursor:
	PUSH	HL
	LD	HL, _hal_console_hide_cursor
	JP	_tramp_common_void_pop_hl

_tramp_show_cursor:
	PUSH	HL
	LD	HL, _hal_console_show_cursor
	JP	_tramp_common_void_pop_hl

_G_tramp_save_plugin_ui:
_tramp_save_plugin_ui:
	LD	HL, _host_c_save_plugin_ui
	JP	_tramp_common_int

_tramp_compare_plugin_ui:
	LD	HL, _host_c_compare_plugin_ui
	JP	_tramp_common_int

_tramp_save_active_file:
	LD	HL, _host_c_save_active_file
	JP	_tramp_common_int

_tramp_hbios:
	PUSH	AF
	CALL	_tramp_enter_user_bank
	POP	AF
	CALL	0FFF0H
	PUSH	AF
	CALL	_tramp_exit_user_bank
	POP	AF
	RET

_tramp_open_file_target:
	LD	HL, _host_c_open_file_target
	JP	_tramp_common_int

_G_tramp_vfs_exec:
_tramp_vfs_exec:
	SCF
	RET

_G_tramp_far_bdos:
_tramp_far_bdos:
	PUSH	BC
	PUSH	DE
	PUSH	IX
	PUSH	IY
	PUSH	BC
	PUSH	DE
	CALL	_tramp_enter_user_bank
	POP	DE
	POP	BC
	CALL	0005H
	PUSH	AF
	PUSH	HL
	CALL	_tramp_exit_user_bank
	POP	HL
	POP	AF
	POP	IY
	POP	IX
	POP	DE
	POP	BC
	RET

_hal_far_exec_call:
	PUSH	IX
	PUSH	IY
	LD	A, (_G_g_plugin_far_bank)
	PUSH	AF
	LD	A, (_G_g_plugin_is_far_exec)
	PUSH	AF
	LD	A, 1
	LD	(_G_g_plugin_is_far_exec), A
	LD	HL, (_G_g_far_entry_addr)
	PUSH	HL
	POP	IX
	LD	IY, _G_g_plugin_host_api
	LD	DE, (_G_g_far_de_arg)
	LD	A, (_G_g_plugin_far_bank)
	DI
	CALL	0FFF9H
	EI
	LD	(_G_g_far_ret_a), A
	LD	A, C
	LD	(_G_g_far_ret_c), A
	LD	A, 0
	JR	NC, hfec_no_cy
	INC	A
hfec_no_cy:
	LD	(_G_g_far_ret_carry), A
	POP	AF
	LD	(_G_g_plugin_is_far_exec), A
	POP	AF
	LD	(_G_g_plugin_far_bank), A
	POP	IY
	POP	IX
	RET
