unit SeSearch;

{$mode objfpc}{$H+}

interface

uses
  SysUtils, SeConfig, SeBuffer;

var
  GSearchQuery: string = '';
  GReplaceStr: string = '';
  GSearchCaseSensitive: Boolean = False;
  GHadPreviousMatch: Boolean = False;

procedure DoCtrlFFind;
procedure DoCtrlNNext;
procedure DoCtrlRReplace;

implementation

uses
  SeHal, SeBlock, SeUiModal, SeUiRender, SeEditor;

function FindSubslice(const AHaystack: TBytes; const ANeedle: TBytes;
  AStartIdx: Cardinal; ACaseSens: Boolean; out AMatchIdx: Cardinal): Boolean;
var
  hLen, nLen, i, j: Cardinal;
  matched: Boolean;
  bH, bN: Byte;
begin
  hLen := Length(AHaystack);
  nLen := Length(ANeedle);
  if (nLen = 0) or (AStartIdx + nLen > hLen) then
    Exit(False);

  for i := AStartIdx to hLen - nLen do
  begin
    matched := True;
    for j := 0 to nLen - 1 do
    begin
      bH := AHaystack[i + j];
      bN := ANeedle[j];
      if not ACaseSens then
      begin
        if (bH >= Ord('a')) and (bH <= Ord('z')) then
          Dec(bH, 32);
        if (bN >= Ord('a')) and (bN <= Ord('z')) then
          Dec(bN, 32);
      end;
      if bH <> bN then
      begin
        matched := False;
        Break;
      end;
    end;
    if matched then
    begin
      AMatchIdx := i;
      Exit(True);
    end;
  end;
  Result := False;
end;

function FindNextFrom(AStartRow, AStartCol: Cardinal;
  const AQuery: string; ACaseSens: Boolean;
  out AMatchRow, AMatchCol: Cardinal): Boolean;
var
  qBytes, line: TBytes;
  cr, cc, tot, r, cStart, col: Cardinal;
begin
  if AQuery = '' then
    Exit(False);

  SetLength(qBytes, Length(AQuery));
  Move(AQuery[1], qBytes[0], Length(AQuery));

  GetCurPos(cr, cc);
  PackLine(cr);
  tot := GetTotalLines;

  for r := AStartRow to tot - 1 do
  begin
    line := GetLineBytes(r);
    if r = AStartRow then
      cStart := AStartCol
    else
      cStart := 0;
    if FindSubslice(line, qBytes, cStart, ACaseSens, col) then
    begin
      AMatchRow := r;
      AMatchCol := col;
      Exit(True);
    end;
  end;

  for r := 0 to AStartRow do
  begin
    line := GetLineBytes(r);
    if FindSubslice(line, qBytes, 0, ACaseSens, col) then
    begin
      AMatchRow := r;
      AMatchCol := col;
      Exit(True);
    end;
  end;
  Result := False;
end;

procedure JumpAndHighlightMatch(AMRow, AMCol, AQLen: Cardinal);
var
  activeRows, activeCols, textRows: Byte;
  tRows, half: Cardinal;
begin
  HalConsoleGetSize(activeRows, activeCols);
  textRows := activeRows - 1;
  tRows := textRows;

  GCurRow := AMRow;
  GCurCol := AMCol + AQLen;
  if (GCurRow < GViewTopRow) or (GCurRow >= GViewTopRow + tRows) then
  begin
    half := tRows div 2;
    if GCurRow > half then
      GViewTopRow := GCurRow - half
    else
      GViewTopRow := 0;
  end;

  UnpackLine(AMRow);
  GTargetVisCol := CalcVisualCol;
  UpdateHorizontalPan;
  SetBlockBounds(BLOCK_MODE_SOLIDIFIED, AMRow, AMCol, AMRow, AMCol + AQLen);
  RenderAllLines;
end;

procedure DrawFindField(top, left: Byte; const buf: TBytes;
  cursorPos, maxVis: Cardinal);
var
  scrollOff, i, idx, curVis: Cardinal;
begin
  HalConsoleLocate(top + 4, left);
  HalConsolePuts('|      Find: [');
  HalConsoleSetAttr(ATTR_INVERSE);

  scrollOff := 0;
  if cursorPos >= maxVis then
    scrollOff := cursorPos - maxVis + 1;

  for i := 0 to maxVis - 1 do
  begin
    idx := scrollOff + i;
    if idx < Cardinal(Length(buf)) then
      HalConsolePutc(buf[idx])
    else
      HalConsolePutc(32);
  end;
  HalConsoleSetAttr(ATTR_NORMAL);
  HalConsolePuts(']      |');
  curVis := cursorPos - scrollOff;
  HalConsoleLocate(top + 4, left + 14 + Byte(curVis));
end;

procedure DoCtrlFFind;
var
  activeRows, activeCols, availRows, top, left, width, height: Byte;
  maxVis, innerW, fPad, descPad: Cardinal;
  desc, footer, blkText: string;
  buf: TBytes;
  cursorPos, mRow, mCol: Cardinal;
  k: Byte;
begin
  HalConsoleGetSize(activeRows, activeCols);
  width := 50;
  height := 7;
  maxVis := 28;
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

  ModalDrawFrame(top, left, width, height, 'Find Text');

  if GSearchCaseSensitive then
    desc := 'Search Pattern: [Case Sensitive  ]'
  else
    desc := 'Search Pattern: [Case Insensitive]';
  descPad := (innerW - Length(desc)) div 2;
  HalConsoleLocate(top + 3, left + 1 + descPad);
  HalConsolePuts(desc);

  footer := '[Enter]=Find   [Tab]=Toggle Case   [ESC]=Cancel';
  fPad := (innerW - Length(footer)) div 2;
  HalConsoleLocate(top + 5, left + 1 + fPad);
  HalConsolePuts(footer);

  blkText := GetSelectedBlockText;
  if blkText <> '' then
  begin
    SetLength(buf, Length(blkText));
    Move(blkText[1], buf[0], Length(blkText));
  end
  else if Length(GSearchQuery) > 0 then
  begin
    SetLength(buf, Length(GSearchQuery));
    Move(GSearchQuery[1], buf[0], Length(GSearchQuery));
  end
  else
    SetLength(buf, 0);

  if Cardinal(Length(buf)) > 63 then
    SetLength(buf, 63);
  cursorPos := Length(buf);

  HalConsoleSetCursorVis(1);
  DrawFindField(top, left, buf, cursorPos, maxVis);

  repeat
    k := HalKeyboardGetKey;
    if k = 0 then Continue;

    if k = KEY_ESC then
    begin
      RenderAllLines;
      Exit;
    end;

    if k = KEY_ENTER then Break;

    if (k = KEY_TAB) or (k = 9) then
    begin
      GSearchCaseSensitive := not GSearchCaseSensitive;
      if GSearchCaseSensitive then
        desc := 'Search Pattern: [Case Sensitive  ]'
      else
        desc := 'Search Pattern: [Case Insensitive]';
      HalConsoleLocate(top + 3, left + 1 + descPad);
      HalConsolePuts(desc);
      DrawFindField(top, left, buf, cursorPos, maxVis);
    end
    else if k = KEY_LEFT then
    begin
      if cursorPos > 0 then
      begin
        Dec(cursorPos);
        DrawFindField(top, left, buf, cursorPos, maxVis);
      end;
    end
    else if k = KEY_RIGHT then
    begin
      if cursorPos < Cardinal(Length(buf)) then
      begin
        Inc(cursorPos);
        DrawFindField(top, left, buf, cursorPos, maxVis);
      end;
    end
    else if (k = KEY_HOME) or (k = KEY_CTRL_A) then
    begin
      cursorPos := 0;
      DrawFindField(top, left, buf, cursorPos, maxVis);
    end
    else if (k = KEY_END) or (k = KEY_CTRL_E) then
    begin
      cursorPos := Length(buf);
      DrawFindField(top, left, buf, cursorPos, maxVis);
    end
    else if (k = KEY_BS) or (k = KEY_BS_ALT) then
    begin
      if cursorPos > 0 then
      begin
        Delete(buf, cursorPos - 1, 1);
        Dec(cursorPos);
        DrawFindField(top, left, buf, cursorPos, maxVis);
      end;
    end
    else if (k = KEY_DEL) or (k = KEY_CTRL_D) then
    begin
      if cursorPos < Cardinal(Length(buf)) then
      begin
        Delete(buf, cursorPos, 1);
        DrawFindField(top, left, buf, cursorPos, maxVis);
      end;
    end
    else if (k >= $20) and (k <= $7E) and (Cardinal(Length(buf)) < 63) then
    begin
      Insert(k, buf, cursorPos);
      Inc(cursorPos);
      DrawFindField(top, left, buf, cursorPos, maxVis);
    end;
  until False;

  if Length(buf) = 0 then
  begin
    if GSearchQuery = '' then
    begin
      RenderAllLines;
      Exit;
    end;
  end
  else
  begin
    SetLength(GSearchQuery, Length(buf));
    Move(buf[0], GSearchQuery[1], Length(buf));
    GHadPreviousMatch := False;
  end;

  if FindNextFrom(GCurRow, GCurCol, GSearchQuery, GSearchCaseSensitive,
                  mRow, mCol) then
  begin
    GHadPreviousMatch := True;
    JumpAndHighlightMatch(mRow, mCol, Length(GSearchQuery));
  end
  else if GHadPreviousMatch then
    ModalAlert('Search Completed', 'Search completed.', '')
  else
  begin
    CancelBlock;
    RenderAllLines;
    ModalAlert('Pattern Not Found', 'Pattern not found.', '');
  end;
end;

procedure DoCtrlNNext;
var
  mRow, mCol: Cardinal;
  qLen: Cardinal;
begin
  if GSearchQuery = '' then
  begin
    DoCtrlFFind;
    Exit;
  end;

  qLen := Length(GSearchQuery);
  if FindNextFrom(GCurRow, GCurCol + 1, GSearchQuery, GSearchCaseSensitive,
                  mRow, mCol) then
  begin
    GHadPreviousMatch := True;
    JumpAndHighlightMatch(mRow, mCol, qLen);
  end
  else if GHadPreviousMatch then
    ModalAlert('Search Completed', 'Search completed.', '')
  else
  begin
    CancelBlock;
    RenderAllLines;
    ModalAlert('Pattern Not Found', 'Pattern not found.', '');
  end;
end;

procedure DoCtrlRReplace;
var
  k: Byte;
  mRow, mCol, qLen, repLen, curLen, tailLen: Cardinal;
  er, ec, replaceCount: Cardinal;
  curLine, newLine: TBytes;
  res: Byte;
  replaceAll, hasMatch: Boolean;
begin
  DoCtrlFFind;
  if GSearchQuery = '' then
  begin
    RenderAllLines;
    Exit;
  end;

  k := ModalPromptReplaceText(GReplaceStr);
  if k <> KEY_ENTER then
  begin
    RenderAllLines;
    Exit;
  end;

  qLen := Length(GSearchQuery);
  repLen := Length(GReplaceStr);
  replaceCount := 0;
  replaceAll := False;

  if GetBlockMode = BLOCK_MODE_SOLIDIFIED then
  begin
    GetNormBounds(mRow, mCol, er, ec);
    hasMatch := True;
  end
  else
    hasMatch := FindNextFrom(GCurRow, GCurCol, GSearchQuery,
                             GSearchCaseSensitive, mRow, mCol);

  while hasMatch do
  begin
    JumpAndHighlightMatch(mRow, mCol, qLen);

    if not replaceAll then
    begin
      res := ModalConfirmReplace;
      if res = MODAL_RES_CANCEL then
        Break;
      if res = MODAL_RES_NO then
      begin
        GCurCol := mCol + qLen;
        hasMatch := FindNextFrom(GCurRow, GCurCol, GSearchQuery,
                                 GSearchCaseSensitive, mRow, mCol);
        Continue;
      end;
      if res = MODAL_RES_ALL then
        replaceAll := True;
      if res = MODAL_RES_REV then
      begin
        if mCol > 0 then
          GCurCol := mCol - 1
        else
          GCurCol := 0;
        hasMatch := FindNextFrom(GCurRow, GCurCol, GSearchQuery,
                                 GSearchCaseSensitive, mRow, mCol);
        Continue;
      end;
    end;

    curLine := GetLineBytes(mRow);
    curLen := Length(curLine);
    tailLen := curLen - (mCol + qLen);
    SetLength(newLine, mCol + repLen + tailLen);
    if mCol > 0 then
      Move(curLine[0], newLine[0], mCol);
    if repLen > 0 then
      Move(GReplaceStr[1], newLine[mCol], repLen);
    if tailLen > 0 then
      Move(curLine[mCol + qLen], newLine[mCol + repLen], tailLen);

    SetLineBytes(mRow, newLine);
    GFileModified := 1;
    Inc(replaceCount);

    GCurRow := mRow;
    GCurCol := mCol + repLen;
    UnpackLine(mRow);
    GTargetVisCol := CalcVisualCol;
    UpdateHorizontalPan;

    hasMatch := FindNextFrom(GCurRow, GCurCol, GSearchQuery,
                             GSearchCaseSensitive, mRow, mCol);
  end;

  CancelBlock;
  RenderAllLines;
  if replaceCount > 0 then
    ModalNotifyStatus('Replace Complete',
      IntToStr(replaceCount) + ' occurrence(s) replaced.')
  else
    ModalAlert('Pattern Not Found', 'Pattern not found.', '');
end;

end.
