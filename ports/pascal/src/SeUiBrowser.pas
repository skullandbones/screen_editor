unit SeUiBrowser;

{$mode objfpc}{$H+}

interface

uses
  SysUtils, SeConfig, SeBuffer;

var
  GBrowserTargetLine: Cardinal = 0;

function UiBrowserOpenDialog: string;
function UiBrowserSaveDialog: string;
function UiBrowserInsertDialog: string;
function UiBrowserSaveBlockDialog: string;

implementation

uses
  SeHal, SeUiModal, SeUiRender;

const
  BROWSER_MODE_OPEN       = 0;
  BROWSER_MODE_SAVE       = 1;
  BROWSER_MODE_INSERT     = 2;
  BROWSER_MODE_SAVE_BLOCK = 3;

  GRID_WIDTH        = 78;
  GRID_COLS         = 5;
  GRID_CELL_W       = 14;
  GRID_ROWS         = 12;
  PAGE_ITEMS        = GRID_COLS * GRID_ROWS;
  INPUT_FIELD_MAX   = 20;
  MAX_BROWSER_FILES = 256;

function MatchWildcard(const APattern, AText: string): Boolean;
var
  pi, ti, starP, starT: Cardinal;
  pLen, tLen: Cardinal;
  cP, cT: Char;
begin
  pLen := Length(APattern);
  tLen := Length(AText);
  pi := 1;
  ti := 1;
  starP := 0;
  starT := 0;

  while ti <= tLen do
  begin
    if pi <= pLen then
    begin
      cP := UpCase(APattern[pi]);
      cT := UpCase(AText[ti]);
      if (cP = '?') or (cP = cT) then
      begin
        Inc(pi);
        Inc(ti);
        Continue;
      end
      else if cP = '*' then
      begin
        starP := pi;
        Inc(pi);
        starT := ti;
        Continue;
      end;
    end;

    if starP > 0 then
    begin
      pi := starP + 1;
      Inc(starT);
      ti := starT;
    end
    else
      Exit(False);
  end;

  while (pi <= pLen) and (APattern[pi] = '*') do
    Inc(pi);

  Result := (pi > pLen);
end;

function IsFilterSpec(const AInput: string): Boolean;
var
  i, len: Cardinal;
  allDigits: Boolean;
begin
  len := Length(AInput);
  if len = 0 then
    Exit(False);

  if (Pos('*', AInput) > 0) or (Pos('?', AInput) > 0) then
    Exit(True);

  if (len = 2) and (AInput[2] = ':') then
    Exit(True);

  if (len >= 2) and (len <= 3) and (AInput[len] = ':') then
  begin
    allDigits := True;
    for i := 1 to len - 1 do
      if not (AInput[i] in ['0'..'9']) then
      begin
        allDigits := False;
        Break;
      end;
    if allDigits then
      Exit(True);
  end;

  Result := False;
end;

procedure SplitFilenameAndLine(const inputStr: string; var outPath: string;
  var outLine: Cardinal);
var
  i, colonIdx: Integer;
  linePart: string;
  code: Integer;
  val: LongInt;
begin
  outPath := inputStr;
  outLine := 0;
  colonIdx := 0;
  for i := Length(inputStr) downto 1 do
  begin
    if inputStr[i] = ':' then
    begin
      colonIdx := i;
      Break;
    end;
  end;

  if colonIdx > 1 then
  begin
    linePart := Copy(inputStr, colonIdx + 1, Length(inputStr) - colonIdx);
    if Length(linePart) > 0 then
    begin
      System.Val(linePart, val, code);
      if (code = 0) and (val > 0) then
      begin
        outPath := Copy(inputStr, 1, colonIdx - 1);
        outLine := Cardinal(val);
      end;
    end;
  end;
end;

function ScanFilteredFiles(const ADir, AFilter: string): TStringArray;
var
  rawList: TStringArray;
  pat: string;
  colonPos: Integer;
  i, count: Cardinal;
begin
  rawList := HalStorageListDir(ADir, MAX_BROWSER_FILES);
  pat := AFilter;
  repeat
    colonPos := Pos(':', pat);
    if colonPos > 0 then
      pat := Copy(pat, colonPos + 1, Length(pat) - colonPos)
    else
      Break;
  until False;

  if (pat = '') or (pat = '*.*') or (pat = '*') then
    Exit(rawList);

  count := 0;
  SetLength(Result, 0);
  for i := 0 to Length(rawList) - 1 do
  begin
    if (rawList[i] = '../') or
       ((Length(rawList[i]) > 0) and
        (rawList[i][Length(rawList[i])] = '/')) or
       MatchWildcard(pat, rawList[i]) then
    begin
      Inc(count);
      SetLength(Result, count);
      Result[count - 1] := rawList[i];
    end;
  end;
end;

procedure RenderBrowserPrompt(promptRow: Byte; leftPad: Cardinal;
  mode: Byte; const inputBuf: TBytes; inputPos: Cardinal;
  focusGrid: Boolean);
var
  promptLbl, promptLine: string;
  scrollOff, i, idx, curVis: Cardinal;
  promptCol: Byte;
begin
  case mode of
    BROWSER_MODE_SAVE:       promptLbl := '  Enter filename to save: [';
    BROWSER_MODE_SAVE_BLOCK: promptLbl := '  Save block as filename: [';
    BROWSER_MODE_INSERT:     promptLbl := '  Insert file at cursor:  [';
  else
    promptLbl := '  Enter filename to open: [';
  end;

  promptLine := promptLbl;
  scrollOff := 0;
  if inputPos >= INPUT_FIELD_MAX then
    scrollOff := inputPos - INPUT_FIELD_MAX + 1;

  for i := 0 to INPUT_FIELD_MAX - 1 do
  begin
    idx := scrollOff + i;
    if idx < Cardinal(Length(inputBuf)) then
      promptLine := promptLine + Chr(inputBuf[idx])
    else
      promptLine := promptLine + ' ';
  end;
  promptLine := promptLine + ']';

  if focusGrid then
    promptLine := promptLine + '  [TAB]=Edit Name  [Enter]=OK'
  else
    promptLine := promptLine + '  [TAB]=Select File';

  HalConsoleLocate(promptRow, 1);
  HalConsolePutc(Ord('~'));
  for i := 1 to leftPad do
    HalConsolePutc(32);
  HalConsolePuts(promptLine);
  HalConsoleClearEol;

  if focusGrid then
    HalConsoleSetCursorVis(0)
  else
  begin
    curVis := inputPos - scrollOff;
    promptCol := Byte(2 + leftPad + Length(promptLbl) + curVis);
    HalConsoleLocate(promptRow, promptCol);
    HalConsoleSetCursorVis(1);
  end;
end;

function UiBrowserWorkspace(mode: Byte): string;
var
  prevSplash, activeRows, activeCols, topRow, ow, k: Byte;
  availRows, blockH, leftPad, totalPages, curPage, gridSel: Cardinal;
  titlePad, pageStart, gr, gc, idx, r, i: Cardinal;
  filterSpec, title, doubleRule, singleRule, fname, trunc: string;
  fmtLbl, guide, pageStr, entered, cleanPath: string;
  currentDir, modeNoun, dirDisp: string;
  maxDirLen: Integer;
  files: TStringArray;
  inputBuf: TBytes;
  inputPos, targetLine: Cardinal;
  curRow, promptRow: Byte;
  focusGrid, needFullRender, needPromptRender: Boolean;
begin
  GBrowserTargetLine := 0;
  prevSplash := GetIsSplashScreen;
  SetIsSplashScreen(1);

  currentDir := GetCurrentDir;
  filterSpec := '*.*';
  files := ScanFilteredFiles(currentDir, filterSpec);

  SetLength(inputBuf, 0);
  inputPos := 0;

  if mode = BROWSER_MODE_SAVE then
  begin
    if GCurrentFilename <> '' then
    begin
      fname := ExtractFileName(GCurrentFilename);
      SetLength(inputBuf, Length(fname));
      if Length(fname) > 0 then
        Move(fname[1], inputBuf[0], Length(fname));
      inputPos := Length(inputBuf);
    end;
  end;

  curPage := 0;
  gridSel := 0;
  focusGrid := False;
  needFullRender := True;
  needPromptRender := True;

  doubleRule := StringOfChar('=', GRID_WIDTH);
  singleRule := StringOfChar('-', GRID_WIDTH);

  repeat
    case mode of
      BROWSER_MODE_SAVE:       modeNoun := 'SAVE FILE';
      BROWSER_MODE_SAVE_BLOCK: modeNoun := 'SAVE BLOCK';
      BROWSER_MODE_INSERT:     modeNoun := 'INSERT FILE';
    else
      modeNoun := 'OPEN FILE';
    end;

    maxDirLen := GRID_WIDTH - Length(modeNoun) - 16;
    if maxDirLen < 10 then
      maxDirLen := 10;
    if Length(currentDir) > Cardinal(maxDirLen) then
      dirDisp := '...' + Copy(currentDir,
        Length(currentDir) - (maxDirLen - 3) + 1, maxDirLen - 3)
    else
      dirDisp := currentDir;

    title := modeNoun + ' (DIRECTORY - ' + dirDisp + ')';

    if Length(files) = 0 then
      totalPages := 1
    else
      totalPages := (Length(files) + PAGE_ITEMS - 1) div PAGE_ITEMS;

    if curPage >= totalPages then
      curPage := totalPages - 1;

    HalConsoleGetSize(activeRows, activeCols);
    availRows := activeRows - 1;
    blockH := 22;
    if availRows > blockH then
      topRow := Byte(((availRows - blockH) div 2) + 1)
    else
      topRow := 1;

    if activeCols > 80 then
      leftPad := (activeCols - 80) div 2
    else
      leftPad := 0;

    if needFullRender then
    begin
      for r := 1 to activeRows - 1 do
      begin
        HalConsoleLocate(Byte(r), 1);
        HalConsolePutc(Ord('~'));
        HalConsoleClearEol;
      end;

      curRow := topRow;
      HalConsoleLocate(curRow, 1);
      HalConsolePutc(Ord('~'));
      for i := 1 to leftPad do HalConsolePutc(32);
      HalConsolePuts(doubleRule);

      Inc(curRow);
      HalConsoleLocate(curRow, 1);
      HalConsolePutc(Ord('~'));
      if Length(title) < GRID_WIDTH then
        titlePad := (GRID_WIDTH - Length(title)) div 2
      else
        titlePad := 0;
      for i := 1 to leftPad + titlePad do HalConsolePutc(32);
      HalConsoleSetAttr(ATTR_BOLD);
      HalConsolePuts(title);
      HalConsoleSetAttr(ATTR_NORMAL);

      Inc(curRow);
      HalConsoleLocate(curRow, 1);
      HalConsolePutc(Ord('~'));
      for i := 1 to leftPad do HalConsolePutc(32);
      HalConsolePuts(doubleRule);

      if Length(files) = 0 then
      begin
        Inc(curRow);
        HalConsoleLocate(curRow, 1);
        HalConsolePutc(Ord('~'));
        for i := 1 to leftPad do HalConsolePutc(32);
        HalConsolePuts('  (No matching files found)');
        for gr := 1 to GRID_ROWS - 1 do
          Inc(curRow);
      end
      else
      begin
        pageStart := curPage * PAGE_ITEMS;
        for gr := 0 to GRID_ROWS - 1 do
        begin
          Inc(curRow);
          HalConsoleLocate(curRow, 1);
          HalConsolePutc(Ord('~'));
          for i := 1 to leftPad do HalConsolePutc(32);
          HalConsolePuts('  ');
          for gc := 0 to GRID_COLS - 1 do
          begin
            idx := pageStart + gr * GRID_COLS + gc;
            if idx < Cardinal(Length(files)) then
            begin
              if focusGrid and (idx = gridSel) then
                HalConsoleSetAttr(ATTR_INVERSE);
              fname := files[idx];
              if Length(fname) > GRID_CELL_W then
                trunc := Copy(fname, 1, GRID_CELL_W)
              else
                trunc := fname;
              HalConsolePuts(Format('%-14.14s', [trunc]));
              if focusGrid and (idx = gridSel) then
                HalConsoleSetAttr(ATTR_NORMAL);
            end;
          end;
        end;
      end;

      Inc(curRow);
      HalConsoleLocate(curRow, 1);
      HalConsolePutc(Ord('~'));
      for i := 1 to leftPad do HalConsolePutc(32);
      HalConsolePuts(singleRule);

      if totalPages > 1 then
      begin
        Inc(curRow);
        HalConsoleLocate(curRow, 1);
        HalConsolePutc(Ord('~'));
        for i := 1 to leftPad do HalConsolePutc(32);
        pageStr := '  [Page ' + IntToStr(curPage + 1) + '/' +
                   IntToStr(totalPages) + ']  <PgUp>/<PgDn>=Page';
        HalConsolePuts(pageStr);
      end;

      if (mode = BROWSER_MODE_SAVE) or
         (mode = BROWSER_MODE_SAVE_BLOCK) then
      begin
        if GFileFormat = FMT_LINUX then
          fmtLbl := 'Linux'
        else
          fmtLbl := 'CP/M';
        Inc(curRow);
        HalConsoleLocate(curRow, 1);
        HalConsolePutc(Ord('~'));
        for i := 1 to leftPad do HalConsolePutc(32);
        HalConsolePuts('  Format: [' + fmtLbl + ']   [^F]=Toggle Format');
      end;

      Inc(curRow);
      HalConsoleLocate(curRow, 1);
      HalConsolePutc(Ord('~'));
      for i := 1 to leftPad do HalConsolePutc(32);
      HalConsolePuts('  [ESC]=Cancel  Enter [path/][pattern] to list ' +
                     '(e.g. src/, *.c, *.txt)');

      Inc(curRow);
      promptRow := curRow;

      RenderStatusBar;
      needFullRender := False;
      needPromptRender := True;
    end;

    if needPromptRender then
    begin
      RenderBrowserPrompt(promptRow, leftPad, mode, inputBuf, inputPos,
        focusGrid);
      needPromptRender := False;
    end;

    k := HalKeyboardGetKey;
    if k = 0 then Continue;

    if k = KEY_ESC then
    begin
      SetIsSplashScreen(prevSplash);
      HalConsoleSetCursorVis(1);
      Exit('');
    end;

    if ((mode = BROWSER_MODE_SAVE) or (mode = BROWSER_MODE_SAVE_BLOCK)) and
       (k = KEY_CTRL_F) then
    begin
      if GFileFormat = FMT_CPM then
        GFileFormat := FMT_LINUX
      else
        GFileFormat := FMT_CPM;
      needFullRender := True;
      Continue;
    end;

    if (k = KEY_PGUP) or (k = KEY_CTRL_U) then
    begin
      if curPage > 0 then
      begin
        Dec(curPage);
        gridSel := curPage * PAGE_ITEMS;
        if focusGrid and (gridSel < Cardinal(Length(files))) then
        begin
          fname := files[gridSel];
          SetLength(inputBuf, Length(fname));
          if Length(fname) > 0 then
            Move(fname[1], inputBuf[0], Length(fname));
          inputPos := Length(inputBuf);
        end;
        needFullRender := True;
      end;
      Continue;
    end;

    if (k = KEY_PGDN) or (k = KEY_CTRL_V) then
    begin
      if curPage + 1 < totalPages then
      begin
        Inc(curPage);
        gridSel := curPage * PAGE_ITEMS;
        if focusGrid and (gridSel < Cardinal(Length(files))) then
        begin
          fname := files[gridSel];
          SetLength(inputBuf, Length(fname));
          if Length(fname) > 0 then
            Move(fname[1], inputBuf[0], Length(fname));
          inputPos := Length(inputBuf);
        end;
        needFullRender := True;
      end;
      Continue;
    end;

    if k = KEY_TAB then
    begin
      if Length(files) > 0 then
      begin
        focusGrid := not focusGrid;
        if focusGrid then
        begin
          if gridSel >= Cardinal(Length(files)) then
            gridSel := 0;
          fname := files[gridSel];
          SetLength(inputBuf, Length(fname));
          if Length(fname) > 0 then
            Move(fname[1], inputBuf[0], Length(fname));
          inputPos := Length(inputBuf);
        end;
        needFullRender := True;
      end;
      Continue;
    end;

    if focusGrid then
    begin
      if k = KEY_LEFT then
      begin
        if gridSel > 0 then Dec(gridSel);
        curPage := gridSel div PAGE_ITEMS;
        fname := files[gridSel];
        SetLength(inputBuf, Length(fname));
        if Length(fname) > 0 then
          Move(fname[1], inputBuf[0], Length(fname));
        inputPos := Length(inputBuf);
        needFullRender := True;
      end
      else if k = KEY_RIGHT then
      begin
        if gridSel + 1 < Cardinal(Length(files)) then Inc(gridSel);
        curPage := gridSel div PAGE_ITEMS;
        fname := files[gridSel];
        SetLength(inputBuf, Length(fname));
        if Length(fname) > 0 then
          Move(fname[1], inputBuf[0], Length(fname));
        inputPos := Length(inputBuf);
        needFullRender := True;
      end
      else if k = KEY_UP then
      begin
        if gridSel >= GRID_COLS then Dec(gridSel, GRID_COLS);
        curPage := gridSel div PAGE_ITEMS;
        fname := files[gridSel];
        SetLength(inputBuf, Length(fname));
        if Length(fname) > 0 then
          Move(fname[1], inputBuf[0], Length(fname));
        inputPos := Length(inputBuf);
        needFullRender := True;
      end
      else if k = KEY_DOWN then
      begin
        if gridSel + GRID_COLS < Cardinal(Length(files)) then
          Inc(gridSel, GRID_COLS);
        curPage := gridSel div PAGE_ITEMS;
        fname := files[gridSel];
        SetLength(inputBuf, Length(fname));
        if Length(fname) > 0 then
          Move(fname[1], inputBuf[0], Length(fname));
        inputPos := Length(inputBuf);
        needFullRender := True;
      end
      else if k = KEY_ENTER then
      begin
        fname := files[gridSel];
        GBrowserTargetLine := 0;
        if (fname = '../') or
           ((Length(fname) > 0) and (fname[Length(fname)] = '/')) then
        begin
          if SetCurrentDir(fname) then
          begin
            currentDir := GetCurrentDir;
            files := ScanFilteredFiles(currentDir, filterSpec);
            curPage := 0;
            gridSel := 0;
            if Length(files) > 0 then
            begin
              fname := files[0];
              SetLength(inputBuf, Length(fname));
              if Length(fname) > 0 then
                Move(fname[1], inputBuf[0], Length(fname));
              inputPos := Length(inputBuf);
            end
            else
            begin
              SetLength(inputBuf, 0);
              inputPos := 0;
            end;
            needFullRender := True;
            Continue;
          end;
        end;
        if (mode = BROWSER_MODE_SAVE) or
           (mode = BROWSER_MODE_SAVE_BLOCK) then
        begin
          if HalStorageFileExists(fname) <> 0 then
          begin
            ow := ModalConfirmOverwrite;
            if ow <> MODAL_RES_YES then
            begin
              needFullRender := True;
              Continue;
            end;
          end;
        end;
        SetIsSplashScreen(prevSplash);
        HalConsoleSetCursorVis(1);
        Exit(fname);
      end
      else if (k >= $20) and (k <= $7E) then
      begin
        focusGrid := False;
        if Cardinal(Length(inputBuf)) + 1 < MAX_FILENAME_LEN then
        begin
          Insert(k, inputBuf, inputPos);
          Inc(inputPos);
        end;
        needFullRender := True;
      end;
      Continue;
    end;

    if k = KEY_ENTER then
    begin
      if Length(inputBuf) = 0 then Continue;
      SetLength(entered, Length(inputBuf));
      Move(inputBuf[0], entered[1], Length(inputBuf));

      if (entered = '..') or (entered = '../') or
         ((Length(entered) > 0) and (entered[Length(entered)] = '/')) or
         DirectoryExists(entered) then
      begin
        if SetCurrentDir(entered) then
        begin
          currentDir := GetCurrentDir;
          files := ScanFilteredFiles(currentDir, filterSpec);
          curPage := 0;
          gridSel := 0;
          SetLength(inputBuf, 0);
          inputPos := 0;
          needFullRender := True;
          Continue;
        end;
      end;

      if IsFilterSpec(entered) then
      begin
        filterSpec := entered;
        files := ScanFilteredFiles(currentDir, filterSpec);
        curPage := 0;
        gridSel := 0;
        SetLength(inputBuf, 0);
        inputPos := 0;
        needFullRender := True;
        Continue;
      end;
      if (mode = BROWSER_MODE_OPEN) or (mode = BROWSER_MODE_INSERT) then
      begin
        cleanPath := entered;
        targetLine := 0;
        if mode = BROWSER_MODE_OPEN then
          SplitFilenameAndLine(entered, cleanPath, targetLine);

        if HalStorageFileExists(cleanPath) = 0 then
        begin
          ModalFileNotFound(entered);
          needFullRender := True;
          Continue;
        end;

        GBrowserTargetLine := targetLine;
        SetIsSplashScreen(prevSplash);
        HalConsoleSetCursorVis(1);
        Exit(cleanPath);
      end
      else if (mode = BROWSER_MODE_SAVE) or
              (mode = BROWSER_MODE_SAVE_BLOCK) then
      begin
        if (Pos('/', entered) = 0) and (GCurrentFilename <> '') and
           (ExtractFileDir(GCurrentFilename) <> '') then
        begin
          if FileExists(IncludeTrailingPathDelimiter(
               ExtractFileDir(GCurrentFilename)) + entered) then
            entered := IncludeTrailingPathDelimiter(
               ExtractFileDir(GCurrentFilename)) + entered;
        end;

        if HalStorageFileExists(entered) <> 0 then
        begin
          ow := ModalConfirmOverwrite;
          if ow <> MODAL_RES_YES then
          begin
            needFullRender := True;
            Continue;
          end;
        end;
      end;
      SetIsSplashScreen(prevSplash);
      HalConsoleSetCursorVis(1);
      Exit(entered);
    end;

    if k = KEY_LEFT then
    begin
      if inputPos > 0 then Dec(inputPos);
      needPromptRender := True;
    end
    else if k = KEY_RIGHT then
    begin
      if inputPos < Cardinal(Length(inputBuf)) then Inc(inputPos);
      needPromptRender := True;
    end
    else if (k = KEY_HOME) or (k = KEY_CTRL_A) then
    begin
      inputPos := 0;
      needPromptRender := True;
    end
    else if (k = KEY_END) or (k = KEY_CTRL_E) then
    begin
      inputPos := Length(inputBuf);
      needPromptRender := True;
    end
    else if (k = KEY_UP) or (k = KEY_DOWN) then
    begin
      if Length(files) > 0 then
      begin
        focusGrid := True;
        needFullRender := True;
      end;
    end
    else if (k = KEY_BS) or (k = KEY_BS_ALT) then
    begin
      if inputPos > 0 then
      begin
        Delete(inputBuf, inputPos - 1, 1);
        Dec(inputPos);
        needPromptRender := True;
      end;
    end
    else if (k = KEY_DEL) or (k = KEY_CTRL_D) then
    begin
      if inputPos < Cardinal(Length(inputBuf)) then
      begin
        Delete(inputBuf, inputPos, 1);
        needPromptRender := True;
      end;
    end
    else if (k >= $20) and (k <= $7E) then
    begin
      if Cardinal(Length(inputBuf)) + 1 < MAX_FILENAME_LEN then
      begin
        Insert(k, inputBuf, inputPos);
        Inc(inputPos);
        needPromptRender := True;
      end;
    end;
  until False;
end;

function UiBrowserOpenDialog: string;
begin
  Result := UiBrowserWorkspace(BROWSER_MODE_OPEN);
end;

function UiBrowserSaveDialog: string;
begin
  Result := UiBrowserWorkspace(BROWSER_MODE_SAVE);
end;

function UiBrowserInsertDialog: string;
begin
  Result := UiBrowserWorkspace(BROWSER_MODE_INSERT);
end;

function UiBrowserSaveBlockDialog: string;
begin
  Result := UiBrowserWorkspace(BROWSER_MODE_SAVE_BLOCK);
end;

end.
