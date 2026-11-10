! se_fileio.f90 - Document loading, saving, insertion, and format detection
! Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.
module se_fileio
  use se_constants
  use se_config
  use se_buffer
  use se_c_posix
  implicit none
  public

contains

  function resolveSavePath(inPath) result(outPath)
    character(len=*), intent(in) :: inPath
    character(len=len(inPath)) :: outPath
    logical :: ex
    outPath = inPath
    if (len(inPath) >= 2 .and. inPath(2:2) == ':') then
      inquire(file=trim(inPath), exist=ex)
      if (.not. ex) then
        outPath = inPath(3:)
        return
      end if
    end if
    if (len(inPath) >= 3 .and. inPath(3:3) == ':') then
      inquire(file=trim(inPath), exist=ex)
      if (.not. ex) then
        outPath = inPath(4:)
        return
      end if
    end if
  end function resolveSavePath

  function fileLoad(filename) result(rc)
    character(len=*), intent(in) :: filename
    integer :: rc, u, ios, i, fileSize, curLen
    character(len=:), allocatable :: rawBytes
    character :: ch, nextCh
    logical :: ex, sawCRLF, sawLF
    character(len=maxLineChars) :: curLine
    character(len=maxFilenameLen) :: cleanPath

    rc = -1
    if (len_trim(filename) == 0) return

    cleanPath = resolveSavePath(trim(filename))
    inquire(file=trim(cleanPath), exist=ex, size=fileSize)
    if (.not. ex) then
      call bufferResetEmpty()
      currentFilename = trim(filename)
      fileFormat = fmtLinux
      fileModified = 0
      rc = 0
      return
    end if

    if (fileSize <= 0) then
      call bufferResetEmpty()
      currentFilename = trim(filename)
      fileFormat = fmtLinux
      fileModified = 0
      rc = 0
      return
    end if

    allocate(character(len=fileSize) :: rawBytes)
    open(newunit=u, file=trim(cleanPath), access='stream', status='old', &
         action='read', iostat=ios)
    if (ios /= 0) then
      deallocate(rawBytes)
      return
    end if
    read(u, iostat=ios) rawBytes
    close(u)

    call bufferResetEmpty()
    currentFilename = trim(filename)
    isLoadingFile = 1

    docLineCount = 0
    curLen = 0
    curLine = ""
    sawCRLF = .false.
    sawLF = .false.

    i = 1
    do while (i <= fileSize)
      ch = rawBytes(i:i)
      if (iachar(ch) == 26) exit ! CP/M EOF (Ctrl+Z)

      if (ch == achar(13)) then
        if (i + 1 <= fileSize) then
          nextCh = rawBytes(i + 1:i + 1)
          if (nextCh == achar(10)) then
            sawCRLF = .true.
            i = i + 1
          end if
        end if
        call insertParsedLine(curLine(1:curLen))
        curLen = 0
        curLine = ""
      else if (ch == achar(10)) then
        sawLF = .true.
        call insertParsedLine(curLine(1:curLen))
        curLen = 0
        curLine = ""
      else
        if (curLen < maxLineChars) then
          curLen = curLen + 1
          curLine(curLen:curLen) = ch
        end if
      end if
      i = i + 1
    end do

    if (curLen > 0 .or. docLineCount == 0) then
      call insertParsedLine(curLine(1:curLen))
    end if

    deallocate(rawBytes)

    if (sawCRLF .and. .not. sawLF) then
      fileFormat = fmtCPM
    else
      fileFormat = fmtLinux
    end if

    fileModified = 0
    isLoadingFile = 0
    curRow = 0
    curCol = 0
    targetVisCol = 0
    viewTopRow = 0
    viewLeftCol = 0

    call unpackLine(0)
    rc = 0
  end function fileLoad

  subroutine insertParsedLine(textStr)
    character(len=*), intent(in) :: textStr
    call bufferEnsureCap(docLineCount + 1)
    docLineCount = docLineCount + 1
    docLines(docLineCount)%text = textStr
  end subroutine insertParsedLine

  function fileSave(filename, formatMode) result(rc)
    character(len=*), intent(in) :: filename
    integer, intent(in) :: formatMode
    integer :: rc, u, ios, i
    character(len=:), allocatable :: lineData
    character(len=2) :: eolStr
    character(len=maxFilenameLen) :: cleanPath

    rc = -1
    if (len_trim(filename) == 0) return

    call packLine(curRow)

    cleanPath = resolveSavePath(trim(filename))
    open(newunit=u, file=trim(cleanPath), access='stream', status='replace', &
         action='write', iostat=ios)
    if (ios /= 0) return

    if (formatMode == fmtCPM) then
      eolStr = achar(13) // achar(10)
    else
      eolStr = achar(10) // ""
    end if

    do i = 1, docLineCount
      call getLineText(i - 1, lineData)
      if (len(lineData) > 0) then
        write(u, iostat=ios) lineData
      end if
      if (formatMode == fmtCPM) then
        write(u, iostat=ios) eolStr
      else
        write(u, iostat=ios) eolStr(1:1)
      end if
    end do

    close(u)
    fileModified = 0
    rc = 0
  end function fileSave

  function fileInsert(filename) result(rc)
    character(len=*), intent(in) :: filename
    integer :: rc, u, ios, i, fileSize, curLen, insRow, dummy
    character(len=:), allocatable :: rawBytes
    character :: ch, nextCh
    logical :: ex
    character(len=maxLineChars) :: curLine
    character(len=maxFilenameLen) :: cleanPath

    rc = -1
    if (len_trim(filename) == 0) return

    cleanPath = resolveSavePath(trim(filename))
    inquire(file=trim(cleanPath), exist=ex, size=fileSize)
    if (.not. ex .or. fileSize <= 0) return

    allocate(character(len=fileSize) :: rawBytes)
    open(newunit=u, file=trim(cleanPath), access='stream', status='old', &
         action='read', iostat=ios)
    if (ios /= 0) then
      deallocate(rawBytes)
      return
    end if
    read(u, iostat=ios) rawBytes
    close(u)

    call packLine(curRow)
    insRow = curRow + 1
    curLen = 0
    curLine = ""

    i = 1
    do while (i <= fileSize)
      ch = rawBytes(i:i)
      if (iachar(ch) == 26) exit
      if (ch == achar(13)) then
        if (i + 1 <= fileSize) then
          nextCh = rawBytes(i + 1:i + 1)
          if (nextCh == achar(10)) i = i + 1
        end if
        dummy = insertLineAt(insRow, curLine(1:curLen))
        insRow = insRow + 1
        curLen = 0
        curLine = ""
      else if (ch == achar(10)) then
        dummy = insertLineAt(insRow, curLine(1:curLen))
        insRow = insRow + 1
        curLen = 0
        curLine = ""
      else
        if (curLen < maxLineChars) then
          curLen = curLen + 1
          curLine(curLen:curLen) = ch
        end if
      end if
      i = i + 1
    end do

    if (curLen > 0) then
      dummy = insertLineAt(insRow, curLine(1:curLen))
    end if

    deallocate(rawBytes)
    call unpackLine(curRow)
    fileModified = 1
    rc = 0
  end function fileInsert
end module se_fileio
