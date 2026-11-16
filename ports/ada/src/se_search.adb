with Ada.Characters.Handling;
with Ada.Strings.Fixed;
with Se_Config;
with Se_Buffer;
with Se_Hal;
with Se_Block;
with Se_Ui_Render;
with Se_Ui_Modal;
with Se_Editor;

package body Se_Search is

   use Ada.Characters.Handling;
   use Ada.Strings.Fixed;

   function Find_Subslice
     (Haystack    : String;
      Needle      : String;
      Start_Col   : Natural;
      Case_Sens   : Boolean;
      Match_Col   : out Natural) return Boolean
   is
      H_Len : constant Natural := Haystack'Length;
      N_Len : constant Natural := Needle'Length;
      Matched : Boolean;
      CH, CN  : Character;
   begin
      Match_Col := 0;
      if N_Len = 0 or else Start_Col + N_Len > H_Len then
         return False;
      end if;

      for I in Start_Col .. H_Len - N_Len loop
         Matched := True;
         for J in 0 .. N_Len - 1 loop
            CH := Haystack (Haystack'First + I + J);
            CN := Needle (Needle'First + J);
            if not Case_Sens then
               CH := To_Upper (CH);
               CN := To_Upper (CN);
            end if;
            if CH /= CN then
               Matched := False;
               exit;
            end if;
         end loop;
         if Matched then
            Match_Col := I;
            return True;
         end if;
      end loop;
      return False;
   end Find_Subslice;

   function Match_At
     (Line      : String;
      Needle    : String;
      Col       : Natural;
      Case_Sens : Boolean) return Boolean
   is
      N_Len : constant Natural := Needle'Length;
      CH, CN : Character;
   begin
      if N_Len = 0 or else Col + N_Len > Line'Length then
         return False;
      end if;
      for J in 0 .. N_Len - 1 loop
         CH := Line (Line'First + Col + J);
         CN := Needle (Needle'First + J);
         if not Case_Sens then
            CH := To_Upper (CH);
            CN := To_Upper (CN);
         end if;
         if CH /= CN then
            return False;
         end if;
      end loop;
      return True;
   end Match_At;

   function Find_Next_Bounded
     (Start_Row, Start_Col : Natural;
      Stop_Row, Stop_Col   : Natural;
      Query                : String;
      Case_Sens            : Boolean;
      Match_Row, Match_Col : out Natural) return Boolean
   is
      Tot     : constant Natural := Se_Buffer.Get_Total_Lines;
      C_Start : Natural;
      Col     : Natural;
      Limit   : Natural;
   begin
      Match_Row := 0;
      Match_Col := 0;
      if Query'Length = 0 or else Tot = 0 then
         return False;
      end if;

      Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);

      for R in Start_Row .. Tot - 1 loop
         if R = Start_Row then
            C_Start := Start_Col;
         else
            C_Start := 0;
         end if;
         declare
            Line : constant String := Se_Buffer.Get_Line_Str (R);
         begin
            if Find_Subslice (Line, Query, C_Start, Case_Sens, Col) then
               Match_Row := R;
               Match_Col := Col;
               return True;
            end if;
         end;
      end loop;

      Limit := Stop_Row;
      if Limit >= Tot then
         Limit := Tot - 1;
      end if;

      for R in 0 .. Limit loop
         declare
            Line : constant String := Se_Buffer.Get_Line_Str (R);
         begin
            if Find_Subslice (Line, Query, 0, Case_Sens, Col) then
               if R < Stop_Row or else Col < Stop_Col then
                  Match_Row := R;
                  Match_Col := Col;
                  return True;
               end if;
            end if;
         end;
      end loop;

      return False;
   end Find_Next_Bounded;

   function Find_Prev_Bounded
     (Start_Row, Start_Col : Natural;
      Stop_Row, Stop_Col   : Natural;
      Query                : String;
      Case_Sens            : Boolean;
      Match_Row, Match_Col : out Natural) return Boolean
   is
      Tot     : constant Natural := Se_Buffer.Get_Total_Lines;
      Q_Len   : constant Natural := Query'Length;
      C_Start : Natural;
      Min_Row : Natural;
      R       : Integer;
      Col     : Integer;
   begin
      Match_Row := 0;
      Match_Col := 0;
      if Q_Len = 0 or else Tot = 0 then
         return False;
      end if;

      Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);

      if Start_Row < Tot then
         R := Integer (Start_Row);
         while R >= 0 loop
            declare
               Line : constant String := Se_Buffer.Get_Line_Str (Natural (R));
            begin
               if Line'Length >= Q_Len then
                  C_Start := Line'Length - Q_Len;
                  if Natural (R) = Start_Row and then
                     Start_Col < C_Start
                  then
                     C_Start := Start_Col;
                  end if;
                  Col := Integer (C_Start);
                  while Col >= 0 loop
                     if Match_At (Line, Query, Natural (Col), Case_Sens) then
                        Match_Row := Natural (R);
                        Match_Col := Natural (Col);
                        return True;
                     end if;
                     Col := Col - 1;
                  end loop;
               end if;
            end;
            R := R - 1;
         end loop;
      end if;

      Min_Row := Stop_Row;
      if Min_Row >= Tot then
         Min_Row := 0;
      end if;

      R := Integer (Tot - 1);
      while R >= Integer (Min_Row) loop
         declare
            Line : constant String := Se_Buffer.Get_Line_Str (Natural (R));
         begin
            if Line'Length >= Q_Len then
               C_Start := Line'Length - Q_Len;
               Col := Integer (C_Start);
               while Col >= 0 loop
                  if Match_At (Line, Query, Natural (Col), Case_Sens) then
                     if Natural (R) > Stop_Row or else
                        Natural (Col) > Stop_Col
                     then
                        Match_Row := Natural (R);
                        Match_Col := Natural (Col);
                        return True;
                     end if;
                  end if;
                  Col := Col - 1;
               end loop;
            end if;
         end;
         R := R - 1;
      end loop;

      return False;
   end Find_Prev_Bounded;

   function Find_Next_From
     (Start_Row, Start_Col : Natural;
      Query                : String;
      Case_Sens            : Boolean;
      Match_Row, Match_Col : out Natural) return Boolean
   is
   begin
      return Find_Next_Bounded
        (Start_Row, Start_Col, Start_Row, Start_Col, Query, Case_Sens,
         Match_Row, Match_Col);
   end Find_Next_From;

   procedure Jump_And_Highlight_Match
     (M_Row, M_Col, Q_Len : Natural)
   is
      Rows, Cols : Natural;
      Text_Rows  : Natural;
      Half       : Natural;
      Dum        : Natural;
   begin
      Se_Hal.Hal_Console_Get_Size (Rows, Cols);
      Text_Rows := Rows - 1;

      Se_Buffer.G_Cur_Row := M_Row;
      Se_Buffer.G_Cur_Col := M_Col + Q_Len;

      if Se_Buffer.G_Cur_Row < Se_Buffer.G_View_Top_Row
        or else Se_Buffer.G_Cur_Row >= Se_Buffer.G_View_Top_Row + Text_Rows
      then
         Half := Text_Rows / 2;
         if Se_Buffer.G_Cur_Row > Half then
            Se_Buffer.G_View_Top_Row := Se_Buffer.G_Cur_Row - Half;
         else
            Se_Buffer.G_View_Top_Row := 0;
         end if;
      end if;

      Se_Buffer.Unpack_Line (M_Row);
      Se_Buffer.G_Target_Vis_Col := Se_Editor.Calc_Visual_Col;
      Dum := Se_Editor.Update_Horizontal_Pan;
      pragma Unreferenced (Dum);
      Se_Block.Set_Block_Bounds
        (Se_Block.BLOCK_MODE_SOLIDIFIED, M_Row, M_Col, M_Row, M_Col + Q_Len);
      Se_Ui_Render.Render_All_Lines;
   end Jump_And_Highlight_Match;

   procedure Draw_Find_Field
     (Top, Left   : Natural;
      Buf         : String;
      Buf_Len     : Natural;
      Cursor_Pos  : Natural;
      Max_Vis     : Natural)
   is
      Scroll_Off : Natural := 0;
      Cur_Vis    : Natural;
      Idx        : Natural;
   begin
      Se_Hal.Hal_Console_Locate (Top + 4, Left);
      Se_Hal.Hal_Console_Puts ("|      Find: [");

      if Cursor_Pos >= Max_Vis then
         Scroll_Off := Cursor_Pos - Max_Vis + 1;
      end if;

      for I in 0 .. Max_Vis - 1 loop
         Idx := Scroll_Off + I;
         if Idx < Buf_Len then
            Se_Hal.Hal_Console_Putc (Buf (Buf'First + Idx));
         else
            Se_Hal.Hal_Console_Putc (' ');
         end if;
      end loop;
      Se_Hal.Hal_Console_Puts ("]      |");

      Cur_Vis := Cursor_Pos - Scroll_Off;
      Se_Hal.Hal_Console_Locate (Top + 4, Left + 14 + Cur_Vis);
   end Draw_Find_Field;

   procedure Do_Ctrl_F_Find is
      Rows, Cols : Natural;
      Width      : constant := 50;
      Height     : constant := 7;
      Max_Vis    : constant := 28;
      Inner_W    : constant := Width - 2;
      Top, Left  : Natural;
      Desc_Pad   : Natural;
      Footer_Pad : Natural;
      Desc       : String (1 .. 40) := (others => ' ');
      Desc_Len   : Natural;
      Footer     : constant String :=
        "[Enter]=Find   [Tab]=Toggle Case   [ESC]=Cancel";
      Buf        : String (1 .. 64) := (others => ' ');
      Buf_Len    : Natural := 0;
      Cursor_Pos : Natural := 0;
      K          : Natural;
      M_Row      : Natural;
      M_Col      : Natural;
   begin
      Se_Hal.Hal_Console_Get_Size (Rows, Cols);
      if Rows - 1 > Height then
         Top := ((Rows - 1 - Height) / 2) + 1;
      else
         Top := 1;
      end if;
      if Cols > Width then
         Left := ((Cols - Width) / 2) + 1;
      else
         Left := 1;
      end if;

      Se_Ui_Modal.Modal_Draw_Frame (Top, Left, Width, Height, "Find Text");

      declare
         S : constant String :=
           (if G_Search_Case_Sensitive
            then "Search Pattern: [Case Sensitive  ]"
            else "Search Pattern: [Case Insensitive]");
      begin
         Desc (1 .. S'Length) := S;
         Desc_Len := S'Length;
      end;
      Desc_Pad := (Inner_W - Desc_Len) / 2;
      Se_Hal.Hal_Console_Locate (Top + 3, Left + 1 + Desc_Pad);
      Se_Hal.Hal_Console_Puts (Desc (1 .. Desc_Len));

      declare
         Blk_Text : constant String := Se_Block.Get_Selected_Block_Text;
      begin
         if Blk_Text'Length > 0 then
            Buf_Len := Natural'Min (Blk_Text'Length, 63);
            Buf (1 .. Buf_Len) :=
              Blk_Text (Blk_Text'First .. Blk_Text'First + Buf_Len - 1);
         end if;
      end;
      Cursor_Pos := Buf_Len;

      Draw_Find_Field (Top, Left, Buf, Buf_Len, Cursor_Pos, Max_Vis);

      Footer_Pad := (Inner_W - Footer'Length) / 2;
      Se_Hal.Hal_Console_Locate (Top + 5, Left + 1 + Footer_Pad);
      Se_Hal.Hal_Console_Puts (Footer);

      Se_Hal.Hal_Console_Locate (Top + 4, Left + 14 + Cursor_Pos);
      Se_Hal.Hal_Console_Set_Cursor_Vis (1);

      loop
         K := Se_Hal.Hal_Keyboard_Get_Key;
         if K /= 0 then
            if K = Se_Config.KEY_ESC then
               Se_Ui_Render.Render_All_Lines;
               return;
            end if;

            if K = Se_Config.KEY_ENTER then
               exit;
            end if;

            if K = Se_Config.KEY_TAB or else K = 9 then
               G_Search_Case_Sensitive := not G_Search_Case_Sensitive;
               declare
                  S : constant String :=
                    (if G_Search_Case_Sensitive
                     then "Search Pattern: [Case Sensitive  ]"
                     else "Search Pattern: [Case Insensitive]");
               begin
                  Desc (1 .. S'Length) := S;
                  Desc_Len := S'Length;
               end;
               Se_Hal.Hal_Console_Locate (Top + 3, Left + 1 + Desc_Pad);
               Se_Hal.Hal_Console_Puts (Desc (1 .. Desc_Len));
               Draw_Find_Field
                 (Top, Left, Buf, Buf_Len, Cursor_Pos, Max_Vis);
            elsif K = Se_Config.KEY_LEFT then
               if Cursor_Pos > 0 then
                  Cursor_Pos := Cursor_Pos - 1;
                  Draw_Find_Field
                    (Top, Left, Buf, Buf_Len, Cursor_Pos, Max_Vis);
               end if;
            elsif K = Se_Config.KEY_RIGHT then
               if Cursor_Pos < Buf_Len then
                  Cursor_Pos := Cursor_Pos + 1;
                  Draw_Find_Field
                    (Top, Left, Buf, Buf_Len, Cursor_Pos, Max_Vis);
               end if;
            elsif K = Se_Config.KEY_HOME or else K = Se_Config.KEY_CTRL_A then
               Cursor_Pos := 0;
               Draw_Find_Field
                 (Top, Left, Buf, Buf_Len, Cursor_Pos, Max_Vis);
            elsif K = Se_Config.KEY_END or else K = Se_Config.KEY_CTRL_E then
               Cursor_Pos := Buf_Len;
               Draw_Find_Field
                 (Top, Left, Buf, Buf_Len, Cursor_Pos, Max_Vis);
            elsif K = Se_Config.KEY_BS or else K = Se_Config.KEY_BS_ALT then
               if Cursor_Pos > 0 then
                  for I in Cursor_Pos .. Buf_Len - 1 loop
                     Buf (I) := Buf (I + 1);
                  end loop;
                  Buf_Len := Buf_Len - 1;
                  Cursor_Pos := Cursor_Pos - 1;
                  Draw_Find_Field
                    (Top, Left, Buf, Buf_Len, Cursor_Pos, Max_Vis);
               end if;
            elsif K = Se_Config.KEY_DEL or else K = Se_Config.KEY_CTRL_D then
               if Cursor_Pos < Buf_Len then
                  for I in Cursor_Pos + 1 .. Buf_Len - 1 loop
                     Buf (I) := Buf (I + 1);
                  end loop;
                  Buf_Len := Buf_Len - 1;
                  Draw_Find_Field
                    (Top, Left, Buf, Buf_Len, Cursor_Pos, Max_Vis);
               end if;
            elsif K in 16#20# .. 16#7E# and then Buf_Len < 63 then
               for I in reverse Cursor_Pos + 1 .. Buf_Len loop
                  Buf (I + 1) := Buf (I);
               end loop;
               Buf (Cursor_Pos + 1) := Character'Val (K);
               Buf_Len := Buf_Len + 1;
               Cursor_Pos := Cursor_Pos + 1;
               Draw_Find_Field
                 (Top, Left, Buf, Buf_Len, Cursor_Pos, Max_Vis);
            end if;
         end if;
      end loop;

      if Buf_Len = 0 then
         if G_Search_Query_Len = 0 then
            Se_Ui_Render.Render_All_Lines;
            return;
         end if;
      else
         G_Search_Query_Len := Buf_Len;
         G_Search_Query (1 .. Buf_Len) := Buf (1 .. Buf_Len);
         G_Had_Previous_Match := False;
      end if;

      if Find_Next_From
        (Se_Buffer.G_Cur_Row, Se_Buffer.G_Cur_Col,
         G_Search_Query (1 .. G_Search_Query_Len),
         G_Search_Case_Sensitive, M_Row, M_Col)
      then
         G_Had_Previous_Match := True;
         Jump_And_Highlight_Match (M_Row, M_Col, G_Search_Query_Len);
      elsif G_Had_Previous_Match then
         Se_Ui_Modal.Modal_Alert
           ("Search Completed", "Search completed.", "");
      else
         Se_Block.Cancel_Block;
         Se_Ui_Render.Render_All_Lines;
         Se_Ui_Modal.Modal_Alert
           ("Pattern Not Found", "Pattern not found.", "");
      end if;
   end Do_Ctrl_F_Find;

   procedure Do_Ctrl_N_Next is
      M_Row, M_Col       : Natural;
      Stop_Row, Stop_Col : Natural;
      Start_Col          : Natural;
      Q_Len              : Natural;
      CR, CC             : Natural;
      SR, SC, ER, EC     : Natural;
   begin
      if G_Search_Query_Len = 0 then
         Do_Ctrl_F_Find;
         return;
      end if;

      Q_Len := G_Search_Query_Len;
      CR := Se_Buffer.G_Cur_Row;
      CC := Se_Buffer.G_Cur_Col;

      if Se_Block.Get_Block_Mode = Se_Block.BLOCK_MODE_SOLIDIFIED then
         Se_Block.Get_Norm_Bounds (SR, SC, ER, EC);
         if CR = SR then
            Stop_Row := SR;
            Stop_Col := SC;
            Start_Col := SC + 1;
         else
            Stop_Row := CR;
            Stop_Col := CC;
            Start_Col := CC + 1;
         end if;
      else
         Stop_Row := CR;
         Stop_Col := CC;
         Start_Col := CC + 1;
      end if;

      if Find_Next_Bounded
        (CR, Start_Col, Stop_Row, Stop_Col,
         G_Search_Query (1 .. Q_Len), G_Search_Case_Sensitive,
         M_Row, M_Col)
      then
         G_Had_Previous_Match := True;
         Jump_And_Highlight_Match (M_Row, M_Col, Q_Len);
      elsif G_Had_Previous_Match then
         Se_Ui_Modal.Modal_Alert
           ("Search Completed", "Search completed.", "");
      else
         Se_Block.Cancel_Block;
         Se_Ui_Render.Render_All_Lines;
         Se_Ui_Modal.Modal_Alert
           ("Pattern Not Found", "Pattern not found.", "");
      end if;
   end Do_Ctrl_N_Next;

   procedure Do_Ctrl_P_Prev is
      M_Row, M_Col       : Natural;
      Stop_Row, Stop_Col : Natural;
      Start_Col          : Natural;
      Q_Len              : Natural;
      Tot                : Natural;
      CR, CC             : Natural;
      SR, SC, ER, EC     : Natural;
   begin
      if G_Search_Query_Len = 0 then
         Do_Ctrl_F_Find;
         return;
      end if;

      Q_Len := G_Search_Query_Len;
      CR := Se_Buffer.G_Cur_Row;
      CC := Se_Buffer.G_Cur_Col;

      if Se_Block.Get_Block_Mode = Se_Block.BLOCK_MODE_SOLIDIFIED then
         Se_Block.Get_Norm_Bounds (SR, SC, ER, EC);
         if CR = SR then
            Stop_Row := SR;
            Stop_Col := SC;
            if SC > 0 then
               Start_Col := SC - 1;
            else
               Start_Col := 0;
            end if;
         else
            Stop_Row := CR;
            Stop_Col := CC;
            if CC > 0 then
               Start_Col := CC - 1;
            else
               Start_Col := 0;
            end if;
         end if;
      else
         Stop_Row := CR;
         Stop_Col := CC;
         if CC > 0 then
            Start_Col := CC - 1;
         else
            Start_Col := 0;
         end if;
      end if;

      Tot := Se_Buffer.Get_Total_Lines;
      if ((Se_Block.Get_Block_Mode = Se_Block.BLOCK_MODE_SOLIDIFIED and then
           Stop_Col = 0) or else
          (Se_Block.Get_Block_Mode /= Se_Block.BLOCK_MODE_SOLIDIFIED and then
           CC = 0))
      then
         if CR > 0 then
            CR := CR - 1;
         elsif Tot > 0 then
            CR := Tot - 1;
         end if;
         Start_Col := 9999;
      end if;

      if Find_Prev_Bounded
        (CR, Start_Col, Stop_Row, Stop_Col,
         G_Search_Query (1 .. Q_Len), G_Search_Case_Sensitive,
         M_Row, M_Col)
      then
         G_Had_Previous_Match := True;
         Jump_And_Highlight_Match (M_Row, M_Col, Q_Len);
      elsif G_Had_Previous_Match then
         Se_Ui_Modal.Modal_Alert
           ("Search Completed", "Search completed.", "");
      else
         Se_Block.Cancel_Block;
         Se_Ui_Render.Render_All_Lines;
         Se_Ui_Modal.Modal_Alert
           ("Pattern Not Found", "Pattern not found.", "");
      end if;
   end Do_Ctrl_P_Prev;

   procedure Do_Ctrl_R_Replace is
      K             : Natural;
      M_Row, M_Col  : Natural;
      Q_Len         : Natural;
      Rep_Len       : Natural;
      Res           : Natural;
      Replace_All   : Boolean := False;
      Do_Rep        : Boolean := True;
      Forward       : Boolean := True;
      Has_Match     : Boolean := False;
      Cur_R, Cur_C  : Natural;
      Orig_R, Orig_C: Natural;
      SR, SC, ER, EC: Natural;
      Replace_Count : Natural := 0;
   begin
      Do_Ctrl_F_Find;
      if G_Search_Query_Len = 0 then
         Se_Ui_Render.Render_All_Lines;
         return;
      end if;

      declare
         Rep_Buf : String (1 .. 100);
         R_Len   : Natural;
      begin
         K := Se_Ui_Modal.Modal_Prompt_Replace_Text (Rep_Buf, R_Len);
         if K /= Se_Config.KEY_ENTER then
            Se_Ui_Render.Render_All_Lines;
            return;
         end if;
         G_Replace_Str_Len := R_Len;
         if R_Len > 0 then
            G_Replace_Str (1 .. R_Len) := Rep_Buf (1 .. R_Len);
         end if;
      end;

      Q_Len := G_Search_Query_Len;
      Rep_Len := G_Replace_Str_Len;

      if Se_Block.Get_Block_Mode = Se_Block.BLOCK_MODE_SOLIDIFIED then
         Se_Block.Get_Norm_Bounds (SR, SC, ER, EC);
         Cur_R := SR;
         Cur_C := SC;
      else
         Cur_R := Se_Buffer.G_Cur_Row;
         if Se_Buffer.G_Cur_Col >= Q_Len then
            Cur_C := Se_Buffer.G_Cur_Col - Q_Len;
         else
            Cur_C := 0;
         end if;
      end if;
      Orig_R := Cur_R;
      Orig_C := Cur_C;

      loop
         if Forward then
            Has_Match := Find_Next_Bounded
              (Cur_R, Cur_C, Orig_R, Orig_C,
               G_Search_Query (1 .. Q_Len), G_Search_Case_Sensitive,
               M_Row, M_Col);
         else
            Has_Match := Find_Prev_Bounded
              (Cur_R, Cur_C, Orig_R, Orig_C,
               G_Search_Query (1 .. Q_Len), G_Search_Case_Sensitive,
               M_Row, M_Col);
         end if;

         exit when not Has_Match;

         Jump_And_Highlight_Match (M_Row, M_Col, Q_Len);

         Do_Rep := True;
         if not Replace_All then
            Res := Se_Ui_Modal.Modal_Confirm_Replace;
            if Res = Se_Ui_Modal.MODAL_RES_CANCEL then
               exit;
            elsif Res = Se_Ui_Modal.MODAL_RES_NO then
               Do_Rep := False;
            elsif Res = Se_Ui_Modal.MODAL_RES_ALL then
               Replace_All := True;
               Do_Rep := True;
               Forward := True;
            elsif Res = Se_Ui_Modal.MODAL_RES_REV then
               Forward := not Forward;
               Cur_R := M_Row;
               if Forward then
                  Cur_C := M_Col + 1;
               elsif M_Col > 0 then
                  Cur_C := M_Col - 1;
               else
                  Cur_C := 0;
               end if;
            end if;
         end if;

         if Do_Rep and then
            (Replace_All or else Res /= Se_Ui_Modal.MODAL_RES_REV)
         then
            declare
               Cur_Line : constant String :=
                 Se_Buffer.Get_Line_Str (M_Row);
               Head     : constant String :=
                 (if M_Col > 0 then Cur_Line (Cur_Line'First ..
                    Cur_Line'First + M_Col - 1) else "");
               Tail_Idx : constant Natural := M_Col + Q_Len;
               Tail     : constant String :=
                 (if Tail_Idx < Cur_Line'Length then
                    Cur_Line (Cur_Line'First + Tail_Idx .. Cur_Line'Last)
                  else "");
               Rep      : constant String :=
                 G_Replace_Str (1 .. Rep_Len);
            begin
               if Cur_Line'Length + Rep_Len - Q_Len <=
                  Se_Config.MAX_INPUT_LINE_CHARS
               then
                  Se_Buffer.Set_Line_Str (M_Row, Head & Rep & Tail);
                  Se_Buffer.G_File_Modified := 1;
                  Replace_Count := Replace_Count + 1;
                  Se_Buffer.G_Cur_Row := M_Row;
                  Se_Buffer.G_Cur_Col := M_Col + Rep_Len;
                  Se_Buffer.Unpack_Line (M_Row);
                  Cur_R := M_Row;
                  if Forward then
                     Cur_C := M_Col + Rep_Len;
                  elsif M_Col > 0 then
                     Cur_C := M_Col - 1;
                  else
                     Cur_C := 0;
                  end if;
               else
                  Cur_R := M_Row;
                  if Forward then
                     Cur_C := M_Col + 1;
                  elsif M_Col > 0 then
                     Cur_C := M_Col - 1;
                  else
                     Cur_C := 0;
                  end if;
               end if;
            end;
         elsif not Do_Rep then
            Cur_R := M_Row;
            if Forward then
               Cur_C := M_Col + 1;
            elsif M_Col > 0 then
               Cur_C := M_Col - 1;
            else
               Cur_C := 0;
            end if;
         end if;

         exit when Replace_Count > 10000;
      end loop;

      Se_Block.Cancel_Block;
      Se_Ui_Render.Render_All_Lines;
      declare
         Cnt_Str : constant String :=
           Ada.Strings.Fixed.Trim
             (Natural'Image (Replace_Count), Ada.Strings.Left);
      begin
         Se_Ui_Modal.Modal_Alert
           ("Replace Done",
            "Replace done: " & Cnt_Str & " replacement(s).", "");
      end;
   end Do_Ctrl_R_Replace;

end Se_Search;
