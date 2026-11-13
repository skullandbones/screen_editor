unit SeBlock;

{$mode objfpc}{$H+}

interface

uses
  SysUtils, SeConfig, SeBuffer;

const
  BLOCK_MODE_OFF        = 0;
  BLOCK_MODE_SELECTING  = 1;
  BLOCK_MODE_SOLIDIFIED = 2;

type
  TBlockState = record
    block_mode: Byte;
    start_row: Cardinal;
    start_col: Cardinal;
    end_row: Cardinal;
    end_col: Cardinal;
    norm_start_row: Cardinal;
    norm_start_col: Cardinal;
    norm_end_row: Cardinal;
    norm_end_col: Cardinal;
  end;

var
  GBlock: TBlockState;

function GetBlockMode: Byte;
procedure SetBlockBounds(AMode: Byte;
  ASRow, ASCol, AERow, AECol: Cardinal);
procedure NormalizeBlockBounds;
procedure GetNormBounds(out ASRow, ASCol, AERow, AECol: Cardinal);
procedure ToggleBlockMode;
procedure StartNewBlockAtCursor;
procedure CancelBlock;
procedure SolidifyBlock;
function IsCharInBlock(ARow, ACol: Cardinal): Boolean;
procedure DoDeleteBlock;
procedure DoCopyBlock;
procedure DoMoveBlock;
procedure DoBlockMenuPopup;
function GetSelectedBlockText: string;

implementation

uses
  SeHal, SeUiRender, SeUiModal, SeUiBrowser, SeFileIo, SeEditor;

function GetBlockMode: Byte;
begin
  Result := GBlock.block_mode;
end;

procedure NormalizeBlockBounds;
var
  cr, cc, sr, sc, er, ec: Cardinal;
begin
  if GBlock.block_mode = BLOCK_MODE_OFF then
  begin
    GBlock.norm_start_row := 0;
    GBlock.norm_start_col := 0;
    GBlock.norm_end_row := 0;
    GBlock.norm_end_col := 0;
    Exit;
  end;

  if GBlock.block_mode = BLOCK_MODE_SOLIDIFIED then
  begin
    GBlock.norm_start_row := GBlock.start_row;
    GBlock.norm_start_col := GBlock.start_col;
    GBlock.norm_end_row := GBlock.end_row;
    GBlock.norm_end_col := GBlock.end_col;
    Exit;
  end;

  if GBlock.block_mode = BLOCK_MODE_SELECTING then
  begin
    GetCurPos(cr, cc);
    GBlock.end_row := cr;
    GBlock.end_col := cc;
  end;

  sr := GBlock.start_row;
  sc := GBlock.start_col;
  er := GBlock.end_row;
  ec := GBlock.end_col;

  if sr < er then
  begin
    GBlock.norm_start_row := sr;
    GBlock.norm_start_col := sc;
    GBlock.norm_end_row := er;
    GBlock.norm_end_col := ec;
  end
  else if sr = er then
  begin
    if sc <= ec then
    begin
      GBlock.norm_start_row := sr;
      GBlock.norm_start_col := sc;
      GBlock.norm_end_row := er;
      GBlock.norm_end_col := ec;
    end
    else
    begin
      GBlock.norm_start_row := sr;
      GBlock.norm_start_col := ec + 1;
      GBlock.norm_end_row := sr;
      GBlock.norm_end_col := sc + 1;
    end;
  end
  else
  begin
    GBlock.norm_start_row := er;
    GBlock.norm_start_col := ec + 1;
    GBlock.norm_end_row := sr;
    GBlock.norm_end_col := sc + 1;
  end;
end;

procedure SetBlockBounds(AMode: Byte;
  ASRow, ASCol, AERow, AECol: Cardinal);
begin
  GBlock.block_mode := AMode;
  GBlock.start_row := ASRow;
  GBlock.start_col := ASCol;
  GBlock.end_row := AERow;
  GBlock.end_col := AECol;
  NormalizeBlockBounds;
end;

procedure GetNormBounds(out ASRow, ASCol, AERow, AECol: Cardinal);
begin
  NormalizeBlockBounds;
  ASRow := GBlock.norm_start_row;
  ASCol := GBlock.norm_start_col;
  AERow := GBlock.norm_end_row;
  AECol := GBlock.norm_end_col;
end;

procedure StartNewBlockAtCursor;
var
  cr, cc: Cardinal;
begin
  GetCurPos(cr, cc);
  GBlock.block_mode := BLOCK_MODE_SELECTING;
  GBlock.start_row := cr;
  GBlock.start_col := cc;
  GBlock.end_row := cr;
  GBlock.end_col := cc;
  NormalizeBlockBounds;
end;

procedure ToggleBlockMode;
begin
  if GBlock.block_mode = BLOCK_MODE_OFF then
    StartNewBlockAtCursor
  else
    CancelBlock;
end;

procedure CancelBlock;
begin
  GBlock.block_mode := BLOCK_MODE_OFF;
  RenderAllLines;
end;

procedure SolidifyBlock;
var
  cr, cc: Cardinal;
begin
  if GBlock.block_mode = BLOCK_MODE_SELECTING then
  begin
    GetCurPos(cr, cc);
    GBlock.end_row := cr;
    GBlock.end_col := cc;
    NormalizeBlockBounds;
    GBlock.start_row := GBlock.norm_start_row;
    GBlock.start_col := GBlock.norm_start_col;
    GBlock.end_row := GBlock.norm_end_row;
    GBlock.end_col := GBlock.norm_end_col;
    GBlock.block_mode := BLOCK_MODE_SOLIDIFIED;
    if (GBlock.norm_start_row = GBlock.norm_end_row) and
       (GBlock.norm_start_col = GBlock.norm_end_col) then
      CancelBlock;
  end;
end;

function IsCharInBlock(ARow, ACol: Cardinal): Boolean;
var
  sr, sc, er, ec: Cardinal;
begin
  if GBlock.block_mode = BLOCK_MODE_OFF then
    Exit(False);

  if GBlock.block_mode = BLOCK_MODE_SELECTING then
    NormalizeBlockBounds;

  sr := GBlock.norm_start_row;
  sc := GBlock.norm_start_col;
  er := GBlock.norm_end_row;
  ec := GBlock.norm_end_col;

  if (ARow < sr) or (ARow > er) then
    Exit(False);

  if sr = er then
    Exit((ACol >= sc) and (ACol < ec));

  if ARow = sr then
    Exit(ACol >= sc);
  if ARow = er then
    Exit(ACol < ec);

  Result := True;
end;

procedure DoDeleteBlock;
var
  sr, sc, er, ec: Cardinal;
  startLine, endLine, merged: TBytes;
  delCount, i: Cardinal;
begin
  if GBlock.block_mode = BLOCK_MODE_OFF then
    Exit;

  GetNormBounds(sr, sc, er, ec);
  PackLine(GCurRow);

  if sr = er then
  begin
    startLine := GetLineBytes(sr);
    if sc < Cardinal(Length(startLine)) then
    begin
      if ec > Cardinal(Length(startLine)) then
        ec := Length(startLine);
      delCount := ec - sc;
      if delCount > 0 then
      begin
        Delete(startLine, sc, delCount);
        SetLineBytes(sr, startLine);
        GFileModified := 1;
      end;
    end;
  end
  else
  begin
    startLine := GetLineBytes(sr);
    endLine := GetLineBytes(er);

    SetLength(merged, 0);
    if sc < Cardinal(Length(startLine)) then
    begin
      SetLength(merged, sc);
      if sc > 0 then
        Move(startLine[0], merged[0], sc);
    end
    else
      merged := Copy(startLine, 0, Length(startLine));

    if ec < Cardinal(Length(endLine)) then
    begin
      delCount := Length(endLine) - ec;
      i := Length(merged);
      SetLength(merged, i + delCount);
      if delCount > 0 then
        Move(endLine[ec], merged[i], delCount);
    end;

    SetLineBytes(sr, merged);

    i := er;
    while i > sr do
    begin
      DeleteLineAt(i);
      Dec(i);
    end;
    GFileModified := 1;
  end;

  GCurRow := sr;
  GCurCol := sc;
  GTargetVisCol := CalcVisualCol;
  UnpackLine(sr);
  GBlock.block_mode := BLOCK_MODE_OFF;
  UpdateHorizontalPan;
  RenderAllLines;
end;

procedure ExtractBlockText(out ALines: TLines);
var
  sr, sc, er, ec, r, len: Cardinal;
  line, chunk: TBytes;
begin
  GetNormBounds(sr, sc, er, ec);
  SetLength(ALines, 0);

  if sr = er then
  begin
    line := GetLineBytes(sr);
    len := Length(line);
    if sc < len then
    begin
      if ec > len then ec := len;
      if ec > sc then
      begin
        SetLength(chunk, ec - sc);
        Move(line[sc], chunk[0], ec - sc);
        SetLength(ALines, 1);
        ALines[0] := chunk;
      end
      else
      begin
        SetLength(ALines, 1);
        SetLength(ALines[0], 0);
      end;
    end
    else
    begin
      SetLength(ALines, 1);
      SetLength(ALines[0], 0);
    end;
    Exit;
  end;

  SetLength(ALines, (er - sr) + 1);
  for r := sr to er do
  begin
    line := GetLineBytes(r);
    len := Length(line);
    if r = sr then
    begin
      if sc < len then
      begin
        SetLength(chunk, len - sc);
        Move(line[sc], chunk[0], len - sc);
        ALines[0] := chunk;
      end
      else
        SetLength(ALines[0], 0);
    end
    else if r = er then
    begin
      if ec > len then ec := len;
      if ec > 0 then
      begin
        SetLength(chunk, ec);
        Move(line[0], chunk[0], ec);
        ALines[r - sr] := chunk;
      end
      else
        SetLength(ALines[r - sr], 0);
    end
    else
      ALines[r - sr] := Copy(line, 0, len);
  end;
end;

function GetSelectedBlockText: string;
var
  lines: TLines;
  s: string;
  sr, sc, er, ec: Cardinal;
begin
  Result := '';
  if GBlock.block_mode = BLOCK_MODE_OFF then
    Exit;
  GetNormBounds(sr, sc, er, ec);
  if (GCurRow < sr) or (GCurRow > er) or
     ((sr = er) and ((GCurCol < sc) or (GCurCol > ec))) then
  begin
    CancelBlock;
    Exit;
  end;
  ExtractBlockText(lines);
  if Length(lines) > 0 then
  begin
    SetLength(s, Length(lines[0]));
    if Length(lines[0]) > 0 then
      Move(lines[0][0], s[1], Length(lines[0]));
    Result := s;
  end;
end;

procedure InsertExtractedBlock(const ABlkLines: TLines);
var
  cr, cc, i, len, curLen: Cardinal;
  curLine, firstPart, tailPart, newLine: TBytes;
begin
  if Length(ABlkLines) = 0 then
    Exit;

  GetCurPos(cr, cc);
  curLine := GetLineBytes(cr);
  curLen := Length(curLine);
  if cc > curLen then cc := curLen;

  if Length(ABlkLines) = 1 then
  begin
    SetLength(newLine, curLen + Length(ABlkLines[0]));
    if cc > 0 then
      Move(curLine[0], newLine[0], cc);
    if Length(ABlkLines[0]) > 0 then
      Move(ABlkLines[0][0], newLine[cc], Length(ABlkLines[0]));
    if curLen > cc then
      Move(curLine[cc], newLine[cc + Length(ABlkLines[0])], curLen - cc);
    SetLineBytes(cr, newLine);
    GCurCol := cc + Length(ABlkLines[0]);
    GFileModified := 1;
  end
  else
  begin
    SetLength(firstPart, cc + Length(ABlkLines[0]));
    if cc > 0 then
      Move(curLine[0], firstPart[0], cc);
    if Length(ABlkLines[0]) > 0 then
      Move(ABlkLines[0][0], firstPart[cc], Length(ABlkLines[0]));
    SetLineBytes(cr, firstPart);

    SetLength(tailPart, curLen - cc);
    if Length(tailPart) > 0 then
      Move(curLine[cc], tailPart[0], Length(tailPart));

    len := Length(ABlkLines);
    for i := 1 to len - 2 do
      InsertLineAt(cr + i, ABlkLines[i]);

    newLine := Copy(ABlkLines[len - 1], 0, Length(ABlkLines[len - 1]));
    GCurCol := Length(newLine);
    if Length(tailPart) > 0 then
    begin
      i := Length(newLine);
      SetLength(newLine, i + Length(tailPart));
      Move(tailPart[0], newLine[i], Length(tailPart));
    end;
    InsertLineAt(cr + len - 1, newLine);
    GCurRow := cr + len - 1;
    GFileModified := 1;
  end;

  UnpackLine(GCurRow);
  GTargetVisCol := CalcVisualCol;
  UpdateHorizontalPan;
end;

procedure DoCopyBlock;
var
  blkLines: TLines;
  cr, cc: Cardinal;
begin
  if GBlock.block_mode = BLOCK_MODE_OFF then
    Exit;
  if GBlock.block_mode = BLOCK_MODE_SELECTING then
    SolidifyBlock;
  GetCurPos(cr, cc);
  if IsCharInBlock(cr, cc) then
    Exit;
  PackLine(GCurRow);
  ExtractBlockText(blkLines);
  InsertExtractedBlock(blkLines);
  GBlock.block_mode := BLOCK_MODE_SOLIDIFIED;
  NormalizeBlockBounds;
  RenderAllLines;
end;

procedure DoMoveBlock;
var
  blkLines: TLines;
  bsr, bsc, ber, bec, cr, cc: Cardinal;
  origCr, origCc, targetRow, targetCol: Cardinal;
  tot, newSr, newSc, endR, endC: Cardinal;
begin
  if GBlock.block_mode = BLOCK_MODE_OFF then
    Exit;
  if GBlock.block_mode = BLOCK_MODE_SELECTING then
    SolidifyBlock;

  GetCurPos(cr, cc);
  if IsCharInBlock(cr, cc) then
    Exit;

  origCr := cr;
  origCc := cc;
  PackLine(origCr);
  GetNormBounds(bsr, bsc, ber, bec);

  targetRow := origCr;
  targetCol := origCc;
  if (origCr > ber) or ((origCr = ber) and (origCc >= bec)) then
  begin
    if origCr = ber then
    begin
      if bsr = ber then
      begin
        if origCc >= (bec - bsc) then
          targetCol := origCc - (bec - bsc)
        else
          targetCol := 0;
      end
      else
      begin
        targetRow := bsr;
        targetCol := bsc + (origCc - bec);
      end;
    end
    else
      targetRow := origCr - (ber - bsr);
  end;

  ExtractBlockText(blkLines);
  DoDeleteBlock;

  tot := GetTotalLines;
  if targetRow >= tot then
  begin
    if tot > 0 then
      targetRow := tot - 1
    else
      targetRow := 0;
  end;
  GCurRow := targetRow;
  UnpackLine(targetRow);
  if targetCol > GetLineLen(targetRow) then
    targetCol := GetLineLen(targetRow);
  GCurCol := targetCol;

  newSr := targetRow;
  newSc := targetCol;
  InsertExtractedBlock(blkLines);
  PackLine(GCurRow);
  GetCurPos(endR, endC);
  SetBlockBounds(BLOCK_MODE_SOLIDIFIED, newSr, newSc, endR, endC);

  GCurRow := newSr;
  GCurCol := newSc;
  UnpackLine(newSr);
  GTargetVisCol := CalcVisualCol;
  RenderAllLines;
end;

procedure DoBlockMenuPopup;
var
  activeRows, activeCols, availRows, top, left, width, height: Byte;
  innerW, pad: Cardinal;
  metrics, line5, line6, tStr, fname: string;
  cnt, cr, sc, sr, er: Cardinal;
  key: Byte;
begin
  if GBlock.block_mode = BLOCK_MODE_OFF then
    Exit;

  NormalizeBlockBounds;

  HalConsoleGetSize(activeRows, activeCols);
  width := 50;
  height := 7;
  availRows := activeRows - 1;
  if availRows > height then
    top := ((availRows - height) div 2) + 1
  else
    top := 1;
  if activeCols > width then
    left := ((activeCols - width) div 2) + 1
  else
    left := 1;
  innerW := width - 2;

  ModalDrawFrame(top, left, width, height, 'Block Operations');

  { Line 4: Dynamic Selection / Block count }
  if GBlock.block_mode = BLOCK_MODE_SOLIDIFIED then
    metrics := 'Marked Block: '
  else
    metrics := 'Selection: ';

  if GBlock.norm_start_row = GBlock.norm_end_row then
  begin
    if GBlock.norm_end_col >= GBlock.norm_start_col then
      cnt := GBlock.norm_end_col - GBlock.norm_start_col
    else
      cnt := 0;
    metrics := metrics + IntToStr(cnt);
    if cnt = 1 then
      metrics := metrics + ' char'
    else
      metrics := metrics + ' chars';
  end
  else
  begin
    cnt := GBlock.norm_end_row - GBlock.norm_start_row;
    if GBlock.norm_end_col > 0 then
      Inc(cnt);
    metrics := metrics + IntToStr(cnt);
    if cnt = 1 then
      metrics := metrics + ' line'
    else
      metrics := metrics + ' lines';
  end;

  if Length(metrics) > innerW then
    tStr := Copy(metrics, 1, innerW)
  else
    tStr := metrics;
  pad := (innerW - Length(tStr)) div 2;
  HalConsoleLocate(top + 3, left + 1 + pad);
  HalConsolePuts(tStr);

  { Line 5: Primary Actions (Dynamic vs Solidified) }
  if GBlock.block_mode = BLOCK_MODE_SOLIDIFIED then
    line5 := '[^C]=Copy Block      [^X]=Move Block'
  else
    line5 := '[Enter]=Lock/Set    [^C]=Copy    [^X]=Move';

  if Length(line5) > innerW then
    tStr := Copy(line5, 1, innerW)
  else
    tStr := line5;
  pad := (innerW - Length(tStr)) div 2;
  HalConsoleLocate(top + 4, left + 1 + pad);
  HalConsolePuts(tStr);

  { Line 6: Commands }
  line6 := '[^D]=Del  [^S]=Save  [^B]=Clear  [ESC]=Close';
  if Length(line6) > innerW then
    tStr := Copy(line6, 1, innerW)
  else
    tStr := line6;
  pad := (innerW - Length(tStr)) div 2;
  HalConsoleLocate(top + 5, left + 1 + pad);
  HalConsolePuts(tStr);

  HalConsoleSetCursorVis(0);

  repeat
    key := HalKeyboardGetKey;
    if key = 0 then Continue;

    if (key >= Ord('a')) and (key <= Ord('z')) then
      Dec(key, 32);

    if key = KEY_ESC then
      Break;

    if (key = KEY_CTRL_B) or (key = Ord('B')) then
    begin
      CancelBlock;
      Break;
    end;

    SolidifyBlock;

    if key = KEY_ENTER then
      Break;

    if (key = KEY_CTRL_C) or (key = Ord('C')) then
    begin
      DoCopyBlock;
      Break;
    end;

    if (key = KEY_CTRL_X) or (key = Ord('X')) or (key = Ord('M')) then
    begin
      DoMoveBlock;
      Break;
    end;

    if (key = KEY_CTRL_D) or (key = Ord('D')) or (key = KEY_DEL) then
    begin
      DoDeleteBlock;
      Break;
    end;

    if (key = KEY_CTRL_S) or (key = Ord('S')) then
    begin
      fname := UiBrowserSaveBlockDialog;
      if fname <> '' then
      begin
        GetCurPos(cr, sc);
        PackLine(cr);
        sr := GBlock.norm_start_row;
        er := GBlock.norm_end_row;
        if FileSaveBlock(fname, sr, er, GFileFormat) = 0 then
        begin
          RenderAllLines;
          ModalNotifyStatus('Save Complete', 'Block saved to disk.');
        end;
      end;
      Break;
    end;

    if (key = KEY_CTRL_O) or (key = Ord('R')) then
    begin
      fname := UiBrowserInsertDialog;
      if fname <> '' then
      begin
        GetCurPos(cr, sc);
        PackLine(cr);
        FileInsert(fname);
      end;
      Break;
    end;
  until False;

  HalConsoleSetCursorVis(1);
  RenderAllLines;
end;

initialization
  GBlock.block_mode := BLOCK_MODE_OFF;

end.
