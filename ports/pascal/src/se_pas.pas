program se_pas;

{$mode objfpc}{$H+}

uses
  SysUtils,
  Classes,
  SeConfig,
  SeBuffer,
  SeHal,
  SeBlock,
  SeFileIo,
  SeSearch,
  SeBeautify,
  SePluginMgr,
  SeUiRender,
  SeUiModal,
  SeUiBrowser,
  SeEditor;

procedure PrintUsage(const AProg: string);
begin
  WriteLn('SE.COM (' + SE_VERSION_STR +
          ') - Screen Editor (Linux Native Profile)');
  WriteLn('Usage: ' + AProg + ' [options] [filename[:line]]');
  WriteLn('Options:');
  WriteLn('  -l <line>         Jump to specified line number');
  WriteLn('  --config <file>   Load configuration from specified file');
  WriteLn('  --help, -h        Display this help message');
end;

procedure ParseFilenameAndLine(const arg: string; var outPath: string;
  var outLine: Cardinal);
var
  colonPos, idx: Integer;
  lineStr, basePart: string;
  code: Integer;
  parsedVal: LongInt;
begin
  outPath := arg;
  outLine := 0;
  colonPos := 0;
  for idx := Length(arg) downto 1 do
  begin
    if arg[idx] = ':' then
    begin
      colonPos := idx;
      Break;
    end;
  end;

  if colonPos > 0 then
  begin
    lineStr := Copy(arg, colonPos + 1, Length(arg) - colonPos);
    basePart := Copy(arg, 1, colonPos - 1);
    System.Val(lineStr, parsedVal, code);
    if (code = 0) and (parsedVal > 0) then
    begin
      outPath := basePart;
      outLine := Cardinal(parsedVal);
    end;
  end;
  if (Length(outPath) >= 2) and (outPath[2] = ':') and
     not FileExists(outPath) then
  begin
    if FileExists(Copy(outPath, 3, Length(outPath) - 2)) then
      outPath := Copy(outPath, 3, Length(outPath) - 2);
  end;
end;

var
  prog, cfgPath, filePath, arg: string;
  targetLine, parsedLine: Cardinal;
  i: Integer;
  k: Byte;
begin
  if ParamCount >= 0 then
    prog := ExtractFileName(ParamStr(0))
  else
    prog := 'se-pas';

  cfgPath := '';
  filePath := '';
  targetLine := 0;

  i := 1;
  while i <= ParamCount do
  begin
    arg := ParamStr(i);
    if (arg = '--help') or (arg = '-h') then
    begin
      PrintUsage(prog);
      Halt(0);
    end
    else if (arg = '--config') and (i + 1 <= ParamCount) then
    begin
      cfgPath := ParamStr(i + 1);
      Inc(i);
    end
    else if (arg = '-l') and (i + 1 <= ParamCount) then
    begin
      targetLine := Cardinal(StrToIntDef(ParamStr(i + 1), 0));
      Inc(i);
    end
    else if (Length(arg) > 0) and (arg[1] <> '-') then
    begin
      ParseFilenameAndLine(arg, filePath, parsedLine);
      if (parsedLine > 0) and (targetLine = 0) then
        targetLine := parsedLine;
    end;
    Inc(i);
  end;

  try
    ConfigInitDefaults;
    if cfgPath <> '' then
      ConfigLoadFile(cfgPath)
    else
      ConfigLoad;

    BufferInit;
    HalConsoleInit;
    EditorInit;
    PluginAutoloadMgr;

    if filePath <> '' then
    begin
      FileLoad(filePath);
      if targetLine > 0 then
        EditorJumpToLine(targetLine);
      SetIsSplashScreen(0);
      ClearScreen;
      RenderAllLines;
    end
    else
    begin
      ClearScreen;
      ShowSplashScreen;
    end;

    while GetExitFlag = 0 do
    begin
      if GResizePending then
      begin
        GResizePending := False;
        ClearScreen;
        EditorApplyWinch;
        if GetIsSplashScreen <> 0 then
          ShowSplashScreen
        else
          RenderAllLines;
      end;

      k := HalKeyboardGetKey;
      if k <> 0 then
        EditorHandleKey(k);
    end;

    PluginCleanup;
    HalConsoleCleanup;
  except
    on E: Exception do
    begin
      PluginCleanup;
      HalConsoleCleanup;
      WriteLn(StdErr, 'Fatal Exception: ', E.ClassName, ': ', E.Message);
      Halt(1);
    end;
  end;
end.
