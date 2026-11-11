! se_plugin_mgr.f90 - Built-in plugins, Plugin Palette, and Manager UI
! Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.
module se_plugin_mgr
  use se_constants
  use se_buffer
  use se_hal
  use se_beautify
  use se_ui_modal
  use se_ui_render
  implicit none
  public

contains

  subroutine runRot13Line()
    integer :: i, c
    character :: ch

    do i = 1, activeLineLen
      ch = activeLineBuf(i:i)
      c = iachar(ch)
      if (c >= iachar('a') .and. c <= iachar('z')) then
        activeLineBuf(i:i) = achar(iachar('a') + mod(c - iachar('a') + 13, 26))
      else if (c >= iachar('A') .and. c <= iachar('Z')) then
        activeLineBuf(i:i) = achar(iachar('A') + mod(c - iachar('A') + 13, 26))
      end if
    end do
    activeLineDirty = 1
    fileModified = 1
    call packLine(curRow)
  end subroutine runRot13Line

  subroutine runWordCount()
    integer :: tot, words, chars, r, i, l
    character(len=:), allocatable :: s
    character :: ch
    logical :: inWord
    character(len=128) :: msg

    call packLine(curRow)
    tot = getTotalLines()
    words = 0
    chars = 0

    do r = 0, tot - 1
      call getLineText(r, s)
      l = len(s)
      chars = chars + l
      inWord = .false.
      do i = 1, l
        ch = s(i:i)
        if (ch == ' ' .or. ch == achar(9)) then
          inWord = .false.
        else if (.not. inWord) then
          inWord = .true.
          words = words + 1
        end if
      end do
    end do

    write(msg, '("Lines: ", I0, "  Words: ", I0, "  Chars: ", I0)') &
      tot, words, chars
    call modalAlert("Document Statistics", trim(msg), "")
  end subroutine runWordCount

  subroutine showPluginPalette()
    call showPluginPaletteCtx(0)
  end subroutine showPluginPalette

  subroutine showPluginPaletteCtx(ctx)
    integer, intent(in) :: ctx
    integer :: activeRows, activeCols, top, left, k, sel, i
    character(len=50) :: title
    character(len=64) :: lineStr
    character :: marker
    character(len=13) :: names(3)
    character(len=30) :: descs(3)

    names(1) = "WORDCNT      "
    descs(1) = "Modal Dialog Summary"
    names(2) = "ROT13        "
    descs(2) = "Mutates Active Document"
    names(3) = "BEAUTIFY     "
    descs(3) = "Mutates Active Document"

    call halConsoleGetSize(activeRows, activeCols)
    top = 1
    if (activeRows > 9) top = ((activeRows - 9) / 2) + 1
    left = 1
    if (activeCols > 50) left = ((activeCols - 50) / 2) + 1

    select case (ctx)
    case (0)
      title = "        Plugins for Editor (Run Plugin)         "
    case (1)
      title = "          All Available Installed Plugins       "
    case (2)
      title = "       Plugins with Configurable Settings       "
    case (3)
      title = "        Plugins with Far RAM Memory Usage       "
    case (4)
      title = "            Installed Plugin Catalog            "
    case (5)
      title = "       Plugins with Embedded Documentation      "
    case default
      title = "          All Available Installed Plugins       "
    end select

    sel = 0
    call halConsoleSetCursorVis(0)

    do
      call modalDrawFrame(top, left, 50, 9, title)

      do i = 0, 2
        if (i == sel) then
          marker = '>'
        else
          marker = ' '
        end if
        write(lineStr, '(A1, "[", I1, "] ", A13, A)') &
          marker, i, names(i + 1), trim(descs(i + 1))
        call modalDrawRowLeft(top + 3 + i, left, 50, trim(lineStr))
      end do

      call modalDrawHorizBorder(top + 6, left, 50)
      call modalDrawRowCentered(top + 7, left, 50, &
        " [Up]   [Down]=Select  [Enter]=Exec  [ESC]=Exit ")
      call halConsoleFlush()

      k = halKeyboardWaitKey()
      if (k == keyEsc .or. k == keyCtrlP .or. &
          k == iachar('q') .or. k == iachar('Q')) then
        if (isSplashScreen == 0) then
          call halConsoleSetCursorVis(1)
          call renderAllLines()
        end if
        return
      else if (k == keyUp) then
        if (sel > 0) then
          sel = sel - 1
        else
          sel = 2
        end if
      else if (k == keyDown .or. k == keyTab) then
        sel = mod(sel + 1, 3)
      else if (k >= iachar('0') .and. k <= iachar('2')) then
        sel = k - iachar('0')
        exit
      else if (k == keyEnter) then
        exit
      end if
    end do

    if (isSplashScreen == 0) then
      call halConsoleSetCursorVis(1)
    end if

    select case (sel)
    case (0)
      if (isSplashScreen == 0) call renderAllLines()
      call runWordCount()
    case (1)
      call runRot13Line()
      if (isSplashScreen == 0) call renderAllLines()
    case (2)
      if (isSplashScreen == 0) then
        call renderAllLines()
        call beautifyAssemblyBuffer()
        call modalNotifyStatus("Beautifier Complete", &
          "Assembly lines reformatted.")
        call renderAllLines()
      end if
    end select
  end subroutine showPluginPaletteCtx

  subroutine pluginManagerUI()
    integer :: prevSplash, k
    character(len=64) :: lines(11)

    prevSplash = isSplashScreen
    isSplashScreen = 1
    call halConsoleSetCursorVis(0)

    lines(1)  = "          Installed Plugin Subsystem"
    lines(2)  = ""
    lines(3)  = "  Slot 0 : WORDCNT  (Document Statistics) [Active]"
    lines(4)  = "  Slot 1 : ROT13    (ROT13 Cipher)        [Active]"
    lines(5)  = "  Slot 2 : BEAUTIFY (Z80 Formatter)       [Active]"
    lines(6)  = "  Slot 3 : [Empty Slot]"
    lines(7)  = ""
    lines(8)  = "  Status : Builtin Linux 64-Bit Subsystem"
    lines(9)  = "  Notice : All core plugins are permanently resident."
    lines(10) = ""
    lines(11) = "              Press any key to return"

    do
      call renderCenteredTextBlock(lines, 11, 54)
      k = halKeyboardWaitKey()
      if (k == keyCtrlP) then
        call showPluginPalette()
        cycle
      end if
      exit
    end do

    call clearScreen()
    isSplashScreen = prevSplash
    if (prevSplash == 0) then
      call halConsoleSetCursorVis(1)
      call renderAllLines()
    end if
  end subroutine pluginManagerUI
end module se_plugin_mgr
