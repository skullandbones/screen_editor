! se_config.f90 - Configuration state, SE.CFG parser, and persistence
! Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.
module se_config
  use se_constants
  implicit none
  public

  type :: ConfigState
    integer :: screenMode
    integer :: tabWidth
    integer :: linesMode
    integer :: ramdriveMode
    integer :: pluginMode
    integer :: autoIndent
    integer :: configLoaded
  end type ConfigState

  type(ConfigState), save :: gConfig

contains

  subroutine configInitDefaults()
    gConfig%screenMode = mode80x24
    gConfig%tabWidth = 8
    gConfig%linesMode = 0
    gConfig%ramdriveMode = ramdrvModeProtected
    gConfig%pluginMode = pluginModeAutoload
    gConfig%autoIndent = 1
    gConfig%configLoaded = 0
  end subroutine configInitDefaults

  function toUpperStr(s) result(res)
    character(len=*), intent(in) :: s
    character(len=len(s)) :: res
    integer :: i, c
    do i = 1, len(s)
      c = iachar(s(i:i))
      if (c >= iachar('a') .and. c <= iachar('z')) then
        res(i:i) = achar(c - 32)
      else
        res(i:i) = s(i:i)
      end if
    end do
  end function toUpperStr

  function trimSpaces(s) result(res)
    character(len=*), intent(in) :: s
    character(len=:), allocatable :: res
    integer :: i1, i2
    i1 = 1
    do while (i1 <= len(s))
      if (iachar(s(i1:i1)) > 32) exit
      i1 = i1 + 1
    end do
    i2 = len(s)
    do while (i2 >= i1)
      if (iachar(s(i2:i2)) > 32) exit
      i2 = i2 - 1
    end do
    if (i1 > i2) then
      res = ""
    else
      res = s(i1:i2)
    end if
  end function trimSpaces

  function configLoadFile(path) result(rc)
    character(len=*), intent(in) :: path
    integer :: rc, u, ios, eqPos
    character(len=256) :: rawLine, trimmedLine, keyPart, valPart

    rc = -1
    open(newunit=u, file=trim(path), status='old', action='read', iostat=ios)
    if (ios /= 0) return

    do
      read(u, '(A)', iostat=ios) rawLine
      if (ios /= 0) exit
      trimmedLine = trimSpaces(rawLine)
      if (len_trim(trimmedLine) == 0) cycle
      if (trimmedLine(1:1) == '#' .or. trimmedLine(1:1) == ';') cycle

      eqPos = index(trimmedLine, '=')
      if (eqPos <= 1) cycle

      keyPart = toUpperStr(trimSpaces(trimmedLine(1:eqPos-1)))
      valPart = toUpperStr(trimSpaces(trimmedLine(eqPos+1:)))

      select case (trim(keyPart))
      case ("SCREEN", "GEOMETRY")
        if (trim(valPart) == "80X24" .or. trim(valPart) == "0") then
          gConfig%screenMode = mode80x24
        else if (trim(valPart) == "120X40" .or. trim(valPart) == "1") then
          gConfig%screenMode = mode120x40
        else if (trim(valPart) == "NATIVE" .or. trim(valPart) == "2") then
          gConfig%screenMode = modeNative
        end if
      case ("TAB", "TABS", "TAB_WIDTH")
        if (trim(valPart) == "4") then
          gConfig%tabWidth = 4
        else if (trim(valPart) == "8") then
          gConfig%tabWidth = 8
        end if
      case ("LINES", "MAX_LINES")
        if (trim(valPart) == "16K" .or. trim(valPart) == "16384" .or. &
            trim(valPart) == "0") then
          gConfig%linesMode = 0
        else if (trim(valPart) == "32K" .or. trim(valPart) == "32768" .or. &
                 trim(valPart) == "1") then
          gConfig%linesMode = 1
        end if
      case ("RAMDRIVE")
        if (trim(valPart) == "OVERWRITE" .or. trim(valPart) == "OVR" .or. &
            trim(valPart) == "0") then
          gConfig%ramdriveMode = ramdrvModeOverwrite
        else if (trim(valPart) == "PROTECT" .or. trim(valPart) == "PROTECTED" &
                 .or. trim(valPart) == "PRESERVE" .or. &
                 trim(valPart) == "PROT" .or. trim(valPart) == "1") then
          gConfig%ramdriveMode = ramdrvModeProtected
        else if (trim(valPart) == "HIBERNATE" .or. trim(valPart) == "HIB" .or. &
                 trim(valPart) == "2") then
          gConfig%ramdriveMode = ramdrvModeHibernate
        else if (trim(valPart) == "DISABLE" .or. trim(valPart) == "DISABLED" &
                 .or. trim(valPart) == "NONE" .or. trim(valPart) == "OFF" .or. &
                 trim(valPart) == "3") then
          gConfig%ramdriveMode = ramdrvModeDisabled
        end if
      case ("PLUGIN", "PLUGINS")
        if (trim(valPart) == "AUTOLOAD" .or. trim(valPart) == "AUTO" .or. &
            trim(valPart) == "0") then
          gConfig%pluginMode = pluginModeAutoload
        else if (trim(valPart) == "ONDEMAND" .or. trim(valPart) == "DEMAND" &
                 .or. trim(valPart) == "1") then
          gConfig%pluginMode = pluginModeOndemand
        else if (trim(valPart) == "DISABLE" .or. trim(valPart) == "DISABLED" &
                 .or. trim(valPart) == "OFF" .or. trim(valPart) == "2") then
          gConfig%pluginMode = pluginModeDisabled
        end if
      case ("AUTOINDENT", "AUTO_INDENT", "INDENT")
        if (trim(valPart) == "ON" .or. trim(valPart) == "YES" .or. &
            trim(valPart) == "TRUE" .or. trim(valPart) == "1") then
          gConfig%autoIndent = 1
        else if (trim(valPart) == "OFF" .or. trim(valPart) == "NO" .or. &
                 trim(valPart) == "FALSE" .or. trim(valPart) == "0") then
          gConfig%autoIndent = 0
        end if
      end select
    end do
    close(u)
    gConfig%configLoaded = 1
    rc = 0
  end function configLoadFile

  function configLoad() result(rc)
    integer :: rc
    logical :: ex
    inquire(file="SE.CFG", exist=ex)
    if (ex) then
      rc = configLoadFile("SE.CFG")
      return
    end if
    inquire(file="se.cfg", exist=ex)
    if (ex) then
      rc = configLoadFile("se.cfg")
      return
    end if
    rc = -1
  end function configLoad

  function configSaveFile(path) result(rc)
    character(len=*), intent(in) :: path
    integer :: rc, u, ios

    rc = -1
    open(newunit=u, file=trim(path), status='replace', action='write', &
         iostat=ios)
    if (ios /= 0) return

    write(u, '(A)') "# SE Configuration File"
    select case (gConfig%screenMode)
    case (mode80x24)
      write(u, '(A)') "SCREEN=80X24"
    case (mode120x40)
      write(u, '(A)') "SCREEN=120X40"
    case (modeNative)
      write(u, '(A)') "SCREEN=NATIVE"
    end select

    if (gConfig%tabWidth == 4) then
      write(u, '(A)') "TAB=4"
    else
      write(u, '(A)') "TAB=8"
    end if

    if (gConfig%linesMode == 1) then
      write(u, '(A)') "LINES=32K"
    else
      write(u, '(A)') "LINES=16K"
    end if

    select case (gConfig%ramdriveMode)
    case (ramdrvModeOverwrite)
      write(u, '(A)') "RAMDRIVE=OVERWRITE"
    case (ramdrvModeProtected)
      write(u, '(A)') "RAMDRIVE=PROTECTED"
    case (ramdrvModeHibernate)
      write(u, '(A)') "RAMDRIVE=HIBERNATE"
    case (ramdrvModeDisabled)
      write(u, '(A)') "RAMDRIVE=DISABLED"
    end select

    select case (gConfig%pluginMode)
    case (pluginModeAutoload)
      write(u, '(A)') "PLUGINS=AUTOLOAD"
    case (pluginModeOndemand)
      write(u, '(A)') "PLUGINS=ONDEMAND"
    case (pluginModeDisabled)
      write(u, '(A)') "PLUGINS=DISABLED"
    end select

    if (gConfig%autoIndent == 1) then
      write(u, '(A)') "AUTOINDENT=ON"
    else
      write(u, '(A)') "AUTOINDENT=OFF"
    end if

    close(u)
    rc = 0
  end function configSaveFile

  function configSave() result(rc)
    integer :: rc
    rc = configSaveFile("SE.CFG")
  end function configSave
end module se_config
