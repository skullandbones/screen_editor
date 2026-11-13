unit SePluginMgr;

{$mode objfpc}{$H+}

interface

uses
  SysUtils, SeConfig, SeBuffer;

const
  SE_PLUGIN_MAGIC       = $4C504553; { "SEPL" in Little-Endian }
  SE_PLUGIN_ABI_VERSION = $0117;     { Host functional ABI v1.17 }
  SE_PLUGIN_ENTRY_SYM   = 'se_plugin_get_descriptor';

  { Capability Bitflags }
  SE_CAP_DOC_MUTATE     = $0004;     { Modifies document content }
  SE_CAP_MODAL_UI       = $0008;     { Owns interactive modal UI }
  SE_CAP_HAS_ABOUT      = $0010;     { Implements about() action }
  SE_CAP_HAS_CONFIG     = $0020;     { Implements config() action }
  SE_CAP_HAS_VFS        = $0100;     { Implements VFS dispatcher }

  { Execution Return Codes }
  SE_PLUGIN_OK          = 0;         { Clean return; document unmodified }
  SE_PLUGIN_LINE_MOD    = 1;         { Active line modified }
  SE_PLUGIN_DOC_MOD     = 2;         { Full document modified }
  SE_PLUGIN_ERR         = -1;        { Plugin execution error }

  PLUGIN_MAX_SLOTS      = 8;

type
  PSeHostApi = ^TSeHostApi;
  PSePluginDesc = ^TSePluginDesc;

  TFetchLineFn = function(row: Word; dest: PChar; max_len: SizeUInt): Word;
    cdecl;
  TStoreLineFn = function(row: Word; src: PChar): LongInt; cdecl;
  TInsertLineFn = function(row: Word; src: PChar): LongInt; cdecl;
  TDeleteLineFn = function(row: Word): LongInt; cdecl;
  TClearDocumentFn = procedure; cdecl;
  TGetTotalLinesFn = function: Word; cdecl;

  TGetCursorFn = procedure(row: PWord; col: PWord); cdecl;
  TSetCursorFn = procedure(row: Word; col: Word); cdecl;
  TGetGeometryFn = procedure(rows: PByte; cols: PByte); cdecl;

  TPutcFn = procedure(c: AnsiChar); cdecl;
  TPrintStrFn = procedure(str: PChar); cdecl;
  TGetKeyFn = function: LongInt; cdecl;
  TCheckKeyFn = function: LongInt; cdecl;
  TLocateFn = procedure(row: Byte; col: Byte); cdecl;
  THideCursorFn = procedure; cdecl;
  TShowCursorFn = procedure; cdecl;

  TSetStatusMsgFn = procedure(msg: PChar); cdecl;
  TRedrawScreenFn = procedure; cdecl;
  TRenderStatusBarFn = procedure; cdecl;
  TModalAlertFn = procedure(title: PChar; msg1: PChar; msg2: PChar); cdecl;
  TModalConfirmFn = function(title: PChar; msg: PChar; btn1: PChar;
    btn2: PChar): LongInt; cdecl;

  TGetBlockBoundsFn = function(r1, c1, r2, c2: PWord): LongInt; cdecl;
  TGetDocFilenameFn = function: PChar; cdecl;
  TSaveFileDialogFn = function(dest: PChar; max_len: SizeUInt): LongInt; cdecl;

  TSeHostApi = packed record
    struct_size: UInt32;
    abi_version: UInt16;
    reserved: UInt16;

    fetch_line: TFetchLineFn;
    store_line: TStoreLineFn;
    insert_line: TInsertLineFn;
    delete_line: TDeleteLineFn;
    clear_document: TClearDocumentFn;
    get_total_lines: TGetTotalLinesFn;

    active_line_buf: PChar;
    active_line_len: PWord;
    cur_doc_row: PWord;
    cur_col: PWord;
    doc_modified: PByte;

    get_cursor: TGetCursorFn;
    set_cursor: TSetCursorFn;
    get_geometry: TGetGeometryFn;

    putc: TPutcFn;
    print_str: TPrintStrFn;
    get_key: TGetKeyFn;
    check_key: TCheckKeyFn;
    locate: TLocateFn;
    hide_cursor: THideCursorFn;
    show_cursor: TShowCursorFn;

    set_status_msg: TSetStatusMsgFn;
    redraw_screen: TRedrawScreenFn;
    render_status_bar: TRenderStatusBarFn;
    modal_alert: TModalAlertFn;
    modal_confirm: TModalConfirmFn;

    get_block_bounds: TGetBlockBoundsFn;
    get_doc_filename: TGetDocFilenameFn;
    save_file_dialog: TSaveFileDialogFn;
  end;

  TPluginExecFn = function(host: PSeHostApi; arg: Pointer): LongInt; cdecl;

  TSePluginDesc = packed record
    magic: UInt32;
    abi_version: UInt16;
    capabilities: UInt16;
    name: array[0..15] of AnsiChar;
    description: array[0..47] of AnsiChar;

    execute: TPluginExecFn;
    about: TPluginExecFn;
    config: TPluginExecFn;
    vfs_dispatch: TPluginExecFn;
  end;

  TSePluginGetDescFn = function: PSePluginDesc; cdecl;

procedure PluginInitRegistry;
procedure PluginAutoloadMgr;
procedure PluginCleanup;
function PluginLoadSo(const soPath: string): Integer;
function PluginLoadSoIntoSlot(slot: Byte; const soPath: string): Integer;
procedure PluginUnloadSlot(slot: Byte);
function PluginExecSlot(slot: Byte; action: Byte): Integer;
procedure ShowPluginPalette;
procedure PluginManagerUi;

implementation

uses
  dynlibs, SeHal, SeUiModal, SeUiRender, SeBeautify, SeBlock, SeUiBrowser;

type
  TPluginSlot = record
    active: Boolean;
    is_builtin: Boolean;
    lib_handle: TLibHandle;
    desc: PSePluginDesc;
    so_path: string;
    name: string;
    capabilities: Word;
  end;

var
  GPluginSlots: array[0..PLUGIN_MAX_SLOTS - 1] of TPluginSlot;
  GHostApi: TSeHostApi;
  GInitialized: Boolean = False;

  { Storage buffers for host API pointers }
  HostActiveLineBuf: array[0..MAX_LINE_CHARS + 1] of AnsiChar;
  HostActiveLineLen: Word;
  HostCurDocRow: Word;
  HostCurCol: Word;
  HostDocModified: Byte;
  HostDocFilenameBuf: array[0..511] of AnsiChar;

  { Built-in plugin descriptors }
  GDescWordcnt: TSePluginDesc;
  GDescRot13: TSePluginDesc;
  GDescBeautify: TSePluginDesc;

function PadRight(const S: string; W: Integer): string;
begin
  Result := S;
  while Length(Result) < W do
    Result := Result + ' ';
end;

procedure SyncHostWorkspace;
var
  len: Cardinal;
begin
  PackLine(GCurRow);
  UnpackLine(GCurRow);
  len := Length(GActiveLineBuf);
  if len > MAX_LINE_CHARS then
    len := MAX_LINE_CHARS;
  if len > 0 then
    Move(GActiveLineBuf[0], HostActiveLineBuf[0], len);
  HostActiveLineBuf[len] := #0;
  HostActiveLineLen := Word(len);
  HostCurDocRow := Word(GCurRow);
  HostCurCol := Word(GCurCol);
  HostDocModified := GFileModified;
end;

procedure SyncBackHostWorkspace;
begin
  if (HostCurDocRow <> Word(GCurRow)) or (HostCurCol <> Word(GCurCol)) then
  begin
    GCurRow := HostCurDocRow;
    GCurCol := HostCurCol;
    GTargetVisCol := GCurCol;
    UnpackLine(GCurRow);
  end;
  GFileModified := HostDocModified;
end;

function HostApiFetchLine(row: Word; dest: PChar; max_len: SizeUInt): Word;
  cdecl;
var
  line: TBytes;
  copyLen: Cardinal;
begin
  if (row >= GetTotalLines) or (dest = nil) or (max_len = 0) then
    Exit(0);
  line := GetLineBytes(row);
  copyLen := Length(line);
  if copyLen >= max_len then
    copyLen := max_len - 1;
  if copyLen > 0 then
    Move(line[0], dest^, copyLen);
  dest[copyLen] := #0;
  Result := Word(copyLen);
end;

function HostApiStoreLine(row: Word; src: PChar): LongInt; cdecl;
var
  len: Cardinal;
  bytes: TBytes;
begin
  if row >= GetTotalLines then
    Exit(-1);
  if src <> nil then
  begin
    len := StrLen(src);
    if len > MAX_LINE_CHARS then
      len := MAX_LINE_CHARS;
    SetLength(bytes, len);
    if len > 0 then
      Move(src^, bytes[0], len);
  end
  else
    SetLength(bytes, 0);
  SetLineBytes(row, bytes);
  GFileModified := 1;
  Result := 0;
end;

function HostApiInsertLine(row: Word; src: PChar): LongInt; cdecl;
var
  len: Cardinal;
  bytes: TBytes;
begin
  if row > GetTotalLines then
    Exit(-1);
  if src <> nil then
  begin
    len := StrLen(src);
    if len > MAX_LINE_CHARS then
      len := MAX_LINE_CHARS;
    SetLength(bytes, len);
    if len > 0 then
      Move(src^, bytes[0], len);
  end
  else
    SetLength(bytes, 0);
  if InsertLineAt(row, bytes) <> 0 then
    Exit(-1);
  GFileModified := 1;
  Result := 0;
end;

function HostApiDeleteLine(row: Word): LongInt; cdecl;
begin
  if (row >= GetTotalLines) or (GetTotalLines <= 1) then
    Exit(-1);
  if DeleteLineAt(row) <> 0 then
    Exit(-1);
  if GCurRow >= GetTotalLines then
    GCurRow := GetTotalLines - 1;
  UnpackLine(GCurRow);
  GFileModified := 1;
  Result := 0;
end;

procedure HostApiClearDocument; cdecl;
begin
  BufferResetEmpty;
  SyncHostWorkspace;
end;

function HostApiGetTotalLines: Word; cdecl;
begin
  Result := Word(GetTotalLines);
end;

procedure HostApiGetCursor(row: PWord; col: PWord); cdecl;
begin
  if row <> nil then
    row^ := Word(GCurRow);
  if col <> nil then
    col^ := Word(GCurCol);
end;

procedure HostApiSetCursor(row: Word; col: Word); cdecl;
var
  tot: Cardinal;
begin
  tot := GetTotalLines;
  if tot = 0 then
    Exit;
  if row >= tot then
    row := Word(tot - 1);
  PackLine(GCurRow);
  GCurRow := row;
  GCurCol := col;
  GTargetVisCol := col;
  UnpackLine(row);
end;

procedure HostApiGetGeometry(rows: PByte; cols: PByte); cdecl;
var
  r, c: Byte;
begin
  HalConsoleGetSize(r, c);
  if rows <> nil then
    rows^ := r;
  if cols <> nil then
    cols^ := c;
end;

procedure HostApiPutc(c: AnsiChar); cdecl;
begin
  HalConsolePutc(Byte(c));
end;

procedure HostApiPrintStr(str: PChar); cdecl;
begin
  if str <> nil then
    HalConsolePuts(StrPas(str));
end;

function HostApiGetKey: LongInt; cdecl;
var
  k: Byte;
begin
  k := HalKeyboardGetKey;
  if k = 0 then
    Exit(0);
  case k of
    KEY_UP:    Exit(256);
    KEY_DOWN:  Exit(257);
    KEY_LEFT:  Exit(258);
    KEY_RIGHT: Exit(259);
    KEY_HOME:  Exit(260);
    KEY_END:   Exit(261);
    KEY_PGUP:  Exit(262);
    KEY_PGDN:  Exit(263);
    KEY_DEL:   Exit(127);
    KEY_INS:   Exit(264);
  else
    Exit(k);
  end;
end;

function HostApiCheckKey: LongInt; cdecl;
begin
  Result := HalConsoleCheckKey;
end;

procedure HostApiLocate(row: Byte; col: Byte); cdecl;
begin
  HalConsoleLocate(row, col);
end;

procedure HostApiHideCursor; cdecl;
begin
  HalConsoleSetCursorVis(0);
end;

procedure HostApiShowCursor; cdecl;
begin
  HalConsoleSetCursorVis(1);
end;

procedure HostApiSetStatusMsg(msg: PChar); cdecl;
begin
  if msg <> nil then
    ModalNotifyStatus('Status', StrPas(msg));
end;

procedure HostApiRedrawScreen; cdecl;
begin
  ClearScreen;
  RenderAllLines;
end;

procedure HostApiRenderStatusBar; cdecl;
begin
  RenderStatusBar;
end;

procedure HostApiModalAlert(title: PChar; msg1: PChar; msg2: PChar); cdecl;
var
  t, m1, m2: string;
begin
  if title <> nil then t := StrPas(title) else t := '';
  if msg1 <> nil then m1 := StrPas(msg1) else m1 := '';
  if msg2 <> nil then m2 := StrPas(msg2) else m2 := '';
  ModalAlert(t, m1, m2);
end;

function HostApiModalConfirm(title: PChar; msg: PChar; btn1: PChar;
  btn2: PChar): LongInt; cdecl;
var
  t, m: string;
begin
  if title <> nil then t := StrPas(title) else t := '';
  if msg <> nil then m := StrPas(msg) else m := '';
  if ModalConfirm(t, m, '') = MODAL_RES_YES then
    Result := 1
  else
    Result := 0;
end;

function HostApiGetBlockBounds(r1, c1, r2, c2: PWord): LongInt; cdecl;
var
  sr, sc, er, ec: Cardinal;
begin
  if GetBlockMode = BLOCK_MODE_OFF then
    Exit(0);
  GetNormBounds(sr, sc, er, ec);
  if r1 <> nil then r1^ := Word(sr);
  if c1 <> nil then c1^ := Word(sc);
  if r2 <> nil then r2^ := Word(er);
  if c2 <> nil then c2^ := Word(ec);
  Result := 1;
end;

function HostApiGetDocFilename: PChar; cdecl;
begin
  if GCurrentFilename <> '' then
    StrPCopy(HostDocFilenameBuf, GCurrentFilename)
  else
    HostDocFilenameBuf[0] := #0;
  Result := @HostDocFilenameBuf[0];
end;

function HostApiSaveFileDialog(dest: PChar; max_len: SizeUInt): LongInt; cdecl;
var
  fn, prefill: string;
  len: Cardinal;
begin
  if (dest = nil) or (max_len = 0) then
    Exit(0);
  prefill := '';
  if dest^ <> #0 then
    prefill := StrPas(dest);
  fn := UiBrowserSaveDialogPrefill(prefill);
  if fn = '' then
    Exit(0);
  len := Length(fn);
  if len >= max_len then
    len := max_len - 1;
  if len > 0 then
    Move(fn[1], dest^, len);
  dest[len] := #0;
  Result := 1;
end;

procedure InitHostApi;
begin
  FillChar(GHostApi, SizeOf(GHostApi), 0);
  GHostApi.struct_size := SizeOf(TSeHostApi);
  GHostApi.abi_version := SE_PLUGIN_ABI_VERSION;
  GHostApi.reserved := 0;

  GHostApi.fetch_line := @HostApiFetchLine;
  GHostApi.store_line := @HostApiStoreLine;
  GHostApi.insert_line := @HostApiInsertLine;
  GHostApi.delete_line := @HostApiDeleteLine;
  GHostApi.clear_document := @HostApiClearDocument;
  GHostApi.get_total_lines := @HostApiGetTotalLines;

  GHostApi.active_line_buf := @HostActiveLineBuf[0];
  GHostApi.active_line_len := @HostActiveLineLen;
  GHostApi.cur_doc_row := @HostCurDocRow;
  GHostApi.cur_col := @HostCurCol;
  GHostApi.doc_modified := @HostDocModified;

  GHostApi.get_cursor := @HostApiGetCursor;
  GHostApi.set_cursor := @HostApiSetCursor;
  GHostApi.get_geometry := @HostApiGetGeometry;

  GHostApi.putc := @HostApiPutc;
  GHostApi.print_str := @HostApiPrintStr;
  GHostApi.get_key := @HostApiGetKey;
  GHostApi.check_key := @HostApiCheckKey;
  GHostApi.locate := @HostApiLocate;
  GHostApi.hide_cursor := @HostApiHideCursor;
  GHostApi.show_cursor := @HostApiShowCursor;

  GHostApi.set_status_msg := @HostApiSetStatusMsg;
  GHostApi.redraw_screen := @HostApiRedrawScreen;
  GHostApi.render_status_bar := @HostApiRenderStatusBar;
  GHostApi.modal_alert := @HostApiModalAlert;
  GHostApi.modal_confirm := @HostApiModalConfirm;

  GHostApi.get_block_bounds := @HostApiGetBlockBounds;
  GHostApi.get_doc_filename := @HostApiGetDocFilename;
  GHostApi.save_file_dialog := @HostApiSaveFileDialog;
end;

procedure RunRot13Line;
var
  i, len: Cardinal;
  ch: Byte;
begin
  PackLine(GCurRow);
  UnpackLine(GCurRow);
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
  msg1, msg2: string;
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

  msg1 := 'Lines: ' + IntToStr(tot) + '    Words: ' + IntToStr(words);
  msg2 := 'Characters: ' + IntToStr(chars);
  ModalAlert('Word Count', msg1, msg2);
end;

function BuiltinWordcntExec(host: PSeHostApi; arg: Pointer): LongInt; cdecl;
begin
  RunWordCount;
  Result := SE_PLUGIN_OK;
end;

function BuiltinRot13Exec(host: PSeHostApi; arg: Pointer): LongInt; cdecl;
begin
  RunRot13Line;
  Result := SE_PLUGIN_LINE_MOD;
end;

function BuiltinBeautifyExec(host: PSeHostApi; arg: Pointer): LongInt; cdecl;
begin
  BeautifyBuffer;
  Result := SE_PLUGIN_DOC_MOD;
end;

procedure InitBuiltinDescs;
begin
  FillChar(GDescWordcnt, SizeOf(GDescWordcnt), 0);
  GDescWordcnt.magic := SE_PLUGIN_MAGIC;
  GDescWordcnt.abi_version := SE_PLUGIN_ABI_VERSION;
  GDescWordcnt.capabilities := SE_CAP_MODAL_UI;
  StrPCopy(GDescWordcnt.name, 'WORDCNT');
  StrPCopy(GDescWordcnt.description, 'Modal Dialog Summary');
  GDescWordcnt.execute := @BuiltinWordcntExec;

  FillChar(GDescRot13, SizeOf(GDescRot13), 0);
  GDescRot13.magic := SE_PLUGIN_MAGIC;
  GDescRot13.abi_version := SE_PLUGIN_ABI_VERSION;
  GDescRot13.capabilities := SE_CAP_DOC_MUTATE;
  StrPCopy(GDescRot13.name, 'ROT13');
  StrPCopy(GDescRot13.description, 'Mutates Active Document');
  GDescRot13.execute := @BuiltinRot13Exec;

  FillChar(GDescBeautify, SizeOf(GDescBeautify), 0);
  GDescBeautify.magic := SE_PLUGIN_MAGIC;
  GDescBeautify.abi_version := SE_PLUGIN_ABI_VERSION;
  GDescBeautify.capabilities := SE_CAP_DOC_MUTATE;
  StrPCopy(GDescBeautify.name, 'BEAUTIFY');
  StrPCopy(GDescBeautify.description, 'Mutates Active Document');
  GDescBeautify.execute := @BuiltinBeautifyExec;
end;

procedure PluginInitRegistry;
var
  i: Byte;
begin
  InitHostApi;
  InitBuiltinDescs;

  for i := 0 to PLUGIN_MAX_SLOTS - 1 do
  begin
    GPluginSlots[i].active := False;
    GPluginSlots[i].is_builtin := False;
    GPluginSlots[i].lib_handle := NilHandle;
    GPluginSlots[i].desc := nil;
    GPluginSlots[i].so_path := '';
    GPluginSlots[i].name := '';
    GPluginSlots[i].capabilities := 0;
  end;

  GPluginSlots[0].active := True;
  GPluginSlots[0].is_builtin := True;
  GPluginSlots[0].desc := @GDescWordcnt;
  GPluginSlots[0].name := 'WORDCNT';
  GPluginSlots[0].capabilities := SE_CAP_MODAL_UI;

  GPluginSlots[1].active := True;
  GPluginSlots[1].is_builtin := True;
  GPluginSlots[1].desc := @GDescRot13;
  GPluginSlots[1].name := 'ROT13';
  GPluginSlots[1].capabilities := SE_CAP_DOC_MUTATE;

  GInitialized := True;
end;

procedure EnsureInitialized;
begin
  if not GInitialized then
    PluginInitRegistry;
end;

function PluginLoadSoIntoSlot(slot: Byte; const soPath: string): Integer;
var
  hLib: TLibHandle;
  getDescFn: TSePluginGetDescFn;
  pDesc: PSePluginDesc;
  resolvedPath: string;
begin
  EnsureInitialized;
  if (slot >= PLUGIN_MAX_SLOTS) or (soPath = '') then
    Exit(-1);

  resolvedPath := soPath;
  if not FileExists(resolvedPath) then
  begin
    if FileExists('plugins/' + soPath) then
      resolvedPath := 'plugins/' + soPath
    else if FileExists('./' + soPath) then
      resolvedPath := './' + soPath;
  end;

  hLib := LoadLibrary(resolvedPath);
  if hLib = NilHandle then
    Exit(-1);

  getDescFn := TSePluginGetDescFn(GetProcAddress(hLib, SE_PLUGIN_ENTRY_SYM));
  if getDescFn = nil then
  begin
    UnloadLibrary(hLib);
    Exit(-1);
  end;

  pDesc := getDescFn();
  if (pDesc = nil) or (pDesc^.magic <> SE_PLUGIN_MAGIC) or
     (pDesc^.abi_version <> SE_PLUGIN_ABI_VERSION) or
     (pDesc^.execute = nil) then
  begin
    UnloadLibrary(hLib);
    Exit(-1);
  end;

  if GPluginSlots[slot].active and
     (GPluginSlots[slot].lib_handle <> NilHandle) then
  begin
    UnloadLibrary(GPluginSlots[slot].lib_handle);
    GPluginSlots[slot].lib_handle := NilHandle;
  end;

  GPluginSlots[slot].active := True;
  GPluginSlots[slot].is_builtin := False;
  GPluginSlots[slot].lib_handle := hLib;
  GPluginSlots[slot].desc := pDesc;
  GPluginSlots[slot].so_path := resolvedPath;
  GPluginSlots[slot].name := StrPas(pDesc^.name);
  GPluginSlots[slot].capabilities := pDesc^.capabilities;

  Result := slot;
end;

function PluginLoadSo(const soPath: string): Integer;
var
  slot: Byte;
begin
  EnsureInitialized;
  if soPath = '' then
    Exit(-1);
  for slot := 0 to PLUGIN_MAX_SLOTS - 1 do
    if not GPluginSlots[slot].active then
      Exit(PluginLoadSoIntoSlot(slot, soPath));
  Result := -1;
end;

procedure PluginUnloadSlot(slot: Byte);
begin
  EnsureInitialized;
  if (slot < PLUGIN_MAX_SLOTS) and GPluginSlots[slot].active then
  begin
    if GPluginSlots[slot].lib_handle <> NilHandle then
    begin
      UnloadLibrary(GPluginSlots[slot].lib_handle);
      GPluginSlots[slot].lib_handle := NilHandle;
    end;
    GPluginSlots[slot].desc := nil;
    GPluginSlots[slot].active := False;
    GPluginSlots[slot].is_builtin := False;
    GPluginSlots[slot].so_path := '';
    GPluginSlots[slot].name := '';
    GPluginSlots[slot].capabilities := 0;
  end;
end;

procedure PluginAutoloadMgr;
var
  f: TextFile;
  line, p, val, base, probePath: string;
  slot: Byte;
  cfgFound: Boolean;
begin
  EnsureInitialized;
  cfgFound := False;
  if FileExists('plugins/PLUGIN.CFG') then
  begin
    AssignFile(f, 'plugins/PLUGIN.CFG');
    Reset(f);
    cfgFound := True;
  end
  else if FileExists('PLUGIN.CFG') then
  begin
    AssignFile(f, 'PLUGIN.CFG');
    Reset(f);
    cfgFound := True;
  end;

  if cfgFound then
  begin
    while not Eof(f) do
    begin
      ReadLn(f, line);
      p := Trim(line);
      if (Copy(p, 1, 4) = 'SLOT') and (Length(p) >= 6) and
         (p[5] in ['0'..'7']) and (p[6] = '=') then
      begin
        slot := Ord(p[5]) - Ord('0');
        val := Trim(Copy(p, 7, Length(p) - 6));
        if val <> '' then
        begin
          if FileExists(val) then
            PluginLoadSoIntoSlot(slot, val)
          else
          begin
            base := val;
            if Pos('.', base) > 0 then
              base := Copy(base, 1, Pos('.', base) - 1);
            base := LowerCase(base);
            probePath := 'plugins/' + base + '.so';
            if FileExists(probePath) then
              PluginLoadSoIntoSlot(slot, probePath)
            else
            begin
              probePath := './' + base + '.so';
              if FileExists(probePath) then
                PluginLoadSoIntoSlot(slot, probePath);
            end;
          end;
        end;
      end;
    end;
    CloseFile(f);
  end;

  { Probe for beautify.so if slot 2 is empty }
  if not GPluginSlots[2].active then
  begin
    if FileExists('plugins/beautify.so') then
      PluginLoadSoIntoSlot(2, 'plugins/beautify.so')
    else if FileExists('./beautify.so') then
      PluginLoadSoIntoSlot(2, './beautify.so');
  end;

  { Probe for markdown.so if slot 3 is empty }
  if not GPluginSlots[3].active then
  begin
    if FileExists('plugins/markdown.so') then
      PluginLoadSoIntoSlot(3, 'plugins/markdown.so')
    else if FileExists('./markdown.so') then
      PluginLoadSoIntoSlot(3, './markdown.so');
  end;
end;

procedure PluginCleanup;
var
  slot: Byte;
begin
  for slot := 0 to PLUGIN_MAX_SLOTS - 1 do
    PluginUnloadSlot(slot);
end;

function PluginExecSlot(slot: Byte; action: Byte): Integer;
var
  res: LongInt;
  slotDesc: PSePluginDesc;
begin
  res := 0;
  EnsureInitialized;
  if (slot >= PLUGIN_MAX_SLOTS) or not GPluginSlots[slot].active or
     (GPluginSlots[slot].desc = nil) then
    Exit(-1);

  slotDesc := GPluginSlots[slot].desc;
  SyncHostWorkspace;

  if action = 0 then
  begin
    if Assigned(slotDesc^.execute) then
      res := slotDesc^.execute(@GHostApi, nil);
  end
  else if action = 1 then
  begin
    if Assigned(slotDesc^.about) then
      res := slotDesc^.about(@GHostApi, nil)
    else
      ModalAlert('About ' + StrPas(slotDesc^.name),
                 StrPas(slotDesc^.description),
                 'Native Linux Dynamic Shared Object');
  end
  else if action = 2 then
  begin
    if Assigned(slotDesc^.config) then
      res := slotDesc^.config(@GHostApi, nil)
    else
      ModalAlert('Configuration',
                 'This plugin has no configurable settings.',
                 'Default parameters are active.');
  end;

  SyncBackHostWorkspace;

  if res = SE_PLUGIN_DOC_MOD then
  begin
    ClearScreen;
    RenderAllLines;
  end
  else if res = SE_PLUGIN_LINE_MOD then
  begin
    RenderAllLines;
  end;

  Result := res;
end;

procedure ShowPluginPalette;
var
  activeIndices: array[0..PLUGIN_MAX_SLOTS - 1] of Byte;
  numItems, selected, i, slotIdx, targetSlot: Byte;
  activeRows, activeCols, availRows, top, left, width, height: Byte;
  prevSplash: Byte;
  title, lineBuf, nameStr, descStr: string;
  marker: Char;
  k: Byte;
  res: Integer;
begin
  EnsureInitialized;
  numItems := 0;
  for i := 0 to PLUGIN_MAX_SLOTS - 1 do
  begin
    if GPluginSlots[i].active and (GPluginSlots[i].desc <> nil) then
    begin
      activeIndices[numItems] := i;
      Inc(numItems);
    end;
  end;

  if numItems = 0 then
  begin
    ModalAlert('Plugin Palette', 'No plugins are currently loaded.',
               'Use Ctrl+Z to load dynamic plugins.');
    Exit;
  end;

  prevSplash := GetIsSplashScreen;
  SetIsSplashScreen(1);
  HalConsoleGetSize(activeRows, activeCols);
  width := 50;
  height := Byte(numItems + 6);
  availRows := activeRows - 1;
  if availRows > height then
    top := ((availRows - height) div 2) + 1
  else
    top := 1;
  if activeCols > width then
    left := ((activeCols - width) div 2) + 1
  else
    left := 1;

  if prevSplash <> 0 then
    title := '          All Available Installed Plugins       '
  else
    title := '        Plugins for Editor (Run Plugin)         ';

  selected := 0;
  HalConsoleSetCursorVis(0);

  repeat
    ModalDrawFrame(top, left, width, height, title);

    for i := 0 to numItems - 1 do
    begin
      slotIdx := activeIndices[i];
      if i = selected then
        marker := '>'
      else
        marker := ' ';
      nameStr := StrPas(GPluginSlots[slotIdx].desc^.name);
      descStr := StrPas(GPluginSlots[slotIdx].desc^.description);
      lineBuf := marker + '[' + IntToStr(i) + '] ' +
                 Copy(PadRight(nameStr, 13), 1, 13) +
                 Copy(PadRight(descStr, 30), 1, 30);
      ModalDrawRowLeft(top + 3 + i, left, width, lineBuf);
    end;

    ModalDrawHorizBorder(top + 3 + numItems, left, width);
    ModalDrawRowCentered(top + 4 + numItems, left, width,
                         ' [Up]   [Down]=Select  [Enter]=Exec  [ESC]=Exit ');

    repeat
      k := HalKeyboardGetKey;
      if k = 0 then
        Sleep(10);
    until k <> 0;

    if (k = KEY_ESC) or (k = KEY_CTRL_P) or (k = Ord('q')) or
       (k = Ord('Q')) then
    begin
      SetIsSplashScreen(prevSplash);
      if prevSplash = 0 then
      begin
        HalConsoleSetCursorVis(1);
        RenderAllLines;
      end;
      Exit;
    end;

    if (k >= Ord('0')) and (k <= Ord('9')) then
    begin
      targetSlot := k - Ord('0');
      for i := 0 to numItems - 1 do
      begin
        if activeIndices[i] = targetSlot then
        begin
          selected := i;
          k := KEY_ENTER;
          Break;
        end;
      end;
    end;

    if (k = KEY_ENTER) or (k = 10) then
    begin
      while HalConsoleCheckKey <> 0 do
      begin
        k := HalKeyboardGetKey;
        if (k <> 13) and (k <> 10) and (k <> KEY_ENTER) and (k > 0) then
          Break;
      end;
      slotIdx := activeIndices[selected];
      SetIsSplashScreen(prevSplash);
      res := PluginExecSlot(slotIdx, 0);
      if (res = KEY_CTRL_Q) or (res = 17) then
      begin
        if ModalConfirmSaveChanges <> MODAL_RES_CANCEL then
        begin
          SetExitFlag(1);
          Exit;
        end;
      end;
      if prevSplash = 0 then
      begin
        HalConsoleSetCursorVis(1);
        ClearScreen;
        RenderAllLines;
      end;
      Exit;
    end;

    if k = KEY_UP then
    begin
      if selected = 0 then
        selected := numItems - 1
      else
        Dec(selected);
    end
    else if (k = KEY_DOWN) or (k = KEY_TAB) then
    begin
      selected := (selected + 1) mod numItems;
    end;
  until False;
end;

procedure PluginManagerUi;
var
  activeRows, activeCols, availRows, top, left, width, height: Byte;
  selected, i: Byte;
  k: Byte;
  pathBuf, typeStr, statusStr, nameStr, lineBuf: string;
  marker: Char;
  prevSplash: Byte;
begin
  EnsureInitialized;
  prevSplash := GetIsSplashScreen;
  SetIsSplashScreen(1);
  HalConsoleGetSize(activeRows, activeCols);
  width := 60;
  height := 16;
  availRows := activeRows - 1;
  if availRows > height then
    top := ((availRows - height) div 2) + 1
  else
    top := 1;
  if activeCols > width then
    left := ((activeCols - width) div 2) + 1
  else
    left := 1;

  selected := 0;
  HalConsoleSetCursorVis(0);

  repeat
    ModalDrawFrame(top, left, width, height, 'Plugin Manager');

    ModalDrawRowLeft(top + 3, left, width,
                     '   Slot  Name      Status      Type');

    for i := 0 to PLUGIN_MAX_SLOTS - 1 do
    begin
      typeStr := '---';
      statusStr := '(empty)';
      nameStr := '--------';

      if GPluginSlots[i].active then
      begin
        statusStr := 'Active';
        if GPluginSlots[i].is_builtin then
          typeStr := 'Builtin'
        else
          typeStr := 'Shared Lib';
        if GPluginSlots[i].name <> '' then
          nameStr := GPluginSlots[i].name;
      end;

      if i = selected then
        marker := '>'
      else
        marker := ' ';

      lineBuf := '  ' + marker + '[' + IntToStr(i) + ']   ' +
                 Copy(PadRight(nameStr, 8), 1, 8) + '  ' +
                 Copy(PadRight(statusStr, 10), 1, 10) + '  ' + typeStr;
      ModalDrawRowLeft(top + 4 + i, left, width, lineBuf);
    end;

    ModalDrawHorizBorder(top + 12, left, width);
    ModalDrawRowCentered(top + 13, left, width,
      '[Up/Dn]=Sel  [L]=Load  [U]=Unload  [A]=About  [Q]=Exit');

    repeat
      k := HalKeyboardGetKey;
      if k = 0 then
        Sleep(10);
    until k <> 0;

    if (k = KEY_ESC) or (k = Ord('q')) or (k = Ord('Q')) then
      Break;

    if k = KEY_UP then
    begin
      if selected = 0 then
        selected := PLUGIN_MAX_SLOTS - 1
      else
        Dec(selected);
    end
    else if k = KEY_DOWN then
    begin
      selected := (selected + 1) mod PLUGIN_MAX_SLOTS;
    end
    else if (k >= Ord('0')) and (k <= Ord('7')) then
    begin
      selected := k - Ord('0');
    end
    else if (k = Ord('u')) or (k = Ord('U')) then
    begin
      if GPluginSlots[selected].is_builtin then
        ModalAlert('Protected Slot', 'Built-in plugins cannot be unloaded.', '')
      else
        PluginUnloadSlot(selected);
    end
    else if (k = Ord('l')) or (k = Ord('L')) then
    begin
      pathBuf := '';
      if (ModalPromptText('Load Shared Object', 'Enter .so path:',
                          pathBuf, 128) = KEY_ENTER) and (pathBuf <> '') then
      begin
        if PluginLoadSoIntoSlot(selected, pathBuf) < 0 then
          ModalAlert('Load Failed', 'Could not load shared object.',
                     'Invalid plugin or file not found.');
      end;
    end
    else if (k = Ord('a')) or (k = Ord('A')) then
    begin
      if GPluginSlots[selected].active then
        PluginExecSlot(selected, 1);
    end
    else if (k = KEY_ENTER) or (k = 10) then
    begin
      if GPluginSlots[selected].active then
      begin
        SetIsSplashScreen(prevSplash);
        PluginExecSlot(selected, 0);
        Break;
      end;
    end;
  until False;

  SetIsSplashScreen(prevSplash);
  if prevSplash = 0 then
  begin
    HalConsoleSetCursorVis(1);
    RenderAllLines;
  end;
end;

initialization
  PluginInitRegistry;

finalization
  PluginCleanup;

end.
