package Se_Config is
   SE_VERSION_STR : constant String := "v1.3.0";

   COLS_80       : constant := 80;
   ROWS_24       : constant := 24;
   TEXT_ROWS_24  : constant := 23;

   COLS_120      : constant := 120;
   ROWS_40       : constant := 40;

   MODE_80X24    : constant := 0;
   MODE_120X40   : constant := 1;
   MODE_NATIVE   : constant := 2;

   MAX_LINE_CHARS       : constant := 1000;
   MAX_INPUT_LINE_CHARS : constant := 1000;
   MAX_FILENAME_LEN     : constant := 64;

   KEY_CTRL_A    : constant := 16#01#;
   KEY_CTRL_B    : constant := 16#02#;
   KEY_CTRL_C    : constant := 16#03#;
   KEY_CTRL_D    : constant := 16#04#;
   KEY_CTRL_E    : constant := 16#05#;
   KEY_CTRL_F    : constant := 16#06#;
   KEY_CTRL_G    : constant := 16#07#;
   KEY_BS_ALT    : constant := 16#08#;
   KEY_TAB       : constant := 16#09#;
   KEY_CTRL_K    : constant := 16#0B#;
   KEY_CTRL_L    : constant := 16#0C#;
   KEY_ENTER     : constant := 16#0D#;
   KEY_CTRL_N    : constant := 16#0E#;
   KEY_CTRL_O    : constant := 16#0F#;
   KEY_CTRL_P    : constant := 16#10#;
   KEY_CTRL_Q    : constant := 16#11#;
   KEY_CTRL_R    : constant := 16#12#;
   KEY_CTRL_S    : constant := 16#13#;
   KEY_CTRL_T    : constant := 16#14#;
   KEY_CTRL_U    : constant := 16#15#;
   KEY_CTRL_V    : constant := 16#16#;
   KEY_CTRL_W    : constant := 16#17#;
   KEY_CTRL_X    : constant := 16#18#;
   KEY_CTRL_Y    : constant := 16#19#;
   KEY_CTRL_Z    : constant := 16#1A#;
   KEY_ESC       : constant := 16#1B#;
   KEY_BS        : constant := 16#7F#;

   KEY_UP        : constant := 16#80#;
   KEY_DOWN      : constant := 16#81#;
   KEY_LEFT      : constant := 16#82#;
   KEY_RIGHT     : constant := 16#83#;
   KEY_HOME      : constant := 16#84#;
   KEY_END       : constant := 16#85#;
   KEY_PGUP      : constant := 16#86#;
   KEY_PGDN      : constant := 16#87#;
   KEY_DEL       : constant := 16#88#;
   KEY_INS       : constant := 16#89#;
   KEY_SHIFT_UP    : constant := 16#8A#;
   KEY_SHIFT_DOWN  : constant := 16#8B#;
   KEY_SHIFT_LEFT  : constant := 16#8C#;
   KEY_SHIFT_RIGHT : constant := 16#8D#;

   FMT_CPM       : constant := 0;
   FMT_LINUX     : constant := 1;

   RAMDRV_MODE_OVERWRITE : constant := 0;
   RAMDRV_MODE_PROTECTED : constant := 1;
   RAMDRV_MODE_HIBERNATE : constant := 2;
   RAMDRV_MODE_DISABLED  : constant := 3;

   PLUGIN_MODE_AUTOLOAD  : constant := 0;
   PLUGIN_MODE_ONDEMAND  : constant := 1;
   PLUGIN_MODE_DISABLED  : constant := 2;

   CONFIG_FILENAME : constant String := "SE.CFG";

   type Byte is mod 256;

   type Config_Record is record
      Screen_Mode   : Natural := MODE_80X24;
      Tab_Width     : Positive := 8;
      Lines_Mode    : Natural := 0;
      Ramdrive_Mode : Natural := RAMDRV_MODE_PROTECTED;
      Plugin_Mode   : Natural := PLUGIN_MODE_AUTOLOAD;
      Auto_Indent   : Natural := 1;
      Config_Loaded : Natural := 0;
   end record;

   G_Config : Config_Record;

   procedure Config_Init_Defaults;
   function Config_Load_File (Path : String) return Integer;
   function Config_Save_File (Path : String) return Integer;
   function Config_Load return Integer;
   function Config_Save return Integer;

end Se_Config;
