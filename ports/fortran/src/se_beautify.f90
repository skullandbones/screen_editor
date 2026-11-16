! se_beautify.f90 - Z80 Assembly & C code beautifier engine
! Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.
module se_beautify
  use se_constants
  use se_buffer
  implicit none
  public

contains

  function toUpperWord(s) result(res)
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
  end function toUpperWord

  function isZ80Mnemonic(w) result(res)
    character(len=*), intent(in) :: w
    character(len=len(w)) :: up
    logical :: res

    up = toUpperWord(w)
    select case (trim(up))
    case ("LD", "ADD", "ADC", "SUB", "SBC", "AND", "OR", "XOR", "CP", &
          "INC", "DEC", "JP", "JR", "CALL", "RET", "RETI", "RETN", "RST", &
          "DJNZ", "PUSH", "POP", "EX", "EXX", "LDI", "LDIR", "LDD", &
          "LDDR", "CPI", "CPIR", "CPD", "CPDR", "INI", "INIR", "IND", &
          "INDR", "OUTI", "OTIR", "OUTD", "OTDR", "IN", "OUT", "RLCA", &
          "RLA", "RRCA", "RRA", "RLC", "RL", "RRC", "RR", "SLA", "SRA", &
          "SRL", "BIT", "SET", "RES", "DAA", "CPL", "NEG", "CCF", "SCF", &
          "NOP", "HALT", "DI", "EI", "IM", "DB", "DW", "DS", "EQU", &
          "ORG", "INCLUDE", "ALIGN", "PUBLIC", "EXTERN")
      res = .true.
    case default
      res = .false.
    end select
  end function isZ80Mnemonic

  function trimLeftStr(s) result(res)
    character(len=*), intent(in) :: s
    character(len=:), allocatable :: res
    integer :: i
    i = 1
    do while (i <= len(s))
      if (s(i:i) /= ' ' .and. s(i:i) /= achar(9)) exit
      i = i + 1
    end do
    if (i > len(s)) then
      res = ""
    else
      res = s(i:)
    end if
  end function trimLeftStr

  function beautifyZ80Line(src) result(outStr)
    character(len=*), intent(in) :: src
    character(len=:), allocatable :: outStr
    character(len=:), allocatable :: trimmed, s, rest, labelPart, instrPart
    character(len=:), allocatable :: commentPart, opPart, operandsPart
    integer :: splitIdx, semiIdx, i, l

    s = trim(src)
    trimmed = trimLeftStr(s)
    if (len(trimmed) == 0 .or. trimmed(1:1) == ';') then
      outStr = s
      return
    end if

    labelPart = ""
    rest = trimmed
    splitIdx = 0
    do i = 1, len(trimmed)
      if (trimmed(i:i) == ' ' .or. trimmed(i:i) == achar(9)) then
        splitIdx = i
        exit
      end if
    end do

    if (splitIdx > 1) then
      labelPart = trimmed(1:splitIdx - 1)
      l = len(labelPart)
      if (labelPart(l:l) == ':' .or. .not. isZ80Mnemonic(labelPart)) then
        rest = trimLeftStr(trimmed(splitIdx + 1:))
      else
        labelPart = ""
        rest = trimmed
      end if
    else
      l = len(trimmed)
      if (l > 0 .and. trimmed(l:l) == ':') then
        outStr = trimmed
        return
      end if
    end if

    if (len(labelPart) > 0) then
      outStr = labelPart // achar(9)
    else
      outStr = achar(9) // ""
    end if

    semiIdx = index(rest, ';')
    commentPart = ""
    instrPart = rest
    if (semiIdx > 0) then
      instrPart = trim(rest(1:semiIdx - 1))
      commentPart = rest(semiIdx:)
    end if

    splitIdx = 0
    do i = 1, len(instrPart)
      if (instrPart(i:i) == ' ' .or. instrPart(i:i) == achar(9)) then
        splitIdx = i
        exit
      end if
    end do

    if (splitIdx > 1) then
      opPart = toUpperWord(instrPart(1:splitIdx - 1))
      operandsPart = trimLeftStr(instrPart(splitIdx + 1:))
      outStr = outStr // opPart // achar(9) // operandsPart
    else if (len(instrPart) > 0) then
      opPart = toUpperWord(instrPart)
      outStr = outStr // opPart
    end if

    if (len(commentPart) > 0) then
      l = len(outStr)
      if (l < 40) then
        do i = 1, 40 - l
          outStr = outStr // " "
        end do
      else
        outStr = outStr // "  "
      end if
      outStr = outStr // commentPart
    end if
  end function beautifyZ80Line

  subroutine beautifyAssemblyBuffer()
    integer :: r, tot
    character(len=:), allocatable :: origLine, formattedLine

    call packLine(curRow)
    tot = getTotalLines()
    do r = 0, tot - 1
      call getLineText(r, origLine)
      formattedLine = beautifyZ80Line(origLine)
      call setLineText(r, formattedLine)
    end do
    fileModified = 1
    call unpackLine(curRow)
  end subroutine beautifyAssemblyBuffer

  subroutine beautifyBuffer()
    call beautifyAssemblyBuffer()
  end subroutine beautifyBuffer
end module se_beautify
