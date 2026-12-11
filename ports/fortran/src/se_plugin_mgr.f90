! se_plugin_mgr.f90 - Dynamic .so plugin loader, Host API, and Manager UI
! Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.
module se_plugin_mgr
  use iso_c_binding
  use se_constants
  use se_c_posix
  use se_config
  use se_hal
  use se_buffer
  use se_fileio
  use se_block
  use se_beautify
  use se_ui_modal
  use se_ui_render
  use se_ui_browser
  implicit none
  public

  ! ABI identification constants
  integer(c_int32_t), parameter :: SE_PLUGIN_MAGIC       = &
    int(z'4C504553', c_int32_t)
  integer(c_int16_t), parameter :: SE_PLUGIN_ABI_VERSION = &
    int(z'0117', c_int16_t)

  ! Capability bitflags
  integer(c_int16_t), parameter :: SE_CAP_DOC_MUTATE     = &
    int(z'0004', c_int16_t)
  integer(c_int16_t), parameter :: SE_CAP_MODAL_UI       = &
    int(z'0008', c_int16_t)
  integer(c_int16_t), parameter :: SE_CAP_HAS_ABOUT      = &
    int(z'0010', c_int16_t)
  integer(c_int16_t), parameter :: SE_CAP_HAS_CONFIG     = &
    int(z'0020', c_int16_t)
  integer(c_int16_t), parameter :: SE_CAP_HAS_VFS        = &
    int(z'0100', c_int16_t)

  ! Return codes
  integer(c_int), parameter :: SE_PLUGIN_OK       = 0_c_int
  integer(c_int), parameter :: SE_PLUGIN_LINE_MOD = 1_c_int
  integer(c_int), parameter :: SE_PLUGIN_DOC_MOD  = 2_c_int
  integer(c_int), parameter :: SE_PLUGIN_ERR      = -1_c_int

  ! Host API dispatch table
  type, bind(C) :: se_host_api_t
    integer(c_int32_t) :: struct_size
    integer(c_int16_t) :: abi_version
    integer(c_int16_t) :: reserved

    type(c_funptr) :: fetch_line
    type(c_funptr) :: store_line
    type(c_funptr) :: insert_line
    type(c_funptr) :: delete_line
    type(c_funptr) :: clear_document
    type(c_funptr) :: get_total_lines

    type(c_ptr) :: active_line_buf
    type(c_ptr) :: active_line_len
    type(c_ptr) :: cur_doc_row
    type(c_ptr) :: cur_col
    type(c_ptr) :: doc_modified

    type(c_funptr) :: get_cursor
    type(c_funptr) :: set_cursor
    type(c_funptr) :: get_geometry

    type(c_funptr) :: putc
    type(c_funptr) :: print_str
    type(c_funptr) :: get_key
    type(c_funptr) :: check_key
    type(c_funptr) :: locate
    type(c_funptr) :: hide_cursor
    type(c_funptr) :: show_cursor

    type(c_funptr) :: set_status_msg
    type(c_funptr) :: redraw_screen
    type(c_funptr) :: render_status_bar
    type(c_funptr) :: modal_alert
    type(c_funptr) :: modal_confirm

    type(c_funptr) :: get_block_bounds
    type(c_funptr) :: get_doc_filename
    type(c_funptr) :: save_file_dialog
  end type se_host_api_t

  ! Plugin descriptor record
  type, bind(C) :: se_plugin_desc_t
    integer(c_int32_t) :: magic
    integer(c_int16_t) :: abi_version
    integer(c_int16_t) :: capabilities
    character(kind=c_char) :: name(16)
    character(kind=c_char) :: description(48)
    type(c_funptr) :: execute
    type(c_funptr) :: about
    type(c_funptr) :: config
    type(c_funptr) :: vfs_dispatch
  end type se_plugin_desc_t

  ! Internal plugin slot state
  type :: PluginSlot
    logical :: active = .false.
    logical :: is_builtin = .false.
    type(c_ptr) :: dl_handle = c_null_ptr
    type(c_ptr) :: desc_ptr = c_null_ptr
    character(len=256) :: so_path = ""
    character(len=16) :: name = ""
    character(len=16) :: version = "--"
    character(len=48) :: description = ""
    integer(c_int16_t) :: capabilities = 0_c_int16_t
    integer(c_int64_t) :: file_size = 0_c_int64_t
  end type PluginSlot

  abstract interface
    function se_plugin_get_desc_fn() bind(C)
      import :: c_ptr
      type(c_ptr) :: se_plugin_get_desc_fn
    end function se_plugin_get_desc_fn

    function se_plugin_exec_fn(host, arg) bind(C)
      import :: c_ptr, c_int
      type(c_ptr), value :: host
      type(c_ptr), value :: arg
      integer(c_int) :: se_plugin_exec_fn
    end function se_plugin_exec_fn
  end interface

  integer, parameter :: PLUGIN_MAX_SLOTS = 16
  type(PluginSlot), save :: gSlots(0:PLUGIN_MAX_SLOTS - 1)
  character(len=256), save :: gPluginSearchPath = "plugins:./plugins:."
  logical, save :: gPluginAutoProbe = .false.
  type(se_host_api_t), target, save :: gHostApi

  character(kind=c_char), target, save :: hostActiveLineBuf(maxLineChars + 16)
  integer(c_int16_t), target, save :: hostActiveLineLen = 0_c_int16_t
  integer(c_int16_t), target, save :: hostCurDocRow = 0_c_int16_t
  integer(c_int16_t), target, save :: hostCurCol = 0_c_int16_t
  integer(c_int8_t), target, save :: hostDocModified = 0_c_int8_t
  character(kind=c_char), target, save :: hostDocFilename(maxFilenameLen + 1)

contains

  function cPtrToString(cptr, maxL) result(s)
    type(c_ptr), intent(in) :: cptr
    integer, intent(in) :: maxL
    character(len=maxL) :: s
    character(kind=c_char), pointer :: arr(:)
    integer :: i, l
    s = ""
    if (.not. c_associated(cptr)) return
    call c_f_pointer(cptr, arr, [maxL])
    l = 0
    do i = 1, maxL
      if (arr(i) == c_null_char) exit
      l = l + 1
      s(l:l) = arr(i)
    end do
  end function cPtrToString

  function hostFetchLine(row, dest, max_len) bind(C) result(res)
    integer(c_int16_t), value :: row
    type(c_ptr), value :: dest
    integer(c_size_t), value :: max_len
    integer(c_int16_t) :: res
    character(len=:), allocatable :: lineText
    character(kind=c_char), pointer :: dest_arr(:)
    integer :: r, l, copy_len, i

    res = 0_c_int16_t
    if (.not. c_associated(dest) .or. max_len <= 0_c_size_t) return

    r = int(row)
    if (r < 0 .or. r >= getTotalLines()) then
      call c_f_pointer(dest, dest_arr, [1])
      dest_arr(1) = c_null_char
      return
    end if

    call getLineText(r, lineText)
    l = len(lineText)
    call c_f_pointer(dest, dest_arr, [max_len])
    copy_len = min(int(max_len - 1, c_size_t), l)
    do i = 1, copy_len
      dest_arr(i) = lineText(i:i)
    end do
    dest_arr(copy_len + 1) = c_null_char
    res = int(copy_len, c_int16_t)
  end function hostFetchLine

  function hostStoreLine(row, src) bind(C) result(res)
    integer(c_int16_t), value :: row
    type(c_ptr), value :: src
    integer(c_int) :: res
    character(len=maxLineChars) :: s
    integer :: r, l, i
    character(kind=c_char), pointer :: src_arr(:)

    r = int(row)
    if (r < 0 .or. r >= getTotalLines()) then
      res = -1_c_int
      return
    end if

    call packLine(curRow)
    s = ""
    if (c_associated(src)) then
      call c_f_pointer(src, src_arr, [maxLineChars])
      l = 0
      do i = 1, maxLineChars
        if (src_arr(i) == c_null_char) exit
        l = l + 1
        s(l:l) = src_arr(i)
      end do
    end if

    call setLineText(r, trim(s))
    fileModified = 1
    hostDocModified = 1_c_int8_t
    if (r == curRow) then
      call unpackLine(curRow)
      hostActiveLineLen = int(min(activeLineLen, maxLineChars), c_int16_t)
      do i = 1, hostActiveLineLen
        hostActiveLineBuf(i) = activeLineBuf(i:i)
      end do
      hostActiveLineBuf(hostActiveLineLen + 1) = c_null_char
    end if
    res = 0_c_int
  end function hostStoreLine

  function hostInsertLine(row, src) bind(C) result(res)
    integer(c_int16_t), value :: row
    type(c_ptr), value :: src
    integer(c_int) :: res
    character(len=maxLineChars) :: s
    integer :: r, l, i, dummy
    character(kind=c_char), pointer :: src_arr(:)

    r = int(row)
    if (r < 0 .or. r > getTotalLines()) then
      res = -1_c_int
      return
    end if

    call packLine(curRow)
    s = ""
    if (c_associated(src)) then
      call c_f_pointer(src, src_arr, [maxLineChars])
      l = 0
      do i = 1, maxLineChars
        if (src_arr(i) == c_null_char) exit
        l = l + 1
        s(l:l) = src_arr(i)
      end do
    end if

    dummy = insertLineAt(r, trim(s))
    fileModified = 1
    hostDocModified = 1_c_int8_t
    if (curRow >= r) then
      curRow = curRow + 1
      hostCurDocRow = int(curRow, c_int16_t)
    end if
    res = 0_c_int
  end function hostInsertLine

  function hostDeleteLine(row) bind(C) result(res)
    integer(c_int16_t), value :: row
    integer(c_int) :: res
    integer :: r, dummy

    r = int(row)
    if (r < 0 .or. r >= getTotalLines()) then
      res = -1_c_int
      return
    end if

    call packLine(curRow)
    dummy = deleteLineAt(r)
    fileModified = 1
    hostDocModified = 1_c_int8_t
    if (curRow >= getTotalLines()) then
      curRow = max(0, getTotalLines() - 1)
    end if
    hostCurDocRow = int(curRow, c_int16_t)
    call unpackLine(curRow)
    res = 0_c_int
  end function hostDeleteLine

  subroutine hostClearDocument() bind(C)
    call bufferResetEmpty()
    hostCurDocRow = 0_c_int16_t
    hostCurCol = 0_c_int16_t
    hostActiveLineLen = 0_c_int16_t
    hostActiveLineBuf(1) = c_null_char
    hostDocModified = 0_c_int8_t
  end subroutine hostClearDocument

  function hostGetTotalLines() bind(C) result(res)
    integer(c_int16_t) :: res
    res = int(getTotalLines(), c_int16_t)
  end function hostGetTotalLines

  subroutine hostGetCursor(row_ptr, col_ptr) bind(C)
    type(c_ptr), value :: row_ptr, col_ptr
    integer(c_int16_t), pointer :: f_row, f_col
    if (c_associated(row_ptr)) then
      call c_f_pointer(row_ptr, f_row)
      f_row = int(curRow, c_int16_t)
    end if
    if (c_associated(col_ptr)) then
      call c_f_pointer(col_ptr, f_col)
      f_col = int(curCol, c_int16_t)
    end if
  end subroutine hostGetCursor

  subroutine hostSetCursor(row, col) bind(C)
    integer(c_int16_t), value :: row, col
    integer :: r, c, i
    call packLine(curRow)
    r = int(row)
    if (r < 0) r = 0
    if (r >= getTotalLines()) r = max(0, getTotalLines() - 1)
    curRow = r
    call unpackLine(curRow)
    c = int(col)
    if (c < 0) c = 0
    if (c > activeLineLen) c = activeLineLen
    curCol = c
    hostCurDocRow = int(curRow, c_int16_t)
    hostCurCol = int(curCol, c_int16_t)
    hostActiveLineLen = int(min(activeLineLen, maxLineChars), c_int16_t)
    do i = 1, hostActiveLineLen
      hostActiveLineBuf(i) = activeLineBuf(i:i)
    end do
    hostActiveLineBuf(hostActiveLineLen + 1) = c_null_char
  end subroutine hostSetCursor

  subroutine hostGetGeometry(rows_ptr, cols_ptr) bind(C)
    type(c_ptr), value :: rows_ptr, cols_ptr
    integer(c_int8_t), pointer :: f_rows, f_cols
    integer :: r, c
    call halConsoleGetSize(r, c)
    if (c_associated(rows_ptr)) then
      call c_f_pointer(rows_ptr, f_rows)
      f_rows = int(r, c_int8_t)
    end if
    if (c_associated(cols_ptr)) then
      call c_f_pointer(cols_ptr, f_cols)
      f_cols = int(c, c_int8_t)
    end if
  end subroutine hostGetGeometry

  subroutine hostPutc(c) bind(C)
    character(kind=c_char), value :: c
    call halConsolePutc(c)
  end subroutine hostPutc

  subroutine hostPrintStr(str_ptr) bind(C)
    type(c_ptr), value :: str_ptr
    character(kind=c_char), pointer :: arr(:)
    integer :: i, l
    character(len=1024) :: buf
    if (.not. c_associated(str_ptr)) return
    call c_f_pointer(str_ptr, arr, [1024])
    l = 0
    do i = 1, 1024
      if (arr(i) == c_null_char) exit
      l = l + 1
      buf(l:l) = arr(i)
    end do
    if (l > 0) call halConsolePuts(buf(1:l))
  end subroutine hostPrintStr

  function hostGetKey() bind(C) result(res)
    integer(c_int) :: res
    integer :: k
    k = halKeyboardGetKey()
    select case (k)
    case (keyUp)
      res = 256_c_int
    case (keyDown)
      res = 257_c_int
    case (keyLeft)
      res = 258_c_int
    case (keyRight)
      res = 259_c_int
    case (keyHome)
      res = 260_c_int
    case (keyEnd)
      res = 261_c_int
    case (keyPgUp)
      res = 262_c_int
    case (keyPgDn)
      res = 263_c_int
    case (keyIns)
      res = 264_c_int
    case (keyDel)
      res = 127_c_int
    case default
      res = int(k, c_int)
    end select
  end function hostGetKey

  function hostCheckKey() bind(C) result(res)
    integer(c_int) :: res
    res = int(halKeyboardCheckKey(), c_int)
  end function hostCheckKey

  subroutine hostLocate(row, col) bind(C)
    integer(c_int8_t), value :: row, col
    call halConsoleLocate(int(row), int(col))
  end subroutine hostLocate

  subroutine hostHideCursor() bind(C)
    call halConsoleSetCursorVis(0)
  end subroutine hostHideCursor

  subroutine hostShowCursor() bind(C)
    call halConsoleSetCursorVis(1)
  end subroutine hostShowCursor

  subroutine hostSetStatusMsg(msg_ptr) bind(C)
    type(c_ptr), value :: msg_ptr
  end subroutine hostSetStatusMsg

  subroutine hostRedrawScreen() bind(C)
    call clearScreen()
    call renderAllLines()
  end subroutine hostRedrawScreen

  subroutine hostRenderStatusBar() bind(C)
    call renderStatusBar()
  end subroutine hostRenderStatusBar

  subroutine hostModalAlert(title_ptr, msg1_ptr, msg2_ptr) bind(C)
    type(c_ptr), value :: title_ptr, msg1_ptr, msg2_ptr
    character(len=80) :: title, msg1, msg2
    title = cPtrToString(title_ptr, 80)
    msg1 = cPtrToString(msg1_ptr, 80)
    msg2 = cPtrToString(msg2_ptr, 80)
    call modalAlert(trim(title), trim(msg1), trim(msg2))
  end subroutine hostModalAlert

  function hostModalConfirm(title_ptr, msg_ptr, btn1_ptr, btn2_ptr) &
      bind(C) result(res)
    type(c_ptr), value :: title_ptr, msg_ptr, btn1_ptr, btn2_ptr
    integer(c_int) :: res
    character(len=80) :: title, msg
    title = cPtrToString(title_ptr, 80)
    msg = cPtrToString(msg_ptr, 80)
    res = int(modalConfirm(trim(title), trim(msg)), c_int)
  end function hostModalConfirm

  function hostGetBlockBounds(r1_ptr, c1_ptr, r2_ptr, c2_ptr) &
      bind(C) result(res)
    type(c_ptr), value :: r1_ptr, c1_ptr, r2_ptr, c2_ptr
    integer(c_int) :: res
    integer(c_int16_t), pointer :: f_r1, f_c1, f_r2, f_c2
    if (blockMode == blockModeOff) then
      res = 0_c_int
      return
    end if
    call normalizeBlockBounds()
    if (c_associated(r1_ptr)) then
      call c_f_pointer(r1_ptr, f_r1)
      f_r1 = int(normStartRow, c_int16_t)
    end if
    if (c_associated(c1_ptr)) then
      call c_f_pointer(c1_ptr, f_c1)
      f_c1 = int(normStartCol, c_int16_t)
    end if
    if (c_associated(r2_ptr)) then
      call c_f_pointer(r2_ptr, f_r2)
      f_r2 = int(normEndRow, c_int16_t)
    end if
    if (c_associated(c2_ptr)) then
      call c_f_pointer(c2_ptr, f_c2)
      f_c2 = int(normEndCol, c_int16_t)
    end if
    res = 1_c_int
  end function hostGetBlockBounds

  function hostGetDocFilename() bind(C) result(res)
    type(c_ptr) :: res
    integer :: l, i
    l = min(len_trim(currentFilename), maxFilenameLen)
    do i = 1, l
      hostDocFilename(i) = currentFilename(i:i)
    end do
    hostDocFilename(l + 1) = c_null_char
    res = c_loc(hostDocFilename(1))
  end function hostGetDocFilename

  function hostSaveFileDialog(dest_ptr, max_len) bind(C) result(res)
    type(c_ptr), value :: dest_ptr
    integer(c_size_t), value :: max_len
    integer(c_int) :: res
    character(len=maxFilenameLen) :: chosen, prefill
    character(kind=c_char), pointer :: dest_arr(:)
    integer :: l, copy_len, i

    if (.not. c_associated(dest_ptr) .or. max_len == 0_c_size_t) then
      res = 0_c_int
      return
    end if
    prefill = cPtrToString(dest_ptr, maxFilenameLen)
    if (len_trim(prefill) > 0) then
      chosen = uiBrowserSaveDialog(trim(prefill))
    else
      chosen = uiBrowserSaveDialog()
    end if
    l = len_trim(chosen)
    if (l == 0) then
      call c_f_pointer(dest_ptr, dest_arr, [1])
      dest_arr(1) = c_null_char
      res = 0_c_int
      return
    end if
    call c_f_pointer(dest_ptr, dest_arr, [max_len])
    copy_len = min(int(max_len - 1, c_size_t), l)
    do i = 1, copy_len
      dest_arr(i) = chosen(i:i)
    end do
    dest_arr(copy_len + 1) = c_null_char
    res = 1_c_int
  end function hostSaveFileDialog

  subroutine hostApiInit()
    gHostApi%struct_size = int(c_sizeof(gHostApi), c_int32_t)
    gHostApi%abi_version = SE_PLUGIN_ABI_VERSION
    gHostApi%reserved = 0_c_int16_t

    gHostApi%fetch_line = c_funloc(hostFetchLine)
    gHostApi%store_line = c_funloc(hostStoreLine)
    gHostApi%insert_line = c_funloc(hostInsertLine)
    gHostApi%delete_line = c_funloc(hostDeleteLine)
    gHostApi%clear_document = c_funloc(hostClearDocument)
    gHostApi%get_total_lines = c_funloc(hostGetTotalLines)

    gHostApi%active_line_buf = c_loc(hostActiveLineBuf(1))
    gHostApi%active_line_len = c_loc(hostActiveLineLen)
    gHostApi%cur_doc_row = c_loc(hostCurDocRow)
    gHostApi%cur_col = c_loc(hostCurCol)
    gHostApi%doc_modified = c_loc(hostDocModified)

    gHostApi%get_cursor = c_funloc(hostGetCursor)
    gHostApi%set_cursor = c_funloc(hostSetCursor)
    gHostApi%get_geometry = c_funloc(hostGetGeometry)

    gHostApi%putc = c_funloc(hostPutc)
    gHostApi%print_str = c_funloc(hostPrintStr)
    gHostApi%get_key = c_funloc(hostGetKey)
    gHostApi%check_key = c_funloc(hostCheckKey)
    gHostApi%locate = c_funloc(hostLocate)
    gHostApi%hide_cursor = c_funloc(hostHideCursor)
    gHostApi%show_cursor = c_funloc(hostShowCursor)

    gHostApi%set_status_msg = c_funloc(hostSetStatusMsg)
    gHostApi%redraw_screen = c_funloc(hostRedrawScreen)
    gHostApi%render_status_bar = c_funloc(hostRenderStatusBar)
    gHostApi%modal_alert = c_funloc(hostModalAlert)
    gHostApi%modal_confirm = c_funloc(hostModalConfirm)

    gHostApi%get_block_bounds = c_funloc(hostGetBlockBounds)
    gHostApi%get_doc_filename = c_funloc(hostGetDocFilename)
    gHostApi%save_file_dialog = c_funloc(hostSaveFileDialog)
  end subroutine hostApiInit

  subroutine pluginInitRegistry()
    integer :: s
    do s = 0, PLUGIN_MAX_SLOTS - 1
      gSlots(s)%active = .false.
      gSlots(s)%is_builtin = .false.
      gSlots(s)%dl_handle = c_null_ptr
      gSlots(s)%desc_ptr = c_null_ptr
      gSlots(s)%so_path = ""
      gSlots(s)%name = ""
      gSlots(s)%description = ""
      gSlots(s)%capabilities = 0_c_int16_t
    end do

    call hostApiInit()
  end subroutine pluginInitRegistry

  function pluginLoadSoIntoSlot(slot, soPath) result(res)
    integer, intent(in) :: slot
    character(len=*), intent(in) :: soPath
    integer :: res
    character(len=512) :: cPath
    type(c_ptr) :: handle, desc_cptr, ver_cptr
    type(c_funptr) :: sym_ptr, ver_sym
    procedure(se_plugin_get_desc_fn), pointer :: get_desc => null()
    procedure(se_plugin_get_desc_fn), pointer :: get_ver => null()
    type(se_plugin_desc_t), pointer :: desc_fptr => null()
    integer(c_int) :: dummy
    integer :: i, l

    res = -1
    if (slot < 0 .or. slot >= PLUGIN_MAX_SLOTS) return
    if (len_trim(soPath) == 0) return

    cPath = trim(soPath) // c_null_char
    handle = dlopen(cPath, ior(RTLD_NOW, RTLD_LOCAL))
    if (.not. c_associated(handle)) return

    sym_ptr = dlsym(handle, "se_plugin_get_descriptor" // c_null_char)
    if (.not. c_associated(sym_ptr)) then
      dummy = dlclose(handle)
      return
    end if

    call c_f_procpointer(sym_ptr, get_desc)
    if (.not. associated(get_desc)) then
      dummy = dlclose(handle)
      return
    end if

    desc_cptr = get_desc()
    if (.not. c_associated(desc_cptr)) then
      dummy = dlclose(handle)
      return
    end if

    call c_f_pointer(desc_cptr, desc_fptr)
    if (desc_fptr%magic /= SE_PLUGIN_MAGIC .or. &
        desc_fptr%abi_version /= SE_PLUGIN_ABI_VERSION .or. &
        .not. c_associated(desc_fptr%execute)) then
      dummy = dlclose(handle)
      return
    end if

    if (gSlots(slot)%active) then
      call pluginUnloadSlot(slot)
    end if

    gSlots(slot)%active = .true.
    gSlots(slot)%is_builtin = .false.
    gSlots(slot)%dl_handle = handle
    gSlots(slot)%desc_ptr = desc_cptr
    gSlots(slot)%so_path = trim(soPath)
    gSlots(slot)%capabilities = desc_fptr%capabilities

    gSlots(slot)%name = ""
    l = 0
    do i = 1, 16
      if (desc_fptr%name(i) == c_null_char) exit
      l = l + 1
      gSlots(slot)%name(l:l) = desc_fptr%name(i)
    end do

    gSlots(slot)%description = ""
    l = 0
    do i = 1, 48
      if (desc_fptr%description(i) == c_null_char) exit
      l = l + 1
      gSlots(slot)%description(l:l) = desc_fptr%description(i)
    end do

    gSlots(slot)%version = "--"
    ver_sym = dlsym(handle, "se_plugin_get_version" // c_null_char)
    if (c_associated(ver_sym)) then
      call c_f_procpointer(ver_sym, get_ver)
      if (associated(get_ver)) then
        ver_cptr = get_ver()
        if (c_associated(ver_cptr)) then
          gSlots(slot)%version = cPtrToString(ver_cptr, 16)
          if (len_trim(gSlots(slot)%version) == 0) then
            gSlots(slot)%version = "--"
          end if
        end if
      end if
    end if

    gSlots(slot)%file_size = 0_c_int64_t
    inquire(file=trim(soPath), size=gSlots(slot)%file_size)

    res = slot
  end function pluginLoadSoIntoSlot

  function pluginLoadSo(soPath) result(res)
    character(len=*), intent(in) :: soPath
    integer :: res, s
    res = -1
    do s = 0, PLUGIN_MAX_SLOTS - 1
      if (.not. gSlots(s)%active) then
        res = pluginLoadSoIntoSlot(s, soPath)
        return
      end if
    end do
  end function pluginLoadSo

  subroutine pluginUnloadSlot(slot)
    integer, intent(in) :: slot
    integer(c_int) :: dummy
    if (slot < 0 .or. slot >= PLUGIN_MAX_SLOTS) return
    if (.not. gSlots(slot)%active) return

    if (.not. gSlots(slot)%is_builtin .and. &
        c_associated(gSlots(slot)%dl_handle)) then
      dummy = dlclose(gSlots(slot)%dl_handle)
    end if

    gSlots(slot)%active = .false.
    gSlots(slot)%is_builtin = .false.
    gSlots(slot)%dl_handle = c_null_ptr
    gSlots(slot)%desc_ptr = c_null_ptr
    gSlots(slot)%so_path = ""
    gSlots(slot)%name = ""
    gSlots(slot)%description = ""
    gSlots(slot)%capabilities = 0_c_int16_t
  end subroutine pluginUnloadSlot

  subroutine pluginCleanup()
    integer :: s
    do s = 0, PLUGIN_MAX_SLOTS - 1
      if (gSlots(s)%active .and. .not. gSlots(s)%is_builtin) then
        call pluginUnloadSlot(s)
      end if
    end do
  end subroutine pluginCleanup

  function resolveSoPath(name) result(resPath)
    character(len=*), intent(in) :: name
    character(len=256) :: resPath
    character(len=64) :: baseName
    character(len=256) :: dirPart, probePath
    integer :: dotPos, k, startIdx, colonIdx, endIdx
    logical :: ex

    resPath = ""
    if (len_trim(name) == 0) return

    if (index(name, '/') > 0) then
      inquire(file=trim(name), exist=ex)
      if (ex) resPath = trim(name)
      return
    end if

    baseName = trim(name)
    dotPos = scan(baseName, '.', back=.true.)
    if (dotPos > 0) baseName = baseName(1:dotPos - 1)
    do k = 1, len_trim(baseName)
      if (baseName(k:k) >= 'A' .and. baseName(k:k) <= 'Z') then
        baseName(k:k) = achar(iachar(baseName(k:k)) + 32)
      end if
    end do

    startIdx = 1
    do while (startIdx <= len_trim(gPluginSearchPath))
      colonIdx = index(gPluginSearchPath(startIdx:), ':')
      if (colonIdx > 0) then
        endIdx = startIdx + colonIdx - 2
      else
        endIdx = len_trim(gPluginSearchPath)
      end if

      if (endIdx >= startIdx) then
        dirPart = adjustl(trim(gPluginSearchPath(startIdx:endIdx)))
        if (len_trim(dirPart) > 0) then
          if (len_trim(name) >= 3 .and. &
              name(len_trim(name)-2:len_trim(name)) == ".so") then
            probePath = trim(dirPart) // "/" // trim(name)
            inquire(file=trim(probePath), exist=ex)
            if (ex) then
              resPath = trim(probePath)
              return
            end if
          end if
          probePath = trim(dirPart) // "/" // trim(baseName) // ".so"
          inquire(file=trim(probePath), exist=ex)
          if (ex) then
            resPath = trim(probePath)
            return
          end if
        end if
      end if

      if (colonIdx > 0) then
        startIdx = startIdx + colonIdx
      else
        exit
      end if
    end do
  end function resolveSoPath

  function savePluginCfg() result(res)
    logical :: res
    integer :: u, ios, i, slashPos
    character(len=256) :: cfgPath, fname
    logical :: ex

    cfgPath = "plugins/PLUGIN.CFG"
    inquire(file="plugins", exist=ex)
    if (.not. ex) cfgPath = "PLUGIN.CFG"

    open(newunit=u, file=trim(cfgPath), status="replace", &
         action="write", iostat=ios)
    if (ios /= 0) then
      open(newunit=u, file="PLUGIN.CFG", status="replace", &
           action="write", iostat=ios)
    end if
    if (ios /= 0) then
      res = .false.
      return
    end if

    write(u, '(A)') "# Linux Screen Editor (SE) Plugin Configuration"
    write(u, '(A, A)') "SEARCH_PATH=", trim(gPluginSearchPath)
    if (gPluginAutoProbe) then
      write(u, '(A)') "AUTO_PROBE=1"
    else
      write(u, '(A)') "AUTO_PROBE=0"
    end if
    write(u, '(A)') ""

    do i = 0, PLUGIN_MAX_SLOTS - 1
      if (gSlots(i)%active .and. len_trim(gSlots(i)%so_path) > 0) then
        fname = trim(gSlots(i)%so_path)
        slashPos = scan(fname, '/', back=.true.)
        if (slashPos > 0) fname = fname(slashPos + 1:)
        write(u, '("SLOT", I0, "=", A)') i, trim(fname)
      else
        write(u, '("SLOT", I0, "=")') i
      end if
    end do

    close(u)
    res = .true.
  end function savePluginCfg

  subroutine pluginAutoloadMgr()
    integer :: u, ios, s, dummy, eqPos, cPos
    character(len=256) :: line, trimmedLine, valPart, probePath
    logical :: ex

    inquire(file="plugins/PLUGIN.CFG", exist=ex)
    if (ex) then
      open(newunit=u, file="plugins/PLUGIN.CFG", status="old", &
           action="read", iostat=ios)
    else
      inquire(file="PLUGIN.CFG", exist=ex)
      if (ex) then
        open(newunit=u, file="PLUGIN.CFG", status="old", &
             action="read", iostat=ios)
      else
        ios = -1
      end if
    end if

    if (ios /= 0) return

    do
      read(u, '(A)', iostat=ios) line
        if (ios /= 0) exit
        trimmedLine = adjustl(line)
        if (len_trim(trimmedLine) == 0 .or. &
            trimmedLine(1:1) == '#' .or. &
            trimmedLine(1:1) == ';') cycle

        if (len_trim(trimmedLine) >= 12 .and. &
            trimmedLine(1:12) == "SEARCH_PATH=") then
          valPart = adjustl(trimmedLine(13:))
          if (trim(valPart) == "default" .or. len_trim(valPart) == 0) then
            gPluginSearchPath = "plugins:./plugins:."
          else
            gPluginSearchPath = trim(valPart)
          end if
          cycle
        end if

        if (len_trim(trimmedLine) >= 11 .and. &
            trimmedLine(1:11) == "AUTO_PROBE=") then
          valPart = adjustl(trimmedLine(12:))
          if (trim(valPart) == "1" .or. &
              trim(valPart) == "y" .or. &
              trim(valPart) == "Y") then
            gPluginAutoProbe = .true.
          else
            gPluginAutoProbe = .false.
          end if
          cycle
        end if

        if (len_trim(trimmedLine) >= 6 .and. &
            trimmedLine(1:4) == "SLOT" .and. &
            trimmedLine(5:5) >= '0' .and. trimmedLine(5:5) <= '9') then
          s = iachar(trimmedLine(5:5)) - iachar('0')
          eqPos = 0
          if (trimmedLine(6:6) == '=') then
            eqPos = 6
          else if (len_trim(trimmedLine) >= 7 .and. &
                   trimmedLine(6:6) >= '0' .and. &
                   trimmedLine(6:6) <= '9' .and. &
                   trimmedLine(7:7) == '=') then
            s = s * 10 + (iachar(trimmedLine(6:6)) - iachar('0'))
            eqPos = 7
          end if
          if (eqPos > 0 .and. s < PLUGIN_MAX_SLOTS) then
            valPart = adjustl(trimmedLine(eqPos + 1:))
            cPos = index(valPart, ',')
            if (cPos > 0) valPart = valPart(1:cPos - 1)
            valPart = adjustl(valPart)
            if (len_trim(valPart) > 0) then
              probePath = resolveSoPath(trim(valPart))
              if (len_trim(probePath) > 0) then
                dummy = pluginLoadSoIntoSlot(s, trim(probePath))
              end if
            end if
          end if
        end if
      end do
      close(u)

    if (gPluginAutoProbe) then
      if (.not. gSlots(0)%active) then
        probePath = resolveSoPath("wordcnt.so")
        if (len_trim(probePath) > 0) then
          dummy = pluginLoadSoIntoSlot(0, trim(probePath))
        end if
      end if

      if (.not. gSlots(1)%active) then
        probePath = resolveSoPath("rot13.so")
        if (len_trim(probePath) > 0) then
          dummy = pluginLoadSoIntoSlot(1, trim(probePath))
        end if
      end if

      if (.not. gSlots(2)%active) then
        probePath = resolveSoPath("beautify.so")
        if (len_trim(probePath) > 0) then
          dummy = pluginLoadSoIntoSlot(2, trim(probePath))
        end if
      end if

      if (.not. gSlots(3)%active) then
        probePath = resolveSoPath("markdown.so")
        if (len_trim(probePath) > 0) then
          dummy = pluginLoadSoIntoSlot(3, trim(probePath))
        end if
      end if
    end if
  end subroutine pluginAutoloadMgr

  function pluginExecSlot(slot, action) result(res)
    integer, intent(in) :: slot, action
    integer :: res, i
    type(se_plugin_desc_t), pointer :: desc_fptr => null()
    procedure(se_plugin_exec_fn), pointer :: exec_proc => null()

    res = -1
    if (slot < 0 .or. slot >= PLUGIN_MAX_SLOTS) return
    if (.not. gSlots(slot)%active) return

    if (gSlots(slot)%is_builtin) then
      select case (slot)
      case (2)
        call beautifyBuffer()
        call modalNotifyStatus("Beautifier Complete", &
          "Assembly lines reformatted.")
        res = SE_PLUGIN_DOC_MOD
      end select
      return
    end if

    if (.not. c_associated(gSlots(slot)%desc_ptr)) return
    call c_f_pointer(gSlots(slot)%desc_ptr, desc_fptr)

    call packLine(curRow)
    call unpackLine(curRow)
    hostCurDocRow = int(curRow, c_int16_t)
    hostCurCol = int(curCol, c_int16_t)
    hostDocModified = int(fileModified, c_int8_t)
    hostActiveLineLen = int(min(activeLineLen, maxLineChars), c_int16_t)
    do i = 1, hostActiveLineLen
      hostActiveLineBuf(i) = activeLineBuf(i:i)
    end do
    hostActiveLineBuf(hostActiveLineLen + 1) = c_null_char

    select case (action)
    case (0)
      if (c_associated(desc_fptr%execute)) then
        call c_f_procpointer(desc_fptr%execute, exec_proc)
        res = int(exec_proc(c_loc(gHostApi), c_null_ptr))
      end if
    case (1)
      if (c_associated(desc_fptr%about)) then
        call c_f_procpointer(desc_fptr%about, exec_proc)
        res = int(exec_proc(c_loc(gHostApi), c_null_ptr))
      else
        call modalAlert("About " // trim(gSlots(slot)%name), &
          trim(gSlots(slot)%description), &
          "Native Linux Dynamic Shared Object")
        res = SE_PLUGIN_OK
      end if
    case (2)
      if (c_associated(desc_fptr%config)) then
        call c_f_procpointer(desc_fptr%config, exec_proc)
        res = int(exec_proc(c_loc(gHostApi), c_null_ptr))
      else
        call modalAlert("Configuration", &
          "This plugin has no configurable settings.", &
          "Default parameters are active.")
        res = SE_PLUGIN_OK
      end if
    end select

    if (res == SE_PLUGIN_LINE_MOD) then
      activeLineLen = int(hostActiveLineLen)
      do i = 1, min(activeLineLen, maxLineChars)
        activeLineBuf(i:i) = hostActiveLineBuf(i)
      end do
      activeLineDirty = 1
      fileModified = 1
      call packLine(curRow)
      call renderAllLines()
      call renderStatusBar()
    else if (res == SE_PLUGIN_DOC_MOD) then
      fileModified = 1
      call packLine(curRow)
      call unpackLine(curRow)
      call clearScreen()
      call renderAllLines()
    else if (hostDocModified /= 0) then
      fileModified = 1
    end if
  end function pluginExecSlot

  subroutine showPluginPalette()
    integer :: ctx
    if (getIsSplashScreen() /= 0) then
      ctx = plugCtxSplash
    else
      ctx = plugCtxEditor
    end if
    call showPluginPaletteCtx(ctx)
  end subroutine showPluginPalette

  subroutine showPluginPaletteCtx(ctx)
    integer, intent(in) :: ctx
    integer :: activeRows, activeCols, top, left, width, height
    integer :: k, sel, scrollTop, maxVis, visRows, row, idx, i, numItems
    integer :: targetSlot, slotToExec, res
    integer :: activeIndices(PLUGIN_MAX_SLOTS)
    character(len=64) :: title
    character(len=80) :: lineStr
    character :: marker
    character(len=12) :: paddedName
    character(len=30) :: paddedDesc

    numItems = 0
    do i = 0, PLUGIN_MAX_SLOTS - 1
      if (gSlots(i)%active) then
        numItems = numItems + 1
        activeIndices(numItems) = i
      end if
    end do

    if (numItems == 0) then
      call modalAlert("Plugin Palette", "No plugins are currently loaded.", &
        "Use Ctrl+Z to load dynamic plugins.")
      return
    end if

    call halConsoleGetSize(activeRows, activeCols)
    if (activeRows >= 32) then
      maxVis = PLUGIN_MAX_SLOTS
    else
      maxVis = 8
    end if
    visRows = min(numItems, maxVis)
    width = 50
    height = visRows + 6
    top = 1
    if (activeRows > height) top = ((activeRows - height) / 2) + 1
    left = 1
    if (activeCols > width) left = ((activeCols - width) / 2) + 1

    select case (ctx)
    case (plugCtxEditor)
      title = "        Plugins for Editor (Run Plugin)         "
    case (plugCtxSplash)
      title = "          All Available Installed Plugins       "
    case (plugCtxConfig)
      title = "       Plugins with Configurable Settings       "
    case (plugCtxMemInfo)
      title = "        Plugins with Far RAM Memory Usage       "
    case (plugCtxPluginMgr)
      title = "            Installed Plugin Catalog            "
    case (plugCtxHelp)
      title = "       Plugins with Embedded Documentation      "
    case default
      title = "          All Available Installed Plugins       "
    end select

    sel = 1
    scrollTop = 0
    call halConsoleSetCursorVis(0)

    do
      if (sel - 1 < scrollTop) then
        scrollTop = sel - 1
      else if (sel - 1 >= scrollTop + visRows) then
        scrollTop = sel - visRows
      end if

      call modalDrawFrame(top, left, width, height, title)

      do row = 1, visRows
        idx = scrollTop + row
        if (idx == sel) then
          marker = '>'
        else
          marker = ' '
        end if
        paddedName = gSlots(activeIndices(idx))%name
        paddedDesc = gSlots(activeIndices(idx))%description
        write(lineStr, '(A1, "[", I2.2, "] ", A12, A30)') &
          marker, activeIndices(idx), paddedName, paddedDesc
        call modalDrawRowLeft(top + 2 + row, left, width, lineStr(1:48))
      end do

      call modalDrawHorizBorder(top + 3 + visRows, left, width)
      call modalDrawRowCentered(top + 4 + visRows, left, width, &
        " [Up]   [Down]=Select  [Enter]=Exec  [ESC]=Exit ")
      call halConsoleFlush()

      k = halKeyboardWaitKey()
      if (k == keyEsc .or. k == keyCtrlP .or. &
          k == iachar('q') .or. k == iachar('Q')) then
        if (getIsSplashScreen() == 0) then
          call halConsoleSetCursorVis(1)
          call clearScreen()
          call renderAllLines()
        end if
        return
      else if (k == keyUp) then
        if (sel > 1) then
          sel = sel - 1
        else
          sel = numItems
        end if
      else if (k == keyDown .or. k == keyTab) then
        if (sel < numItems) then
          sel = sel + 1
        else
          sel = 1
        end if
      else if (k >= iachar('0') .and. k <= iachar('9')) then
        targetSlot = k - iachar('0')
        do i = 1, numItems
          if (activeIndices(i) == targetSlot) then
            sel = i
            k = keyEnter
            exit
          end if
        end do
      end if

      if (k == keyEnter) then
        do while (halKeyboardCheckKey() /= 0)
          k = halKeyboardGetKey()
          if (k /= 13 .and. k /= 10 .and. k /= keyEnter .and. k > 0) exit
        end do
        slotToExec = activeIndices(sel)
        if (getIsSplashScreen() == 0) then
          call halConsoleSetCursorVis(1)
        end if
        res = pluginExecSlot(slotToExec, 0)
        if (res == keyCtrlQ .or. res == 17) then
          if (modalConfirmSaveChanges() /= modalResCancel) then
            call setExitFlag(1)
          end if
        end if
        call halConsoleClear()
        if (getIsSplashScreen() == 0) then
          call halConsoleSetCursorVis(1)
          call renderAllLines()
        end if
        return
      end if
    end do
  end subroutine showPluginPaletteCtx

  subroutine pluginManagerUI()
    integer :: prevSplash, k, sel, scrollTop, visRows, row, i, dummy
    integer :: activeCount, activeRows, activeCols
    character(len=80) :: lines(24)
    character(len=256) :: lineStr, pathBuf
    character(len=12) :: nameStr
    character(len=6) :: verStr
    character(len=4) :: typeStr
    character(len=7) :: sizeStr
    character(len=10) :: modeStr
    character(len=13) :: capStr
    character(len=32) :: spDisp
    character :: marker
    integer(c_int16_t) :: caps

    prevSplash = getIsSplashScreen()
    call setIsSplashScreen(1)
    call halConsoleSetCursorVis(0)

    sel = 0
    scrollTop = 0

    do
      call halConsoleGetSize(activeRows, activeCols)
      if (activeRows >= 32) then
        visRows = PLUGIN_MAX_SLOTS
      else
        visRows = 8
      end if
      if (visRows >= PLUGIN_MAX_SLOTS) then
        scrollTop = 0
      else if (sel < scrollTop) then
        scrollTop = sel
      else if (sel >= scrollTop + visRows) then
        scrollTop = sel - visRows + 1
      end if

      activeCount = 0
      do i = 0, PLUGIN_MAX_SLOTS - 1
        if (gSlots(i)%active) activeCount = activeCount + 1
      end do

      spDisp = gPluginSearchPath(1:min(len_trim(gPluginSearchPath), 32))

      lines(1) = &
        "              SE - Plugin Manager (64-Bit Dynamic Shared Objects)"
      lines(2) = ""
      write(lines(3), &
        '("   Search: [", A32, "]               Loaded: [", I0, "/16]")') &
        spDisp, activeCount
      lines(4) = ""
      lines(5) = &
        "  Slot  Plugin Name  Ver    Type Size    Exec Mode  " // &
        "Capabilities  Status  "
      lines(6) = &
        "  -----+------------+------+----+-------+----------+" // &
        "-------------+--------"

      do row = 0, visRows - 1
        i = scrollTop + row
        if (i == sel) then
          marker = '>'
        else
          marker = ' '
        end if

        if (gSlots(i)%active) then
          nameStr = gSlots(i)%name
          if (len_trim(gSlots(i)%version) > 0) then
            verStr = gSlots(i)%version
          else
            verStr = "--"
          end if
          if (gSlots(i)%is_builtin) then
            typeStr = "BLTN"
            modeStr = "BUILTIN"
          else
            typeStr = "SO"
            modeStr = "SHARED LIB"
          end if
          if (gSlots(i)%file_size > 0_c_int64_t) then
            write(sizeStr, '(I0, "B")') gSlots(i)%file_size
          else
            sizeStr = "--"
          end if
          caps = gSlots(i)%capabilities
          if (iand(caps, 4_c_int16_t) /= 0 .and. &
              iand(caps, 8_c_int16_t) /= 0) then
            capStr = "Doc, Modal"
          else if (iand(caps, 4_c_int16_t) /= 0) then
            capStr = "Doc Mutate"
          else if (iand(caps, 8_c_int16_t) /= 0) then
            capStr = "Modal UI"
          else if (iand(caps, 1_c_int16_t) /= 0) then
            capStr = "Filter"
          else if (iand(caps, 2_c_int16_t) /= 0) then
            capStr = "Read Only"
          else
            capStr = "Standard"
          end if

          write(lines(7 + row), &
            '("  ", A1, "[", I2.2, "] ", A12, " ", A6, " ", A4, " ", A7, &
            & " ", A10, " ", A13, " [Ready] ")') &
            marker, i, nameStr, verStr, typeStr, sizeStr, modeStr, capStr
        else
          nameStr = "(empty slot)"
          verStr = "--"
          typeStr = "--"
          sizeStr = "--"
          modeStr = "--"
          capStr = "--"
          write(lines(7 + row), &
            '("  ", A1, "[", I2.2, "] ", A12, " ", A6, " ", A4, " ", A7, &
            & " ", A10, " ", A13, " [Free]  ")') &
            marker, i, nameStr, verStr, typeStr, sizeStr, modeStr, capStr
        end if
      end do

      lines(7 + visRows) = ""
      lines(8 + visRows) = &
        " [Up/Dn]=Sel   [L]=Load   [U]=Unload   [P]=Path   " // &
        "[S]=Save Config   [Q]=Exit"

      call renderCenteredTextBlock(lines, 8 + visRows, 75)
      call halConsoleFlush()

      k = halKeyboardWaitKey()
      if (k == keyEsc .or. k == iachar('q') .or. k == iachar('Q')) then
        exit
      else if (k == keyUp) then
        if (sel > 0) then
          sel = sel - 1
        else
          sel = PLUGIN_MAX_SLOTS - 1
        end if
      else if (k == keyDown .or. k == keyTab) then
        sel = mod(sel + 1, PLUGIN_MAX_SLOTS)
      else if (k >= iachar('0') .and. k <= iachar('9')) then
        sel = k - iachar('0')
      else if (k == iachar('p') .or. k == iachar('P')) then
        pathBuf = gPluginSearchPath(1:min(len_trim(gPluginSearchPath), 128))
        if (modalPromptInput50x7("Plugin Search Path", &
            "Path (colon-separated):", " [> Path: [", &
            "[Enter]=Save  [ESC]=Cancel", pathBuf, 128) == &
            modalResYes .and. len_trim(pathBuf) > 0) then
          gPluginSearchPath = trim(pathBuf)
        end if
      else if (k == iachar('s') .or. k == iachar('S')) then
        if (savePluginCfg()) then
          call modalAlert("Save Plugin Configuration", &
            "[Saved to PLUGIN.CFG]", "Press any key to continue")
        else
          call modalAlert("Save Failed", &
            "Could not write to PLUGIN.CFG", "Press any key to continue")
        end if
      else if (k == iachar('u') .or. k == iachar('U')) then
        call pluginUnloadSlot(sel)
      else if (k == iachar('l') .or. k == iachar('L')) then
        pathBuf = uiBrowserLoadPluginDialog()
        if (len_trim(pathBuf) > 0) then
          lineStr = resolveSoPath(trim(pathBuf))
          if (len_trim(lineStr) == 0) lineStr = trim(pathBuf)
          if (pluginLoadSoIntoSlot(sel, trim(lineStr)) < 0) then
            call modalAlert("Load Failed", "Could not load shared object.", &
              "Invalid plugin or file not found.")
          end if
        end if
      else if (k == iachar('a') .or. k == iachar('A')) then
        if (gSlots(sel)%active) then
          dummy = pluginExecSlot(sel, 1)
        end if
      else if (k == keyEnter) then
        if (gSlots(sel)%active) then
          dummy = pluginExecSlot(sel, 0)
          exit
        else
          pathBuf = uiBrowserLoadPluginDialog()
          if (len_trim(pathBuf) > 0) then
            lineStr = resolveSoPath(trim(pathBuf))
            if (len_trim(lineStr) == 0) lineStr = trim(pathBuf)
            if (pluginLoadSoIntoSlot(sel, trim(lineStr)) < 0) then
              call modalAlert("Load Failed", "Could not load shared object.", &
                "Invalid plugin or file not found.")
            end if
          end if
        end if
      end if
    end do

    call setIsSplashScreen(prevSplash)
    call clearScreen()
    if (prevSplash == 0) then
      call halConsoleSetCursorVis(1)
      call renderAllLines()
    end if
  end subroutine pluginManagerUI

end module se_plugin_mgr
