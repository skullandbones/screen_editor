with Ada.Unchecked_Deallocation;

package body Se_Buffer is

   type Line_Access is access String;
   procedure Free_Line is new Ada.Unchecked_Deallocation
     (String, Line_Access);

   type Line_Array is array (0 .. 32767) of Line_Access;
   type Line_Array_Access is access Line_Array;

   Lines       : Line_Array_Access := null;
   Total_Lines : Natural := 1;

   Current_Filename_Buf : String (1 .. 256) := (others => ' ');
   Current_Filename_Len : Natural := 0;

   function Buffer_Init return Integer is
   begin
      Buffer_Reset_Empty;
      return 0;
   end Buffer_Init;

   procedure Buffer_Reset_Empty is
   begin
      if Lines /= null then
         for I in 0 .. Total_Lines - 1 loop
            if Lines (I) /= null then
               Free_Line (Lines (I));
            end if;
         end loop;
      else
         Lines := new Line_Array;
      end if;

      for I in Lines'Range loop
         Lines (I) := null;
      end loop;

      Lines (0) := new String'("");
      Total_Lines := 1;

      G_Max_Doc_Lines     := MAX_DOC_LINES_DEFAULT;
      G_View_Top_Row      := 0;
      G_View_Left_Col     := 0;
      G_Cur_Row           := 0;
      G_Cur_Col           := 0;
      G_Target_Vis_Col    := 0;
      G_Insert_Mode       := 1;
      G_File_Modified     := 0;
      G_Active_Line_Len   := 0;
      G_Active_Line_Dirty := 0;
      Current_Filename_Len := 0;
      G_File_Format       := Se_Config.FMT_LINUX;
      G_Is_Loading_File   := 0;
   end Buffer_Reset_Empty;

   procedure Unpack_Line (Row : Natural) is
   begin
      if Lines = null or else Row >= Total_Lines then
         G_Active_Line_Len   := 0;
         G_Active_Line_Dirty := 0;
         return;
      end if;

      if Lines (Row) = null then
         G_Active_Line_Len := 0;
      else
         declare
            S   : constant String := Lines (Row).all;
            Len : constant Natural :=
              Natural'Min (S'Length, Se_Config.MAX_LINE_CHARS);
         begin
            G_Active_Line_Len := Len;
            if Len > 0 then
               G_Active_Line_Buf (1 .. Len) :=
                 S (S'First .. S'First + Len - 1);
            end if;
         end;
      end if;
      G_Active_Line_Dirty := 0;
   end Unpack_Line;

   procedure Pack_Line (Row : Natural) is
   begin
      if G_Active_Line_Dirty = 0 or else Lines = null
        or else Row >= Total_Lines
      then
         return;
      end if;

      if Lines (Row) /= null then
         Free_Line (Lines (Row));
      end if;

      if G_Active_Line_Len = 0 then
         Lines (Row) := new String'("");
      else
         Lines (Row) := new String'
           (G_Active_Line_Buf (1 .. G_Active_Line_Len));
      end if;
      G_Active_Line_Dirty := 0;
   end Pack_Line;

   function Insert_Line_At (Row : Natural; Text : String) return Integer is
      R   : Natural := Row;
      Len : constant Natural :=
        Natural'Min (Text'Length, Se_Config.MAX_LINE_CHARS);
   begin
      if Lines = null or else Total_Lines >= G_Max_Doc_Lines then
         return -1;
      end if;

      if R > Total_Lines then
         R := Total_Lines;
      end if;

      for I in reverse R .. Total_Lines - 1 loop
         Lines (I + 1) := Lines (I);
      end loop;

      if Len = 0 then
         Lines (R) := new String'("");
      else
         Lines (R) := new String'
           (Text (Text'First .. Text'First + Len - 1));
      end if;

      Total_Lines := Total_Lines + 1;
      return 0;
   end Insert_Line_At;

   function Delete_Line_At (Row : Natural) return Integer is
   begin
      if Lines = null or else Row >= Total_Lines then
         return -1;
      end if;

      if Total_Lines <= 1 then
         if Lines (0) /= null then
            Free_Line (Lines (0));
         end if;
         Lines (0) := new String'("");
         Total_Lines := 1;
         return 0;
      end if;

      if Lines (Row) /= null then
         Free_Line (Lines (Row));
      end if;

      for I in Row .. Total_Lines - 2 loop
         Lines (I) := Lines (I + 1);
      end loop;
      Lines (Total_Lines - 1) := null;
      Total_Lines := Total_Lines - 1;
      return 0;
   end Delete_Line_At;

   function Get_Line_Len (Row : Natural) return Natural is
   begin
      if Lines = null or else Row >= Total_Lines then
         return 0;
      end if;
      if Row = G_Cur_Row then
         return G_Active_Line_Len;
      end if;
      if Lines (Row) = null then
         return 0;
      end if;
      return Lines (Row)'Length;
   end Get_Line_Len;

   function Get_Line_Str (Row : Natural) return String is
   begin
      if Lines = null or else Row >= Total_Lines then
         return "";
      end if;
      if Row = G_Cur_Row then
         if G_Active_Line_Len = 0 then
            return "";
         else
            return G_Active_Line_Buf (1 .. G_Active_Line_Len);
         end if;
      end if;
      if Lines (Row) = null then
         return "";
      end if;
      return Lines (Row).all;
   end Get_Line_Str;

   procedure Set_Line_Str (Row : Natural; Text : String) is
      Len : constant Natural :=
        Natural'Min (Text'Length, Se_Config.MAX_LINE_CHARS);
   begin
      if Lines = null or else Row >= Total_Lines then
         return;
      end if;
      if Lines (Row) /= null then
         Free_Line (Lines (Row));
      end if;
      if Len = 0 then
         Lines (Row) := new String'("");
      else
         Lines (Row) := new String'
           (Text (Text'First .. Text'First + Len - 1));
      end if;
   end Set_Line_Str;

   function Get_Total_Lines return Natural is
   begin
      return Total_Lines;
   end Get_Total_Lines;

   procedure Get_Cur_Pos (Row, Col : out Natural) is
   begin
      Row := G_Cur_Row;
      Col := G_Cur_Col;
   end Get_Cur_Pos;

   procedure Set_Cur_Pos (Row, Col : Natural) is
   begin
      G_Cur_Row := Row;
      G_Cur_Col := Col;
   end Set_Cur_Pos;

   function Get_Current_Filename return String is
   begin
      if Current_Filename_Len = 0 then
         return "";
      else
         return Current_Filename_Buf (1 .. Current_Filename_Len);
      end if;
   end Get_Current_Filename;

   procedure Set_Current_Filename (Name : String) is
      Len : constant Natural :=
        Natural'Min (Name'Length, Current_Filename_Buf'Length);
   begin
      Current_Filename_Len := Len;
      if Len > 0 then
         Current_Filename_Buf (1 .. Len) :=
           Name (Name'First .. Name'First + Len - 1);
      end if;
   end Set_Current_Filename;

end Se_Buffer;
