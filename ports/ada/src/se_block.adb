with Ada.Characters.Handling;
with Ada.Strings.Fixed;
with Se_Buffer;
with Se_Hal;
with Se_Ui_Render;
with Se_Ui_Modal;
with Se_Ui_Browser;
with Se_File_Io;
with Se_Editor;

package body Se_Block is

   use Ada.Characters.Handling;
   use Ada.Strings.Fixed;

   function Get_Block_Mode return Natural is
   begin
      return G_Block.Block_Mode;
   end Get_Block_Mode;

   procedure Normalize_Block_Bounds is
      CR, CC         : Natural;
      SR, SC, ER, EC : Natural;
   begin
      if G_Block.Block_Mode = BLOCK_MODE_OFF then
         G_Block.Norm_Start_Row := 0;
         G_Block.Norm_Start_Col := 0;
         G_Block.Norm_End_Row   := 0;
         G_Block.Norm_End_Col   := 0;
         return;
      end if;

      if G_Block.Block_Mode = BLOCK_MODE_SOLIDIFIED then
         G_Block.Norm_Start_Row := G_Block.Start_Row;
         G_Block.Norm_Start_Col := G_Block.Start_Col;
         G_Block.Norm_End_Row   := G_Block.End_Row;
         G_Block.Norm_End_Col   := G_Block.End_Col;
         return;
      end if;

      if G_Block.Block_Mode = BLOCK_MODE_SELECTING then
         Se_Buffer.Get_Cur_Pos (CR, CC);
         G_Block.End_Row := CR;
         G_Block.End_Col := CC;
      end if;

      SR := G_Block.Start_Row;
      SC := G_Block.Start_Col;
      ER := G_Block.End_Row;
      EC := G_Block.End_Col;

      if SR > ER or else (SR = ER and then SC > EC) then
         G_Block.Norm_Start_Row := ER;
         G_Block.Norm_Start_Col := EC + 1;
         G_Block.Norm_End_Row   := SR;
         G_Block.Norm_End_Col   := SC + 1;
      else
         G_Block.Norm_Start_Row := SR;
         G_Block.Norm_Start_Col := SC;
         G_Block.Norm_End_Row   := ER;
         G_Block.Norm_End_Col   := EC;
      end if;
   end Normalize_Block_Bounds;

   procedure Set_Block_Bounds
     (Mode, S_Row, S_Col, E_Row, E_Col : Natural)
   is
   begin
      G_Block.Block_Mode := Mode;
      G_Block.Start_Row  := S_Row;
      G_Block.Start_Col  := S_Col;
      G_Block.End_Row    := E_Row;
      G_Block.End_Col    := E_Col;
      Normalize_Block_Bounds;
   end Set_Block_Bounds;

   procedure Get_Norm_Bounds
     (S_Row, S_Col, E_Row, E_Col : out Natural)
   is
   begin
      Normalize_Block_Bounds;
      S_Row := G_Block.Norm_Start_Row;
      S_Col := G_Block.Norm_Start_Col;
      E_Row := G_Block.Norm_End_Row;
      E_Col := G_Block.Norm_End_Col;
   end Get_Norm_Bounds;

   procedure Start_New_Block_At_Cursor is
      CR, CC : Natural;
   begin
      Se_Buffer.Get_Cur_Pos (CR, CC);
      G_Block.Block_Mode := BLOCK_MODE_SELECTING;
      G_Block.Start_Row  := CR;
      G_Block.Start_Col  := CC;
      G_Block.End_Row    := CR;
      G_Block.End_Col    := CC;
      Normalize_Block_Bounds;
   end Start_New_Block_At_Cursor;

   procedure Toggle_Block_Mode is
      CR, CC : Natural;
   begin
      if G_Block.Block_Mode = BLOCK_MODE_OFF then
         Se_Buffer.Get_Cur_Pos (CR, CC);
         G_Block.Block_Mode := BLOCK_MODE_SELECTING;
         G_Block.Start_Row  := CR;
         G_Block.Start_Col  := CC;
         G_Block.End_Row    := CR;
         G_Block.End_Col    := CC;
         Normalize_Block_Bounds;
      else
         Cancel_Block;
      end if;
   end Toggle_Block_Mode;

   procedure Cancel_Block is
   begin
      G_Block.Block_Mode := BLOCK_MODE_OFF;
      Se_Ui_Render.Render_All_Lines;
   end Cancel_Block;

   procedure Solidify_Block is
      CR, CC : Natural;
   begin
      if G_Block.Block_Mode = BLOCK_MODE_SELECTING then
         Se_Buffer.Get_Cur_Pos (CR, CC);
         G_Block.End_Row    := CR;
         G_Block.End_Col    := CC;
         Normalize_Block_Bounds;
         G_Block.Start_Row  := G_Block.Norm_Start_Row;
         G_Block.Start_Col  := G_Block.Norm_Start_Col;
         G_Block.End_Row    := G_Block.Norm_End_Row;
         G_Block.End_Col    := G_Block.Norm_End_Col;
         G_Block.Block_Mode := BLOCK_MODE_SOLIDIFIED;
         Normalize_Block_Bounds;
         if G_Block.Norm_Start_Row = G_Block.Norm_End_Row
           and then G_Block.Norm_Start_Col = G_Block.Norm_End_Col
         then
            Cancel_Block;
         end if;
      end if;
   end Solidify_Block;

   function Is_Char_In_Block (Row, Col : Natural) return Boolean is
      SR, SC, ER, EC : Natural;
   begin
      if G_Block.Block_Mode = BLOCK_MODE_OFF then
         return False;
      end if;

      if G_Block.Block_Mode = BLOCK_MODE_SELECTING then
         Normalize_Block_Bounds;
      end if;

      SR := G_Block.Norm_Start_Row;
      SC := G_Block.Norm_Start_Col;
      ER := G_Block.Norm_End_Row;
      EC := G_Block.Norm_End_Col;

      if Row < SR or else Row > ER then
         return False;
      end if;

      if SR = ER then
         return Col >= SC and then Col < EC;
      end if;

      if Row = SR then
         return Col >= SC;
      end if;
      if Row = ER then
         return Col < EC;
      end if;

      return True;
   end Is_Char_In_Block;

   procedure Do_Delete_Block is
      SR, SC, ER, EC : Natural;
      Del_Count      : Natural;
      Dum            : Natural;
   begin
      if G_Block.Block_Mode = BLOCK_MODE_OFF then
         return;
      end if;

      Get_Norm_Bounds (SR, SC, ER, EC);
      Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);

      if SR = ER then
         declare
            Line : constant String := Se_Buffer.Get_Line_Str (SR);
            L_EC : Natural := EC;
         begin
            if SC < Line'Length then
               if L_EC > Line'Length then
                  L_EC := Line'Length;
               end if;
               if L_EC > SC then
                  Del_Count := L_EC - SC;
                  declare
                     Head : constant String := Line (Line'First ..
                       Line'First + SC - 1);
                     Tail : constant String := Line (Line'First + L_EC ..
                       Line'Last);
                  begin
                     Se_Buffer.Set_Line_Str (SR, Head & Tail);
                     Se_Buffer.G_File_Modified := 1;
                  end;
               end if;
            end if;
         end;
      else
         declare
            Start_Line : constant String := Se_Buffer.Get_Line_Str (SR);
            End_Line   : constant String := Se_Buffer.Get_Line_Str (ER);
            Head_Len   : constant Natural :=
              Natural'Min (SC, Start_Line'Length);
            Tail_Start : constant Natural :=
              Natural'Min (EC, End_Line'Length);
            Head       : constant String :=
              Start_Line (Start_Line'First .. Start_Line'First + Head_Len - 1);
            Tail       : constant String :=
              End_Line (End_Line'First + Tail_Start .. End_Line'Last);
            I          : Natural;
            Res        : Integer;
            pragma Unreferenced (Res);
         begin
            Se_Buffer.Set_Line_Str (SR, Head & Tail);
            I := ER;
            while I > SR loop
               Res := Se_Buffer.Delete_Line_At (I);
               I := I - 1;
            end loop;
            Se_Buffer.G_File_Modified := 1;
         end;
      end if;

      Se_Buffer.G_Cur_Row := SR;
      Se_Buffer.G_Cur_Col := SC;
      Se_Buffer.G_Target_Vis_Col := Se_Editor.Calc_Visual_Col;
      Se_Buffer.Unpack_Line (SR);
      G_Block.Block_Mode := BLOCK_MODE_OFF;
      Dum := Se_Editor.Update_Horizontal_Pan;
      pragma Unreferenced (Dum);
      Se_Ui_Render.Render_All_Lines;
   end Do_Delete_Block;

   function Get_Selected_Block_Text return String is
      SR, SC, ER, EC : Natural;
   begin
      if G_Block.Block_Mode = BLOCK_MODE_OFF then
         return "";
      end if;
      Get_Norm_Bounds (SR, SC, ER, EC);
      if Se_Buffer.G_Cur_Row < SR or else Se_Buffer.G_Cur_Row > ER
        or else (SR = ER and then (Se_Buffer.G_Cur_Col < SC
                 or else Se_Buffer.G_Cur_Col > EC))
      then
         Cancel_Block;
         return "";
      end if;

      if SR = ER then
         declare
            Line : constant String := Se_Buffer.Get_Line_Str (SR);
            L_EC : Natural := EC;
         begin
            if SC < Line'Length then
               if L_EC > Line'Length then L_EC := Line'Length; end if;
               if L_EC > SC then
                  return Line (Line'First + SC .. Line'First + L_EC - 1);
               end if;
            end if;
            return "";
         end;
      else
         declare
            Line : constant String := Se_Buffer.Get_Line_Str (SR);
         begin
            if SC < Line'Length then
               return Line (Line'First + SC .. Line'Last);
            end if;
            return "";
         end;
      end if;
   end Get_Selected_Block_Text;

   type Block_Lines is array (1 .. 1000) of String (1 .. 1000);
   type Block_Lens is array (1 .. 1000) of Natural;

   procedure Extract_Block
     (Lines : out Block_Lines;
      Lens  : out Block_Lens;
      Count : out Natural)
   is
      SR, SC, ER, EC : Natural;
      Total          : Natural := 0;
   begin
      Get_Norm_Bounds (SR, SC, ER, EC);
      if SR = ER then
         declare
            Line : constant String := Se_Buffer.Get_Line_Str (SR);
            L_EC : Natural := EC;
         begin
            Total := 1;
            if SC < Line'Length then
               if L_EC > Line'Length then L_EC := Line'Length; end if;
               if L_EC > SC then
                  Lens (1) := L_EC - SC;
                  Lines (1) (1 .. Lens (1)) :=
                    Line (Line'First + SC .. Line'First + L_EC - 1);
               else
                  Lens (1) := 0;
               end if;
            else
               Lens (1) := 0;
            end if;
         end;
      else
         for R in SR .. ER loop
            if Total < Block_Lines'Last then
               Total := Total + 1;
               declare
                  Line : constant String := Se_Buffer.Get_Line_Str (R);
                  Len  : constant Natural := Line'Length;
               begin
                  if R = SR then
                     if SC < Len then
                        Lens (Total) := Len - SC;
                        Lines (Total) (1 .. Lens (Total)) :=
                          Line (Line'First + SC .. Line'Last);
                     else
                        Lens (Total) := 0;
                     end if;
                  elsif R = ER then
                     declare
                        L_EC : constant Natural := Natural'Min (EC, Len);
                     begin
                        Lens (Total) := L_EC;
                        if L_EC > 0 then
                           Lines (Total) (1 .. L_EC) :=
                             Line (Line'First .. Line'First + L_EC - 1);
                        end if;
                     end;
                  else
                     Lens (Total) := Natural'Min (Len, 1000);
                     if Lens (Total) > 0 then
                        Lines (Total) (1 .. Lens (Total)) :=
                          Line (Line'First .. Line'First + Lens (Total) - 1);
                     end if;
                  end if;
               end;
            end if;
         end loop;
      end if;
      Count := Total;
   end Extract_Block;

   procedure Insert_Block_Text
     (Blk_Lines : Block_Lines;
      Blk_Lens  : Block_Lens;
      Count     : Natural)
   is
      CR, CC     : Natural;
      Cur_Line   : constant String :=
        Se_Buffer.Get_Line_Str (Se_Buffer.G_Cur_Row);
      Cur_Len    : constant Natural := Cur_Line'Length;
      Ins_Col    : Natural := Se_Buffer.G_Cur_Col;
      Res        : Integer;
      pragma Unreferenced (Res);
   begin
      if Count = 0 then
         return;
      end if;

      if Ins_Col > Cur_Len then
         Ins_Col := Cur_Len;
      end if;

      CR := Se_Buffer.G_Cur_Row;
      CC := Ins_Col;

      if Count = 1 then
         declare
            Head : constant String :=
              Cur_Line (Cur_Line'First .. Cur_Line'First + CC - 1);
            Tail : constant String :=
              Cur_Line (Cur_Line'First + CC .. Cur_Line'Last);
            Mid  : constant String :=
              Blk_Lines (1) (1 .. Blk_Lens (1));
         begin
            Se_Buffer.Set_Line_Str (CR, Head & Mid & Tail);
            Se_Buffer.G_Cur_Col := CC + Blk_Lens (1);
         end;
      else
         declare
            Head      : constant String :=
              Cur_Line (Cur_Line'First .. Cur_Line'First + CC - 1);
            Tail      : constant String :=
              Cur_Line (Cur_Line'First + CC .. Cur_Line'Last);
            First_Mid : constant String :=
              Blk_Lines (1) (1 .. Blk_Lens (1));
            Last_Mid  : constant String :=
              Blk_Lines (Count) (1 .. Blk_Lens (Count));
         begin
            Se_Buffer.Set_Line_Str (CR, Head & First_Mid);
            for I in 2 .. Count - 1 loop
               Res := Se_Buffer.Insert_Line_At
                 (CR + I - 1, Blk_Lines (I) (1 .. Blk_Lens (I)));
            end loop;
            Res := Se_Buffer.Insert_Line_At (CR + Count - 1, Last_Mid & Tail);
            Se_Buffer.G_Cur_Row := CR + Count - 1;
            Se_Buffer.G_Cur_Col := Blk_Lens (Count);
         end;
      end if;

      Se_Buffer.G_File_Modified := 1;
      Se_Buffer.G_Target_Vis_Col := Se_Editor.Calc_Visual_Col;
      Se_Buffer.Unpack_Line (Se_Buffer.G_Cur_Row);
   end Insert_Block_Text;

   procedure Do_Copy_Block is
      Lines : Block_Lines;
      Lens  : Block_Lens;
      Count : Natural;
      Dum   : Natural;
   begin
      if G_Block.Block_Mode = BLOCK_MODE_OFF then
         return;
      end if;
      Normalize_Block_Bounds;
      if Is_Char_In_Block (Se_Buffer.G_Cur_Row, Se_Buffer.G_Cur_Col) then
         return;
      end if;
      Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);
      Extract_Block (Lines, Lens, Count);
      Insert_Block_Text (Lines, Lens, Count);
      G_Block.Block_Mode := BLOCK_MODE_SOLIDIFIED;
      Dum := Se_Editor.Update_Horizontal_Pan;
      pragma Unreferenced (Dum);
      Se_Ui_Render.Render_All_Lines;
   end Do_Copy_Block;

   procedure Do_Move_Block is
      Lines      : Block_Lines;
      Lens       : Block_Lens;
      Count      : Natural;
      Orig_Cr    : Natural;
      Orig_Cc    : Natural;
      Target_Row : Natural;
      Target_Col : Natural;
      Tot        : Natural;
      End_Row    : Natural;
      End_Col    : Natural;
      SR, SC     : Natural;
      ER, EC     : Natural;
      Dum        : Natural;
   begin
      if G_Block.Block_Mode = BLOCK_MODE_OFF then
         return;
      end if;
      Normalize_Block_Bounds;
      if Is_Char_In_Block (Se_Buffer.G_Cur_Row, Se_Buffer.G_Cur_Col) then
         return;
      end if;
      Orig_Cr := Se_Buffer.G_Cur_Row;
      Orig_Cc := Se_Buffer.G_Cur_Col;
      Se_Buffer.Pack_Line (Orig_Cr);
      SR := G_Block.Norm_Start_Row;
      SC := G_Block.Norm_Start_Col;
      ER := G_Block.Norm_End_Row;
      EC := G_Block.Norm_End_Col;

      Target_Row := Orig_Cr;
      Target_Col := Orig_Cc;
      if Orig_Cr > ER or else (Orig_Cr = ER and then Orig_Cc >= EC) then
         if Orig_Cr = ER then
            if SR = ER then
               if Orig_Cc >= (EC - SC) then
                  Target_Col := Orig_Cc - (EC - SC);
               else
                  Target_Col := 0;
               end if;
            else
               Target_Row := SR;
               Target_Col := SC + (Orig_Cc - EC);
            end if;
         else
            Target_Row := Orig_Cr - (ER - SR);
         end if;
      end if;

      Extract_Block (Lines, Lens, Count);
      Do_Delete_Block;

      Tot := Se_Buffer.Get_Total_Lines;
      if Target_Row >= Tot then
         if Tot > 0 then
            Target_Row := Tot - 1;
         else
            Target_Row := 0;
         end if;
      end if;

      Se_Buffer.G_Cur_Row := Target_Row;
      Se_Buffer.Unpack_Line (Target_Row);
      if Target_Col > Se_Buffer.Get_Line_Len (Target_Row) then
         Target_Col := Se_Buffer.Get_Line_Len (Target_Row);
      end if;
      Se_Buffer.G_Cur_Col := Target_Col;

      Insert_Block_Text (Lines, Lens, Count);

      if Count = 1 then
         End_Row := Target_Row;
         End_Col := Target_Col + Lens (1);
      else
         End_Row := Target_Row + Count - 1;
         End_Col := Lens (Count);
      end if;

      Set_Block_Bounds
        (BLOCK_MODE_SOLIDIFIED, Target_Row, Target_Col, End_Row, End_Col);

      Se_Buffer.G_Cur_Row := Target_Row;
      Se_Buffer.G_Cur_Col := Target_Col;
      Se_Buffer.Unpack_Line (Target_Row);
      Dum := Se_Editor.Update_Horizontal_Pan;
      pragma Unreferenced (Dum);
      Se_Ui_Render.Render_All_Lines;
   end Do_Move_Block;

   procedure Do_Block_Menu_Popup is
      Rows, Cols : Natural;
      Top, Left  : Natural;
      Width      : constant := 50;
      Height     : constant := 7;
      Inner_W    : constant := Width - 2;
      Pad        : Natural;
      Metrics    : String (1 .. 50) := (others => ' ');
      M_Len      : Natural;
      Line5      : String (1 .. 50) := (others => ' ');
      L5_Len     : Natural;
      Line6      : constant String :=
        "[^D]=Del  [^S]=Save  [^B]=Clear  [ESC]=Close";
      Key        : Natural;
      SR, SC     : Natural;
      ER, EC     : Natural;
      Cnt        : Natural;
   begin
      if G_Block.Block_Mode = BLOCK_MODE_OFF then
         return;
      end if;

      Normalize_Block_Bounds;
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

      Se_Ui_Modal.Modal_Draw_Frame
        (Top, Left, Width, Height, "Block Operations");

      -- Row 4: Selection count
      if G_Block.Block_Mode = BLOCK_MODE_SOLIDIFIED then
         Metrics (1 .. 14) := "Marked Block: ";
         M_Len := 14;
      else
         Metrics (1 .. 11) := "Selection: ";
         M_Len := 11;
      end if;

      if G_Block.Norm_Start_Row = G_Block.Norm_End_Row then
         if G_Block.Norm_End_Col >= G_Block.Norm_Start_Col then
            Cnt := G_Block.Norm_End_Col - G_Block.Norm_Start_Col;
         else
            Cnt := 0;
         end if;
         declare
            C_Str : constant String :=
              Trim (Natural'Image (Cnt), Ada.Strings.Both);
         begin
            Metrics (M_Len + 1 .. M_Len + C_Str'Length) := C_Str;
            M_Len := M_Len + C_Str'Length;
            if Cnt = 1 then
               Metrics (M_Len + 1 .. M_Len + 5) := " char";
               M_Len := M_Len + 5;
            else
               Metrics (M_Len + 1 .. M_Len + 6) := " chars";
               M_Len := M_Len + 6;
            end if;
         end;
      else
         Cnt := G_Block.Norm_End_Row - G_Block.Norm_Start_Row;
         if G_Block.Norm_End_Col > 0 then
            Cnt := Cnt + 1;
         end if;
         declare
            C_Str : constant String :=
              Trim (Natural'Image (Cnt), Ada.Strings.Both);
         begin
            Metrics (M_Len + 1 .. M_Len + C_Str'Length) := C_Str;
            M_Len := M_Len + C_Str'Length;
            if Cnt = 1 then
               Metrics (M_Len + 1 .. M_Len + 5) := " line";
               M_Len := M_Len + 5;
            else
               Metrics (M_Len + 1 .. M_Len + 6) := " lines";
               M_Len := M_Len + 6;
            end if;
         end;
      end if;

      Pad := (Inner_W - Natural'Min (M_Len, Inner_W)) / 2;
      Se_Hal.Hal_Console_Locate (Top + 3, Left + 1 + Pad);
      Se_Hal.Hal_Console_Puts (Metrics (1 .. Natural'Min (M_Len, Inner_W)));

      -- Row 5: Actions
      if G_Block.Block_Mode = BLOCK_MODE_SOLIDIFIED then
         Line5 (1 .. 36) := "[^C]=Copy Block      [^X]=Move Block";
         L5_Len := 36;
      else
         Line5 (1 .. 42) := "[Enter]=Lock/Set    [^C]=Copy    [^X]=Move";
         L5_Len := 42;
      end if;
      Pad := (Inner_W - Natural'Min (L5_Len, Inner_W)) / 2;
      Se_Hal.Hal_Console_Locate (Top + 4, Left + 1 + Pad);
      Se_Hal.Hal_Console_Puts (Line5 (1 .. Natural'Min (L5_Len, Inner_W)));

      -- Row 6: Commands
      Pad := (Inner_W - Natural'Min (Line6'Length, Inner_W)) / 2;
      Se_Hal.Hal_Console_Locate (Top + 5, Left + 1 + Pad);
      Se_Hal.Hal_Console_Puts
        (Line6 (1 .. Natural'Min (Line6'Length, Inner_W)));

      Se_Hal.Hal_Console_Set_Cursor_Vis (0);

      loop
         Key := Se_Hal.Hal_Keyboard_Get_Key;
         if Key /= 0 then
            if Key in Character'Pos ('a') .. Character'Pos ('z') then
               Key := Key - 32;
            end if;

            if Key = Se_Config.KEY_ESC then
               exit;
            end if;

            if Key = Se_Config.KEY_CTRL_B or else Key = Character'Pos ('B') then
               Cancel_Block;
               exit;
            end if;

            Solidify_Block;

            if Key = Se_Config.KEY_ENTER then
               exit;
            elsif Key = Se_Config.KEY_CTRL_C
              or else Key = Character'Pos ('C')
            then
               Do_Copy_Block;
               exit;
            elsif Key = Se_Config.KEY_CTRL_X
              or else Key = Character'Pos ('X')
            then
               Do_Move_Block;
               exit;
            elsif Key = Se_Config.KEY_CTRL_D
              or else Key = Character'Pos ('D')
              or else Key = Se_Config.KEY_DEL
            then
               Do_Delete_Block;
               exit;
            elsif Key = Se_Config.KEY_CTRL_S
              or else Key = Character'Pos ('S')
            then
               declare
                  F_Name : constant String :=
                    Se_Ui_Browser.Ui_Browser_Save_Block_Dialog;
                  Res    : Integer;
                  pragma Unreferenced (Res);
               begin
                  if F_Name'Length > 0 then
                     Get_Norm_Bounds (SR, SC, ER, EC);
                     Res := Se_File_Io.File_Save_Block
                       (F_Name, SR, ER, Se_Buffer.G_File_Format);
                  end if;
               end;
               exit;
            end if;
         end if;
      end loop;

      Se_Hal.Hal_Console_Set_Cursor_Vis (1);
      Se_Ui_Render.Render_All_Lines;
   end Do_Block_Menu_Popup;

end Se_Block;
