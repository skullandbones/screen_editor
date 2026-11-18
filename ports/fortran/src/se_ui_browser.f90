! se_ui_browser.f90 - Tier 1 Full-Screen File Browser and File Management
! Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.
module se_ui_browser
  use iso_c_binding
  use se_constants
  use se_c_posix
  use se_config
  use se_buffer
  use se_hal
  use se_ui_modal
  use se_ui_render
  use se_fileio
  implicit none
  public

  integer, parameter :: browserModeOpen = 0
  integer, parameter :: browserModeSave = 1
  integer, parameter :: browserModeInsert = 2
  integer, parameter :: browserModeSaveBlock = 3
  integer, parameter :: browserModeLoadPlugin = 4

  integer, parameter :: maxBrowserFiles = 256
  integer, save :: browserTargetLine = 0

contains

  function getBrowserTargetLine() result(l)
    integer :: l
    l = browserTargetLine
  end function getBrowserTargetLine

  subroutine setBrowserTargetLine(l)
    integer, intent(in) :: l
    browserTargetLine = l
  end subroutine setBrowserTargetLine

  subroutine splitFilenameAndLine(inputStr, outPath, outLine)
    character(len=*), intent(in) :: inputStr
    character(len=*), intent(out) :: outPath
    integer, intent(out) :: outLine
    integer :: colonPos, ios, val

    colonPos = index(inputStr, ':', back=.true.)
    if (colonPos > 1 .and. colonPos < len_trim(inputStr)) then
      read(inputStr(colonPos + 1:), *, iostat=ios) val
      if (ios == 0 .and. val > 0) then
        outPath = inputStr(1:colonPos - 1)
        outLine = val
        return
      end if
    end if
    outPath = inputStr
    outLine = 0
  end subroutine splitFilenameAndLine

  function matchWildcard(pattern, textStr) result(res)
    character(len=*), intent(in) :: pattern, textStr
    logical :: res
    integer :: pi, ti, pLen, tLen, starP, starT
    character :: pc, tc

    pLen = len(pattern)
    tLen = len(textStr)
    pi = 1
    ti = 1
    starP = 0
    starT = 0

    do while (ti <= tLen)
      if (pi <= pLen) then
        pc = pattern(pi:pi)
        tc = textStr(ti:ti)
        if (pc >= 'a' .and. pc <= 'z') pc = achar(iachar(pc) - 32)
        if (tc >= 'a' .and. tc <= 'z') tc = achar(iachar(tc) - 32)
        if (pc == '?' .or. pc == tc) then
          pi = pi + 1
          ti = ti + 1
          cycle
        end if
      end if
      if (pi <= pLen .and. pattern(pi:pi) == '*') then
        starP = pi
        pi = pi + 1
        starT = ti
        cycle
      end if
      if (starP > 0) then
        pi = starP + 1
        starT = starT + 1
        ti = starT
        cycle
      end if
      res = .false.
      return
    end do

    do while (pi <= pLen .and. pattern(pi:pi) == '*')
      pi = pi + 1
    end do
    res = (pi > pLen)
  end function matchWildcard

  function isFilterSpec(s) result(res)
    character(len=*), intent(in) :: s
    logical :: res
    if (len_trim(s) == 0) then
      res = .false.
    else if (index(s, '*') > 0 .or. index(s, '?') > 0) then
      res = .true.
    else
      res = .false.
    end if
  end function isFilterSpec

  function getCurrentDir() result(res)
    character(len=maxFilenameLen) :: res
    character(kind=c_char), target :: buf(maxFilenameLen)
    type(c_ptr) :: p
    integer :: i
    p = c_getcwd(buf, int(maxFilenameLen, c_size_t))
    res = "."
    if (c_associated(p)) then
      res = ""
      do i = 1, maxFilenameLen
        if (buf(i) == c_null_char) exit
        res(i:i) = buf(i)
      end do
    end if
  end function getCurrentDir

  function doChdir(targetDir) result(res)
    character(len=*), intent(in) :: targetDir
    character(len=maxFilenameLen) :: res
    integer(c_int) :: rc
    rc = c_chdir(trim(targetDir) // c_null_char)
    if (rc == 0) then
      res = getCurrentDir()
    else
      res = ""
    end if
  end function doChdir

  subroutine sortStrings(arr, count)
    integer, intent(in) :: count
    character(len=64), intent(inout) :: arr(count)
    integer :: i, j
    character(len=64) :: temp
    character(len=64) :: s1, s2

    do i = 1, count - 1
      do j = i + 1, count
        s1 = arr(i)
        s2 = arr(j)
        call toLowerCopy(s1)
        call toLowerCopy(s2)
        if (s1 > s2) then
          temp = arr(i)
          arr(i) = arr(j)
          arr(j) = temp
        end if
      end do
    end do
  end subroutine sortStrings

  subroutine toLowerCopy(s)
    character(len=*), intent(inout) :: s
    integer :: i, c
    do i = 1, len(s)
      c = iachar(s(i:i))
      if (c >= iachar('A') .and. c <= iachar('Z')) then
        s(i:i) = achar(c + 32)
      end if
    end do
  end subroutine toLowerCopy

  subroutine scanFilteredFiles(dirPath, filterSpec, outFiles, outCount)
    character(len=*), intent(in) :: dirPath, filterSpec
    character(len=64), intent(out) :: outFiles(maxBrowserFiles)
    integer, intent(out) :: outCount
    type(c_ptr) :: dirp, entp
    type(dirent), pointer :: ent
    character(len=maxFilenameLen) :: eName
    character(len=64) :: dirs(maxBrowserFiles), files(maxBrowserFiles)
    integer :: dirCount, fileCount, i, colonIdx
    character(len=64) :: pat
    logical :: isDir

    outCount = 0
    dirCount = 0
    fileCount = 0

    dirp = opendir(trim(dirPath) // c_null_char)
    if (.not. c_associated(dirp)) return

    if (trim(dirPath) /= "/") then
      dirCount = dirCount + 1
      dirs(dirCount) = "../"
    end if

    do
      entp = readdir(dirp)
      if (.not. c_associated(entp)) exit
      call c_f_pointer(entp, ent)
      eName = ""
      do i = 1, 256
        if (ent%d_name(i) == c_null_char) exit
        eName(i:i) = ent%d_name(i)
      end do
      if (len_trim(eName) == 0 .or. eName(1:1) == '.') cycle

      isDir = (ichar(ent%d_type) == 4)
      if (isDir) then
        if (dirCount < maxBrowserFiles) then
          dirCount = dirCount + 1
          dirs(dirCount) = trim(eName) // "/"
        end if
      else
        if (fileCount < maxBrowserFiles) then
          fileCount = fileCount + 1
          files(fileCount) = trim(eName)
        end if
      end if
    end do
    i = closedir(dirp)

    if (dirCount > 1) then
      if (dirs(1) == "../") then
        if (dirCount > 2) call sortStrings(dirs(2:dirCount), dirCount - 1)
      else
        call sortStrings(dirs(1:dirCount), dirCount)
      end if
    end if
    if (fileCount > 1) call sortStrings(files(1:fileCount), fileCount)

    pat = trim(filterSpec)
    colonIdx = index(pat, ':', back=.true.)
    if (colonIdx > 0) pat = pat(colonIdx + 1:)
    if (trim(pat) == "" .or. trim(pat) == "*.*") pat = "*"

    do i = 1, dirCount
      if (outCount < maxBrowserFiles) then
        outCount = outCount + 1
        outFiles(outCount) = dirs(i)
      end if
    end do

    do i = 1, fileCount
      if (outCount < maxBrowserFiles) then
        if (trim(pat) == "*" .or. matchWildcard(trim(pat), trim(files(i)))) then
          outCount = outCount + 1
          outFiles(outCount) = files(i)
        end if
      end if
    end do
  end subroutine scanFilteredFiles

  subroutine renderGridCell(fname, colWidth, isSel)
    character(len=*), intent(in) :: fname
    integer, intent(in) :: colWidth
    logical, intent(in) :: isSel
    integer :: maxTxt, l, p, interPad
    character(len=64) :: truncFn

    maxTxt = max(1, colWidth - 2)
    truncFn = trim(fname)
    l = len_trim(truncFn)
    if (l > maxTxt) then
      if (truncFn(l:l) == '/') then
        truncFn = truncFn(1:maxTxt - 1) // "/"
      else
        truncFn = truncFn(1:maxTxt)
      end if
    end if

    if (isSel) call halConsoleSetAttr(attrInverse)
    call halConsolePuts(trim(truncFn))
    l = len_trim(truncFn)
    do p = 1, maxTxt - l
      call halConsolePutc(' ')
    end do
    if (isSel) call halConsoleSetAttr(attrNormal)
    interPad = colWidth - maxTxt
    if (interPad < 2) interPad = 2
    do p = 1, interPad
      call halConsolePutc(' ')
    end do
  end subroutine renderGridCell

  function runBrowserDialog(bMode, defaultName) result(chosenFile)
    integer, intent(in) :: bMode
    character(len=*), intent(in) :: defaultName
    character(len=maxFilenameLen) :: chosenFile
    character(len=maxFilenameLen) :: currentDir
    character(len=64) :: filterSpec
    character(len=64) :: files(maxBrowserFiles)
    integer :: fileCount, curPage, gridSel, pageItems, totalPages
    integer :: activeRows, activeCols, ruleWidth, numCols, colWidth
    integer :: gridW, leftPad, maxRows, gridRows, topPad, curRow
    integer :: pageStart, pageFilesCount, actualGridRows, fileAreaRows
    integer :: promptRows, bodyRows, availR, boxCol, boxWidth
    integer :: k, i, gr, gc, idx, prevSel, promptRow, inputPos, inputLen
    integer :: prevSplash
    logical :: focusGrid, needFullRender, isSave, fileExists
    character(len=256) :: doubleRule, singleRule, titleStr, promptTxt
    character(len=maxFilenameLen) :: inputBuf
    character(len=maxFilenameLen) :: selected, targetPath, newDir
    character(len=maxFilenameLen) :: editBuf, oldPath, newPath

    chosenFile = ""
    currentDir = getCurrentDir()
    if (bMode == browserModeLoadPlugin) then
      filterSpec = "*.so"
    else
      filterSpec = "*.*"
    end if
    call scanFilteredFiles(currentDir, filterSpec, files, fileCount)
    browserTargetLine = 0

    inputBuf = trim(defaultName)
    inputPos = len_trim(inputBuf)
    curPage = 0
    gridSel = 1
    focusGrid = .false.
    needFullRender = .true.
    isSave = (bMode == browserModeSave .or. bMode == browserModeSaveBlock)
    prevSplash = getIsSplashScreen()
    call setIsSplashScreen(1)

    do
      call halConsoleGetSize(activeRows, activeCols)
      ruleWidth = activeCols - 2
      if (ruleWidth < 78) ruleWidth = 78

      numCols = 5
      colWidth = 15
      if (activeCols >= 160) then
        numCols = (ruleWidth - 2) / 20
        if (numCols > 10) numCols = 10
        if (numCols < 5) numCols = 5
        colWidth = (ruleWidth - 2) / numCols
      else if (activeCols >= 120) then
        numCols = 7
        colWidth = (ruleWidth - 2) / 7
        if (colWidth < 16) colWidth = 16
      else if (activeCols >= 100) then
        numCols = 5
        colWidth = (ruleWidth - 2) / 5
      end if

      gridW = numCols * colWidth
      leftPad = 2
      if (ruleWidth > gridW) then
        leftPad = (ruleWidth - gridW) / 2
        if (leftPad < 2) leftPad = 2
      end if

      maxRows = 12
      if (activeRows > 26) maxRows = activeRows - 12
      gridRows = maxRows
      if (activeRows >= 40 .and. maxRows < 28) gridRows = 28
      pageItems = numCols * gridRows

      totalPages = 1
      if (fileCount > 0) totalPages = (fileCount + pageItems - 1) / pageItems
      if (curPage >= totalPages) curPage = totalPages - 1

      select case (bMode)
      case (browserModeLoadPlugin)
        promptTxt = "Load Plugin (.so):"
      case (browserModeOpen)
        promptTxt = "Enter filename to open:"
      case (browserModeInsert)
        promptTxt = "Enter filename to insert:"
      case default
        promptTxt = "Enter filename to save:"
      end select

      boxCol = leftPad + len_trim(promptTxt) + 4
      boxWidth = activeCols - (boxCol + 32)
      if (boxWidth < 20) boxWidth = 20
      if (boxWidth > 45) boxWidth = 45

      do i = 1, ruleWidth
        doubleRule(i:i) = '='
        singleRule(i:i) = '-'
      end do

      if (needFullRender) then
        call clearScreen()

        pageStart = curPage * pageItems
        pageFilesCount = fileCount - pageStart
        if (pageFilesCount < 0) pageFilesCount = 0
        if (pageFilesCount > pageItems) pageFilesCount = pageItems

        actualGridRows = 0
        if (pageFilesCount > 0) then
          actualGridRows = (pageFilesCount + numCols - 1) / numCols
        end if
        fileAreaRows = max(1, actualGridRows)

        promptRows = 2
        if (totalPages >= 2) promptRows = promptRows + 1
        if (isSave) promptRows = promptRows + 1
        bodyRows = fileAreaRows + promptRows
        availR = activeRows - (4 + bodyRows)
        if (availR < 0) availR = 0
        topPad = availR / 2

        do i = 1, topPad
          call halConsoleLocate(i, 1)
          call halConsolePutc('~')
          call halConsoleClearEol()
        end do

        curRow = topPad + 1
        call halConsoleLocate(curRow, 1)
        call halConsolePutc('~')
        call halConsolePuts(doubleRule(1:ruleWidth))
        call halConsoleClearEol()

        curRow = curRow + 1
        call halConsoleLocate(curRow, 1)
        call halConsolePutc('~')
        select case (bMode)
        case (browserModeLoadPlugin)
          titleStr = "LOAD PLUGIN"
        case (browserModeOpen)
          titleStr = "OPEN FILE"
        case (browserModeInsert)
          titleStr = "INSERT FILE"
        case (browserModeSaveBlock)
          titleStr = "SAVE BLOCK"
        case default
          titleStr = "SAVE FILE"
        end select
        titleStr = trim(titleStr) // " (DIRECTORY - " // trim(currentDir) // ")"
        i = ((activeCols - len_trim(titleStr)) / 2)
        if (i < 2) i = 2
        call halConsoleLocate(curRow, i)
        call halConsolePuts(trim(titleStr))
        call halConsoleClearEol()

        curRow = curRow + 1
        call halConsoleLocate(curRow, 1)
        call halConsolePutc('~')
        call halConsolePuts(doubleRule(1:ruleWidth))
        call halConsoleClearEol()

        if (pageFilesCount == 0) then
          curRow = curRow + 1
          call halConsoleLocate(curRow, 1)
          call halConsolePutc('~')
          do i = 1, leftPad
            call halConsolePutc(' ')
          end do
          call halConsolePuts("[No files found in directory]")
          call halConsoleClearEol()
        else
          do gr = 0, actualGridRows - 1
            curRow = curRow + 1
            call halConsoleLocate(curRow, 1)
            call halConsolePutc('~')
            do i = 1, leftPad
              call halConsolePutc(' ')
            end do
            do gc = 0, numCols - 1
              idx = pageStart + gr * numCols + gc + 1
              if (idx <= pageStart + pageFilesCount) then
                call renderGridCell(files(idx), colWidth, &
                  (focusGrid .and. idx == gridSel))
              end if
            end do
            call halConsoleClearEol()
          end do
        end if

        curRow = curRow + 1
        call halConsoleLocate(curRow, 1)
        call halConsolePutc('~')
        call halConsolePuts(singleRule(1:ruleWidth))
        call halConsoleClearEol()

        if (totalPages >= 2) then
          curRow = curRow + 1
          call halConsoleLocate(curRow, 1)
          call halConsolePutc('~')
          do i = 1, leftPad
            call halConsolePutc(' ')
          end do
          write(titleStr, '("[Page ", I0, "/", I0, "]  <PgUp>/<PgDn>=Page")') &
            curPage + 1, totalPages
          call halConsolePuts(trim(titleStr))
          call halConsoleClearEol()
        end if

        if (isSave) then
          curRow = curRow + 1
          call halConsoleLocate(curRow, 1)
          call halConsolePutc('~')
          do i = 1, leftPad
            call halConsolePutc(' ')
          end do
          if (fileFormat == fmtLinux) then
            call halConsolePuts("Format: [Linux]   [^F]=Toggle Format")
          else
            call halConsolePuts("Format: [CP/M]    [^F]=Toggle Format")
          end if
          call halConsoleClearEol()
        end if

        curRow = curRow + 1
        call halConsoleLocate(curRow, 1)
        call halConsolePutc('~')
        do i = 1, leftPad
          call halConsolePutc(' ')
        end do
        if (focusGrid) then
          call halConsolePuts( &
            "[ESC]=Cancel [D]=Del [R]=Ren [C]=Copy [N]=NewDir ")
          if (totalPages >= 2) then
            call halConsolePuts("<PgUp>/<PgDn>")
          else
            call halConsolePuts("Enter [path/]")
          end if
        else
          call halConsolePuts( &
            "[ESC]=Cancel  Enter [path/][pattern] to list " // &
            "(e.g. src/, *.c, *.txt)")
        end if
        call halConsoleClearEol()

        curRow = curRow + 1
        promptRow = curRow
        call halConsoleLocate(curRow, 1)
        call halConsolePutc('~')
        do i = 1, leftPad
          call halConsolePutc(' ')
        end do
        call halConsoleSetAttr(attrInverse)
        call halConsolePuts(trim(promptTxt))
        call halConsoleSetAttr(attrNormal)
        call halConsolePuts(" [")
        call halConsolePuts(trim(inputBuf))
        do i = 1, boxWidth - len_trim(inputBuf)
          call halConsolePutc(' ')
        end do
        if (focusGrid) then
          call halConsolePuts("]  [TAB]=Edit Name  [Enter]=OK")
        else
          call halConsolePuts("]  [TAB]=Select File")
        end if
        call halConsoleClearEol()

        do i = curRow + 1, activeRows - 1
          call halConsoleLocate(i, 1)
          call halConsolePutc('~')
          call halConsoleClearEol()
        end do

        call renderStatusBar()
        needFullRender = .false.
      end if

      if (focusGrid) then
        call halConsoleSetCursorVis(0)
      else
        call halConsoleLocate(promptRow, boxCol + inputPos)
        call halConsoleSetCursorVis(1)
      end if
      call halConsoleFlush()

      k = halKeyboardWaitKey()
      if (k == 0) cycle
      if (k == keyEsc) then
        call setIsSplashScreen(prevSplash)
        chosenFile = ""
        return
      end if

      if (k == keyCtrlF .and. isSave) then
        if (fileFormat == fmtLinux) then
          fileFormat = fmtCPM
        else
          fileFormat = fmtLinux
        end if
        needFullRender = .true.
        cycle
      end if

      if (k == keyPgUp .or. k == keyCtrlU) then
        if (totalPages >= 2) then
          if (curPage > 0) then
            curPage = curPage - 1
          else
            curPage = totalPages - 1
          end if
          needFullRender = .true.
        end if
        cycle
      else if (k == keyPgDn .or. k == keyCtrlV) then
        if (totalPages >= 2) then
          if (curPage + 1 < totalPages) then
            curPage = curPage + 1
          else
            curPage = 0
          end if
          needFullRender = .true.
        end if
        cycle
      end if

      if (k == keyTab) then
        if (fileCount > 0) then
          focusGrid = .not. focusGrid
          if (focusGrid) then
            if (gridSel < 1 .or. gridSel > fileCount) gridSel = 1
            inputBuf = trim(files(gridSel))
          end if
          inputPos = len_trim(inputBuf)
          needFullRender = .true.
        end if
        cycle
      end if

      if (focusGrid) then
        if (k == iachar('d') .or. k == iachar('D') .or. k == keyDel) then
          if (gridSel <= fileCount) then
            selected = files(gridSel)
            if (trim(selected) /= "../") then
              if (selected(len_trim(selected):len_trim(selected)) == '/') then
                i = modalConfirm50x7("Delete Directory", &
                  "Directory must be empty. Cannot be undone.", "")
                if (i == modalResYes) then
                  targetPath = selected(1:len_trim(selected) - 1)
                  i = c_rmdir(trim(targetPath) // c_null_char)
                  call scanFilteredFiles(currentDir, filterSpec, files, &
                    fileCount)
                  needFullRender = .true.
                end if
              else
                i = modalConfirm50x7("Delete File", &
                  "Are you sure you want to delete this file?", "")
                if (i == modalResYes) then
                  i = c_unlink(trim(selected) // c_null_char)
                  call scanFilteredFiles(currentDir, filterSpec, files, &
                    fileCount)
                  needFullRender = .true.
                end if
              end if
            end if
          end if
          cycle
        else if (k == iachar('r') .or. k == iachar('R')) then
          if (gridSel <= fileCount) then
            selected = files(gridSel)
            editBuf = selected
            i = modalPromptInput50x7("Rename File", &
              " Enter new filename:", "| New name: [", &
              "| [Enter]=Rename                [ESC]=Cancel     |", &
              editBuf, 64)
            if (i == modalResYes .and. len_trim(editBuf) > 0) then
              oldPath = selected
              newPath = editBuf
              i = c_rename(trim(oldPath) // c_null_char, &
                trim(newPath) // c_null_char)
              call scanFilteredFiles(currentDir, filterSpec, files, fileCount)
              needFullRender = .true.
            end if
          end if
          cycle
        else if (k == iachar('n') .or. k == iachar('N')) then
          editBuf = ""
          i = modalPromptInput50x7("Create Directory", &
            " Enter directory name:", "| Directory: [", &
            "| [Enter]=Create                [ESC]=Cancel     |", &
            editBuf, 64)
          if (i == modalResYes .and. len_trim(editBuf) > 0) then
            i = c_mkdir(trim(editBuf) // c_null_char, int(o'755', c_int))
            call scanFilteredFiles(currentDir, filterSpec, files, fileCount)
            needFullRender = .true.
          end if
          cycle
        end if

        prevSel = gridSel
        if (k == keyLeft .and. gridSel > 1) then
          gridSel = gridSel - 1
          needFullRender = .true.
        else if (k == keyRight .and. gridSel < fileCount) then
          gridSel = gridSel + 1
          needFullRender = .true.
        else if (k == keyUp .and. gridSel > numCols) then
          gridSel = gridSel - numCols
          needFullRender = .true.
        else if (k == keyDown .and. gridSel + numCols <= fileCount) then
          gridSel = gridSel + numCols
          needFullRender = .true.
        end if

        if (gridSel /= prevSel .and. gridSel <= fileCount) then
          inputBuf = trim(files(gridSel))
          inputPos = len_trim(inputBuf)
        end if

        if (k == keyEnter) then
          selected = files(gridSel)
          if (selected(len_trim(selected):len_trim(selected)) == '/') then
            if (trim(selected) == "../") then
              targetPath = ".."
            else
              targetPath = selected(1:len_trim(selected) - 1)
            end if
            newDir = doChdir(targetPath)
            if (len_trim(newDir) > 0) currentDir = newDir
            call scanFilteredFiles(currentDir, filterSpec, files, fileCount)
            curPage = 0
            gridSel = 1
            inputBuf = ""
            inputPos = 0
            needFullRender = .true.
            cycle
          else
            chosenFile = trim(selected)
            if (isSave) then
              inquire(file=trim(resolveSavePath(chosenFile)), exist=fileExists)
              if (fileExists) then
                if (modalConfirmOverwrite() /= modalResYes) then
                  needFullRender = .true.
                  cycle
                end if
              end if
            else
              inquire(file=trim(resolveSavePath(chosenFile)), exist=fileExists)
              if (.not. fileExists) then
                call modalFileNotFound(trim(chosenFile))
                needFullRender = .true.
                cycle
              end if
            end if
            call setIsSplashScreen(prevSplash)
            return
          end if
        end if
      else
        ! Focus on input box
        inputLen = len_trim(inputBuf)
        if (k == keyEnter) then
          if (inputLen > 0) then
            if (inputBuf(inputLen:inputLen) == '/') then
              newDir = doChdir(trim(inputBuf))
              if (len_trim(newDir) > 0) currentDir = newDir
              inputBuf = ""
              inputPos = 0
              call scanFilteredFiles(currentDir, filterSpec, files, fileCount)
              needFullRender = .true.
              cycle
            else if (isFilterSpec(inputBuf)) then
              filterSpec = trim(inputBuf)
              inputBuf = ""
              inputPos = 0
              call scanFilteredFiles(currentDir, filterSpec, files, fileCount)
              needFullRender = .true.
              cycle
            else
              call splitFilenameAndLine(trim(inputBuf), chosenFile, &
                browserTargetLine)
              if (isSave) then
                inquire(file=trim(resolveSavePath(chosenFile)), &
                        exist=fileExists)
                if (fileExists) then
                  if (modalConfirmOverwrite() /= modalResYes) then
                    needFullRender = .true.
                    cycle
                  end if
                end if
              else
                inquire(file=trim(resolveSavePath(chosenFile)), &
                        exist=fileExists)
                if (.not. fileExists) then
                  call modalFileNotFound(trim(chosenFile))
                  needFullRender = .true.
                  cycle
                end if
              end if
              call setIsSplashScreen(prevSplash)
              return
            end if
          end if
        else if (k == keyLeft) then
          if (inputPos > 0) then
            inputPos = inputPos - 1
            needFullRender = .true.
          end if
        else if (k == keyRight) then
          if (inputPos < inputLen) then
            inputPos = inputPos + 1
            needFullRender = .true.
          end if
        else if (k == keyHome .or. k == keyCtrlA) then
          inputPos = 0
          needFullRender = .true.
        else if (k == keyEnd .or. k == keyCtrlE) then
          inputPos = inputLen
          needFullRender = .true.
        else if (k == keyUp .or. k == keyDown) then
          if (fileCount > 0) then
            focusGrid = .true.
            if (gridSel < 1 .or. gridSel > fileCount) gridSel = 1
            inputBuf = trim(files(gridSel))
            inputPos = len_trim(inputBuf)
            needFullRender = .true.
          end if
          cycle
        else if (k == keyBs .or. k == keyBsAlt) then
          if (inputPos > 0) then
            if (inputPos == inputLen) then
              inputBuf = inputBuf(1:inputPos - 1)
            else
              inputBuf = inputBuf(1:inputPos - 1) // &
                inputBuf(inputPos + 1:inputLen)
            end if
            inputPos = inputPos - 1
            needFullRender = .true.
          end if
        else if (k == keyDel .or. k == keyCtrlD) then
          if (inputPos < inputLen) then
            if (inputPos == 0) then
              if (inputLen > 1) then
                inputBuf = inputBuf(2:inputLen)
              else
                inputBuf = ""
              end if
            else if (inputPos + 1 == inputLen) then
              inputBuf = inputBuf(1:inputPos)
            else
              inputBuf = inputBuf(1:inputPos) // &
                inputBuf(inputPos + 2:inputLen)
            end if
            needFullRender = .true.
          end if
        else if (k >= 32 .and. k <= 126 .and. &
                 inputLen + 1 < boxWidth) then
          if (inputPos == 0) then
            inputBuf = achar(k) // inputBuf(1:inputLen)
          else if (inputPos >= inputLen) then
            inputBuf = inputBuf(1:inputLen) // achar(k)
          else
            inputBuf = inputBuf(1:inputPos) // achar(k) // &
              inputBuf(inputPos + 1:inputLen)
          end if
          inputPos = inputPos + 1
          needFullRender = .true.
        end if
      end if
    end do
  end function runBrowserDialog

  function uiBrowserOpenDialog() result(fname)
    character(len=maxFilenameLen) :: fname
    fname = runBrowserDialog(browserModeOpen, "")
  end function uiBrowserOpenDialog

  function uiBrowserSaveDialog(prefill) result(fname)
    character(len=*), intent(in), optional :: prefill
    character(len=maxFilenameLen) :: fname
    if (present(prefill)) then
      fname = runBrowserDialog(browserModeSave, prefill)
    else
      fname = runBrowserDialog(browserModeSave, currentFilename)
    end if
  end function uiBrowserSaveDialog

  function uiBrowserInsertDialog() result(fname)
    character(len=maxFilenameLen) :: fname
    fname = runBrowserDialog(browserModeInsert, "")
  end function uiBrowserInsertDialog

  function uiBrowserSaveBlockDialog() result(fname)
    character(len=maxFilenameLen) :: fname
    fname = runBrowserDialog(browserModeSaveBlock, "")
  end function uiBrowserSaveBlockDialog

  function uiBrowserLoadPluginDialog() result(fname)
    character(len=maxFilenameLen) :: fname
    fname = runBrowserDialog(browserModeLoadPlugin, "")
  end function uiBrowserLoadPluginDialog
end module se_ui_browser
