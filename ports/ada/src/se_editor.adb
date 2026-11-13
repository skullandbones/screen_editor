with Ada.Characters.Handling;
with Ada.Strings.Fixed;
with Se_Config;
with Se_Buffer;
with Se_Hal;
with Se_Block;
with Se_File_Io;
with Se_Search;
with Se_Beautify;
with Se_Plugin_Mgr;
with Se_Ui_Modal;
with Se_Ui_Browser;
with Se_Ui_Render;

package body Se_Editor is

   use Ada.Characters.Handling;
   use Ada.Strings.Fixed;

   procedure Editor_Sync_Geometry is
      Rows, Cols : Natural;
   begin
      Se_Hal.Hal_Console_Get_Size (Rows, Cols);
      if Rows < 10 then Rows := Se_Config.ROWS_24; end if;
      if Cols < 40 then Cols := Se_Config.COLS_80; end if;
   end Editor_Sync_Geometry;

   procedure Editor_Apply_Winch is
      NR, NC : Natural;
   begin
      Se_Hal.Hal_Console_Get_Native_Size (NR, NC);
      if Se_Config.G_Config.Screen_Mode = Se_Config.MODE_NATIVE then
         if NR < Se_Config.ROWS_24 then NR := Se_Config.ROWS_24; end if;
         if NC < Se_Config.COLS_80 then NC := Se_Config.COLS_80; end if;
      end if;
      Constrain_Cursor_Viewport;
   end Editor_Apply_Winch;

   procedure Adjust_Col_To_Target is
      Tab_W    : constant Positive := Se_Config.G_Config.Tab_Width;
      Target   : constant Natural := Se_Buffer.G_Target_Vis_Col;
      Vis_Acc  : Natural := 0;
      Char_Idx : Natural := 0;
      Line_Len : constant Natural := Se_Buffer.G_Active_Line_Len;
      Spaces   : Natural;
   begin
      while Char_Idx < Line_Len and then Vis_Acc < Target loop
         if Se_Buffer.G_Active_Line_Buf (Char_Idx + 1) = Character'Val (9) then
            Spaces := Tab_W - (Vis_Acc mod Tab_W);
            Vis_Acc := Vis_Acc + Spaces;
            Char_Idx := Char_Idx + 1;
         else
            Vis_Acc := Vis_Acc + 1;
            Char_Idx := Char_Idx + 1;
         end if;
      end loop;
      Se_Buffer.G_Cur_Col := Char_Idx;
   end Adjust_Col_To_Target;

   procedure Constrain_Cursor_Viewport is
      Rows, Cols   : Natural;
      Text_Rows    : Natural;
      Max_Vis_Row  : Natural;
      Tot          : constant Natural := Se_Buffer.Get_Total_Lines;
   begin
      Se_Hal.Hal_Console_Get_Size (Rows, Cols);
      Text_Rows := Rows - 1;
      if Tot = 0 then
         return;
      end if;

      if Text_Rows > 1 then
         Max_Vis_Row := Se_Buffer.G_View_Top_Row + Text_Rows - 1;
      else
         Max_Vis_Row := Se_Buffer.G_View_Top_Row;
      end if;

      if Max_Vis_Row >= Tot then
         Max_Vis_Row := Tot - 1;
      end if;

      if Se_Buffer.G_Cur_Row > Max_Vis_Row then
         Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);
         Se_Buffer.G_Cur_Row := Max_Vis_Row;
         Se_Buffer.Unpack_Line (Se_Buffer.G_Cur_Row);
      end if;

      if Se_Buffer.G_Cur_Row < Se_Buffer.G_View_Top_Row then
         Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);
         Se_Buffer.G_Cur_Row := Se_Buffer.G_View_Top_Row;
         Se_Buffer.Unpack_Line (Se_Buffer.G_Cur_Row);
      end if;

      Adjust_Col_To_Target;
   end Constrain_Cursor_Viewport;

   procedure Editor_Init is
   begin
      Editor_Apply_Winch;
      Se_Ui_Render.Set_Is_Splash_Screen (1);
      Se_Ui_Render.Set_Exit_Flag (0);
      Se_Block.Set_Block_Bounds (Se_Block.BLOCK_MODE_OFF, 0, 0, 0, 0);
   end Editor_Init;

   function Calc_Visual_Col return Natural is
      Tab_W   : constant Positive := Se_Config.G_Config.Tab_Width;
      Max_Idx : constant Natural :=
        Natural'Min (Se_Buffer.G_Cur_Col, Se_Buffer.G_Active_Line_Len);
      Vis     : Natural := 0;
      Spaces  : Natural;
   begin
      if Max_Idx > 0 then
         for I in 1 .. Max_Idx loop
            if Se_Buffer.G_Active_Line_Buf (I) = Character'Val (9) then
               Spaces := Tab_W - (Vis mod Tab_W);
               Vis := Vis + Spaces;
            else
               Vis := Vis + 1;
            end if;
         end loop;
      end if;

      return Natural'Min (Vis, Se_Config.MAX_LINE_CHARS);
   end Calc_Visual_Col;

   function Update_Horizontal_Pan return Natural is
      Vis_Col    : constant Natural := Calc_Visual_Col;
      Rows, Cols : Natural;
      View_Width : Natural;
      View_Right : Natural;
      Old_Pan    : constant Natural := Se_Buffer.G_View_Left_Col;
   begin
      Se_Hal.Hal_Console_Get_Size (Rows, Cols);
      View_Width := Cols;
      if View_Width = 0 then
         View_Width := Se_Config.COLS_80;
      end if;

      View_Right := Se_Buffer.G_View_Left_Col + View_Width;

      -- Lookahead edge trigger per Section 6.6
      if Vis_Col = View_Right - 1 and then
         Se_Buffer.G_Cur_Col < Se_Buffer.G_Active_Line_Len and then
         Se_Buffer.G_Cur_Col + 1 < Se_Buffer.G_Active_Line_Len
      then
         Se_Buffer.G_View_Left_Col := Se_Buffer.G_View_Left_Col + 40;
         View_Right := Se_Buffer.G_View_Left_Col + View_Width;
      end if;

      while Vis_Col >= View_Right loop
         Se_Buffer.G_View_Left_Col := Se_Buffer.G_View_Left_Col + 40;
         View_Right := Se_Buffer.G_View_Left_Col + View_Width;
      end loop;

      if Se_Buffer.G_View_Left_Col > 0 and then
         Vis_Col <= Se_Buffer.G_View_Left_Col
      then
         if Vis_Col > 0 then
            Se_Buffer.G_View_Left_Col := ((Vis_Col - 1) / 40) * 40;
         else
            Se_Buffer.G_View_Left_Col := 0;
         end if;
      end if;

      if Se_Buffer.G_View_Left_Col /= Old_Pan then
         return 1;
      else
         return 0;
      end if;
   end Update_Horizontal_Pan;

   procedure Move_Up is
      New_Row  : Natural;
      Scrolled : Boolean := False;
      Panned   : Boolean;
   begin
      if Se_Buffer.G_Cur_Row = 0 then
         Se_Ui_Render.Render_Status_Bar;
         Se_Ui_Render.Locate_Cursor;
         return;
      end if;

      Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);
      New_Row := Se_Buffer.G_Cur_Row - 1;
      Se_Buffer.G_Cur_Row := New_Row;
      if New_Row < Se_Buffer.G_View_Top_Row then
         Se_Buffer.G_View_Top_Row := New_Row;
         Scrolled := True;
      end if;

      Se_Buffer.Unpack_Line (New_Row);
      Adjust_Col_To_Target;
      Panned := (Update_Horizontal_Pan /= 0);

      if Scrolled or else Panned or else
         Se_Block.Get_Block_Mode = Se_Block.BLOCK_MODE_SELECTING
      then
         Se_Ui_Render.Render_All_Lines;
      else
         Se_Ui_Render.Render_Status_Bar;
         Se_Ui_Render.Locate_Cursor;
      end if;
   end Move_Up;

   procedure Move_Down is
      Tot        : constant Natural := Se_Buffer.Get_Total_Lines;
      New_Row    : Natural;
      Rows, Cols : Natural;
      Text_Rows  : Natural;
      Scrolled   : Boolean := False;
      Panned     : Boolean;
   begin
      if Se_Buffer.G_Cur_Row + 1 >= Tot then
         Se_Ui_Render.Render_Status_Bar;
         Se_Ui_Render.Locate_Cursor;
         return;
      end if;

      Se_Hal.Hal_Console_Get_Size (Rows, Cols);
      Text_Rows := Rows - 1;

      Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);
      New_Row := Se_Buffer.G_Cur_Row + 1;
      Se_Buffer.G_Cur_Row := New_Row;
      if New_Row >= Se_Buffer.G_View_Top_Row + Text_Rows then
         Se_Buffer.G_View_Top_Row := New_Row + 1 - Text_Rows;
         Scrolled := True;
      end if;

      Se_Buffer.Unpack_Line (New_Row);
      Adjust_Col_To_Target;
      Panned := (Update_Horizontal_Pan /= 0);

      if Scrolled or else Panned or else
         Se_Block.Get_Block_Mode = Se_Block.BLOCK_MODE_SELECTING
      then
         Se_Ui_Render.Render_All_Lines;
      else
         Se_Ui_Render.Render_Status_Bar;
         Se_Ui_Render.Locate_Cursor;
      end if;
   end Move_Down;

   procedure Move_Left is
      New_Row  : Natural;
      Scrolled : Boolean := False;
   begin
      if Se_Buffer.G_Cur_Col > 0 then
         Se_Buffer.G_Cur_Col := Se_Buffer.G_Cur_Col - 1;
         Se_Buffer.G_Target_Vis_Col := Calc_Visual_Col;
         if Update_Horizontal_Pan /= 0 or else
            Se_Block.Get_Block_Mode = Se_Block.BLOCK_MODE_SELECTING
         then
            Se_Ui_Render.Render_All_Lines;
         else
            Se_Ui_Render.Render_Status_Bar;
            Se_Ui_Render.Locate_Cursor;
         end if;
      elsif Se_Buffer.G_Cur_Row > 0 then
         Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);
         New_Row := Se_Buffer.G_Cur_Row - 1;
         Se_Buffer.G_Cur_Row := New_Row;
         if New_Row < Se_Buffer.G_View_Top_Row then
            Se_Buffer.G_View_Top_Row := New_Row;
            Scrolled := True;
         end if;
         Se_Buffer.Unpack_Line (New_Row);
         Se_Buffer.G_Cur_Col := Se_Buffer.G_Active_Line_Len;
         Se_Buffer.G_Target_Vis_Col := Calc_Visual_Col;
         if Update_Horizontal_Pan /= 0 or else Scrolled or else
            Se_Block.Get_Block_Mode = Se_Block.BLOCK_MODE_SELECTING
         then
            Se_Ui_Render.Render_All_Lines;
         else
            Se_Ui_Render.Render_Status_Bar;
            Se_Ui_Render.Locate_Cursor;
         end if;
      else
         Se_Ui_Render.Render_Status_Bar;
         Se_Ui_Render.Locate_Cursor;
      end if;
   end Move_Left;

   procedure Move_Right is
      Tot        : constant Natural := Se_Buffer.Get_Total_Lines;
      New_Row    : Natural;
      Rows, Cols : Natural;
      Text_Rows  : Natural;
      Scrolled   : Boolean := False;
   begin
      if Se_Buffer.G_Cur_Col < Se_Buffer.G_Active_Line_Len then
         Se_Buffer.G_Cur_Col := Se_Buffer.G_Cur_Col + 1;
         Se_Buffer.G_Target_Vis_Col := Calc_Visual_Col;
         if Update_Horizontal_Pan /= 0 or else
            Se_Block.Get_Block_Mode = Se_Block.BLOCK_MODE_SELECTING
         then
            Se_Ui_Render.Render_All_Lines;
         else
            Se_Ui_Render.Render_Status_Bar;
            Se_Ui_Render.Locate_Cursor;
         end if;
      elsif Se_Buffer.G_Cur_Row + 1 < Tot then
         Se_Hal.Hal_Console_Get_Size (Rows, Cols);
         Text_Rows := Rows - 1;
         Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);
         New_Row := Se_Buffer.G_Cur_Row + 1;
         Se_Buffer.G_Cur_Row := New_Row;
         Se_Buffer.G_Cur_Col := 0;
         Se_Buffer.G_Target_Vis_Col := 0;
         if New_Row >= Se_Buffer.G_View_Top_Row + Text_Rows then
            Se_Buffer.G_View_Top_Row := New_Row + 1 - Text_Rows;
            Scrolled := True;
         end if;
         Se_Buffer.Unpack_Line (New_Row);
         if Update_Horizontal_Pan /= 0 or else Scrolled or else
            Se_Block.Get_Block_Mode = Se_Block.BLOCK_MODE_SELECTING
         then
            Se_Ui_Render.Render_All_Lines;
         else
            Se_Ui_Render.Render_Status_Bar;
            Se_Ui_Render.Locate_Cursor;
         end if;
      else
         Se_Ui_Render.Render_Status_Bar;
         Se_Ui_Render.Locate_Cursor;
      end if;
   end Move_Right;

   procedure Page_Up is
      Rows, Cols : Natural;
      Text_Rows  : Natural;
      Shift      : Natural;
   begin
      Se_Hal.Hal_Console_Get_Size (Rows, Cols);
      Text_Rows := Rows - 1;
      Shift := (if Text_Rows > 1 then Text_Rows - 1 else 1);

      Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);
      if Se_Buffer.G_Cur_Row > Shift then
         Se_Buffer.G_Cur_Row := Se_Buffer.G_Cur_Row - Shift;
      else
         Se_Buffer.G_Cur_Row := 0;
      end if;

      if Se_Buffer.G_View_Top_Row > Shift then
         Se_Buffer.G_View_Top_Row := Se_Buffer.G_View_Top_Row - Shift;
      else
         Se_Buffer.G_View_Top_Row := 0;
      end if;

      Se_Buffer.Unpack_Line (Se_Buffer.G_Cur_Row);
      Adjust_Col_To_Target;
      Se_Ui_Render.Render_All_Lines;
   end Page_Up;

   procedure Page_Down is
      Rows, Cols : Natural;
      Text_Rows  : Natural;
      Shift      : Natural;
      Tot        : constant Natural := Se_Buffer.Get_Total_Lines;
   begin
      Se_Hal.Hal_Console_Get_Size (Rows, Cols);
      Text_Rows := Rows - 1;
      Shift := (if Text_Rows > 1 then Text_Rows - 1 else 1);

      Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);
      if Se_Buffer.G_Cur_Row + Shift < Tot then
         Se_Buffer.G_Cur_Row := Se_Buffer.G_Cur_Row + Shift;
      elsif Tot > 0 then
         Se_Buffer.G_Cur_Row := Tot - 1;
      end if;

      if Se_Buffer.G_View_Top_Row + Shift < Tot then
         Se_Buffer.G_View_Top_Row := Se_Buffer.G_View_Top_Row + Shift;
      end if;

      Se_Buffer.Unpack_Line (Se_Buffer.G_Cur_Row);
      Adjust_Col_To_Target;
      Se_Ui_Render.Render_All_Lines;
   end Page_Down;

   procedure Do_Ctrl_A_Home is
   begin
      Se_Buffer.G_Cur_Col := 0;
      Se_Buffer.G_Target_Vis_Col := 0;
      if Update_Horizontal_Pan /= 0 or else
         Se_Block.Get_Block_Mode = Se_Block.BLOCK_MODE_SELECTING
      then
         Se_Ui_Render.Render_All_Lines;
      else
         Se_Ui_Render.Render_Status_Bar;
         Se_Ui_Render.Locate_Cursor;
      end if;
   end Do_Ctrl_A_Home;

   procedure Do_Ctrl_E_End is
   begin
      Se_Buffer.G_Cur_Col := Se_Buffer.G_Active_Line_Len;
      Se_Buffer.G_Target_Vis_Col := Calc_Visual_Col;
      if Update_Horizontal_Pan /= 0 or else
         Se_Block.Get_Block_Mode = Se_Block.BLOCK_MODE_SELECTING
      then
         Se_Ui_Render.Render_All_Lines;
      else
         Se_Ui_Render.Render_Status_Bar;
         Se_Ui_Render.Locate_Cursor;
      end if;
   end Do_Ctrl_E_End;

   procedure Do_Ctrl_T_Top is
   begin
      Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);
      Se_Buffer.G_Cur_Row := 0;
      Se_Buffer.G_Cur_Col := 0;
      Se_Buffer.G_Target_Vis_Col := 0;
      Se_Buffer.G_View_Top_Row := 0;
      Se_Buffer.G_View_Left_Col := 0;
      Se_Buffer.Unpack_Line (0);
      Se_Ui_Render.Render_All_Lines;
   end Do_Ctrl_T_Top;

   procedure Do_Ctrl_G_Bottom is
      Tot        : constant Natural := Se_Buffer.Get_Total_Lines;
      New_Row    : constant Natural := (if Tot > 0 then Tot - 1 else 0);
      Rows, Cols : Natural;
      Text_Rows  : Natural;
   begin
      Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);
      Se_Hal.Hal_Console_Get_Size (Rows, Cols);
      Text_Rows := Rows - 1;

      Se_Buffer.G_Cur_Row := New_Row;
      Se_Buffer.G_Cur_Col := 0;
      Se_Buffer.G_Target_Vis_Col := 0;
      Se_Buffer.G_View_Left_Col := 0;
      if Tot > Text_Rows then
         Se_Buffer.G_View_Top_Row := Tot - Text_Rows;
      else
         Se_Buffer.G_View_Top_Row := 0;
      end if;

      Se_Buffer.Unpack_Line (New_Row);
      Se_Ui_Render.Render_All_Lines;
   end Do_Ctrl_G_Bottom;

   procedure Editor_Jump_To_Line (Target : Natural) is
      Tot        : constant Natural := Se_Buffer.Get_Total_Lines;
      Clamped    : Natural;
      New_Row    : Natural;
      Rows, Cols : Natural;
      Text_Rows  : Natural;
      Half       : Natural;
      Dum        : Natural;
   begin
      if Target = 0 or else Tot = 0 then
         return;
      end if;

      Se_Hal.Hal_Console_Get_Size (Rows, Cols);
      Text_Rows := Rows - 1;
      Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);

      Clamped := Natural'Min (Target, Tot);
      New_Row := Clamped - 1;

      Se_Buffer.G_Cur_Row := New_Row;
      Se_Buffer.G_Cur_Col := 0;
      Se_Buffer.G_Target_Vis_Col := 0;
      Se_Buffer.G_View_Left_Col := 0;

      if Se_Buffer.G_Cur_Row < Se_Buffer.G_View_Top_Row or else
         Se_Buffer.G_Cur_Row >= Se_Buffer.G_View_Top_Row + Text_Rows
      then
         Half := Text_Rows / 2;
         if Se_Buffer.G_Cur_Row > Half then
            Se_Buffer.G_View_Top_Row := Se_Buffer.G_Cur_Row - Half;
         else
            Se_Buffer.G_View_Top_Row := 0;
         end if;
      end if;

      Se_Buffer.Unpack_Line (New_Row);
      Dum := Update_Horizontal_Pan;
      pragma Unreferenced (Dum);
   end Editor_Jump_To_Line;

   procedure Insert_Char (C : Character) is
      Col : Natural;
   begin
      if Se_Buffer.G_Insert_Mode /= 0 then
         if Se_Buffer.G_Active_Line_Len >= Se_Config.MAX_INPUT_LINE_CHARS then
            return;
         end if;
         Col := Natural'Min (Se_Buffer.G_Cur_Col, Se_Buffer.G_Active_Line_Len);
         for I in reverse Col + 1 .. Se_Buffer.G_Active_Line_Len loop
            Se_Buffer.G_Active_Line_Buf (I + 1) :=
              Se_Buffer.G_Active_Line_Buf (I);
         end loop;
         Se_Buffer.G_Active_Line_Buf (Col + 1) := C;
         Se_Buffer.G_Active_Line_Len := Se_Buffer.G_Active_Line_Len + 1;
         Se_Buffer.G_Cur_Col := Col + 1;
      else
         Col := Se_Buffer.G_Cur_Col;
         if Col >= Se_Config.MAX_INPUT_LINE_CHARS then
            return;
         end if;
         if Col = Se_Buffer.G_Active_Line_Len then
            Se_Buffer.G_Active_Line_Len := Col + 1;
            Se_Buffer.G_Active_Line_Buf (Col + 1) := C;
         elsif Col < Se_Buffer.G_Active_Line_Len then
            Se_Buffer.G_Active_Line_Buf (Col + 1) := C;
         end if;
         Se_Buffer.G_Cur_Col := Col + 1;
      end if;

      Se_Buffer.G_Active_Line_Dirty := 1;
      Se_Buffer.G_File_Modified := 1;
      Se_Buffer.G_Target_Vis_Col := Calc_Visual_Col;

      if Update_Horizontal_Pan /= 0 then
         Se_Ui_Render.Render_All_Lines;
      else
         Se_Ui_Render.Render_Line (Se_Buffer.G_Cur_Row);
         Se_Ui_Render.Render_Status_Bar;
         Se_Ui_Render.Locate_Cursor;
      end if;
   end Insert_Char;

   procedure Do_Enter_Split is
      CR, CC     : Natural;
      Cur_Line   : constant String :=
        Se_Buffer.Get_Line_Str (Se_Buffer.G_Cur_Row);
      Indent     : String (1 .. 100) := (others => ' ');
      Ind_Len    : Natural := 0;
      Col        : Natural;
      Next_Line  : String (1 .. Se_Config.MAX_LINE_CHARS) := (others => ' ');
      Next_Len   : Natural := 0;
      Avail      : Natural;
      Rows, Cols : Natural;
      Text_Rows  : Natural;
      New_Row    : Natural;
      Res        : Integer;
      Dum        : Natural;
   begin
      Se_Buffer.Get_Cur_Pos (CR, CC);

      if Se_Config.G_Config.Auto_Indent /= 0 then
         Col := Natural'Min (CC, Cur_Line'Length);
         for I in 1 .. Col loop
            declare
               Ch : constant Character :=
                 Cur_Line (Cur_Line'First + I - 1);
            begin
               if Ch = ' ' or else Ch = Character'Val (9) then
                  Ind_Len := I;
                  Indent (I) := Ch;
               else
                  exit;
               end if;
            end;
         end loop;
      end if;

      Col := Natural'Min (CC, Se_Buffer.G_Active_Line_Len);

      if Ind_Len > 0 then
         Next_Line (1 .. Ind_Len) := Indent (1 .. Ind_Len);
         Next_Len := Ind_Len;
      end if;

      if Col < Cur_Line'Length then
         Avail := Natural'Min (Cur_Line'Length - Col,
                               Se_Config.MAX_LINE_CHARS - Next_Len);
         if Avail > 0 then
            Next_Line (Next_Len + 1 .. Next_Len + Avail) :=
              Cur_Line
                (Cur_Line'First + Col .. Cur_Line'First + Col + Avail - 1);
            Next_Len := Next_Len + Avail;
         end if;
      end if;

      Se_Buffer.G_Active_Line_Len := Col;
      Se_Buffer.G_Active_Line_Dirty := 1;
      Se_Buffer.Pack_Line (CR);

      Res := Se_Buffer.Insert_Line_At (CR + 1, Next_Line (1 .. Next_Len));
      pragma Unreferenced (Res);

      Se_Hal.Hal_Console_Get_Size (Rows, Cols);
      Text_Rows := Rows - 1;
      New_Row := CR + 1;
      Se_Buffer.G_Cur_Row := New_Row;
      if New_Row >= Se_Buffer.G_View_Top_Row + Text_Rows then
         Se_Buffer.G_View_Top_Row := New_Row + 1 - Text_Rows;
      end if;
      Se_Buffer.G_Cur_Col := Ind_Len;
      Se_Buffer.G_File_Modified := 1;

      Se_Buffer.Unpack_Line (New_Row);
      Se_Buffer.G_Target_Vis_Col := Calc_Visual_Col;
      Dum := Update_Horizontal_Pan;
      pragma Unreferenced (Dum);
      Se_Ui_Render.Render_All_Lines;
   end Do_Enter_Split;

   procedure Do_Backspace is
      CR, CC     : Natural;
      Prev_Len   : Natural;
      Cur_Len    : Natural;
      New_Row    : Natural;
      Dum        : Natural;
      Del_Res    : Integer;
      pragma Unreferenced (Del_Res);
   begin
      Se_Buffer.Get_Cur_Pos (CR, CC);
      if CC > 0 then
         declare
            Col : constant Natural :=
              Natural'Min (CC, Se_Buffer.G_Active_Line_Len);
         begin
            if Col > 0 then
               for I in Col .. Se_Buffer.G_Active_Line_Len - 1 loop
                  Se_Buffer.G_Active_Line_Buf (I) :=
                    Se_Buffer.G_Active_Line_Buf (I + 1);
               end loop;
               Se_Buffer.G_Active_Line_Len := Se_Buffer.G_Active_Line_Len - 1;
               Se_Buffer.G_Cur_Col := Col - 1;
               Se_Buffer.G_Active_Line_Dirty := 1;
               Se_Buffer.G_File_Modified := 1;
            end if;
         end;
         Se_Buffer.G_Target_Vis_Col := Calc_Visual_Col;
         if Update_Horizontal_Pan /= 0 then
            Se_Ui_Render.Render_All_Lines;
         else
            Se_Ui_Render.Render_Line (CR);
            Se_Ui_Render.Render_Status_Bar;
            Se_Ui_Render.Locate_Cursor;
         end if;
      elsif CR > 0 then
         Prev_Len := Se_Buffer.Get_Line_Len (CR - 1);
         Cur_Len := Se_Buffer.Get_Line_Len (CR);
         if Prev_Len + Cur_Len <= Se_Config.MAX_INPUT_LINE_CHARS then
            declare
               Cur_Str : constant String := Se_Buffer.Get_Line_Str (CR);
            begin
               Se_Buffer.Pack_Line (CR);
               Del_Res := Se_Buffer.Delete_Line_At (CR);
               New_Row := CR - 1;
               Se_Buffer.G_Cur_Row := New_Row;
               if New_Row < Se_Buffer.G_View_Top_Row then
                  Se_Buffer.G_View_Top_Row := New_Row;
               end if;

               Se_Buffer.Unpack_Line (New_Row);
               if Cur_Str'Length > 0 then
                  for I in Cur_Str'Range loop
                     Se_Buffer.G_Active_Line_Buf
                       (Prev_Len + I - Cur_Str'First + 1) := Cur_Str (I);
                  end loop;
                  Se_Buffer.G_Active_Line_Len := Prev_Len + Cur_Str'Length;
               end if;
               Se_Buffer.G_Cur_Col := Prev_Len;
               Se_Buffer.G_Active_Line_Dirty := 1;
               Se_Buffer.G_File_Modified := 1;

               Se_Buffer.Pack_Line (New_Row);
               Se_Buffer.G_Target_Vis_Col := Calc_Visual_Col;
               Dum := Update_Horizontal_Pan;
               Se_Ui_Render.Render_All_Lines;
            end;
         end if;
      end if;
   end Do_Backspace;

   procedure Do_Delete is
      CR, CC   : Natural;
      Cur_Len  : Natural;
      Tot      : constant Natural := Se_Buffer.Get_Total_Lines;
      Del_Res  : Integer;
      pragma Unreferenced (Del_Res);
   begin
      Se_Buffer.Get_Cur_Pos (CR, CC);
      Cur_Len := Se_Buffer.Get_Line_Len (CR);

      if CC < Cur_Len then
         if CC < Se_Buffer.G_Active_Line_Len then
            for I in CC + 1 .. Se_Buffer.G_Active_Line_Len - 1 loop
               Se_Buffer.G_Active_Line_Buf (I) :=
                 Se_Buffer.G_Active_Line_Buf (I + 1);
            end loop;
            Se_Buffer.G_Active_Line_Len := Se_Buffer.G_Active_Line_Len - 1;
            Se_Buffer.G_Active_Line_Dirty := 1;
            Se_Buffer.G_File_Modified := 1;
            Se_Ui_Render.Render_Line (CR);
            Se_Ui_Render.Render_Status_Bar;
            Se_Ui_Render.Locate_Cursor;
         end if;
      elsif CR + 1 < Tot then
         declare
            Next_Str : constant String := Se_Buffer.Get_Line_Str (CR + 1);
         begin
            if Cur_Len + Next_Str'Length <= Se_Config.MAX_INPUT_LINE_CHARS then
               Se_Buffer.G_Cur_Col := Cur_Len;
               if Next_Str'Length > 0 then
                  for I in Next_Str'Range loop
                     Se_Buffer.G_Active_Line_Buf
                       (Cur_Len + I - Next_Str'First + 1) := Next_Str (I);
                  end loop;
                  Se_Buffer.G_Active_Line_Len := Cur_Len + Next_Str'Length;
               end if;
               Se_Buffer.G_Active_Line_Dirty := 1;
               Se_Buffer.G_File_Modified := 1;

               Se_Buffer.Pack_Line (CR);
               Del_Res := Se_Buffer.Delete_Line_At (CR + 1);
               Se_Buffer.G_Target_Vis_Col := Calc_Visual_Col;
               Se_Ui_Render.Render_All_Lines;
            end if;
         end;
      end if;
   end Do_Delete;

   procedure Editor_Handle_Key (K : Natural) is
      Res        : Natural;
      CR, CC     : Natural;
      SR, SC     : Natural;
      ER, EC     : Natural;
   begin
      if K = 0 then
         return;
      end if;

      case K is
         when Se_Config.KEY_UP =>
            Move_Up;
         when Se_Config.KEY_DOWN =>
            Move_Down;
         when Se_Config.KEY_LEFT =>
            Move_Left;
         when Se_Config.KEY_RIGHT =>
            Move_Right;
         when Se_Config.KEY_SHIFT_UP =>
            Se_Block.Start_New_Block_At_Cursor;
            Move_Up;
         when Se_Config.KEY_SHIFT_DOWN =>
            Se_Block.Start_New_Block_At_Cursor;
            Move_Down;
         when Se_Config.KEY_SHIFT_LEFT =>
            Se_Block.Start_New_Block_At_Cursor;
            Move_Left;
         when Se_Config.KEY_SHIFT_RIGHT =>
            Se_Block.Start_New_Block_At_Cursor;
            Move_Right;
         when Se_Config.KEY_PGUP | Se_Config.KEY_CTRL_U =>
            Page_Up;
         when Se_Config.KEY_PGDN | Se_Config.KEY_CTRL_V =>
            Page_Down;
         when Se_Config.KEY_HOME | Se_Config.KEY_CTRL_A =>
            Do_Ctrl_A_Home;
         when Se_Config.KEY_END | Se_Config.KEY_CTRL_E =>
            Do_Ctrl_E_End;
         when Se_Config.KEY_CTRL_T =>
            Do_Ctrl_T_Top;
         when Se_Config.KEY_CTRL_G =>
            Do_Ctrl_G_Bottom;

         when Se_Config.KEY_ENTER =>
            if Se_Block.Get_Block_Mode = Se_Block.BLOCK_MODE_SELECTING then
               Se_Block.Solidify_Block;
               Se_Ui_Render.Render_Status_Bar;
               Se_Ui_Render.Locate_Cursor;
            else
               if Se_Block.Get_Block_Mode = Se_Block.BLOCK_MODE_SOLIDIFIED then
                  Se_Block.Cancel_Block;
               end if;
               Do_Enter_Split;
            end if;

         when Se_Config.KEY_BS | Se_Config.KEY_BS_ALT =>
            if Se_Block.Get_Block_Mode = Se_Block.BLOCK_MODE_SELECTING then
               Se_Block.Cancel_Block;
            else
               if Se_Block.Get_Block_Mode = Se_Block.BLOCK_MODE_SOLIDIFIED then
                  Se_Block.Cancel_Block;
               end if;
               Do_Backspace;
            end if;

         when Se_Config.KEY_DEL | Se_Config.KEY_CTRL_D =>
            if Se_Block.Get_Block_Mode /= Se_Block.BLOCK_MODE_OFF then
               Se_Block.Do_Delete_Block;
            else
               Do_Delete;
            end if;

         when Se_Config.KEY_INS =>
            if Se_Buffer.G_Insert_Mode /= 0 then
               Se_Buffer.G_Insert_Mode := 0;
            else
               Se_Buffer.G_Insert_Mode := 1;
            end if;
            Se_Ui_Render.Render_Status_Bar;
            Se_Ui_Render.Locate_Cursor;

         when Se_Config.KEY_CTRL_B =>
            Se_Block.Toggle_Block_Mode;
            Se_Ui_Render.Render_All_Lines;

         when Se_Config.KEY_CTRL_C =>
            Se_Block.Do_Copy_Block;

         when Se_Config.KEY_CTRL_X =>
            Se_Block.Do_Move_Block;

         when Se_Config.KEY_CTRL_Y =>
            Se_Beautify.Beautify_Buffer;

         when Se_Config.KEY_CTRL_F =>
            Se_Search.Do_Ctrl_F_Find;

         when Se_Config.KEY_CTRL_N =>
            Se_Search.Do_Ctrl_N_Next;

         when Se_Config.KEY_CTRL_R =>
            Se_Search.Do_Ctrl_R_Replace;

         when Se_Config.KEY_CTRL_P =>
            if Se_Search.G_Search_Query_Len > 0 then
               Se_Search.Do_Ctrl_P_Prev;
            else
               Se_Plugin_Mgr.Show_Plugin_Palette;
            end if;

         when Se_Config.KEY_CTRL_L =>
            if Se_Ui_Modal.Modal_Goto_Line then
               null;
            end if;

         when Se_Config.KEY_CTRL_O =>
            if Se_Block.Get_Block_Mode /= Se_Block.BLOCK_MODE_OFF then
               if Se_Block.Get_Block_Mode = Se_Block.BLOCK_MODE_SELECTING then
                  Se_Block.Solidify_Block;
               end if;
               declare
                  F_Name : constant String :=
                    Se_Ui_Browser.Ui_Browser_Insert_Dialog;
               begin
                  if F_Name'Length > 0 then
                     Se_Buffer.Get_Cur_Pos (CR, CC);
                     Se_Buffer.Pack_Line (CR);
                     if Se_File_Io.File_Insert (F_Name) = 0 then
                        null;
                     end if;
                  end if;
               end;
               Se_Ui_Render.Render_All_Lines;
            else
               Res := Se_Ui_Modal.Modal_Confirm_Save_Changes;
               if Res /= Se_Ui_Modal.MODAL_RES_CANCEL then
                  declare
                     F_Name : constant String :=
                       Se_Ui_Browser.Ui_Browser_Open_Dialog;
                  begin
                     if F_Name'Length > 0 then
                        Se_Block.Cancel_Block;
                        if Se_File_Io.File_Load (F_Name) = 0 then
                           null;
                        end if;
                        if Se_Ui_Browser.G_Browser_Target_Line > 0 then
                           Editor_Jump_To_Line
                             (Se_Ui_Browser.G_Browser_Target_Line);
                           Se_Ui_Browser.G_Browser_Target_Line := 0;
                        end if;
                     end if;
                  end;
               end if;
               Se_Ui_Render.Render_All_Lines;
            end if;

         when Se_Config.KEY_CTRL_S =>
            if Se_Block.Get_Block_Mode /= Se_Block.BLOCK_MODE_OFF then
               if Se_Block.Get_Block_Mode = Se_Block.BLOCK_MODE_SELECTING then
                  Se_Block.Solidify_Block;
               end if;
               if Se_Block.Get_Block_Mode /= Se_Block.BLOCK_MODE_OFF then
                  declare
                     F_Name : constant String :=
                       Se_Ui_Browser.Ui_Browser_Save_Block_Dialog;
                  begin
                     if F_Name'Length > 0 then
                        Se_Buffer.Get_Cur_Pos (CR, CC);
                        Se_Buffer.Pack_Line (CR);
                        Se_Block.Get_Norm_Bounds (SR, SC, ER, EC);
                        if Se_File_Io.File_Save_Block
                             (F_Name, SR, ER, Se_Buffer.G_File_Format) = 0
                        then
                           Se_Ui_Render.Render_All_Lines;
                           Se_Ui_Modal.Modal_Notify_Status
                             ("Save Complete", "Block saved to disk.");
                        end if;
                     end if;
                  end;
               end if;
               Se_Ui_Render.Render_All_Lines;
            else
               Se_Buffer.Get_Cur_Pos (CR, CC);
               Se_Buffer.Pack_Line (CR);
               declare
                  F_Name : constant String :=
                    Se_Ui_Browser.Ui_Browser_Save_Dialog;
               begin
                  if F_Name'Length > 0 then
                     if Se_File_Io.File_Save
                          (F_Name, Se_Buffer.G_File_Format) = 0
                     then
                        Se_Ui_Render.Render_All_Lines;
                        Se_Ui_Modal.Modal_Notify_Status
                          ("Save Complete", "Document saved to disk.");
                     else
                        Se_Ui_Render.Render_All_Lines;
                     end if;
                  else
                     Se_Ui_Render.Render_All_Lines;
                  end if;
               end;
            end if;

         when Se_Config.KEY_CTRL_W =>
            Res := Se_Ui_Modal.Modal_Confirm_Save_Changes;
            if Res /= Se_Ui_Modal.MODAL_RES_CANCEL then
               Se_Block.Cancel_Block;
               Se_Buffer.Buffer_Reset_Empty;
               Se_Ui_Render.Show_Splash_Screen;
            else
               Se_Ui_Render.Render_All_Lines;
            end if;

         when Se_Config.KEY_CTRL_K =>
            if Se_Block.Get_Block_Mode /= Se_Block.BLOCK_MODE_OFF then
               Se_Block.Do_Block_Menu_Popup;
            else
               Se_Ui_Render.Show_Help_Screen;
            end if;

         when Se_Config.KEY_ESC =>
            if Se_Block.Get_Block_Mode /= Se_Block.BLOCK_MODE_OFF then
               Se_Block.Cancel_Block;
            else
               Se_Ui_Render.Show_Splash_Screen;
            end if;

         when Se_Config.KEY_CTRL_Q =>
            Res := Se_Ui_Modal.Modal_Confirm_Save_Changes;
            if Res /= Se_Ui_Modal.MODAL_RES_CANCEL then
               Se_Ui_Render.Set_Exit_Flag (1);
            else
               Se_Ui_Render.Render_All_Lines;
            end if;

         when Se_Config.KEY_TAB =>
            if Se_Block.Get_Block_Mode = Se_Block.BLOCK_MODE_SELECTING then
               Se_Block.Cancel_Block;
               Se_Ui_Render.Render_Status_Bar;
               Se_Ui_Render.Locate_Cursor;
            else
               if Se_Block.Get_Block_Mode = Se_Block.BLOCK_MODE_SOLIDIFIED then
                  Se_Block.Cancel_Block;
               end if;
               Insert_Char (Character'Val (9));
            end if;

         when others =>
            if K in 16#20# .. 16#7E# then
               if Se_Block.Get_Block_Mode = Se_Block.BLOCK_MODE_SELECTING then
                  Se_Block.Cancel_Block;
                  Se_Ui_Render.Render_Status_Bar;
                  Se_Ui_Render.Locate_Cursor;
               else
                  if Se_Block.Get_Block_Mode =
                       Se_Block.BLOCK_MODE_SOLIDIFIED
                  then
                     Se_Block.Cancel_Block;
                  end if;
                  Insert_Char (Character'Val (K));
               end if;
            end if;
      end case;
   end Editor_Handle_Key;

end Se_Editor;
