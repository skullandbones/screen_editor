unit SeEditor;

{$mode objfpc}{$H+}

interface

uses
  SysUtils, SeConfig, SeBuffer;

procedure EditorSyncGeometry;
procedure EditorApplyWinch;
procedure ConstrainCursorViewport;
procedure EditorInit;
function CalcVisualCol: Cardinal;
procedure AdjustColToTarget;
function UpdateHorizontalPan: Byte;
procedure MoveUp;
procedure MoveDown;
procedure MoveLeft;
procedure MoveRight;
procedure PageUp;
procedure PageDown;
procedure DoCtrlAHome;
procedure DoCtrlEEnd;
procedure DoCtrlTTop;
procedure DoCtrlGBottom;
procedure EditorJumpToLine(target: Cardinal);
procedure InsertChar(C: Byte);
procedure DoEnterSplit;
procedure DoBackspace;
procedure DoDelete;
procedure EditorHandleKey(K: Byte);

implementation

uses
  SeHal, SeBlock, SeFileIo, SeSearch, SeBeautify, SePluginMgr,
  SeUiModal, SeUiBrowser, SeUiRender;

procedure EditorSyncGeometry;
var
  rows, cols: Byte;
begin
  HalConsoleGetSize(rows, cols);
  if rows < 10 then rows := ROWS_24;
  if cols < 40 then cols := COLS_80;
end;

procedure EditorApplyWinch;
var
  nr, nc: Byte;
begin
  HalConsoleGetNativeSize(nr, nc);
  if GConfig.screen_mode = MODE_NATIVE then
  begin
    if nr < ROWS_24 then nr := ROWS_24;
    if nc < COLS_80 then nc := COLS_80;
  end;
  ConstrainCursorViewport;
end;

procedure ConstrainCursorViewport;
var
  activeRows, activeCols, textRows: Byte;
  maxVisRow, tot: Cardinal;
begin
  HalConsoleGetSize(activeRows, activeCols);
  textRows := activeRows - 1;
  tot := Length(GLines);
  if tot = 0 then Exit;

  if textRows > 1 then
    maxVisRow := GViewTopRow + textRows - 1
  else
    maxVisRow := GViewTopRow;

  if maxVisRow >= tot then
    maxVisRow := tot - 1;

  if GCurRow > maxVisRow then
  begin
    PackLine(GCurRow);
    GCurRow := maxVisRow;
    UnpackLine(GCurRow);
  end;

  if GCurRow < GViewTopRow then
  begin
    PackLine(GCurRow);
    GCurRow := GViewTopRow;
    UnpackLine(GCurRow);
  end;

  AdjustColToTarget;
end;

procedure EditorInit;
begin
  EditorApplyWinch;
  SetIsSplashScreen(1);
  SetExitFlag(0);
  SetBlockBounds(BLOCK_MODE_OFF, 0, 0, 0, 0);
end;

function CalcVisualCol: Cardinal;
var
  tabW, maxIdx, vis, i: Cardinal;
  spaces: Cardinal;
begin
  tabW := GConfig.tab_width;
  if tabW = 0 then tabW := 8;

  maxIdx := GCurCol;
  if maxIdx > Cardinal(Length(GActiveLineBuf)) then
    maxIdx := Length(GActiveLineBuf);

  vis := 0;
  if maxIdx > 0 then
  begin
    for i := 0 to maxIdx - 1 do
    begin
      if GActiveLineBuf[i] = 9 then
      begin
        spaces := tabW - (vis mod tabW);
        Inc(vis, spaces);
      end
      else
        Inc(vis);
    end;
  end;

  if vis > MAX_LINE_CHARS then
    Result := MAX_LINE_CHARS
  else
    Result := vis;
end;

procedure AdjustColToTarget;
var
  tabW, target, visAcc, charIdx, lineLen, spaces: Cardinal;
begin
  tabW := GConfig.tab_width;
  if tabW = 0 then tabW := 8;

  target := GTargetVisCol;
  visAcc := 0;
  charIdx := 0;
  lineLen := Length(GActiveLineBuf);

  while (charIdx < lineLen) and (visAcc < target) do
  begin
    if GActiveLineBuf[charIdx] = 9 then
    begin
      spaces := tabW - (visAcc mod tabW);
      Inc(visAcc, spaces);
      Inc(charIdx);
    end
    else
    begin
      Inc(visAcc);
      Inc(charIdx);
    end;
  end;
  GCurCol := charIdx;
end;

function UpdateHorizontalPan: Byte;
var
  visCol, oldPan, viewWidth, viewRight: Cardinal;
  activeRows, activeCols: Byte;
begin
  visCol := CalcVisualCol;
  HalConsoleGetSize(activeRows, activeCols);
  viewWidth := activeCols;
  if viewWidth = 0 then
    viewWidth := COLS_80;

  oldPan := GViewLeftCol;
  viewRight := GViewLeftCol + viewWidth;

  { Canonical lookahead edge trigger per Section 6.6 }
  if (visCol = viewRight - 1) and
     (GCurCol < Cardinal(Length(GActiveLineBuf))) and
     (GActiveLineBuf[GCurCol] <> 0) and
     (GCurCol + 1 < Cardinal(Length(GActiveLineBuf))) and
     (GActiveLineBuf[GCurCol + 1] <> 0) then
  begin
    Inc(GViewLeftCol, 40);
    viewRight := GViewLeftCol + viewWidth;
  end;

  { Pan right: shift by +40 quanta until viewport contains visCol }
  while visCol >= viewRight do
  begin
    Inc(GViewLeftCol, 40);
    viewRight := GViewLeftCol + viewWidth;
  end;

  { Pan left: retreat to multiple of 40 when cursor steps <= pan offset }
  if (GViewLeftCol > 0) and (visCol <= GViewLeftCol) then
  begin
    if visCol > 0 then
      GViewLeftCol := ((visCol - 1) div 40) * 40
    else
      GViewLeftCol := 0;
  end;

  if GViewLeftCol <> oldPan then
    Result := 1
  else
    Result := 0;
end;

procedure MoveUp;
var
  newRow: Cardinal;
  scrolled, panned: Boolean;
begin
  if GCurRow = 0 then
  begin
    RenderStatusBar;
    LocateCursor;
    Exit;
  end;
  PackLine(GCurRow);
  newRow := GCurRow - 1;
  scrolled := False;
  GCurRow := newRow;
  if newRow < GViewTopRow then
  begin
    GViewTopRow := newRow;
    scrolled := True;
  end;

  UnpackLine(newRow);
  AdjustColToTarget;
  panned := (UpdateHorizontalPan <> 0);

  if scrolled or panned or (GetBlockMode = BLOCK_MODE_SELECTING) then
    RenderAllLines
  else
  begin
    RenderStatusBar;
    LocateCursor;
  end;
end;

procedure MoveDown;
var
  tot, newRow, tRows: Cardinal;
  activeRows, activeCols: Byte;
  scrolled, panned: Boolean;
begin
  tot := GetTotalLines;
  if GCurRow + 1 >= tot then
  begin
    RenderStatusBar;
    LocateCursor;
    Exit;
  end;

  PackLine(GCurRow);
  newRow := GCurRow + 1;
  HalConsoleGetSize(activeRows, activeCols);
  tRows := activeRows - 1;
  scrolled := False;

  GCurRow := newRow;
  if newRow >= GViewTopRow + tRows then
  begin
    GViewTopRow := newRow + 1 - tRows;
    scrolled := True;
  end;

  UnpackLine(newRow);
  AdjustColToTarget;
  panned := (UpdateHorizontalPan <> 0);

  if scrolled or panned or (GetBlockMode = BLOCK_MODE_SELECTING) then
    RenderAllLines
  else
  begin
    RenderStatusBar;
    LocateCursor;
  end;
end;

procedure MoveLeft;
var
  newRow: Cardinal;
  scrolled: Boolean;
begin
  if GCurCol > 0 then
  begin
    Dec(GCurCol);
    GTargetVisCol := CalcVisualCol;
    if (UpdateHorizontalPan <> 0) or
       (GetBlockMode = BLOCK_MODE_SELECTING) then
      RenderAllLines
    else
    begin
      RenderStatusBar;
      LocateCursor;
    end;
  end
  else if GCurRow > 0 then
  begin
    PackLine(GCurRow);
    newRow := GCurRow - 1;
    scrolled := False;
    GCurRow := newRow;
    if newRow < GViewTopRow then
    begin
      GViewTopRow := newRow;
      scrolled := True;
    end;
    UnpackLine(newRow);
    GCurCol := Length(GActiveLineBuf);
    GTargetVisCol := CalcVisualCol;
    if (UpdateHorizontalPan <> 0) or scrolled or
       (GetBlockMode = BLOCK_MODE_SELECTING) then
      RenderAllLines
    else
    begin
      RenderStatusBar;
      LocateCursor;
    end;
  end
  else
  begin
    RenderStatusBar;
    LocateCursor;
  end;
end;

procedure MoveRight;
var
  lineLen, tot, newRow, tRows: Cardinal;
  activeRows, activeCols: Byte;
  scrolled: Boolean;
begin
  lineLen := GetLineLen(GCurRow);
  tot := GetTotalLines;

  if GCurCol < lineLen then
  begin
    Inc(GCurCol);
    GTargetVisCol := CalcVisualCol;
    if (UpdateHorizontalPan <> 0) or
       (GetBlockMode = BLOCK_MODE_SELECTING) then
      RenderAllLines
    else
    begin
      RenderStatusBar;
      LocateCursor;
    end;
  end
  else if GCurRow + 1 < tot then
  begin
    PackLine(GCurRow);
    newRow := GCurRow + 1;
    HalConsoleGetSize(activeRows, activeCols);
    tRows := activeRows - 1;
    scrolled := False;

    GCurRow := newRow;
    GCurCol := 0;
    GTargetVisCol := 0;
    if newRow >= GViewTopRow + tRows then
    begin
      GViewTopRow := newRow + 1 - tRows;
      scrolled := True;
    end;

    UnpackLine(newRow);
    if (UpdateHorizontalPan <> 0) or scrolled or
       (GetBlockMode = BLOCK_MODE_SELECTING) then
      RenderAllLines
    else
    begin
      RenderStatusBar;
      LocateCursor;
    end;
  end
  else
  begin
    RenderStatusBar;
    LocateCursor;
  end;
end;

procedure PageUp;
var
  activeRows, activeCols: Byte;
  step, newRow: Cardinal;
begin
  if GCurRow = 0 then Exit;
  PackLine(GCurRow);
  HalConsoleGetSize(activeRows, activeCols);
  if activeRows > 2 then
    step := activeRows - 2
  else
    step := 1;

  if GCurRow > step then
    newRow := GCurRow - step
  else
    newRow := 0;

  GCurRow := newRow;
  if GViewTopRow > step then
    GViewTopRow := GViewTopRow - step
  else
    GViewTopRow := 0;

  UnpackLine(newRow);
  AdjustColToTarget;
  UpdateHorizontalPan;
  RenderAllLines;
end;

procedure PageDown;
var
  activeRows, activeCols: Byte;
  step, tot, newRow, tRows: Cardinal;
begin
  tot := GetTotalLines;
  if GCurRow + 1 >= tot then Exit;

  PackLine(GCurRow);
  HalConsoleGetSize(activeRows, activeCols);
  tRows := activeRows - 1;
  if tRows > 1 then
    step := tRows - 1
  else
    step := 1;

  newRow := GCurRow + step;
  if newRow >= tot then
    newRow := tot - 1;

  GCurRow := newRow;
  if newRow >= GViewTopRow + tRows then
    GViewTopRow := newRow + 1 - tRows;

  UnpackLine(newRow);
  AdjustColToTarget;
  UpdateHorizontalPan;
  RenderAllLines;
end;

procedure DoCtrlAHome;
begin
  GCurCol := 0;
  GTargetVisCol := 0;
  if UpdateHorizontalPan <> 0 then
    RenderAllLines
  else
  begin
    RenderStatusBar;
    LocateCursor;
  end;
end;

procedure DoCtrlEEnd;
begin
  GCurCol := Length(GActiveLineBuf);
  GTargetVisCol := CalcVisualCol;
  if UpdateHorizontalPan <> 0 then
    RenderAllLines
  else
  begin
    RenderStatusBar;
    LocateCursor;
  end;
end;

procedure DoCtrlTTop;
begin
  PackLine(GCurRow);
  GCurRow := 0;
  GCurCol := 0;
  GTargetVisCol := 0;
  GViewTopRow := 0;
  GViewLeftCol := 0;
  UnpackLine(0);
  RenderAllLines;
end;

procedure DoCtrlGBottom;
var
  tot, newRow, tRows: Cardinal;
  activeRows, activeCols: Byte;
begin
  PackLine(GCurRow);
  tot := GetTotalLines;
  if tot > 0 then
    newRow := tot - 1
  else
    newRow := 0;

  HalConsoleGetSize(activeRows, activeCols);
  tRows := activeRows - 1;

  GCurRow := newRow;
  GCurCol := 0;
  GTargetVisCol := 0;
  GViewLeftCol := 0;
  if tot > tRows then
    GViewTopRow := tot - tRows
  else
    GViewTopRow := 0;

  UnpackLine(newRow);
  RenderAllLines;
end;

procedure EditorJumpToLine(target: Cardinal);
var
  cr, cc: Cardinal;
  tot, clamped, newRow, tRows, half: Cardinal;
  activeRows, activeCols: Byte;
begin
  if target = 0 then Exit;
  HalConsoleGetSize(activeRows, activeCols);
  GetCurPos(cr, cc);
  PackLine(cr);
  tot := GetTotalLines;
  if tot = 0 then Exit;
  if target > tot then clamped := tot else clamped := target;
  newRow := clamped - 1;
  tRows := activeRows - 1;

  GCurRow := newRow;
  GCurCol := 0;
  GTargetVisCol := 0;
  GViewLeftCol := 0;

  if (GCurRow < GViewTopRow) or (GCurRow >= GViewTopRow + tRows) then
  begin
    half := tRows div 2;
    if GCurRow > half then
      GViewTopRow := GCurRow - half
    else
      GViewTopRow := 0;
  end;

  UnpackLine(newRow);
  UpdateHorizontalPan;
end;

procedure InsertChar(C: Byte);
var
  col: Cardinal;
begin
  if GInsertMode <> 0 then
  begin
    if Cardinal(Length(GActiveLineBuf)) >= MAX_INPUT_LINE_CHARS then
      Exit;
    col := GCurCol;
    if col > Cardinal(Length(GActiveLineBuf)) then
      col := Length(GActiveLineBuf);
    Insert(C, GActiveLineBuf, col);
    GCurCol := col + 1;
  end
  else
  begin
    col := GCurCol;
    if col >= MAX_INPUT_LINE_CHARS then
      Exit;
    if col = Cardinal(Length(GActiveLineBuf)) then
    begin
      SetLength(GActiveLineBuf, col + 1);
      GActiveLineBuf[col] := C;
    end
    else if col < Cardinal(Length(GActiveLineBuf)) then
      GActiveLineBuf[col] := C;
    GCurCol := col + 1;
  end;

  GActiveLineDirty := 1;
  GFileModified := 1;
  GTargetVisCol := CalcVisualCol;

  if UpdateHorizontalPan <> 0 then
    RenderAllLines
  else
  begin
    RenderLine(GCurRow);
    RenderStatusBar;
    LocateCursor;
  end;
end;

procedure DoEnterSplit;
var
  cr, cc, col, i, tRows, newRow, avail: Cardinal;
  line, indent, nextLine: TBytes;
  activeRows, activeCols: Byte;
begin
  GetCurPos(cr, cc);
  line := GetLineBytes(cr);
  SetLength(indent, 0);

  if GConfig.auto_indent <> 0 then
  begin
    col := cc;
    if col > Cardinal(Length(line)) then col := Length(line);
    for i := 0 to col - 1 do
    begin
      if (line[i] = 32) or (line[i] = 9) then
      begin
        SetLength(indent, i + 1);
        indent[i] := line[i];
      end
      else
        Break;
    end;
  end;

  col := cc;
  if col > Cardinal(Length(GActiveLineBuf)) then
    col := Length(GActiveLineBuf);

  SetLength(nextLine, Length(indent));
  if Length(indent) > 0 then
    Move(indent[0], nextLine[0], Length(indent));

  if col < Cardinal(Length(line)) then
  begin
    avail := MAX_LINE_CHARS - Length(nextLine);
    if Length(line) - col < avail then
      avail := Length(line) - col;
    if avail > 0 then
    begin
      i := Length(nextLine);
      SetLength(nextLine, i + avail);
      Move(line[col], nextLine[i], avail);
    end;
  end;

  SetLength(GActiveLineBuf, col);
  GActiveLineDirty := 1;
  PackLine(cr);

  if InsertLineAt(cr + 1, nextLine) = 0 then
  begin
    HalConsoleGetSize(activeRows, activeCols);
    tRows := activeRows - 1;
    newRow := cr + 1;
    GCurRow := newRow;
    if newRow >= GViewTopRow + tRows then
      GViewTopRow := newRow + 1 - tRows;
    GCurCol := Length(indent);
    GFileModified := 1;

    UnpackLine(newRow);
    GTargetVisCol := CalcVisualCol;
    UpdateHorizontalPan;
    RenderAllLines;
  end;
end;

procedure DoBackspace;
var
  cr, cc, col, prevLen, curLen, newRow: Cardinal;
  curBytes: TBytes;
begin
  GetCurPos(cr, cc);
  if cc > 0 then
  begin
    col := cc;
    if col > Cardinal(Length(GActiveLineBuf)) then
      col := Length(GActiveLineBuf);
    if col > 0 then
    begin
      Delete(GActiveLineBuf, col - 1, 1);
      GCurCol := col - 1;
      GActiveLineDirty := 1;
      GFileModified := 1;
    end;
    GTargetVisCol := CalcVisualCol;
    if UpdateHorizontalPan <> 0 then
      RenderAllLines
    else
    begin
      RenderLine(cr);
      RenderStatusBar;
      LocateCursor;
    end;
  end
  else if cr > 0 then
  begin
    prevLen := GetLineLen(cr - 1);
    curLen := GetLineLen(cr);
    if prevLen + curLen <= MAX_INPUT_LINE_CHARS then
    begin
      curBytes := GetLineBytes(cr);
      PackLine(cr);
      DeleteLineAt(cr);
      newRow := cr - 1;
      GCurRow := newRow;
      if newRow < GViewTopRow then
        GViewTopRow := newRow;

      UnpackLine(newRow);
      col := Length(GActiveLineBuf);
      SetLength(GActiveLineBuf, col + Length(curBytes));
      if Length(curBytes) > 0 then
        Move(curBytes[0], GActiveLineBuf[col], Length(curBytes));
      GCurCol := prevLen;
      GActiveLineDirty := 1;
      GFileModified := 1;

      PackLine(newRow);
      GTargetVisCol := CalcVisualCol;
      UpdateHorizontalPan;
      RenderAllLines;
    end;
  end;
end;

procedure DoDelete;
var
  cr, cc, curLen, tot: Cardinal;
  nextBytes: TBytes;
begin
  if GetBlockMode <> BLOCK_MODE_OFF then
  begin
    if GetBlockMode = BLOCK_MODE_SELECTING then
      SolidifyBlock;
    DoDeleteBlock;
    GTargetVisCol := CalcVisualCol;
    Exit;
  end;

  GetCurPos(cr, cc);
  curLen := GetLineLen(cr);
  tot := GetTotalLines;

  if cc < curLen then
  begin
    Delete(GActiveLineBuf, cc, 1);
    GActiveLineDirty := 1;
    GFileModified := 1;
    RenderLine(cr);
    RenderStatusBar;
    LocateCursor;
  end
  else if cr + 1 < tot then
  begin
    nextBytes := GetLineBytes(cr + 1);
    if curLen + Cardinal(Length(nextBytes)) <= MAX_INPUT_LINE_CHARS then
    begin
      GCurCol := curLen;
      SetLength(GActiveLineBuf, curLen + Length(nextBytes));
      if Length(nextBytes) > 0 then
        Move(nextBytes[0], GActiveLineBuf[curLen], Length(nextBytes));
      GActiveLineDirty := 1;
      GFileModified := 1;

      PackLine(cr);
      DeleteLineAt(cr + 1);
      GTargetVisCol := CalcVisualCol;
      RenderAllLines;
    end;
  end;
end;

procedure EditorHandleKey(K: Byte);
var
  res: Byte;
  fname: string;
  cr, sc, sr, er, ec: Cardinal;
begin
  if K = 0 then Exit;

  case K of
    KEY_UP:    MoveUp;
    KEY_DOWN:  MoveDown;
    KEY_LEFT:  MoveLeft;
    KEY_RIGHT: MoveRight;
    KEY_SHIFT_UP:
      begin
        StartNewBlockAtCursor;
        MoveUp;
      end;
    KEY_SHIFT_DOWN:
      begin
        StartNewBlockAtCursor;
        MoveDown;
      end;
    KEY_SHIFT_LEFT:
      begin
        StartNewBlockAtCursor;
        MoveLeft;
      end;
    KEY_SHIFT_RIGHT:
      begin
        StartNewBlockAtCursor;
        MoveRight;
      end;
    KEY_PGUP, KEY_CTRL_U: PageUp;
    KEY_PGDN, KEY_CTRL_V: PageDown;
    KEY_HOME, KEY_CTRL_A: DoCtrlAHome;
    KEY_END, KEY_CTRL_E:  DoCtrlEEnd;
    KEY_CTRL_T:           DoCtrlTTop;
    KEY_CTRL_G:           DoCtrlGBottom;

    KEY_ENTER:
      begin
        if GetBlockMode = BLOCK_MODE_SELECTING then
        begin
          SolidifyBlock;
          RenderStatusBar;
          LocateCursor;
        end
        else
        begin
          if GetBlockMode = BLOCK_MODE_SOLIDIFIED then
            CancelBlock;
          DoEnterSplit;
        end;
      end;

    KEY_BS, KEY_BS_ALT:
      begin
        if GetBlockMode = BLOCK_MODE_SELECTING then
          CancelBlock
        else
        begin
          if GetBlockMode = BLOCK_MODE_SOLIDIFIED then
            CancelBlock;
          DoBackspace;
        end;
      end;

    KEY_DEL, KEY_CTRL_D:
      begin
        if GetBlockMode <> BLOCK_MODE_OFF then
          DoDeleteBlock
        else
          DoDelete;
      end;

    KEY_INS:
      begin
        if GInsertMode <> 0 then GInsertMode := 0 else GInsertMode := 1;
        RenderStatusBar;
        LocateCursor;
      end;

    KEY_CTRL_B:
      begin
        ToggleBlockMode;
        RenderAllLines;
      end;

    KEY_CTRL_C: DoCopyBlock;
    KEY_CTRL_X: DoMoveBlock;
    KEY_CTRL_Y: BeautifyBuffer;
    KEY_CTRL_F: DoCtrlFFind;
    KEY_CTRL_N: DoCtrlNNext;
    KEY_CTRL_R: DoCtrlRReplace;
    KEY_CTRL_P:
      if Length(GSearchQuery) > 0 then
        DoCtrlPPrev
      else
        ShowPluginPalette;
    KEY_CTRL_L: ModalGotoLine;

    KEY_CTRL_O:
      begin
        if GetBlockMode <> BLOCK_MODE_OFF then
        begin
          if GetBlockMode = BLOCK_MODE_SELECTING then
            SolidifyBlock;
          fname := UiBrowserInsertDialog;
          if fname <> '' then
          begin
            GetCurPos(cr, sc);
            PackLine(cr);
            FileInsert(fname);
          end;
          RenderAllLines;
        end
        else
        begin
          res := ModalConfirmSaveChanges;
          if res <> MODAL_RES_CANCEL then
          begin
            fname := UiBrowserOpenDialog;
            if fname <> '' then
            begin
              CancelBlock;
              FileLoad(fname);
              if GBrowserTargetLine > 0 then
              begin
                EditorJumpToLine(GBrowserTargetLine);
                GBrowserTargetLine := 0;
              end;
            end;
          end;
          RenderAllLines;
        end;
      end;

    KEY_CTRL_S:
      begin
        if GetBlockMode <> BLOCK_MODE_OFF then
        begin
          if GetBlockMode = BLOCK_MODE_SELECTING then
            SolidifyBlock;
          if GetBlockMode <> BLOCK_MODE_OFF then
          begin
            fname := UiBrowserSaveBlockDialog;
            if fname <> '' then
            begin
              GetCurPos(cr, sc);
              PackLine(cr);
              GetNormBounds(sr, sc, er, ec);
              if FileSaveBlock(fname, sr, er, GFileFormat) = 0 then
              begin
                RenderAllLines;
                ModalNotifyStatus('Save Complete', 'Block saved to disk.');
              end;
            end;
          end;
          RenderAllLines;
        end
        else
        begin
          GetCurPos(cr, sc);
          PackLine(cr);
          fname := UiBrowserSaveDialog;
          if fname <> '' then
          begin
            if FileSave(fname, GFileFormat) = 0 then
            begin
              RenderAllLines;
              ModalNotifyStatus('Save Complete',
                'Document saved to disk.');
            end
            else
              RenderAllLines;
          end
          else
            RenderAllLines;
        end;
      end;

    KEY_CTRL_W:
      begin
        res := ModalConfirmSaveChanges;
        if res <> MODAL_RES_CANCEL then
        begin
          CancelBlock;
          BufferResetEmpty;
          ShowSplashScreen;
        end
        else
          RenderAllLines;
      end;

    KEY_CTRL_K:
      begin
        if GetBlockMode <> BLOCK_MODE_OFF then
          DoBlockMenuPopup
        else
          ShowHelpScreen;
      end;

    KEY_ESC:
      begin
        if GetBlockMode <> BLOCK_MODE_OFF then
          CancelBlock
        else
          ShowSplashScreen;
      end;

    KEY_CTRL_Q:
      begin
        res := ModalConfirmSaveChanges;
        if res <> MODAL_RES_CANCEL then
          SetExitFlag(1)
        else
          RenderAllLines;
      end;

    KEY_TAB:
      begin
        if GetBlockMode = BLOCK_MODE_SELECTING then
        begin
          CancelBlock;
          RenderStatusBar;
          LocateCursor;
        end
        else
        begin
          if GetBlockMode = BLOCK_MODE_SOLIDIFIED then
            CancelBlock;
          InsertChar(9);
        end;
      end;
  else
    if (K >= $20) and (K <= $7E) then
    begin
      if GetBlockMode = BLOCK_MODE_SELECTING then
      begin
        CancelBlock;
        RenderStatusBar;
        LocateCursor;
      end
      else
      begin
        if GetBlockMode = BLOCK_MODE_SOLIDIFIED then
          CancelBlock;
        InsertChar(K);
      end;
    end;
  end;
end;

end.
