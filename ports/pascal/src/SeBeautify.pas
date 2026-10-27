unit SeBeautify;

{$mode objfpc}{$H+}

interface

uses
  SysUtils, SeConfig, SeBuffer;

procedure BeautifyBuffer;

implementation

uses
  SeUiModal, SeUiRender, SeEditor;

const
  Z80_MNEMONICS: array[0..68] of string = (
    'LD', 'ADD', 'ADC', 'SUB', 'SBC', 'AND', 'OR', 'XOR', 'CP', 'INC', 'DEC',
    'JP', 'JR', 'CALL', 'RET', 'RETI', 'RETN', 'RST', 'DJNZ', 'PUSH', 'POP',
    'EX', 'EXX', 'LDI', 'LDIR', 'LDD', 'LDDR', 'CPI', 'CPIR', 'CPD', 'CPDR',
    'INI', 'INIR', 'IND', 'INDR', 'OUTI', 'OTIR', 'OUTD', 'OTDR', 'IN', 'OUT',
    'RLCA', 'RLA', 'RRCA', 'RRA', 'RLC', 'RL', 'RRC', 'RR', 'SLA', 'SRA',
    'SRL', 'BIT', 'SET', 'RES', 'DAA', 'CPL', 'NEG', 'CCF', 'SCF', 'NOP',
    'HALT', 'DI', 'EI', 'IM', 'DB', 'DW', 'DS', 'EQU'
  );

function IsZ80Mnemonic(const AWord: string): Boolean;
var
  u: string;
  i: Integer;
begin
  u := UpperCase(AWord);
  if (u = 'ORG') or (u = 'INCLUDE') or (u = 'ALIGN') or
     (u = 'PUBLIC') or (u = 'EXTERN') then
    Exit(True);

  for i := Low(Z80_MNEMONICS) to High(Z80_MNEMONICS) do
    if u = Z80_MNEMONICS[i] then
      Exit(True);
  Result := False;
end;

function BeautifyZ80Line(const ASrc: TBytes): TBytes;
var
  s, trimmed, labelStr, rest, outStr: string;
  spPos, tabPos, splitPos: Integer;
  tok: string;
begin
  if Length(ASrc) = 0 then
  begin
    SetLength(Result, 0);
    Exit;
  end;

  SetString(s, PChar(@ASrc[0]), Length(ASrc));
  while (Length(s) > 0) and ((s[Length(s)] = ' ') or (s[Length(s)] = #9)) do
    Delete(s, Length(s), 1);

  trimmed := TrimLeft(s);
  if (trimmed = '') or (trimmed[1] = ';') then
  begin
    SetLength(Result, Length(s));
    if Length(s) > 0 then
      Move(s[1], Result[0], Length(s));
    Exit;
  end;

  labelStr := '';
  rest := trimmed;

  spPos := Pos(' ', trimmed);
  tabPos := Pos(#9, trimmed);
  splitPos := 0;
  if (spPos > 0) and (tabPos > 0) then
  begin
    if spPos < tabPos then splitPos := spPos else splitPos := tabPos;
  end
  else if spPos > 0 then
    splitPos := spPos
  else if tabPos > 0 then
    splitPos := tabPos;

  if splitPos > 0 then
  begin
    tok := Copy(trimmed, 1, splitPos - 1);
    if (Length(tok) > 0) and ((tok[Length(tok)] = ':') or
        not IsZ80Mnemonic(tok)) then
    begin
      labelStr := tok;
      rest := TrimLeft(Copy(trimmed, splitPos + 1,
        Length(trimmed) - splitPos));
    end;
  end
  else if (Length(trimmed) > 0) and (trimmed[Length(trimmed)] = ':') then
  begin
    SetLength(Result, Length(trimmed));
    Move(trimmed[1], Result[0], Length(trimmed));
    Exit;
  end;

  if labelStr <> '' then
    outStr := labelStr + #9 + rest
  else
    outStr := #9 + rest;

  if Length(outStr) > MAX_LINE_CHARS then
    SetLength(outStr, MAX_LINE_CHARS);

  SetLength(Result, Length(outStr));
  if Length(outStr) > 0 then
    Move(outStr[1], Result[0], Length(outStr));
end;

function SameBytes(const A, B: TBytes): Boolean;
var
  i, len: Cardinal;
begin
  len := Length(A);
  if len <> Cardinal(Length(B)) then
    Exit(False);
  for i := 0 to len - 1 do
    if A[i] <> B[i] then
      Exit(False);
  Result := True;
end;

procedure BeautifyBuffer;
var
  cr, cc, tot, r, changed: Cardinal;
  isAsm: Boolean;
  name: string;
  orig, formatted, trimmed: TBytes;
  len: Cardinal;
begin
  GetCurPos(cr, cc);
  PackLine(cr);

  name := LowerCase(GCurrentFilename);
  isAsm := (Pos('.asm', name) > 0) or (Pos('.inc', name) > 0) or
           (Pos('.z80', name) > 0);
  tot := GetTotalLines;
  changed := 0;

  for r := 0 to tot - 1 do
  begin
    orig := GetLineBytes(r);
    if isAsm then
      formatted := BeautifyZ80Line(orig)
    else
    begin
      trimmed := Copy(orig, 0, Length(orig));
      while (Length(trimmed) > 0) and
            ((trimmed[Length(trimmed) - 1] = 32) or
             (trimmed[Length(trimmed) - 1] = 9)) do
      begin
        len := Length(trimmed);
        SetLength(trimmed, len - 1);
      end;
      formatted := trimmed;
    end;

    if not SameBytes(formatted, orig) then
    begin
      SetLineBytes(r, formatted);
      Inc(changed);
    end;
  end;

  UnpackLine(GCurRow);
  if changed > 0 then
  begin
    GFileModified := 1;
    RenderAllLines;
    ModalNotifyStatus('Beautify Complete',
      IntToStr(changed) + ' line(s) formatted.');
  end
  else
  begin
    RenderAllLines;
    ModalNotifyStatus('Beautify', 'Buffer is already formatted.');
  end;
end;

end.
