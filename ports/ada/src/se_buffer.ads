with Se_Config;

package Se_Buffer is

   MAX_DOC_LINES_DEFAULT : constant := 32768;

   G_Max_Doc_Lines       : Natural := MAX_DOC_LINES_DEFAULT;
   G_View_Top_Row        : Natural := 0;
   G_View_Left_Col       : Natural := 0;
   G_Cur_Row             : Natural := 0;
   G_Cur_Col             : Natural := 0;
   G_Target_Vis_Col      : Natural := 0;
   G_Insert_Mode         : Natural := 1;
   G_File_Modified       : Natural := 0;
   G_Active_Line_Buf     : String (1 .. Se_Config.MAX_LINE_CHARS);
   G_Active_Line_Len     : Natural := 0;
   G_Active_Line_Dirty   : Natural := 0;
   G_File_Format         : Natural := Se_Config.FMT_LINUX;
   G_Is_Loading_File     : Natural := 0;

   function Buffer_Init return Integer;
   procedure Buffer_Reset_Empty;

   procedure Unpack_Line (Row : Natural);
   procedure Pack_Line (Row : Natural);

   function Insert_Line_At (Row : Natural; Text : String) return Integer;
   function Delete_Line_At (Row : Natural) return Integer;

   function Get_Line_Len (Row : Natural) return Natural;
   function Get_Line_Str (Row : Natural) return String;
   procedure Set_Line_Str (Row : Natural; Text : String);

   function Get_Total_Lines return Natural;
   procedure Get_Cur_Pos (Row, Col : out Natural);
   procedure Set_Cur_Pos (Row, Col : Natural);

   function Get_Current_Filename return String;
   procedure Set_Current_Filename (Name : String);

end Se_Buffer;
