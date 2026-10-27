unit SePluginMgr;

{$mode objfpc}{$H+}

interface

uses
  SysUtils, SeConfig, SeBuffer;

procedure ShowPluginPalette;
procedure PluginManagerUi;

implementation

uses
  SeHal, SeUiModal, SeUiRender, SeBeautify;

procedure RunRot13Line;
var
  i, len: Cardinal;
  ch: Byte;
begin
  len := Length(GActiveLineBuf);
  if len > 0 then
    for i := 0 to len - 1 do
    begin
      ch := GActiveLineBuf[i];
      if (ch >= Ord('a')) and (ch <= Ord('z')) then
        GActiveLineBuf[i] := Ord('a') + ((ch - Ord('a') + 13) mod 26)
      else if (ch >= Ord('A')) and (ch <= Ord('Z')) then
        GActiveLineBuf[i] := Ord('A') + ((ch - Ord('A') + 13) mod 26);
    end;
  GActiveLineDirty := 1;
  GFileModified := 1;
  PackLine(GCurRow);
end;

procedure RunWordCount;
var
  cr, cc, tot, r, i, lineLen, words, chars: Cardinal;
  line: TBytes;
  inWord: Boolean;
  ch: Byte;
  msg: string;
begin
  GetCurPos(cr, cc);
  PackLine(cr);
  tot := GetTotalLines;
  words := 0;
  chars := 0;

  for r := 0 to tot - 1 do
  begin
    line := GetLineBytes(r);
    lineLen := Length(line);
    Inc(chars, lineLen);
    inWord := False;
    if lineLen > 0 then
      for i := 0 to lineLen - 1 do
      begin
        ch := line[i];
        if (ch = 32) or (ch = 9) then
          inWord := False
        else if not inWord then
        begin
          inWord := True;
          Inc(words);
        end;
      end;
  end;

  msg := 'Lines: ' + IntToStr(tot) + '  Words: ' + IntToStr(words) +
         '  Chars: ' + IntToStr(chars);
  ModalAlert('Document Statistics', msg, '');
end;

const
  PALETTE_ITEMS: array[0..2] of string = (
    '1. ROT13    - Cipher Active Line',
    '2. WORDCNT  - Document Word Count',
    '3. BEAUTIFY - Format Z80/C Source'
  );

procedure ShowPluginPalette;
var
  activeRows, activeCols, availRows, top, left, width, height: Byte;
  innerW, fPad: Cardinal;
  footer, itemStr: string;
  sel, i: Byte;
  k: Byte;
  prevSplash: Byte;
begin
  prevSplash := GetIsSplashScreen;
  SetIsSplashScreen(1);
  HalConsoleGetSize(activeRows, activeCols);
  width := 50;
  height := 9;
  availRows := activeRows - 1;
  if availRows > height then
    top := ((availRows - height) div 2) + 1
  else
    top := 1;
  if activeCols > width then
    left := ((activeCols - width) div 2) + 1
  else
    left := 1;

  ModalDrawFrame(top, left, width, height, 'Plugin Palette');
  HalConsoleLocate(top + 3, left + 3);
  HalConsolePuts('Select a plugin to execute:');

  footer := '[Up/Down]=Select  [Enter]=Run  [ESC]=Cancel';
  innerW := width - 2;
  fPad := (innerW - Length(footer)) div 2;
  HalConsoleLocate(top + 7, left + 1 + fPad);
  HalConsolePuts(footer);

  sel := 0;
  HalConsoleSetCursorVis(0);

  repeat
    for i := 0 to 2 do
    begin
      HalConsoleLocate(top + 4 + i, left + 3);
      if i = sel then
      begin
        HalConsoleSetAttr(ATTR_INVERSE);
        HalConsolePuts('> ');
      end
      else
      begin
        HalConsoleSetAttr(ATTR_NORMAL);
        HalConsolePuts('  ');
      end;
      itemStr := PALETTE_ITEMS[i];
      while Length(itemStr) < 40 do
        itemStr := itemStr + ' ';
      HalConsolePuts(itemStr);
      HalConsoleSetAttr(ATTR_NORMAL);
    end;

    k := HalKeyboardGetKey;
    if k = 0 then Continue;

    if k = KEY_ESC then
    begin
      SetIsSplashScreen(prevSplash);
      if prevSplash = 0 then
      begin
        HalConsoleSetCursorVis(1);
        RenderAllLines;
      end;
      Exit;
    end;

    if k = KEY_UP then
    begin
      if sel > 0 then Dec(sel) else sel := 2;
    end
    else if (k = KEY_DOWN) or (k = KEY_TAB) then
      sel := (sel + 1) mod 3
    else if (k = Ord('1')) or (k = Ord('r')) or (k = Ord('R')) then
    begin
      sel := 0;
      Break;
    end
    else if (k = Ord('2')) or (k = Ord('w')) or (k = Ord('W')) then
    begin
      sel := 1;
      Break;
    end
    else if (k = Ord('3')) or (k = Ord('b')) or (k = Ord('B')) then
    begin
      sel := 2;
      Break;
    end
    else if k = KEY_ENTER then
      Break;
  until False;

  SetIsSplashScreen(prevSplash);
  case sel of
    0:
      begin
        RunRot13Line;
        RenderAllLines;
      end;
    1: RunWordCount;
    2: BeautifyBuffer;
  end;
  if prevSplash = 0 then
  begin
    HalConsoleSetCursorVis(1);
    RenderAllLines;
  end;
end;

procedure PluginManagerUi;
var
  activeRows, activeCols, availRows, top, left, width, height: Byte;
  innerW, fPad: Cardinal;
  footer: string;
  sel: Byte;
  k: Byte;
begin
  HalConsoleGetSize(activeRows, activeCols);
  width := 50;
  height := 9;
  availRows := activeRows - 1;
  if availRows > height then
    top := ((availRows - height) div 2) + 1
  else
    top := 1;
  if activeCols > width then
    left := ((activeCols - width) div 2) + 1
  else
    left := 1;

  ModalDrawFrame(top, left, width, height, 'Plugin Manager');
  HalConsoleLocate(top + 3, left + 3);
  HalConsolePuts('Configure Plugin System:');

  footer := '[Up/Down]=Select  [Enter]=Apply  [ESC]=Cancel';
  innerW := width - 2;
  fPad := (innerW - Length(footer)) div 2;
  HalConsoleLocate(top + 7, left + 1 + fPad);
  HalConsolePuts(footer);

  sel := GConfig.plugin_mode;
  if sel > 2 then sel := 0;
  HalConsoleSetCursorVis(0);

  repeat
    HalConsoleLocate(top + 4, left + 3);
    if sel = PLUGIN_MODE_AUTOLOAD then HalConsoleSetAttr(ATTR_INVERSE);
    HalConsolePuts('1. Autoload Plugins');
    HalConsoleSetAttr(ATTR_NORMAL);

    HalConsoleLocate(top + 5, left + 3);
    if sel = PLUGIN_MODE_ONDEMAND then HalConsoleSetAttr(ATTR_INVERSE);
    HalConsolePuts('2. Load on Demand');
    HalConsoleSetAttr(ATTR_NORMAL);

    HalConsoleLocate(top + 6, left + 3);
    if sel = PLUGIN_MODE_DISABLED then HalConsoleSetAttr(ATTR_INVERSE);
    HalConsolePuts('3. Disable Plugins');
    HalConsoleSetAttr(ATTR_NORMAL);

    k := HalKeyboardGetKey;
    if k = 0 then Continue;

    if k = KEY_ESC then
      Exit;

    if (k = KEY_UP) and (sel > 0) then
      Dec(sel)
    else if (k = KEY_DOWN) and (sel < 2) then
      Inc(sel)
    else if k = Ord('1') then
    begin
      sel := PLUGIN_MODE_AUTOLOAD;
      Break;
    end
    else if k = Ord('2') then
    begin
      sel := PLUGIN_MODE_ONDEMAND;
      Break;
    end
    else if k = Ord('3') then
    begin
      sel := PLUGIN_MODE_DISABLED;
      Break;
    end
    else if k = KEY_ENTER then
      Break;
  until False;

  GConfig.plugin_mode := sel;
  ConfigSave;
end;

end.
