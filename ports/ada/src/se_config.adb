with Ada.Text_IO;
with Ada.Characters.Handling;
with Ada.Strings.Fixed;

package body Se_Config is

   use Ada.Text_IO;
   use Ada.Characters.Handling;
   use Ada.Strings.Fixed;

   procedure Config_Init_Defaults is
   begin
      G_Config.Screen_Mode   := MODE_80X24;
      G_Config.Tab_Width     := 8;
      G_Config.Lines_Mode    := 0;
      G_Config.Ramdrive_Mode := RAMDRV_MODE_PROTECTED;
      G_Config.Plugin_Mode   := PLUGIN_MODE_AUTOLOAD;
      G_Config.Auto_Indent   := 1;
      G_Config.Config_Loaded := 0;
   end Config_Init_Defaults;

   function Clean_Trim (Str : String) return String is
      First : Natural := Str'First;
      Last  : Natural := Str'Last;
   begin
      while First <= Last and then
        Character'Pos (Str (First)) <= 32
      loop
         First := First + 1;
      end loop;
      while Last >= First and then
        Character'Pos (Str (Last)) <= 32
      loop
         Last := Last - 1;
      end loop;
      if First > Last then
         return "";
      else
         return Str (First .. Last);
      end if;
   end Clean_Trim;

   function Config_Load_File (Path : String) return Integer is
      File : File_Type;
      Line : String (1 .. 256);
      Last : Natural;
      Eq   : Natural;
   begin
      begin
         Open (File, In_File, Path);
      exception
         when others =>
            return -1;
      end;

      while not End_Of_File (File) loop
         Get_Line (File, Line, Last);
         declare
            S : constant String := Clean_Trim (Line (1 .. Last));
         begin
            if S'Length > 0 and then S (S'First) /= '#'
              and then S (S'First) /= ';'
            then
               Eq := Index (S, "=");
               if Eq > S'First then
                  declare
                     Key : constant String :=
                       To_Upper (Clean_Trim (S (S'First .. Eq - 1)));
                     Val : constant String :=
                       To_Upper (Clean_Trim (S (Eq + 1 .. S'Last)));
                  begin
                     if Key = "SCREEN" or Key = "GEOMETRY" then
                        if Val = "80X24" or Val = "0" then
                           G_Config.Screen_Mode := MODE_80X24;
                        elsif Val = "120X40" or Val = "1" then
                           G_Config.Screen_Mode := MODE_120X40;
                        elsif Val = "NATIVE" or Val = "2" then
                           G_Config.Screen_Mode := MODE_NATIVE;
                        end if;
                     elsif Key = "TAB" or Key = "TABS"
                       or Key = "TAB_WIDTH"
                     then
                        if Val = "4" then
                           G_Config.Tab_Width := 4;
                        elsif Val = "8" then
                           G_Config.Tab_Width := 8;
                        end if;
                     elsif Key = "LINES" or Key = "MAX_LINES" then
                        if Val = "16K" or Val = "16384" or Val = "0" then
                           G_Config.Lines_Mode := 0;
                        elsif Val = "32K" or Val = "32768" or Val = "1" then
                           G_Config.Lines_Mode := 1;
                        end if;
                     elsif Key = "RAMDRIVE" then
                        if Val = "OVERWRITE" or Val = "OVR"
                          or Val = "0"
                        then
                           G_Config.Ramdrive_Mode := RAMDRV_MODE_OVERWRITE;
                        elsif Val = "PROTECT" or Val = "PROTECTED"
                          or Val = "PRESERVE" or Val = "PROT" or Val = "1"
                        then
                           G_Config.Ramdrive_Mode := RAMDRV_MODE_PROTECTED;
                        elsif Val = "HIBERNATE" or Val = "HIB"
                          or Val = "2"
                        then
                           G_Config.Ramdrive_Mode := RAMDRV_MODE_HIBERNATE;
                        elsif Val = "DISABLE" or Val = "DISABLED"
                          or Val = "NONE" or Val = "OFF" or Val = "3"
                        then
                           G_Config.Ramdrive_Mode := RAMDRV_MODE_DISABLED;
                        end if;
                     elsif Key = "PLUGIN" or Key = "PLUGINS" then
                        if Val = "AUTOLOAD" or Val = "AUTO"
                          or Val = "0"
                        then
                           G_Config.Plugin_Mode := PLUGIN_MODE_AUTOLOAD;
                        elsif Val = "ONDEMAND" or Val = "DEMAND"
                          or Val = "1"
                        then
                           G_Config.Plugin_Mode := PLUGIN_MODE_ONDEMAND;
                        elsif Val = "DISABLED" or Val = "DISABLE"
                          or Val = "OFF" or Val = "2"
                        then
                           G_Config.Plugin_Mode := PLUGIN_MODE_DISABLED;
                        end if;
                     elsif Key = "AUTO_INDENT" then
                        if Val = "0" then
                           G_Config.Auto_Indent := 0;
                        else
                           G_Config.Auto_Indent := 1;
                        end if;
                     end if;
                  end;
               end if;
            end if;
         end;
      end loop;

      Close (File);
      G_Config.Config_Loaded := 1;
      return 0;
   end Config_Load_File;

   function Config_Save_File (Path : String) return Integer is
      File : File_Type;
      Screen_Str : constant String :=
        (if G_Config.Screen_Mode = MODE_80X24 then "80X24"
         elsif G_Config.Screen_Mode = MODE_NATIVE then "NATIVE"
         else "120X40");
      Lines_Str  : constant String :=
        (if G_Config.Lines_Mode /= 0 then "32K" else "16K");
      Ram_Str    : constant String :=
        (if G_Config.Ramdrive_Mode = RAMDRV_MODE_OVERWRITE then "OVR"
         elsif G_Config.Ramdrive_Mode = RAMDRV_MODE_HIBERNATE then "HIB"
         elsif G_Config.Ramdrive_Mode = RAMDRV_MODE_DISABLED then "OFF"
         else "PROT");
      Plug_Str   : constant String :=
        (if G_Config.Plugin_Mode = PLUGIN_MODE_ONDEMAND then "DEMAND"
         elsif G_Config.Plugin_Mode = PLUGIN_MODE_DISABLED then "DISABLED"
         else "AUTO");
   begin
      begin
         Create (File, Out_File, Path);
      exception
         when others =>
            return -1;
      end;

      Put_Line (File, "SCREEN=" & Screen_Str);
      Put_Line (File, "TAB=" & Trim (Positive'Image (G_Config.Tab_Width),
                Ada.Strings.Both));
      Put_Line (File, "LINES=" & Lines_Str);
      Put_Line (File, "RAMDRIVE=" & Ram_Str);
      Put_Line (File, "PLUGIN=" & Plug_Str);
      Put_Line (File, "AUTO_INDENT=" &
                Trim (Natural'Image (G_Config.Auto_Indent),
                      Ada.Strings.Both));

      Close (File);
      G_Config.Config_Loaded := 1;
      return 0;
   end Config_Save_File;

   function Config_Load return Integer is
   begin
      return Config_Load_File (CONFIG_FILENAME);
   end Config_Load;

   function Config_Save return Integer is
   begin
      return Config_Save_File (CONFIG_FILENAME);
   end Config_Save;

begin
   Config_Init_Defaults;
end Se_Config;
