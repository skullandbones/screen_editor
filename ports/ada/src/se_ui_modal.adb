with Ada.Characters.Handling;
with Ada.Strings.Fixed;
with Se_Config;
with Se_Buffer;
with Se_Hal;
with Se_Ui_Render;
with Se_Ui_Browser;
with Se_File_Io;
with Se_Editor;

package body Se_Ui_Modal is

   use Ada.Characters.Handling;
   use Ada.Strings.Fixed;

   procedure Modal_Draw_Row_Centered
     (Row, Left, Width : Natural;
      Str              : String;
      Attr             : Natural := Se_Hal.ATTR_NORMAL)
   is
      Inner_W : constant Natural := Width - 2;
      Len     : constant Natural := Natural'Min (Str'Length, Inner_W);
      Pad     : constant Natural := (Inner_W - Len) / 2;
      Rem_Pad : constant Natural := Inner_W - Pad - Len;
   begin
      Se_Hal.Hal_Console_Locate (Row, Left);
      Se_Hal.Hal_Console_Putc ('|');
      for I in 1 .. Pad loop
         Se_Hal.Hal_Console_Putc (' ');
      end loop;
      if Attr /= Se_Hal.ATTR_NORMAL then
         Se_Hal.Hal_Console_Set_Attr (Attr);
      end if;
      if Len > 0 then
         Se_Hal.Hal_Console_Puts (Str (Str'First .. Str'First + Len - 1));
      end if;
      if Attr /= Se_Hal.ATTR_NORMAL then
         Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_NORMAL);
      end if;
      for I in 1 .. Rem_Pad loop
         Se_Hal.Hal_Console_Putc (' ');
      end loop;
      Se_Hal.Hal_Console_Putc ('|');
   end Modal_Draw_Row_Centered;

   procedure Modal_Draw_Row_Left
     (Row, Left, Width : Natural;
      Str              : String;
      Attr             : Natural := Se_Hal.ATTR_NORMAL)
   is
      Inner_W : constant Natural := Width - 2;
      Len     : constant Natural := Natural'Min (Str'Length, Inner_W);
      Rem_Pad : constant Natural := Inner_W - Len;
   begin
      Se_Hal.Hal_Console_Locate (Row, Left);
      Se_Hal.Hal_Console_Putc ('|');
      if Attr /= Se_Hal.ATTR_NORMAL then
         Se_Hal.Hal_Console_Set_Attr (Attr);
      end if;
      if Len > 0 then
         Se_Hal.Hal_Console_Puts (Str (Str'First .. Str'First + Len - 1));
      end if;
      if Attr /= Se_Hal.ATTR_NORMAL then
         Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_NORMAL);
      end if;
      for I in 1 .. Rem_Pad loop
         Se_Hal.Hal_Console_Putc (' ');
      end loop;
      Se_Hal.Hal_Console_Putc ('|');
   end Modal_Draw_Row_Left;

   procedure Modal_Draw_Horiz_Border (Row, Left, Width : Natural) is
      Inner_W : constant Natural := Width - 2;
   begin
      Se_Hal.Hal_Console_Locate (Row, Left);
      Se_Hal.Hal_Console_Putc ('+');
      for I in 1 .. Inner_W loop
         Se_Hal.Hal_Console_Putc ('-');
      end loop;
      Se_Hal.Hal_Console_Putc ('+');
   end Modal_Draw_Horiz_Border;

   procedure Modal_Draw_Frame
     (Top, Left, Width, Height : Natural;
      Title                    : String)
   is
      Inner_W : constant Natural := Width - 2;
   begin
      for R in 0 .. Height - 1 loop
         Se_Hal.Hal_Console_Locate (Top + R, Left);
         if R = 0 or else R = 2 or else R = Height - 1 then
            Se_Hal.Hal_Console_Putc ('+');
            for I in 1 .. Inner_W loop
               Se_Hal.Hal_Console_Putc ('-');
            end loop;
            Se_Hal.Hal_Console_Putc ('+');
         else
            Se_Hal.Hal_Console_Putc ('|');
            for I in 1 .. Inner_W loop
               Se_Hal.Hal_Console_Putc (' ');
            end loop;
            Se_Hal.Hal_Console_Putc ('|');
         end if;
      end loop;

      if Title'Length > 0 then
         declare
            T_Len : constant Natural := Natural'Min (Title'Length, Inner_W);
         begin
            Modal_Draw_Row_Centered
              (Top + 1, Left, Width,
               Title (Title'First .. Title'First + T_Len - 1),
               Se_Hal.ATTR_BOLD);
         end;
      end if;
   end Modal_Draw_Frame;

   procedure Modal_Alert (Title, Line1, Line2 : String) is
      Rows, Cols : Natural;
      Top, Left  : Natural;
      Width      : constant := MODAL_BOX_WIDTH;
      Height     : constant := 7;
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

      Modal_Draw_Frame (Top, Left, Width, Height, Title);

      if Line1'Length > 0 then
         Modal_Draw_Row_Centered (Top + 3, Left, Width, Line1);
      end if;
      if Line2'Length > 0 then
         Modal_Draw_Row_Centered (Top + 4, Left, Width, Line2);
      end if;

      Modal_Draw_Row_Centered
        (Top + 5, Left, Width, "Press any key to continue",
         Se_Hal.ATTR_INVERSE);

      Se_Hal.Hal_Console_Set_Cursor_Vis (0);
      while Se_Hal.Hal_Keyboard_Get_Key = 0 loop
         null;
      end loop;
      Se_Hal.Hal_Console_Set_Cursor_Vis (1);
      if Se_Ui_Render.Get_Is_Splash_Screen = 0 then
         Se_Ui_Render.Render_All_Lines;
      end if;
   end Modal_Alert;

   procedure Modal_Notify_Status (Title, Msg : String) is
   begin
      Modal_Alert (Title, Msg, "");
   end Modal_Notify_Status;

   procedure Modal_File_Not_Found (Filename : String) is
      Rows, Cols : Natural;
      Top, Left  : Natural;
      Width      : constant := MODAL_BOX_WIDTH;
      Height     : constant := 7;
      F_Name     : constant String :=
        (if Filename'Length > 0 then Filename else "(none)");
      Line1      : constant String := "'" & F_Name & "' was not found.";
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

      Modal_Draw_Frame (Top, Left, Width, Height, "File Not Found");
      Modal_Draw_Row_Centered (Top + 3, Left, Width, Line1);
      Modal_Draw_Row_Centered
        (Top + 4, Left, Width, "Specified file not found on disk.");
      Modal_Draw_Row_Centered
        (Top + 5, Left, Width, "Press any key to continue",
         Se_Hal.ATTR_INVERSE);

      Se_Hal.Hal_Console_Set_Cursor_Vis (0);
      while Se_Hal.Hal_Keyboard_Get_Key = 0 loop
         null;
      end loop;
      Se_Hal.Hal_Console_Set_Cursor_Vis (1);
   end Modal_File_Not_Found;

   function Modal_Confirm
     (Title, Desc, Question : String) return Natural
   is
      Rows, Cols : Natural;
      Top, Left  : Natural;
      Width      : constant := MODAL_BOX_WIDTH;
      Height     : constant := 7;
      Inner_W    : constant := Width - 2;
      Opts       : constant String := "[Y]es      [N]o      [ESC]=Cancel";
      O_Pad      : constant Natural := (Inner_W - Opts'Length) / 2;
      Sel        : Natural := 0;
      K          : Natural;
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

      Modal_Draw_Frame (Top, Left, Width, Height, Title);

      if Desc'Length > 0 then
         Modal_Draw_Row_Centered (Top + 3, Left, Width, Desc);
      end if;
      if Question'Length > 0 then
         Modal_Draw_Row_Centered (Top + 4, Left, Width, Question);
      end if;

      loop
         Se_Hal.Hal_Console_Locate (Top + 5, Left + 1 + O_Pad);
         if Sel = 0 then
            Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_INVERSE);
         end if;
         Se_Hal.Hal_Console_Puts ("[Y]es");
         Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_NORMAL);
         Se_Hal.Hal_Console_Puts ("      ");

         if Sel = 1 then
            Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_INVERSE);
         end if;
         Se_Hal.Hal_Console_Puts ("[N]o");
         Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_NORMAL);
         Se_Hal.Hal_Console_Puts ("      ");

         if Sel = 2 then
            Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_INVERSE);
         end if;
         Se_Hal.Hal_Console_Puts ("[ESC]=Cancel");
         Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_NORMAL);

         Se_Hal.Hal_Console_Set_Cursor_Vis (0);
         K := Se_Hal.Hal_Keyboard_Get_Key;
         if K /= 0 then
            if K = Character'Pos ('y') or else K = Character'Pos ('Y') then
               Se_Hal.Hal_Console_Set_Cursor_Vis (1);
               return MODAL_RES_YES;
            elsif K = Character'Pos ('n') or else K = Character'Pos ('N') then
               Se_Hal.Hal_Console_Set_Cursor_Vis (1);
               return MODAL_RES_NO;
            elsif K = Se_Config.KEY_ESC then
               Se_Hal.Hal_Console_Set_Cursor_Vis (1);
               return MODAL_RES_CANCEL;
            elsif K = Se_Config.KEY_LEFT then
               if Sel > 0 then Sel := Sel - 1; end if;
            elsif K = Se_Config.KEY_RIGHT then
               if Sel < 2 then Sel := Sel + 1; end if;
            elsif K = Se_Config.KEY_ENTER then
               Se_Hal.Hal_Console_Set_Cursor_Vis (1);
               if Sel = 0 then
                  return MODAL_RES_YES;
               elsif Sel = 1 then
                  return MODAL_RES_NO;
               else
                  return MODAL_RES_CANCEL;
               end if;
            end if;
         end if;
      end loop;
   end Modal_Confirm;

   function Modal_Confirm_Overwrite return Natural is
   begin
      return Modal_Confirm
        ("Overwrite File",
         "Existing file contents will be lost",
         "File already exists. Overwrite?");
   end Modal_Confirm_Overwrite;

   function Modal_Confirm_Save_Changes return Natural is
      Res    : Natural;
      F_Name : constant String := Se_Buffer.Get_Current_Filename;
   begin
      if Se_Buffer.G_File_Modified = 0 then
         return MODAL_RES_NO;
      end if;

      Res := Modal_Confirm
        ("Unsaved Modifications",
         "Any unsaved edits will be lost if discarded.",
         "Save changes?");

      if Res = MODAL_RES_YES then
         if F_Name'Length = 0 then
            declare
               Out_Name : constant String :=
                 Se_Ui_Browser.Ui_Browser_Save_Dialog;
            begin
               if Out_Name'Length > 0 then
                  if Se_File_Io.File_Save
                    (Out_Name, Se_Buffer.G_File_Format) = 0
                  then
                     null;
                  end if;
                  return MODAL_RES_YES;
               else
                  return MODAL_RES_CANCEL;
               end if;
            end;
         else
            if Se_File_Io.File_Save (F_Name, Se_Buffer.G_File_Format) = 0 then
               null;
            end if;
            return MODAL_RES_YES;
         end if;
      elsif Res = MODAL_RES_NO then
         Se_Buffer.G_File_Modified := 0;
      end if;

      return Res;
   end Modal_Confirm_Save_Changes;

   function Modal_Confirm_Replace return Natural is
      Rows, Cols : Natural;
      Top, Left  : Natural;
      Width      : constant := MODAL_BOX_WIDTH;
      Height     : constant := 7;
      Inner_W    : constant := Width - 2;
      Footer     : constant String :=
        "[Y]es  [N]o  [A]ll  [R]everse   [ESC]=Cancel";
      F_Pad      : constant Natural := (Inner_W - Footer'Length) / 2;
      K          : Natural;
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

      Modal_Draw_Frame (Top, Left, Width, Height, "Replace Confirmation");
      Modal_Draw_Row_Centered
        (Top + 3, Left, Width, "Replace this occurrence?");

      Se_Hal.Hal_Console_Locate (Top + 5, Left + 1 + F_Pad);
      Se_Hal.Hal_Console_Puts (Footer);
      Se_Hal.Hal_Console_Set_Cursor_Vis (0);

      loop
         K := Se_Hal.Hal_Keyboard_Get_Key;
         if K /= 0 then
            if K = Character'Pos ('y') or else K = Character'Pos ('Y')
              or else K = Se_Config.KEY_ENTER
            then
               return MODAL_RES_YES;
            elsif K = Character'Pos ('n') or else K = Character'Pos ('N') then
               return MODAL_RES_NO;
            elsif K = Character'Pos ('a') or else K = Character'Pos ('A') then
               return MODAL_RES_ALL;
            elsif K = Character'Pos ('r') or else K = Character'Pos ('R')
              or else K = Character'Pos ('p') or else K = Character'Pos ('P')
            then
               return MODAL_RES_REV;
            elsif K = Se_Config.KEY_ESC then
               return MODAL_RES_CANCEL;
            end if;
         end if;
      end loop;
   end Modal_Confirm_Replace;

   function Modal_Confirm_50x7
     (Title, Msg1, Msg2 : String) return Natural
   is
      Rows, Cols : Natural;
      Top, Left  : Natural;
      Width      : constant := MODAL_BOX_WIDTH;
      Height     : constant := 7;
      Inner_W    : constant := Width - 2;
      Opts       : constant String := " [Y]es      [N]o      [ESC]=Cancel";
      O_Pad      : constant Natural := (Inner_W - Opts'Length) / 2;
      Sel        : Natural := 0;
      K          : Natural;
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

      Se_Hal.Hal_Console_Set_Cursor_Vis (0);
      Modal_Draw_Frame (Top, Left, Width, Height, Title);

      if Msg1'Length > 0 then
         Modal_Draw_Row_Left (Top + 3, Left, Width, Msg1);
      end if;
      if Msg2'Length > 0 then
         Modal_Draw_Row_Centered (Top + 4, Left, Width, Msg2);
      end if;

      loop
         Se_Hal.Hal_Console_Locate (Top + 5, Left + 1 + O_Pad);
         Se_Hal.Hal_Console_Putc (' ');
         if Sel = 0 then
            Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_INVERSE);
         end if;
         Se_Hal.Hal_Console_Puts ("[Y]es");
         Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_NORMAL);
         Se_Hal.Hal_Console_Puts ("      ");

         if Sel = 1 then
            Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_INVERSE);
         end if;
         Se_Hal.Hal_Console_Puts ("[N]o");
         Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_NORMAL);
         Se_Hal.Hal_Console_Puts ("      ");

         if Sel = 2 then
            Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_INVERSE);
         end if;
         Se_Hal.Hal_Console_Puts ("[ESC]=Cancel");
         Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_NORMAL);

         K := Se_Hal.Hal_Keyboard_Get_Key;
         if K /= 0 then
            if K = Character'Pos ('y') or else K = Character'Pos ('Y') then
               Se_Hal.Hal_Console_Set_Cursor_Vis (1);
               return MODAL_RES_YES;
            elsif K = Character'Pos ('n') or else K = Character'Pos ('N') then
               Se_Hal.Hal_Console_Set_Cursor_Vis (1);
               return MODAL_RES_NO;
            elsif K = Se_Config.KEY_ESC then
               Se_Hal.Hal_Console_Set_Cursor_Vis (1);
               return MODAL_RES_CANCEL;
            elsif K = Se_Config.KEY_LEFT then
               if Sel > 0 then
                  Sel := Sel - 1;
               else
                  Sel := 2;
               end if;
            elsif K = Se_Config.KEY_RIGHT or else K = Se_Config.KEY_TAB then
               Sel := (Sel + 1) mod 3;
            elsif K = Se_Config.KEY_ENTER then
               Se_Hal.Hal_Console_Set_Cursor_Vis (1);
               if Sel = 0 then
                  return MODAL_RES_YES;
               elsif Sel = 1 then
                  return MODAL_RES_NO;
               else
                  return MODAL_RES_CANCEL;
               end if;
            end if;
         end if;
      end loop;
   end Modal_Confirm_50x7;

   function Modal_Prompt_Input_50x7
     (Title, Desc, Box_Prompt, Keys : String;
      Buf_Str                       : in out String;
      Buf_Len                       : in out Natural;
      Max_Len                       : Natural) return Natural
   is
      Rows, Cols : Natural;
      Top, Left  : Natural;
      Width      : constant := MODAL_BOX_WIDTH;
      Height     : constant := 7;
      Max_Vis    : constant := 24;
      Buf        : String (1 .. 256) := (others => ' ');
      Cur_Len    : Natural := 0;
      Cursor_Pos : Natural := 0;
      K          : Natural;
      Suffix_Pad : Natural;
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

      Cur_Len := Natural'Min (Buf_Len, Max_Vis);
      if Cur_Len > 0 then
         Buf (1 .. Cur_Len) :=
           Buf_Str (Buf_Str'First .. Buf_Str'First + Cur_Len - 1);
      end if;
      Cursor_Pos := Cur_Len;

      Se_Hal.Hal_Console_Set_Cursor_Vis (0);
      Modal_Draw_Frame (Top, Left, Width, Height, Title);
      Modal_Draw_Row_Left (Top + 3, Left, Width, Desc);
      Se_Hal.Hal_Console_Locate (Top + 5, Left);
      Se_Hal.Hal_Console_Puts (Keys);

      if Width > Box_Prompt'Length + 24 + 2 then
         Suffix_Pad := Width - (Box_Prompt'Length + 24 + 2);
      else
         Suffix_Pad := 0;
      end if;

      loop
         Se_Hal.Hal_Console_Locate (Top + 4, Left);
         Se_Hal.Hal_Console_Puts (Box_Prompt);
         for I in 0 .. 23 loop
            if I < Cur_Len then
               Se_Hal.Hal_Console_Putc (Buf (I + 1));
            else
               Se_Hal.Hal_Console_Putc (' ');
            end if;
         end loop;
         Se_Hal.Hal_Console_Putc (']');
         for I in 1 .. Suffix_Pad loop
            Se_Hal.Hal_Console_Putc (' ');
         end loop;
         Se_Hal.Hal_Console_Putc ('|');

         Se_Hal.Hal_Console_Locate
           (Top + 4, Left + Box_Prompt'Length + Cursor_Pos);
         Se_Hal.Hal_Console_Set_Cursor_Vis (1);

         K := Se_Hal.Hal_Keyboard_Get_Key;
         if K /= 0 then
            if K = Se_Config.KEY_ENTER then
               Se_Hal.Hal_Console_Set_Cursor_Vis (0);
               if Cur_Len > 0 then
                  Buf_Len := Cur_Len;
                  Buf_Str (Buf_Str'First .. Buf_Str'First + Cur_Len - 1) :=
                    Buf (1 .. Cur_Len);
                  return MODAL_RES_YES;
               end if;
            elsif K = Se_Config.KEY_ESC then
               Se_Hal.Hal_Console_Set_Cursor_Vis (0);
               return MODAL_RES_CANCEL;
            elsif K = Se_Config.KEY_LEFT then
               if Cursor_Pos > 0 then
                  Cursor_Pos := Cursor_Pos - 1;
               end if;
            elsif K = Se_Config.KEY_RIGHT then
               if Cursor_Pos < Cur_Len then
                  Cursor_Pos := Cursor_Pos + 1;
               end if;
            elsif K = Se_Config.KEY_HOME or else K = Se_Config.KEY_CTRL_A then
               Cursor_Pos := 0;
            elsif K = Se_Config.KEY_END or else K = Se_Config.KEY_CTRL_E then
               Cursor_Pos := Cur_Len;
            elsif K = Se_Config.KEY_BS or else K = Se_Config.KEY_BS_ALT then
               if Cursor_Pos > 0 then
                  for I in Cursor_Pos .. Cur_Len - 1 loop
                     Buf (I) := Buf (I + 1);
                  end loop;
                  Cur_Len := Cur_Len - 1;
                  Cursor_Pos := Cursor_Pos - 1;
               end if;
            elsif K = Se_Config.KEY_DEL or else K = Se_Config.KEY_CTRL_D then
               if Cursor_Pos < Cur_Len then
                  for I in Cursor_Pos + 1 .. Cur_Len - 1 loop
                     Buf (I) := Buf (I + 1);
                  end loop;
                  Cur_Len := Cur_Len - 1;
               end if;
            elsif K in 16#20# .. 16#7E# and then Cur_Len + 1 < Max_Len
              and then Cur_Len < 24
            then
               for I in reverse Cursor_Pos + 1 .. Cur_Len loop
                  Buf (I + 1) := Buf (I);
               end loop;
               Buf (Cursor_Pos + 1) := Character'Val (K);
               Cur_Len := Cur_Len + 1;
               Cursor_Pos := Cursor_Pos + 1;
            end if;
         end if;
      end loop;
   end Modal_Prompt_Input_50x7;

   procedure Draw_Input_Field
     (Row, Col   : Natural;
      Buf        : String;
      Buf_Len    : Natural;
      Cursor_Pos : Natural;
      Max_Vis    : Natural)
   is
      Scroll_Off : Natural := 0;
      Idx        : Natural;
   begin
      Se_Hal.Hal_Console_Locate (Row, Col);
      Se_Hal.Hal_Console_Putc ('[');
      Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_INVERSE);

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
      Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_NORMAL);
      Se_Hal.Hal_Console_Putc (']');
      Se_Hal.Hal_Console_Locate (Row, Col + 1 + (Cursor_Pos - Scroll_Off));
   end Draw_Input_Field;

   function Modal_Prompt_Text
     (Title, Prompt_Label : String;
      Out_Str             : out String;
      Out_Len             : out Natural) return Natural
   is
      Rows, Cols : Natural;
      Top, Left  : Natural;
      Width      : constant := MODAL_BOX_WIDTH;
      Height     : constant := 7;
      Max_Vis    : constant := 24;
      Inner_W    : constant := Width - 2;
      Field_Col  : Natural;
      Footer     : constant String :=
        "[Enter]=Confirm        [ESC]=Cancel";
      F_Pad      : constant Natural := (Inner_W - Footer'Length) / 2;
      Buf        : String (1 .. 100) := (others => ' ');
      Buf_Len    : Natural := 0;
      Cursor_Pos : Natural := 0;
      K          : Natural;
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

      Modal_Draw_Frame (Top, Left, Width, Height, Title);
      Se_Hal.Hal_Console_Locate (Top + 3, Left + 3);
      Se_Hal.Hal_Console_Puts (Prompt_Label);

      Field_Col := Left + 4 + Prompt_Label'Length;
      Se_Hal.Hal_Console_Locate (Top + 5, Left + 1 + F_Pad);
      Se_Hal.Hal_Console_Puts (Footer);

      Se_Hal.Hal_Console_Set_Cursor_Vis (1);
      Draw_Input_Field (Top + 3, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);

      loop
         K := Se_Hal.Hal_Keyboard_Get_Key;
         if K /= 0 then
            if K = Se_Config.KEY_ENTER or else K = Se_Config.KEY_ESC then
               Out_Len := Natural'Min (Buf_Len, Out_Str'Length);
               if Out_Len > 0 then
                  Out_Str (Out_Str'First .. Out_Str'First + Out_Len - 1) :=
                    Buf (1 .. Out_Len);
               end if;
               return K;
            elsif K = Se_Config.KEY_LEFT then
               if Cursor_Pos > 0 then
                  Cursor_Pos := Cursor_Pos - 1;
                  Draw_Input_Field
                    (Top + 3, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);
               end if;
            elsif K = Se_Config.KEY_RIGHT then
               if Cursor_Pos < Buf_Len then
                  Cursor_Pos := Cursor_Pos + 1;
                  Draw_Input_Field
                    (Top + 3, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);
               end if;
            elsif K = Se_Config.KEY_HOME or else K = Se_Config.KEY_CTRL_A then
               Cursor_Pos := 0;
               Draw_Input_Field
                 (Top + 3, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);
            elsif K = Se_Config.KEY_END or else K = Se_Config.KEY_CTRL_E then
               Cursor_Pos := Buf_Len;
               Draw_Input_Field
                 (Top + 3, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);
            elsif K = Se_Config.KEY_BS or else K = Se_Config.KEY_BS_ALT then
               if Cursor_Pos > 0 then
                  for I in Cursor_Pos .. Buf_Len - 1 loop
                     Buf (I) := Buf (I + 1);
                  end loop;
                  Buf_Len := Buf_Len - 1;
                  Cursor_Pos := Cursor_Pos - 1;
                  Draw_Input_Field
                    (Top + 3, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);
               end if;
            elsif K = Se_Config.KEY_DEL or else K = Se_Config.KEY_CTRL_D then
               if Cursor_Pos < Buf_Len then
                  for I in Cursor_Pos + 1 .. Buf_Len - 1 loop
                     Buf (I) := Buf (I + 1);
                  end loop;
                  Buf_Len := Buf_Len - 1;
                  Draw_Input_Field
                    (Top + 3, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);
               end if;
            elsif K in 16#20# .. 16#7E# and then Buf_Len < 64 then
               for I in reverse Cursor_Pos + 1 .. Buf_Len loop
                  Buf (I + 1) := Buf (I);
               end loop;
               Buf (Cursor_Pos + 1) := Character'Val (K);
               Buf_Len := Buf_Len + 1;
               Cursor_Pos := Cursor_Pos + 1;
               Draw_Input_Field
                 (Top + 3, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);
            end if;
         end if;
      end loop;
   end Modal_Prompt_Text;

   function Modal_Prompt_Replace_Text
     (Out_Str : out String;
      Out_Len : out Natural) return Natural
   is
      Rows, Cols : Natural;
      Top, Left  : Natural;
      Width      : constant := MODAL_BOX_WIDTH;
      Height     : constant := 7;
      Max_Vis    : constant := 24;
      Inner_W    : constant := Width - 2;
      Field_Col  : Natural;
      Footer     : constant String :=
        "[Enter]=Replace        [ESC]=Cancel";
      F_Pad      : constant Natural := (Inner_W - Footer'Length) / 2;
      Buf        : String (1 .. 100) := (others => ' ');
      Buf_Len    : Natural := 0;
      Cursor_Pos : Natural := 0;
      K          : Natural;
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

      Modal_Draw_Frame (Top, Left, Width, Height, "Replace Text");
      Se_Hal.Hal_Console_Locate (Top + 3, Left + 3);
      Se_Hal.Hal_Console_Puts ("Replace with: ");

      Field_Col := Left + 17;
      Se_Hal.Hal_Console_Locate (Top + 5, Left + 1 + F_Pad);
      Se_Hal.Hal_Console_Puts (Footer);

      Se_Hal.Hal_Console_Set_Cursor_Vis (1);
      Draw_Input_Field (Top + 3, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);

      loop
         K := Se_Hal.Hal_Keyboard_Get_Key;
         if K /= 0 then
            if K = Se_Config.KEY_ENTER or else K = Se_Config.KEY_ESC then
               Out_Len := Natural'Min (Buf_Len, Out_Str'Length);
               if Out_Len > 0 then
                  Out_Str (Out_Str'First .. Out_Str'First + Out_Len - 1) :=
                    Buf (1 .. Out_Len);
               end if;
               return K;
            elsif K = Se_Config.KEY_LEFT then
               if Cursor_Pos > 0 then
                  Cursor_Pos := Cursor_Pos - 1;
                  Draw_Input_Field
                    (Top + 3, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);
               end if;
            elsif K = Se_Config.KEY_RIGHT then
               if Cursor_Pos < Buf_Len then
                  Cursor_Pos := Cursor_Pos + 1;
                  Draw_Input_Field
                    (Top + 3, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);
               end if;
            elsif K = Se_Config.KEY_HOME or else K = Se_Config.KEY_CTRL_A then
               Cursor_Pos := 0;
               Draw_Input_Field
                 (Top + 3, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);
            elsif K = Se_Config.KEY_END or else K = Se_Config.KEY_CTRL_E then
               Cursor_Pos := Buf_Len;
               Draw_Input_Field
                 (Top + 3, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);
            elsif K = Se_Config.KEY_BS or else K = Se_Config.KEY_BS_ALT then
               if Cursor_Pos > 0 then
                  for I in Cursor_Pos .. Buf_Len - 1 loop
                     Buf (I) := Buf (I + 1);
                  end loop;
                  Buf_Len := Buf_Len - 1;
                  Cursor_Pos := Cursor_Pos - 1;
                  Draw_Input_Field
                    (Top + 3, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);
               end if;
            elsif K = Se_Config.KEY_DEL or else K = Se_Config.KEY_CTRL_D then
               if Cursor_Pos < Buf_Len then
                  for I in Cursor_Pos + 1 .. Buf_Len - 1 loop
                     Buf (I) := Buf (I + 1);
                  end loop;
                  Buf_Len := Buf_Len - 1;
                  Draw_Input_Field
                    (Top + 3, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);
               end if;
            elsif K in 16#20# .. 16#7E# and then Buf_Len < 64 then
               for I in reverse Cursor_Pos + 1 .. Buf_Len loop
                  Buf (I + 1) := Buf (I);
               end loop;
               Buf (Cursor_Pos + 1) := Character'Val (K);
               Buf_Len := Buf_Len + 1;
               Cursor_Pos := Cursor_Pos + 1;
               Draw_Input_Field
                 (Top + 3, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);
            end if;
         end if;
      end loop;
   end Modal_Prompt_Replace_Text;

   function Modal_Goto_Line return Boolean is
      Rows, Cols : Natural;
      Top, Left  : Natural;
      Width      : constant := MODAL_BOX_WIDTH;
      Height     : constant := 7;
      Max_Vis    : constant := 5;
      Inner_W    : constant := Width - 2;
      Field_Col  : Natural;
      Desc       : constant String := "Enter line number to jump to";
      D_Pad      : constant Natural := (Inner_W - Desc'Length) / 2;
      Footer     : constant String :=
        "[Enter]=Goto Line     [ESC]=Cancel";
      F_Pad      : constant Natural := (Inner_W - Footer'Length) / 2;
      Buf        : String (1 .. 10) := (others => ' ');
      Buf_Len    : Natural := 0;
      Cursor_Pos : Natural := 0;
      K          : Natural;
      Target     : Natural := 0;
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

      Modal_Draw_Frame (Top, Left, Width, Height, "Goto Line");
      Se_Hal.Hal_Console_Locate (Top + 3, Left + 1 + D_Pad);
      Se_Hal.Hal_Console_Puts (Desc);

      Se_Hal.Hal_Console_Locate (Top + 4, Left + 16);
      Se_Hal.Hal_Console_Puts ("Goto line: ");

      Field_Col := Left + 27;
      Se_Hal.Hal_Console_Locate (Top + 5, Left + 1 + F_Pad);
      Se_Hal.Hal_Console_Puts (Footer);

      Se_Hal.Hal_Console_Set_Cursor_Vis (1);
      Draw_Input_Field (Top + 4, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);

      loop
         K := Se_Hal.Hal_Keyboard_Get_Key;
         if K /= 0 then
            if K = Se_Config.KEY_ESC then
               if Se_Ui_Render.Get_Is_Splash_Screen = 0 then
                  Se_Ui_Render.Render_All_Lines;
               end if;
               return False;
            elsif K = Se_Config.KEY_ENTER then
               exit;
            elsif K = Se_Config.KEY_LEFT then
               if Cursor_Pos > 0 then
                  Cursor_Pos := Cursor_Pos - 1;
                  Draw_Input_Field
                    (Top + 4, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);
               end if;
            elsif K = Se_Config.KEY_RIGHT then
               if Cursor_Pos < Buf_Len then
                  Cursor_Pos := Cursor_Pos + 1;
                  Draw_Input_Field
                    (Top + 4, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);
               end if;
            elsif K = Se_Config.KEY_HOME or else K = Se_Config.KEY_CTRL_A then
               Cursor_Pos := 0;
               Draw_Input_Field
                 (Top + 4, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);
            elsif K = Se_Config.KEY_END or else K = Se_Config.KEY_CTRL_E then
               Cursor_Pos := Buf_Len;
               Draw_Input_Field
                 (Top + 4, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);
            elsif K = Se_Config.KEY_BS or else K = Se_Config.KEY_BS_ALT then
               if Cursor_Pos > 0 then
                  for I in Cursor_Pos .. Buf_Len - 1 loop
                     Buf (I) := Buf (I + 1);
                  end loop;
                  Buf_Len := Buf_Len - 1;
                  Cursor_Pos := Cursor_Pos - 1;
                  Draw_Input_Field
                    (Top + 4, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);
               end if;
            elsif K = Se_Config.KEY_DEL or else K = Se_Config.KEY_CTRL_D then
               if Cursor_Pos < Buf_Len then
                  for I in Cursor_Pos + 1 .. Buf_Len - 1 loop
                     Buf (I) := Buf (I + 1);
                  end loop;
                  Buf_Len := Buf_Len - 1;
                  Draw_Input_Field
                    (Top + 4, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);
               end if;
            elsif K in Character'Pos ('0') .. Character'Pos ('9')
              and then Buf_Len < Max_Vis
            then
               for I in reverse Cursor_Pos + 1 .. Buf_Len loop
                  Buf (I + 1) := Buf (I);
               end loop;
               Buf (Cursor_Pos + 1) := Character'Val (K);
               Buf_Len := Buf_Len + 1;
               Cursor_Pos := Cursor_Pos + 1;
               Draw_Input_Field
                 (Top + 4, Field_Col, Buf, Buf_Len, Cursor_Pos, Max_Vis);
            end if;
         end if;
      end loop;

      if Buf_Len > 0 then
         begin
            Target := Natural'Value (Buf (1 .. Buf_Len));
         exception
            when others =>
               Target := 0;
         end;
      end if;

      if Target > 0 then
         Se_Editor.Editor_Jump_To_Line (Target);
         if Se_Ui_Render.Get_Is_Splash_Screen = 0 then
            Se_Ui_Render.Render_All_Lines;
         end if;
         return True;
      end if;

      if Se_Ui_Render.Get_Is_Splash_Screen = 0 then
         Se_Ui_Render.Render_All_Lines;
      end if;
      return False;
   end Modal_Goto_Line;

end Se_Ui_Modal;
