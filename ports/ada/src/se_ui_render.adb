with Ada.Characters.Handling;
with Ada.Strings.Fixed;
with Se_Config;
with Se_Buffer;
with Se_Hal;
with Se_Block;
with Se_Ui_Modal;
with Se_Ui_Browser;
with Se_Plugin_Mgr;
with Se_File_Io;
with Se_Editor;

package body Se_Ui_Render is

   use Ada.Characters.Handling;
   use Ada.Strings.Fixed;

   function Get_Is_Splash_Screen return Natural is
   begin
      return G_Is_Splash_Screen;
   end Get_Is_Splash_Screen;

   procedure Set_Is_Splash_Screen (Val : Natural) is
   begin
      G_Is_Splash_Screen := Val;
   end Set_Is_Splash_Screen;

   function Get_Exit_Flag return Natural is
   begin
      return G_Exit_Flag;
   end Get_Exit_Flag;

   procedure Set_Exit_Flag (Val : Natural) is
   begin
      G_Exit_Flag := Val;
   end Set_Exit_Flag;

   procedure Clear_Screen is
   begin
      Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_NORMAL);
      Se_Hal.Hal_Console_Clear;
   end Clear_Screen;

   procedure Locate_Cursor is
      Rows, Cols : Natural;
      Text_Rows  : Natural;
      Screen_Row : Integer;
      Screen_Col : Integer;
      Vis_Col    : Natural;
   begin
      if G_Is_Splash_Screen /= 0 then
         return;
      end if;

      Se_Hal.Hal_Console_Get_Size (Rows, Cols);
      Text_Rows := Rows - 1;

      Screen_Row := 1 + Integer (Se_Buffer.G_Cur_Row -
                                 Se_Buffer.G_View_Top_Row);
      if Screen_Row < 1 then
         Screen_Row := 1;
      elsif Screen_Row > Integer (Text_Rows) then
         Screen_Row := Integer (Text_Rows);
      end if;

      Vis_Col := Se_Editor.Calc_Visual_Col;
      Screen_Col := 1 + Integer (Vis_Col - Se_Buffer.G_View_Left_Col);
      if Screen_Col < 1 then
         Screen_Col := 1;
      elsif Screen_Col > Integer (Cols) then
         Screen_Col := Integer (Cols);
      end if;

      Se_Hal.Hal_Console_Locate (Screen_Row, Screen_Col);
   end Locate_Cursor;

   procedure Render_Line (Row : Natural) is
      Rows, Cols       : Natural;
      Text_Rows        : Natural;
      Screen_Row       : Integer;
      Tot              : constant Natural := Se_Buffer.Get_Total_Lines;
      Tab_W            : constant Positive := Se_Config.G_Config.Tab_Width;
      Vis_Bytes        : String (1 .. 4000);
      Vis_To_Char      : array (1 .. 4000) of Natural;
      Vis_Len          : Natural := 0;
      Cur_Attr         : Natural := Se_Hal.ATTR_NORMAL;
      B_Attr           : Natural;
      Idx              : Natural;
      Char_Idx         : Natural;
   begin
      if G_Is_Splash_Screen /= 0 then
         return;
      end if;

      Se_Hal.Hal_Console_Get_Size (Rows, Cols);
      Text_Rows := Rows - 1;

      Screen_Row := 1 + Integer (Row - Se_Buffer.G_View_Top_Row);
      if Screen_Row < 1 or else Screen_Row > Integer (Text_Rows) then
         return;
      end if;

      if Row >= Tot then
         Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_NORMAL);
         Se_Hal.Hal_Console_Locate (Screen_Row, 1);
         Se_Hal.Hal_Console_Putc ('~');
         Se_Hal.Hal_Console_Clear_Eol;
         return;
      end if;

      Se_Hal.Hal_Console_Locate (Screen_Row, 1);

      declare
         Line : constant String := Se_Buffer.Get_Line_Str (Row);
         Spaces : Natural;
      begin
         for C_Idx in Line'Range loop
            if Line (C_Idx) = Character'Val (9) then
               Spaces := Tab_W - (Vis_Len mod Tab_W);
               for I in 1 .. Spaces loop
                  if Vis_Len < Vis_Bytes'Last then
                     Vis_Len := Vis_Len + 1;
                     Vis_Bytes (Vis_Len) := ' ';
                     Vis_To_Char (Vis_Len) := C_Idx - Line'First;
                  end if;
               end loop;
            else
               if Vis_Len < Vis_Bytes'Last then
                  Vis_Len := Vis_Len + 1;
                  Vis_Bytes (Vis_Len) := Line (C_Idx);
                  Vis_To_Char (Vis_Len) := C_Idx - Line'First;
               end if;
            end if;
         end loop;
      end;

      Cur_Attr := Se_Hal.ATTR_NORMAL;

      for Col in 0 .. Cols - 1 loop
         Idx := Se_Buffer.G_View_Left_Col + Col;
         if Idx < Vis_Len then
            Char_Idx := Vis_To_Char (Idx + 1);
            if Se_Block.Is_Char_In_Block (Row, Char_Idx) then
               B_Attr := Se_Hal.ATTR_INVERSE;
            elsif Se_Block.Get_Block_Mode = Se_Block.BLOCK_MODE_OFF and then
                  (((Se_Buffer.G_View_Left_Col > 0 and then Col = 0) or else
                    (Col = Cols - 1 and then Idx + 1 < Vis_Len)))
            then
               B_Attr := Se_Hal.ATTR_INVERSE;
            else
               B_Attr := Se_Hal.ATTR_NORMAL;
            end if;

            if B_Attr /= Cur_Attr then
               Se_Hal.Hal_Console_Set_Attr (B_Attr);
               Cur_Attr := B_Attr;
            end if;
            Se_Hal.Hal_Console_Putc (Vis_Bytes (Idx + 1));
         else
            if Cur_Attr /= Se_Hal.ATTR_NORMAL then
               Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_NORMAL);
               Cur_Attr := Se_Hal.ATTR_NORMAL;
            end if;
            exit;
         end if;
      end loop;

      if Cur_Attr /= Se_Hal.ATTR_NORMAL then
         Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_NORMAL);
      end if;
      Se_Hal.Hal_Console_Clear_Eol;
   end Render_Line;

   procedure Render_All_Lines is
      Rows, Cols : Natural;
      Text_Rows  : Natural;
   begin
      if G_Is_Splash_Screen /= 0 then
         return;
      end if;

      Se_Hal.Hal_Console_Get_Size (Rows, Cols);
      Text_Rows := Rows - 1;

      for R in 0 .. Text_Rows - 1 loop
         Render_Line (Se_Buffer.G_View_Top_Row + R);
      end loop;

      Render_Status_Bar;
      Locate_Cursor;
   end Render_All_Lines;

   function Pad_Right (S : String; W : Positive) return String is
      Res : String (1 .. W) := (others => ' ');
      Len : constant Natural := Natural'Min (S'Length, W);
   begin
      if Len > 0 then
         Res (1 .. Len) := S (S'First .. S'First + Len - 1);
      end if;
      return Res;
   end Pad_Right;

   function Pad_Left (S : String; W : Positive) return String is
      Res : String (1 .. W) := (others => ' ');
      Len : constant Natural := Natural'Min (S'Length, W);
   begin
      if Len > 0 then
         Res (W - Len + 1 .. W) := S (S'First .. S'First + Len - 1);
      end if;
      return Res;
   end Pad_Left;

   procedure Render_Status_Bar is
      Rows, Cols : Natural;
      Base_Name  : String (1 .. 64) := (others => ' ');
      B_Len      : Natural := 0;
      Raw_Name   : String (1 .. 14) := (others => ' ');
      R_Len      : Natural := 0;
      Geom_Str   : String (1 .. 6) := (others => ' ');
      Fmt_Str    : String (1 .. 5) := (others => ' ');
      Field4     : String (1 .. 15) := (others => ' ');
      F4_Len     : Natural := 0;
      Field5     : String (1 .. 22) := (others => ' ');
      Blk_Mode   : constant Natural := Se_Block.Get_Block_Mode;
      SR, SC     : Natural;
      ER, EC     : Natural;
      Lines_Cnt  : Natural;
      Chars_Cnt  : Natural;
      Vis_Col    : Natural;
      Cur_Line   : Natural;
      Tot_Disp   : Natural;
      Full_Bar   : String (1 .. 256) := (others => ' ');
      Left_Pad   : Natural := 0;
      Right_Pad  : Natural := 0;
   begin
      Se_Hal.Hal_Console_Get_Size (Rows, Cols);

      declare
         Cur_F : constant String := Se_Buffer.Get_Current_Filename;
         Slash : Natural := 0;
      begin
         if Cur_F'Length = 0 then
            Base_Name (1 .. 10) := "(Untitled)";
            B_Len := 10;
         else
            for I in reverse Cur_F'Range loop
               if Cur_F (I) = '/' or else Cur_F (I) = '\' then
                  Slash := I;
                  exit;
               end if;
            end loop;
            if Slash > 0 then
               declare
                  N : constant String := Cur_F (Slash + 1 .. Cur_F'Last);
               begin
                  B_Len := Natural'Min (N'Length, 64);
                  Base_Name (1 .. B_Len) := N (N'First .. N'First + B_Len - 1);
               end;
            else
               B_Len := Natural'Min (Cur_F'Length, 64);
               Base_Name (1 .. B_Len) :=
                 Cur_F (Cur_F'First .. Cur_F'First + B_Len - 1);
            end if;
         end if;
      end;

      if Se_Buffer.G_File_Modified /= 0 then
         R_Len := Natural'Min (B_Len, 13);
         Raw_Name (1 .. R_Len) := Base_Name (1 .. R_Len);
         Raw_Name (R_Len + 1) := '*';
         R_Len := R_Len + 1;
      else
         R_Len := Natural'Min (B_Len, 14);
         Raw_Name (1 .. R_Len) := Base_Name (1 .. R_Len);
      end if;

      if Cols = Se_Config.COLS_120 and then Rows = Se_Config.ROWS_40 then
         Geom_Str := "120x40";
      elsif Cols = Se_Config.COLS_80 and then Rows = Se_Config.ROWS_24 then
         Geom_Str := " 80x24";
      else
         declare
            C_S : constant String :=
              Trim (Natural'Image (Cols), Ada.Strings.Both);
            R_S : constant String :=
              Trim (Natural'Image (Rows), Ada.Strings.Both);
            Comb : constant String :=
              Pad_Left (C_S, 3) & "x" & Pad_Right (R_S, 2);
         begin
            Geom_Str := Pad_Right (Comb, 6);
         end;
      end if;

      if Se_Buffer.G_Is_Loading_File /= 0 then
         Fmt_Str := "     ";
      elsif Se_Buffer.G_File_Format = Se_Config.FMT_CPM then
         Fmt_Str := "CP/M ";
      else
         Fmt_Str := "Linux";
      end if;

      if G_Is_Splash_Screen /= 0 then
         F4_Len := 0;
      elsif Blk_Mode = Se_Block.BLOCK_MODE_SELECTING then
         Se_Block.Get_Norm_Bounds (SR, SC, ER, EC);
         if SR = ER then
            Chars_Cnt := EC - SC;
            declare
               C_S : constant String :=
                 Trim (Natural'Image (Chars_Cnt), Ada.Strings.Both);
               Msg : constant String :=
                 (if Chars_Cnt = 1 then "Sel: 1 char"
                  else "Sel: " & C_S & " chars");
            begin
               F4_Len := Natural'Min (Msg'Length, 15);
               Field4 (1 .. F4_Len) :=
                 Msg (Msg'First .. Msg'First + F4_Len - 1);
            end;
         else
            Lines_Cnt := ER - SR;
            if EC > 0 then
               Lines_Cnt := Lines_Cnt + 1;
            elsif Lines_Cnt = 0 then
               Lines_Cnt := 1;
            end if;
            declare
               L_S : constant String :=
                 Trim (Natural'Image (Lines_Cnt), Ada.Strings.Both);
               Msg : constant String :=
                 (if Lines_Cnt = 1 then "Sel: 1 line"
                  else "Sel: " & L_S & " lines");
            begin
               F4_Len := Natural'Min (Msg'Length, 15);
               Field4 (1 .. F4_Len) :=
                 Msg (Msg'First .. Msg'First + F4_Len - 1);
            end;
         end if;
      elsif Blk_Mode = Se_Block.BLOCK_MODE_SOLIDIFIED then
         Se_Block.Get_Norm_Bounds (SR, SC, ER, EC);
         if SR = ER then
            Chars_Cnt := EC - SC;
            declare
               C_S : constant String :=
                 Trim (Natural'Image (Chars_Cnt), Ada.Strings.Both);
               Msg : constant String :=
                 (if Chars_Cnt = 1 then "Block: 1 char"
                  elsif Chars_Cnt >= 100 then "Block: " & C_S & "c"
                  else "Block: " & C_S & " chars");
            begin
               F4_Len := Natural'Min (Msg'Length, 15);
               Field4 (1 .. F4_Len) :=
                 Msg (Msg'First .. Msg'First + F4_Len - 1);
            end;
         else
            Lines_Cnt := ER - SR;
            if EC > 0 then
               Lines_Cnt := Lines_Cnt + 1;
            elsif Lines_Cnt = 0 then
               Lines_Cnt := 1;
            end if;
            declare
               L_S : constant String :=
                 Trim (Natural'Image (Lines_Cnt), Ada.Strings.Both);
               Msg : constant String :=
                 (if Lines_Cnt = 1 then "Block: 1 line"
                  elsif Lines_Cnt >= 100 then "Block: " & L_S & "L"
                  else "Block: " & L_S & " lines");
            begin
               F4_Len := Natural'Min (Msg'Length, 15);
               Field4 (1 .. F4_Len) :=
                 Msg (Msg'First .. Msg'First + F4_Len - 1);
            end;
         end if;
      elsif Se_Buffer.G_View_Left_Col > 0 then
         declare
            P_S : constant String :=
              Trim (Natural'Image (Se_Buffer.G_View_Left_Col),
                    Ada.Strings.Both);
            Msg : constant String := "[Pan +" & P_S & "]";
         begin
            F4_Len := Natural'Min (Msg'Length, 15);
            Field4 (1 .. F4_Len) := Msg (Msg'First .. Msg'First + F4_Len - 1);
         end;
      elsif Se_Buffer.G_Insert_Mode = 0 then
         Field4 (1 .. 14) := "Overwrite mode";
         F4_Len := 14;
      else
         Field4 (1 .. 15) := "^K: Editor keys";
         F4_Len := 15;
      end if;

      Vis_Col := Natural'Min (Se_Editor.Calc_Visual_Col, 999);
      Cur_Line := Natural'Min (Se_Buffer.G_Cur_Row + 1, 9999);
      Tot_Disp :=
        Natural'Min (Natural'Max (Se_Buffer.Get_Total_Lines, 1), 9999);

      if Se_Buffer.G_Is_Loading_File /= 0 then
         Field5 := "Line    1/---- Col   0";
      else
         declare
            CL_S : constant String :=
              Pad_Left (Trim (Natural'Image (Cur_Line), Ada.Strings.Both), 4);
            TL_S : constant String :=
              Pad_Right (Trim (Natural'Image (Tot_Disp), Ada.Strings.Both), 4);
            VC_S : constant String :=
              Pad_Right (Trim (Natural'Image (Vis_Col), Ada.Strings.Both), 3);
         begin
            Field5 := "Line " & CL_S & "/" & TL_S & " Col " & VC_S;
         end;
      end if;

      declare
         Core : constant String :=
           "| " & Pad_Right (Raw_Name (1 .. R_Len), 14) &
           " | " & Pad_Right (Geom_Str, 6) &
           " | " & Fmt_Str &
           " | " & Pad_Right (Field4 (1 .. F4_Len), 15) &
           " | " & Field5 & " |";
      begin
         if Cols > Core'Length then
            Left_Pad := (Cols - Core'Length) / 2;
         else
            Left_Pad := 0;
         end if;

         if Cols >= Core'Length + Left_Pad then
            Right_Pad := Cols - (Core'Length + Left_Pad);
         else
            Right_Pad := 0;
         end if;

         Full_Bar (1 .. Left_Pad) := (others => ' ');
         if Core'Length <= Cols then
            Full_Bar (Left_Pad + 1 .. Left_Pad + Core'Length) := Core;
         else
            Full_Bar (1 .. Cols) := Core (Core'First .. Core'First + Cols - 1);
         end if;
         if Right_Pad > 0 then
            Full_Bar (Left_Pad + Core'Length + 1 ..
                      Left_Pad + Core'Length + Right_Pad) := (others => ' ');
         end if;

         Se_Hal.Hal_Console_Locate (Rows, 1);
         Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_INVERSE);
         Se_Hal.Hal_Console_Puts (Full_Bar (1 .. Cols));
         Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_NORMAL);
      end;
   end Render_Status_Bar;

   type Text_Block_Array is array (Positive range <>) of String (1 .. 120);
   type Text_Block_Lens is array (Positive range <>) of Natural;

   procedure Render_Centered_Block
     (Lines : Text_Block_Array;
      Lens  : Text_Block_Lens;
      Count : Natural;
      B_Width : Natural)
   is
      Rows, Cols : Natural;
      Avail_Rows : Natural;
      Top_Row    : Natural;
      Left_Col   : Natural;
      Cur_R      : Natural := 0;
   begin
      Se_Hal.Hal_Console_Get_Size (Rows, Cols);
      Avail_Rows := Rows - 1;

      if Avail_Rows > Count then
         Top_Row := ((Avail_Rows - Count) / 2) + 1;
      else
         Top_Row := 1;
      end if;

      if Cols > B_Width then
         Left_Col := ((Cols - B_Width) / 2) + 1;
      else
         Left_Col := 2;
      end if;
      if Left_Col < 2 then Left_Col := 2; end if;

      Clear_Screen;

      for R in 1 .. Avail_Rows loop
         Cur_R := Cur_R + 1;
         Se_Hal.Hal_Console_Locate (Cur_R, 1);
         Se_Hal.Hal_Console_Putc ('~');
         if R >= Top_Row and then (R - Top_Row + 1) <= Count then
            declare
               Idx : constant Natural := R - Top_Row + 1;
               L_L : constant Natural := Lens (Idx);
            begin
               if L_L > 0 then
                  Se_Hal.Hal_Console_Locate (Cur_R, Left_Col);
                  Se_Hal.Hal_Console_Puts (Lines (Idx) (1 .. L_L));
               end if;
            end;
         end if;
         Se_Hal.Hal_Console_Clear_Eol;
      end loop;

      Render_Status_Bar;
   end Render_Centered_Block;

   procedure Show_Splash_Screen is
      Need_Render : Boolean := True;
      K           : Natural;
      Res         : Natural;
      S_Lines     : Text_Block_Array (1 .. 22);
      S_Lens      : Text_Block_Lens (1 .. 22);
   begin
      Set_Is_Splash_Screen (1);
      Se_Hal.Hal_Console_Set_Cursor_Vis (0);

      loop
         if Se_Hal.G_Resize_Pending then
            Se_Hal.G_Resize_Pending := False;
            Clear_Screen;
            Se_Editor.Editor_Apply_Winch;
            Need_Render := True;
         end if;

         if Need_Render then
            declare
               Scr_L : constant String :=
                 (if Se_Config.G_Config.Screen_Mode = Se_Config.MODE_120X40
                  then "Active Screen : [120x40 (Modern Default)]"
                  elsif Se_Config.G_Config.Screen_Mode = Se_Config.MODE_NATIVE
                  then "Active Screen : [Native (Dynamic Console)]"
                  else "Active Screen : [80x24 (Classic Terminal)]");
               Lin_L : constant String :=
                 (if Se_Config.G_Config.Lines_Mode /= 0
                  then "Max Lines     : [32,768 lines]"
                  else "Max Lines     : [16,384 lines]");
               Raw_List : constant array (1 .. 22) of String (1 .. 50) :=
                 ("           SE - Screen Editor                     ",
                  "                                                  ",
                  "  type   [E]  or  [Enter] to edit                 ",
                  "  type   [N]              to new file             ",
                  "  type   [O]  or  [^O]    to open file            ",
                  "  type   [S]  or  [^S]    to save file            ",
                  "  type   [W]  or  [^W]    to close file           ",
                  "  type   [L]  or  [^L]    to goto line            ",
                  "  type   [A]              for about               ",
                  "  type   [M]              for memory info         ",
                  "  type   [P]              for plugins             ",
                  "  type   [^P]             for context plugin menu ",
                  "  type   [C]              to configure            ",
                  "  type   [1]              set 80x24               ",
                  "  type   [2]              set 120x40              ",
                  "  type   [3]              set native              ",
                  "  type   [Q]  or  [^Q]    to exit                 ",
                  "                                                  ",
                  Pad_Right (Scr_L, 50),
                  Pad_Right ("RAM Drive     : [None Detected]", 50),
                  Pad_Right ("Plugin System : [Builtin]", 50),
                  Pad_Right (Lin_L, 50));
            begin
               for I in 1 .. 22 loop
                  S_Lines (I) := (others => ' ');
                  declare
                     T : constant String :=
                       Trim (Raw_List (I), Ada.Strings.Right);
                  begin
                     S_Lens (I) := T'Length;
                     if T'Length > 0 then
                        S_Lines (I) (1 .. T'Length) := T;
                     end if;
                  end;
               end loop;
            end;

            Render_Centered_Block (S_Lines, S_Lens, 22, 40);
            Need_Render := False;
         end if;

         K := Se_Hal.Hal_Keyboard_Get_Key;
         if K /= 0 then
            if K = Character'Pos ('e') or else K = Character'Pos ('E')
              or else K = Se_Config.KEY_ENTER
            then
               Se_Editor.Constrain_Cursor_Viewport;
               Clear_Screen;
               Se_Hal.Hal_Console_Set_Cursor_Vis (1);
               Set_Is_Splash_Screen (0);
               Render_All_Lines;
               return;
            elsif K = Character'Pos ('n') or else K = Character'Pos ('N') then
               Se_Buffer.Buffer_Reset_Empty;
               Clear_Screen;
               Se_Hal.Hal_Console_Set_Cursor_Vis (1);
               Set_Is_Splash_Screen (0);
               Render_All_Lines;
               return;
            elsif K = Character'Pos ('w') or else K = Character'Pos ('W')
              or else K = Se_Config.KEY_CTRL_W
            then
               if Se_Ui_Modal.Modal_Confirm_Save_Changes
                 /= Se_Ui_Modal.MODAL_RES_CANCEL
               then
                  Se_Buffer.Buffer_Reset_Empty;
               end if;
               Set_Is_Splash_Screen (1);
               Se_Hal.Hal_Console_Set_Cursor_Vis (0);
               Need_Render := True;
            elsif K = Character'Pos ('l') or else K = Character'Pos ('L')
              or else K = Se_Config.KEY_CTRL_L
            then
               if Se_Ui_Modal.Modal_Goto_Line then
                  Clear_Screen;
                  Se_Hal.Hal_Console_Set_Cursor_Vis (1);
                  Set_Is_Splash_Screen (0);
                  Render_All_Lines;
                  return;
               end if;
               Set_Is_Splash_Screen (1);
               Se_Hal.Hal_Console_Set_Cursor_Vis (0);
               Need_Render := True;
            elsif K = Character'Pos ('1') then
               Clear_Screen;
               Se_Config.G_Config.Screen_Mode := Se_Config.MODE_80X24;
               Se_Editor.Constrain_Cursor_Viewport;
               Need_Render := True;
            elsif K = Character'Pos ('2') then
               Clear_Screen;
               Se_Config.G_Config.Screen_Mode := Se_Config.MODE_120X40;
               Se_Editor.Constrain_Cursor_Viewport;
               Need_Render := True;
            elsif K = Character'Pos ('3') then
               Clear_Screen;
               Se_Config.G_Config.Screen_Mode := Se_Config.MODE_NATIVE;
               Se_Editor.Editor_Apply_Winch;
               Se_Editor.Constrain_Cursor_Viewport;
               Need_Render := True;
            elsif K = Character'Pos ('q') or else K = Character'Pos ('Q')
              or else K = Se_Config.KEY_CTRL_Q
            then
               if Se_Buffer.G_File_Modified /= 0 then
                  Clear_Screen;
                  Set_Is_Splash_Screen (0);
                  Se_Hal.Hal_Console_Set_Cursor_Vis (1);
                  Render_All_Lines;
               end if;
               Res := Se_Ui_Modal.Modal_Confirm_Save_Changes;
               if Res /= Se_Ui_Modal.MODAL_RES_CANCEL then
                  Set_Exit_Flag (1);
                  return;
               end if;
               if Se_Buffer.G_File_Modified /= 0 then
                  Clear_Screen;
                  Set_Is_Splash_Screen (0);
                  Se_Hal.Hal_Console_Set_Cursor_Vis (1);
                  Render_All_Lines;
                  return;
               end if;
               Need_Render := True;
            elsif K = Character'Pos ('m') or else K = Character'Pos ('M') then
               Show_Mem_Info_Screen;
               Set_Is_Splash_Screen (1);
               Se_Hal.Hal_Console_Set_Cursor_Vis (0);
               Need_Render := True;
            elsif K = Character'Pos ('c') or else K = Character'Pos ('C') then
               Show_Config_Screen;
               Set_Is_Splash_Screen (1);
               Se_Hal.Hal_Console_Set_Cursor_Vis (0);
               Need_Render := True;
            elsif K = Character'Pos ('a') or else K = Character'Pos ('A') then
               Show_About_Screen;
               Set_Is_Splash_Screen (1);
               Se_Hal.Hal_Console_Set_Cursor_Vis (0);
               Need_Render := True;
            elsif K = Character'Pos ('p') or else K = Character'Pos ('P') then
               Se_Plugin_Mgr.Plugin_Manager_Ui;
               Set_Is_Splash_Screen (1);
               Se_Hal.Hal_Console_Set_Cursor_Vis (0);
               Need_Render := True;
            elsif K = Se_Config.KEY_CTRL_P then
               Se_Plugin_Mgr.Show_Plugin_Palette;
               Set_Is_Splash_Screen (1);
               Se_Hal.Hal_Console_Set_Cursor_Vis (0);
               Need_Render := True;
            elsif K = Character'Pos ('o') or else K = Character'Pos ('O')
              or else K = Se_Config.KEY_CTRL_O
            then
               Res := Se_Ui_Modal.Modal_Confirm_Save_Changes;
               if Res /= Se_Ui_Modal.MODAL_RES_CANCEL then
                  declare
                     F_Name : constant String :=
                       Se_Ui_Browser.Ui_Browser_Open_Dialog;
                     L_Res  : Integer;
                  begin
                     if F_Name'Length > 0 then
                        L_Res := Se_File_Io.File_Load (F_Name);
                        if L_Res = 0 then
                           if Se_Ui_Browser.G_Browser_Target_Line > 0 then
                              Se_Editor.Editor_Jump_To_Line
                                (Se_Ui_Browser.G_Browser_Target_Line);
                              Se_Ui_Browser.G_Browser_Target_Line := 0;
                           end if;
                           Clear_Screen;
                           Set_Is_Splash_Screen (0);
                           Se_Hal.Hal_Console_Set_Cursor_Vis (1);
                           Render_All_Lines;
                           return;
                        end if;
                     end if;
                  end;
               end if;
               Set_Is_Splash_Screen (1);
               Se_Hal.Hal_Console_Set_Cursor_Vis (0);
               Need_Render := True;
            elsif K = Character'Pos ('s') or else K = Character'Pos ('S')
              or else K = Se_Config.KEY_CTRL_S
            then
               declare
                  F_Name : constant String :=
                    Se_Ui_Browser.Ui_Browser_Save_Dialog;
                  S_Res  : Integer;
               begin
                  if F_Name'Length > 0 then
                     Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);
                     S_Res := Se_File_Io.File_Save
                       (F_Name, Se_Buffer.G_File_Format);
                     if S_Res = 0 then
                        Se_Ui_Modal.Modal_Notify_Status
                          ("Save Complete", "Document saved to disk.");
                     end if;
                  end if;
               end;
               Set_Is_Splash_Screen (1);
               Se_Hal.Hal_Console_Set_Cursor_Vis (0);
               Need_Render := True;
            end if;
         end if;
      end loop;
   end Show_Splash_Screen;

   function Get_Help_Line (Idx : Positive) return String is
   begin
      case Idx is
         when 1 =>
            return "========================================"
              & "================================";
         when 2 =>
            return "                               "
              & "EDITOR MODE KEYS                         ";
         when 3 =>
            return "========================================"
              & "================================";
         when 4 =>
            return "  FILE & SYSTEM:                                        "
              & "        ";
         when 5 =>
            return "    Ctrl+O           Open file screen        "
              & "Ctrl+S          Save file screen";
         when 6 =>
            return "    Ctrl+W           Close file to splash    "
              & "Ctrl+Q          Quit to OS";
         when 7 =>
            return "    Ctrl+K           Help / Solidify block   "
              & "Ctrl+P          Plugins pop-up";
         when 8 =>
            return "    Ctrl+Y           Beautify text";
         when 9 =>
            return "  NAVIGATION & SEARCH:                                  "
              & "        ";
         when 10 =>
            return "    Arrow Keys       Move Up/Down/Left/Right "
              & "Ctrl+A / Home   Start of line";
         when 11 =>
            return "    Ctrl+U / PgUp    Page Up                 "
              & "Ctrl+E / End    End of line";
         when 12 =>
            return "    Ctrl+V / PgDn    Page Down               "
              & "Ctrl+T / ^Home  Top of file";
         when 13 =>
            return "    Ctrl+L           Goto line number        "
              & "Ctrl+G / ^End   Bottom of file";
         when 14 =>
            return "    Ctrl+F           Find text               "
              & "Ctrl+N          Find next";
         when 15 =>
            return "    Ctrl+R           Search and Replace      "
              & "Ctrl+I / Tab    Toggle find case";
         when 16 =>
            return "  EDITING & BLOCK:                                      "
              & "        ";
         when 17 =>
            return "    Insert           Toggle Insert/Overwrite "
              & "Enter           New line / Lock";
         when 18 =>
            return "    ASCII 32..126    Insert/Overwrite text   "
              & "Backspace       Delete left / join";
         when 19 =>
            return "    Delete / Ctrl+D  Delete char or block    "
              & "Ctrl+B          Start/Toggle block";
         when 20 =>
            return "    Ctrl+C / Ctrl+X  Copy / Move block       "
              & "ESC             Clear block";
         when 21 =>
            return "----------------------------------------"
              & "--------------------------------";
         when 22 =>
            return "                          Press any key to continue     "
              & "        ";
         when others =>
            return "";
      end case;
   end Get_Help_Line;

   procedure Show_Help_Screen is
      Prev_Splash : constant Natural := Get_Is_Splash_Screen;
      H_Lines     : Text_Block_Array (1 .. 22);
      H_Lens      : Text_Block_Lens (1 .. 22);
   begin
      Set_Is_Splash_Screen (1);
      Se_Hal.Hal_Console_Set_Cursor_Vis (0);

      for I in 1 .. 22 loop
         H_Lines (I) := (others => ' ');
         declare
            L : constant String := Get_Help_Line (I);
            T : constant String := Trim (L, Ada.Strings.Right);
         begin
            H_Lens (I) := T'Length;
            if T'Length > 0 then
               H_Lines (I) (1 .. T'Length) := T;
            end if;
         end;
      end loop;

      Render_Centered_Block (H_Lines, H_Lens, 22, 78);
      while Se_Hal.Hal_Keyboard_Get_Key = 0 loop null; end loop;

      Set_Is_Splash_Screen (Prev_Splash);
      if Prev_Splash = 0 then
         Se_Hal.Hal_Console_Set_Cursor_Vis (1);
         Render_All_Lines;
      else
         Se_Hal.Hal_Console_Set_Cursor_Vis (0);
      end if;
   end Show_Help_Screen;

   function Get_About_Line (Idx : Positive) return String is
   begin
      case Idx is
         when 1 =>
            return "               SE - Screen Editor";
         when 2 =>
            return "        version 1.2.1 (2026-11-04) (Ada)";
         when 3 =>
            return "                 by Dean Jenkins";
         when 4 =>
            return "";
         when 5 =>
            return "Google Antigravity 2.26.0 & Gemini 3.8 FLASH";
         when 6 =>
            return "";
         when 7 =>
            return "   Open source software under the MIT License";
         when 8 =>
            return "";
         when 9 =>
            return "            Press any key to continue";
         when others =>
            return "";
      end case;
   end Get_About_Line;

   procedure Show_About_Screen is
      Prev_Splash : constant Natural := Get_Is_Splash_Screen;
      A_Lines     : Text_Block_Array (1 .. 9);
      A_Lens      : Text_Block_Lens (1 .. 9);
      K           : Natural;
   begin
      Set_Is_Splash_Screen (1);
      Se_Hal.Hal_Console_Set_Cursor_Vis (0);

      for I in 1 .. 9 loop
         A_Lines (I) := (others => ' ');
         declare
            L : constant String := Get_About_Line (I);
         begin
            A_Lens (I) := L'Length;
            if L'Length > 0 then
               A_Lines (I) (1 .. L'Length) := L;
            end if;
         end;
      end loop;

      loop
         Render_Centered_Block (A_Lines, A_Lens, 9, 48);
         loop
            K := Se_Hal.Hal_Keyboard_Get_Key;
            exit when K /= 0;
         end loop;

         if K = Se_Config.KEY_CTRL_P then
            Se_Plugin_Mgr.Show_Plugin_Palette;
         else
            exit;
         end if;
      end loop;

      Clear_Screen;
      Set_Is_Splash_Screen (Prev_Splash);
      if Prev_Splash = 0 then
         Se_Hal.Hal_Console_Set_Cursor_Vis (1);
         Render_All_Lines;
      end if;
   end Show_About_Screen;

   procedure Show_Mem_Info_Screen is
      Prev_Splash : constant Natural := Get_Is_Splash_Screen;
      M_Lines     : Text_Block_Array (1 .. 6);
      M_Lens      : Text_Block_Lens (1 .. 6);
      Free_Slots  : constant Natural :=
        Se_Buffer.G_Max_Doc_Lines - Se_Buffer.Get_Total_Lines;
      Line_Buf    : constant String :=
        "       Free Virtual Slots: " &
        Trim (Natural'Image (Free_Slots), Ada.Strings.Both);
      Free_Buf    : constant String :=
        "       Free Document Buffer: " &
        Trim (Natural'Image (Se_Hal.Hal_Storage_Get_Free_Kb),
              Ada.Strings.Both) & " KB";
   begin
      Set_Is_Splash_Screen (1);
      Se_Hal.Hal_Console_Set_Cursor_Vis (0);

      for I in 1 .. 6 loop
         M_Lines (I) := (others => ' ');
      end loop;

      declare
         S1 : constant String := "          SE - Extended Memory Map";
         S6 : constant String := "          Press any key to continue";
      begin
         M_Lines (1) (1 .. S1'Length) := S1;
         M_Lens (1)  := S1'Length;
         M_Lens (2)  := 0;
         M_Lines (3) (1 .. Line_Buf'Length) := Line_Buf;
         M_Lens (3)  := Line_Buf'Length;
         M_Lines (4) (1 .. Free_Buf'Length) := Free_Buf;
         M_Lens (4)  := Free_Buf'Length;
         M_Lens (5)  := 0;
         M_Lines (6) (1 .. S6'Length) := S6;
         M_Lens (6)  := S6'Length;
      end;

      Render_Centered_Block (M_Lines, M_Lens, 6, 46);
      while Se_Hal.Hal_Keyboard_Get_Key = 0 loop null; end loop;

      Set_Is_Splash_Screen (Prev_Splash);
      if Prev_Splash = 0 then
         Se_Hal.Hal_Console_Set_Cursor_Vis (1);
         Render_All_Lines;
      else
         Se_Hal.Hal_Console_Set_Cursor_Vis (0);
      end if;
   end Show_Mem_Info_Screen;

   procedure Show_Config_Screen is
      Prev_Splash : constant Natural := Get_Is_Splash_Screen;
      C_Lines     : Text_Block_Array (1 .. 12);
      C_Lens      : Text_Block_Lens (1 .. 12);
      K           : Natural;
   begin
      Set_Is_Splash_Screen (1);
      Se_Hal.Hal_Console_Set_Cursor_Vis (0);

      loop
         declare
            Stat_L : constant String :=
              (if Se_Config.G_Config.Config_Loaded /= 0
               then "  Config Status: Loaded from SE.CFG"
               else "  Config Status: Defaults");
            Geom_V : constant String :=
              (if Se_Config.G_Config.Screen_Mode = Se_Config.MODE_80X24
               then "80x24"
               elsif Se_Config.G_Config.Screen_Mode = Se_Config.MODE_NATIVE
               then "Native"
               else "120x40");
            Geom_L : constant String := "  1. Screen Geometry  : " & Geom_V;
            Ram_V  : constant String :=
              (if Se_Config.G_Config.Ramdrive_Mode =
                    Se_Config.RAMDRV_MODE_OVERWRITE then "Overwrite"
               elsif Se_Config.G_Config.Ramdrive_Mode =
                    Se_Config.RAMDRV_MODE_HIBERNATE then "Hibernate"
               elsif Se_Config.G_Config.Ramdrive_Mode =
                    Se_Config.RAMDRV_MODE_DISABLED then "Disabled"
               else "Protected");
            Ram_L  : constant String := "  2. RAM Drive Mode   : " & Ram_V;
            Lin_V  : constant String :=
              (if Se_Config.G_Config.Lines_Mode /= 0 then "32K" else "16K");
            Lin_L  : constant String := "  3. Max Doc Lines    : " & Lin_V;
            Tab_L  : constant String :=
              "  4. Tab Width        : " &
              Trim (Positive'Image (Se_Config.G_Config.Tab_Width),
                    Ada.Strings.Both);

            function Get_Line (Idx : Positive) return String is
            begin
               case Idx is
                  when 1 =>
                     return "            SE - Configuration Manager";
                  when 2 =>
                     return "            --------------------------";
                  when 3 =>
                     return "";
                  when 4 =>
                     return Stat_L;
                  when 5 =>
                     return "";
                  when 6 =>
                     return Geom_L;
                  when 7 =>
                     return Ram_L;
                  when 8 =>
                     return Lin_L;
                  when 9 =>
                     return Tab_L;
                  when 10 =>
                     return "  5. Plugin Manager   : Builtin";
                  when 11 =>
                     return "";
                  when 12 =>
                     return
                       "  [1-5]=Toggle Option  [S]=Save Config  [ESC]=Exit";
                  when others =>
                     return "";
               end case;
            end Get_Line;
         begin
            for I in 1 .. 12 loop
               C_Lines (I) := (others => ' ');
               declare
                  T : constant String :=
                    Trim (Get_Line (I), Ada.Strings.Right);
               begin
                  C_Lens (I) := T'Length;
                  if T'Length > 0 then
                     C_Lines (I) (1 .. T'Length) := T;
                  end if;
               end;
            end loop;
         end;

         Render_Centered_Block (C_Lines, C_Lens, 12, 54);

         K := Se_Hal.Hal_Keyboard_Get_Key;
         if K /= 0 then
            if K = Se_Config.KEY_ESC or else K = Se_Config.KEY_ENTER
              or else K = Character'Pos ('q') or else K = Character'Pos ('Q')
            then
               exit;
            elsif K = Character'Pos ('1') then
               Clear_Screen;
               case Se_Config.G_Config.Screen_Mode is
                  when Se_Config.MODE_80X24 =>
                     Se_Config.G_Config.Screen_Mode := Se_Config.MODE_120X40;
                  when Se_Config.MODE_120X40 =>
                     Se_Config.G_Config.Screen_Mode := Se_Config.MODE_NATIVE;
                  when others =>
                     Se_Config.G_Config.Screen_Mode := Se_Config.MODE_80X24;
               end case;
               Se_Editor.Editor_Apply_Winch;
            elsif K = Character'Pos ('2') then
               Se_Config.G_Config.Ramdrive_Mode :=
                 (Se_Config.G_Config.Ramdrive_Mode + 1) mod 4;
            elsif K = Character'Pos ('3') then
               if Se_Config.G_Config.Lines_Mode = 0 then
                  Se_Config.G_Config.Lines_Mode := 1;
               else
                  Se_Config.G_Config.Lines_Mode := 0;
               end if;
            elsif K = Character'Pos ('4') then
               if Se_Config.G_Config.Tab_Width = 8 then
                  Se_Config.G_Config.Tab_Width := 4;
               else
                  Se_Config.G_Config.Tab_Width := 8;
               end if;
            elsif K = Character'Pos ('5') then
               null;
            elsif K = Character'Pos ('s') or else K = Character'Pos ('S') then
               if Se_Config.Config_Save = 0 then
                  null;
               end if;
            end if;
         end if;
      end loop;

      Set_Is_Splash_Screen (Prev_Splash);
      if Prev_Splash = 0 then
         Se_Hal.Hal_Console_Set_Cursor_Vis (1);
         Render_All_Lines;
      else
         Se_Hal.Hal_Console_Set_Cursor_Vis (0);
      end if;
   end Show_Config_Screen;

end Se_Ui_Render;
