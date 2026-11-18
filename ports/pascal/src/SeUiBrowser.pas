unit SeUiBrowser;

{$mode objfpc}{$H+}

interface

uses
  SysUtils, SeConfig, SeBuffer;

var
  GBrowserTargetLine: Cardinal = 0;
  GBrowserPrefill: string = '';

function UiBrowserOpenDialog: string;
function UiBrowserSaveDialog: string;
function UiBrowserSaveDialogPrefill(const APrefill: string): string;
function UiBrowserInsertDialog: string;
function UiBrowserSaveBlockDialog: string;
function UiBrowserLoadPluginDialog: string;

implementation

uses
  SeHal, SeUiModal, SeUiRender;

const
  BROWSER_MODE_OPEN       = 0;
  BROWSER_MODE_SAVE       = 1;
  BROWSER_MODE_INSERT     = 2;
  BROWSER_MODE_SAVE_BLOCK = 3;
  BROWSER_MODE_LOAD_PLUGIN = 4;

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

procedure RenderBrowserPrompt(promptRow, leftPad, boxWidth, mode: Byte;
  const inputBuf: TBytes; inputPos: Cardinal; focusGrid: Boolean);
var
  promptLbl, boxStr, modeHint: string;
  scrollOff, i, idx, curVis: Cardinal;
  promptCol: Byte;
begin
  case mode of
    BROWSER_MODE_LOAD_PLUGIN: promptLbl := 'Load Plugin (.so):';
    BROWSER_MODE_SAVE:       promptLbl := 'Enter filename to save:';
    BROWSER_MODE_SAVE_BLOCK: promptLbl := 'Save block as filename:';
    BROWSER_MODE_INSERT:     promptLbl := 'Insert file at cursor:';
  else
    promptLbl := 'Enter filename to open:';
  end;

  scrollOff := 0;
  if inputPos >= boxWidth then
    scrollOff := inputPos - boxWidth + 1;

  boxStr := '';
  for i := 0 to boxWidth - 1 do
  begin
    idx := scrollOff + i;
    if idx < Cardinal(Length(inputBuf)) then
      boxStr := boxStr + Chr(inputBuf[idx])
    else
      boxStr := boxStr + ' ';
  end;

  if focusGrid then
    modeHint := ']  [TAB]=Edit Name  [Enter]=OK'
  else
    modeHint := ']  [TAB]=Select File';

  HalConsoleLocate(promptRow, 1);
  HalConsolePutc(Ord('~'));
  for i := 1 to leftPad do
    HalConsolePutc(32);
  HalConsoleSetAttr(ATTR_INVERSE);
  HalConsolePuts(promptLbl);
  HalConsoleSetAttr(ATTR_NORMAL);
  HalConsolePuts(' [');
  HalConsolePuts(boxStr);
  HalConsolePuts(modeHint);
  HalConsoleClearEol;

  if focusGrid then
    HalConsoleSetCursorVis(0)
  else
  begin
    curVis := inputPos - scrollOff;
    promptCol := Byte(leftPad + Length(promptLbl) + 4 + curVis);
    HalConsoleLocate(promptRow, promptCol);
    HalConsoleSetCursorVis(1);
  end;
end;

function UiBrowserWorkspace(mode: Byte): string;
var
  prevSplash, activeRows, activeCols, ow, k: Byte;
  availBox, boxWidth, ruleWidth, promptRow, curRow: Byte;
  numCols, colWidth, maxRows, gridRows, maxText: Cardinal;
  gridW, leftPad, totalPages, curPage, gridSel: Cardinal;
  titlePad, pageStart, pageFilesCount, actualGridRows, fileAreaRows: Cardinal;
  promptRows, bodyRows, topPad, gr, gc, idx, r, i: Cardinal;
  pageCapacity: Cardinal;
  filterSpec, title, doubleRule, singleRule, fname, trunc: string;
  fmtLbl, pageStr, entered, cleanPath: string;
  currentDir, modeNoun, dirDisp: string;
  maxDirLen: Integer;
  files: TStringArray;
  inputBuf: TBytes;
  inputPos, targetLine: Cardinal;
  focusGrid, needFullRender, needPromptRender, isSave: Boolean;
begin
  GBrowserTargetLine := 0;
  prevSplash := GetIsSplashScreen;
  SetIsSplashScreen(1);

  currentDir := GetCurrentDir;
  if mode = BROWSER_MODE_LOAD_PLUGIN then
    filterSpec := '*.so'
  else
    filterSpec := '*.*';
  files := ScanFilteredFiles(currentDir, filterSpec);

  SetLength(inputBuf, 0);
  inputPos := 0;

  if mode = BROWSER_MODE_SAVE then
  begin
    if GBrowserPrefill <> '' then
    begin
      fname := GBrowserPrefill;
      GBrowserPrefill := '';
      SetLength(inputBuf, Length(fname));
      if Length(fname) > 0 then
        Move(fname[1], inputBuf[0], Length(fname));
      inputPos := Length(inputBuf);
    end
    else if GCurrentFilename <> '' then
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
  promptRow := 20;
  leftPad := 2;
  boxWidth := 20;

  repeat
    case mode of
      BROWSER_MODE_LOAD_PLUGIN: modeNoun := 'LOAD PLUGIN';
      BROWSER_MODE_SAVE:       modeNoun := 'SAVE FILE';
      BROWSER_MODE_SAVE_BLOCK: modeNoun := 'SAVE BLOCK';
      BROWSER_MODE_INSERT:     modeNoun := 'INSERT FILE';
    else
      modeNoun := 'OPEN FILE';
    end;

    HalConsoleGetSize(activeRows, activeCols);
    if activeCols > 2 then
      ruleWidth := Byte(activeCols - 2)
    else
      ruleWidth := 78;
    if ruleWidth < 78 then
      ruleWidth := 78;

    if activeCols < 100 then
    begin
      numCols := 5;
      colWidth := 15;
    end
    else if activeCols < 120 then
    begin
      numCols := 5;
      colWidth := (ruleWidth - 2) div 5;
    end
    else if activeCols < 160 then
    begin
      numCols := 7;
      colWidth := (ruleWidth - 2) div 7;
      if colWidth < 16 then colWidth := 16;
    end
    else
    begin
      numCols := (ruleWidth - 2) div 20;
      if numCols > 10 then numCols := 10;
      if numCols < 5 then numCols := 5;
      colWidth := (ruleWidth - 2) div numCols;
    end;

    gridW := numCols * colWidth;
    if ruleWidth > gridW then
      leftPad := (ruleWidth - gridW) div 2
    else
      leftPad := 2;
    if leftPad < 2 then leftPad := 2;

    if activeRows > 26 then
      maxRows := activeRows - 12
    else
      maxRows := 12;
    if (activeRows >= 40) and (maxRows < 28) then
      maxRows := 28;
    gridRows := maxRows;
    pageCapacity := numCols * gridRows;

    doubleRule := StringOfChar('=', ruleWidth);
    singleRule := StringOfChar('-', ruleWidth);

    maxDirLen := Integer(ruleWidth) - Length(modeNoun) - 16;
    if maxDirLen < 10 then
      maxDirLen := 10;
    if Length(currentDir) > Cardinal(maxDirLen) then
      dirDisp := '...' + Copy(currentDir,
        Length(currentDir) - (maxDirLen - 3) + 1, maxDirLen - 3)
    else
      dirDisp := currentDir;

    title := modeNoun + ' (DIRECTORY - ' + dirDisp + ')';
    if Length(title) > ruleWidth - 4 then
      title := Copy(title, 1, ruleWidth - 8) + '...)';

    if activeCols > Length(title) + 2 then
      titlePad := ((activeCols - Length(title)) div 2) - 1
    else
      titlePad := 1;
    if titlePad < 1 then titlePad := 1;

    if Length(files) = 0 then
      totalPages := 1
    else
      totalPages := (Length(files) + pageCapacity - 1) div pageCapacity;

    if curPage >= totalPages then
      curPage := totalPages - 1;

    pageStart := curPage * pageCapacity;
    if Cardinal(Length(files)) > pageStart then
    begin
      pageFilesCount := Cardinal(Length(files)) - pageStart;
      if pageFilesCount > pageCapacity then
        pageFilesCount := pageCapacity;
    end
    else
      pageFilesCount := 0;

    if pageFilesCount > 0 then
      actualGridRows := (pageFilesCount + numCols - 1) div numCols
    else
      actualGridRows := 0;

    if pageFilesCount = 0 then
      fileAreaRows := 2
    else
      fileAreaRows := actualGridRows + 1;

    isSave := (mode = BROWSER_MODE_SAVE) or (mode = BROWSER_MODE_SAVE_BLOCK);
    promptRows := 3;
    if totalPages >= 2 then Inc(promptRows);
    if isSave then Inc(promptRows);

    bodyRows := fileAreaRows + promptRows;
    if activeRows > 4 + bodyRows then
      topPad := (activeRows - 4 - bodyRows) div 2
    else
      topPad := 0;

    if needFullRender then
    begin
      for r := 1 to activeRows - 1 do
      begin
        HalConsoleLocate(Byte(r), 1);
        HalConsolePutc(Ord('~'));
        HalConsoleClearEol;
      end;

      for r := 1 to topPad do
      begin
        HalConsoleLocate(Byte(r), 1);
        HalConsolePutc(Ord('~'));
        HalConsoleClearEol;
      end;

      curRow := Byte(topPad + 1);

      HalConsoleLocate(curRow, 1);
      HalConsolePutc(Ord('~'));
      HalConsolePuts(doubleRule);
      HalConsoleClearEol;

      Inc(curRow);
      HalConsoleLocate(curRow, 1);
      HalConsolePutc(Ord('~'));
      for i := 1 to titlePad do HalConsolePutc(32);
      HalConsoleSetAttr(ATTR_BOLD);
      HalConsolePuts(title);
      HalConsoleSetAttr(ATTR_NORMAL);
      HalConsoleClearEol;

      Inc(curRow);
      HalConsoleLocate(curRow, 1);
      HalConsolePutc(Ord('~'));
      HalConsolePuts(doubleRule);
      HalConsoleClearEol;

      maxText := colWidth - 2;
      if maxText < 1 then maxText := 1;

      if pageFilesCount = 0 then
      begin
        Inc(curRow);
        HalConsoleLocate(curRow, 1);
        HalConsolePutc(Ord('~'));
        for i := 1 to leftPad do HalConsolePutc(32);
        HalConsolePuts('(No matching files found)');
        HalConsoleClearEol;
      end
      else
      begin
        for gr := 0 to actualGridRows - 1 do
        begin
          Inc(curRow);
          HalConsoleLocate(curRow, 1);
          HalConsolePutc(Ord('~'));
          for i := 1 to leftPad do HalConsolePutc(32);
          for gc := 0 to numCols - 1 do
          begin
            idx := pageStart + gr * numCols + gc;
            if idx < Cardinal(Length(files)) then
            begin
              fname := files[idx];
              if Cardinal(Length(fname)) > maxText then
              begin
                if (Length(fname) > 0) and (fname[Length(fname)] = '/') then
                  trunc := Copy(fname, 1, maxText - 1) + '/'
                else
                  trunc := Copy(fname, 1, maxText);
              end
              else
                trunc := fname;

              if focusGrid and (idx = gridSel) then
                HalConsoleSetAttr(ATTR_INVERSE);

              HalConsolePuts(trunc);
              if Cardinal(Length(trunc)) < maxText then
                for i := 1 to maxText - Cardinal(Length(trunc)) do
                  HalConsolePutc(32);

              if focusGrid and (idx = gridSel) then
                HalConsoleSetAttr(ATTR_NORMAL);

              HalConsolePuts('  ');
            end;
          end;
          HalConsoleClearEol;
        end;
      end;

      Inc(curRow);
      HalConsoleLocate(curRow, 1);
      HalConsolePutc(Ord('~'));
      HalConsoleClearEol;

      Inc(curRow);
      HalConsoleLocate(curRow, 1);
      HalConsolePutc(Ord('~'));
      HalConsolePuts(singleRule);
      HalConsoleClearEol;

      if totalPages > 1 then
      begin
        Inc(curRow);
        HalConsoleLocate(curRow, 1);
        HalConsolePutc(Ord('~'));
        for i := 1 to leftPad do HalConsolePutc(32);
        pageStr := '[Page ' + IntToStr(curPage + 1) + '/' +
                   IntToStr(totalPages) + ']  <PgUp>/<PgDn>=Page';
        HalConsolePuts(pageStr);
        HalConsoleClearEol;
      end;

      if isSave then
      begin
        if GFileFormat = FMT_LINUX then
          fmtLbl := 'Linux'
        else
          fmtLbl := 'CP/M';
        Inc(curRow);
        HalConsoleLocate(curRow, 1);
        HalConsolePutc(Ord('~'));
        for i := 1 to leftPad do HalConsolePutc(32);
        HalConsolePuts('Format: [' + fmtLbl + ']   [^F]=Toggle Format');
        HalConsoleClearEol;
      end;

      Inc(curRow);
      HalConsoleLocate(curRow, 1);
      HalConsolePutc(Ord('~'));
      for i := 1 to leftPad do HalConsolePutc(32);
      HalConsolePuts('[ESC]=Cancel  Enter [path/][pattern] to list ' +
                     '(e.g. src/, *.c, *.txt)');
      HalConsoleClearEol;

      Inc(curRow);
      promptRow := curRow;

      if activeCols > Byte(leftPad + 27 + 32) then
        availBox := activeCols - Byte(leftPad + 27 + 32)
      else
        availBox := 0;
      if availBox > 45 then boxWidth := 45
      else if availBox < 20 then boxWidth := 20
      else boxWidth := availBox;

      for r := promptRow + 1 to activeRows - 1 do
      begin
        HalConsoleLocate(Byte(r), 1);
        HalConsolePutc(Ord('~'));
        HalConsoleClearEol;
      end;

      RenderStatusBar;
      needFullRender := False;
      needPromptRender := True;
    end;

    if needPromptRender then
    begin
      RenderBrowserPrompt(promptRow, leftPad, boxWidth, mode, inputBuf,
        inputPos, focusGrid);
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
        gridSel := curPage * pageCapacity;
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
        gridSel := curPage * pageCapacity;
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
        curPage := gridSel div pageCapacity;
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
        curPage := gridSel div pageCapacity;
        fname := files[gridSel];
        SetLength(inputBuf, Length(fname));
        if Length(fname) > 0 then
          Move(fname[1], inputBuf[0], Length(fname));
        inputPos := Length(inputBuf);
        needFullRender := True;
      end
      else if k = KEY_UP then
      begin
        if gridSel >= numCols then Dec(gridSel, numCols);
        curPage := gridSel div pageCapacity;
        fname := files[gridSel];
        SetLength(inputBuf, Length(fname));
        if Length(fname) > 0 then
          Move(fname[1], inputBuf[0], Length(fname));
        inputPos := Length(inputBuf);
        needFullRender := True;
      end
      else if k = KEY_DOWN then
      begin
        if gridSel + numCols < Cardinal(Length(files)) then
          Inc(gridSel, numCols);
        curPage := gridSel div pageCapacity;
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
        cleanPath := entered;
        if (cleanPath = '..') or (cleanPath = '../') then
          cleanPath := '..'
        else if (Length(cleanPath) > 1) and
                (cleanPath[Length(cleanPath)] = '/') then
          cleanPath := Copy(cleanPath, 1, Length(cleanPath) - 1);

        if SetCurrentDir(cleanPath) then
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

      SplitFilenameAndLine(entered, cleanPath, targetLine);
      GBrowserTargetLine := targetLine;

      if (mode = BROWSER_MODE_OPEN) or (mode = BROWSER_MODE_INSERT) or
         (mode = BROWSER_MODE_LOAD_PLUGIN) then
      begin
        if HalStorageFileExists(cleanPath) = 0 then
        begin
          ModalFileNotFound(cleanPath);
          needFullRender := True;
          Continue;
        end;
        entered := cleanPath;
      end
      else if (mode = BROWSER_MODE_SAVE) or
              (mode = BROWSER_MODE_SAVE_BLOCK) then
      begin
        if (ExtractFileDir(entered) = '') and
           (GCurrentFilename <> '') and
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

function UiBrowserSaveDialogPrefill(const APrefill: string): string;
begin
  GBrowserPrefill := APrefill;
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

function UiBrowserLoadPluginDialog: string;
begin
  Result := UiBrowserWorkspace(BROWSER_MODE_LOAD_PLUGIN);
end;

end.
