! se_hal.f90 - Hardware Abstraction Layer (Console, Keyboard, Syscalls)
! Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.
module se_hal
  use iso_c_binding
  use se_constants
  use se_c_posix
  use se_config
  implicit none
  public

  type(termios), save :: origTermios
  logical, save :: rawModeActive = .false.

  character(len=8192), target, save :: outBuf = ""
  integer, save :: outBufLen = 0

  integer, parameter :: KEY_BUF_SIZE = 512
  character(kind=c_char), save :: keyBuf(KEY_BUF_SIZE)
  integer, save :: keyHead = 0
  integer, save :: keyTail = 0

  logical, save :: gResizePending = .false.

contains

  function enableRawMode() result(ok)
    logical :: ok
    type(termios) :: raw
    integer(c_int) :: rc

    if (rawModeActive) then
      ok = .true.
      return
    end if

    rc = tcgetattr(0_c_int, origTermios)
    if (rc /= 0) then
      ok = .false.
      return
    end if

    raw = origTermios
    ! Clear BRKINT, ICRNL, INPCK, ISTRIP, IXON
    raw%c_iflag = iand(raw%c_iflag, not(ior(BRKINT_C, ior(ICRNL_C, &
      ior(INPCK_C, ior(ISTRIP_C, IXON_C))))))
    ! Clear OPOST
    raw%c_oflag = iand(raw%c_oflag, not(OPOST_C))
    ! Set CS8
    raw%c_cflag = ior(raw%c_cflag, CS8_C)
    ! Clear ECHO, ICANON, IEXTEN, ISIG
    raw%c_lflag = iand(raw%c_lflag, not(ior(ECHO_C, ior(ICANON_C, &
      ior(IEXTEN_C, ISIG_C)))))
    ! VMIN = 0, VTIME = 1
    raw%c_cc(7) = c_null_char      ! VMIN is index 7 in Linux cc array
    raw%c_cc(6) = achar(1)         ! VTIME is index 6 in Linux cc array

    rc = tcsetattr(0_c_int, TCSANOW, raw)
    if (rc /= 0) then
      ok = .false.
      return
    end if

    rawModeActive = .true.
    ok = .true.
  end function enableRawMode

  subroutine disableRawMode()
    integer(c_int) :: rc
    if (.not. rawModeActive) return
    rc = tcsetattr(0_c_int, TCSANOW, origTermios)
    rawModeActive = .false.
  end subroutine disableRawMode

  subroutine halConsoleFlush()
    integer(c_size_t) :: n
    if (outBufLen <= 0) return
    n = c_write(1_c_int, c_loc(outBuf(1:1)), int(outBufLen, c_size_t))
    outBufLen = 0
  end subroutine halConsoleFlush

  subroutine halConsolePutc(c)
    character, intent(in) :: c
    if (outBufLen >= len(outBuf)) then
      call halConsoleFlush()
    end if
    outBufLen = outBufLen + 1
    outBuf(outBufLen:outBufLen) = c
  end subroutine halConsolePutc

  subroutine halConsolePuts(s)
    character(len=*), intent(in) :: s
    integer :: i
    do i = 1, len(s)
      call halConsolePutc(s(i:i))
    end do
  end subroutine halConsolePuts

  subroutine halConsoleClear()
    call halConsolePuts(achar(27) // "[2J" // achar(27) // "[H")
  end subroutine halConsoleClear

  subroutine halConsoleClearEol()
    call halConsolePuts(achar(27) // "[K")
  end subroutine halConsoleClearEol

  subroutine halConsoleLocate(row, col)
    integer, intent(in) :: row, col
    character(len=32) :: numBuf
    write(numBuf, '("[", I0, ";", I0, "H")') row, col
    call halConsolePuts(achar(27) // trim(numBuf))
  end subroutine halConsoleLocate

  subroutine halConsoleSetAttr(attr)
    integer, intent(in) :: attr
    select case (attr)
    case (attrInverse)
      call halConsolePuts(achar(27) // "[7m")
    case (attrDim)
      call halConsolePuts(achar(27) // "[2m")
    case (attrBold)
      call halConsolePuts(achar(27) // "[1m")
    case default
      call halConsolePuts(achar(27) // "[0m")
    end select
  end subroutine halConsoleSetAttr

  subroutine halConsoleSetCursorVis(vis)
    integer, intent(in) :: vis
    if (vis /= 0) then
      call halConsolePuts(achar(27) // "[?25h")
    else
      call halConsolePuts(achar(27) // "[?25l")
    end if
  end subroutine halConsoleSetCursorVis

  subroutine halConsoleGetNativeSize(outRows, outCols)
    integer, intent(out) :: outRows, outCols
    type(winsize) :: ws
    integer(c_int) :: rc

    outRows = rows24
    outCols = cols80

    rc = ioctl_winsize(1_c_int, TIOCGWINSZ, ws)
    if (rc == 0) then
      if (ws%ws_row >= 10) outRows = int(ws%ws_row)
      if (ws%ws_col >= 40) outCols = int(ws%ws_col)
    end if
  end subroutine halConsoleGetNativeSize

  subroutine halConsoleGetSize(outRows, outCols)
    integer, intent(out) :: outRows, outCols
    select case (gConfig%screenMode)
    case (mode80x24)
      outRows = rows24
      outCols = cols80
    case (mode120x40)
      outRows = rows40
      outCols = cols120
    case default
      call halConsoleGetNativeSize(outRows, outCols)
    end select
  end subroutine halConsoleGetSize

  subroutine halConsoleInit()
    logical :: ok
    ok = enableRawMode()
    call halConsoleFlush()
    call halConsoleSetAttr(attrNormal)
    call halConsoleSetCursorVis(1)
    call halConsoleClear()
  end subroutine halConsoleInit

  subroutine halConsoleShutdown()
    character(len=64) :: exitMsg
    call halConsoleSetAttr(attrNormal)
    call halConsoleSetCursorVis(1)
    call halConsoleClear()
    call halConsoleFlush()
    exitMsg = achar(13) // achar(10) // &
      "Exiting SE. Returned to OS prompt." // achar(13) // achar(10)
    call halConsolePuts(trim(exitMsg))
    call halConsoleFlush()
    call disableRawMode()
  end subroutine halConsoleShutdown

  subroutine halConsoleCleanup()
    call halConsoleShutdown()
  end subroutine halConsoleCleanup

  function fillRawBuf(timeoutMs) result(cnt)
    integer, intent(in) :: timeoutMs
    integer :: cnt
    type(pollfd) :: pfd
    integer(c_int) :: rc
    integer(c_size_t) :: n
    character(kind=c_char), target :: temp(256)

    if (keyHead < keyTail) then
      cnt = keyTail - keyHead
      return
    end if

    pfd%fd = 0_c_int
    pfd%events = POLLIN
    pfd%revents = 0_c_int16_t

    rc = poll(pfd, 1_c_long, int(timeoutMs, c_int))
    if (rc <= 0 .or. iand(pfd%revents, POLLIN) == 0) then
      cnt = 0
      return
    end if

    n = c_read(0_c_int, c_loc(temp(1)), 256_c_size_t)
    if (n <= 0) then
      cnt = 0
      return
    end if

    keyBuf(1:n) = temp(1:n)
    keyHead = 0
    keyTail = int(n)
    cnt = int(n)
  end function fillRawBuf

  function getRawByte(timeoutMs) result(res)
    integer, intent(in) :: timeoutMs
    integer :: res
    if (keyHead < keyTail) then
      keyHead = keyHead + 1
      res = iachar(keyBuf(keyHead))
      return
    end if
    if (fillRawBuf(timeoutMs) > 0) then
      keyHead = keyHead + 1
      res = iachar(keyBuf(keyHead))
      return
    end if
    res = -1
  end function getRawByte

  subroutine ungetRawByte(b)
    integer, intent(in) :: b
    integer :: i
    if (b < 0) return
    if (keyHead > 0) then
      keyBuf(keyHead) = achar(b)
      keyHead = keyHead - 1
    else if (keyTail < KEY_BUF_SIZE) then
      do i = keyTail, 1, -1
        keyBuf(i + 1) = keyBuf(i)
      end do
      keyBuf(1) = achar(b)
      keyTail = keyTail + 1
    end if
  end subroutine ungetRawByte

  subroutine drainCsiSequence()
    integer :: i, b
    do i = 1, 32
      b = getRawByte(25)
      if (b < 0) exit
      if (b == 27) then
        call ungetRawByte(b)
        exit
      end if
      if (b >= 64 .and. b <= 126) exit
    end do
  end subroutine drainCsiSequence

  function halKeyboardGetKey() result(k)
    integer :: k, b0, b1, b2, prefix, modifier
    logical :: inModifier

    call halConsoleFlush()
    b0 = getRawByte(50)
    if (b0 < 0) then
      k = 0
      return
    end if

    if (b0 == keyBsAlt) then
      k = keyBs
      return
    end if
    if (b0 == 10) then
      k = keyEnter
      return
    end if
    if (b0 /= keyEsc) then
      k = b0
      return
    end if

    ! Standalone ESC disambiguation (25-50 ms peeking window)
    b1 = getRawByte(25)
    if (b1 < 0) then
      k = keyEsc
      return
    end if

    if (b1 == iachar('<') .or. b1 == iachar('t') .or. b1 == iachar('T')) then
      k = keyCtrlT
      return
    end if
    if (b1 == iachar('>') .or. b1 == iachar('b') .or. b1 == iachar('B')) then
      k = keyCtrlG
      return
    end if

    if (b1 == iachar('[')) then
      b2 = getRawByte(25)
      if (b2 < 0) then
        k = 0
        return
      end if
      select case (b2)
      case (iachar('A'))
        k = keyUp
      case (iachar('B'))
        k = keyDown
      case (iachar('C'))
        k = keyRight
      case (iachar('D'))
        k = keyLeft
      case (iachar('a'))
        k = keyShiftUp
      case (iachar('b'))
        k = keyShiftDown
      case (iachar('c'))
        k = keyShiftRight
      case (iachar('d'))
        k = keyShiftLeft
      case (iachar('H'))
        k = keyHome
      case (iachar('F'))
        k = keyEnd
      case (iachar('L'), iachar('@'))
        k = keyIns
      case (iachar('I'))
        k = keyPgUp
      case (iachar('G'))
        k = keyPgDn
      case default
        if ((b2 >= iachar('0') .and. b2 <= iachar('9')) .or. &
            b2 == iachar(';')) then
          prefix = 0
          modifier = 0
          inModifier = .false.
          do while (b2 >= 0 .and. &
                    ((b2 >= iachar('0') .and. b2 <= iachar('9')) .or. &
                     b2 == iachar(';')))
            if (b2 == iachar(';')) then
              inModifier = .true.
            else if (.not. inModifier) then
              prefix = prefix * 10 + (b2 - iachar('0'))
            else
              modifier = modifier * 10 + (b2 - iachar('0'))
            end if
            b2 = getRawByte(25)
          end do
          if (b2 < 0) then
            k = 0
            return
          end if
          select case (b2)
          case (iachar('~'))
            select case (prefix)
            case (1)
              if (modifier == 5) then
                k = keyCtrlT
              else
                k = keyHome
              end if
            case (2)
              k = keyIns
            case (3)
              k = keyDel
            case (4)
              if (modifier == 5) then
                k = keyCtrlG
              else
                k = keyEnd
              end if
            case (5)
              k = keyPgUp
            case (6)
              k = keyPgDn
            case (7)
              k = keyHome
            case (8)
              k = keyEnd
            case default
              k = 0
            end select
          case (iachar('^'))
            select case (prefix)
            case (7)
              k = keyCtrlT
            case (8)
              k = keyCtrlG
            case default
              k = 0
            end select
          case (iachar('A'), iachar('a'))
            if (modifier == 2 .or. prefix == 2) then
              k = keyShiftUp
            else
              k = keyUp
            end if
          case (iachar('B'), iachar('b'))
            if (modifier == 2 .or. prefix == 2) then
              k = keyShiftDown
            else
              k = keyDown
            end if
          case (iachar('C'), iachar('c'))
            if (modifier == 2 .or. prefix == 2) then
              k = keyShiftRight
            else
              k = keyRight
            end if
          case (iachar('D'), iachar('d'))
            if (modifier == 2 .or. prefix == 2) then
              k = keyShiftLeft
            else
              k = keyLeft
            end if
          case (iachar('H'))
            if (modifier == 5) then
              k = keyCtrlT
            else
              k = keyHome
            end if
          case (iachar('F'))
            if (modifier == 5) then
              k = keyCtrlG
            else
              k = keyEnd
            end if
          case default
            if (b2 < 64 .or. b2 > 126) call drainCsiSequence()
            k = 0
          end select
        else
          if (b2 < 64 .or. b2 > 126) call drainCsiSequence()
          k = 0
        end if
      end select
      return
    else if (b1 == iachar('O')) then
      b2 = getRawByte(25)
      if (b2 < 0) then
        k = 0
        return
      end if
      select case (b2)
      case (iachar('A'))
        k = keyUp
      case (iachar('B'))
        k = keyDown
      case (iachar('C'))
        k = keyRight
      case (iachar('D'))
        k = keyLeft
      case (iachar('a'))
        k = keyShiftUp
      case (iachar('b'))
        k = keyShiftDown
      case (iachar('c'))
        k = keyShiftRight
      case (iachar('d'))
        k = keyShiftLeft
      case (iachar('H'))
        k = keyHome
      case (iachar('F'))
        k = keyEnd
      case default
        call drainCsiSequence()
        k = 0
      end select
      return
    end if

    call ungetRawByte(b1)
    k = keyEsc
  end function halKeyboardGetKey

  function halKeyboardPollKey() result(k)
    integer :: k
    k = halKeyboardGetKey()
  end function halKeyboardPollKey

  function halKeyboardCheckKey() result(res)
    integer :: res
    type(pollfd) :: pfd
    integer(c_int) :: rc
    if (keyHead < keyTail) then
      res = 1
      return
    end if
    pfd%fd = 0_c_int
    pfd%events = POLLIN
    pfd%revents = 0_c_int16_t
    rc = poll(pfd, 1_c_long, 0_c_int)
    if (rc > 0 .and. iand(pfd%revents, POLLIN) /= 0) then
      res = 1
    else
      res = 0
    end if
  end function halKeyboardCheckKey

  function halKeyboardWaitKey() result(k)
    integer :: k
    do
      k = halKeyboardGetKey()
      if (k /= 0) return
      call c_usleep(10000_c_int32_t)
    end do
  end function halKeyboardWaitKey
end module se_hal
