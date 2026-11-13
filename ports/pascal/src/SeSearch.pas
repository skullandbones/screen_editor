unit SeSearch;

{$mode objfpc}{$H+}

interface

uses
  SysUtils, SeConfig, SeBuffer;

var
  GSearchQuery: string = '';
  GReplaceStr: string = '';
  GSearchCaseSensitive: Boolean = True;
  GHadPreviousMatch: Boolean = False;

procedure DoCtrlFFind;
procedure DoCtrlNNext;
procedure DoCtrlPPrev;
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

function MatchAt(const ALine: TBytes; const ANeedle: TBytes;
  ACol: Cardinal; ACaseSens: Boolean): Boolean;
var
  j, nLen: Cardinal;
  bH, bN: Byte;
begin
  nLen := Length(ANeedle);
  if (nLen = 0) or (ACol + nLen > Cardinal(Length(ALine))) then
    Exit(False);
  for j := 0 to nLen - 1 do
  begin
    bH := ALine[ACol + j];
    bN := ANeedle[j];
    if not ACaseSens then
    begin
      if (bH >= Ord('a')) and (bH <= Ord('z')) then Dec(bH, 32);
      if (bN >= Ord('a')) and (bN <= Ord('z')) then Dec(bN, 32);
    end;
    if bH <> bN then Exit(False);
  end;
  Result := True;
end;

function FindNextBounded(AStartRow, AStartCol, AStopRow, AStopCol: Cardinal;
  const AQuery: string; ACaseSens: Boolean;
  out AMatchRow, AMatchCol: Cardinal): Boolean;
var
  qBytes, line: TBytes;
  cr, cc, tot, r, cStart, col, limit: Cardinal;
begin
  if AQuery = '' then
    Exit(False);

  SetLength(qBytes, Length(AQuery));
  Move(AQuery[1], qBytes[0], Length(AQuery));

  GetCurPos(cr, cc);
  PackLine(cr);
  tot := GetTotalLines;
  if tot = 0 then Exit(False);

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

  limit := AStopRow;
  if limit >= tot then
    limit := tot - 1;

  for r := 0 to limit do
  begin
    line := GetLineBytes(r);
    if FindSubslice(line, qBytes, 0, ACaseSens, col) then
    begin
      if (r < AStopRow) or (col < AStopCol) then
      begin
        AMatchRow := r;
        AMatchCol := col;
        Exit(True);
      end;
    end;
  end;
  Result := False;
end;

function FindPrevBounded(AStartRow, AStartCol, AStopRow, AStopCol: Cardinal;
  const AQuery: string; ACaseSens: Boolean;
  out AMatchRow, AMatchCol: Cardinal): Boolean;
var
  qBytes, line: TBytes;
  cr, cc, tot, r, cStart, col, qLen, minRow: Cardinal;
begin
  if AQuery = '' then
    Exit(False);

  qLen := Length(AQuery);
  SetLength(qBytes, qLen);
  Move(AQuery[1], qBytes[0], qLen);

  GetCurPos(cr, cc);
  PackLine(cr);
  tot := GetTotalLines;
  if tot = 0 then Exit(False);

  if AStartRow < tot then
  begin
    r := AStartRow;
    while True do
    begin
      line := GetLineBytes(r);
      if Cardinal(Length(line)) >= qLen then
      begin
        cStart := Cardinal(Length(line)) - qLen;
        if (r = AStartRow) and (AStartCol < cStart) then
          cStart := AStartCol;
        col := cStart;
        while True do
        begin
          if MatchAt(line, qBytes, col, ACaseSens) then
          begin
            AMatchRow := r;
            AMatchCol := col;
            Exit(True);
          end;
          if col = 0 then Break;
          Dec(col);
        end;
      end;
      if r = 0 then Break;
      Dec(r);
    end;
  end;

  minRow := AStopRow;
  if minRow >= tot then
    minRow := 0;

  r := tot - 1;
  while r >= minRow do
  begin
    line := GetLineBytes(r);
    if Cardinal(Length(line)) >= qLen then
    begin
      cStart := Cardinal(Length(line)) - qLen;
      col := cStart;
      while True do
      begin
        if MatchAt(line, qBytes, col, ACaseSens) then
        begin
          if (r > AStopRow) or (col > AStopCol) then
          begin
            AMatchRow := r;
            AMatchCol := col;
            Exit(True);
          end;
        end;
        if col = 0 then Break;
        Dec(col);
      end;
    end;
    if r = minRow then Break;
    Dec(r);
  end;
  Result := False;
end;

function FindNextFrom(AStartRow, AStartCol: Cardinal;
  const AQuery: string; ACaseSens: Boolean;
  out AMatchRow, AMatchCol: Cardinal): Boolean;
begin
  Result := FindNextBounded(AStartRow, AStartCol, AStartRow, AStartCol,
                            AQuery, ACaseSens, AMatchRow, AMatchCol);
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

  blkText := GetSelectedBlockText;
  if blkText <> '' then
  begin
    SetLength(buf, Length(blkText));
    Move(blkText[1], buf[0], Length(blkText));
  end
  else
    SetLength(buf, 0);

  if Cardinal(Length(buf)) > 63 then
    SetLength(buf, 63);
  cursorPos := Length(buf);

  DrawFindField(top, left, buf, cursorPos, maxVis);

  footer := '[Enter]=Find   [Tab]=Toggle Case   [ESC]=Cancel';
  fPad := (innerW - Length(footer)) div 2;
  HalConsoleLocate(top + 5, left + 1 + fPad);
  HalConsolePuts(footer);

  HalConsoleLocate(top + 4, left + 14 + cursorPos);
  HalConsoleSetCursorVis(1);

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
  mRow, mCol, stopRow, stopCol, startCol, qLen, cr, cc: Cardinal;
  nsr, nsc, ner, nec: Cardinal;
begin
  if GSearchQuery = '' then
  begin
    DoCtrlFFind;
    Exit;
  end;

  qLen := Length(GSearchQuery);
  GetCurPos(cr, cc);
  if GetBlockMode = BLOCK_MODE_SOLIDIFIED then
  begin
    GetNormBounds(nsr, nsc, ner, nec);
    if cr = nsr then
    begin
      stopRow := nsr;
      stopCol := nsc;
      startCol := nsc + 1;
    end
    else
    begin
      stopRow := cr;
      stopCol := cc;
      startCol := cc + 1;
    end;
  end
  else
  begin
    stopRow := cr;
    stopCol := cc;
    startCol := cc + 1;
  end;

  if FindNextBounded(cr, startCol, stopRow, stopCol, GSearchQuery,
                     GSearchCaseSensitive, mRow, mCol) then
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

procedure DoCtrlPPrev;
var
  mRow, mCol, stopRow, stopCol, startCol, qLen, tot, cr, cc: Cardinal;
  nsr, nsc, ner, nec: Cardinal;
begin
  if GSearchQuery = '' then
  begin
    DoCtrlFFind;
    Exit;
  end;

  qLen := Length(GSearchQuery);
  GetCurPos(cr, cc);
  if GetBlockMode = BLOCK_MODE_SOLIDIFIED then
  begin
    GetNormBounds(nsr, nsc, ner, nec);
    if cr = nsr then
    begin
      stopRow := nsr;
      stopCol := nsc;
      if nsc > 0 then
        startCol := nsc - 1
      else
        startCol := 0;
    end
    else
    begin
      stopRow := cr;
      stopCol := cc;
      if cc > 0 then
        startCol := cc - 1
      else
        startCol := 0;
    end;
  end
  else
  begin
    stopRow := cr;
    stopCol := cc;
    if cc > 0 then
      startCol := cc - 1
    else
      startCol := 0;
  end;

  tot := GetTotalLines;
  if ((GetBlockMode = BLOCK_MODE_SOLIDIFIED) and (stopCol = 0)) or
     ((GetBlockMode <> BLOCK_MODE_SOLIDIFIED) and (cc = 0)) then
  begin
    if cr > 0 then
      cr := cr - 1
    else if tot > 0 then
      cr := tot - 1;
    startCol := 9999;
  end;

  if FindPrevBounded(cr, startCol, stopRow, stopCol, GSearchQuery,
                     GSearchCaseSensitive, mRow, mCol) then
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
  curR, curC, origStartRow, origStartCol, er, ec, replaceCount: Cardinal;
  curLine, newLine: TBytes;
  res: Byte;
  replaceAll, doRep, forward, hasMatch: Boolean;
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
  forward := True;

  if GetBlockMode = BLOCK_MODE_SOLIDIFIED then
  begin
    GetNormBounds(curR, curC, er, ec);
  end
  else
  begin
    GetCurPos(curR, curC);
    if curC >= qLen then
      Dec(curC, qLen)
    else
      curC := 0;
  end;
  origStartRow := curR;
  origStartCol := curC;

  while True do
  begin
    if forward then
      hasMatch := FindNextBounded(curR, curC, origStartRow, origStartCol,
                                  GSearchQuery, GSearchCaseSensitive,
                                  mRow, mCol)
    else
      hasMatch := FindPrevBounded(curR, curC, origStartRow, origStartCol,
                                  GSearchQuery, GSearchCaseSensitive,
                                  mRow, mCol);

    if not hasMatch then
      Break;

    JumpAndHighlightMatch(mRow, mCol, qLen);

    doRep := True;
    if not replaceAll then
    begin
      res := ModalConfirmReplace;
      if res = MODAL_RES_CANCEL then
        Break;
      if res = MODAL_RES_NO then
      begin
        doRep := False;
      end
      else if res = MODAL_RES_ALL then
      begin
        replaceAll := True;
        doRep := True;
        forward := True;
      end
      else if res = MODAL_RES_REV then
      begin
        forward := not forward;
        curR := mRow;
        if forward then
          curC := mCol + 1
        else if mCol > 0 then
          curC := mCol - 1
        else
          curC := 0;
        Continue;
      end;
    end;

    if doRep then
    begin
      curLine := GetLineBytes(mRow);
      curLen := Length(curLine);
      if curLen + repLen - qLen <= MAX_LINE_CHARS then
      begin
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

        curR := mRow;
        if forward then
          curC := mCol + repLen
        else if mCol > 0 then
          curC := mCol - 1
        else
          curC := 0;
      end
      else
      begin
        curR := mRow;
        if forward then
          curC := mCol + 1
        else if mCol > 0 then
          curC := mCol - 1
        else
          curC := 0;
      end;
    end
    else
    begin
      curR := mRow;
      if forward then
        curC := mCol + 1
      else if mCol > 0 then
        curC := mCol - 1
      else
        curC := 0;
    end;

    if replaceCount > 10000 then
      Break;
  end;

  CancelBlock;
  RenderAllLines;
  ModalAlert('Replace Done',
    'Replace done: ' + IntToStr(replaceCount) + ' replacement(s).', '');
end;

end.
