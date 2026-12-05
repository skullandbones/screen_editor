unit SeConfig;

{$mode objfpc}{$H+}

interface

const
  SE_VERSION_STR = 'v1.4.0';

  COLS_80 = 80;
  ROWS_24 = 24;
  TEXT_ROWS_24 = 23;

  COLS_120 = 120;
  ROWS_40 = 40;

  MODE_80X24 = 0;
  MODE_120X40 = 1;
  MODE_NATIVE = 2;

  MAX_LINE_CHARS = 1000;
  MAX_INPUT_LINE_CHARS = 1000;
  MAX_FILENAME_LEN = 256;

  KEY_CTRL_A = $01;
  KEY_CTRL_B = $02;
  KEY_CTRL_C = $03;
  KEY_CTRL_D = $04;
  KEY_CTRL_E = $05;
  KEY_CTRL_F = $06;
  KEY_CTRL_G = $07;
  KEY_TAB    = $09;
  KEY_CTRL_K = $0B;
  KEY_CTRL_L = $0C;
  KEY_ENTER  = $0D;
  KEY_CTRL_N = $0E;
  KEY_CTRL_O = $0F;
  KEY_CTRL_P = $10;
  KEY_CTRL_Q = $11;
  KEY_CTRL_R = $12;
  KEY_CTRL_S = $13;
  KEY_CTRL_T = $14;
  KEY_CTRL_U = $15;
  KEY_CTRL_V = $16;
  KEY_CTRL_W = $17;
  KEY_CTRL_X = $18;
  KEY_CTRL_Y = $19;
  KEY_CTRL_Z = $1A;
  KEY_ESC    = $1B;
  KEY_BS     = $7F;
  KEY_BS_ALT = $08;

  KEY_UP     = $80;
  KEY_DOWN   = $81;
  KEY_LEFT   = $82;
  KEY_RIGHT  = $83;
  KEY_HOME   = $84;
  KEY_END    = $85;
  KEY_PGUP   = $86;
  KEY_PGDN   = $87;
  KEY_DEL    = $88;
  KEY_INS    = $89;
  KEY_SHIFT_UP    = $8A;
  KEY_SHIFT_DOWN  = $8B;
  KEY_SHIFT_LEFT  = $8C;
  KEY_SHIFT_RIGHT = $8D;

  FMT_CPM   = 0;
  FMT_LINUX = 1;

  RAMDRV_MODE_OVERWRITE = 0;
  RAMDRV_MODE_PROTECTED = 1;
  RAMDRV_MODE_HIBERNATE = 2;
  RAMDRV_MODE_DISABLED  = 3;

  PLUGIN_MODE_AUTOLOAD = 0;
  PLUGIN_MODE_ONDEMAND = 1;
  PLUGIN_MODE_DISABLED = 2;

  CONFIG_FILENAME = 'SE.CFG';

type
  TSeConfig = record
    screen_mode: Byte;
    tab_width: Byte;
    lines_mode: Byte;
    ramdrive_mode: Byte;
    plugin_mode: Byte;
    auto_indent: Byte;
    config_loaded: Byte;
  end;

var
  GConfig: TSeConfig;

procedure ConfigInitDefaults;
function ConfigLoadFile(const APath: string): Integer;
function ConfigSaveFile(const APath: string): Integer;
function ConfigLoad: Integer;
function ConfigSave: Integer;

implementation

uses
  SysUtils, Classes;

procedure ConfigInitDefaults;
begin
  GConfig.screen_mode := MODE_80X24;
  GConfig.tab_width := 8;
  GConfig.lines_mode := 0;
  GConfig.ramdrive_mode := RAMDRV_MODE_PROTECTED;
  GConfig.plugin_mode := PLUGIN_MODE_AUTOLOAD;
  GConfig.auto_indent := 1;
  GConfig.config_loaded := 0;
end;

function ConfigLoadFile(const APath: string): Integer;
var
  lines: TStringList;
  i, eqPos: Integer;
  line, key, val: string;
begin
  if not FileExists(APath) then
    Exit(-1);

  lines := TStringList.Create;
  try
    try
      lines.LoadFromFile(APath);
    except
      Exit(-1);
    end;

    for i := 0 to lines.Count - 1 do
    begin
      line := Trim(lines[i]);
      if (line = '') or (line[1] = '#') or (line[1] = ';') then
        Continue;
      eqPos := Pos('=', line);
      if eqPos > 0 then
      begin
        key := UpperCase(Trim(Copy(line, 1, eqPos - 1)));
        val := UpperCase(Trim(Copy(line, eqPos + 1, Length(line) - eqPos)));

        if (key = 'SCREEN') or (key = 'GEOMETRY') then
        begin
          if (val = '80X24') or (val = '0') then
            GConfig.screen_mode := MODE_80X24
          else if (val = '120X40') or (val = '1') then
            GConfig.screen_mode := MODE_120X40
          else if (val = 'NATIVE') or (val = '2') then
            GConfig.screen_mode := MODE_NATIVE;
        end
        else if (key = 'TAB') or (key = 'TABS') or (key = 'TAB_WIDTH') then
        begin
          if val = '4' then
            GConfig.tab_width := 4
          else if val = '8' then
            GConfig.tab_width := 8;
        end
        else if (key = 'LINES') or (key = 'MAX_LINES') then
        begin
          if (val = '16K') or (val = '16384') or (val = '0') then
            GConfig.lines_mode := 0
          else if (val = '32K') or (val = '32768') or (val = '1') then
            GConfig.lines_mode := 1;
        end
        else if key = 'RAMDRIVE' then
        begin
          if (val = 'OVERWRITE') or (val = 'OVR') or (val = '0') then
            GConfig.ramdrive_mode := RAMDRV_MODE_OVERWRITE
          else if (val = 'PROTECT') or (val = 'PROTECTED') or
                  (val = 'PRESERVE') or (val = 'PROT') or (val = '1') then
            GConfig.ramdrive_mode := RAMDRV_MODE_PROTECTED
          else if (val = 'HIBERNATE') or (val = 'HIB') or (val = '2') then
            GConfig.ramdrive_mode := RAMDRV_MODE_HIBERNATE
          else if (val = 'DISABLE') or (val = 'DISABLED') or
                  (val = 'NONE') or (val = 'OFF') or (val = '3') then
            GConfig.ramdrive_mode := RAMDRV_MODE_DISABLED;
        end
        else if (key = 'PLUGIN') or (key = 'PLUGINS') then
        begin
          if (val = 'AUTOLOAD') or (val = 'AUTO') or (val = '0') then
            GConfig.plugin_mode := PLUGIN_MODE_AUTOLOAD
          else if (val = 'ONDEMAND') or (val = 'DEMAND') or (val = '1') then
            GConfig.plugin_mode := PLUGIN_MODE_ONDEMAND
          else if (val = 'DISABLED') or (val = 'DISABLE') or
                  (val = 'OFF') or (val = '2') then
            GConfig.plugin_mode := PLUGIN_MODE_DISABLED;
        end
        else if key = 'AUTO_INDENT' then
        begin
          if StrToIntDef(val, 1) <> 0 then
            GConfig.auto_indent := 1
          else
            GConfig.auto_indent := 0;
        end;
      end;
    end;
    GConfig.config_loaded := 1;
    Result := 0;
  finally
    lines.Free;
  end;
end;

function ConfigSaveFile(const APath: string): Integer;
var
  screenStr, linesStr, ramStr, plugStr: string;
  data: string;
  fs: TFileStream;
begin
  case GConfig.screen_mode of
    MODE_80X24: screenStr := '80X24';
    MODE_NATIVE: screenStr := 'NATIVE';
  else
    screenStr := '120X40';
  end;

  if GConfig.lines_mode <> 0 then
    linesStr := '32K'
  else
    linesStr := '16K';

  case GConfig.ramdrive_mode of
    RAMDRV_MODE_OVERWRITE: ramStr := 'OVR';
    RAMDRV_MODE_HIBERNATE: ramStr := 'HIB';
    RAMDRV_MODE_DISABLED: ramStr := 'OFF';
  else
    ramStr := 'PROT';
  end;

  case GConfig.plugin_mode of
    PLUGIN_MODE_ONDEMAND: plugStr := 'DEMAND';
    PLUGIN_MODE_DISABLED: plugStr := 'DISABLED';
  else
    plugStr := 'AUTO';
  end;

  data := 'SCREEN=' + screenStr + #13#10 +
          'TAB=' + IntToStr(GConfig.tab_width) + #13#10 +
          'LINES=' + linesStr + #13#10 +
          'RAMDRIVE=' + ramStr + #13#10 +
          'PLUGIN=' + plugStr + #13#10 +
          'AUTO_INDENT=' + IntToStr(GConfig.auto_indent) + #13#10;

  try
    fs := TFileStream.Create(APath, fmCreate);
    try
      if Length(data) > 0 then
        fs.WriteBuffer(data[1], Length(data));
      GConfig.config_loaded := 1;
      Result := 0;
    finally
      fs.Free;
    end;
  except
    Result := -1;
  end;
end;

function ConfigLoad: Integer;
begin
  Result := ConfigLoadFile(CONFIG_FILENAME);
end;

function ConfigSave: Integer;
begin
  Result := ConfigSaveFile(CONFIG_FILENAME);
end;

initialization
  ConfigInitDefaults;

end.
