! se_for.f90 - Linux Native Fortran Profile main entry point (se-for)
! Part of SE.COM / Linux Native Profile. Line width <= 80 chars.
program se_for
  use se_constants
  use se_config
  use se_hal
  use se_buffer
  use se_fileio
  use se_ui_render
  use se_editor
  use se_plugin_mgr
  implicit none

  character(len=maxFilenameLen) :: prog, cfgPath, filePath, arg, nextArg
  character(len=maxFilenameLen) :: parsedPath
  integer :: targetLine, parsedLine, argc, i, ios, parsedVal, k, dummy

  call get_command_argument(0, prog)
  if (len_trim(prog) == 0) prog = "se-for"

  cfgPath = ""
  filePath = ""
  targetLine = 0
  argc = command_argument_count()

  i = 1
  do while (i <= argc)
    call get_command_argument(i, arg)
    if (arg == "--help" .or. arg == "-h") then
      call printUsage(prog)
      stop
    else if (arg == "--version" .or. arg == "-v") then
      call printVersion()
      stop
    else if (arg == "--config" .and. i + 1 <= argc) then
      i = i + 1
      call get_command_argument(i, cfgPath)
    else if ((arg == "-l" .or. arg == "--line") .and. i + 1 <= argc) then
      i = i + 1
      call get_command_argument(i, nextArg)
      read(nextArg, *, iostat=ios) parsedVal
      if (ios == 0 .and. parsedVal > 0) targetLine = parsedVal
    else if (len_trim(arg) > 0 .and. arg(1:1) /= '-') then
      call parseFilenameAndLine(arg, parsedPath, parsedLine)
      filePath = parsedPath
      if (parsedLine > 0 .and. targetLine == 0) then
        targetLine = parsedLine
      end if
    end if
    i = i + 1
  end do

  call configInitDefaults()
  if (len_trim(cfgPath) > 0) then
    dummy = configLoadFile(trim(cfgPath))
  else
    dummy = configLoad()
  end if

  call bufferInit()
  call halConsoleInit()
  call editorInit()
  call pluginInitRegistry()
  call pluginAutoloadMgr()

  if (len_trim(filePath) > 0) then
    dummy = fileLoad(trim(filePath))
    if (targetLine > 0) then
      call editorJumpToLine(targetLine)
    end if
    call setIsSplashScreen(0)
    call clearScreen()
    call renderAllLines()
  else
    call clearScreen()
    call showSplashScreen()
  end if

  do while (getExitFlag() == 0)
    if (gResizePending) then
      gResizePending = .false.
      call clearScreen()
      call editorApplyWinch()
      if (getIsSplashScreen() /= 0) then
        call showSplashScreen()
      else
        call renderAllLines()
      end if
    end if

    k = halKeyboardGetKey()
    if (k /= 0) then
      call editorHandleKey(k)
    end if
  end do

  call pluginCleanup()
  call halConsoleCleanup()

contains

  subroutine printUsage(pName)
    character(len=*), intent(in) :: pName
    write(*, '(A)') "SE.COM (" // seVersionStr // &
      ") - Screen Editor (Linux Native Profile)"
    write(*, '(A)') "Usage: " // trim(pName) // " [options] [filename[:line]]"
    write(*, '(A)') "Options:"
    write(*, '(A)') "  -l <line>         Jump to specified line number"
    write(*, '(A)') "  --config <file>   Load configuration from specified file"
    write(*, '(A)') "  --help, -h        Display this help message"
  end subroutine printUsage

  subroutine printVersion()
    write(*, '(A)') "SE.COM (" // seVersionStr // &
      ") - Screen Editor (Linux Native Profile)"
  end subroutine printVersion

  subroutine parseFilenameAndLine(rawArg, outP, outL)
    character(len=*), intent(in) :: rawArg
    character(len=*), intent(out) :: outP
    integer, intent(out) :: outL
    integer :: colonPos, idx, sIos, pVal
    character(len=maxFilenameLen) :: suffix, basePart

    outP = trim(rawArg)
    outL = 0
    colonPos = 0
    do idx = len_trim(rawArg), 1, -1
      if (rawArg(idx:idx) == ':') then
        colonPos = idx
        exit
      end if
    end do

    if (colonPos > 1) then
      suffix = rawArg(colonPos + 1:len_trim(rawArg))
      basePart = rawArg(1:colonPos - 1)
      read(suffix, *, iostat=sIos) pVal
      if (sIos == 0 .and. pVal > 0) then
        outP = trim(basePart)
        outL = pVal
      end if
    end if
  end subroutine parseFilenameAndLine

end program se_for
