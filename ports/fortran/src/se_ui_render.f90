! se_ui_render.f90 - Universal Status Bar, Viewport, and Canonical Layouts
! Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.
module se_ui_render
  use se_constants
  use se_config
  use se_buffer
  use se_hal
  use se_block
  use se_ui_modal
  implicit none
  public

  integer, save :: activeRows = rows24
  integer, save :: activeCols = cols80
  integer, save :: activeTextRows = textRows24
  integer, save :: isSplashScreen = 1
  integer, save :: exitFlag = 0

contains

  function getExitFlag() result(f)
    integer :: f
    f = exitFlag
  end function getExitFlag

  subroutine setExitFlag(val)
    integer, intent(in) :: val
    exitFlag = val
  end subroutine setExitFlag

  function getIsSplashScreen() result(f)
    integer :: f
    f = isSplashScreen
  end function getIsSplashScreen

  subroutine setIsSplashScreen(val)
    integer, intent(in) :: val
    isSplashScreen = val
  end subroutine setIsSplashScreen

  subroutine getActiveDims(outRows, outCols)
    integer, intent(out) :: outRows, outCols
    outRows = activeRows
    outCols = activeCols
  end subroutine getActiveDims

  subroutine getActiveDimsWithText(outRows, outCols, outTextRows)
    integer, intent(out) :: outRows, outCols, outTextRows
    outRows = activeRows
    outCols = activeCols
    outTextRows = activeTextRows
  end subroutine getActiveDimsWithText

  subroutine setActiveDims(newRows, newCols)
    integer, intent(in) :: newRows, newCols
    activeRows = newRows
    activeCols = newCols
    if (newRows > 1) then
      activeTextRows = newRows - 1
    else
      activeTextRows = 1
    end if
  end subroutine setActiveDims

  subroutine clearScreen()
    call halConsoleSetAttr(attrNormal)
    call halConsoleClear()
  end subroutine clearScreen

  subroutine locateCursor()
    integer :: screenRow, screenCol, visCol

    if (isSplashScreen /= 0) return

    screenRow = 1 + (curRow - viewTopRow)
    if (screenRow < 1) screenRow = 1
    if (screenRow > activeTextRows) screenRow = activeTextRows

    visCol = calcVisualCol()
    screenCol = 1 + (visCol - viewLeftCol)
    if (screenCol < 1) screenCol = 1
    if (screenCol > activeCols) screenCol = activeCols

    call halConsoleLocate(screenRow, screenCol)
  end subroutine locateCursor

  subroutine renderLine(docRow)
    integer, intent(in) :: docRow
    integer :: rel, screenRow, lineLen, tabW, maxVis, panLeft, visCol, printed
    integer :: i, s, spaces
    character(len=:), allocatable :: text
    character :: ch
    logical :: inInv, wantInv, rowInBlk, blkOff, charInv, edgeInv, mf

    if (docRow < viewTopRow) return
    rel = docRow - viewTopRow
    if (rel >= activeTextRows) return

    screenRow = rel + 1
    if (docRow >= docLineCount) then
      call halConsoleSetAttr(attrNormal)
      call halConsoleLocate(screenRow, 1)
      call halConsolePutc('~')
      call halConsoleClearEol()
      return
    end if

    call halConsoleLocate(screenRow, 1)
    call getLineText(docRow, text)
    lineLen = len(text)
    tabW = gConfig%tabWidth
    if (tabW <= 0) tabW = 8

    maxVis = activeCols
    panLeft = viewLeftCol
    visCol = 0
    printed = 0
    inInv = .false.
    blkOff = (blockMode == blockModeOff)
    rowInBlk = isLineInBlock(docRow)

    do i = 1, lineLen
      if (printed >= maxVis) exit
      ch = text(i:i)
      wantInv = (.not. blkOff .and. rowInBlk .and. isCharInBlock(docRow, i - 1))

      if (ch == achar(9)) then
        spaces = tabW - mod(visCol, tabW)
        do s = 1, spaces
          if (visCol >= panLeft .and. printed < maxVis) then
            mf = (s < spaces .or. i < lineLen)
            edgeInv = blkOff .and. ((panLeft > 0 .and. printed == 0) .or. &
                                    (printed + 1 == maxVis .and. mf))
            charInv = wantInv .or. edgeInv
            if (charInv .and. .not. inInv) then
              call halConsoleSetAttr(attrInverse)
              inInv = .true.
            else if (.not. charInv .and. inInv) then
              call halConsoleSetAttr(attrNormal)
              inInv = .false.
            end if
            call halConsolePutc(' ')
            printed = printed + 1
          end if
          visCol = visCol + 1
        end do
      else
        if (visCol >= panLeft .and. printed < maxVis) then
          mf = (i < lineLen)
          edgeInv = blkOff .and. ((panLeft > 0 .and. printed == 0) .or. &
                                  (printed + 1 == maxVis .and. mf))
          charInv = wantInv .or. edgeInv
          if (charInv .and. .not. inInv) then
            call halConsoleSetAttr(attrInverse)
            inInv = .true.
          else if (.not. charInv .and. inInv) then
            call halConsoleSetAttr(attrNormal)
            inInv = .false.
          end if
          call halConsolePutc(ch)
          printed = printed + 1
        end if
        visCol = visCol + 1
      end if
    end do

    if (inInv) then
      call halConsoleSetAttr(attrNormal)
    end if
    if (printed < maxVis) then
      call halConsoleClearEol()
    end if
  end subroutine renderLine

  subroutine renderAllLines()
    integer :: r
    do r = 0, activeTextRows - 1
      call renderLine(viewTopRow + r)
    end do
    call renderStatusBar()
    call locateCursor()
  end subroutine renderAllLines

  subroutine renderStatusBar()
    character(len=maxFilenameLen) :: rawName
    character(len=64) :: geomStr, fmtStr, field4, field5
    character(len=4) :: totStr
    character(len=3) :: colStr
    character(len=128) :: coreStr
    character(len=256) :: fullBar
    integer :: visCol, curLineNum, totDisp, slashPos, chars, lines
    integer :: sr, sc, er, ec, coreLen, leftPad, rightPad, i

    rawName = "(Untitled)"
    if (len_trim(currentFilename) > 0) then
      slashPos = index(currentFilename, "/", back=.true.)
      if (slashPos > 0) then
        rawName = currentFilename(slashPos + 1:)
      else
        rawName = currentFilename
      end if
    end if

    if (fileModified /= 0) then
      if (len_trim(rawName) > 13) rawName = rawName(1:13)
      rawName = trim(rawName) // "*"
    else if (len_trim(rawName) > 14) then
      rawName = rawName(1:14)
    end if

    if (activeCols == cols120 .and. activeRows == rows40) then
      geomStr = "120x40"
    else if (activeCols /= cols80 .or. activeRows /= rows24) then
      write(geomStr, '(I3, "x", I0)') activeCols, activeRows
    else
      geomStr = " 80x24"
    end if

    if (isLoadingFile /= 0) then
      fmtStr = "     "
    else if (fileFormat == fmtCPM) then
      fmtStr = "CP/M "
    else
      fmtStr = "Linux"
    end if

    if (isSplashScreen /= 0) then
      field4 = ""
    else if (blockMode == blockModeSelecting) then
      sr = normStartRow
      sc = normStartCol
      er = normEndRow
      ec = normEndCol
      if (sr == er) then
        chars = ec - sc
        if (chars < 0) chars = 0
        if (chars == 1) then
          field4 = "Sel: 1 char"
        else
          write(field4, '("Sel: ", I0, " chars")') chars
        end if
      else
        lines = er - sr
        if (ec > 0) then
          lines = lines + 1
        else if (lines == 0) then
          lines = 1
        end if
        if (lines == 1) then
          field4 = "Sel: 1 line"
        else
          write(field4, '("Sel: ", I0, " lines")') lines
        end if
      end if
    else if (blockMode == blockModeSolidified) then
      sr = normStartRow
      sc = normStartCol
      er = normEndRow
      ec = normEndCol
      if (sr == er) then
        chars = ec - sc
        if (chars < 0) chars = 0
        if (chars == 1) then
          field4 = "Block: 1 char"
        else if (chars >= 100) then
          write(field4, '("Block: ", I0, "c")') chars
        else
          write(field4, '("Block: ", I0, " chars")') chars
        end if
      else
        lines = er - sr
        if (ec > 0) then
          lines = lines + 1
        else if (lines == 0) then
          lines = 1
        end if
        if (lines == 1) then
          field4 = "Block: 1 line"
        else if (lines >= 100) then
          write(field4, '("Block: ", I0, "L")') lines
        else
          write(field4, '("Block: ", I0, " lines")') lines
        end if
      end if
    else if (viewLeftCol > 0) then
      write(field4, '("[Pan +", I0, "]")') viewLeftCol
    else if (insertMode == 0) then
      field4 = "Overwrite mode"
    else
      field4 = "^K: Editor keys"
    end if

    visCol = calcVisualCol()
    if (visCol > 999) visCol = 999
    curLineNum = curRow + 1
    if (curLineNum > 9999) curLineNum = 9999
    totDisp = docLineCount
    if (totDisp < 1) totDisp = 1
    if (totDisp > 9999) totDisp = 9999

    if (isLoadingFile /= 0) then
      field5 = "Line    1/---- Col   0"
    else
      totStr = ""
      colStr = ""
      write(totStr, '(I0)') totDisp
      write(colStr, '(I0)') visCol
      write(field5, '("Line ", I4, "/", A4, " Col ", A3)') &
        curLineNum, totStr, colStr
    end if

    write(coreStr, '("| ", A14, " | ", A6, " | ", A5, " | ", A15, " | ", &
      & A22, " |")') &
      rawName(1:14), geomStr(1:6), fmtStr(1:5), field4(1:15), field5(1:22)

    coreLen = len(coreStr)
    leftPad = 0
    if (activeCols > coreLen) leftPad = (activeCols - coreLen) / 2
    rightPad = activeCols - (coreLen + leftPad)
    if (rightPad < 0) rightPad = 0

    fullBar = ""
    do i = 1, leftPad
      fullBar(i:i) = ' '
    end do
    fullBar(leftPad + 1:leftPad + coreLen) = coreStr
    do i = leftPad + coreLen + 1, leftPad + coreLen + rightPad
      fullBar(i:i) = ' '
    end do

    call halConsoleLocate(activeRows, 1)
    call halConsoleSetAttr(attrInverse)
    call halConsolePuts(fullBar(1:activeCols))
    call halConsoleSetAttr(attrNormal)
  end subroutine renderStatusBar

  subroutine renderCenteredTextBlock(lines, lineCount, blockWidth)
    integer, intent(in) :: lineCount, blockWidth
    character(len=*), intent(in) :: lines(lineCount)
    integer :: availRows, topRow, leftCol, r, i
    character(len=256) :: curLine

    availRows = activeRows - 1
    if (availRows < 1) availRows = 23

    topRow = 1
    if (availRows > lineCount) then
      topRow = ((availRows - lineCount) / 2) + 1
    end if

    leftCol = 2
    if (activeCols > blockWidth) then
      leftCol = ((activeCols - blockWidth) / 2) + 1
      if (leftCol < 2) leftCol = 2
    end if

    call clearScreen()
    do r = 1, availRows
      call halConsoleLocate(r, 1)
      call halConsolePutc('~')
      if (r >= topRow .and. r < topRow + lineCount) then
        curLine = lines(r - topRow + 1)
        if (trim(curLine) == "=" .or. trim(curLine) == "-") then
          do i = 1, activeCols - 1
            call halConsolePutc(curLine(1:1))
          end do
        else if (len_trim(curLine) > 0) then
          call halConsoleLocate(r, leftCol)
          call halConsolePuts(trim(curLine))
        end if
      end if
      call halConsoleClearEol()
    end do
    call renderStatusBar()
  end subroutine renderCenteredTextBlock

  subroutine showAboutScreen()
    integer :: prevSplash, k
    character(len=64) :: aboutLines(9)

    prevSplash = isSplashScreen
    isSplashScreen = 1
    call halConsoleSetCursorVis(0)

    aboutLines(1) = "               SE - Screen Editor"
    aboutLines(2) = "      version 1.2.1 (2026-11-04) (Fortran)"
    aboutLines(3) = "                 by Dean Jenkins"
    aboutLines(4) = ""
    aboutLines(5) = "  Google Antigravity 2.26.0 & Gemini 3.8 FLASH"
    aboutLines(6) = ""
    aboutLines(7) = "   Open source software under the MIT License"
    aboutLines(8) = ""
    aboutLines(9) = "            Press any key to continue"

    call renderCenteredTextBlock(aboutLines, 9, 48)
    k = halKeyboardWaitKey()

    call clearScreen()
    isSplashScreen = prevSplash
    if (prevSplash == 0) then
      call halConsoleSetCursorVis(1)
      call renderAllLines()
    else
      call halConsoleSetCursorVis(0)
    end if
  end subroutine showAboutScreen

  subroutine showMemInfoScreen()
    integer :: prevSplash, k
    character(len=64) :: memLines(6)

    prevSplash = isSplashScreen
    isSplashScreen = 1
    call halConsoleSetCursorVis(0)

    memLines(1) = "          SE - Extended Memory Map"
    memLines(2) = ""
    memLines(3) = "       Free Virtual Slots: 4096"
    memLines(4) = "       Free Document Buffer: 512 KB"
    memLines(5) = ""
    memLines(6) = "          Press any key to continue"

    call renderCenteredTextBlock(memLines, 6, 46)
    k = halKeyboardWaitKey()

    call clearScreen()
    isSplashScreen = prevSplash
    if (prevSplash == 0) then
      call halConsoleSetCursorVis(1)
      call renderAllLines()
    else
      call halConsoleSetCursorVis(0)
    end if
  end subroutine showMemInfoScreen

  subroutine showHelpScreen()
    integer :: prevSplash, k
    character(len=80) :: helpLines(18)

    prevSplash = isSplashScreen
    isSplashScreen = 1
    call halConsoleSetCursorVis(0)

    helpLines(1)  = "="
    helpLines(2)  = "                               EDITOR MODE KEYS"
    helpLines(3)  = "="
    helpLines(4)  = "  FILE & SYSTEM:"
    helpLines(5)  = "    Ctrl+O           Open file screen        " // &
                    "Ctrl+S          Save file screen"
    helpLines(6)  = "    Ctrl+W           Close file to splash    " // &
                    "Ctrl+Q          Quit to OS"
    helpLines(7)  = "    Ctrl+K           Help / Solidify block   " // &
                    "Ctrl+P          Plugins pop-up"
    helpLines(8)  = "    Ctrl+Z           Plugin Manager          " // &
                    "Ctrl+Y          Beautify text"
    helpLines(9)  = "  NAVIGATION & SEARCH:"
    helpLines(10) = "    Arrow Keys       Move Up/Down/Left/Right " // &
                    "Ctrl+A / Home   Start of line"
    helpLines(11) = "    Ctrl+U / PgUp    Page Up                 " // &
                    "Ctrl+E / End    End of line"
    helpLines(12) = "    Ctrl+V / PgDn    Page Down               " // &
                    "Ctrl+T          Top of file"
    helpLines(13) = "    Ctrl+J           Goto line number        " // &
                    "Ctrl+G          Bottom of file"
    helpLines(14) = "    Ctrl+F           Find text               " // &
                    "Ctrl+R          Replace text"
    helpLines(15) = "    Ctrl+N           Repeat last search"
    helpLines(16) = "  BLOCK OPERATIONS: [Ctrl+B] Toggle/Select  " // &
                    "[Ctrl+C] Copy  [Ctrl+X] Cut"
    helpLines(17) = "                    [Ctrl+D] Delete Block   " // &
                    "[Ctrl+K] Block Menu Pop-up"
    helpLines(18) = "                    Press any key to continue"

    call renderCenteredTextBlock(helpLines, 18, 76)
    k = halKeyboardWaitKey()

    call clearScreen()
    isSplashScreen = prevSplash
    if (prevSplash == 0) then
      call halConsoleSetCursorVis(1)
      call renderAllLines()
    else
      call halConsoleSetCursorVis(0)
    end if
  end subroutine showHelpScreen

  subroutine showConfigScreen()
    integer :: prevSplash, k, res
    logical :: cfgSaved
    character(len=80) :: cfgLines(11)
    character(len=40) :: statusVal, geomVal, ramVal, linesVal, tabVal

    prevSplash = isSplashScreen
    isSplashScreen = 1
    call halConsoleSetCursorVis(0)
    cfgSaved = .false.

    do
      if (cfgSaved) then
        statusVal = "[Saved to local drive (SE.CFG)]"
      else if (gConfig%configLoaded /= 0) then
        statusVal = "[Loaded from local drive (SE.CFG)]"
      else
        statusVal = "[Default (No SE.CFG found)]"
      end if

      select case (gConfig%screenMode)
      case (mode120x40)
        geomVal = "[120x40 (Modern Default)]"
      case (modeNative)
        geomVal = "[Native (Dynamic Console)]"
      case default
        geomVal = "[80x24 (Classic Terminal)]"
      end select

      select case (gConfig%ramdriveMode)
      case (ramdrvModeOverwrite)
        ramVal = "[Overwrite]"
      case (ramdrvModeHibernate)
        ramVal = "[Hibernate]"
      case default
        ramVal = "[Protected]"
      end select

      if (gConfig%linesMode /= 0) then
        linesVal = "[32K (32,768 Lines)]"
      else
        linesVal = "[16K (16,384 Lines)]"
      end if

      if (gConfig%tabWidth == 8) then
        tabVal = "[8 Spaces (Default)]"
      else
        tabVal = "[4 Spaces]"
      end if

      cfgLines(1) = "            SE - Screen Editor Configuration"
      cfgLines(2) = ""
      cfgLines(3) = " Config Status      : " // trim(statusVal)
      cfgLines(4) = ""
      cfgLines(5) = " 1. Screen Geometry : " // trim(geomVal)
      cfgLines(6) = " 2. RAM Drive Mode   : " // trim(ramVal)
      cfgLines(7) = " 3. Max Doc Lines   : " // trim(linesVal)
      cfgLines(8) = " 4. Tab Width       : " // trim(tabVal)
      cfgLines(9) = " 5. Plugin Manager  : [Builtin]"
      cfgLines(10) = ""
      cfgLines(11) = "     [1-5]=Toggle Option   [S]=Save Config   [ESC]=Exit"

      call renderCenteredTextBlock(cfgLines, 11, 56)

      k = halKeyboardWaitKey()
      if (k == keyEsc .or. k == keyEnter .or. &
          k == iachar('q') .or. k == iachar('Q')) then
        exit
      else if (k == iachar('1')) then
        call clearScreen()
        if (gConfig%screenMode == mode80x24) then
          gConfig%screenMode = mode120x40
          call setActiveDims(rows40, cols120)
        else
          gConfig%screenMode = mode80x24
          call setActiveDims(rows24, cols80)
        end if
      else if (k == iachar('2')) then
        select case (gConfig%ramdriveMode)
        case (ramdrvModeProtected)
          gConfig%ramdriveMode = ramdrvModeHibernate
        case (ramdrvModeHibernate)
          gConfig%ramdriveMode = ramdrvModeOverwrite
        case default
          gConfig%ramdriveMode = ramdrvModeProtected
        end select
      else if (k == iachar('3')) then
        if (gConfig%linesMode /= 0) then
          gConfig%linesMode = 0
        else
          gConfig%linesMode = 1
        end if
      else if (k == iachar('4')) then
        if (gConfig%tabWidth == 4) then
          gConfig%tabWidth = 8
        else
          gConfig%tabWidth = 4
        end if
      else if (k == iachar('s') .or. k == iachar('S')) then
        res = configSave()
        cfgSaved = .true.
      end if
    end do

    call clearScreen()
    isSplashScreen = prevSplash
    if (prevSplash == 0) then
      call halConsoleSetCursorVis(1)
      call renderAllLines()
    else
      call halConsoleSetCursorVis(0)
    end if
  end subroutine showConfigScreen
end module se_ui_render
