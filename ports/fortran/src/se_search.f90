! se_search.f90 - Text search, find-next, and search & replace engine
! Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.
module se_search
  use se_constants
  use se_hal
  use se_buffer
  use se_block
  use se_ui_modal
  use se_ui_render
  implicit none
  public

  character(len=256), save :: searchQuery = ""
  character(len=256), save :: searchReplaceStr = ""
  logical, save :: searchCaseSensitive = .true.
  logical, save :: hadPreviousMatch = .false.

contains

  function findSubslice(haystack, needle, startIdx, caseSens) result(res)
    character(len=*), intent(in) :: haystack, needle
    integer, intent(in) :: startIdx
    logical, intent(in) :: caseSens
    integer :: res, nLen, hLen, i, j
    character :: b1, b2
    logical :: matched

    nLen = len(needle)
    hLen = len(haystack)
    if (nLen == 0 .or. startIdx + nLen > hLen) then
      res = -1
      return
    end if

    do i = startIdx, hLen - nLen
      matched = .true.
      do j = 1, nLen
        b1 = haystack(i + j:i + j)
        b2 = needle(j:j)
        if (.not. caseSens) then
          if (b1 >= 'A' .and. b1 <= 'Z') b1 = achar(iachar(b1) + 32)
          if (b2 >= 'A' .and. b2 <= 'Z') b2 = achar(iachar(b2) + 32)
        end if
        if (b1 /= b2) then
          matched = .false.
          exit
        end if
      end do
      if (matched) then
        res = i
        return
      end if
    end do
    res = -1
  end function findSubslice

  function findNextBounded(startRow, startCol, stopRow, stopCol, query, &
                           outRow, outCol) result(found)
    integer, intent(in) :: startRow, startCol, stopRow, stopCol
    character(len=*), intent(in) :: query
    integer, intent(out) :: outRow, outCol
    logical :: found
    integer :: r, tot, cStart, col
    character(len=:), allocatable :: lineStr

    found = .false.
    outRow = 0
    outCol = 0
    if (len(query) == 0) return

    call packLine(curRow)
    tot = getTotalLines()
    if (tot <= 0) return

    do r = startRow, tot - 1
      call getLineText(r, lineStr)
      cStart = 0
      if (r == startRow) cStart = startCol
      col = findSubslice(lineStr, query, cStart, searchCaseSensitive)
      if (col >= 0) then
        outRow = r
        outCol = col
        found = .true.
        return
      end if
    end do

    do r = 0, min(stopRow, tot - 1)
      call getLineText(r, lineStr)
      col = findSubslice(lineStr, query, 0, searchCaseSensitive)
      if (col >= 0) then
        if (r < stopRow .or. col < stopCol) then
          outRow = r
          outCol = col
          found = .true.
          return
        end if
      end if
    end do
  end function findNextBounded

  function findNextFrom(startRow, startCol, query, outRow, outCol) result(found)
    integer, intent(in) :: startRow, startCol
    character(len=*), intent(in) :: query
    integer, intent(out) :: outRow, outCol
    logical :: found
    found = findNextBounded(startRow, startCol, startRow, startCol, query, &
                            outRow, outCol)
  end function findNextFrom

  function findPrevBounded(startRow, startCol, stopRow, stopCol, query, &
                           outRow, outCol) result(found)
    integer, intent(in) :: startRow, startCol, stopRow, stopCol
    character(len=*), intent(in) :: query
    integer, intent(out) :: outRow, outCol
    logical :: found
    integer :: r, tot, cStart, col, qLen
    character(len=:), allocatable :: lineStr

    found = .false.
    outRow = 0
    outCol = 0
    qLen = len(query)
    if (qLen == 0) return

    call packLine(curRow)
    tot = getTotalLines()
    if (tot <= 0) return

    do r = startRow, 0, -1
      call getLineText(r, lineStr)
      if (len(lineStr) >= qLen) then
        cStart = len(lineStr) - qLen
        if (r == startRow) then
          if (startCol < cStart) cStart = startCol
        end if
        do col = cStart, 0, -1
          if (findSubslice(lineStr, query, col, &
                           searchCaseSensitive) == col) then
            outRow = r
            outCol = col
            found = .true.
            return
          end if
        end do
      end if
    end do

    do r = tot - 1, max(stopRow, 0), -1
      call getLineText(r, lineStr)
      if (len(lineStr) >= qLen) then
        cStart = len(lineStr) - qLen
        do col = cStart, 0, -1
          if (findSubslice(lineStr, query, col, &
                           searchCaseSensitive) == col) then
            if (r > stopRow .or. col > stopCol) then
              outRow = r
              outCol = col
              found = .true.
              return
            end if
          end if
        end do
      end if
    end do
  end function findPrevBounded

  function findPrevFrom(startRow, startCol, query, outRow, outCol) result(found)
    integer, intent(in) :: startRow, startCol
    character(len=*), intent(in) :: query
    integer, intent(out) :: outRow, outCol
    logical :: found
    found = findPrevBounded(startRow, startCol, startRow, startCol, query, &
                            outRow, outCol)
  end function findPrevFrom

  subroutine jumpAndHighlightMatch(mRow, mCol, qLen)
    integer, intent(in) :: mRow, mCol, qLen
    integer :: activeRows, activeCols, textRows, half, dummy

    call halConsoleGetSize(activeRows, activeCols)
    textRows = activeRows - 1

    call packLine(curRow)
    curRow = mRow
    curCol = mCol + qLen

    if (mRow < viewTopRow .or. mRow >= viewTopRow + textRows) then
      half = textRows / 2
      if (mRow > half) then
        viewTopRow = mRow - half
      else
        viewTopRow = 0
      end if
    end if

    call unpackLine(mRow)
    targetVisCol = calcVisualCol()
    dummy = updateHorizontalPan(activeCols)
    call setBlockBounds(blockModeSolidified, mRow, mCol, mRow, mCol + qLen)
    call renderAllLines()
  end subroutine jumpAndHighlightMatch

  subroutine redrawSearchModeRow(top, left, width, isRep)
    integer, intent(in) :: top, left, width
    logical, intent(in) :: isRep
    character(len=80) :: desc
    if (isRep) then
      desc = "Enter replacement text to substitute for match"
    else if (searchCaseSensitive) then
      desc = "Search Pattern: [Case Sensitive  ]"
    else
      desc = "Search Pattern: [Case Insensitive]"
    end if
    call modalDrawRowCentered(top + 3, left, width, trim(desc))
  end subroutine redrawSearchModeRow

  subroutine redrawSearchInputBox(top, left, col, buf, cursorPos, flen, isRep)
    integer, intent(in) :: top, left, col, cursorPos, flen
    character(len=*), intent(in) :: buf
    logical, intent(in) :: isRep
    character(len=32) :: fieldStr
    character(len=80) :: promptLine
    integer :: initOff, curVis, i, idx, bLen

    bLen = len_trim(buf)
    initOff = 0
    if (cursorPos >= flen) initOff = cursorPos - flen + 1
    fieldStr = ""
    do i = 1, flen
      idx = initOff + i
      if (idx <= bLen) then
        fieldStr(i:i) = buf(idx:idx)
      else
        fieldStr(i:i) = ' '
      end if
    end do

    call halConsoleLocate(top + 4, left)
    if (isRep) then
      promptLine = "|  Replace with: [" // fieldStr(1:flen) // "] |"
    else
      promptLine = "|      Find: [" // fieldStr(1:flen) // "]      |"
    end if
    call halConsolePuts(trim(promptLine))

    curVis = cursorPos - initOff
    call halConsoleLocate(top + 4, col + curVis)
  end subroutine redrawSearchInputBox

  function promptSearchBox(isRep, initial, outStr) result(accepted)
    logical, intent(in) :: isRep
    character(len=*), intent(in) :: initial
    character(len=*), intent(out) :: outStr
    logical :: accepted
    integer :: activeRows, activeCols, width, height, flen, top, left, col
    integer :: cursorPos, initOff, initVis, k, bLen
    character(len=64) :: buf
    character(len=80) :: title, footer

    activeRows = 24
    activeCols = 80
    call halConsoleGetSize(activeRows, activeCols)
    width = 50
    height = 7
    if (isRep) then
      flen = 29
    else
      flen = 28
    end if

    if (activeRows > height) then
      top = ((activeRows - height) / 2) + 1
    else
      top = 1
    end if
    if (activeCols > width) then
      left = ((activeCols - width) / 2) + 1
    else
      left = 1
    end if

    if (isRep) then
      col = left + 17
    else
      col = left + 14
    end if

    call halConsoleSetCursorVis(0)
    if (isRep) then
      title = "Replace Text"
    else
      title = "Find Text"
    end if
    call modalDrawFrame(top, left, width, height, trim(title))

    call redrawSearchModeRow(top, left, width, isRep)

    buf = ""
    if (len_trim(initial) > 0) then
      buf = initial
      if (len_trim(buf) > 63) buf = buf(1:63)
    end if
    cursorPos = len_trim(buf)

    call redrawSearchInputBox(top, left, col, buf, cursorPos, flen, isRep)

    if (isRep) then
      footer = "[Enter]=Replace [Tab]=Toggle Case [ESC]=Cancel"
    else
      footer = "[Enter]=Find  [Tab]=Toggle Case   [ESC]=Cancel"
    end if
    call modalDrawRowCentered(top + 5, left, width, trim(footer))

    initOff = 0
    if (cursorPos >= flen) initOff = cursorPos - flen + 1
    initVis = cursorPos - initOff
    call halConsoleLocate(top + 4, col + initVis)
    call halConsoleSetCursorVis(1)

    do
      k = halKeyboardGetKey()
      if (k == 0) cycle
      if (k == keyEsc) then
        call renderAllLines()
        accepted = .false.
        return
      end if
      if (k == keyEnter) then
        outStr = trim(buf)
        accepted = .true.
        return
      end if
      if (k == keyTab) then
        searchCaseSensitive = .not. searchCaseSensitive
        call redrawSearchModeRow(top, left, width, isRep)
        call redrawSearchInputBox(top, left, col, buf, cursorPos, flen, isRep)
        cycle
      end if
      bLen = len_trim(buf)
      if (k == keyLeft) then
        if (cursorPos > 0) then
          cursorPos = cursorPos - 1
          call redrawSearchInputBox(top, left, col, buf, cursorPos, flen, isRep)
        end if
      else if (k == keyRight) then
        if (cursorPos < bLen) then
          cursorPos = cursorPos + 1
          call redrawSearchInputBox(top, left, col, buf, cursorPos, flen, isRep)
        end if
      else if (k == keyHome .or. k == keyCtrlA) then
        if (cursorPos > 0) then
          cursorPos = 0
          call redrawSearchInputBox(top, left, col, buf, cursorPos, flen, isRep)
        end if
      else if (k == keyEnd .or. k == keyCtrlE) then
        if (cursorPos < bLen) then
          cursorPos = bLen
          call redrawSearchInputBox(top, left, col, buf, cursorPos, flen, isRep)
        end if
      else if (k == keyBs .or. k == keyBsAlt) then
        if (cursorPos > 0) then
          if (cursorPos < bLen) then
            buf(cursorPos:bLen - 1) = buf(cursorPos + 1:bLen)
            buf(bLen:bLen) = ' '
          else
            buf(cursorPos:cursorPos) = ' '
          end if
          cursorPos = cursorPos - 1
          call redrawSearchInputBox(top, left, col, buf, cursorPos, flen, isRep)
        end if
      else if (k == keyDel .or. k == keyCtrlD) then
        if (cursorPos < bLen) then
          buf(cursorPos + 1:bLen - 1) = buf(cursorPos + 2:bLen)
          buf(bLen:bLen) = ' '
          call redrawSearchInputBox(top, left, col, buf, cursorPos, flen, isRep)
        end if
      else if (k >= 32 .and. k <= 126 .and. bLen < 63) then
        if (cursorPos < bLen) then
          buf(cursorPos + 2:bLen + 1) = buf(cursorPos + 1:bLen)
        end if
        buf(cursorPos + 1:cursorPos + 1) = achar(k)
        cursorPos = cursorPos + 1
        call redrawSearchInputBox(top, left, col, buf, cursorPos, flen, isRep)
      end if
    end do
  end function promptSearchBox

  function doCtrlFFind() result(res)
    logical :: res
    character(len=64) :: entered, prefill
    integer :: mr, mc

    res = .false.
    prefill = getSelectedText()
    if (len_trim(prefill) > 28) prefill = prefill(1:28)

    if (.not. promptSearchBox(.false., trim(prefill), entered)) return

    if (len_trim(entered) > 0) then
      searchQuery = trim(entered)
      hadPreviousMatch = .false.
    end if

    if (len_trim(searchQuery) == 0) then
      call renderAllLines()
      return
    end if

    if (findNextFrom(curRow, curCol, trim(searchQuery), mr, mc)) then
      hadPreviousMatch = .true.
      call jumpAndHighlightMatch(mr, mc, len_trim(searchQuery))
      call renderAllLines()
      res = .true.
    else if (hadPreviousMatch) then
      call modalAlert("Search Completed", "Search completed.", "")
      call halConsoleSetCursorVis(1)
      call renderAllLines()
    else
      call cancelBlock()
      call modalAlert("Pattern Not Found", "Pattern not found.", "")
      call halConsoleSetCursorVis(1)
      call renderAllLines()
    end if
  end function doCtrlFFind

  subroutine doCtrlNNext()
    integer :: mr, mc
    integer :: startCol, stopRow, stopCol
    if (len_trim(searchQuery) == 0) then
      if (doCtrlFFind()) return
      return
    end if

    if (blockMode == blockModeSolidified .and. curRow == normStartRow) then
      stopRow = normStartRow
      stopCol = normStartCol
      startCol = normStartCol + 1
    else
      stopRow = curRow
      stopCol = curCol
      startCol = curCol + 1
    end if

    if (findNextBounded(curRow, startCol, stopRow, stopCol, &
                        trim(searchQuery), mr, mc)) then
      hadPreviousMatch = .true.
      call jumpAndHighlightMatch(mr, mc, len_trim(searchQuery))
      call renderAllLines()
    else if (hadPreviousMatch) then
      call modalAlert("Search Completed", "Search completed.", "")
      call halConsoleSetCursorVis(1)
      call renderAllLines()
    else
      call cancelBlock()
      call modalAlert("Pattern Not Found", "Pattern not found.", "")
      call halConsoleSetCursorVis(1)
      call renderAllLines()
    end if
  end subroutine doCtrlNNext

  subroutine doCtrlPPrev()
    integer :: mr, mc
    integer :: startCol, stopRow, stopCol, tot
    if (len_trim(searchQuery) == 0) then
      if (doCtrlFFind()) return
      return
    end if

    if (blockMode == blockModeSolidified .and. curRow == normStartRow) then
      stopRow = normStartRow
      stopCol = normStartCol
      startCol = normStartCol - 1
    else
      stopRow = curRow
      stopCol = curCol
      startCol = curCol - 1
    end if

    tot = getTotalLines()
    if (startCol < 0) then
      if (curRow > 0) then
        curRow = curRow - 1
      else
        curRow = tot - 1
      end if
      startCol = 9999
    end if

    if (findPrevBounded(curRow, startCol, stopRow, stopCol, &
                        trim(searchQuery), mr, mc)) then
      hadPreviousMatch = .true.
      call jumpAndHighlightMatch(mr, mc, len_trim(searchQuery))
      call renderAllLines()
    else if (hadPreviousMatch) then
      call modalAlert("Search Completed", "Search completed.", "")
      call halConsoleSetCursorVis(1)
      call renderAllLines()
    else
      call cancelBlock()
      call modalAlert("Pattern Not Found", "Pattern not found.", "")
      call halConsoleSetCursorVis(1)
      call renderAllLines()
    end if
  end subroutine doCtrlPPrev

  subroutine doCtrlRReplace()
    character(len=64) :: rBuf
    integer :: qLen, rLen, mr, mc, curR, curC, res
    integer :: origStartRow, origStartCol
    integer :: replaceCount
    character(len=:), allocatable :: sLine, newLine
    character(len=80) :: msg
    character(len=20) :: cntStr
    logical :: replaceAll, doRep, forward, haveMatch

    if (.not. doCtrlFFind()) return
    if (.not. promptSearchBox(.true., "", rBuf)) return

    searchReplaceStr = trim(rBuf)
    qLen = len_trim(searchQuery)
    rLen = len_trim(searchReplaceStr)
    replaceAll = .false.
    replaceCount = 0
    forward = .true.

    if (blockMode == blockModeSolidified) then
      curR = normStartRow
      curC = normStartCol
    else
      curR = curRow
      if (curCol >= qLen) then
        curC = curCol - qLen
      else
        curC = 0
      end if
    end if

    origStartRow = curR
    origStartCol = curC

    do
      if (forward) then
        haveMatch = findNextBounded(curR, curC, origStartRow, origStartCol, &
                                    trim(searchQuery), mr, mc)
      else
        haveMatch = findPrevBounded(curR, curC, origStartRow, origStartCol, &
                                    trim(searchQuery), mr, mc)
      end if

      if (.not. haveMatch) exit

      call jumpAndHighlightMatch(mr, mc, qLen)
      call renderAllLines()

      doRep = .true.
      if (.not. replaceAll) then
        res = modalReplaceConfirm()
        if (res == modalResCancel) then
          exit
        else if (res == modalResNo) then
          doRep = .false.
        else if (res == modalResAll) then
          replaceAll = .true.
          doRep = .true.
          forward = .true.
        else if (res == modalResRev) then
          forward = .not. forward
          curR = mr
          if (forward) then
            curC = mc + 1
          else
            curC = mc - 1
          end if
          cycle
        end if
      end if

      if (doRep) then
        call unpackLine(mr)
        call getLineText(mr, sLine)
        if (len(sLine) + rLen - qLen <= maxInputLineChars) then
          newLine = sLine(1:mc) // searchReplaceStr(1:rLen) // &
            sLine(mc + qLen + 1:)
          call setLineText(mr, newLine)
          fileModified = 1
          replaceCount = replaceCount + 1
          call packLine(mr)
          curR = mr
          if (forward) then
            curC = mc + rLen
          else
            curC = mc - 1
          end if
        else
          curR = mr
          if (forward) then
            curC = mc + 1
          else
            curC = mc - 1
          end if
        end if
      else
        curR = mr
        if (forward) then
          curC = mc + 1
        else
          curC = mc - 1
        end if
      end if

      if (replaceCount > 10000) exit
    end do

    call cancelBlock()
    call renderAllLines()
    write(cntStr, '(I0)') replaceCount
    msg = "Replace done: " // trim(cntStr) // " replacement(s)."
    call modalAlert("Replace Done", trim(msg), "")
    call halConsoleSetCursorVis(1)
    call renderAllLines()
  end subroutine doCtrlRReplace
end module se_search
