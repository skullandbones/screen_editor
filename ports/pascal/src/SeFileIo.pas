unit SeFileIo;

{$mode objfpc}{$H+}

interface

uses
  SysUtils, Classes, SeConfig, SeBuffer;

function FileLoad(const AFilename: string): Integer;
function FileInsert(const AFilename: string): Integer;
function FileSave(const AFilename: string; AFormat: Byte): Integer;
function FileSaveBlock(const AFilename: string;
  AStartRow, AEndRow: Cardinal; AFormat: Byte): Integer;

implementation

uses
  SeHal;

function ResolveRealPath(const APath: string): string;
begin
  Result := CaseInsensitiveResolve(APath);
end;

function ResolveSavePath(const APath: string): string;
begin
  if APath = '' then
    Exit(APath);
  if (Length(APath) >= 2) and (APath[2] = ':') and not FileExists(APath) then
    Exit(Copy(APath, 3, Length(APath) - 2));
  if (Length(APath) >= 3) and (APath[3] = ':') and not FileExists(APath) then
    Exit(Copy(APath, 4, Length(APath) - 3));
  Result := APath;
end;

function FileLoad(const AFilename: string): Integer;
var
  fs: TFileStream;
  realPath: string;
  data: TBytes;
  size: Int64;
  i, curLen: Cardinal;
  ch: Byte;
  sawCrlf, sawLf: Boolean;
  parsedLines: TLines;
  cur: TBytes;
  pCount: Cardinal;
begin
  if AFilename = '' then
    Exit(-1);

  realPath := ResolveRealPath(AFilename);
  if not FileExists(realPath) then
  begin
    BufferResetEmpty;
    GCurrentFilename := AFilename;
    GFileFormat := FMT_LINUX;
    Exit(0);
  end;

  try
    fs := TFileStream.Create(realPath, fmOpenRead or fmShareDenyNone);
    try
      size := fs.Size;
      SetLength(data, size);
      if size > 0 then
        fs.ReadBuffer(data[0], size);
    finally
      fs.Free;
    end;
  except
    BufferResetEmpty;
    GCurrentFilename := AFilename;
    GFileFormat := FMT_LINUX;
    Exit(0);
  end;

  BufferResetEmpty;
  if (Length(AFilename) >= 2) and (AFilename[2] = ':') then
    GCurrentFilename := Copy(AFilename, 1, 2) + ExtractFileName(realPath)
  else if (Length(AFilename) >= 3) and (AFilename[3] = ':') then
    GCurrentFilename := Copy(AFilename, 1, 3) + ExtractFileName(realPath)
  else if ExtractFileDir(AFilename) <> '' then
    GCurrentFilename :=
      IncludeTrailingPathDelimiter(ExtractFileDir(AFilename)) +
      ExtractFileName(realPath)
  else
    GCurrentFilename := ExtractFileName(realPath);
  GIsLoadingFile := 1;

  SetLength(parsedLines, 0);
  pCount := 0;
  SetLength(cur, 0);
  curLen := 0;
  sawCrlf := False;
  sawLf := False;

  i := 0;
  while i < Cardinal(Length(data)) do
  begin
    ch := data[i];
    if ch = $1A then
      Break;

    if ch = 13 then
    begin
      if (i + 1 < Cardinal(Length(data))) and (data[i + 1] = 10) then
      begin
        sawCrlf := True;
        Inc(i);
      end;
      Inc(pCount);
      SetLength(parsedLines, pCount);
      parsedLines[pCount - 1] := cur;
      SetLength(cur, 0);
      curLen := 0;
    end
    else if ch = 10 then
    begin
      sawLf := True;
      Inc(pCount);
      SetLength(parsedLines, pCount);
      parsedLines[pCount - 1] := cur;
      SetLength(cur, 0);
      curLen := 0;
    end
    else
    begin
      if curLen < MAX_INPUT_LINE_CHARS then
      begin
        Inc(curLen);
        SetLength(cur, curLen);
        cur[curLen - 1] := ch;
      end;
    end;
    Inc(i);
  end;

  if (curLen > 0) or (pCount = 0) then
  begin
    Inc(pCount);
    SetLength(parsedLines, pCount);
    parsedLines[pCount - 1] := cur;
  end;

  if pCount > GMaxDocLines then
  begin
    pCount := GMaxDocLines;
    SetLength(parsedLines, pCount);
  end;

  GLines := parsedLines;
  if sawCrlf then
    GFileFormat := FMT_CPM
  else if sawLf then
    GFileFormat := FMT_LINUX
  else
    GFileFormat := FMT_LINUX;

  GIsLoadingFile := 0;
  GFileModified := 0;
  GCurRow := 0;
  GCurCol := 0;
  GTargetVisCol := 0;
  GViewTopRow := 0;
  GViewLeftCol := 0;

  UnpackLine(0);
  Result := 0;
end;

function FileInsert(const AFilename: string): Integer;
var
  fs: TFileStream;
  realPath: string;
  data, cur: TBytes;
  size: Int64;
  i, curLen, insCount, r: Cardinal;
  ch: Byte;
  insLines: TLines;
begin
  if AFilename = '' then
    Exit(-1);
  realPath := ResolveRealPath(AFilename);
  if not FileExists(realPath) then
    Exit(-1);

  try
    fs := TFileStream.Create(realPath, fmOpenRead or fmShareDenyNone);
    try
      size := fs.Size;
      SetLength(data, size);
      if size > 0 then
        fs.ReadBuffer(data[0], size);
    finally
      fs.Free;
    end;
  except
    Exit(-1);
  end;

  SetLength(insLines, 0);
  insCount := 0;
  SetLength(cur, 0);
  curLen := 0;

  i := 0;
  while i < Cardinal(Length(data)) do
  begin
    ch := data[i];
    if ch = $1A then
      Break;

    if ch = 13 then
    begin
      if (i + 1 < Cardinal(Length(data))) and (data[i + 1] = 10) then
        Inc(i);
      Inc(insCount);
      SetLength(insLines, insCount);
      insLines[insCount - 1] := cur;
      SetLength(cur, 0);
      curLen := 0;
    end
    else if ch = 10 then
    begin
      Inc(insCount);
      SetLength(insLines, insCount);
      insLines[insCount - 1] := cur;
      SetLength(cur, 0);
      curLen := 0;
    end
    else
    begin
      if curLen < MAX_INPUT_LINE_CHARS then
      begin
        Inc(curLen);
        SetLength(cur, curLen);
        cur[curLen - 1] := ch;
      end;
    end;
    Inc(i);
  end;

  if (curLen > 0) or (insCount = 0) then
  begin
    Inc(insCount);
    SetLength(insLines, insCount);
    insLines[insCount - 1] := cur;
  end;

  for r := 0 to insCount - 1 do
    InsertLineAt(GCurRow + 1 + r, insLines[r]);

  GFileModified := 1;
  Result := 0;
end;

function FileSave(const AFilename: string; AFormat: Byte): Integer;
var
  targetPath: string;
  fs: TFileStream;
  r, tot: Cardinal;
  line: TBytes;
  eolCpm: array[0..1] of Byte = (13, 10);
  eolLinux: array[0..0] of Byte = (10);
begin
  if AFilename <> '' then
    targetPath := AFilename
  else
    targetPath := GCurrentFilename;

  if targetPath = '' then
    Exit(-1);

  PackLine(GCurRow);

  try
    fs := TFileStream.Create(ResolveSavePath(targetPath), fmCreate);
    try
      tot := Length(GLines);
      for r := 0 to tot - 1 do
      begin
        line := GetLineBytes(r);
        if Length(line) > 0 then
          fs.WriteBuffer(line[0], Length(line));
        if AFormat = FMT_CPM then
          fs.WriteBuffer(eolCpm[0], 2)
        else
          fs.WriteBuffer(eolLinux[0], 1);
      end;
    finally
      fs.Free;
    end;
    GCurrentFilename := targetPath;
    GFileFormat := AFormat;
    GFileModified := 0;
    Result := 0;
  except
    Result := -1;
  end;
end;

function FileSaveBlock(const AFilename: string;
  AStartRow, AEndRow: Cardinal; AFormat: Byte): Integer;
var
  fs: TFileStream;
  r, tot: Cardinal;
  line: TBytes;
  eolCpm: array[0..1] of Byte = (13, 10);
  eolLinux: array[0..0] of Byte = (10);
begin
  if AFilename = '' then
    Exit(-1);

  PackLine(GCurRow);
  tot := Length(GLines);
  if tot > 0 then
    AEndRow := tot - 1
  else
    AEndRow := 0;

  try
    fs := TFileStream.Create(ResolveSavePath(AFilename), fmCreate);
    try
      for r := AStartRow to AEndRow do
      begin
        line := GetLineBytes(r);
        if Length(line) > 0 then
          fs.WriteBuffer(line[0], Length(line));
        if AFormat = FMT_CPM then
          fs.WriteBuffer(eolCpm[0], 2)
        else
          fs.WriteBuffer(eolLinux[0], 1);
      end;
    finally
      fs.Free;
    end;
    Result := 0;
  except
    Result := -1;
  end;
end;

end.
