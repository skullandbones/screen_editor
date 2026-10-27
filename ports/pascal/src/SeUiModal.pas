unit SeUiModal;

{$mode objfpc}{$H+}

interface

uses
  SysUtils, SeConfig, SeBuffer;

const
  MODAL_RES_YES    = 1;
  MODAL_RES_NO     = 2;
  MODAL_RES_CANCEL = 3;
  MODAL_RES_ALL    = 4;
  MODAL_RES_REV    = 5;
  MODAL_BOX_WIDTH  = 50;

procedure ModalDrawFrame(top, left, width, height: Byte;
  const title: string);
procedure ModalAlert(const title, line1, line2: string);
procedure ModalNotifyStatus(const title, msg: string);
procedure ModalFileNotFound(const filename: string);
function ModalConfirm(const title, desc, question: string): Byte;
function ModalConfirmOverwrite: Byte;
function ModalConfirmSaveChanges: Byte;
function ModalConfirmReplace: Byte;
function ModalPromptText(const title, promptLabel: string;
  var bufStr: string; maxLen: Cardinal): Byte;
function ModalPromptReplaceText(var AReplaceStr: string): Byte;
function ModalGotoLine: Boolean;

implementation

uses
  SeHal, SeUiRender, SeUiBrowser, SeFileIo, SeEditor;

procedure ModalDrawFrame(top, left, width, height: Byte;
  const title: string);
var
  w, h, innerW, pad: Cardinal;
  border, empty, tTrunc: string;
  r: Byte;
begin
  w := width;
  h := height;
  innerW := w - 2;
  border := '+' + StringOfChar('-', innerW) + '+';
  empty := '|' + StringOfChar(' ', innerW) + '|';

  for r := 0 to h - 1 do
  begin
    HalConsoleLocate(top + r, left);
    if (r = 0) or (r = 2) or (r = h - 1) then
      HalConsolePuts(border)
    else
      HalConsolePuts(empty);
  end;

  if title <> '' then
  begin
    if Length(title) > innerW then
      tTrunc := Copy(title, 1, innerW)
    else
      tTrunc := title;
    pad := (innerW - Length(tTrunc)) div 2;
    HalConsoleLocate(top + 1, left + 1 + pad);
    HalConsoleSetAttr(ATTR_BOLD);
    HalConsolePuts(tTrunc);
    HalConsoleSetAttr(ATTR_NORMAL);
  end;
end;

procedure ModalAlert(const title, line1, line2: string);
var
  activeRows, activeCols, availRows, top, left, width, height: Byte;
  innerW, pad, fPad: Cardinal;
  l1, l2, footer: string;
begin
  HalConsoleGetSize(activeRows, activeCols);
  width := MODAL_BOX_WIDTH;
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

  ModalDrawFrame(top, left, width, height, title);

  if line1 <> '' then
  begin
    if Length(line1) > innerW then
      l1 := Copy(line1, 1, innerW)
    else
      l1 := line1;
    pad := (innerW - Length(l1)) div 2;
    HalConsoleLocate(top + 3, left + 1 + pad);
    HalConsolePuts(l1);
  end;

  if line2 <> '' then
  begin
    if Length(line2) > innerW then
      l2 := Copy(line2, 1, innerW)
    else
      l2 := line2;
    pad := (innerW - Length(l2)) div 2;
    HalConsoleLocate(top + 4, left + 1 + pad);
    HalConsolePuts(l2);
  end;

  footer := 'Press any key to continue';
  fPad := (innerW - Length(footer)) div 2;
  HalConsoleLocate(top + 5, left + 1 + fPad);
  HalConsoleSetAttr(ATTR_INVERSE);
  HalConsolePuts(footer);
  HalConsoleSetAttr(ATTR_NORMAL);

  HalConsoleSetCursorVis(0);
  while HalKeyboardGetKey = 0 do ;
  HalConsoleSetCursorVis(1);
  RenderAllLines;
end;

procedure ModalNotifyStatus(const title, msg: string);
begin
  ModalAlert(title, msg, '');
end;

procedure ModalFileNotFound(const filename: string);
var
  activeRows, activeCols, availRows, top, left, width, height: Byte;
  innerW, fPad: Cardinal;
  fname, line1, footer: string;
begin
  HalConsoleGetSize(activeRows, activeCols);
  width := MODAL_BOX_WIDTH;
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

  ModalDrawFrame(top, left, width, height, 'File Not Found');

  if filename = '' then fname := '(none)' else fname := filename;
  line1 := '''' + fname + ''' was not found.';
  if Length(line1) > 44 then
    SetLength(line1, 44);

  HalConsoleLocate(top + 3, left + 4);
  HalConsolePuts(line1);

  HalConsoleLocate(top + 4, left + 4);
  HalConsolePuts('Specified file not found on disk.');

  footer := 'Press any key to continue';
  innerW := width - 2;
  fPad := (innerW - Length(footer)) div 2;
  HalConsoleLocate(top + 5, left + 1 + fPad);
  HalConsoleSetAttr(ATTR_INVERSE);
  HalConsolePuts(footer);
  HalConsoleSetAttr(ATTR_NORMAL);

  HalConsoleSetCursorVis(0);
  while HalKeyboardGetKey = 0 do ;
  HalConsoleSetCursorVis(1);
end;

function ModalConfirm(const title, desc, question: string): Byte;
var
  activeRows, activeCols, availRows, top, left, width, height: Byte;
  innerW, pad, oPad: Cardinal;
  dTrunc, qTrunc, opts: string;
  sel, k: Byte;
begin
  HalConsoleGetSize(activeRows, activeCols);
  width := MODAL_BOX_WIDTH;
  height := 8;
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

  ModalDrawFrame(top, left, width, height, title);

  if desc <> '' then
  begin
    if Length(desc) > innerW then
      dTrunc := Copy(desc, 1, innerW)
    else
      dTrunc := desc;
    pad := (innerW - Length(dTrunc)) div 2;
    HalConsoleLocate(top + 3, left + 1 + pad);
    HalConsolePuts(dTrunc);
  end;

  if question <> '' then
  begin
    if Length(question) > innerW then
      qTrunc := Copy(question, 1, innerW)
    else
      qTrunc := question;
    pad := (innerW - Length(qTrunc)) div 2;
    HalConsoleLocate(top + 4, left + 1 + pad);
    HalConsoleSetAttr(ATTR_BOLD);
    HalConsolePuts(qTrunc);
    HalConsoleSetAttr(ATTR_NORMAL);
  end;

  opts := '[Y]es      [N]o      [ESC]=Cancel';
  oPad := (innerW - Length(opts)) div 2;
  sel := 0;

  repeat
    HalConsoleLocate(top + 6, left + 1 + oPad);
    if sel = 0 then HalConsoleSetAttr(ATTR_INVERSE);
    HalConsolePuts('[Y]es');
    HalConsoleSetAttr(ATTR_NORMAL);
    HalConsolePuts('      ');
    if sel = 1 then HalConsoleSetAttr(ATTR_INVERSE);
    HalConsolePuts('[N]o');
    HalConsoleSetAttr(ATTR_NORMAL);
    HalConsolePuts('      ');
    if sel = 2 then HalConsoleSetAttr(ATTR_INVERSE);
    HalConsolePuts('[ESC]=Cancel');
    HalConsoleSetAttr(ATTR_NORMAL);

    HalConsoleSetCursorVis(0);
    k := HalKeyboardGetKey;
    if k = 0 then Continue;

    if (k = Ord('y')) or (k = Ord('Y')) then
    begin
      HalConsoleSetCursorVis(1);
      Exit(MODAL_RES_YES);
    end;
    if (k = Ord('n')) or (k = Ord('N')) then
    begin
      HalConsoleSetCursorVis(1);
      Exit(MODAL_RES_NO);
    end;
    if k = KEY_ESC then
    begin
      HalConsoleSetCursorVis(1);
      Exit(MODAL_RES_CANCEL);
    end;

    if k = KEY_LEFT then
    begin
      if sel > 0 then Dec(sel) else sel := 2;
    end
    else if (k = KEY_RIGHT) or (k = KEY_TAB) then
      sel := (sel + 1) mod 3
    else if k = KEY_ENTER then
    begin
      HalConsoleSetCursorVis(1);
      case sel of
        0: Exit(MODAL_RES_YES);
        1: Exit(MODAL_RES_NO);
      else
        Exit(MODAL_RES_CANCEL);
      end;
    end;
  until False;
end;

function ModalConfirmOverwrite: Byte;
var
  activeRows, activeCols, availRows, top, left, width, height: Byte;
  innerW, dPad, qPad, oPad: Cardinal;
  desc, question, opts: string;
  sel, k: Byte;
begin
  HalConsoleGetSize(activeRows, activeCols);
  width := MODAL_BOX_WIDTH;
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

  ModalDrawFrame(top, left, width, height, 'Overwrite File');

  desc := 'Existing file contents will be lost';
  dPad := (innerW - Length(desc)) div 2;
  HalConsoleLocate(top + 3, left + 1 + dPad);
  HalConsolePuts(desc);

  question := 'File already exists. Overwrite? ';
  qPad := (innerW - Length(question)) div 2;
  HalConsoleLocate(top + 4, left + 1 + qPad);
  HalConsoleSetAttr(ATTR_BOLD);
  HalConsolePuts(question);
  HalConsoleSetAttr(ATTR_NORMAL);

  opts := '[Y]es     [N]o     [ESC]=Cancel';
  oPad := (innerW - Length(opts)) div 2;
  sel := 0;

  repeat
    HalConsoleLocate(top + 5, left + 1 + oPad);
    if sel = 0 then HalConsoleSetAttr(ATTR_INVERSE);
    HalConsolePuts('[Y]es');
    HalConsoleSetAttr(ATTR_NORMAL);
    HalConsolePuts('     ');
    if sel = 1 then HalConsoleSetAttr(ATTR_INVERSE);
    HalConsolePuts('[N]o');
    HalConsoleSetAttr(ATTR_NORMAL);
    HalConsolePuts('     ');
    if sel = 2 then HalConsoleSetAttr(ATTR_INVERSE);
    HalConsolePuts('[ESC]=Cancel');
    HalConsoleSetAttr(ATTR_NORMAL);

    HalConsoleLocate(top + 4, left + 1 + qPad + Length(question));
    HalConsoleSetCursorVis(1);

    k := HalKeyboardGetKey;
    if k = 0 then Continue;

    if (k = Ord('y')) or (k = Ord('Y')) then Exit(MODAL_RES_YES);
    if (k = Ord('n')) or (k = Ord('N')) then Exit(MODAL_RES_NO);
    if k = KEY_ESC then Exit(MODAL_RES_CANCEL);

    if k = KEY_LEFT then
    begin
      if sel > 0 then Dec(sel) else sel := 2;
    end
    else if (k = KEY_RIGHT) or (k = KEY_TAB) then
      sel := (sel + 1) mod 3
    else if k = KEY_ENTER then
    begin
      case sel of
        0: Exit(MODAL_RES_YES);
        1: Exit(MODAL_RES_NO);
      else
        Exit(MODAL_RES_CANCEL);
      end;
    end;
  until False;
end;

function ModalConfirmReplace: Byte;
var
  activeRows, activeCols, availRows, top, left, width, height: Byte;
  innerW, dPad, qPad, oPad: Cardinal;
  desc, question, opts: string;
  k: Byte;
begin
  HalConsoleGetSize(activeRows, activeCols);
  width := MODAL_BOX_WIDTH;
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

  ModalDrawFrame(top, left, width, height, 'Replace Confirmation');

  desc := 'Match found for search pattern in text';
  dPad := (innerW - Length(desc)) div 2;
  HalConsoleLocate(top + 3, left + 1 + dPad);
  HalConsolePuts(desc);

  question := 'Replace this occurrence?';
  qPad := (innerW - Length(question)) div 2;
  HalConsoleLocate(top + 4, left + 1 + qPad);
  HalConsoleSetAttr(ATTR_BOLD);
  HalConsolePuts(question);
  HalConsoleSetAttr(ATTR_NORMAL);

  opts := '[Y]es  [N]o  [A]ll  [R]everse   [ESC]=Cancel';
  oPad := (innerW - Length(opts)) div 2;
  HalConsoleLocate(top + 5, left + 1 + oPad);
  HalConsolePuts(opts);

  HalConsoleSetCursorVis(1);
  HalConsoleLocate(top + 4, left + 1 + qPad + Length(question));

  repeat
    k := HalKeyboardGetKey;
    if k = 0 then Continue;

    if (k = Ord('y')) or (k = Ord('Y')) or (k = KEY_ENTER) then
      Exit(MODAL_RES_YES);
    if (k = Ord('n')) or (k = Ord('N')) then
      Exit(MODAL_RES_NO);
    if (k = Ord('a')) or (k = Ord('A')) then
      Exit(MODAL_RES_ALL);
    if (k = Ord('r')) or (k = Ord('R')) or (k = Ord('p')) or (k = Ord('P')) then
      Exit(MODAL_RES_REV);
    if k = KEY_ESC then
      Exit(MODAL_RES_CANCEL);
  until False;
end;

procedure DrawInputField(row, col: Byte; const buf: TBytes;
  cursorPos, maxVis: Cardinal);
var
  scrollOff, i, idx: Cardinal;
begin
  HalConsoleLocate(row, col);
  HalConsolePutc(Ord('['));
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
  HalConsolePutc(Ord(']'));
  HalConsoleLocate(row, col + 1 + (cursorPos - scrollOff));
end;

function ModalPromptText(const title, promptLabel: string;
  var bufStr: string; maxLen: Cardinal): Byte;
var
  activeRows, activeCols, availRows, top, left, width, height: Byte;
  maxVis, innerW, fPad: Cardinal;
  fieldCol: Byte;
  footer: string;
  buf: TBytes;
  cursorPos: Cardinal;
  k: Byte;
begin
  HalConsoleGetSize(activeRows, activeCols);
  width := MODAL_BOX_WIDTH;
  height := 7;
  maxVis := 24;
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

  ModalDrawFrame(top, left, width, height, title);
  HalConsoleLocate(top + 3, left + 3);
  HalConsolePuts(promptLabel);

  fieldCol := left + 4 + Length(promptLabel);
  footer := '[Enter]=Confirm        [ESC]=Cancel';
  fPad := (innerW - Length(footer)) div 2;
  HalConsoleLocate(top + 5, left + 1 + fPad);
  HalConsolePuts(footer);

  SetLength(buf, Length(bufStr));
  if Length(bufStr) > 0 then
    Move(bufStr[1], buf[0], Length(bufStr));
  if Cardinal(Length(buf)) > maxLen then
    SetLength(buf, maxLen);
  cursorPos := Length(buf);

  HalConsoleSetCursorVis(1);
  DrawInputField(top + 3, fieldCol, buf, cursorPos, maxVis);

  repeat
    k := HalKeyboardGetKey;
    if k = 0 then Continue;

    if (k = KEY_ENTER) or (k = KEY_ESC) then
    begin
      SetLength(bufStr, Length(buf));
      if Length(buf) > 0 then
        Move(buf[0], bufStr[1], Length(buf));
      Exit(k);
    end;

    if k = KEY_LEFT then
    begin
      if cursorPos > 0 then
      begin
        Dec(cursorPos);
        DrawInputField(top + 3, fieldCol, buf, cursorPos, maxVis);
      end;
    end
    else if k = KEY_RIGHT then
    begin
      if cursorPos < Cardinal(Length(buf)) then
      begin
        Inc(cursorPos);
        DrawInputField(top + 3, fieldCol, buf, cursorPos, maxVis);
      end;
    end
    else if (k = KEY_HOME) or (k = KEY_CTRL_A) then
    begin
      if cursorPos > 0 then
      begin
        cursorPos := 0;
        DrawInputField(top + 3, fieldCol, buf, cursorPos, maxVis);
      end;
    end
    else if (k = KEY_END) or (k = KEY_CTRL_E) then
    begin
      if cursorPos < Cardinal(Length(buf)) then
      begin
        cursorPos := Length(buf);
        DrawInputField(top + 3, fieldCol, buf, cursorPos, maxVis);
      end;
    end
    else if (k = KEY_BS) or (k = KEY_BS_ALT) then
    begin
      if cursorPos > 0 then
      begin
        Delete(buf, cursorPos - 1, 1);
        Dec(cursorPos);
        DrawInputField(top + 3, fieldCol, buf, cursorPos, maxVis);
      end;
    end
    else if (k = KEY_DEL) or (k = KEY_CTRL_D) then
    begin
      if cursorPos < Cardinal(Length(buf)) then
      begin
        Delete(buf, cursorPos, 1);
        DrawInputField(top + 3, fieldCol, buf, cursorPos, maxVis);
      end;
    end
    else if (k >= $20) and (k <= $7E) and
            (Cardinal(Length(buf)) < maxLen) then
    begin
      Insert(k, buf, cursorPos);
      Inc(cursorPos);
      DrawInputField(top + 3, fieldCol, buf, cursorPos, maxVis);
    end;
  until False;
end;

function ModalPromptReplaceText(var AReplaceStr: string): Byte;
var
  activeRows, activeCols, availRows, top, left, width, height: Byte;
  maxVis, innerW, fPad, dPad: Cardinal;
  fieldCol: Byte;
  desc, footer: string;
  buf: TBytes;
  cursorPos: Cardinal;
  k: Byte;
begin
  HalConsoleGetSize(activeRows, activeCols);
  width := MODAL_BOX_WIDTH;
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

  ModalDrawFrame(top, left, width, height, 'Replace Text');

  desc := 'Enter replacement text to substitute for match';
  dPad := (innerW - Length(desc)) div 2;
  HalConsoleLocate(top + 3, left + 1 + dPad);
  HalConsolePuts(desc);

  HalConsoleLocate(top + 4, left + 2);
  HalConsolePuts('Replace with: ');
  fieldCol := left + 16;

  footer := '[Enter]=Replace     [ESC]=Cancel';
  fPad := (innerW - Length(footer)) div 2;
  HalConsoleLocate(top + 5, left + 1 + fPad);
  HalConsolePuts(footer);

  SetLength(buf, Length(AReplaceStr));
  if Length(AReplaceStr) > 0 then
    Move(AReplaceStr[1], buf[0], Length(AReplaceStr));
  if Cardinal(Length(buf)) > 63 then
    SetLength(buf, 63);
  cursorPos := Length(buf);

  HalConsoleSetCursorVis(1);
  DrawInputField(top + 4, fieldCol, buf, cursorPos, maxVis);

  repeat
    k := HalKeyboardGetKey;
    if k = 0 then Continue;

    if (k = KEY_ENTER) or (k = KEY_ESC) then
    begin
      SetLength(AReplaceStr, Length(buf));
      if Length(buf) > 0 then
        Move(buf[0], AReplaceStr[1], Length(buf));
      Exit(k);
    end;

    if k = KEY_LEFT then
    begin
      if cursorPos > 0 then
      begin
        Dec(cursorPos);
        DrawInputField(top + 4, fieldCol, buf, cursorPos, maxVis);
      end;
    end
    else if k = KEY_RIGHT then
    begin
      if cursorPos < Cardinal(Length(buf)) then
      begin
        Inc(cursorPos);
        DrawInputField(top + 4, fieldCol, buf, cursorPos, maxVis);
      end;
    end
    else if (k = KEY_HOME) or (k = KEY_CTRL_A) then
    begin
      cursorPos := 0;
      DrawInputField(top + 4, fieldCol, buf, cursorPos, maxVis);
    end
    else if (k = KEY_END) or (k = KEY_CTRL_E) then
    begin
      cursorPos := Length(buf);
      DrawInputField(top + 4, fieldCol, buf, cursorPos, maxVis);
    end
    else if (k = KEY_BS) or (k = KEY_BS_ALT) then
    begin
      if cursorPos > 0 then
      begin
        Delete(buf, cursorPos - 1, 1);
        Dec(cursorPos);
        DrawInputField(top + 4, fieldCol, buf, cursorPos, maxVis);
      end;
    end
    else if (k = KEY_DEL) or (k = KEY_CTRL_D) then
    begin
      if cursorPos < Cardinal(Length(buf)) then
      begin
        Delete(buf, cursorPos, 1);
        DrawInputField(top + 4, fieldCol, buf, cursorPos, maxVis);
      end;
    end
    else if (k >= $20) and (k <= $7E) and (Cardinal(Length(buf)) < 63) then
    begin
      Insert(k, buf, cursorPos);
      Inc(cursorPos);
      DrawInputField(top + 4, fieldCol, buf, cursorPos, maxVis);
    end;
  until False;
end;

function ModalGotoLine: Boolean;
var
  activeRows, activeCols, availRows, top, left, width, height: Byte;
  maxVis, innerW, fPad, dPad: Cardinal;
  fieldCol: Byte;
  footer, s, desc: string;
  buf: TBytes;
  cursorPos, target, cr, cc, tot, clamped, newRow, tRows, half: Cardinal;
  k: Byte;
begin
  HalConsoleGetSize(activeRows, activeCols);
  width := MODAL_BOX_WIDTH;
  height := 7;
  maxVis := 5;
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

  ModalDrawFrame(top, left, width, height, 'Goto Line');

  desc := 'Enter line number to jump to';
  dPad := (innerW - Length(desc)) div 2;
  HalConsoleLocate(top + 3, left + 1 + dPad);
  HalConsolePuts(desc);

  HalConsoleLocate(top + 4, left + 16);
  HalConsolePuts('Goto line: ');

  fieldCol := left + 27;
  footer := '[Enter]=Goto Line     [ESC]=Cancel';
  fPad := (innerW - Length(footer)) div 2;
  HalConsoleLocate(top + 5, left + 1 + fPad);
  HalConsolePuts(footer);

  SetLength(buf, 0);
  cursorPos := 0;
  HalConsoleSetCursorVis(1);
  DrawInputField(top + 4, fieldCol, buf, cursorPos, maxVis);

  repeat
    k := HalKeyboardGetKey;
    if k = 0 then Continue;

    if k = KEY_ESC then
    begin
      if GetIsSplashScreen = 0 then
        RenderAllLines;
      Exit(False);
    end;

    if k = KEY_ENTER then Break;

    if k = KEY_LEFT then
    begin
      if cursorPos > 0 then
      begin
        Dec(cursorPos);
        DrawInputField(top + 4, fieldCol, buf, cursorPos, maxVis);
      end;
    end
    else if k = KEY_RIGHT then
    begin
      if cursorPos < Cardinal(Length(buf)) then
      begin
        Inc(cursorPos);
        DrawInputField(top + 4, fieldCol, buf, cursorPos, maxVis);
      end;
    end
    else if (k = KEY_HOME) or (k = KEY_CTRL_A) then
    begin
      if cursorPos > 0 then
      begin
        cursorPos := 0;
        DrawInputField(top + 4, fieldCol, buf, cursorPos, maxVis);
      end;
    end
    else if (k = KEY_END) or (k = KEY_CTRL_E) then
    begin
      if cursorPos < Cardinal(Length(buf)) then
      begin
        cursorPos := Length(buf);
        DrawInputField(top + 4, fieldCol, buf, cursorPos, maxVis);
      end;
    end
    else if (k = KEY_BS) or (k = KEY_BS_ALT) then
    begin
      if cursorPos > 0 then
      begin
        Delete(buf, cursorPos - 1, 1);
        Dec(cursorPos);
        DrawInputField(top + 4, fieldCol, buf, cursorPos, maxVis);
      end;
    end
    else if (k = KEY_DEL) or (k = KEY_CTRL_D) then
    begin
      if cursorPos < Cardinal(Length(buf)) then
      begin
        Delete(buf, cursorPos, 1);
        DrawInputField(top + 4, fieldCol, buf, cursorPos, maxVis);
      end;
    end
    else if (k >= Ord('0')) and (k <= Ord('9')) and
            (Cardinal(Length(buf)) < maxVis) then
    begin
      Insert(k, buf, cursorPos);
      Inc(cursorPos);
      DrawInputField(top + 4, fieldCol, buf, cursorPos, maxVis);
    end;
  until False;

  Result := False;
  SetLength(s, Length(buf));
  if Length(buf) > 0 then
    Move(buf[0], s[1], Length(buf));
  target := StrToIntDef(Trim(s), 0);

  if target > 0 then
  begin
    GetCurPos(cr, cc);
    PackLine(cr);
    tot := GetTotalLines;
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
    Result := True;
  end;

  if GetIsSplashScreen = 0 then
    RenderAllLines;
end;

function ModalConfirmSaveChanges: Byte;
var
  res: Byte;
  cr, cc: Cardinal;
  fname: string;
begin
  if GFileModified = 0 then
    Exit(MODAL_RES_NO);

  res := ModalConfirm(
    'Unsaved Modifications',
    'Any unsaved edits will be lost if discarded.',
    'Save changes?');

  if res = MODAL_RES_YES then
  begin
    GetCurPos(cr, cc);
    PackLine(cr);
    if GCurrentFilename = '' then
    begin
      fname := UiBrowserSaveDialog;
      if fname <> '' then
      begin
        if FileSave(fname, GFileFormat) <> 0 then
          Exit(MODAL_RES_CANCEL);
      end
      else
        Exit(MODAL_RES_CANCEL);
    end
    else
      FileSave(GCurrentFilename, GFileFormat);
  end;

  Result := res;
end;

end.
