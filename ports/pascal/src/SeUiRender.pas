unit SeUiRender;

{$mode objfpc}{$H+}

interface

uses
  SysUtils, SeConfig, SeBuffer;

var
  GIsSplashScreen: Byte = 1;
  GExitFlag: Byte = 0;

function GetIsSplashScreen: Byte;
procedure SetIsSplashScreen(val: Byte);
function GetExitFlag: Byte;
procedure SetExitFlag(val: Byte);

procedure ClearScreen;
procedure LocateCursor;
procedure RenderLine(ARow: Cardinal);
procedure RenderAllLines;
procedure RenderStatusBar;
procedure RenderCenteredTextBlock(const ALines: array of string;
  ABlockWidth: Byte);

procedure ShowSplashScreen;
procedure ShowHelpScreen;
procedure ShowAboutScreen;
procedure ShowMemInfoScreen;
procedure ShowConfigScreen;

implementation

uses
  SeHal, SeBlock, SeUiModal, SeUiBrowser, SeFileIo, SePluginMgr, SeEditor;

const
  HELP_LINES: array[0..21] of string = (
  '========================================================================',
  '                               EDITOR MODE KEYS                         ',
  '========================================================================',
  '  FILE & SYSTEM:                                                        ',
  '    Ctrl+O           Open file screen        Ctrl+S          ' +
    'Save file screen',
  '    Ctrl+W           Close file to splash    Ctrl+Q          Quit to OS',
  '    Ctrl+K           Help / Solidify block   Ctrl+P          Plugins pop-up',
  '    Ctrl+Y           Beautify text',
  '  NAVIGATION & SEARCH:                                                  ',
  '    Arrow Keys       Move Up/Down/Left/Right Ctrl+A / Home   Start of line',
  '    Ctrl+U / PgUp    Page Up                 Ctrl+E / End    End of line',
  '    Ctrl+V / PgDn    Page Down               Ctrl+T / ^Home  Top of file',
  '    Ctrl+L           Goto line number        Ctrl+G / ^End   Bottom of file',
  '    Ctrl+F           Find text               Ctrl+N          Find next',
  '    Ctrl+R           Search and Replace      Ctrl+I / Tab    ' +
    'Toggle find case',
  '  EDITING & BLOCK:                                                      ',
  '    Insert           Toggle Insert/Overwrite Enter           ' +
    'New line / Lock',
  '    ASCII 32..126    Insert/Overwrite text   Backspace       ' +
    'Delete left / join',
  '    Delete / Ctrl+D  Delete char or block    Ctrl+B          ' +
    'Start/Toggle block',
  '    Ctrl+C / Ctrl+X  Copy / Move block       ESC             Clear block',
  '------------------------------------------------------------------------',
  '                          Press any key to continue                     '
  );

  ABOUT_LINES: array[0..8] of string = (
    '               SE - Screen Editor',
    '       version 1.2.1 (2026-11-04) (Pascal)',
    '                 by Dean Jenkins',
    '',
    '  Google Antigravity 2.26.0 & Gemini 3.8 FLASH',
    '',
    '   Open source software under the MIT License',
    '',
    '            Press any key to continue'
  );

function GetIsSplashScreen: Byte;
begin
  Result := GIsSplashScreen;
end;

procedure SetIsSplashScreen(val: Byte);
begin
  GIsSplashScreen := val;
end;

function GetExitFlag: Byte;
begin
  Result := GExitFlag;
end;

procedure SetExitFlag(val: Byte);
begin
  GExitFlag := val;
end;

procedure ClearScreen;
begin
  HalConsoleSetAttr(ATTR_NORMAL);
  HalConsoleClear;
end;

procedure LocateCursor;
var
  activeRows, activeCols, activeTextRows: Byte;
  screenRow, screenCol: Integer;
  visCol: Cardinal;
begin
  if GIsSplashScreen <> 0 then
    Exit;

  HalConsoleGetSize(activeRows, activeCols);
  activeTextRows := activeRows - 1;

  screenRow := 1 + Integer(GCurRow - GViewTopRow);
  if screenRow < 1 then screenRow := 1;
  if screenRow > activeTextRows then screenRow := activeTextRows;

  visCol := CalcVisualCol;
  screenCol := 1 + Integer(visCol - GViewLeftCol);
  if screenCol < 1 then screenCol := 1;
  if screenCol > activeCols then screenCol := activeCols;

  HalConsoleLocate(Byte(screenRow), Byte(screenCol));
end;

procedure RenderLine(ARow: Cardinal);
var
  activeRows, activeCols, activeTextRows: Byte;
  screenRow: Byte;
  line: TBytes;
  tabW, vis, i, charIdx, spaces, col, idx: Cardinal;
  ch, bAttr, curAttr: Byte;
  visToChar: array of Cardinal;
  visBytes: TBytes;
begin
  HalConsoleGetSize(activeRows, activeCols);
  activeTextRows := activeRows - 1;

  if (ARow < GViewTopRow) or (ARow >= GViewTopRow + activeTextRows) then
    Exit;

  screenRow := 1 + Byte(ARow - GViewTopRow);
  HalConsoleLocate(screenRow, 1);

  if ARow >= Cardinal(Length(GLines)) then
  begin
    HalConsolePutc(Ord('~'));
    HalConsoleClearEol;
    Exit;
  end;

  line := GetLineBytes(ARow);
  tabW := GConfig.tab_width;
  if tabW = 0 then tabW := 8;

  SetLength(visToChar, 0);
  SetLength(visBytes, 0);
  vis := 0;

  if Length(line) > 0 then
  begin
    for charIdx := 0 to Cardinal(Length(line)) - 1 do
    begin
      ch := line[charIdx];
      if ch = 9 then
      begin
        spaces := tabW - (vis mod tabW);
        for i := 0 to spaces - 1 do
        begin
          Inc(vis);
          SetLength(visBytes, vis);
          visBytes[vis - 1] := 32;
          SetLength(visToChar, vis);
          visToChar[vis - 1] := charIdx;
        end;
      end
      else
      begin
        Inc(vis);
        SetLength(visBytes, vis);
        visBytes[vis - 1] := ch;
        SetLength(visToChar, vis);
        visToChar[vis - 1] := charIdx;
      end;
    end;
  end;

  curAttr := ATTR_NORMAL;

  for col := 0 to Cardinal(activeCols) - 1 do
  begin
    idx := GViewLeftCol + col;
    if idx < vis then
    begin
      charIdx := visToChar[idx];
      if IsCharInBlock(ARow, charIdx) then
        bAttr := ATTR_INVERSE
      else if (GetBlockMode = BLOCK_MODE_OFF) and
              (((GViewLeftCol > 0) and (col = 0)) or
               ((col = Cardinal(activeCols) - 1) and (idx + 1 < vis))) then
        bAttr := ATTR_INVERSE
      else
        bAttr := ATTR_NORMAL;

      if bAttr <> curAttr then
      begin
        HalConsoleSetAttr(bAttr);
        curAttr := bAttr;
      end;
      HalConsolePutc(visBytes[idx]);
    end
    else
    begin
      if curAttr <> ATTR_NORMAL then
      begin
        HalConsoleSetAttr(ATTR_NORMAL);
        curAttr := ATTR_NORMAL;
      end;
      Break;
    end;
  end;

  if curAttr <> ATTR_NORMAL then
    HalConsoleSetAttr(ATTR_NORMAL);
  HalConsoleClearEol;
end;

procedure RenderAllLines;
var
  activeRows, activeCols, textRows, r: Byte;
  docRow: Cardinal;
begin
  if GIsSplashScreen <> 0 then
    Exit;

  HalConsoleGetSize(activeRows, activeCols);
  textRows := activeRows - 1;

  for r := 0 to textRows - 1 do
  begin
    docRow := GViewTopRow + r;
    RenderLine(docRow);
  end;

  RenderStatusBar;
  LocateCursor;
end;

procedure RenderStatusBar;
var
  activeRows, activeCols: Byte;
  baseName, rawName, geomStr, fmtStr, field4, field5, core, fullBar: string;
  blkMode: Byte;
  sr, sc, er, ec, chars, linesCnt, visCol, curLine, totDisp: Cardinal;
  cols, coreLen, leftPad, rightPad, i: Cardinal;
begin
  HalConsoleGetSize(activeRows, activeCols);

  if GCurrentFilename = '' then
    baseName := '(Untitled)'
  else
    baseName := ExtractFileName(GCurrentFilename);

  rawName := baseName;
  if GFileModified <> 0 then
  begin
    if Length(rawName) > 13 then
      SetLength(rawName, 13);
    rawName := rawName + '*';
  end
  else if Length(rawName) > 14 then
    SetLength(rawName, 14);

  if (activeCols = COLS_120) and (activeRows = ROWS_40) then
    geomStr := '120x40'
  else if (activeCols = COLS_80) and (activeRows = ROWS_24) then
    geomStr := ' 80x24'
  else
    geomStr := Format('%3dx%-2d', [activeCols, activeRows]);

  if GIsLoadingFile <> 0 then
    fmtStr := '     '
  else if GFileFormat = FMT_CPM then
    fmtStr := 'CP/M '
  else
    fmtStr := 'Linux';

  blkMode := GetBlockMode;
  if GIsSplashScreen <> 0 then
    field4 := ''
  else if blkMode = BLOCK_MODE_SELECTING then
  begin
    GetNormBounds(sr, sc, er, ec);
    if sr = er then
    begin
      chars := ec - sc;
      if chars = 1 then
        field4 := 'Sel: 1 char'
      else
        field4 := 'Sel: ' + IntToStr(chars) + ' chars';
    end
    else
    begin
      linesCnt := er - sr;
      if ec > 0 then
        Inc(linesCnt)
      else if linesCnt = 0 then
        linesCnt := 1;
      if linesCnt = 1 then
        field4 := 'Sel: 1 line'
      else
        field4 := 'Sel: ' + IntToStr(linesCnt) + ' lines';
    end;
  end
  else if blkMode = BLOCK_MODE_SOLIDIFIED then
  begin
    GetNormBounds(sr, sc, er, ec);
    if sr = er then
    begin
      chars := ec - sc;
      if chars = 1 then
        field4 := 'Block: 1 char'
      else if chars >= 100 then
        field4 := 'Block: ' + IntToStr(chars) + 'c'
      else
        field4 := 'Block: ' + IntToStr(chars) + ' chars';
    end
    else
    begin
      linesCnt := er - sr;
      if ec > 0 then
        Inc(linesCnt)
      else if linesCnt = 0 then
        linesCnt := 1;
      if linesCnt = 1 then
        field4 := 'Block: 1 line'
      else if linesCnt >= 100 then
        field4 := 'Block: ' + IntToStr(linesCnt) + 'L'
      else
        field4 := 'Block: ' + IntToStr(linesCnt) + ' lines';
    end;
  end
  else if GViewLeftCol > 0 then
    field4 := '[Pan +' + IntToStr(GViewLeftCol) + ']'
  else if GInsertMode = 0 then
    field4 := 'Overwrite mode'
  else
    field4 := '^K: Editor keys';

  visCol := CalcVisualCol;
  if visCol > 999 then visCol := 999;
  curLine := GCurRow + 1;
  if curLine > 9999 then curLine := 9999;
  totDisp := Length(GLines);
  if totDisp < 1 then totDisp := 1;
  if totDisp > 9999 then totDisp := 9999;

  if GIsLoadingFile <> 0 then
    field5 := 'Line    1/---- Col   0'
  else
    field5 := Format('Line %4d/%-4d Col %-3d', [curLine, totDisp, visCol]);

  core := Format('| %-14.14s | %-6.6s | %s | %-15.15s | %-22.22s |',
    [rawName, geomStr, fmtStr, field4, field5]);

  cols := activeCols;
  coreLen := Length(core);
  if cols > coreLen then
    leftPad := (cols - coreLen) div 2
  else
    leftPad := 0;

  if cols >= coreLen + leftPad then
    rightPad := cols - (coreLen + leftPad)
  else
    rightPad := 0;

  fullBar := StringOfChar(' ', leftPad);
  if coreLen <= cols then
    fullBar := fullBar + core
  else
    fullBar := fullBar + Copy(core, 1, cols);

  for i := 1 to rightPad do
    fullBar := fullBar + ' ';

  HalConsoleLocate(activeRows, 1);
  HalConsoleSetAttr(ATTR_INVERSE);
  HalConsolePuts(fullBar);
  HalConsoleSetAttr(ATTR_NORMAL);
end;

procedure RenderCenteredTextBlock(const ALines: array of string;
  ABlockWidth: Byte);
var
  activeRows, activeCols: Byte;
  availRows, lineCount, topRow, bw, leftCol, r: Cardinal;
  line: string;
begin
  HalConsoleGetSize(activeRows, activeCols);
  availRows := activeRows - 1;
  lineCount := Length(ALines);

  if availRows > lineCount then
    topRow := ((availRows - lineCount) div 2) + 1
  else
    topRow := 1;

  bw := ABlockWidth;
  if activeCols > bw then
    leftCol := ((activeCols - bw) div 2) + 1
  else
    leftCol := 2;
  if leftCol < 2 then leftCol := 2;

  ClearScreen;
  for r := 1 to availRows do
  begin
    HalConsoleLocate(Byte(r), 1);
    HalConsolePutc(Ord('~'));
    if (r >= topRow) and (r < topRow + lineCount) then
    begin
      line := ALines[r - topRow];
      if line <> '' then
      begin
        HalConsoleLocate(Byte(r), Byte(leftCol));
        HalConsolePuts(line);
      end;
    end;
    HalConsoleClearEol;
  end;
  RenderStatusBar;
end;

procedure ShowSplashScreen;
var
  needRender: Boolean;
  screenLine, ramLine, plugLine, linesLine: string;
  splashLines: array[0..21] of string;
  k, res: Byte;
  fname: string;
begin
  SetIsSplashScreen(1);
  HalConsoleSetCursorVis(0);
  needRender := True;

  repeat
    if GResizePending then
    begin
      GResizePending := False;
      ClearScreen;
      EditorApplyWinch;
      needRender := True;
    end;

    if needRender then
    begin
      if GConfig.screen_mode = MODE_120X40 then
        screenLine := 'Active Screen : [120x40 (Modern Default)]'
      else if GConfig.screen_mode = MODE_NATIVE then
        screenLine := 'Active Screen : [Native (Dynamic Console)]'
      else
        screenLine := 'Active Screen : [80x24 (Classic Terminal)]';

      ramLine := 'RAM Drive     : [None Detected]';
      plugLine := 'Plugin System : [Builtin]';

      if GConfig.lines_mode <> 0 then
        linesLine := 'Max Lines     : [32,768 lines]'
      else
        linesLine := 'Max Lines     : [16,384 lines]';

      splashLines[0] := '           SE - Screen Editor';
      splashLines[1] := '';
      splashLines[2] := '  type   [E]  or  [Enter] to edit';
      splashLines[3] := '  type   [N]              to new file';
      splashLines[4] := '  type   [O]  or  [^O]    to open file';
      splashLines[5] := '  type   [S]  or  [^S]    to save file';
      splashLines[6] := '  type   [W]  or  [^W]    to close file';
      splashLines[7] := '  type   [L]  or  [^L]    to goto line';
      splashLines[8] := '  type   [A]              for about';
      splashLines[9] := '  type   [M]              for memory info';
      splashLines[10] := '  type   [P]              for plugins';
      splashLines[11] := '  type   [^P]             for context plugin menu';
      splashLines[12] := '  type   [C]              to configure';
      splashLines[13] := '  type   [1]              set 80x24';
      splashLines[14] := '  type   [2]              set 120x40';
      splashLines[15] := '  type   [3]              set native';
      splashLines[16] := '  type   [Q]  or  [^Q]    to exit';
      splashLines[17] := '';
      splashLines[18] := screenLine;
      splashLines[19] := ramLine;
      splashLines[20] := plugLine;
      splashLines[21] := linesLine;

      RenderCenteredTextBlock(splashLines, 40);
      needRender := False;
    end;

    k := HalKeyboardGetKey;
    if k = 0 then Continue;

    if (k = Ord('e')) or (k = Ord('E')) or (k = KEY_ENTER) then
    begin
      ConstrainCursorViewport;
      ClearScreen;
      HalConsoleSetCursorVis(1);
      SetIsSplashScreen(0);
      RenderAllLines;
      Exit;
    end
    else if (k = Ord('n')) or (k = Ord('N')) then
    begin
      BufferResetEmpty;
      ClearScreen;
      HalConsoleSetCursorVis(1);
      SetIsSplashScreen(0);
      RenderAllLines;
      Exit;
    end
    else if (k = Ord('w')) or (k = Ord('W')) or (k = KEY_CTRL_W) then
    begin
      if ModalConfirmSaveChanges <> MODAL_RES_CANCEL then
        BufferResetEmpty;
      SetIsSplashScreen(1);
      HalConsoleSetCursorVis(0);
      needRender := True;
    end
    else if (k = Ord('l')) or (k = Ord('L')) or (k = KEY_CTRL_L) then
    begin
      if ModalGotoLine then
      begin
        ClearScreen;
        HalConsoleSetCursorVis(1);
        SetIsSplashScreen(0);
        RenderAllLines;
        Exit;
      end;
      SetIsSplashScreen(1);
      HalConsoleSetCursorVis(0);
      needRender := True;
    end
    else if k = Ord('1') then
    begin
      ClearScreen;
      GConfig.screen_mode := MODE_80X24;
      ConstrainCursorViewport;
      needRender := True;
    end
    else if k = Ord('2') then
    begin
      ClearScreen;
      GConfig.screen_mode := MODE_120X40;
      ConstrainCursorViewport;
      needRender := True;
    end
    else if k = Ord('3') then
    begin
      ClearScreen;
      GConfig.screen_mode := MODE_NATIVE;
      EditorApplyWinch;
      ConstrainCursorViewport;
      needRender := True;
    end
    else if (k = Ord('q')) or (k = Ord('Q')) or (k = KEY_CTRL_Q) then
    begin
      if GFileModified <> 0 then
      begin
        ClearScreen;
        SetIsSplashScreen(0);
        HalConsoleSetCursorVis(1);
        RenderAllLines;
      end;
      res := ModalConfirmSaveChanges;
      if res <> MODAL_RES_CANCEL then
      begin
        SetExitFlag(1);
        Exit;
      end;
      if GFileModified <> 0 then
      begin
        ClearScreen;
        SetIsSplashScreen(0);
        HalConsoleSetCursorVis(1);
        RenderAllLines;
        Exit;
      end;
      needRender := True;
    end
    else if (k = Ord('m')) or (k = Ord('M')) then
    begin
      ShowMemInfoScreen;
      SetIsSplashScreen(1);
      HalConsoleSetCursorVis(0);
      needRender := True;
    end
    else if (k = Ord('c')) or (k = Ord('C')) then
    begin
      ShowConfigScreen;
      SetIsSplashScreen(1);
      HalConsoleSetCursorVis(0);
      needRender := True;
    end
    else if (k = Ord('a')) or (k = Ord('A')) then
    begin
      ShowAboutScreen;
      SetIsSplashScreen(1);
      HalConsoleSetCursorVis(0);
      needRender := True;
    end
    else if (k = Ord('p')) or (k = Ord('P')) then
    begin
      PluginManagerUi;
      SetIsSplashScreen(1);
      HalConsoleSetCursorVis(0);
      needRender := True;
    end
    else if k = KEY_CTRL_P then
    begin
      ShowPluginPalette;
      SetIsSplashScreen(1);
      HalConsoleSetCursorVis(0);
      needRender := True;
    end
    else if (k = Ord('o')) or (k = Ord('O')) or (k = KEY_CTRL_O) then
    begin
      res := ModalConfirmSaveChanges;
      if res <> MODAL_RES_CANCEL then
      begin
        fname := UiBrowserOpenDialog;
        if (fname <> '') and (FileLoad(fname) = 0) then
        begin
          if GBrowserTargetLine > 0 then
          begin
            EditorJumpToLine(GBrowserTargetLine);
            GBrowserTargetLine := 0;
          end;
          ClearScreen;
          SetIsSplashScreen(0);
          HalConsoleSetCursorVis(1);
          RenderAllLines;
          Exit;
        end;
      end;
      SetIsSplashScreen(1);
      HalConsoleSetCursorVis(0);
      needRender := True;
    end
    else if (k = Ord('s')) or (k = Ord('S')) or (k = KEY_CTRL_S) then
    begin
      fname := UiBrowserSaveDialog;
      if fname <> '' then
      begin
        PackLine(GCurRow);
        if FileSave(fname, GFileFormat) = 0 then
          ModalNotifyStatus('Save Complete', 'Document saved to disk.');
      end;
      SetIsSplashScreen(1);
      HalConsoleSetCursorVis(0);
      needRender := True;
    end;
  until False;
end;

procedure ShowHelpScreen;
var
  prevSplash: Byte;
begin
  prevSplash := GetIsSplashScreen;
  SetIsSplashScreen(1);
  HalConsoleSetCursorVis(0);
  RenderCenteredTextBlock(HELP_LINES, 78);

  while HalKeyboardGetKey = 0 do ;
  SetIsSplashScreen(prevSplash);
  if prevSplash = 0 then
  begin
    HalConsoleSetCursorVis(1);
    RenderAllLines;
  end
  else
    HalConsoleSetCursorVis(0);
end;

procedure ShowAboutScreen;
var
  prevSplash, k: Byte;
begin
  prevSplash := GetIsSplashScreen;
  SetIsSplashScreen(1);
  HalConsoleSetCursorVis(0);

  repeat
    RenderCenteredTextBlock(ABOUT_LINES, 48);
    k := HalKeyboardGetKey;
    while k = 0 do
      k := HalKeyboardGetKey;

    if k = KEY_CTRL_P then
    begin
      ShowPluginPalette;
      Continue;
    end;
    Break;
  until False;

  ClearScreen;
  SetIsSplashScreen(prevSplash);
  if prevSplash = 0 then
  begin
    HalConsoleSetCursorVis(1);
    RenderAllLines;
  end;
end;

procedure ShowMemInfoScreen;
var
  prevSplash: Byte;
  lineBuf, freeBuf: string;
  memLines: array[0..5] of string;
begin
  prevSplash := GetIsSplashScreen;
  SetIsSplashScreen(1);
  HalConsoleSetCursorVis(0);

  lineBuf := '       Free Virtual Slots: ' +
             IntToStr(GMaxDocLines - GetTotalLines);
  freeBuf := '       Free Document Buffer: ' +
             IntToStr(HalStorageGetFreeKb) + ' KB';

  memLines[0] := '          SE - Extended Memory Map';
  memLines[1] := '';
  memLines[2] := lineBuf;
  memLines[3] := freeBuf;
  memLines[4] := '';
  memLines[5] := '          Press any key to continue';

  RenderCenteredTextBlock(memLines, 46);
  while HalKeyboardGetKey = 0 do ;
  SetIsSplashScreen(prevSplash);
  if prevSplash = 0 then
  begin
    HalConsoleSetCursorVis(1);
    RenderAllLines;
  end
  else
    HalConsoleSetCursorVis(0);
end;

procedure ShowConfigScreen;
var
  prevSplash: Byte;
  statusLine, geomVal, geomLine, ramVal, ramLine, linesVal, linesLine: string;
  tabLine, plugVal, plugLine: string;
  cfgLines: array[0..11] of string;
  k: Byte;
begin
  prevSplash := GetIsSplashScreen;
  SetIsSplashScreen(1);
  HalConsoleSetCursorVis(0);

  repeat
    if GConfig.config_loaded <> 0 then
      statusLine := '  Config Status: Loaded from SE.CFG'
    else
      statusLine := '  Config Status: Defaults';

    case GConfig.screen_mode of
      MODE_80X24: geomVal := '80x24';
      MODE_NATIVE: geomVal := 'Native';
    else
      geomVal := '120x40';
    end;
    geomLine := '  1. Screen Geometry  : ' + geomVal;

    case GConfig.ramdrive_mode of
      RAMDRV_MODE_OVERWRITE: ramVal := 'Overwrite';
      RAMDRV_MODE_HIBERNATE: ramVal := 'Hibernate';
      RAMDRV_MODE_DISABLED: ramVal := 'Disabled';
    else
      ramVal := 'Protected';
    end;
    ramLine := '  2. RAM Drive Mode   : ' + ramVal;

    if GConfig.lines_mode <> 0 then linesVal := '32K' else linesVal := '16K';
    linesLine := '  3. Max Doc Lines    : ' + linesVal;
    tabLine := '  4. Tab Width        : ' + IntToStr(GConfig.tab_width);

    plugLine := '  5. Plugin Manager   : Builtin';

    cfgLines[0] := '            SE - Configuration Manager            ';
    cfgLines[1] := '            --------------------------            ';
    cfgLines[2] := '';
    cfgLines[3] := statusLine;
    cfgLines[4] := '';
    cfgLines[5] := geomLine;
    cfgLines[6] := ramLine;
    cfgLines[7] := linesLine;
    cfgLines[8] := tabLine;
    cfgLines[9] := plugLine;
    cfgLines[10] := '';
    cfgLines[11] := '  [1-5]=Toggle Option  [S]=Save Config  [ESC]=Exit';

    RenderCenteredTextBlock(cfgLines, 54);

    k := HalKeyboardGetKey;
    if k = 0 then Continue;

    if (k = KEY_ESC) or (k = KEY_ENTER) or
       (k = Ord('q')) or (k = Ord('Q')) then
      Break
    else if k = Ord('1') then
    begin
      ClearScreen;
      case GConfig.screen_mode of
        MODE_80X24: GConfig.screen_mode := MODE_120X40;
        MODE_120X40: GConfig.screen_mode := MODE_NATIVE;
      else
        GConfig.screen_mode := MODE_80X24;
      end;
      EditorApplyWinch;
    end
    else if k = Ord('2') then
      GConfig.ramdrive_mode := (GConfig.ramdrive_mode + 1) mod 4
    else if k = Ord('3') then
      GConfig.lines_mode := (GConfig.lines_mode + 1) mod 2
    else if k = Ord('4') then
    begin
      if GConfig.tab_width = 8 then
        GConfig.tab_width := 4
      else
        GConfig.tab_width := 8;
    end
    else if k = Ord('5') then
    begin
      { Non-disableable on Linux native profile }
    end
    else if (k = Ord('s')) or (k = Ord('S')) then
      ConfigSave;
  until False;

  SetIsSplashScreen(prevSplash);
  if prevSplash = 0 then
  begin
    HalConsoleSetCursorVis(1);
    RenderAllLines;
  end
  else
    HalConsoleSetCursorVis(0);
end;

end.
