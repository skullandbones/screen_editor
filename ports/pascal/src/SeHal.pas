unit SeHal;

{$mode objfpc}{$H+}

interface

uses
  SysUtils, Classes, BaseUnix, Termio, SeConfig;

const
  ATTR_NORMAL  = 0;
  ATTR_INVERSE = 1;
  ATTR_DIM     = 2;
  ATTR_BOLD    = 3;

type
  TStringArray = array of string;

var
  GResizePending: Boolean = False;

procedure HalConsoleInit;
procedure HalConsoleCleanup;
procedure HalConsoleFlush;
procedure HalConsoleClear;
procedure HalConsoleClearEol;
procedure HalConsoleLocate(ARow, ACol: Byte);
procedure HalConsoleSetAttr(AAttr: Byte);
procedure HalConsoleSetCursorVis(AVis: Byte);
procedure HalConsoleGetNativeSize(out ARows, ACols: Byte);
procedure HalConsoleGetSize(out ARows, ACols: Byte);
procedure HalConsolePutc(C: Byte);
procedure HalConsolePuts(const S: string);

function HalKeyboardGetKey: Byte;
function HalConsoleCheckKey: LongInt;

function HalStorageGetFreeKb: Word;
function CaseInsensitiveResolve(const APath: string): string;
function HalStorageFileExists(const AFilename: string): Byte;
function HalStorageListDir(const APath: string;
  AMaxEntries: Cardinal): TStringArray;

implementation

var
  OrigTermios: Termios;
  RawModeActive: Boolean = False;
  OutBuf: TBytes;
  OutBufLen: Cardinal = 0;

  KeyBuf: array[0..511] of Byte;
  KeyHead: Cardinal = 0;
  KeyTail: Cardinal = 0;

procedure HalConsoleFlush;
begin
  if OutBufLen > 0 then
  begin
    fpWrite(1, OutBuf[0], OutBufLen);
    OutBufLen := 0;
  end;
end;

procedure BufWrite(const S: string);
var
  len, req: Cardinal;
begin
  len := Length(S);
  if len = 0 then
    Exit;
  req := OutBufLen + len;
  if req > Cardinal(Length(OutBuf)) then
    SetLength(OutBuf, req + 2048);
  Move(S[1], OutBuf[OutBufLen], len);
  Inc(OutBufLen, len);
end;

procedure BufWriteBytes(const B: array of Byte; ACount: Cardinal);
var
  req: Cardinal;
begin
  if ACount = 0 then
    Exit;
  req := OutBufLen + ACount;
  if req > Cardinal(Length(OutBuf)) then
    SetLength(OutBuf, req + 2048);
  Move(B[0], OutBuf[OutBufLen], ACount);
  Inc(OutBufLen, ACount);
end;

procedure HandleSigWinch(ASig: LongInt); cdecl;
begin
  GResizePending := True;
end;

procedure HalConsoleInit;
var
  raw: Termios;
begin
  if RawModeActive then
    Exit;

  SetLength(OutBuf, 4096);
  OutBufLen := 0;

  if TCGetAttr(0, OrigTermios) = 0 then
  begin
    raw := OrigTermios;
    raw.c_iflag := raw.c_iflag and
      not (BRKINT or ICRNL or INPCK or ISTRIP or IXON);
    raw.c_oflag := raw.c_oflag and not (OPOST);
    raw.c_cflag := raw.c_cflag or (CS8);
    raw.c_lflag := raw.c_lflag and not (ECHO or ICANON or IEXTEN or ISIG);
    raw.c_cc[VMIN] := 0;
    raw.c_cc[VTIME] := 0;
    TCSetAttr(0, TCSAFLUSH, raw);
    RawModeActive := True;
  end;

  fpSignal(SIGWINCH, signalhandler(@HandleSigWinch));

  BufWrite(#27'[0m'#27'[?25h'#27'[2J'#27'[H');
  HalConsoleFlush;
end;

procedure HalConsoleCleanup;
begin
  if not RawModeActive then
    Exit;

  BufWrite(#27'[0m'#27'[?25h'#27'[2J'#27'[H' +
    #13#10'Exiting SE. Returned to OS prompt.'#13#10);
  HalConsoleFlush;

  TCSetAttr(0, TCSAFLUSH, OrigTermios);
  RawModeActive := False;
end;

procedure HalConsoleClear;
begin
  BufWrite(#27'[2J'#27'[H');
end;

procedure HalConsoleClearEol;
begin
  BufWrite(#27'[K');
end;

procedure HalConsoleLocate(ARow, ACol: Byte);
begin
  BufWrite(#27'[' + IntToStr(ARow) + ';' + IntToStr(ACol) + 'H');
end;

procedure HalConsoleSetAttr(AAttr: Byte);
begin
  case AAttr of
    ATTR_INVERSE: BufWrite(#27'[7m');
    ATTR_DIM:     BufWrite(#27'[2m');
    ATTR_BOLD:    BufWrite(#27'[1m');
  else
    BufWrite(#27'[0m');
  end;
end;

procedure HalConsoleSetCursorVis(AVis: Byte);
begin
  if AVis <> 0 then
    BufWrite(#27'[?25h')
  else
    BufWrite(#27'[?25l');
end;

procedure HalConsoleGetNativeSize(out ARows, ACols: Byte);
var
  ws: TWinSize;
  r, c: Word;
begin
  ARows := ROWS_24;
  ACols := COLS_80;
  if (FpIOCtl(1, TIOCGWINSZ, @ws) = 0) and (ws.ws_col >= 40) then
  begin
    c := ws.ws_col;
    r := ws.ws_row;
    if c > 240 then c := 240;
    if r > 100 then r := 100
    else if r < 10 then r := ROWS_24;
    ARows := Byte(r);
    ACols := Byte(c);
  end;
end;

procedure HalConsoleGetSize(out ARows, ACols: Byte);
begin
  if GConfig.screen_mode = MODE_80X24 then
  begin
    ARows := ROWS_24;
    ACols := COLS_80;
  end
  else if GConfig.screen_mode = MODE_120X40 then
  begin
    ARows := ROWS_40;
    ACols := COLS_120;
  end
  else
    HalConsoleGetNativeSize(ARows, ACols);
end;

procedure HalConsolePutc(C: Byte);
begin
  BufWriteBytes([C], 1);
end;

procedure HalConsolePuts(const S: string);
begin
  BufWrite(S);
end;

{ Keyboard Input Engine }

function FillRawBuf(ATimeoutMs: LongInt): LongInt;
var
  pfd: TPollFd;
  ret: LongInt;
  temp: array[0..255] of Byte;
  n: TSsize;
begin
  if KeyHead < KeyTail then
    Exit(KeyTail - KeyHead);

  pfd.fd := 0;
  pfd.events := POLLIN;
  pfd.revents := 0;
  ret := fpPoll(@pfd, 1, ATimeoutMs);
  if (ret <= 0) or ((pfd.revents and POLLIN) = 0) then
    Exit(0);

  n := fpRead(0, temp[0], SizeOf(temp));
  if n <= 0 then
    Exit(0);

  Move(temp[0], KeyBuf[0], n);
  KeyHead := 0;
  KeyTail := n;
  Result := n;
end;

function GetRawByte(ATimeoutMs: LongInt): LongInt;
begin
  if KeyHead < KeyTail then
  begin
    Result := KeyBuf[KeyHead];
    Inc(KeyHead);
    Exit;
  end;

  if FillRawBuf(ATimeoutMs) > 0 then
  begin
    if KeyHead < KeyTail then
    begin
      Result := KeyBuf[KeyHead];
      Inc(KeyHead);
      Exit;
    end;
  end;
  Result := -1;
end;

procedure UngetRawByte(B: LongInt);
var
  t: Cardinal;
begin
  if B < 0 then
    Exit;

  if KeyHead > 0 then
  begin
    Dec(KeyHead);
    KeyBuf[KeyHead] := Byte(B);
  end
  else if KeyTail < SizeOf(KeyBuf) then
  begin
    t := KeyTail;
    Move(KeyBuf[0], KeyBuf[1], t);
    KeyBuf[0] := Byte(B);
    KeyTail := t + 1;
  end;
end;

procedure DrainCsiSequence;
var
  i: Integer;
  b: LongInt;
begin
  for i := 0 to 31 do
  begin
    b := GetRawByte(25);
    if b < 0 then
      Break;
    if b = $1B then
    begin
      UngetRawByte(b);
      Break;
    end;
    if (b >= $40) and (b <= $7E) then
      Break;
  end;
end;

function HalConsoleCheckKey: LongInt;
var
  pfd: TPollFd;
  ret: LongInt;
begin
  if KeyHead < KeyTail then
    Exit(1);
  pfd.fd := 0;
  pfd.events := POLLIN;
  pfd.revents := 0;
  ret := fpPoll(@pfd, 1, 0);
  if (ret > 0) and ((pfd.revents and POLLIN) <> 0) then
    Exit(1);
  Exit(0);
end;

function HalKeyboardGetKey: Byte;
var
  b0, b1, b2: LongInt;
  prefix, modifier: Cardinal;
  in_modifier: Boolean;
  c: Byte;
begin
  HalConsoleFlush;
  b0 := GetRawByte(50);
  if b0 < 0 then
    Exit(0);

  c := Byte(b0);
  if c = KEY_BS_ALT then
    Exit(KEY_BS);
  if c = 10 then
    Exit(KEY_ENTER);
  if c <> KEY_ESC then
    Exit(c);

  b1 := GetRawByte(50);
  if b1 < 0 then
    Exit(KEY_ESC);

  if (b1 = Ord('<')) or (b1 = Ord('t')) or (b1 = Ord('T')) then
    Exit(KEY_CTRL_T);
  if (b1 = Ord('>')) or (b1 = Ord('b')) or (b1 = Ord('B')) then
    Exit(KEY_CTRL_G);

  if b1 = Ord('[') then
  begin
    b2 := GetRawByte(50);
    if b2 < 0 then
      Exit(0);

    case Chr(b2) of
      'A': Exit(KEY_UP);
      'B': Exit(KEY_DOWN);
      'C': Exit(KEY_RIGHT);
      'D': Exit(KEY_LEFT);
      'a': Exit(KEY_SHIFT_UP);
      'b': Exit(KEY_SHIFT_DOWN);
      'c': Exit(KEY_SHIFT_RIGHT);
      'd': Exit(KEY_SHIFT_LEFT);
      'H': Exit(KEY_HOME);
      'F': Exit(KEY_END);
      'L', '@': Exit(KEY_INS);
      '0'..'9', ';':
        begin
          prefix := 0;
          modifier := 0;
          in_modifier := False;
          while Chr(b2) in ['0'..'9', ';'] do
          begin
            if Chr(b2) = ';' then
              in_modifier := True
            else if not in_modifier then
              prefix := prefix * 10 + Cardinal(b2 - Ord('0'))
            else
              modifier := modifier * 10 + Cardinal(b2 - Ord('0'));
            b2 := GetRawByte(50);
            if b2 < 0 then Exit(0);
          end;

          case Chr(b2) of
            '~':
              case prefix of
                1, 7: Exit(KEY_HOME);
                2:    Exit(KEY_INS);
                3:    Exit(KEY_DEL);
                4, 8: Exit(KEY_END);
                5:    Exit(KEY_PGUP);
                6:    Exit(KEY_PGDN);
              else
                Exit(0);
              end;
            'A', 'a':
              if (modifier = 2) or (prefix = 2) or (Chr(b2) = 'a') then
                Exit(KEY_SHIFT_UP)
              else
                Exit(KEY_UP);
            'B', 'b':
              if (modifier = 2) or (prefix = 2) or (Chr(b2) = 'b') then
                Exit(KEY_SHIFT_DOWN)
              else
                Exit(KEY_DOWN);
            'C', 'c':
              if (modifier = 2) or (prefix = 2) or (Chr(b2) = 'c') then
                Exit(KEY_SHIFT_RIGHT)
              else
                Exit(KEY_RIGHT);
            'D', 'd':
              if (modifier = 2) or (prefix = 2) or (Chr(b2) = 'd') then
                Exit(KEY_SHIFT_LEFT)
              else
                Exit(KEY_LEFT);
            'L', '@': Exit(KEY_INS);
            'H':
              if modifier = 5 then
                Exit(KEY_CTRL_T)
              else
                Exit(KEY_HOME);
            'F':
              if modifier = 5 then
                Exit(KEY_CTRL_G)
              else
                Exit(KEY_END);
          else
            if not ((b2 >= $40) and (b2 <= $7E)) then
              DrainCsiSequence;
            Exit(0);
          end;
        end;
    else
      if not ((b2 >= $40) and (b2 <= $7E)) then
        DrainCsiSequence;
      Exit(0);
    end;
  end
  else if b1 = Ord('O') then
  begin
    b2 := GetRawByte(50);
    if b2 < 0 then
      Exit(0);
    case Chr(b2) of
      'H': Exit(KEY_HOME);
      'F': Exit(KEY_END);
      'A': Exit(KEY_UP);
      'B': Exit(KEY_DOWN);
      'C': Exit(KEY_RIGHT);
      'D': Exit(KEY_LEFT);
    else
      Exit(0);
    end;
  end;

  UngetRawByte(b1);
  Result := KEY_ESC;
end;

{ Storage Operations }

function HalStorageGetFreeKb: Word;
begin
  Result := 32;
end;

function CaseInsensitiveResolve(const APath: string): string;
var
  sr: TSearchRec;
  dir, base, pNoDrive: string;
begin
  if APath = '' then Exit('');
  pNoDrive := APath;
  if (Length(APath) >= 2) and (APath[2] = ':') then
    pNoDrive := Copy(APath, 3, Length(APath) - 2)
  else if (Length(APath) >= 3) and (APath[3] = ':') then
    pNoDrive := Copy(APath, 4, Length(APath) - 3);

  if FileExists(pNoDrive) then
    Exit(pNoDrive);

  dir := ExtractFileDir(pNoDrive);
  if dir = '' then dir := '.';
  base := ExtractFileName(pNoDrive);

  if FindFirst(IncludeTrailingPathDelimiter(dir) + '*', faAnyFile, sr) = 0 then
  begin
    repeat
      if (sr.Attr and faDirectory) = 0 then
      begin
        if AnsiCompareText(sr.Name, base) = 0 then
        begin
          if dir = '.' then
            Result := sr.Name
          else
            Result := IncludeTrailingPathDelimiter(dir) + sr.Name;
          FindClose(sr);
          Exit;
        end;
      end;
    until FindNext(sr) <> 0;
    FindClose(sr);
  end;

  Result := pNoDrive;
end;

function HalStorageFileExists(const AFilename: string): Byte;
var
  resolved: string;
begin
  if AFilename = '' then
    Exit(0);
  resolved := CaseInsensitiveResolve(AFilename);
  if FileExists(resolved) then
    Exit(1)
  else
    Exit(0);
end;

procedure SortStrings(var AList: TStringArray);
var
  i, j, n: Integer;
  temp: string;
begin
  n := Length(AList);
  if n < 2 then
    Exit;
  for i := 0 to n - 2 do
    for j := i + 1 to n - 1 do
      if AnsiCompareText(AList[i], AList[j]) > 0 then
      begin
        temp := AList[i];
        AList[i] := AList[j];
        AList[j] := temp;
      end;
end;

function HalStorageListDir(const APath: string;
  AMaxEntries: Cardinal): TStringArray;
var
  dirPath, expPath: string;
  sr: TSearchRec;
  dirs, files: TStringArray;
  dCount, fCount, outCount: Cardinal;
  i: Integer;
begin
  if APath = '' then
    dirPath := '.'
  else
    dirPath := APath;

  SetLength(dirs, 0);
  SetLength(files, 0);
  dCount := 0;
  fCount := 0;

  if FindFirst(IncludeTrailingPathDelimiter(dirPath) + '*',
               faAnyFile, sr) = 0 then
  begin
    repeat
      if (sr.Name = '') or (sr.Name[1] = '.') then
        Continue;
      if (sr.Attr and faDirectory) <> 0 then
      begin
        Inc(dCount);
        SetLength(dirs, dCount);
        dirs[dCount - 1] := sr.Name + '/';
      end
      else
      begin
        Inc(fCount);
        SetLength(files, fCount);
        files[fCount - 1] := sr.Name;
      end;
    until FindNext(sr) <> 0;
    FindClose(sr);
  end;

  SortStrings(dirs);
  SortStrings(files);

  expPath := ExcludeTrailingPathDelimiter(ExpandFileName(dirPath));
  if expPath <> '' then
  begin
    Inc(dCount);
    SetLength(dirs, dCount);
    for i := Integer(dCount) - 1 downto 1 do
      dirs[i] := dirs[i - 1];
    dirs[0] := '../';
  end;

  outCount := 0;
  SetLength(Result, 0);

  if Length(dirs) > 0 then
  begin
    for i := 0 to Length(dirs) - 1 do
    begin
      if outCount >= AMaxEntries then
        Break;
      Inc(outCount);
      SetLength(Result, outCount);
      Result[outCount - 1] := dirs[i];
    end;
  end;

  if Length(files) > 0 then
  begin
    for i := 0 to Length(files) - 1 do
    begin
      if outCount >= AMaxEntries then
        Break;
      Inc(outCount);
      SetLength(Result, outCount);
      Result[outCount - 1] := files[i];
    end;
  end;
end;

finalization
  HalConsoleCleanup;

end.
