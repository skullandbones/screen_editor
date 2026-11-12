with Ada.Command_Line;
with Ada.Text_IO;
with Ada.Characters.Handling;
with Ada.Strings.Fixed;
with GNAT.OS_Lib;
with Se_Config;
with Se_Buffer;
with Se_Hal;
with Se_File_Io;
with Se_Ui_Render;
with Se_Editor;
with Se_Plugin_Mgr;

procedure Se_Ada is

   use Ada.Command_Line;
   use Ada.Characters.Handling;
   use Ada.Strings.Fixed;

   procedure Print_Usage (Prog : String) is
   begin
      Ada.Text_IO.Put_Line
        ("SE.COM (" & Se_Config.SE_VERSION_STR &
         ") - Screen Editor (Linux Native Profile)");
      Ada.Text_IO.Put_Line ("Usage: " & Prog & " [options] [filename[:line]]");
      Ada.Text_IO.Put_Line ("Options:");
      Ada.Text_IO.Put_Line
        ("  -l <line>         Jump to specified line number");
      Ada.Text_IO.Put_Line
        ("  --config <file>   Load configuration from specified file");
      Ada.Text_IO.Put_Line
        ("  --help, -h        Display this help message");
   end Print_Usage;

   procedure Parse_Filename_And_Line
     (Arg      : String;
      Out_Path : out String;
      Out_PLen : out Natural;
      Out_Line : out Natural)
   is
      Colon_Pos : Natural := 0;
   begin
      Out_Line := 0;
      Out_PLen := Natural'Min (Arg'Length, Out_Path'Length);
      if Out_PLen > 0 then
         Out_Path (Out_Path'First .. Out_Path'First + Out_PLen - 1) :=
           Arg (Arg'First .. Arg'First + Out_PLen - 1);
      end if;

      for I in reverse Arg'Range loop
         if Arg (I) = ':' then
            Colon_Pos := I;
            exit;
         end if;
      end loop;

      if Colon_Pos > Arg'First then
         declare
            Line_Str : constant String := Arg (Colon_Pos + 1 .. Arg'Last);
            Val      : Natural;
         begin
            if Line_Str'Length > 0 then
               begin
                  Val := Natural'Value (Line_Str);
                  if Val > 0 then
                     Out_Line := Val;
                     Out_PLen := Colon_Pos - Arg'First;
                     Out_Path (Out_Path'First ..
                       Out_Path'First + Out_PLen - 1) :=
                       Arg (Arg'First .. Colon_Pos - 1);
                  end if;
               exception
                  when others =>
                     null;
               end;
            end if;
         end;
      end if;
   end Parse_Filename_And_Line;

   Prog_Name   : constant String := "se-ada";
   Cfg_Path    : String (1 .. 256) := (others => ' ');
   Cfg_Len     : Natural := 0;
   File_Path   : String (1 .. 256) := (others => ' ');
   File_Len    : Natural := 0;
   Target_Line : Natural := 0;
   Parsed_Line : Natural := 0;
   I           : Positive := 1;
   K           : Natural;
   Dum_Res     : Integer;
   pragma Unreferenced (Dum_Res);
begin
   while I <= Argument_Count loop
      declare
         Arg : constant String := Argument (I);
      begin
         if Arg = "--help" or else Arg = "-h" then
            Print_Usage (Prog_Name);
            GNAT.OS_Lib.OS_Exit (0);
         elsif Arg = "--config" and then I + 1 <= Argument_Count then
            declare
               C_Arg : constant String := Argument (I + 1);
            begin
               Cfg_Len := Natural'Min (C_Arg'Length, Cfg_Path'Length);
               Cfg_Path (1 .. Cfg_Len) :=
                 C_Arg (C_Arg'First .. C_Arg'First + Cfg_Len - 1);
               I := I + 1;
            end;
         elsif Arg = "-l" and then I + 1 <= Argument_Count then
            begin
               Target_Line := Natural'Value (Argument (I + 1));
            exception
               when others =>
                  Target_Line := 0;
            end;
            I := I + 1;
         elsif Arg'Length > 0 and then Arg (Arg'First) /= '-' then
            Parse_Filename_And_Line
              (Arg, File_Path, File_Len, Parsed_Line);
            if Parsed_Line > 0 and then Target_Line = 0 then
               Target_Line := Parsed_Line;
            end if;
         end if;
      end;
      I := I + 1;
   end loop;

   begin
      Se_Config.Config_Init_Defaults;
      if Cfg_Len > 0 then
         Dum_Res := Se_Config.Config_Load_File (Cfg_Path (1 .. Cfg_Len));
      else
         Dum_Res := Se_Config.Config_Load;
      end if;

      Dum_Res := Se_Buffer.Buffer_Init;
      Se_Hal.Hal_Console_Init;
      Se_Editor.Editor_Init;
      Se_Plugin_Mgr.Plugin_Init_Registry;
      Se_Plugin_Mgr.Plugin_Autoload_Mgr;

      if File_Len > 0 then
         Dum_Res := Se_File_Io.File_Load (File_Path (1 .. File_Len));
         if Target_Line > 0 then
            Se_Editor.Editor_Jump_To_Line (Target_Line);
         end if;
         Se_Ui_Render.Set_Is_Splash_Screen (0);
         Se_Ui_Render.Clear_Screen;
         Se_Ui_Render.Render_All_Lines;
      else
         Se_Ui_Render.Clear_Screen;
         Se_Ui_Render.Show_Splash_Screen;
      end if;

      while Se_Ui_Render.Get_Exit_Flag = 0 loop
         if Se_Hal.G_Resize_Pending then
            Se_Hal.G_Resize_Pending := False;
            Se_Ui_Render.Clear_Screen;
            Se_Editor.Editor_Apply_Winch;
            if Se_Ui_Render.Get_Is_Splash_Screen /= 0 then
               Se_Ui_Render.Show_Splash_Screen;
            else
               Se_Ui_Render.Render_All_Lines;
            end if;
         end if;

         K := Se_Hal.Hal_Keyboard_Get_Key;
         if K /= 0 then
            Se_Editor.Editor_Handle_Key (K);
         end if;
      end loop;

      Se_Plugin_Mgr.Plugin_Cleanup;
      Se_Hal.Hal_Console_Cleanup;
   exception
      when others =>
         Se_Plugin_Mgr.Plugin_Cleanup;
         Se_Hal.Hal_Console_Cleanup;
         raise;
   end;
end Se_Ada;
