unit SeBuffer;

{$mode objfpc}{$H+}

interface

uses
  SysUtils, SeConfig;

const
  MAX_DOC_LINES_DEFAULT = 32768;

type
  TLines = array of TBytes;

var
  GLines: TLines;
  GMaxDocLines: Cardinal;
  GViewTopRow: Cardinal;
  GViewLeftCol: Cardinal;
  GCurRow: Cardinal;
  GCurCol: Cardinal;
  GTargetVisCol: Cardinal;
  GInsertMode: Byte;
  GFileModified: Byte;
  GActiveLineBuf: TBytes;
  GActiveLineDirty: Byte;
  GCurrentFilename: string;
  GFileFormat: Byte;
  GIsLoadingFile: Byte;

function BufferInit: Integer;
procedure BufferResetEmpty;
procedure UnpackLine(ARow: Cardinal);
procedure PackLine(ARow: Cardinal);
function InsertLineAt(ARow: Cardinal; const AText: TBytes): Integer;
function DeleteLineAt(ARow: Cardinal): Integer;
function GetLineLen(ARow: Cardinal): Cardinal;
function GetLineBytes(ARow: Cardinal): TBytes;
procedure SetLineBytes(ARow: Cardinal; const AData: TBytes);
function GetTotalLines: Cardinal;
procedure GetCurPos(out ARow, ACol: Cardinal);

implementation

function BufferInit: Integer;
begin
  BufferResetEmpty;
  Result := 0;
end;

procedure BufferResetEmpty;
begin
  SetLength(GLines, 1);
  SetLength(GLines[0], 0);
  GMaxDocLines := MAX_DOC_LINES_DEFAULT;
  GViewTopRow := 0;
  GViewLeftCol := 0;
  GCurRow := 0;
  GCurCol := 0;
  GTargetVisCol := 0;
  GInsertMode := 1;
  GFileModified := 0;
  SetLength(GActiveLineBuf, 0);
  GActiveLineDirty := 0;
  GCurrentFilename := '';
  GFileFormat := FMT_LINUX;
  GIsLoadingFile := 0;
end;

procedure UnpackLine(ARow: Cardinal);
var
  len: Cardinal;
begin
  if ARow >= Cardinal(Length(GLines)) then
  begin
    SetLength(GActiveLineBuf, 0);
    GActiveLineDirty := 0;
    Exit;
  end;

  len := Length(GLines[ARow]);
  if len > MAX_LINE_CHARS then
    len := MAX_LINE_CHARS;

  SetLength(GActiveLineBuf, len);
  if len > 0 then
    Move(GLines[ARow][0], GActiveLineBuf[0], len);
  GActiveLineDirty := 0;
end;

procedure PackLine(ARow: Cardinal);
var
  len: Cardinal;
begin
  if (GActiveLineDirty = 0) or (ARow >= Cardinal(Length(GLines))) then
    Exit;

  len := Length(GActiveLineBuf);
  if len > MAX_LINE_CHARS then
    len := MAX_LINE_CHARS;

  SetLength(GLines[ARow], len);
  if len > 0 then
    Move(GActiveLineBuf[0], GLines[ARow][0], len);
  GActiveLineDirty := 0;
end;

function InsertLineAt(ARow: Cardinal; const AText: TBytes): Integer;
var
  len, copyLen: Cardinal;
  newLine: TBytes;
begin
  len := Length(GLines);
  if (len >= GMaxDocLines) or (ARow > len) then
    Exit(-1);

  copyLen := Length(AText);
  if copyLen > MAX_LINE_CHARS then
    copyLen := MAX_LINE_CHARS;

  SetLength(newLine, copyLen);
  if copyLen > 0 then
    Move(AText[0], newLine[0], copyLen);

  Insert(newLine, GLines, ARow);
  Result := 0;
end;

function DeleteLineAt(ARow: Cardinal): Integer;
begin
  if (Length(GLines) <= 1) or (ARow >= Cardinal(Length(GLines))) then
    Exit(-1);

  Delete(GLines, ARow, 1);
  Result := 0;
end;

function GetLineLen(ARow: Cardinal): Cardinal;
begin
  if ARow >= Cardinal(Length(GLines)) then
    Exit(0);
  if ARow = GCurRow then
    Exit(Length(GActiveLineBuf));
  Result := Length(GLines[ARow]);
end;

function GetLineBytes(ARow: Cardinal): TBytes;
var
  len: Cardinal;
begin
  if ARow >= Cardinal(Length(GLines)) then
  begin
    SetLength(Result, 0);
    Exit;
  end;
  if ARow = GCurRow then
  begin
    len := Length(GActiveLineBuf);
    SetLength(Result, len);
    if len > 0 then
      Move(GActiveLineBuf[0], Result[0], len);
    Exit;
  end;
  len := Length(GLines[ARow]);
  SetLength(Result, len);
  if len > 0 then
    Move(GLines[ARow][0], Result[0], len);
end;

procedure SetLineBytes(ARow: Cardinal; const AData: TBytes);
var
  copyLen: Cardinal;
begin
  if ARow >= Cardinal(Length(GLines)) then
    Exit;

  copyLen := Length(AData);
  if copyLen > MAX_LINE_CHARS then
    copyLen := MAX_LINE_CHARS;

  SetLength(GLines[ARow], copyLen);
  if copyLen > 0 then
    Move(AData[0], GLines[ARow][0], copyLen);

  if ARow = GCurRow then
  begin
    SetLength(GActiveLineBuf, copyLen);
    if copyLen > 0 then
      Move(AData[0], GActiveLineBuf[0], copyLen);
    GActiveLineDirty := 0;
  end;
end;

function GetTotalLines: Cardinal;
begin
  Result := Length(GLines);
end;

procedure GetCurPos(out ARow, ACol: Cardinal);
begin
  ARow := GCurRow;
  ACol := GCurCol;
end;

initialization
  BufferInit;

end.
