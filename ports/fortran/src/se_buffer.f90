! se_buffer.f90 - Document line storage, active line buffer, and navigation
! Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.
module se_buffer
  use se_constants
  use se_config
  implicit none
  public

  type :: LineItem
    character(len=:), allocatable :: text
  end type LineItem

  type(LineItem), allocatable, save :: docLines(:)
  integer, save :: docLineCount = 0
  integer, save :: docLineCap = 0

  character(len=maxLineChars), save :: activeLineBuf = ""
  integer, save :: activeLineLen = 0
  integer, save :: activeLineDirty = 0

  integer, save :: curRow = 0
  integer, save :: curCol = 0
  integer, save :: viewTopRow = 0
  integer, save :: viewLeftCol = 0
  integer, save :: targetVisCol = 0

  integer, save :: insertMode = 1
  integer, save :: fileModified = 0
  character(len=maxFilenameLen), save :: currentFilename = ""
  integer, save :: fileFormat = fmtLinux
  integer, save :: isLoadingFile = 0

contains

  subroutine bufferEnsureCap(minCap)
    integer, intent(in) :: minCap
    type(LineItem), allocatable :: temp(:)
    integer :: newCap, i

    if (minCap <= docLineCap) return
    newCap = max(16, docLineCap * 2)
    if (newCap < minCap) newCap = minCap
    allocate(temp(newCap))
    if (docLineCount > 0) then
      do i = 1, docLineCount
        if (allocated(docLines(i)%text)) then
          temp(i)%text = docLines(i)%text
        else
          temp(i)%text = ""
        end if
      end do
    end if
    call move_alloc(temp, docLines)
    docLineCap = newCap
  end subroutine bufferEnsureCap

  subroutine bufferResetEmpty()
    docLineCount = 0
    call bufferEnsureCap(16)
    docLineCount = 1
    docLines(1)%text = ""

    viewTopRow = 0
    viewLeftCol = 0
    curRow = 0
    curCol = 0
    targetVisCol = 0
    insertMode = 1
    fileModified = 0
    activeLineBuf = ""
    activeLineLen = 0
    activeLineDirty = 0
    currentFilename = ""
    fileFormat = fmtLinux
    isLoadingFile = 0
  end subroutine bufferResetEmpty

  subroutine bufferInit()
    call bufferResetEmpty()
  end subroutine bufferInit

  subroutine unpackLine(row)
    integer, intent(in) :: row
    integer :: lineIdx, l

    if (row < 0 .or. row >= docLineCount) then
      activeLineBuf = ""
      activeLineLen = 0
      activeLineDirty = 0
      return
    end if

    lineIdx = row + 1
    if (allocated(docLines(lineIdx)%text)) then
      l = len(docLines(lineIdx)%text)
      if (l > maxLineChars) l = maxLineChars
      activeLineBuf(1:l) = docLines(lineIdx)%text(1:l)
      activeLineLen = l
    else
      activeLineBuf = ""
      activeLineLen = 0
    end if
    activeLineDirty = 0
  end subroutine unpackLine

  subroutine packLine(row)
    integer, intent(in) :: row
    integer :: lineIdx, l

    if (activeLineDirty == 0 .or. row < 0 .or. row >= docLineCount) return
    lineIdx = row + 1
    l = activeLineLen
    if (l > maxLineChars) l = maxLineChars
    docLines(lineIdx)%text = activeLineBuf(1:l)
    activeLineDirty = 0
  end subroutine packLine

  function insertLineAt(row, textStr) result(rc)
    integer, intent(in) :: row
    character(len=*), intent(in) :: textStr
    integer :: rc, i, insertIdx, l

    call bufferEnsureCap(docLineCount + 1)
    insertIdx = row + 1
    if (insertIdx < 1) insertIdx = 1
    if (insertIdx > docLineCount + 1) insertIdx = docLineCount + 1

    do i = docLineCount, insertIdx, -1
      if (allocated(docLines(i)%text)) then
        docLines(i + 1)%text = docLines(i)%text
      else
        docLines(i + 1)%text = ""
      end if
    end do

    l = len(textStr)
    if (l > maxLineChars) l = maxLineChars
    docLines(insertIdx)%text = textStr(1:l)
    docLineCount = docLineCount + 1
    fileModified = 1
    rc = 0
  end function insertLineAt

  function deleteLineAt(row) result(rc)
    integer, intent(in) :: row
    integer :: rc, i, delIdx

    if (row < 0 .or. row >= docLineCount) then
      rc = -1
      return
    end if

    delIdx = row + 1
    do i = delIdx, docLineCount - 1
      if (allocated(docLines(i + 1)%text)) then
        docLines(i)%text = docLines(i + 1)%text
      else
        docLines(i)%text = ""
      end if
    end do
    docLineCount = docLineCount - 1
    if (docLineCount == 0) then
      docLineCount = 1
      docLines(1)%text = ""
    end if
    fileModified = 1
    rc = 0
  end function deleteLineAt

  function getTotalLines() result(n)
    integer :: n
    n = docLineCount
  end function getTotalLines

  function getLineLen(row) result(l)
    integer, intent(in) :: row
    integer :: l, lineIdx
    if (row < 0 .or. row >= docLineCount) then
      l = 0
      return
    end if
    if (row == curRow .and. activeLineDirty /= 0) then
      l = activeLineLen
      return
    end if
    lineIdx = row + 1
    if (allocated(docLines(lineIdx)%text)) then
      l = len(docLines(lineIdx)%text)
    else
      l = 0
    end if
  end function getLineLen

  subroutine getLineText(row, outText)
    integer, intent(in) :: row
    character(len=:), allocatable, intent(out) :: outText
    integer :: lineIdx
    if (row < 0 .or. row >= docLineCount) then
      outText = ""
      return
    end if
    if (row == curRow .and. activeLineDirty /= 0) then
      outText = activeLineBuf(1:activeLineLen)
      return
    end if
    lineIdx = row + 1
    if (allocated(docLines(lineIdx)%text)) then
      outText = docLines(lineIdx)%text
    else
      outText = ""
    end if
  end subroutine getLineText

  subroutine setLineText(row, inText)
    integer, intent(in) :: row
    character(len=*), intent(in) :: inText
    integer :: lineIdx, l
    if (row < 0 .or. row >= docLineCount) return
    lineIdx = row + 1
    l = len(inText)
    if (l > maxLineChars) l = maxLineChars
    docLines(lineIdx)%text = inText(1:l)
    if (row == curRow) then
      activeLineBuf(1:l) = inText(1:l)
      activeLineLen = l
      activeLineDirty = 0
    end if
    fileModified = 1
  end subroutine setLineText

  function calcVisualCol() result(vis)
    integer :: vis, tabW, maxIdx, i, spaces
    tabW = gConfig%tabWidth
    if (tabW <= 0) tabW = 8

    maxIdx = curCol
    if (maxIdx > activeLineLen) maxIdx = activeLineLen
    vis = 0
    do i = 1, maxIdx
      if (activeLineBuf(i:i) == achar(9)) then
        spaces = tabW - mod(vis, tabW)
        vis = vis + spaces
      else
        vis = vis + 1
      end if
    end do
  end function calcVisualCol

  subroutine adjustColToTarget()
    integer :: tabW, tgt, vis, col, spaces
    tabW = gConfig%tabWidth
    if (tabW <= 0) tabW = 8

    tgt = targetVisCol
    vis = 0
    col = 0
    do while (col < activeLineLen .and. vis < tgt)
      col = col + 1
      if (activeLineBuf(col:col) == achar(9)) then
        spaces = tabW - mod(vis, tabW)
        vis = vis + spaces
      else
        vis = vis + 1
      end if
    end do
    curCol = col
  end subroutine adjustColToTarget

  function updateHorizontalPan(activeCols) result(changed)
    integer, intent(in) :: activeCols
    integer :: changed, panStep, visCol, viewRight, oldPan

    panStep = 40
    visCol = calcVisualCol()
    oldPan = viewLeftCol
    viewRight = viewLeftCol + activeCols

    if (visCol == viewRight - 1 .and. curCol < activeLineLen .and. &
        (curCol + 1) < activeLineLen) then
      viewLeftCol = viewLeftCol + panStep
      viewRight = viewLeftCol + activeCols
    end if

    do while (visCol >= viewRight)
      viewLeftCol = viewLeftCol + panStep
      viewRight = viewLeftCol + activeCols
    end do

    do while (visCol < viewLeftCol)
      viewLeftCol = viewLeftCol - panStep
      if (viewLeftCol < 0) then
        viewLeftCol = 0
        exit
      end if
    end do

    if (viewLeftCol /= oldPan) then
      changed = 1
    else
      changed = 0
    end if
  end function updateHorizontalPan
end module se_buffer
