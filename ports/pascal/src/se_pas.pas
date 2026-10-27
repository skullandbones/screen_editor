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
  WriteLn('Usage: ' + AProg + ' [options] [filename]');
  WriteLn('Options:');
  WriteLn('  --config <file>   Load configuration from specified file');
  WriteLn('  --help, -h        Display this help message');
end;

var
  prog, cfgPath, filePath, arg: string;
  i: Integer;
  k: Byte;
begin
  if ParamCount >= 0 then
    prog := ExtractFileName(ParamStr(0))
  else
    prog := 'se-pas';

  cfgPath := '';
  filePath := '';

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
    else if (Length(arg) > 0) and (arg[1] <> '-') then
      filePath := arg;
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

    if filePath <> '' then
    begin
      FileLoad(filePath);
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

    HalConsoleCleanup;
  except
    on E: Exception do
    begin
      HalConsoleCleanup;
      WriteLn(StdErr, 'Fatal Exception: ', E.ClassName, ': ', E.Message);
      Halt(1);
    end;
  end;
end.
