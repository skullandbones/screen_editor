! se_editor.f90 - Core editing engine, navigation, and key dispatch
! Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.
module se_editor
  use se_constants
  use se_config
  use se_hal
  use se_buffer
  use se_block
  use se_fileio
  use se_search
  use se_beautify
  use se_plugin_mgr
  use se_ui_modal
  use se_ui_browser
  use se_ui_render
  implicit none
  public

contains

  subroutine editorSyncGeometry()
    integer :: rows, cols
    call halConsoleGetSize(rows, cols)
    if (rows < 10) rows = rows24
    if (cols < 40) cols = cols80
    call setActiveDims(rows, cols)
  end subroutine editorSyncGeometry

  subroutine editorApplyWinch()
    integer :: nr, nc, r, c
    call halConsoleGetNativeSize(nr, nc)
    if (gConfig%screenMode == modeNative) then
      r = nr
      c = nc
      if (r < rows24) r = rows24
      if (c < cols80) c = cols80
      call setActiveDims(r, c)
    else if (gConfig%screenMode == mode120x40) then
      call setActiveDims(rows40, cols120)
    else
      call setActiveDims(rows24, cols80)
    end if
    call constrainCursorViewport()
  end subroutine editorApplyWinch

  subroutine constrainCursorViewport()
    integer :: activeRows, activeCols, textRows, maxVisRow, tot
    call halConsoleGetSize(activeRows, activeCols)
    textRows = activeRows - 1
    tot = getTotalLines()
    if (tot == 0) return

    if (textRows > 1) then
      maxVisRow = viewTopRow + textRows - 1
    else
      maxVisRow = viewTopRow
    end if

    if (maxVisRow >= tot) maxVisRow = tot - 1

    if (curRow > maxVisRow) then
      call packLine(curRow)
      curRow = maxVisRow
      call unpackLine(curRow)
    end if

    if (curRow < viewTopRow) then
      call packLine(curRow)
      curRow = viewTopRow
      call unpackLine(curRow)
    end if

    call adjustColToTarget()
  end subroutine constrainCursorViewport

  subroutine editorInit()
    call editorApplyWinch()
    call setIsSplashScreen(1)
    call setExitFlag(0)
    call setBlockBounds(blockModeOff, 0, 0, 0, 0)
  end subroutine editorInit

  subroutine moveUp()
    integer :: newRow, activeRows, activeCols
    logical :: scrolled, panned
    if (curRow == 0) then
      call renderStatusBar()
      call locateCursor()
      return
    end if
    call packLine(curRow)
    newRow = curRow - 1
    scrolled = .false.
    curRow = newRow
    if (newRow < viewTopRow) then
      viewTopRow = newRow
      scrolled = .true.
    end if

    call unpackLine(newRow)
    call adjustColToTarget()
    call halConsoleGetSize(activeRows, activeCols)
    panned = (updateHorizontalPan(activeCols) /= 0)

    if (blockMode == blockModeSelecting) then
      call updateSelectingBlockCursor()
    end if

    if (scrolled .or. panned .or. blockMode == blockModeSelecting) then
      call renderAllLines()
    else
      call renderStatusBar()
      call locateCursor()
    end if
  end subroutine moveUp

  subroutine moveDown()
    integer :: tot, newRow, textRows, activeRows, activeCols
    logical :: scrolled, panned
    tot = getTotalLines()
    if (curRow + 1 >= tot) then
      call renderStatusBar()
      call locateCursor()
      return
    end if

    call packLine(curRow)
    newRow = curRow + 1
    call halConsoleGetSize(activeRows, activeCols)
    textRows = activeRows - 1
    scrolled = .false.

    curRow = newRow
    if (newRow >= viewTopRow + textRows) then
      viewTopRow = newRow + 1 - textRows
      scrolled = .true.
    end if

    call unpackLine(newRow)
    call adjustColToTarget()
    panned = (updateHorizontalPan(activeCols) /= 0)

    if (blockMode == blockModeSelecting) then
      call updateSelectingBlockCursor()
    end if

    if (scrolled .or. panned .or. blockMode == blockModeSelecting) then
      call renderAllLines()
    else
      call renderStatusBar()
      call locateCursor()
    end if
  end subroutine moveDown

  subroutine moveLeft()
    integer :: newRow, activeRows, activeCols
    logical :: scrolled, panned
    call halConsoleGetSize(activeRows, activeCols)

    if (curCol > 0) then
      curCol = curCol - 1
      targetVisCol = calcVisualCol()
      panned = (updateHorizontalPan(activeCols) /= 0)
      if (blockMode == blockModeSelecting) then
        call updateSelectingBlockCursor()
      end if
      if (panned .or. blockMode == blockModeSelecting) then
        call renderAllLines()
      else
        call renderStatusBar()
        call locateCursor()
      end if
    else if (curRow > 0) then
      call packLine(curRow)
      newRow = curRow - 1
      scrolled = .false.
      curRow = newRow
      if (newRow < viewTopRow) then
        viewTopRow = newRow
        scrolled = .true.
      end if
      call unpackLine(newRow)
      curCol = activeLineLen
      targetVisCol = calcVisualCol()
      panned = (updateHorizontalPan(activeCols) /= 0)
      if (blockMode == blockModeSelecting) then
        call updateSelectingBlockCursor()
      end if
      if (scrolled .or. panned .or. blockMode == blockModeSelecting) then
        call renderAllLines()
      else
        call renderStatusBar()
        call locateCursor()
      end if
    else
      call renderStatusBar()
      call locateCursor()
    end if
  end subroutine moveLeft

  subroutine moveRight()
    integer :: lineLen, tot, newRow, textRows, activeRows, activeCols
    logical :: scrolled, panned
    call halConsoleGetSize(activeRows, activeCols)
    lineLen = getLineLen(curRow)
    tot = getTotalLines()

    if (curCol < lineLen) then
      curCol = curCol + 1
      targetVisCol = calcVisualCol()
      panned = (updateHorizontalPan(activeCols) /= 0)
      if (blockMode == blockModeSelecting) then
        call updateSelectingBlockCursor()
      end if
      if (panned .or. blockMode == blockModeSelecting) then
        call renderAllLines()
      else
        call renderStatusBar()
        call locateCursor()
      end if
    else if (curRow + 1 < tot) then
      call packLine(curRow)
      newRow = curRow + 1
      textRows = activeRows - 1
      scrolled = .false.

      curRow = newRow
      curCol = 0
      targetVisCol = 0
      if (newRow >= viewTopRow + textRows) then
        viewTopRow = newRow + 1 - textRows
        scrolled = .true.
      end if

      call unpackLine(newRow)
      panned = (updateHorizontalPan(activeCols) /= 0)
      if (blockMode == blockModeSelecting) then
        call updateSelectingBlockCursor()
      end if
      if (scrolled .or. panned .or. blockMode == blockModeSelecting) then
        call renderAllLines()
      else
        call renderStatusBar()
        call locateCursor()
      end if
    else
      call renderStatusBar()
      call locateCursor()
    end if
  end subroutine moveRight

  subroutine pageUp()
    integer :: activeRows, activeCols, step, newRow, dummy
    if (curRow == 0) return
    call packLine(curRow)
    call halConsoleGetSize(activeRows, activeCols)
    if (activeRows > 2) then
      step = activeRows - 2
    else
      step = 1
    end if

    if (curRow > step) then
      newRow = curRow - step
    else
      newRow = 0
    end if

    curRow = newRow
    if (viewTopRow > step) then
      viewTopRow = viewTopRow - step
    else
      viewTopRow = 0
    end if

    call unpackLine(newRow)
    call adjustColToTarget()
    dummy = updateHorizontalPan(activeCols)
    if (blockMode == blockModeSelecting) then
      call updateSelectingBlockCursor()
    end if
    call renderAllLines()
  end subroutine pageUp

  subroutine pageDown()
    integer :: activeRows, activeCols, step, tot, newRow, textRows, dummy
    tot = getTotalLines()
    if (curRow + 1 >= tot) return

    call packLine(curRow)
    call halConsoleGetSize(activeRows, activeCols)
    textRows = activeRows - 1
    if (textRows > 1) then
      step = textRows - 1
    else
      step = 1
    end if

    newRow = curRow + step
    if (newRow >= tot) newRow = tot - 1

    curRow = newRow
    if (newRow >= viewTopRow + textRows) then
      viewTopRow = newRow + 1 - textRows
    end if

    call unpackLine(newRow)
    call adjustColToTarget()
    dummy = updateHorizontalPan(activeCols)
    if (blockMode == blockModeSelecting) then
      call updateSelectingBlockCursor()
    end if
    call renderAllLines()
  end subroutine pageDown

  subroutine doCtrlAHome()
    integer :: activeRows, activeCols
    call halConsoleGetSize(activeRows, activeCols)
    curCol = 0
    targetVisCol = 0
    if (blockMode == blockModeSelecting) then
      call updateSelectingBlockCursor()
    end if
    if (updateHorizontalPan(activeCols) /= 0 .or. &
        blockMode == blockModeSelecting) then
      call renderAllLines()
    else
      call renderStatusBar()
      call locateCursor()
    end if
  end subroutine doCtrlAHome

  subroutine doCtrlEEnd()
    integer :: activeRows, activeCols
    call halConsoleGetSize(activeRows, activeCols)
    curCol = activeLineLen
    targetVisCol = calcVisualCol()
    if (blockMode == blockModeSelecting) then
      call updateSelectingBlockCursor()
    end if
    if (updateHorizontalPan(activeCols) /= 0 .or. &
        blockMode == blockModeSelecting) then
      call renderAllLines()
    else
      call renderStatusBar()
      call locateCursor()
    end if
  end subroutine doCtrlEEnd

  subroutine doCtrlTTop()
    call packLine(curRow)
    curRow = 0
    curCol = 0
    targetVisCol = 0
    viewTopRow = 0
    viewLeftCol = 0
    call unpackLine(0)
    if (blockMode == blockModeSelecting) then
      call updateSelectingBlockCursor()
    end if
    call renderAllLines()
  end subroutine doCtrlTTop

  subroutine doCtrlGBottom()
    integer :: tot, newRow, textRows, activeRows, activeCols
    call packLine(curRow)
    tot = getTotalLines()
    if (tot > 0) then
      newRow = tot - 1
    else
      newRow = 0
    end if

    call halConsoleGetSize(activeRows, activeCols)
    textRows = activeRows - 1

    curRow = newRow
    curCol = 0
    targetVisCol = 0
    viewLeftCol = 0
    if (tot > textRows) then
      viewTopRow = tot - textRows
    else
      viewTopRow = 0
    end if

    call unpackLine(newRow)
    if (blockMode == blockModeSelecting) then
      call updateSelectingBlockCursor()
    end if
    call renderAllLines()
  end subroutine doCtrlGBottom

  subroutine editorJumpToLine(target)
    integer, intent(in) :: target
    integer :: tot, clamped, newRow, textRows, half, activeRows, activeCols
    integer :: dummy
    if (target <= 0) return
    call halConsoleGetSize(activeRows, activeCols)
    call packLine(curRow)
    tot = getTotalLines()
    if (tot == 0) return
    clamped = target
    if (clamped > tot) clamped = tot
    newRow = clamped - 1
    textRows = activeRows - 1

    curRow = newRow
    curCol = 0
    targetVisCol = 0
    viewLeftCol = 0

    if (curRow < viewTopRow .or. curRow >= viewTopRow + textRows) then
      half = textRows / 2
      if (curRow > half) then
        viewTopRow = curRow - half
      else
        viewTopRow = 0
      end if
    end if

    call unpackLine(newRow)
    dummy = updateHorizontalPan(activeCols)
  end subroutine editorJumpToLine

  subroutine insertChar(c)
    character, intent(in) :: c
    integer :: col, activeRows, activeCols
    call halConsoleGetSize(activeRows, activeCols)

    if (insertMode /= 0) then
      if (activeLineLen >= maxInputLineChars) return
      col = curCol
      if (col > activeLineLen) col = activeLineLen
      if (col < activeLineLen) then
        activeLineBuf(col + 2:activeLineLen + 1) = &
          activeLineBuf(col + 1:activeLineLen)
      end if
      activeLineBuf(col + 1:col + 1) = c
      activeLineLen = activeLineLen + 1
      curCol = col + 1
    else
      col = curCol
      if (col >= maxInputLineChars) return
      if (col == activeLineLen) then
        activeLineBuf(col + 1:col + 1) = c
        activeLineLen = activeLineLen + 1
      else if (col < activeLineLen) then
        activeLineBuf(col + 1:col + 1) = c
      end if
      curCol = col + 1
    end if

    activeLineDirty = 1
    fileModified = 1
    targetVisCol = calcVisualCol()

    if (updateHorizontalPan(activeCols) /= 0) then
      call renderAllLines()
    else
      call renderLine(curRow)
      call renderStatusBar()
      call locateCursor()
    end if
  end subroutine insertChar

  subroutine doEnterSplit()
    integer :: col, i, textRows, newRow, avail, activeRows, activeCols
    integer :: r, indentLen
    character(len=maxLineChars) :: indent, nextLine
    character(len=:), allocatable :: fullLine

    call getLineText(curRow, fullLine)
    indent = ""
    indentLen = 0

    if (gConfig%autoIndent /= 0) then
      col = curCol
      if (col > len(fullLine)) col = len(fullLine)
      do i = 1, col
        if (fullLine(i:i) == ' ' .or. fullLine(i:i) == achar(9)) then
          indent(i:i) = fullLine(i:i)
          indentLen = i
        else
          exit
        end if
      end do
    end if

    col = curCol
    if (col > activeLineLen) col = activeLineLen

    nextLine = ""
    if (indentLen > 0) then
      nextLine(1:indentLen) = indent(1:indentLen)
    end if

    if (col < len(fullLine)) then
      avail = maxLineChars - indentLen
      if (len(fullLine) - col < avail) avail = len(fullLine) - col
      if (avail > 0) then
        nextLine(indentLen + 1:indentLen + avail) = &
          fullLine(col + 1:col + avail)
        indentLen = indentLen + avail
      end if
    end if

    activeLineLen = col
    activeLineDirty = 1
    call packLine(curRow)

    r = insertLineAt(curRow + 1, nextLine(1:indentLen))
    if (r == 0) then
      call halConsoleGetSize(activeRows, activeCols)
      textRows = activeRows - 1
      newRow = curRow + 1
      curRow = newRow
      if (newRow >= viewTopRow + textRows) then
        viewTopRow = newRow + 1 - textRows
      end if
      if (gConfig%autoIndent /= 0) then
        do i = 1, indentLen
          if (nextLine(i:i) /= ' ' .and. nextLine(i:i) /= achar(9)) exit
        end do
        curCol = i - 1
      else
        curCol = 0
      end if
      fileModified = 1

      call unpackLine(newRow)
      targetVisCol = calcVisualCol()
      r = updateHorizontalPan(activeCols)
      call renderAllLines()
    end if
  end subroutine doEnterSplit

  subroutine doBackspace()
    integer :: col, prevLen, curL, newRow, activeRows, activeCols, r
    character(len=:), allocatable :: curBytes

    call halConsoleGetSize(activeRows, activeCols)

    if (curCol > 0) then
      col = curCol
      if (col > activeLineLen) col = activeLineLen
      if (col > 0) then
        if (col < activeLineLen) then
          activeLineBuf(col:activeLineLen - 1) = &
            activeLineBuf(col + 1:activeLineLen)
        end if
        activeLineLen = activeLineLen - 1
        curCol = col - 1
        activeLineDirty = 1
        fileModified = 1
      end if
      targetVisCol = calcVisualCol()
      if (updateHorizontalPan(activeCols) /= 0) then
        call renderAllLines()
      else
        call renderLine(curRow)
        call renderStatusBar()
        call locateCursor()
      end if
    else if (curRow > 0) then
      prevLen = getLineLen(curRow - 1)
      curL = getLineLen(curRow)
      if (prevLen + curL <= maxInputLineChars) then
        call getLineText(curRow, curBytes)
        call packLine(curRow)
        r = deleteLineAt(curRow)
        newRow = curRow - 1
        curRow = newRow
        if (newRow < viewTopRow) viewTopRow = newRow

        call unpackLine(newRow)
        col = activeLineLen
        if (len(curBytes) > 0) then
          activeLineBuf(col + 1:col + len(curBytes)) = curBytes
          activeLineLen = col + len(curBytes)
        end if
        curCol = prevLen
        activeLineDirty = 1
        fileModified = 1

        call packLine(newRow)
        targetVisCol = calcVisualCol()
        r = updateHorizontalPan(activeCols)
        call renderAllLines()
      end if
    end if
  end subroutine doBackspace

  subroutine doDelete()
    integer :: curL, tot, activeRows, activeCols, r
    character(len=:), allocatable :: nextBytes

    call halConsoleGetSize(activeRows, activeCols)
    curL = activeLineLen
    tot = getTotalLines()

    if (curCol < curL) then
      if (curCol + 1 < curL) then
        activeLineBuf(curCol + 1:curL - 1) = activeLineBuf(curCol + 2:curL)
      end if
      activeLineLen = curL - 1
      activeLineDirty = 1
      fileModified = 1
      call renderLine(curRow)
      call renderStatusBar()
      call locateCursor()
    else if (curRow + 1 < tot) then
      call getLineText(curRow + 1, nextBytes)
      if (curL + len(nextBytes) <= maxInputLineChars) then
        curCol = curL
        if (len(nextBytes) > 0) then
          activeLineBuf(curL + 1:curL + len(nextBytes)) = nextBytes
          activeLineLen = curL + len(nextBytes)
        end if
        activeLineDirty = 1
        fileModified = 1

        call packLine(curRow)
        r = deleteLineAt(curRow + 1)
        targetVisCol = calcVisualCol()
        call renderAllLines()
      end if
    end if
  end subroutine doDelete

  subroutine doBlockMenuPopup()
    integer :: activeRows, activeCols, availRows, top, left, width, height
    integer :: innerW, pad, cnt, key, r, sr, er
    character(len=80) :: metrics, line5, line6, tStr
    character(len=20) :: numStr
    character(len=maxFilenameLen) :: fname

    if (blockMode == blockModeOff) return
    call normalizeBlockBounds()

    call halConsoleGetSize(activeRows, activeCols)
    width = 50
    height = 7
    availRows = activeRows - 1
    if (availRows > height) then
      top = ((availRows - height) / 2) + 1
    else
      top = 1
    end if
    if (activeCols > width) then
      left = ((activeCols - width) / 2) + 1
    else
      left = 1
    end if
    innerW = width - 2

    call modalDrawFrame(top, left, width, height, "Block Operations")

    if (blockMode == blockModeSolidified) then
      metrics = "Marked Block: "
    else
      metrics = "Selection: "
    end if

    if (normStartRow == normEndRow) then
      if (normEndCol >= normStartCol) then
        cnt = normEndCol - normStartCol
      else
        cnt = 0
      end if
      write(numStr, '(I0)') cnt
      metrics = trim(metrics) // trim(numStr)
      if (cnt == 1) then
        metrics = trim(metrics) // " char"
      else
        metrics = trim(metrics) // " chars"
      end if
    else
      cnt = normEndRow - normStartRow
      if (normEndCol > 0) cnt = cnt + 1
      write(numStr, '(I0)') cnt
      metrics = trim(metrics) // trim(numStr)
      if (cnt == 1) then
        metrics = trim(metrics) // " line"
      else
        metrics = trim(metrics) // " lines"
      end if
    end if

    if (len_trim(metrics) > innerW) then
      tStr = metrics(1:innerW)
    else
      tStr = trim(metrics)
    end if
    pad = (innerW - len_trim(tStr)) / 2
    call halConsoleLocate(top + 3, left + 1 + pad)
    call halConsolePuts(trim(tStr))

    if (blockMode == blockModeSolidified) then
      line5 = "[^C]=Copy Block      [^X]=Move Block"
    else
      line5 = "[Enter]=Lock/Set    [^C]=Copy    [^X]=Move"
    end if

    if (len_trim(line5) > innerW) then
      tStr = line5(1:innerW)
    else
      tStr = trim(line5)
    end if
    pad = (innerW - len_trim(tStr)) / 2
    call halConsoleLocate(top + 4, left + 1 + pad)
    call halConsolePuts(trim(tStr))

    line6 = "[^D]=Del  [^S]=Save  [^B]=Clear  [ESC]=Close"
    if (len_trim(line6) > innerW) then
      tStr = line6(1:innerW)
    else
      tStr = trim(line6)
    end if
    pad = (innerW - len_trim(tStr)) / 2
    call halConsoleLocate(top + 5, left + 1 + pad)
    call halConsolePuts(trim(tStr))

    call halConsoleSetCursorVis(0)

    do
      key = halKeyboardGetKey()
      if (key == 0) cycle

      if (key >= ichar('a') .and. key <= ichar('z')) then
        key = key - 32
      end if

      if (key == keyEsc) exit

      if (key == keyCtrlB .or. key == ichar('B')) then
        call cancelBlock()
        exit
      end if

      call solidifyBlock()

      if (key == keyEnter) exit

      if (key == keyCtrlC .or. key == ichar('C')) then
        if (doCopyBlock()) then
        end if
        exit
      end if

      if (key == keyCtrlX .or. key == ichar('X') .or. key == ichar('M')) then
        if (doCutBlock()) then
        end if
        exit
      end if

      if (key == keyCtrlD .or. key == ichar('D') .or. key == keyDel) then
        call doDeleteBlock()
        exit
      end if

      if (key == keyCtrlS .or. key == ichar('S')) then
        fname = uiBrowserSaveBlockDialog()
        if (len_trim(fname) > 0) then
          call packLine(curRow)
          sr = normStartRow
          er = normEndRow
          if (blockSaveToFile(trim(fname)) == 0) then
            call renderAllLines()
            call modalNotifyStatus("Save Complete", "Block saved to disk.")
            call renderAllLines()
          end if
        end if
        exit
      end if

      if (key == keyCtrlO .or. key == ichar('R')) then
        fname = uiBrowserInsertDialog()
        if (len_trim(fname) > 0) then
          call packLine(curRow)
          r = fileInsert(trim(fname))
        end if
        exit
      end if
    end do

    call halConsoleSetCursorVis(1)
    call renderAllLines()
  end subroutine doBlockMenuPopup

  subroutine modalGotoLine()
    integer :: targetLine
    if (modalPromptGotoLine(targetLine)) then
      call editorJumpToLine(targetLine)
    end if
    call halConsoleSetCursorVis(1)
    call renderAllLines()
  end subroutine modalGotoLine

  subroutine showSplashScreen()
    logical :: needRender
    integer :: k, res, targetLine
    character(len=80) :: screenLine, ramLine, plugLine, linesLine
    character(len=80) :: splashLines(22)
    character(len=maxFilenameLen) :: fname

    call setIsSplashScreen(1)
    call halConsoleSetCursorVis(0)
    needRender = .true.

    do
      if (gResizePending) then
        gResizePending = .false.
        call clearScreen()
        call editorApplyWinch()
        needRender = .true.
      end if

      if (needRender) then
        if (gConfig%screenMode == mode120x40) then
          screenLine = "Active Screen : [120x40 (Modern Default)]"
        else if (gConfig%screenMode == modeNative) then
          screenLine = "Active Screen : [Native (Dynamic Console)]"
        else
          screenLine = "Active Screen : [80x24 (Classic Terminal)]"
        end if

        ramLine = "RAM Drive     : [None Detected]"
        plugLine = "Plugin System : [Builtin]"

        if (gConfig%linesMode /= 0) then
          linesLine = "Max Lines     : [32,768 lines]"
        else
          linesLine = "Max Lines     : [16,384 lines]"
        end if

        splashLines(1)  = "           SE - Screen Editor"
        splashLines(2)  = ""
        splashLines(3)  = "  type   [E]  or  [Enter] to edit"
        splashLines(4)  = "  type   [N]              to new file"
        splashLines(5)  = "  type   [O]  or  [^O]    to open file"
        splashLines(6)  = "  type   [S]  or  [^S]    to save file"
        splashLines(7)  = "  type   [W]  or  [^W]    to close file"
        splashLines(8)  = "  type   [L]  or  [^L]    to goto line"
        splashLines(9)  = "  type   [A]              for about"
        splashLines(10) = "  type   [M]              for memory info"
        splashLines(11) = "  type   [P]              for plugins"
        splashLines(12) = "  type   [^P]             for context plugin menu"
        splashLines(13) = "  type   [C]              to configure"
        splashLines(14) = "  type   [1]              set 80x24"
        splashLines(15) = "  type   [2]              set 120x40"
        splashLines(16) = "  type   [3]              set native"
        splashLines(17) = "  type   [Q]  or  [^Q]    to exit"
        splashLines(18) = ""
        splashLines(19) = screenLine
        splashLines(20) = ramLine
        splashLines(21) = plugLine
        splashLines(22) = linesLine

        call renderCenteredTextBlock(splashLines, 22, 40)
        needRender = .false.
      end if

      k = halKeyboardGetKey()
      if (k == 0) cycle

      if (k == ichar('e') .or. k == ichar('E') .or. k == keyEnter) then
        call constrainCursorViewport()
        call clearScreen()
        call halConsoleSetCursorVis(1)
        call setIsSplashScreen(0)
        call renderAllLines()
        return
      else if (k == ichar('n') .or. k == ichar('N')) then
        call bufferResetEmpty()
        call clearScreen()
        call halConsoleSetCursorVis(1)
        call setIsSplashScreen(0)
        call renderAllLines()
        return
      else if (k == ichar('w') .or. k == ichar('W') .or. k == keyCtrlW) then
        res = modalConfirmSaveChanges()
        if (res /= modalResCancel) then
          call bufferResetEmpty()
        end if
        call setIsSplashScreen(1)
        call halConsoleSetCursorVis(0)
        needRender = .true.
      else if (k == ichar('l') .or. k == ichar('L') .or. k == keyCtrlL) then
        if (modalPromptGotoLine(targetLine)) then
          call editorJumpToLine(targetLine)
          call clearScreen()
          call halConsoleSetCursorVis(1)
          call setIsSplashScreen(0)
          call renderAllLines()
          return
        end if
        call setIsSplashScreen(1)
        call halConsoleSetCursorVis(0)
        needRender = .true.
      else if (k == ichar('1')) then
        call clearScreen()
        gConfig%screenMode = mode80x24
        call setActiveDims(rows24, cols80)
        call constrainCursorViewport()
        needRender = .true.
      else if (k == ichar('2')) then
        call clearScreen()
        gConfig%screenMode = mode120x40
        call setActiveDims(rows40, cols120)
        call constrainCursorViewport()
        needRender = .true.
      else if (k == ichar('3')) then
        call clearScreen()
        gConfig%screenMode = modeNative
        call editorApplyWinch()
        call constrainCursorViewport()
        needRender = .true.
      else if (k == ichar('q') .or. k == ichar('Q') .or. k == keyCtrlQ) then
        if (fileModified /= 0) then
          call clearScreen()
          call setIsSplashScreen(0)
          call halConsoleSetCursorVis(1)
          call renderAllLines()
        end if
        res = modalConfirmSaveChanges()
        if (res /= modalResCancel) then
          call setExitFlag(1)
          return
        end if
        if (fileModified /= 0) then
          call clearScreen()
          call setIsSplashScreen(0)
          call halConsoleSetCursorVis(1)
          call renderAllLines()
          return
        end if
        needRender = .true.
      else if (k == ichar('m') .or. k == ichar('M')) then
        call showMemInfoScreen()
        call setIsSplashScreen(1)
        call halConsoleSetCursorVis(0)
        needRender = .true.
      else if (k == ichar('c') .or. k == ichar('C')) then
        call showConfigScreen()
        call setIsSplashScreen(1)
        call halConsoleSetCursorVis(0)
        needRender = .true.
      else if (k == ichar('a') .or. k == ichar('A')) then
        call showAboutScreen()
        call setIsSplashScreen(1)
        call halConsoleSetCursorVis(0)
        needRender = .true.
      else if (k == ichar('p') .or. k == ichar('P')) then
        call pluginManagerUI()
        call setIsSplashScreen(1)
        call halConsoleSetCursorVis(0)
        needRender = .true.
      else if (k == keyCtrlP) then
        call showPluginPalette()
        call setIsSplashScreen(1)
        call halConsoleSetCursorVis(0)
        needRender = .true.
      else if (k == ichar('o') .or. k == ichar('O') .or. k == keyCtrlO) then
        res = modalConfirmSaveChanges()
        if (res /= modalResCancel) then
          fname = uiBrowserOpenDialog()
          if (len_trim(fname) > 0) then
            if (fileLoad(trim(fname)) == 0) then
              if (browserTargetLine > 0) then
                call editorJumpToLine(browserTargetLine)
                browserTargetLine = 0
              end if
              call clearScreen()
              call setIsSplashScreen(0)
              call halConsoleSetCursorVis(1)
              call renderAllLines()
              return
            end if
          end if
        end if
        call setIsSplashScreen(1)
        call halConsoleSetCursorVis(0)
        needRender = .true.
      else if (k == ichar('s') .or. k == ichar('S') .or. k == keyCtrlS) then
        fname = uiBrowserSaveDialog()
        if (len_trim(fname) > 0) then
          call packLine(curRow)
          if (fileSave(trim(fname), fileFormat) == 0) then
            call modalNotifyStatus("Save Complete", "Document saved to disk.")
          end if
        end if
        call setIsSplashScreen(1)
        call halConsoleSetCursorVis(0)
        needRender = .true.
      end if
    end do
  end subroutine showSplashScreen

  subroutine editorHandleKey(k)
    integer, intent(in) :: k
    integer :: res, r
    character(len=maxFilenameLen) :: fname

    if (k == 0) return

    select case (k)
    case (keyUp)
      call moveUp()
    case (keyDown)
      call moveDown()
    case (keyLeft)
      call moveLeft()
    case (keyRight)
      call moveRight()

    case (keyShiftUp)
      call startNewBlockAtCursor()
      call moveUp()
    case (keyShiftDown)
      call startNewBlockAtCursor()
      call moveDown()
    case (keyShiftLeft)
      call startNewBlockAtCursor()
      call moveLeft()
    case (keyShiftRight)
      call startNewBlockAtCursor()
      call moveRight()
    case (keyPgUp, keyCtrlU)
      call pageUp()
    case (keyPgDn, keyCtrlV)
      call pageDown()
    case (keyHome, keyCtrlA)
      call doCtrlAHome()
    case (keyEnd, keyCtrlE)
      call doCtrlEEnd()
    case (keyCtrlT)
      call doCtrlTTop()
    case (keyCtrlG)
      call doCtrlGBottom()

    case (keyEnter)
      if (blockMode == blockModeSelecting) then
        call solidifyBlock()
        call renderStatusBar()
        call locateCursor()
      else
        if (blockMode == blockModeSolidified) call cancelBlock()
        call doEnterSplit()
      end if

    case (keyBs, keyBsAlt)
      if (blockMode == blockModeSelecting) then
        call cancelBlock()
        call renderAllLines()
      else
        if (blockMode == blockModeSolidified) call cancelBlock()
        call doBackspace()
      end if

    case (keyDel, keyCtrlD)
      if (blockMode /= blockModeOff) then
        call doDeleteBlock()
        call renderAllLines()
      else
        call doDelete()
      end if

    case (keyIns)
      if (insertMode /= 0) then
        insertMode = 0
      else
        insertMode = 1
      end if
      call renderStatusBar()
      call locateCursor()

    case (keyCtrlB)
      call toggleBlockMode()
      call renderAllLines()

    case (keyCtrlC)
      if (doCopyBlock()) call renderAllLines()
    case (keyCtrlX)
      if (doCutBlock()) call renderAllLines()
    case (keyCtrlY)
      call beautifyBuffer()
    case (keyCtrlZ)
      call pluginManagerUI()
      call halConsoleSetCursorVis(1)
      call renderAllLines()
    case (keyCtrlF)
      if (doCtrlFFind()) then
        ! Match found & highlighted
      end if
    case (keyCtrlN)
      call doCtrlNNext()
    case (keyCtrlR)
      call doCtrlRReplace()
    case (keyCtrlP)
      if (len_trim(searchQuery) > 0) then
        call doCtrlPPrev()
      else
        call showPluginPalette()
      end if
    case (keyCtrlL)
      call modalGotoLine()

    case (keyCtrlO)
      if (blockMode /= blockModeOff) then
        if (blockMode == blockModeSelecting) call solidifyBlock()
        fname = uiBrowserInsertDialog()
        if (len_trim(fname) > 0) then
          call packLine(curRow)
          r = fileInsert(trim(fname))
        end if
        call renderAllLines()
      else
        res = modalConfirmSaveChanges()
        if (res /= modalResCancel) then
          fname = uiBrowserOpenDialog()
          if (len_trim(fname) > 0) then
            call cancelBlock()
            r = fileLoad(trim(fname))
            if (browserTargetLine > 0) then
              call editorJumpToLine(browserTargetLine)
              browserTargetLine = 0
            end if
          end if
        end if
        call renderAllLines()
      end if

    case (keyCtrlS)
      if (blockMode /= blockModeOff) then
        if (blockMode == blockModeSelecting) call solidifyBlock()
        if (blockMode /= blockModeOff) then
          fname = uiBrowserSaveBlockDialog()
          if (len_trim(fname) > 0) then
            call packLine(curRow)
            if (blockSaveToFile(trim(fname)) == 0) then
              call renderAllLines()
              call modalNotifyStatus("Save Complete", &
                "Block saved to disk.")
              call renderAllLines()
            end if
          end if
        end if
        call renderAllLines()
      else
        call packLine(curRow)
        fname = uiBrowserSaveDialog()
        if (len_trim(fname) > 0) then
          if (fileSave(trim(fname), fileFormat) == 0) then
            call renderAllLines()
            call modalNotifyStatus("Save Complete", &
              "Document saved to disk.")
            call renderAllLines()
          else
            call renderAllLines()
          end if
        else
          call renderAllLines()
        end if
      end if

    case (keyCtrlW)
      res = modalConfirmSaveChanges()
      if (res /= modalResCancel) then
        call cancelBlock()
        call bufferResetEmpty()
        call showSplashScreen()
      else
        call renderAllLines()
      end if

    case (keyCtrlK)
      if (blockMode /= blockModeOff) then
        call doBlockMenuPopup()
      else
        call showHelpScreen()
      end if

    case (keyEsc)
      if (blockMode /= blockModeOff) then
        call cancelBlock()
        call renderAllLines()
      else
        call showSplashScreen()
      end if

    case (keyCtrlQ)
      res = modalConfirmSaveChanges()
      if (res /= modalResCancel) then
        call setExitFlag(1)
      else
        call renderAllLines()
      end if

    case (keyTab)
      if (blockMode == blockModeSelecting) then
        call cancelBlock()
        call renderAllLines()
      else
        if (blockMode == blockModeSolidified) call cancelBlock()
        call insertChar(achar(9))
      end if

    case default
      if (k >= 32 .and. k <= 126) then
        if (blockMode == blockModeSelecting) then
          call cancelBlock()
          call renderAllLines()
        else
          if (blockMode == blockModeSolidified) call cancelBlock()
          call insertChar(achar(k))
        end if
      end if
    end select
  end subroutine editorHandleKey
end module se_editor
