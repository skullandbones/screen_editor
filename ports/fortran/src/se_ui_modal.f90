! se_ui_modal.f90 - Tier 2 Centered Framed Modal Dialogs
! Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.
module se_ui_modal
  use se_constants
  use se_hal
  use se_buffer
  use se_fileio
  implicit none
  public

  integer, parameter :: modalResYes = 1
  integer, parameter :: modalResNo = 2
  integer, parameter :: modalResCancel = 3
  integer, parameter :: modalResAll = 4
  integer, parameter :: modalResRev = 5

  integer, parameter :: modalBoxWidth = 50

contains

  subroutine modalDrawHorizBorder(row, left, width)
    integer, intent(in) :: row, left, width
    integer :: innerW, i
    innerW = width - 2
    if (innerW < 0) innerW = 0
    call halConsoleLocate(row, left)
    call halConsolePutc('+')
    do i = 1, innerW
      call halConsolePutc('-')
    end do
    call halConsolePutc('+')
  end subroutine modalDrawHorizBorder

  subroutine modalDrawRowCentered(row, left, width, s)
    integer, intent(in) :: row, left, width
    character(len=*), intent(in) :: s
    integer :: innerW, l, pad, rpad, i
    character(len=:), allocatable :: trunc

    innerW = width - 2
    if (innerW < 0) innerW = 0
    trunc = s
    if (len(trunc) > innerW) trunc = trunc(1:innerW)
    l = len(trunc)
    pad = (innerW - l) / 2
    rpad = innerW - pad - l

    call halConsoleLocate(row, left)
    call halConsolePutc('|')
    do i = 1, pad
      call halConsolePutc(' ')
    end do
    call halConsolePuts(trunc)
    do i = 1, rpad
      call halConsolePutc(' ')
    end do
    call halConsolePutc('|')
  end subroutine modalDrawRowCentered

  subroutine modalDrawRowLeft(row, left, width, s)
    integer, intent(in) :: row, left, width
    character(len=*), intent(in) :: s
    integer :: innerW, l, rpad, i
    character(len=:), allocatable :: trunc

    innerW = width - 2
    if (innerW < 0) innerW = 0
    trunc = s
    if (len(trunc) > innerW) trunc = trunc(1:innerW)
    l = len(trunc)
    rpad = innerW - l

    call halConsoleLocate(row, left)
    call halConsolePutc('|')
    call halConsolePuts(trunc)
    do i = 1, rpad
      call halConsolePutc(' ')
    end do
    call halConsolePutc('|')
  end subroutine modalDrawRowLeft

  subroutine modalDrawFrame(top, left, width, height, title)
    integer, intent(in) :: top, left, width, height
    character(len=*), intent(in) :: title
    integer :: r

    call modalDrawHorizBorder(top, left, width)
    call modalDrawRowCentered(top + 1, left, width, title)
    call modalDrawHorizBorder(top + 2, left, width)
    do r = 3, height - 2
      call modalDrawRowCentered(top + r, left, width, "")
    end do
    call modalDrawHorizBorder(top + height - 1, left, width)
  end subroutine modalDrawFrame

  subroutine modalAlert(title, line1, line2)
    character(len=*), intent(in) :: title, line1, line2
    integer :: activeRows, activeCols, top, left, k

    call halConsoleGetSize(activeRows, activeCols)
    top = 1
    if (activeRows > 7) top = ((activeRows - 7) / 2) + 1
    left = 1
    if (activeCols > modalBoxWidth) then
      left = ((activeCols - modalBoxWidth) / 2) + 1
    end if

    call halConsoleSetCursorVis(0)
    call modalDrawFrame(top, left, modalBoxWidth, 7, title)
    if (len_trim(line1) > 0) then
      call modalDrawRowCentered(top + 3, left, modalBoxWidth, line1)
    end if
    if (len_trim(line2) > 0) then
      call modalDrawRowCentered(top + 4, left, modalBoxWidth, line2)
    end if
    call modalDrawRowCentered(top + 5, left, modalBoxWidth, &
      "Press any key to continue")
    call halConsoleFlush()

    k = halKeyboardWaitKey()
  end subroutine modalAlert

  subroutine modalNotifyStatus(title, msg)
    character(len=*), intent(in) :: title, msg
    call modalAlert(title, msg, "")
  end subroutine modalNotifyStatus

  subroutine modalFileNotFound(fname)
    character(len=*), intent(in) :: fname
    character(len=64) :: l1
    l1 = "'" // trim(fname) // "' was not found."
    call modalAlert("File Not Found", l1, "Specified file not found on disk.")
  end subroutine modalFileNotFound

  function modalConfirm(title, prompt) result(res)
    character(len=*), intent(in) :: title, prompt
    integer :: res, activeRows, activeCols, top, left, k

    call halConsoleGetSize(activeRows, activeCols)
    top = 1
    if (activeRows > 7) top = ((activeRows - 7) / 2) + 1
    left = 1
    if (activeCols > modalBoxWidth) then
      left = ((activeCols - modalBoxWidth) / 2) + 1
    end if

    call halConsoleSetCursorVis(0)
    call modalDrawFrame(top, left, modalBoxWidth, 7, title)
    call modalDrawRowCentered(top + 3, left, modalBoxWidth, prompt)
    call modalDrawRowCentered(top + 5, left, modalBoxWidth, &
      "[Y]es      [N]o      [ESC]=Cancel")
    call halConsoleFlush()

    do
      k = halKeyboardWaitKey()
      select case (k)
      case (iachar('y'), iachar('Y'), keyEnter)
        res = modalResYes
        exit
      case (iachar('n'), iachar('N'))
        res = modalResNo
        exit
      case (keyEsc)
        res = modalResCancel
        exit
      end select
    end do
    call halConsoleSetCursorVis(1)
  end function modalConfirm

  function modalConfirm50x7(title, msg1, msg2) result(res)
    character(len=*), intent(in) :: title, msg1, msg2
    integer :: res, activeRows, activeCols, top, left, k

    call halConsoleGetSize(activeRows, activeCols)
    top = 1
    if (activeRows > 7) top = ((activeRows - 7) / 2) + 1
    left = 1
    if (activeCols > modalBoxWidth) then
      left = ((activeCols - modalBoxWidth) / 2) + 1
    end if

    call halConsoleSetCursorVis(0)
    call modalDrawFrame(top, left, modalBoxWidth, 7, title)
    if (len_trim(msg1) > 0) then
      call modalDrawRowCentered(top + 3, left, modalBoxWidth, msg1)
    end if
    if (len_trim(msg2) > 0) then
      call modalDrawRowCentered(top + 4, left, modalBoxWidth, msg2)
    end if
    call modalDrawRowCentered(top + 5, left, modalBoxWidth, &
      "[Y]es      [N]o      [ESC]=Cancel")
    call halConsoleFlush()

    do
      k = halKeyboardWaitKey()
      select case (k)
      case (iachar('y'), iachar('Y'), keyEnter)
        res = modalResYes
        exit
      case (iachar('n'), iachar('N'))
        res = modalResNo
        exit
      case (keyEsc)
        res = modalResCancel
        exit
      end select
    end do
    call halConsoleSetCursorVis(1)
  end function modalConfirm50x7

  function modalConfirmOverwrite() result(res)
    integer :: res, activeRows, activeCols, top, left, k
    call halConsoleGetSize(activeRows, activeCols)
    top = 1
    if (activeRows > 7) top = ((activeRows - 7) / 2) + 1
    left = 1
    if (activeCols > modalBoxWidth) then
      left = ((activeCols - modalBoxWidth) / 2) + 1
    end if
    call halConsoleSetCursorVis(0)
    call modalDrawFrame(top, left, modalBoxWidth, 7, "Overwrite File")
    call modalDrawRowCentered(top + 3, left, modalBoxWidth, &
      "Existing file contents will be lost")
    call modalDrawRowCentered(top + 4, left, modalBoxWidth, &
      "File already exists. Overwrite?")
    call modalDrawRowCentered(top + 5, left, modalBoxWidth, &
      "[Y]es     [N]o     [ESC]=Cancel")
    call halConsoleFlush()
    do
      k = halKeyboardWaitKey()
      select case (k)
      case (iachar('y'), iachar('Y'), keyEnter)
        res = modalResYes
        exit
      case (iachar('n'), iachar('N'))
        res = modalResNo
        exit
      case (keyEsc)
        res = modalResCancel
        exit
      end select
    end do
    call halConsoleSetCursorVis(1)
  end function modalConfirmOverwrite

  function modalPromptInput50x7(title, desc, boxPrompt, &
      keys, inOutStr, maxLen) result(res)
    character(len=*), intent(in) :: title, desc, boxPrompt, keys
    character(len=*), intent(inout) :: inOutStr
    integer, intent(in) :: maxLen
    integer :: res, activeRows, activeCols, top, left, k, i, cursorPos, bufLen
    character(len=maxLineChars) :: buf
    character(len=256) :: cleanKeys
    integer :: suffixPad, effMax

    call halConsoleGetSize(activeRows, activeCols)
    top = 1
    if (activeRows > 7) top = ((activeRows - 7) / 2) + 1
    left = 1
    if (activeCols > modalBoxWidth) then
      left = ((activeCols - modalBoxWidth) / 2) + 1
    end if

    buf = trim(inOutStr)
    bufLen = len_trim(buf)
    effMax = min(24, maxLen)
    if (effMax < 1) effMax = 24
    if (bufLen > effMax) bufLen = effMax
    cursorPos = bufLen

    cleanKeys = adjustl(trim(keys))
    if (len_trim(cleanKeys) > 0 .and. cleanKeys(1:1) == '|') then
      cleanKeys = adjustl(cleanKeys(2:))
    end if
    i = len_trim(cleanKeys)
    if (i > 0 .and. cleanKeys(i:i) == '|') then
      cleanKeys = trim(cleanKeys(1:i - 1))
    end if

    call halConsoleSetCursorVis(0)
    call modalDrawFrame(top, left, modalBoxWidth, 7, title)
    call modalDrawRowLeft(top + 3, left, modalBoxWidth, desc)
    call modalDrawRowCentered(top + 5, left, modalBoxWidth, cleanKeys)

    do
      call halConsoleLocate(top + 4, left)
      call halConsolePuts(boxPrompt)
      do i = 1, 24
        if (i <= bufLen) then
          call halConsolePutc(buf(i:i))
        else
          call halConsolePutc(' ')
        end if
      end do
      call halConsolePutc(']')
      suffixPad = modalBoxWidth - (len(boxPrompt) + 24 + 2)
      if (suffixPad < 0) suffixPad = 0
      do i = 1, suffixPad
        call halConsolePutc(' ')
      end do
      call halConsolePutc('|')

      call halConsoleLocate(top + 4, left + len(boxPrompt) + cursorPos)
      call halConsoleSetCursorVis(1)
      call halConsoleFlush()

      k = halKeyboardWaitKey()
      select case (k)
      case (keyEnter)
        call halConsoleSetCursorVis(0)
        if (bufLen == 0) cycle
        inOutStr = buf(1:bufLen)
        res = modalResYes
        return
      case (keyEsc)
        call halConsoleSetCursorVis(0)
        res = modalResCancel
        return
      case (keyLeft)
        if (cursorPos > 0) cursorPos = cursorPos - 1
      case (keyRight)
        if (cursorPos < bufLen) cursorPos = cursorPos + 1
      case (keyHome, keyCtrlA)
        cursorPos = 0
      case (keyEnd, keyCtrlE)
        cursorPos = bufLen
      case (keyBs, keyBsAlt)
        if (cursorPos > 0) then
          do i = cursorPos, bufLen - 1
            buf(i:i) = buf(i + 1:i + 1)
          end do
          cursorPos = cursorPos - 1
          bufLen = bufLen - 1
        end if
      case (keyDel)
        if (cursorPos < bufLen) then
          do i = cursorPos + 1, bufLen - 1
            buf(i:i) = buf(i + 1:i + 1)
          end do
          bufLen = bufLen - 1
        end if
      case default
        if (k >= 32 .and. k <= 126 .and. bufLen < 24) then
          do i = bufLen, cursorPos + 1, -1
            buf(i + 1:i + 1) = buf(i:i)
          end do
          cursorPos = cursorPos + 1
          buf(cursorPos:cursorPos) = achar(k)
          bufLen = bufLen + 1
        end if
      end select
    end do
  end function modalPromptInput50x7

  function modalPromptGotoLine(outLine) result(ok)
    integer, intent(out) :: outLine
    logical :: ok
    integer :: activeRows, activeCols, top, left, fieldCol, k
    integer :: val, ios, bufLen, maxDigits
    character(len=5) :: buf

    ok = .false.
    outLine = 0
    buf = ""
    bufLen = 0
    maxDigits = 5

    call halConsoleGetSize(activeRows, activeCols)
    top = 1
    if (activeRows > 7) top = ((activeRows - 7) / 2) + 1
    left = 1
    if (activeCols > modalBoxWidth) then
      left = ((activeCols - modalBoxWidth) / 2) + 1
    end if

    call halConsoleSetCursorVis(0)
    call modalDrawFrame(top, left, modalBoxWidth, 7, "Goto Line")
    call modalDrawRowCentered(top + 3, left, modalBoxWidth, &
      "Enter line number to jump to")
    call modalDrawRowCentered(top + 4, left, modalBoxWidth, &
      "Goto line: [     ]")
    call modalDrawRowCentered(top + 5, left, modalBoxWidth, &
      "[Enter]=Goto Line     [ESC]=Cancel")

    fieldCol = left + 28
    call halConsoleLocate(top + 4, fieldCol)
    call halConsoleSetCursorVis(1)
    call halConsoleFlush()

    do
      k = halKeyboardWaitKey()
      if (k == keyEnter) then
        call halConsoleSetCursorVis(0)
        if (bufLen == 0) return
        read(buf(1:bufLen), *, iostat=ios) val
        if (ios == 0 .and. val > 0) then
          outLine = val
          ok = .true.
        end if
        return
      else if (k == keyEsc) then
        call halConsoleSetCursorVis(0)
        return
      else if (k == keyBs .or. k == keyBsAlt .or. k == 8 .or. k == 127) then
        if (bufLen > 0) then
          bufLen = bufLen - 1
          call halConsoleLocate(top + 4, fieldCol + bufLen)
          call halConsolePutc(' ')
          call halConsoleLocate(top + 4, fieldCol + bufLen)
          call halConsoleFlush()
        end if
      else if (k >= iachar('0') .and. k <= iachar('9')) then
        if (bufLen < maxDigits) then
          bufLen = bufLen + 1
          buf(bufLen:bufLen) = achar(k)
          call halConsoleLocate(top + 4, fieldCol + bufLen - 1)
          call halConsolePutc(achar(k))
          call halConsoleFlush()
        end if
      end if
    end do
  end function modalPromptGotoLine

  function modalConfirmSaveChanges() result(res)
    integer :: res
    if (fileModified == 0) then
      res = modalResNo
      return
    end if
    res = modalConfirm50x7("Unsaved Modifications", &
      "Any unsaved edits will be lost if discarded.", &
      "Save changes?")
    if (res == modalResYes) then
      call packLine(curRow)
      if (len_trim(currentFilename) > 0) then
        if (fileSave(trim(currentFilename), fileFormat) == 0) then
          fileModified = 0
          return
        end if
      end if
      res = modalResCancel
    else if (res == modalResNo) then
      fileModified = 0
    end if
  end function modalConfirmSaveChanges

  function modalReplaceConfirm() result(res)
    integer :: res, activeRows, activeCols, top, left, k

    call halConsoleGetSize(activeRows, activeCols)
    top = 1
    if (activeRows > 7) top = ((activeRows - 7) / 2) + 1
    left = 1
    if (activeCols > modalBoxWidth) then
      left = ((activeCols - modalBoxWidth) / 2) + 1
    end if

    call halConsoleSetCursorVis(0)
    call modalDrawFrame(top, left, modalBoxWidth, 7, "Replace Confirmation")
    call modalDrawRowCentered(top + 3, left, modalBoxWidth, "Pattern matched")
    call modalDrawRowCentered(top + 4, left, modalBoxWidth, &
      "Replace this occurrence?")
    call modalDrawRowCentered(top + 5, left, modalBoxWidth, &
      "[Y]es  [N]o  [A]ll  [R]everse   [ESC]=Cancel")
    call halConsoleLocate(top + 4, left + 36)
    call halConsoleSetCursorVis(1)
    call halConsoleFlush()

    do
      k = halKeyboardWaitKey()
      select case (k)
      case (iachar('y'), iachar('Y'), keyEnter)
        res = modalResYes
        exit
      case (iachar('n'), iachar('N'))
        res = modalResNo
        exit
      case (iachar('a'), iachar('A'))
        res = modalResAll
        exit
      case (iachar('r'), iachar('R'), iachar('p'), iachar('P'))
        res = modalResRev
        exit
      case (keyEsc, iachar('q'), iachar('Q'))
        res = modalResCancel
        exit
      end select
    end do
    call halConsoleSetCursorVis(1)
  end function modalReplaceConfirm
end module se_ui_modal
