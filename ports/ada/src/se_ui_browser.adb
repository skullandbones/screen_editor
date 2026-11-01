with Ada.Characters.Handling;
with Ada.Strings.Fixed;
with Ada.Directories;
with Se_Config;
with Se_Buffer;
with Se_Hal;
with Se_Ui_Render;
with Se_Ui_Modal;

package body Se_Ui_Browser is

   use Ada.Characters.Handling;
   use Ada.Strings.Fixed;
   use Ada.Directories;

   BROWSER_MODE_OPEN       : constant := 0;
   BROWSER_MODE_SAVE       : constant := 1;
   BROWSER_MODE_INSERT     : constant := 2;
   BROWSER_MODE_SAVE_BLOCK : constant := 3;

   GRID_COLS   : constant := 5;
   GRID_CELL_W : constant := 14;

   function Match_Wildcard (Pattern, Text : String) return Boolean is
      P_Len  : constant Natural := Pattern'Length;
      T_Len  : constant Natural := Text'Length;
      PI, TI : Positive := 1;
      Star_P : Natural := 0;
      Star_T : Natural := 0;
      CP, CT : Character;
   begin
      while TI <= T_Len loop
         if PI <= P_Len then
            CP := To_Upper (Pattern (Pattern'First + PI - 1));
            CT := To_Upper (Text (Text'First + TI - 1));
            if CP = '?' or else CP = CT then
               PI := PI + 1;
               TI := TI + 1;
            elsif CP = '*' then
               Star_P := PI;
               PI := PI + 1;
               Star_T := TI;
            else
               if Star_P > 0 then
                  PI := Star_P + 1;
                  Star_T := Star_T + 1;
                  TI := Star_T;
               else
                  return False;
               end if;
            end if;
         elsif Star_P > 0 then
            PI := Star_P + 1;
            Star_T := Star_T + 1;
            TI := Star_T;
         else
            return False;
         end if;
      end loop;

      while PI <= P_Len and then Pattern (Pattern'First + PI - 1) = '*' loop
         PI := PI + 1;
      end loop;

      return PI > P_Len;
   end Match_Wildcard;

   procedure Split_Filename_And_Line
     (Input_Str : String;
      Out_Path  : out String;
      Out_PLen  : out Natural;
      Out_Line  : out Natural)
   is
      Colon_Idx : Natural := 0;
   begin
      Out_Line := 0;
      Out_PLen := Natural'Min (Input_Str'Length, Out_Path'Length);
      if Out_PLen > 0 then
         Out_Path (Out_Path'First .. Out_Path'First + Out_PLen - 1) :=
           Input_Str (Input_Str'First .. Input_Str'First + Out_PLen - 1);
      end if;

      for I in reverse Input_Str'Range loop
         if Input_Str (I) = ':' then
            Colon_Idx := I;
            exit;
         end if;
      end loop;

      if Colon_Idx > Input_Str'First then
         declare
            Line_Part : constant String :=
              Input_Str (Colon_Idx + 1 .. Input_Str'Last);
            Val       : Natural;
         begin
            if Line_Part'Length > 0 then
               begin
                  Val := Natural'Value (Line_Part);
                  if Val > 0 then
                     Out_Line := Val;
                     Out_PLen := Colon_Idx - Input_Str'First;
                     Out_Path (Out_Path'First ..
                       Out_Path'First + Out_PLen - 1) :=
                       Input_Str (Input_Str'First .. Colon_Idx - 1);
                  end if;
               exception
                  when others =>
                     null;
               end;
            end if;
         end;
      end if;
   end Split_Filename_And_Line;

   procedure Draw_Rule (Row : Natural; Ch : Character; Rule_W : Natural) is
   begin
      Se_Hal.Hal_Console_Locate (Row, 1);
      Se_Hal.Hal_Console_Putc ('~');
      for I in 1 .. Rule_W loop
         Se_Hal.Hal_Console_Putc (Ch);
      end loop;
      Se_Hal.Hal_Console_Clear_Eol;
   end Draw_Rule;

   function Run_Browser (Mode : Natural) return String is
      Rows, Cols       : Natural;
      Active_Text_Rows : Natural;
      Rule_W           : Natural;
      Left_Pad         : Natural := 0;
      Prompt_Row       : Natural := 0;
      Cur_Row          : Natural := 0;
      Top_Pad          : Natural := 0;

      Mode_Noun : constant String :=
        (if Mode = BROWSER_MODE_OPEN then "OPEN FILE"
         elsif Mode = BROWSER_MODE_SAVE then "SAVE FILE"
         elsif Mode = BROWSER_MODE_INSERT then "INSERT FILE"
         else "SAVE BLOCK");

      Prompt_Lbl : constant String :=
        (if Mode = BROWSER_MODE_OPEN then "Enter filename to open:"
         elsif Mode = BROWSER_MODE_SAVE then "Enter filename to save:"
         elsif Mode = BROWSER_MODE_INSERT then "Insert file at cursor:"
         else "Save block as filename:");

      Input_Buf     : String (1 .. 256) := (others => ' ');
      Input_Len     : Natural := 0;
      Input_Pos     : Natural := 0;
      Focus_Grid    : Boolean := False;
      Grid_Sel      : Natural := 0;
      Cur_Page      : Natural := 0;
      Total_Pages   : Natural := 1;
      File_Names    : Se_Hal.String_Array;
      File_Lens     : Se_Hal.String_Array_Lens;
      Total_Files   : Natural := 0;
      Matched_Files : Se_Hal.String_Array;
      Matched_Lens  : Se_Hal.String_Array_Lens;
      Matched_Count : Natural := 0;
      Filter_Pat    : String (1 .. 64) := (others => ' ');
      Filter_Len    : Natural := 0;
      K             : Natural;

      Prev_Splash : constant Natural :=
        Se_Ui_Render.Get_Is_Splash_Screen;
      Need_Scan          : Boolean := True;
      Need_Render        : Boolean := True;
      Need_Prompt_Render : Boolean := True;
      Page_Start  : Natural;
      Idx         : Natural;
      F_Trunc     : String (1 .. GRID_CELL_W);

      Cur_Dir : String (1 .. 512) := (others => ' ');
      Dir_Len : Natural := 0;

      Grid_Rows       : Natural := 12;
      Page_Items      : Natural := GRID_COLS * 12;
      Actual_Grid_Rows : Natural := 0;
      File_Area_Rows  : Natural := 2;
      Prompt_Rows     : Natural := 3;
      Body_Rows       : Natural := 5;
   begin
      Se_Ui_Render.Set_Is_Splash_Screen (1);
      Se_Hal.Hal_Console_Get_Size (Rows, Cols);
      Active_Text_Rows := Rows - 1;
      Rule_W := (if Cols > 2 then Cols - 2 else 78);

      -- Initialize current working directory
      declare
         CD : constant String := Ada.Directories.Current_Directory;
      begin
         Dir_Len := Natural'Min (CD'Length, Cur_Dir'Length);
         Cur_Dir (1 .. Dir_Len) := CD (CD'First .. CD'First + Dir_Len - 1);
      end;

      if Mode = BROWSER_MODE_SAVE then
         declare
            Cur_Fn : constant String := Se_Buffer.Get_Current_Filename;
         begin
            if Cur_Fn'Length > 0 then
               Input_Len := Natural'Min (Cur_Fn'Length, Input_Buf'Length);
               Input_Buf (1 .. Input_Len) :=
                 Cur_Fn (Cur_Fn'First .. Cur_Fn'First + Input_Len - 1);
               Input_Pos := Input_Len;
            end if;
         end;
      end if;

      loop
         if Need_Scan then
            Se_Hal.Hal_Storage_List_Dir
              (Cur_Dir (1 .. Dir_Len), File_Names, File_Lens, Total_Files);
            Matched_Count := 0;
            for I in 1 .. Total_Files loop
               declare
                  Nm : constant String :=
                    File_Names (I) (1 .. File_Lens (I));
                  Ok : Boolean;
               begin
                  if Filter_Len = 0 then
                     Ok := True;
                  else
                     Ok := Match_Wildcard
                       (Filter_Pat (1 .. Filter_Len), Nm);
                  end if;
                  if Ok and then Matched_Count < Matched_Files'Last then
                     Matched_Count := Matched_Count + 1;
                     Matched_Lens (Matched_Count) := File_Lens (I);
                     Matched_Files (Matched_Count) := File_Names (I);
                  end if;
               end;
            end loop;

            if Matched_Count > 0 then
               Total_Pages := ((Matched_Count - 1) / Page_Items) + 1;
            else
               Total_Pages := 1;
            end if;
            if Cur_Page >= Total_Pages then
               Cur_Page := Total_Pages - 1;
            end if;
            if Grid_Sel >= Matched_Count then
               Grid_Sel := (if Matched_Count > 0 then Matched_Count - 1
                            else 0);
            end if;
            Need_Scan := False;
            Need_Render := True;
         end if;

         if Need_Render then
            Se_Hal.Hal_Console_Clear;

            -- Calculate vertical centering
            if Matched_Count > 0 then
               declare
                  Start_P : constant Natural := Cur_Page * Page_Items;
                  Count_P : constant Natural :=
                    Natural'Min (Matched_Count - Start_P, Page_Items);
               begin
                  Actual_Grid_Rows := (Count_P + GRID_COLS - 1) / GRID_COLS;
                  File_Area_Rows := Actual_Grid_Rows + 1;
               end;
            else
               Actual_Grid_Rows := 0;
               File_Area_Rows := 2;
            end if;

            Prompt_Rows := 3;
            if Total_Pages >= 2 then
               Prompt_Rows := Prompt_Rows + 1;
            end if;
            if Mode = BROWSER_MODE_SAVE
              or else Mode = BROWSER_MODE_SAVE_BLOCK
            then
               Prompt_Rows := Prompt_Rows + 1;
            end if;

            Body_Rows := File_Area_Rows + Prompt_Rows;
            if Active_Text_Rows > 4 + Body_Rows then
               Top_Pad := (Active_Text_Rows - 4 - Body_Rows) / 2;
            else
               Top_Pad := 0;
            end if;

            -- Render top margin tildes
            for R in 1 .. Top_Pad loop
               Se_Hal.Hal_Console_Locate (R, 1);
               Se_Hal.Hal_Console_Putc ('~');
               Se_Hal.Hal_Console_Clear_Eol;
            end loop;

            Cur_Row := Top_Pad + 1;

            -- Double rule above title
            Draw_Rule (Cur_Row, '=', Rule_W);

            -- Centered title line
            Cur_Row := Cur_Row + 1;
            Se_Hal.Hal_Console_Locate (Cur_Row, 1);
            Se_Hal.Hal_Console_Putc ('~');

            declare
               Max_Dir : constant Integer := Rule_W - Mode_Noun'Length - 16;
               Dir_D   : String (1 .. 128) := (others => ' ');
               D_Len   : Natural := 0;
            begin
               if Dir_Len > Max_Dir and then Max_Dir >= 10 then
                  Dir_D (1 .. 3) := "...";
                  D_Len := Max_Dir;
                  Dir_D (4 .. D_Len) :=
                    Cur_Dir (Dir_Len - (Max_Dir - 3) + 1 .. Dir_Len);
               else
                  D_Len := Natural'Min (Dir_Len, 128);
                  Dir_D (1 .. D_Len) := Cur_Dir (1 .. D_Len);
               end if;

               declare
                  Full_Title : constant String :=
                    Mode_Noun & " (DIRECTORY - " & Dir_D (1 .. D_Len) & ")";
                  T_Spaces   : Natural;
               begin
                  if Cols > Full_Title'Length + 2 then
                     T_Spaces := ((Cols - Full_Title'Length) / 2) - 1;
                  else
                     T_Spaces := 1;
                  end if;
                  for I in 1 .. T_Spaces loop
                     Se_Hal.Hal_Console_Putc (' ');
                  end loop;
                  Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_BOLD);
                  Se_Hal.Hal_Console_Puts (Full_Title);
                  Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_NORMAL);
               end;
            end;
            Se_Hal.Hal_Console_Clear_Eol;

            -- Double rule below title
            Cur_Row := Cur_Row + 1;
            Draw_Rule (Cur_Row, '=', Rule_W);

            -- Grid rows
            Left_Pad := (if Cols > 80 then (Cols - 80) / 2 else 0);
            Page_Start := Cur_Page * Page_Items;

            if Actual_Grid_Rows = 0 then
               Cur_Row := Cur_Row + 1;
               Se_Hal.Hal_Console_Locate (Cur_Row, 1);
               Se_Hal.Hal_Console_Putc ('~');
               for I in 1 .. Left_Pad loop
                  Se_Hal.Hal_Console_Putc (' ');
               end loop;
               Se_Hal.Hal_Console_Puts ("  (No matching files found)");
               Se_Hal.Hal_Console_Clear_Eol;
            else
               for GR in 0 .. Actual_Grid_Rows - 1 loop
                  Cur_Row := Cur_Row + 1;
                  Se_Hal.Hal_Console_Locate (Cur_Row, 1);
                  Se_Hal.Hal_Console_Putc ('~');
                  for I in 1 .. Left_Pad loop
                     Se_Hal.Hal_Console_Putc (' ');
                  end loop;
                  Se_Hal.Hal_Console_Puts ("  ");
                  for GC in 0 .. GRID_COLS - 1 loop
                     Idx := Page_Start + GR * GRID_COLS + GC;
                     if Idx < Matched_Count then
                        declare
                           Nm  : constant String :=
                             Matched_Files (Idx + 1)
                               (1 .. Matched_Lens (Idx + 1));
                           Len : constant Natural :=
                             Natural'Min (Nm'Length, GRID_CELL_W);
                        begin
                           F_Trunc := (others => ' ');
                           if Nm'Length > GRID_CELL_W and then
                              Nm (Nm'Last) = '/'
                           then
                              F_Trunc (1 .. GRID_CELL_W - 1) :=
                                Nm (Nm'First ..
                                    Nm'First + GRID_CELL_W - 2);
                              F_Trunc (GRID_CELL_W) := '/';
                           else
                              F_Trunc (1 .. Len) :=
                                Nm (Nm'First .. Nm'First + Len - 1);
                           end if;

                           if Focus_Grid and then Idx = Grid_Sel then
                              Se_Hal.Hal_Console_Set_Attr
                                (Se_Hal.ATTR_INVERSE);
                           end if;
                           Se_Hal.Hal_Console_Puts (F_Trunc);
                           if Focus_Grid and then Idx = Grid_Sel then
                              Se_Hal.Hal_Console_Set_Attr
                                (Se_Hal.ATTR_NORMAL);
                           end if;
                           Se_Hal.Hal_Console_Puts ("  ");
                        end;
                     end if;
                  end loop;
                  Se_Hal.Hal_Console_Clear_Eol;
               end loop;
            end if;

            -- Blank separator row before divider rule
            Cur_Row := Cur_Row + 1;
            Se_Hal.Hal_Console_Locate (Cur_Row, 1);
            Se_Hal.Hal_Console_Putc ('~');
            Se_Hal.Hal_Console_Clear_Eol;

            -- Single divider rule
            Cur_Row := Cur_Row + 1;
            Draw_Rule (Cur_Row, '-', Rule_W);

            if Total_Pages > 1 then
               Cur_Row := Cur_Row + 1;
               Se_Hal.Hal_Console_Locate (Cur_Row, 1);
               Se_Hal.Hal_Console_Putc ('~');
               for I in 1 .. Left_Pad loop
                  Se_Hal.Hal_Console_Putc (' ');
               end loop;
               declare
                  P_Str : constant String :=
                    "  [Page " &
                    Trim (Natural'Image (Cur_Page + 1), Ada.Strings.Both) &
                    "/" &
                    Trim (Natural'Image (Total_Pages), Ada.Strings.Both) &
                    "]  <PgUp>/<PgDn>=Page";
               begin
                  Se_Hal.Hal_Console_Puts (P_Str);
               end;
               Se_Hal.Hal_Console_Clear_Eol;
            end if;

            if Mode = BROWSER_MODE_SAVE
              or else Mode = BROWSER_MODE_SAVE_BLOCK
            then
               Cur_Row := Cur_Row + 1;
               Se_Hal.Hal_Console_Locate (Cur_Row, 1);
               Se_Hal.Hal_Console_Putc ('~');
               for I in 1 .. Left_Pad loop
                  Se_Hal.Hal_Console_Putc (' ');
               end loop;
               declare
                  Fmt_Lbl : constant String :=
                    (if Se_Buffer.G_File_Format = Se_Config.FMT_CPM then "CP/M"
                     else "Linux");
               begin
                  Se_Hal.Hal_Console_Puts
                    ("  Format: [" & Fmt_Lbl & "]   [^F]=Toggle Format");
               end;
               Se_Hal.Hal_Console_Clear_Eol;
            end if;

            Cur_Row := Cur_Row + 1;
            Se_Hal.Hal_Console_Locate (Cur_Row, 1);
            Se_Hal.Hal_Console_Putc ('~');
            for I in 1 .. Left_Pad loop Se_Hal.Hal_Console_Putc (' '); end loop;
            Se_Hal.Hal_Console_Puts
              ("  [ESC]=Cancel  Enter [path/][pattern] to list " &
               "(e.g. src/, *.c, *.txt)");
            Se_Hal.Hal_Console_Clear_Eol;

            Cur_Row := Cur_Row + 1;
            Prompt_Row := Cur_Row;

            while Cur_Row < Active_Text_Rows loop
               Cur_Row := Cur_Row + 1;
               Se_Hal.Hal_Console_Locate (Cur_Row, 1);
               Se_Hal.Hal_Console_Putc ('~');
               Se_Hal.Hal_Console_Clear_Eol;
            end loop;

            Se_Ui_Render.Render_Status_Bar;
            Need_Render := False;
            Need_Prompt_Render := True;
         end if;

         if Need_Prompt_Render then
            -- Render input prompt
            Se_Hal.Hal_Console_Locate (Prompt_Row, 1);
            Se_Hal.Hal_Console_Putc ('~');
            for I in 1 .. Left_Pad loop Se_Hal.Hal_Console_Putc (' '); end loop;
            Se_Hal.Hal_Console_Puts ("  ");
            if not Focus_Grid then
               Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_INVERSE);
            end if;
            Se_Hal.Hal_Console_Puts (Prompt_Lbl);
            if not Focus_Grid then
               Se_Hal.Hal_Console_Set_Attr (Se_Hal.ATTR_NORMAL);
            end if;
            Se_Hal.Hal_Console_Puts (" [");
            declare
               Scroll_Off : Natural := 0;
            begin
               if Input_Pos >= 20 then
                  Scroll_Off := Input_Pos - 20 + 1;
               end if;
               for I in 0 .. 19 loop
                  declare
                     Idx : constant Natural := Scroll_Off + I + 1;
                  begin
                     if Idx <= Input_Len then
                        Se_Hal.Hal_Console_Putc (Input_Buf (Idx));
                     else
                        Se_Hal.Hal_Console_Putc (' ');
                     end if;
                  end;
               end loop;
               Se_Hal.Hal_Console_Puts ("]");

               if Focus_Grid then
                  Se_Hal.Hal_Console_Puts ("  [TAB]=Edit Name  [Enter]=OK");
               else
                  Se_Hal.Hal_Console_Puts ("  [TAB]=Select File");
               end if;
               Se_Hal.Hal_Console_Clear_Eol;

               if not Focus_Grid then
                  Se_Hal.Hal_Console_Set_Cursor_Vis (1);
                  Se_Hal.Hal_Console_Locate
                    (Prompt_Row,
                     1 + Left_Pad + 2 + Prompt_Lbl'Length + 2 +
                       (Input_Pos - Scroll_Off));
               else
                  Se_Hal.Hal_Console_Set_Cursor_Vis (0);
               end if;
            end;
            Need_Prompt_Render := False;
         end if;

         K := Se_Hal.Hal_Keyboard_Get_Key;
         if K /= 0 then
            if K = Se_Config.KEY_ESC then
               Se_Ui_Render.Set_Is_Splash_Screen (Prev_Splash);
               Se_Hal.Hal_Console_Set_Cursor_Vis (1);
               return "";
            end if;

            if (Mode = BROWSER_MODE_SAVE or else Mode = BROWSER_MODE_SAVE_BLOCK)
              and then K = Se_Config.KEY_CTRL_F
            then
               if Se_Buffer.G_File_Format = Se_Config.FMT_CPM then
                  Se_Buffer.G_File_Format := Se_Config.FMT_LINUX;
               else
                  Se_Buffer.G_File_Format := Se_Config.FMT_CPM;
               end if;
               Need_Render := True;
            elsif K = Se_Config.KEY_TAB or else K = 9 then
               if Matched_Count > 0 then
                  Focus_Grid := not Focus_Grid;
                  if Focus_Grid then
                     if Grid_Sel >= Matched_Count then
                        Grid_Sel := 0;
                     end if;
                     declare
                        Nm : constant String :=
                          Matched_Files (Grid_Sel + 1)
                            (1 .. Matched_Lens (Grid_Sel + 1));
                     begin
                        Input_Len := Natural'Min (Nm'Length, Input_Buf'Length);
                        Input_Buf (1 .. Input_Len) :=
                          Nm (Nm'First .. Nm'First + Input_Len - 1);
                        Input_Pos := Input_Len;
                     end;
                  end if;
                  Need_Render := True;
               end if;
            elsif Focus_Grid then
               if K = Se_Config.KEY_LEFT then
                  if Grid_Sel > 0 then
                     Grid_Sel := Grid_Sel - 1;
                     Cur_Page := Grid_Sel / Page_Items;
                     declare
                        Nm : constant String :=
                          Matched_Files (Grid_Sel + 1)
                            (1 .. Matched_Lens (Grid_Sel + 1));
                     begin
                        Input_Len := Natural'Min (Nm'Length, Input_Buf'Length);
                        Input_Buf (1 .. Input_Len) :=
                          Nm (Nm'First .. Nm'First + Input_Len - 1);
                        Input_Pos := Input_Len;
                     end;
                     Need_Render := True;
                  end if;
               elsif K = Se_Config.KEY_RIGHT then
                  if Grid_Sel + 1 < Matched_Count then
                     Grid_Sel := Grid_Sel + 1;
                     Cur_Page := Grid_Sel / Page_Items;
                     declare
                        Nm : constant String :=
                          Matched_Files (Grid_Sel + 1)
                            (1 .. Matched_Lens (Grid_Sel + 1));
                     begin
                        Input_Len := Natural'Min (Nm'Length, Input_Buf'Length);
                        Input_Buf (1 .. Input_Len) :=
                          Nm (Nm'First .. Nm'First + Input_Len - 1);
                        Input_Pos := Input_Len;
                     end;
                     Need_Render := True;
                  end if;
               elsif K = Se_Config.KEY_UP then
                  if Grid_Sel >= GRID_COLS then
                     Grid_Sel := Grid_Sel - GRID_COLS;
                     Cur_Page := Grid_Sel / Page_Items;
                     declare
                        Nm : constant String :=
                          Matched_Files (Grid_Sel + 1)
                            (1 .. Matched_Lens (Grid_Sel + 1));
                     begin
                        Input_Len := Natural'Min (Nm'Length, Input_Buf'Length);
                        Input_Buf (1 .. Input_Len) :=
                          Nm (Nm'First .. Nm'First + Input_Len - 1);
                        Input_Pos := Input_Len;
                     end;
                     Need_Render := True;
                  end if;
               elsif K = Se_Config.KEY_DOWN then
                  if Grid_Sel + GRID_COLS < Matched_Count then
                     Grid_Sel := Grid_Sel + GRID_COLS;
                     Cur_Page := Grid_Sel / Page_Items;
                     declare
                        Nm : constant String :=
                          Matched_Files (Grid_Sel + 1)
                            (1 .. Matched_Lens (Grid_Sel + 1));
                     begin
                        Input_Len := Natural'Min (Nm'Length, Input_Buf'Length);
                        Input_Buf (1 .. Input_Len) :=
                          Nm (Nm'First .. Nm'First + Input_Len - 1);
                        Input_Pos := Input_Len;
                     end;
                     Need_Render := True;
                  end if;
               elsif K = Se_Config.KEY_PGUP then
                  if Cur_Page > 0 then
                     Cur_Page := Cur_Page - 1;
                     Grid_Sel := Cur_Page * Page_Items;
                     declare
                        Nm : constant String :=
                          Matched_Files (Grid_Sel + 1)
                            (1 .. Matched_Lens (Grid_Sel + 1));
                     begin
                        Input_Len := Natural'Min (Nm'Length, Input_Buf'Length);
                        Input_Buf (1 .. Input_Len) :=
                          Nm (Nm'First .. Nm'First + Input_Len - 1);
                        Input_Pos := Input_Len;
                     end;
                     Need_Render := True;
                  end if;
               elsif K = Se_Config.KEY_PGDN then
                  if Cur_Page + 1 < Total_Pages then
                     Cur_Page := Cur_Page + 1;
                     Grid_Sel := Cur_Page * Page_Items;
                     declare
                        Nm : constant String :=
                          Matched_Files (Grid_Sel + 1)
                            (1 .. Matched_Lens (Grid_Sel + 1));
                     begin
                        Input_Len := Natural'Min (Nm'Length, Input_Buf'Length);
                        Input_Buf (1 .. Input_Len) :=
                          Nm (Nm'First .. Nm'First + Input_Len - 1);
                        Input_Pos := Input_Len;
                     end;
                     Need_Render := True;
                  end if;
               elsif K = Se_Config.KEY_ENTER then
                  if Matched_Count > 0 then
                     declare
                        Sel_Name : constant String :=
                          Matched_Files (Grid_Sel + 1)
                            (1 .. Matched_Lens (Grid_Sel + 1));
                     begin
                        -- Check if selected entry is a directory
                        if Sel_Name = "../" or else
                           (Sel_Name'Length > 0 and then
                            Sel_Name (Sel_Name'Last) = '/')
                        then
                           begin
                              Ada.Directories.Set_Directory (Sel_Name);
                              declare
                                 CD : constant String :=
                                   Ada.Directories.Current_Directory;
                              begin
                                 Dir_Len :=
                                   Natural'Min (CD'Length, Cur_Dir'Length);
                                 Cur_Dir (1 .. Dir_Len) :=
                                   CD (CD'First .. CD'First + Dir_Len - 1);
                              end;
                              Cur_Page := 0;
                              Grid_Sel := 0;
                              Need_Scan := True;
                           exception
                              when others =>
                                 null;
                           end;
                        else
                           if Mode = BROWSER_MODE_SAVE
                             or else Mode = BROWSER_MODE_SAVE_BLOCK
                           then
                              if Se_Hal.Hal_Storage_File_Exists (Sel_Name) then
                                 if Se_Ui_Modal.Modal_Confirm_Overwrite
                                   /= Se_Ui_Modal.MODAL_RES_YES
                                 then
                                    Need_Render := True;
                                 else
                                    Se_Ui_Render.Set_Is_Splash_Screen
                                      (Prev_Splash);
                                    Se_Hal.Hal_Console_Set_Cursor_Vis (1);
                                    return Sel_Name;
                                 end if;
                              else
                                 Se_Ui_Render.Set_Is_Splash_Screen
                                   (Prev_Splash);
                                 Se_Hal.Hal_Console_Set_Cursor_Vis (1);
                                 return Sel_Name;
                              end if;
                           else
                              Se_Ui_Render.Set_Is_Splash_Screen (Prev_Splash);
                              Se_Hal.Hal_Console_Set_Cursor_Vis (1);
                              return Sel_Name;
                           end if;
                        end if;
                     end;
                  end if;
               elsif K in 16#20# .. 16#7E# then
                  Focus_Grid := False;
                  if Input_Len < 255 then
                     for I in reverse Input_Pos + 1 .. Input_Len loop
                        Input_Buf (I + 1) := Input_Buf (I);
                     end loop;
                     Input_Buf (Input_Pos + 1) := Character'Val (K);
                     Input_Len := Input_Len + 1;
                     Input_Pos := Input_Pos + 1;
                  end if;
                  Need_Render := True;
               end if;
            else
               -- Focus in input field
               if K = Se_Config.KEY_ENTER then
                  if Input_Len > 0 then
                     declare
                        Typed : constant String := Input_Buf (1 .. Input_Len);
                        Out_P : String (1 .. 256);
                        Out_L : Natural;
                        T_Line : Natural;
                     begin
                        -- Check if typed path is a directory navigation
                        if Typed = ".." or else Typed = "../" or else
                           (Typed'Length > 0 and then
                            Typed (Typed'Last) = '/') or else
                           (Ada.Directories.Exists (Typed) and then
                            Ada.Directories.Kind (Typed) =
                              Ada.Directories.Directory)
                        then
                           begin
                              Ada.Directories.Set_Directory (Typed);
                              declare
                                 CD : constant String :=
                                   Ada.Directories.Current_Directory;
                              begin
                                 Dir_Len :=
                                   Natural'Min (CD'Length, Cur_Dir'Length);
                                 Cur_Dir (1 .. Dir_Len) :=
                                   CD (CD'First .. CD'First + Dir_Len - 1);
                              end;
                              Input_Len := 0;
                              Input_Pos := 0;
                              Cur_Page  := 0;
                              Grid_Sel  := 0;
                              Need_Scan := True;
                           exception
                              when others =>
                                 null;
                           end;
                        elsif Index (Typed, "*") > 0
                          or else Index (Typed, "?") > 0
                        then
                           Filter_Len := Input_Len;
                           Filter_Pat (1 .. Filter_Len) := Typed;
                           Input_Len := 0;
                           Input_Pos := 0;
                           Cur_Page := 0;
                           Grid_Sel := 0;
                           Need_Scan := True;
                        else
                           Split_Filename_And_Line
                             (Typed, Out_P, Out_L, T_Line);
                           G_Browser_Target_Line := T_Line;
                           declare
                              Res_Path : constant String := Out_P (1 .. Out_L);
                           begin
                              if Mode = BROWSER_MODE_SAVE
                                or else Mode = BROWSER_MODE_SAVE_BLOCK
                              then
                                 if Se_Hal.Hal_Storage_File_Exists
                                   (Res_Path)
                                 then
                                    if Se_Ui_Modal.Modal_Confirm_Overwrite
                                      /= Se_Ui_Modal.MODAL_RES_YES
                                    then
                                       Need_Render := True;
                                    else
                                       Se_Ui_Render.Set_Is_Splash_Screen
                                         (Prev_Splash);
                                       Se_Hal.Hal_Console_Set_Cursor_Vis (1);
                                       return Res_Path;
                                    end if;
                                 else
                                    Se_Ui_Render.Set_Is_Splash_Screen
                                      (Prev_Splash);
                                    Se_Hal.Hal_Console_Set_Cursor_Vis (1);
                                    return Res_Path;
                                 end if;
                              else
                                 if not Se_Hal.Hal_Storage_File_Exists
                                   (Res_Path)
                                 then
                                    Se_Ui_Modal.Modal_File_Not_Found
                                      (Res_Path);
                                    Need_Render := True;
                                 else
                                    Se_Ui_Render.Set_Is_Splash_Screen
                                      (Prev_Splash);
                                    Se_Hal.Hal_Console_Set_Cursor_Vis (1);
                                    return Res_Path;
                                 end if;
                              end if;
                           end;
                        end if;
                     end;
                  elsif Matched_Count > 0 then
                     declare
                        Sel_Name : constant String :=
                          Matched_Files (Grid_Sel + 1)
                            (1 .. Matched_Lens (Grid_Sel + 1));
                     begin
                        Se_Ui_Render.Set_Is_Splash_Screen (Prev_Splash);
                        Se_Hal.Hal_Console_Set_Cursor_Vis (1);
                        return Sel_Name;
                     end;
                  end if;
               elsif K = Se_Config.KEY_LEFT then
                  if Input_Pos > 0 then
                     Input_Pos := Input_Pos - 1;
                     Need_Prompt_Render := True;
                  end if;
               elsif K = Se_Config.KEY_RIGHT then
                  if Input_Pos < Input_Len then
                     Input_Pos := Input_Pos + 1;
                     Need_Prompt_Render := True;
                  end if;
               elsif K = Se_Config.KEY_HOME or else K = Se_Config.KEY_CTRL_A
               then
                  Input_Pos := 0;
                  Need_Prompt_Render := True;
               elsif K = Se_Config.KEY_END or else K = Se_Config.KEY_CTRL_E
               then
                  Input_Pos := Input_Len;
                  Need_Prompt_Render := True;
               elsif K = Se_Config.KEY_BS or else K = Se_Config.KEY_BS_ALT
               then
                  if Input_Pos > 0 then
                     for I in Input_Pos .. Input_Len - 1 loop
                        Input_Buf (I) := Input_Buf (I + 1);
                     end loop;
                     Input_Len := Input_Len - 1;
                     Input_Pos := Input_Pos - 1;
                     Need_Prompt_Render := True;
                  end if;
               elsif K = Se_Config.KEY_DEL or else K = Se_Config.KEY_CTRL_D
               then
                  if Input_Pos < Input_Len then
                     for I in Input_Pos + 1 .. Input_Len - 1 loop
                        Input_Buf (I) := Input_Buf (I + 1);
                     end loop;
                     Input_Len := Input_Len - 1;
                     Need_Prompt_Render := True;
                  end if;
               elsif K in 16#20# .. 16#7E# and then Input_Len < 255 then
                  for I in reverse Input_Pos + 1 .. Input_Len loop
                     Input_Buf (I + 1) := Input_Buf (I);
                  end loop;
                  Input_Buf (Input_Pos + 1) := Character'Val (K);
                  Input_Len := Input_Len + 1;
                  Input_Pos := Input_Pos + 1;
                  Need_Prompt_Render := True;
               end if;
            end if;
         end if;
      end loop;
   end Run_Browser;

   function Ui_Browser_Open_Dialog return String is
   begin
      return Run_Browser (BROWSER_MODE_OPEN);
   end Ui_Browser_Open_Dialog;

   function Ui_Browser_Save_Dialog return String is
   begin
      return Run_Browser (BROWSER_MODE_SAVE);
   end Ui_Browser_Save_Dialog;

   function Ui_Browser_Insert_Dialog return String is
   begin
      return Run_Browser (BROWSER_MODE_INSERT);
   end Ui_Browser_Insert_Dialog;

   function Ui_Browser_Save_Block_Dialog return String is
   begin
      return Run_Browser (BROWSER_MODE_SAVE_BLOCK);
   end Ui_Browser_Save_Block_Dialog;

end Se_Ui_Browser;
