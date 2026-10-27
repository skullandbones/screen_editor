with Ada.Characters.Handling;
with Ada.Strings.Fixed;
with Se_Config;
with Se_Buffer;
with Se_Hal;
with Se_Ui_Render;
with Se_Ui_Modal;
with Se_Beautify;

package body Se_Plugin_Mgr is

   use Ada.Characters.Handling;
   use Ada.Strings.Fixed;

   procedure Run_Rot13_Line is
      Ch : Character;
   begin
      if Se_Buffer.G_Active_Line_Len > 0 then
         for I in 1 .. Se_Buffer.G_Active_Line_Len loop
            Ch := Se_Buffer.G_Active_Line_Buf (I);
            if Ch in 'a' .. 'z' then
               Se_Buffer.G_Active_Line_Buf (I) :=
                 Character'Val
                   (Character'Pos ('a') +
                    ((Character'Pos (Ch) - Character'Pos ('a') + 13) mod 26));
            elsif Ch in 'A' .. 'Z' then
               Se_Buffer.G_Active_Line_Buf (I) :=
                 Character'Val
                   (Character'Pos ('A') +
                    ((Character'Pos (Ch) - Character'Pos ('A') + 13) mod 26));
            end if;
         end loop;
         Se_Buffer.G_Active_Line_Dirty := 1;
         Se_Buffer.G_File_Modified := 1;
         Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);
      end if;
   end Run_Rot13_Line;

   procedure Run_Word_Count is
      Tot     : constant Natural := Se_Buffer.Get_Total_Lines;
      Words   : Natural := 0;
      Chars   : Natural := 0;
      In_Word : Boolean;
      Ch      : Character;
      Msg     : String (1 .. 80) := (others => ' ');
      M_Len   : Natural;
   begin
      Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);

      for R in 0 .. Tot - 1 loop
         declare
            Line : constant String := Se_Buffer.Get_Line_Str (R);
         begin
            Chars := Chars + Line'Length;
            In_Word := False;
            for I in Line'Range loop
               Ch := Line (I);
               if Ch = ' ' or else Ch = Character'Val (9) then
                  In_Word := False;
               elsif not In_Word then
                  In_Word := True;
                  Words := Words + 1;
               end if;
            end loop;
         end;
      end loop;

      declare
         S_Tot   : constant String :=
           Trim (Natural'Image (Tot), Ada.Strings.Both);
         S_Words : constant String :=
           Trim (Natural'Image (Words), Ada.Strings.Both);
         S_Chars : constant String :=
           Trim (Natural'Image (Chars), Ada.Strings.Both);
         Res     : constant String :=
           "Lines: " & S_Tot & "  Words: " & S_Words & "  Chars: " & S_Chars;
      begin
         M_Len := Natural'Min (Res'Length, Msg'Length);
         Msg (1 .. M_Len) := Res (Res'First .. Res'First + M_Len - 1);
         Se_Ui_Modal.Modal_Alert ("Document Statistics", Msg (1 .. M_Len), "");
      end;
   end Run_Word_Count;

   function Get_Palette_Item (Idx : Natural) return String is
   begin
      case Idx is
         when 0 => return "1. ROT13    - Cipher Active Line";
         when 1 => return "2. WORDCNT  - Document Word Count";
         when 2 => return "3. BEAUTIFY - Format Z80/C Source";
         when others => return "";
      end case;
   end Get_Palette_Item;

   procedure Show_Plugin_Palette is
      Rows, Cols  : Natural;
      Top, Left   : Natural;
      Width       : constant := 50;
      Height      : constant := 9;
      Inner_W     : constant := Width - 2;
      Footer      : constant String :=
        "[Up/Down]=Select  [Enter]=Run  [ESC]=Cancel";
      F_Pad       : constant Natural := (Inner_W - Footer'Length) / 2;
      Sel         : Natural := 0;
      K           : Natural;
      Prev_Splash : constant Natural :=
        Se_Ui_Render.Get_Is_Splash_Screen;
   begin
      Se_Ui_Render.Set_Is_Splash_Screen (1);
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

      Se_Ui_Modal.Modal_Draw_Frame (Top, Left, Width, Height, "Plugin Palette");
      Se_Hal.Hal_Console_Locate (Top + 3, Left + 3);
      Se_Hal.Hal_Console_Puts ("Select a plugin to execute:");

      Se_Hal.Hal_Console_Locate (Top + 7, Left + 1 + F_Pad);
      Se_Hal.Hal_Console_Puts (Footer);
      Se_Hal.Hal_Console_Set_Cursor_Vis (0);

      loop
         for I in 0 .. 2 loop
            Se_Hal.Hal_Console_Locate (Top + 4 + I, Left + 3);
            if I = Sel then
               Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_INVERSE);
               Se_Hal.Hal_Console_Puts ("> ");
            else
               Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_NORMAL);
               Se_Hal.Hal_Console_Puts ("  ");
            end if;
            Se_Hal.Hal_Console_Puts (Get_Palette_Item (I));
            Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_NORMAL);
         end loop;

         K := Se_Hal.Hal_Keyboard_Get_Key;
         if K /= 0 then
            if K = Se_Config.KEY_ESC then
               Se_Ui_Render.Set_Is_Splash_Screen (Prev_Splash);
               if Prev_Splash = 0 then
                  Se_Hal.Hal_Console_Set_Cursor_Vis (1);
                  Se_Ui_Render.Render_All_Lines;
               end if;
               return;
            end if;

            if K = Se_Config.KEY_UP then
               if Sel > 0 then Sel := Sel - 1; else Sel := 2; end if;
            elsif K = Se_Config.KEY_DOWN or else K = Se_Config.KEY_TAB
              or else K = 9
            then
               Sel := (Sel + 1) mod 3;
            elsif K = Character'Pos ('1') or else K = Character'Pos ('r')
              or else K = Character'Pos ('R')
            then
               Sel := 0;
               exit;
            elsif K = Character'Pos ('2') or else K = Character'Pos ('w')
              or else K = Character'Pos ('W')
            then
               Sel := 1;
               exit;
            elsif K = Character'Pos ('3') or else K = Character'Pos ('b')
              or else K = Character'Pos ('B')
            then
               Sel := 2;
               exit;
            elsif K = Se_Config.KEY_ENTER then
               exit;
            end if;
         end if;
      end loop;

      Se_Ui_Render.Set_Is_Splash_Screen (Prev_Splash);
      case Sel is
         when 0 =>
            Run_Rot13_Line;
            Se_Ui_Render.Render_All_Lines;
         when 1 =>
            Run_Word_Count;
         when 2 =>
            Se_Beautify.Beautify_Buffer;
         when others =>
            null;
      end case;

      if Prev_Splash = 0 then
         Se_Hal.Hal_Console_Set_Cursor_Vis (1);
         Se_Ui_Render.Render_All_Lines;
      end if;
   end Show_Plugin_Palette;

   procedure Plugin_Manager_Ui is
      Rows, Cols  : Natural;
      Top, Left   : Natural;
      Width       : constant := 50;
      Height      : constant := 9;
      Inner_W     : constant := Width - 2;
      Footer      : constant String :=
        "[Up/Down]=Select  [Enter]=Apply  [ESC]=Cancel";
      F_Pad       : constant Natural := (Inner_W - Footer'Length) / 2;
      Sel         : Natural;
      K           : Natural;
      Dum         : Integer;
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

      Se_Ui_Modal.Modal_Draw_Frame (Top, Left, Width, Height, "Plugin Manager");
      Se_Hal.Hal_Console_Locate (Top + 3, Left + 3);
      Se_Hal.Hal_Console_Puts ("Configure Plugin System:");

      Se_Hal.Hal_Console_Locate (Top + 7, Left + 1 + F_Pad);
      Se_Hal.Hal_Console_Puts (Footer);

      Sel := Se_Config.G_Config.Plugin_Mode;
      if Sel > 2 then Sel := 0; end if;
      Se_Hal.Hal_Console_Set_Cursor_Vis (0);

      loop
         Se_Hal.Hal_Console_Locate (Top + 4, Left + 3);
         if Sel = Se_Config.PLUGIN_MODE_AUTOLOAD then
            Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_INVERSE);
         end if;
         Se_Hal.Hal_Console_Puts ("1. Autoload Plugins");
         Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_NORMAL);

         Se_Hal.Hal_Console_Locate (Top + 5, Left + 3);
         if Sel = Se_Config.PLUGIN_MODE_ONDEMAND then
            Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_INVERSE);
         end if;
         Se_Hal.Hal_Console_Puts ("2. Load on Demand");
         Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_NORMAL);

         Se_Hal.Hal_Console_Locate (Top + 6, Left + 3);
         if Sel = Se_Config.PLUGIN_MODE_DISABLED then
            Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_INVERSE);
         end if;
         Se_Hal.Hal_Console_Puts ("3. Disable Plugins");
         Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_NORMAL);

         K := Se_Hal.Hal_Keyboard_Get_Key;
         if K /= 0 then
            if K = Se_Config.KEY_ESC then
               return;
            end if;

            if K = Se_Config.KEY_UP and then Sel > 0 then
               Sel := Sel - 1;
            elsif K = Se_Config.KEY_DOWN and then Sel < 2 then
               Sel := Sel + 1;
            elsif K = Character'Pos ('1') then
               Sel := Se_Config.PLUGIN_MODE_AUTOLOAD;
               exit;
            elsif K = Character'Pos ('2') then
               Sel := Se_Config.PLUGIN_MODE_ONDEMAND;
               exit;
            elsif K = Character'Pos ('3') then
               Sel := Se_Config.PLUGIN_MODE_DISABLED;
               exit;
            elsif K = Se_Config.KEY_ENTER then
               exit;
            end if;
         end if;
      end loop;

      Se_Config.G_Config.Plugin_Mode := Sel;
      Dum := Se_Config.Config_Save;
      pragma Unreferenced (Dum);
   end Plugin_Manager_Ui;

end Se_Plugin_Mgr;
