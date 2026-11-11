! se_block.f90 - Block selection, direct manipulation, and clipboard ops
! Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.
module se_block
  use se_constants
  use se_buffer
  use se_hal
  use se_fileio
  implicit none
  public

  integer, parameter :: blockModeOff = 0
  integer, parameter :: blockModeSelecting = 1
  integer, parameter :: blockModeSolidified = 2

  integer, save :: blockMode = blockModeOff
  integer, save :: blockStartRow = 0
  integer, save :: blockStartCol = 0
  integer, save :: blockEndRow = 0
  integer, save :: blockEndCol = 0

  integer, save :: normStartRow = 0
  integer, save :: normStartCol = 0
  integer, save :: normEndRow = 0
  integer, save :: normEndCol = 0

  character(len=:), allocatable, save :: clipboardText

contains

  subroutine normalizeBlockBounds()
    if (blockMode == blockModeOff) then
      normStartRow = 0
      normStartCol = 0
      normEndRow = 0
      normEndCol = 0
      return
    end if

    if (blockMode == blockModeSolidified) then
      normStartRow = blockStartRow
      normStartCol = blockStartCol
      normEndRow = blockEndRow
      normEndCol = blockEndCol
      return
    end if

    if (blockStartRow < blockEndRow) then
      normStartRow = blockStartRow
      normStartCol = blockStartCol
      normEndRow = blockEndRow
      normEndCol = blockEndCol
    else if (blockStartRow == blockEndRow) then
      if (blockStartCol <= blockEndCol) then
        normStartRow = blockStartRow
        normStartCol = blockStartCol
        normEndRow = blockEndRow
        normEndCol = blockEndCol
      else
        normStartRow = blockStartRow
        normStartCol = blockEndCol + 1
        normEndRow = blockStartRow
        normEndCol = blockStartCol + 1
      end if
    else
      normStartRow = blockEndRow
      normStartCol = blockEndCol + 1
      normEndRow = blockStartRow
      normEndCol = blockStartCol + 1
    end if
  end subroutine normalizeBlockBounds

  subroutine setBlockBounds(mode, sr, sc, er, ec)
    integer, intent(in) :: mode, sr, sc, er, ec
    blockMode = mode
    blockStartRow = sr
    blockStartCol = sc
    blockEndRow = er
    blockEndCol = ec
    normStartRow = sr
    normStartCol = sc
    normEndRow = er
    normEndCol = ec
  end subroutine setBlockBounds

  subroutine cancelBlock()
    blockMode = blockModeOff
    call normalizeBlockBounds()
  end subroutine cancelBlock

  subroutine startNewBlockAtCursor()
    blockMode = blockModeSelecting
    blockStartRow = curRow
    blockStartCol = curCol
    blockEndRow = curRow
    blockEndCol = curCol
    call normalizeBlockBounds()
  end subroutine startNewBlockAtCursor

  subroutine toggleBlockMode()
    if (blockMode == blockModeOff) then
      call startNewBlockAtCursor()
    else
      call cancelBlock()
    end if
  end subroutine toggleBlockMode

  subroutine solidifyBlock()
    if (blockMode == blockModeSelecting) then
      blockEndRow = curRow
      blockEndCol = curCol
      call normalizeBlockBounds()
      blockStartRow = normStartRow
      blockStartCol = normStartCol
      blockEndRow = normEndRow
      blockEndCol = normEndCol
      blockMode = blockModeSolidified
    end if
  end subroutine solidifyBlock

  subroutine updateSelectingBlockCursor()
    if (blockMode == blockModeSelecting) then
      blockEndRow = curRow
      blockEndCol = curCol
      call normalizeBlockBounds()
    end if
  end subroutine updateSelectingBlockCursor

  function isLineInBlock(row) result(res)
    integer, intent(in) :: row
    logical :: res
    if (blockMode == blockModeOff) then
      res = .false.
      return
    end if
    res = (row >= normStartRow .and. row <= normEndRow)
  end function isLineInBlock

  function isCharInBlock(row, col) result(res)
    integer, intent(in) :: row, col
    logical :: res

    if (blockMode == blockModeOff) then
      res = .false.
      return
    end if
    if (row < normStartRow .or. row > normEndRow) then
      res = .false.
      return
    end if
    if (row == normStartRow .and. row == normEndRow) then
      res = (col >= normStartCol .and. col < normEndCol)
      return
    end if
    if (row == normStartRow) then
      res = (col >= normStartCol)
      return
    end if
    if (row == normEndRow) then
      res = (col < normEndCol)
      return
    end if
    res = .true.
  end function isCharInBlock

  function isCursorInBlock() result(res)
    logical :: res
    res = isCharInBlock(curRow, curCol)
  end function isCursorInBlock

  subroutine extractBlockToClipboard()
    integer :: r, cStart, cEnd, l
    character(len=:), allocatable :: lineStr, piece

    if (blockMode == blockModeOff) return
    if (blockMode == blockModeSelecting) then
      call solidifyBlock()
      if (blockMode == blockModeOff) return
    end if

    call packLine(curRow)
    clipboardText = ""

    do r = normStartRow, normEndRow
      call getLineText(r, lineStr)
      l = len(lineStr)
      cStart = 0
      if (r == normStartRow) then
        cStart = normStartCol
        if (cStart > l) cStart = l
      end if
      cEnd = l
      if (r == normEndRow) then
        cEnd = normEndCol
        if (cEnd > l) cEnd = l
      end if
      if (cEnd > cStart) then
        piece = lineStr(cStart + 1:cEnd)
      else
        piece = ""
      end if
      if (allocated(clipboardText) .and. len(clipboardText) > 0) then
        clipboardText = clipboardText // piece
      else
        clipboardText = piece
      end if
      if (r < normEndRow) then
        clipboardText = clipboardText // achar(10)
      end if
    end do
  end subroutine extractBlockToClipboard

  function doCopyBlock() result(didCopy)
    logical :: didCopy
    didCopy = .false.
    if (blockMode == blockModeOff) return
    if (blockMode == blockModeSelecting) then
      call solidifyBlock()
      if (blockMode == blockModeOff) return
      didCopy = .true.
    end if
    if (isCursorInBlock()) return

    call extractBlockToClipboard()
    call doPasteBlock()
    call packLine(curRow)
    targetVisCol = calcVisualCol()
    didCopy = .true.
  end function doCopyBlock

  subroutine doDeleteBlock()
    integer :: sr, sc, er, ec, r, delCount, i, keepLen
    character(len=:), allocatable :: sLine, eLine, merged

    if (blockMode == blockModeOff) return
    sr = normStartRow
    sc = normStartCol
    er = normEndRow
    ec = normEndCol

    call packLine(curRow)

    if (sr == er) then
      call getLineText(sr, sLine)
      keepLen = len(sLine)
      if (sc < keepLen) then
        if (ec < keepLen) then
          merged = sLine(1:sc) // sLine(ec + 1:)
        else
          merged = sLine(1:sc)
        end if
      else
        merged = sLine
      end if
      call setLineText(sr, merged)
      curRow = sr
      curCol = sc
      if (curCol > len(merged)) curCol = len(merged)
      call unpackLine(sr)
    else
      call getLineText(sr, sLine)
      call getLineText(er, eLine)

      if (sc < len(sLine)) then
        merged = sLine(1:sc)
      else
        merged = sLine
      end if
      if (ec < len(eLine)) then
        merged = merged // eLine(ec + 1:)
      end if

      call setLineText(sr, merged)
      delCount = er - sr
      do i = 1, delCount
        r = deleteLineAt(sr + 1)
      end do
      curRow = sr
      curCol = sc
      if (curCol > len(merged)) curCol = len(merged)
      call unpackLine(sr)
    end if

    call cancelBlock()
  end subroutine doDeleteBlock

  function doMoveBlock() result(didMove)
    logical :: didMove
    integer :: origCr, origCc, targetRow, targetCol, sr, sc, er, ec
    integer :: newSr, newSc, endR, endC, tot
    didMove = .false.

    if (blockMode == blockModeOff) return
    if (blockMode == blockModeSelecting) then
      call solidifyBlock()
      if (blockMode == blockModeOff) return
      didMove = .true.
    end if
    if (isCursorInBlock()) return

    origCr = curRow
    origCc = curCol
    call packLine(origCr)
    sr = normStartRow
    sc = normStartCol
    er = normEndRow
    ec = normEndCol

    call extractBlockToClipboard()
    if (.not. allocated(clipboardText)) return
    if (len(clipboardText) == 0) return

    targetRow = origCr
    targetCol = origCc
    if (origCr > er .or. (origCr == er .and. origCc >= ec)) then
      if (origCr == er) then
        if (sr == er) then
          targetCol = max(0, origCc - (ec - sc))
        else
          targetRow = sr
          targetCol = sc + max(0, origCc - ec)
        end if
      else
        targetRow = max(0, origCr - (er - sr))
      end if
    end if

    call doDeleteBlock()

    tot = getTotalLines()
    if (targetRow >= tot) targetRow = max(0, tot - 1)
    curRow = targetRow
    call unpackLine(targetRow)
    if (targetCol > activeLineLen) targetCol = activeLineLen
    curCol = targetCol

    newSr = targetRow
    newSc = targetCol

    call doPasteBlock()

    call packLine(curRow)
    endR = curRow
    endC = curCol
    call setBlockBounds(blockModeSolidified, newSr, newSc, endR, endC)

    curRow = newSr
    curCol = newSc
    call unpackLine(curRow)
    targetVisCol = calcVisualCol()
    didMove = .true.
  end function doMoveBlock

  function doCutBlock() result(didCut)
    logical :: didCut
    didCut = doMoveBlock()
  end function doCutBlock

  subroutine doPasteBlock()
    integer :: i, l
    character :: ch

    if (.not. allocated(clipboardText)) return
    l = len(clipboardText)
    if (l == 0) return

    do i = 1, l
      ch = clipboardText(i:i)
      if (ch == achar(10)) then
        call pasteNewline()
      else
        call pasteChar(ch)
      end if
    end do
  end subroutine doPasteBlock

  subroutine pasteChar(c)
    character, intent(in) :: c
    integer :: col
    if (activeLineLen >= maxLineChars) return
    col = curCol
    if (col > activeLineLen) col = activeLineLen
    activeLineBuf(col + 2:activeLineLen + 1) = &
      activeLineBuf(col + 1:activeLineLen)
    activeLineBuf(col + 1:col + 1) = c
    activeLineLen = activeLineLen + 1
    curCol = col + 1
    activeLineDirty = 1
    fileModified = 1
  end subroutine pasteChar

  subroutine pasteNewline()
    integer :: col, r
    character(len=maxLineChars) :: rightPart
    integer :: rightLen

    col = curCol
    if (col > activeLineLen) col = activeLineLen
    rightLen = activeLineLen - col
    if (rightLen > 0) then
      rightPart(1:rightLen) = activeLineBuf(col + 1:activeLineLen)
    end if
    activeLineLen = col
    activeLineDirty = 1
    call packLine(curRow)

    r = insertLineAt(curRow + 1, rightPart(1:rightLen))
    curRow = curRow + 1
    curCol = 0
    call unpackLine(curRow)
  end subroutine pasteNewline

  subroutine doIndentBlock()
    integer :: r
    character(len=:), allocatable :: s
    if (blockMode == blockModeOff) return
    call packLine(curRow)
    do r = normStartRow, normEndRow
      call getLineText(r, s)
      if (len(s) + 1 <= maxLineChars) then
        call setLineText(r, " " // s)
      end if
    end do
    call unpackLine(curRow)
  end subroutine doIndentBlock

  subroutine doOutdentBlock()
    integer :: r
    character(len=:), allocatable :: s
    if (blockMode == blockModeOff) return
    call packLine(curRow)
    do r = normStartRow, normEndRow
      call getLineText(r, s)
      if (len(s) > 0 .and. s(1:1) == ' ') then
        call setLineText(r, s(2:))
      else if (len(s) > 0 .and. s(1:1) == achar(9)) then
        call setLineText(r, s(2:))
      end if
    end do
    call unpackLine(curRow)
  end subroutine doOutdentBlock

  function blockSaveToFile(filename) result(rc)
    character(len=*), intent(in) :: filename
    integer :: rc, u, ios, r, tot
    character(len=:), allocatable :: lineStr
    character(len=2) :: eolCpm
    character(len=1) :: eolLinux
    character(len=maxFilenameLen) :: cleanPath

    rc = -1
    if (blockMode == blockModeOff .or. len_trim(filename) == 0) return
    call packLine(curRow)

    tot = getTotalLines()
    if (tot <= 0) return

    eolCpm = achar(13) // achar(10)
    eolLinux = achar(10)

    cleanPath = resolveSavePath(trim(filename))
    open(newunit=u, file=trim(cleanPath), access='stream', status='replace', &
         action='write', iostat=ios)
    if (ios /= 0) return

    do r = normStartRow, min(normEndRow, tot - 1)
      call getLineText(r, lineStr)
      if (len(lineStr) > 0) then
        write(u, iostat=ios) lineStr
      end if
      if (fileFormat == fmtCPM) then
        write(u, iostat=ios) eolCpm
      else
        write(u, iostat=ios) eolLinux
      end if
    end do

    close(u)
    rc = 0
  end function blockSaveToFile

  function getSelectedText() result(res)
    character(len=64) :: res
    character(len=:), allocatable :: sLine
    integer :: l, n

    res = ""
    if (blockMode == blockModeOff) return
    if (blockMode == blockModeSelecting) call solidifyBlock()
    call normalizeBlockBounds()
    if (curRow < normStartRow .or. curRow > normEndRow .or. &
        (normStartRow == normEndRow .and. &
         (curCol < normStartCol .or. curCol > normEndCol))) then
      call cancelBlock()
      return
    end if

    call packLine(curRow)
    call getLineText(normStartRow, sLine)
    l = len(sLine)
    if (normStartCol < l) then
      if (normStartRow == normEndRow) then
        n = normEndCol - normStartCol
      else
        n = l - normStartCol
      end if
      if (n > 28) n = 28
      if (n > 0) then
        res = sLine(normStartCol + 1:normStartCol + n)
      end if
    end if
  end function getSelectedText
end module se_block
