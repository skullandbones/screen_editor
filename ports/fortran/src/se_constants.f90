! se_constants.f90 - Constants and enumerations for Fortran SE
! Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.
module se_constants
  implicit none
  public

  character(len=*), parameter :: seVersionStr = "v1.2.1"
  character(len=*), parameter :: seProfileStr = "Linux Fortran Profile"

  integer, parameter :: cols80 = 80
  integer, parameter :: rows24 = 24
  integer, parameter :: textRows24 = 23
  integer, parameter :: cols120 = 120
  integer, parameter :: rows40 = 40

  integer, parameter :: mode80x24 = 0
  integer, parameter :: mode120x40 = 1
  integer, parameter :: modeNative = 2

  integer, parameter :: maxLineChars = 1000
  integer, parameter :: maxInputLineChars = 1000
  integer, parameter :: maxDocLinesDefault = 32768
  integer, parameter :: maxFilenameLen = 256

  integer, parameter :: attrNormal = 0
  integer, parameter :: attrInverse = 1
  integer, parameter :: attrDim = 2
  integer, parameter :: attrBold = 3

  integer, parameter :: keyCtrlA = 1
  integer, parameter :: keyCtrlB = 2
  integer, parameter :: keyCtrlC = 3
  integer, parameter :: keyCtrlD = 4
  integer, parameter :: keyCtrlE = 5
  integer, parameter :: keyCtrlF = 6
  integer, parameter :: keyCtrlG = 7
  integer, parameter :: keyBsAlt = 8
  integer, parameter :: keyTab = 9
  integer, parameter :: keyCtrlJ = 10
  integer, parameter :: keyCtrlK = 11
  integer, parameter :: keyCtrlL = 12
  integer, parameter :: keyEnter = 13
  integer, parameter :: keyCtrlN = 14
  integer, parameter :: keyCtrlO = 15
  integer, parameter :: keyCtrlP = 16
  integer, parameter :: keyCtrlQ = 17
  integer, parameter :: keyCtrlR = 18
  integer, parameter :: keyCtrlS = 19
  integer, parameter :: keyCtrlT = 20
  integer, parameter :: keyCtrlU = 21
  integer, parameter :: keyCtrlV = 22
  integer, parameter :: keyCtrlW = 23
  integer, parameter :: keyCtrlX = 24
  integer, parameter :: keyCtrlY = 25
  integer, parameter :: keyCtrlZ = 26
  integer, parameter :: keyEsc = 27
  integer, parameter :: keyBs = 127

  integer, parameter :: keyUp = 128
  integer, parameter :: keyDown = 129
  integer, parameter :: keyLeft = 130
  integer, parameter :: keyRight = 131
  integer, parameter :: keyHome = 132
  integer, parameter :: keyEnd = 133
  integer, parameter :: keyPgUp = 134
  integer, parameter :: keyPgDn = 135
  integer, parameter :: keyDel = 136
  integer, parameter :: keyIns = 137
  integer, parameter :: keyShiftUp = 138
  integer, parameter :: keyShiftDown = 139
  integer, parameter :: keyShiftLeft = 140
  integer, parameter :: keyShiftRight = 141

  integer, parameter :: fmtCPM = 0
  integer, parameter :: fmtLinux = 1

  integer, parameter :: ramdrvModeOverwrite = 0
  integer, parameter :: ramdrvModeProtected = 1
  integer, parameter :: ramdrvModeHibernate = 2
  integer, parameter :: ramdrvModeDisabled = 3

  integer, parameter :: pluginModeAutoload = 0
  integer, parameter :: pluginModeOndemand = 1
  integer, parameter :: pluginModeDisabled = 2

  integer, parameter :: plugCtxEditor    = 0
  integer, parameter :: plugCtxSplash    = 1
  integer, parameter :: plugCtxConfig    = 2
  integer, parameter :: plugCtxMemInfo   = 3
  integer, parameter :: plugCtxPluginMgr = 4
  integer, parameter :: plugCtxHelp      = 5

  character(len=*), parameter :: configFilename = "SE.CFG"
end module se_constants
