with Se_Config;

package Se_Hal is

   ATTR_NORMAL  : constant := 0;
   ATTR_INVERSE : constant := 1;
   ATTR_DIM     : constant := 2;
   ATTR_BOLD    : constant := 3;

   MAX_DIR_FILES : constant := 256;

   type String_Array is array (1 .. MAX_DIR_FILES) of String (1 .. 64);
   type String_Array_Lens is array (1 .. MAX_DIR_FILES) of Natural;

   G_Resize_Pending : Boolean := False;

   procedure Hal_Console_Init;
   procedure Hal_Console_Cleanup;
   procedure Hal_Console_Flush;
   procedure Hal_Console_Clear;
   procedure Hal_Console_Clear_Eol;
   procedure Hal_Console_Locate (Row, Col : Positive);
   procedure Hal_Console_Set_Attr (Attr : Natural);
   procedure Hal_Console_Set_Cursor_Vis (Vis : Natural);
   procedure Hal_Console_Get_Native_Size (Rows, Cols : out Natural);
   procedure Hal_Console_Get_Size (Rows, Cols : out Natural);
   procedure Hal_Console_Putc (C : Character);
   procedure Hal_Console_Puts (S : String);

   function Hal_Keyboard_Get_Key return Natural;
   function Hal_Keyboard_Check_Key return Natural;

   function Hal_Storage_Get_Free_Kb return Natural;
   function Hal_Storage_File_Exists (Filename : String) return Boolean;
   function Hal_Storage_Delete_File (Path : String) return Boolean;
   function Hal_Storage_Delete_Dir (Path : String) return Boolean;
   function Hal_Storage_Rename (Old_Path, New_Path : String) return Boolean;
   function Hal_Storage_Copy_File (Src_Path, Dst_Path : String) return Boolean;
   function Hal_Storage_Create_Dir (Path : String) return Boolean;
   procedure Hal_Storage_List_Dir
     (Path  : String;
      Names : out String_Array;
      Lens  : out String_Array_Lens;
      Count : out Natural);

end Se_Hal;
