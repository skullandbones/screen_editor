with System;
with Interfaces;
with Interfaces.C;
with Ada.Characters.Handling;
with Ada.Directories;
with Ada.Strings.Fixed;
with Ada.Text_IO;
with Ada.Unchecked_Conversion;
with Se_Config;
with Se_Buffer;
with Se_Hal;
with Se_Block;
with Se_Beautify;
with Se_Ui_Render;
with Se_Ui_Modal;
with Se_Ui_Browser;

package body Se_Plugin_Mgr is

   use Ada.Characters.Handling;
   use Ada.Strings.Fixed;
   use Interfaces;
   use Interfaces.C;
   use type System.Address;
   use type Interfaces.Unsigned_32;
   use type Interfaces.Unsigned_16;
   use type Interfaces.Unsigned_8;

   SE_PLUGIN_MAGIC       : constant Interfaces.Unsigned_32 := 16#4C504553#;
   SE_PLUGIN_ABI_VERSION : constant Interfaces.Unsigned_16 := 16#0117#;

   SE_CAP_DOC_MUTATE     : constant Interfaces.Unsigned_16 := 16#0004#;
   SE_CAP_MODAL_UI       : constant Interfaces.Unsigned_16 := 16#0008#;
   SE_CAP_HAS_ABOUT      : constant Interfaces.Unsigned_16 := 16#0010#;
   SE_CAP_HAS_CONFIG     : constant Interfaces.Unsigned_16 := 16#0020#;
   SE_CAP_HAS_VFS        : constant Interfaces.Unsigned_16 := 16#0100#;

   SE_PLUGIN_OK          : constant Interfaces.C.int := 0;
   SE_PLUGIN_LINE_MOD    : constant Interfaces.C.int := 1;
   SE_PLUGIN_DOC_MOD     : constant Interfaces.C.int := 2;
   SE_PLUGIN_ERR         : constant Interfaces.C.int := -1;

   PLUGIN_MAX_SLOTS      : constant := 16;

   RTLD_NOW              : constant Interfaces.C.int := 2;

   type Fetch_Line_Fn is access function
     (Row     : Interfaces.Unsigned_16;
      Dest    : System.Address;
      Max_Len : Interfaces.C.size_t) return Interfaces.Unsigned_16;
   pragma Convention (C, Fetch_Line_Fn);

   type Store_Line_Fn is access function
     (Row : Interfaces.Unsigned_16;
      Src : System.Address) return Interfaces.C.int;
   pragma Convention (C, Store_Line_Fn);

   type Insert_Line_Fn is access function
     (Row : Interfaces.Unsigned_16;
      Src : System.Address) return Interfaces.C.int;
   pragma Convention (C, Insert_Line_Fn);

   type Delete_Line_Fn is access function
     (Row : Interfaces.Unsigned_16) return Interfaces.C.int;
   pragma Convention (C, Delete_Line_Fn);

   type Clear_Document_Fn is access procedure;
   pragma Convention (C, Clear_Document_Fn);

   type Get_Total_Lines_Fn is access function return Interfaces.Unsigned_16;
   pragma Convention (C, Get_Total_Lines_Fn);

   type Get_Cursor_Fn is access procedure
     (Row : System.Address; Col : System.Address);
   pragma Convention (C, Get_Cursor_Fn);

   type Set_Cursor_Fn is access procedure
     (Row : Interfaces.Unsigned_16; Col : Interfaces.Unsigned_16);
   pragma Convention (C, Set_Cursor_Fn);

   type Get_Geometry_Fn is access procedure
     (Rows : System.Address; Cols : System.Address);
   pragma Convention (C, Get_Geometry_Fn);

   type Putc_Fn is access procedure (C : Interfaces.C.char);
   pragma Convention (C, Putc_Fn);

   type Print_Str_Fn is access procedure (Str : System.Address);
   pragma Convention (C, Print_Str_Fn);

   type Get_Key_Fn is access function return Interfaces.C.int;
   pragma Convention (C, Get_Key_Fn);

   type Check_Key_Fn is access function return Interfaces.C.int;
   pragma Convention (C, Check_Key_Fn);

   type Locate_Fn is access procedure
     (Row : Interfaces.Unsigned_8; Col : Interfaces.Unsigned_8);
   pragma Convention (C, Locate_Fn);

   type Hide_Cursor_Fn is access procedure;
   pragma Convention (C, Hide_Cursor_Fn);

   type Show_Cursor_Fn is access procedure;
   pragma Convention (C, Show_Cursor_Fn);

   type Set_Status_Msg_Fn is access procedure (Msg : System.Address);
   pragma Convention (C, Set_Status_Msg_Fn);

   type Redraw_Screen_Fn is access procedure;
   pragma Convention (C, Redraw_Screen_Fn);

   type Render_Status_Bar_Fn is access procedure;
   pragma Convention (C, Render_Status_Bar_Fn);

   type Modal_Alert_Fn is access procedure
     (Title : System.Address; Msg1 : System.Address; Msg2 : System.Address);
   pragma Convention (C, Modal_Alert_Fn);

   type Modal_Confirm_Fn is access function
     (Title : System.Address;
      Msg   : System.Address;
      Btn1  : System.Address;
      Btn2  : System.Address) return Interfaces.C.int;
   pragma Convention (C, Modal_Confirm_Fn);

   type Get_Block_Bounds_Fn is access function
     (R1, C1, R2, C2 : System.Address) return Interfaces.C.int;
   pragma Convention (C, Get_Block_Bounds_Fn);

   type Get_Doc_Filename_Fn is access function return System.Address;
   pragma Convention (C, Get_Doc_Filename_Fn);

   type Save_File_Dialog_Fn is access function
     (Dest : System.Address; Max_Len : Interfaces.C.size_t)
      return Interfaces.C.int;
   pragma Convention (C, Save_File_Dialog_Fn);

   type Se_Host_Api_T is record
      Struct_Size       : Interfaces.Unsigned_32;
      Abi_Version       : Interfaces.Unsigned_16;
      Reserved          : Interfaces.Unsigned_16;

      Fetch_Line        : Fetch_Line_Fn;
      Store_Line        : Store_Line_Fn;
      Insert_Line       : Insert_Line_Fn;
      Delete_Line       : Delete_Line_Fn;
      Clear_Document    : Clear_Document_Fn;
      Get_Total_Lines   : Get_Total_Lines_Fn;

      Active_Line_Buf   : System.Address;
      Active_Line_Len   : System.Address;
      Cur_Doc_Row       : System.Address;
      Cur_Col           : System.Address;
      Doc_Modified      : System.Address;

      Get_Cursor        : Get_Cursor_Fn;
      Set_Cursor        : Set_Cursor_Fn;
      Get_Geometry      : Get_Geometry_Fn;

      Putc              : Putc_Fn;
      Print_Str         : Print_Str_Fn;
      Get_Key           : Get_Key_Fn;
      Check_Key         : Check_Key_Fn;
      Locate            : Locate_Fn;
      Hide_Cursor       : Hide_Cursor_Fn;
      Show_Cursor       : Show_Cursor_Fn;

      Set_Status_Msg    : Set_Status_Msg_Fn;
      Redraw_Screen     : Redraw_Screen_Fn;
      Render_Status_Bar : Render_Status_Bar_Fn;
      Modal_Alert       : Modal_Alert_Fn;
      Modal_Confirm     : Modal_Confirm_Fn;

      Get_Block_Bounds  : Get_Block_Bounds_Fn;
      Get_Doc_Filename  : Get_Doc_Filename_Fn;
      Save_File_Dialog  : Save_File_Dialog_Fn;
   end record;
   pragma Convention (C, Se_Host_Api_T);

   type Plugin_Exec_Fn is access function
     (Host : System.Address; Arg : System.Address) return Interfaces.C.int;
   pragma Convention (C, Plugin_Exec_Fn);

   type Char_Array_16 is array (0 .. 15) of Interfaces.C.char;
   pragma Convention (C, Char_Array_16);

   type Char_Array_48 is array (0 .. 47) of Interfaces.C.char;
   pragma Convention (C, Char_Array_48);

   type Se_Plugin_Desc_T is record
      Magic        : Interfaces.Unsigned_32;
      Abi_Version  : Interfaces.Unsigned_16;
      Capabilities : Interfaces.Unsigned_16;
      Name         : Char_Array_16;
      Description  : Char_Array_48;
      Execute      : Plugin_Exec_Fn;
      About        : Plugin_Exec_Fn;
      Config       : Plugin_Exec_Fn;
      Vfs_Dispatch : Plugin_Exec_Fn;
   end record;
   pragma Convention (C, Se_Plugin_Desc_T);
   type Se_Plugin_Desc_Ptr is access all Se_Plugin_Desc_T;
   pragma Convention (C, Se_Plugin_Desc_Ptr);

   type Get_Desc_Fn is access function return Se_Plugin_Desc_Ptr;
   pragma Convention (C, Get_Desc_Fn);

   type Get_Ver_Fn is access function return System.Address;
   pragma Convention (C, Get_Ver_Fn);

   function dlopen
     (Filename : System.Address; Flags : Interfaces.C.int)
      return System.Address;
   pragma Import (C, dlopen, "dlopen");

   function dlsym
     (Handle : System.Address; Symbol : System.Address) return System.Address;
   pragma Import (C, dlsym, "dlsym");

   function dlclose (Handle : System.Address) return Interfaces.C.int;
   pragma Import (C, dlclose, "dlclose");

   function dlerror return System.Address;
   pragma Import (C, dlerror, "dlerror");

   type Plugin_Slot is record
      Active       : Boolean := False;
      Is_Builtin   : Boolean := False;
      Dl_Handle    : System.Address := System.Null_Address;
      Desc         : Se_Plugin_Desc_Ptr := null;
      So_Path      : String (1 .. 256) := (others => ' ');
      So_Path_Len  : Natural := 0;
      Name         : String (1 .. 16) := (others => ' ');
      Name_Len     : Natural := 0;
      Version      : String (1 .. 16) := "--" & (3 .. 16 => ' ');
      Version_Len  : Natural := 2;
      Capabilities : Interfaces.Unsigned_16 := 0;
      File_Size    : Natural := 0;
   end record;

   type Host_Char_Array_272 is array (0 .. 271) of aliased Interfaces.C.char;
   pragma Convention (C, Host_Char_Array_272);

   type Host_Char_Array_256 is array (0 .. 255) of aliased Interfaces.C.char;
   pragma Convention (C, Host_Char_Array_256);

   G_Slots                : array (0 .. PLUGIN_MAX_SLOTS - 1) of Plugin_Slot;
   G_Registry_Initialized : Boolean := False;
   G_Plugin_Search_Path     : String (1 .. 256) :=
     "plugins:./plugins:." & (20 .. 256 => ' ');
   G_Plugin_Search_Path_Len : Natural := 19;
   G_Plugin_Auto_Probe      : Boolean := False;

   function Resolve_So_Path
     (Name : String; Out_Path : out String; Out_Len : out Natural)
      return Boolean
   is
      Has_Slash : Boolean := False;
   begin
      Out_Len := 0;
      if Name'Length = 0 then
         return False;
      end if;

      for C of Name loop
         if C = '/' then
            Has_Slash := True;
            exit;
         end if;
      end loop;

      if Has_Slash then
         if Se_Hal.Hal_Storage_File_Exists (Name) then
            Out_Len := Natural'Min (Name'Length, Out_Path'Length);
            Out_Path (Out_Path'First .. Out_Path'First + Out_Len - 1) :=
              Name (Name'First .. Name'First + Out_Len - 1);
            return True;
         end if;
         return False;
      end if;

      declare
         Dot_Pos : Natural := 0;
         Base    : String := Name;
      begin
         for J in Base'Range loop
            if Base (J) = '.' then
               Dot_Pos := J;
               exit;
            end if;
         end loop;

         declare
            Name_Only : constant String :=
              (if Dot_Pos > 0
               then To_Lower (Base (Base'First .. Dot_Pos - 1))
               else To_Lower (Base));
            Sp_Str : constant String :=
              G_Plugin_Search_Path (1 .. G_Plugin_Search_Path_Len);
            Start_Idx : Positive := Sp_Str'First;
         begin
            while Start_Idx <= Sp_Str'Last loop
               declare
                  Colon_Idx : Natural := 0;
               begin
                  for K in Start_Idx .. Sp_Str'Last loop
                     if Sp_Str (K) = ':' then
                        Colon_Idx := K;
                        exit;
                     end if;
                  end loop;

                  declare
                     End_Idx : constant Natural :=
                       (if Colon_Idx > 0 then Colon_Idx - 1 else Sp_Str'Last);
                     Raw_Dir : constant String :=
                       Sp_Str (Start_Idx .. End_Idx);
                     Dir : constant String :=
                       Ada.Strings.Fixed.Trim (Raw_Dir, Ada.Strings.Both);
                  begin
                     if Dir'Length > 0 then
                        if Name'Length >= 3
                          and then Name (Name'Last - 2 .. Name'Last) = ".so"
                        then
                           declare
                              P : constant String := Dir & "/" & Name;
                           begin
                              if Se_Hal.Hal_Storage_File_Exists (P) then
                                 Out_Len := Natural'Min
                                   (P'Length, Out_Path'Length);
                                 Out_Path (Out_Path'First ..
                                           Out_Path'First + Out_Len - 1) :=
                                   P (P'First .. P'First + Out_Len - 1);
                                 return True;
                              end if;
                           end;
                        end if;

                        declare
                           P : constant String :=
                             Dir & "/" & Name_Only & ".so";
                        begin
                           if Se_Hal.Hal_Storage_File_Exists (P) then
                              Out_Len := Natural'Min
                                (P'Length, Out_Path'Length);
                              Out_Path (Out_Path'First ..
                                        Out_Path'First + Out_Len - 1) :=
                                P (P'First .. P'First + Out_Len - 1);
                              return True;
                           end if;
                        end;
                     end if;
                  end;

                  if Colon_Idx > 0 then
                     Start_Idx := Colon_Idx + 1;
                  else
                     exit;
                  end if;
               end;
            end loop;
         end;
      end;

      return False;
   end Resolve_So_Path;

   function Save_Plugin_Cfg return Boolean is
      Cfg_File : Ada.Text_IO.File_Type;
      Cfg_Path : constant String :=
        (if Se_Hal.Hal_Storage_File_Exists ("plugins")
         then "plugins/PLUGIN.CFG"
         else "PLUGIN.CFG");
   begin
      begin
         Ada.Text_IO.Create
           (File => Cfg_File,
            Mode => Ada.Text_IO.Out_File,
            Name => Cfg_Path);
      exception
         when others =>
            return False;
      end;

      Ada.Text_IO.Put_Line
        (Cfg_File,
         "# Linux Screen Editor (SE) Plugin Configuration");
      Ada.Text_IO.Put_Line
        (Cfg_File,
         "SEARCH_PATH=" &
         G_Plugin_Search_Path (1 .. G_Plugin_Search_Path_Len));
      if G_Plugin_Auto_Probe then
         Ada.Text_IO.Put_Line (Cfg_File, "AUTO_PROBE=1");
      else
         Ada.Text_IO.Put_Line (Cfg_File, "AUTO_PROBE=0");
      end if;
      Ada.Text_IO.New_Line (Cfg_File);

      for I in 0 .. PLUGIN_MAX_SLOTS - 1 loop
         declare
            Slot_Num : constant String :=
              Trim (Natural'Image (I), Ada.Strings.Both);
         begin
            if G_Slots (I).Active and then G_Slots (I).So_Path_Len > 0 then
               declare
                  Full_Path : constant String :=
                    G_Slots (I).So_Path (1 .. G_Slots (I).So_Path_Len);
                  Slash_Pos : Natural := 0;
               begin
                  for K in reverse Full_Path'Range loop
                     if Full_Path (K) = '/' then
                        Slash_Pos := K;
                        exit;
                     end if;
                  end loop;

                  declare
                     Base_Name : constant String :=
                       (if Slash_Pos > 0
                        then Full_Path (Slash_Pos + 1 .. Full_Path'Last)
                        else Full_Path);
                  begin
                     Ada.Text_IO.Put_Line
                       (Cfg_File, "SLOT" & Slot_Num & "=" & Base_Name);
                  end;
               end;
            else
               Ada.Text_IO.Put_Line (Cfg_File, "SLOT" & Slot_Num & "=");
            end if;
         end;
      end loop;

      Ada.Text_IO.Close (Cfg_File);
      return True;
   end Save_Plugin_Cfg;

   G_Host_Line_Buf        : aliased Host_Char_Array_272 :=
     (others => Interfaces.C.char'Val (0));
   G_Host_Line_Len        : aliased Interfaces.Unsigned_16 := 0;
   G_Host_Cur_Row         : aliased Interfaces.Unsigned_16 := 0;
   G_Host_Cur_Col         : aliased Interfaces.Unsigned_16 := 0;
   G_Host_Doc_Mod         : aliased Interfaces.Unsigned_8 := 0;

   G_Doc_Filename_Buf     : aliased Host_Char_Array_256 :=
     (others => Interfaces.C.char'Val (0));

   function C_Str_To_Ada
     (Addr : System.Address; Max_Len : Natural := 256) return String
   is
      type Char_Arr is array (0 .. 4095) of Character;
      type Char_Arr_Ptr is access all Char_Arr;
      function To_Ptr is new Ada.Unchecked_Conversion
        (System.Address, Char_Arr_Ptr);
      P   : constant Char_Arr_Ptr := To_Ptr (Addr);
      Len : Natural := 0;
   begin
      if Addr = System.Null_Address then
         return "";
      end if;
      while Len < Max_Len and then P (Len) /= Character'Val (0) loop
         Len := Len + 1;
      end loop;
      if Len = 0 then
         return "";
      end if;
      declare
         Result : String (1 .. Len);
      begin
         for I in 1 .. Len loop
            Result (I) := P (I - 1);
         end loop;
         return Result;
      end;
   end C_Str_To_Ada;

   procedure Ada_To_C_Buffer
     (Src : String; Dest : System.Address; Max_Len : Interfaces.C.size_t)
   is
      type Char_Arr is array (0 .. 4095) of Character;
      type Char_Arr_Ptr is access all Char_Arr;
      function To_Ptr is new Ada.Unchecked_Conversion
        (System.Address, Char_Arr_Ptr);
      P     : constant Char_Arr_Ptr := To_Ptr (Dest);
      Limit : constant Natural :=
        Natural'Min (Src'Length, Natural (Max_Len) - 1);
   begin
      if Dest = System.Null_Address or else Max_Len = 0 then
         return;
      end if;
      for I in 1 .. Limit loop
         P (I - 1) := Src (Src'First + I - 1);
      end loop;
      P (Limit) := Character'Val (0);
   end Ada_To_C_Buffer;

   procedure Write_U16 (Addr : System.Address; Val : Interfaces.Unsigned_16) is
      type U16_Ptr is access all Interfaces.Unsigned_16;
      function To_Ptr is new Ada.Unchecked_Conversion
        (System.Address, U16_Ptr);
      P : constant U16_Ptr := To_Ptr (Addr);
   begin
      if Addr /= System.Null_Address then
         P.all := Val;
      end if;
   end Write_U16;

   procedure Write_U8 (Addr : System.Address; Val : Interfaces.Unsigned_8) is
      type U8_Ptr is access all Interfaces.Unsigned_8;
      function To_Ptr is new Ada.Unchecked_Conversion
        (System.Address, U8_Ptr);
      P : constant U8_Ptr := To_Ptr (Addr);
   begin
      if Addr /= System.Null_Address then
         P.all := Val;
      end if;
   end Write_U8;

   function Host_Fetch_Line
     (Row     : Interfaces.Unsigned_16;
      Dest    : System.Address;
      Max_Len : Interfaces.C.size_t) return Interfaces.Unsigned_16;
   pragma Convention (C, Host_Fetch_Line);

   function Host_Fetch_Line
     (Row     : Interfaces.Unsigned_16;
      Dest    : System.Address;
      Max_Len : Interfaces.C.size_t) return Interfaces.Unsigned_16
   is
      R   : constant Natural := Natural (Row);
      Tot : constant Natural := Se_Buffer.Get_Total_Lines;
   begin
      if Dest = System.Null_Address or else Max_Len = 0 then
         return 0;
      end if;
      if R >= Tot then
         return 0;
      end if;
      if R = Se_Buffer.G_Cur_Row then
         declare
            Cur_Len : constant Natural := Natural (G_Host_Line_Len);
            Limit   : constant Natural :=
              Natural'Min (Cur_Len, Natural (Max_Len) - 1);
            type Char_Arr is array (0 .. 4095) of Character;
            type Char_Arr_Ptr is access all Char_Arr;
            function To_Ptr is new Ada.Unchecked_Conversion
              (System.Address, Char_Arr_Ptr);
            P : constant Char_Arr_Ptr := To_Ptr (Dest);
         begin
            for I in 1 .. Limit loop
               P (I - 1) :=
                 Character'Val
                   (Interfaces.C.char'Pos (G_Host_Line_Buf (I - 1)));
            end loop;
            P (Limit) := Character'Val (0);
            return Interfaces.Unsigned_16 (Limit);
         end;
      else
         declare
            Line  : constant String := Se_Buffer.Get_Line_Str (R);
            Limit : constant Natural :=
              Natural'Min (Line'Length, Natural (Max_Len) - 1);
         begin
            Ada_To_C_Buffer (Line, Dest, Max_Len);
            return Interfaces.Unsigned_16 (Limit);
         end;
      end if;
   end Host_Fetch_Line;

   function Host_Store_Line
     (Row : Interfaces.Unsigned_16;
      Src : System.Address) return Interfaces.C.int;
   pragma Convention (C, Host_Store_Line);

   function Host_Store_Line
     (Row : Interfaces.Unsigned_16;
      Src : System.Address) return Interfaces.C.int
   is
      R   : constant Natural := Natural (Row);
      Tot : constant Natural := Se_Buffer.Get_Total_Lines;
   begin
      if R >= Tot then
         return -1;
      end if;
      Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);
      declare
         S   : constant String :=
           C_Str_To_Ada (Src, Se_Config.MAX_LINE_CHARS);
         Len : constant Natural :=
           Natural'Min (S'Length, Se_Config.MAX_LINE_CHARS);
      begin
         Se_Buffer.Set_Line_Str (R, S (S'First .. S'First + Len - 1));
         Se_Buffer.G_File_Modified := 1;
         G_Host_Doc_Mod := 1;
         if R = Se_Buffer.G_Cur_Row then
            for I in 1 .. Len loop
               G_Host_Line_Buf (I - 1) :=
                 Interfaces.C.char'Val (Character'Pos (S (S'First + I - 1)));
            end loop;
            G_Host_Line_Buf (Len) := Interfaces.C.char'Val (0);
            G_Host_Line_Len := Interfaces.Unsigned_16 (Len);
         end if;
      end;
      return 0;
   end Host_Store_Line;

   function Host_Insert_Line
     (Row : Interfaces.Unsigned_16;
      Src : System.Address) return Interfaces.C.int;
   pragma Convention (C, Host_Insert_Line);

   function Host_Insert_Line
     (Row : Interfaces.Unsigned_16;
      Src : System.Address) return Interfaces.C.int
   is
      R   : constant Natural := Natural (Row);
      Tot : constant Natural := Se_Buffer.Get_Total_Lines;
   begin
      if R > Tot then
         return -1;
      end if;
      Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);
      declare
         S   : constant String :=
           C_Str_To_Ada (Src, Se_Config.MAX_LINE_CHARS);
         Len : constant Natural :=
           Natural'Min (S'Length, Se_Config.MAX_LINE_CHARS);
         Res : constant Integer :=
           Se_Buffer.Insert_Line_At (R, S (S'First .. S'First + Len - 1));
      begin
         if Res /= 0 then
            return -1;
         end if;
         Se_Buffer.G_File_Modified := 1;
         G_Host_Doc_Mod := 1;
         if Se_Buffer.G_Cur_Row >= R then
            Se_Buffer.G_Cur_Row := Se_Buffer.G_Cur_Row + 1;
            G_Host_Cur_Row := Interfaces.Unsigned_16 (Se_Buffer.G_Cur_Row);
         end if;
      end;
      return 0;
   end Host_Insert_Line;

   function Host_Delete_Line
     (Row : Interfaces.Unsigned_16) return Interfaces.C.int;
   pragma Convention (C, Host_Delete_Line);

   function Host_Delete_Line
     (Row : Interfaces.Unsigned_16) return Interfaces.C.int
   is
      R   : constant Natural := Natural (Row);
      Tot : Natural := Se_Buffer.Get_Total_Lines;
   begin
      if R >= Tot then
         return -1;
      end if;
      Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);
      if Se_Buffer.Delete_Line_At (R) /= 0 then
         return -1;
      end if;
      Se_Buffer.G_File_Modified := 1;
      G_Host_Doc_Mod := 1;
      Tot := Se_Buffer.Get_Total_Lines;
      if Se_Buffer.G_Cur_Row >= Tot then
         if Tot = 0 then
            Se_Buffer.G_Cur_Row := 0;
         else
            Se_Buffer.G_Cur_Row := Tot - 1;
         end if;
      end if;
      G_Host_Cur_Row := Interfaces.Unsigned_16 (Se_Buffer.G_Cur_Row);
      Se_Buffer.Unpack_Line (Se_Buffer.G_Cur_Row);
      return 0;
   end Host_Delete_Line;

   procedure Host_Clear_Document;
   pragma Convention (C, Host_Clear_Document);

   procedure Host_Clear_Document is
      Dum : Integer;
   begin
      Dum := Se_Buffer.Buffer_Init;
      pragma Unreferenced (Dum);
      G_Host_Cur_Row := 0;
      G_Host_Cur_Col := 0;
      G_Host_Doc_Mod := 0;
      G_Host_Line_Buf (0) := Interfaces.C.char'Val (0);
      G_Host_Line_Len := 0;
   end Host_Clear_Document;

   function Host_Get_Total_Lines return Interfaces.Unsigned_16;
   pragma Convention (C, Host_Get_Total_Lines);

   function Host_Get_Total_Lines return Interfaces.Unsigned_16 is
   begin
      return Interfaces.Unsigned_16 (Se_Buffer.Get_Total_Lines);
   end Host_Get_Total_Lines;

   procedure Host_Get_Cursor (Row : System.Address; Col : System.Address);
   pragma Convention (C, Host_Get_Cursor);

   procedure Host_Get_Cursor (Row : System.Address; Col : System.Address) is
   begin
      Write_U16 (Row, Interfaces.Unsigned_16 (Se_Buffer.G_Cur_Row));
      Write_U16 (Col, Interfaces.Unsigned_16 (Se_Buffer.G_Cur_Col));
   end Host_Get_Cursor;

   procedure Host_Set_Cursor
     (Row : Interfaces.Unsigned_16; Col : Interfaces.Unsigned_16);
   pragma Convention (C, Host_Set_Cursor);

   procedure Host_Set_Cursor
     (Row : Interfaces.Unsigned_16; Col : Interfaces.Unsigned_16)
   is
      R   : Natural := Natural (Row);
      C   : Natural := Natural (Col);
      Tot : constant Natural := Se_Buffer.Get_Total_Lines;
   begin
      Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);
      if R >= Tot then
         if Tot = 0 then
            R := 0;
         else
            R := Tot - 1;
         end if;
      end if;
      Se_Buffer.G_Cur_Row := R;
      Se_Buffer.Unpack_Line (R);
      if C > Se_Buffer.G_Active_Line_Len then
         C := Se_Buffer.G_Active_Line_Len;
      end if;
      Se_Buffer.G_Cur_Col := C;
      G_Host_Cur_Row := Interfaces.Unsigned_16 (R);
      G_Host_Cur_Col := Interfaces.Unsigned_16 (C);

      declare
         Len : constant Natural :=
           Natural'Min (Se_Buffer.G_Active_Line_Len, 255);
      begin
         for I in 1 .. Len loop
            G_Host_Line_Buf (I - 1) :=
              Interfaces.C.char'Val
                (Character'Pos (Se_Buffer.G_Active_Line_Buf (I)));
         end loop;
         G_Host_Line_Buf (Len) := Interfaces.C.char'Val (0);
         G_Host_Line_Len := Interfaces.Unsigned_16 (Len);
      end;
   end Host_Set_Cursor;

   procedure Host_Get_Geometry (Rows : System.Address; Cols : System.Address);
   pragma Convention (C, Host_Get_Geometry);

   procedure Host_Get_Geometry (Rows : System.Address; Cols : System.Address) is
      R, C : Natural;
   begin
      Se_Hal.Hal_Console_Get_Size (R, C);
      Write_U8 (Rows, Interfaces.Unsigned_8 (R));
      Write_U8 (Cols, Interfaces.Unsigned_8 (C));
   end Host_Get_Geometry;

   procedure Host_Putc (C : Interfaces.C.char);
   pragma Convention (C, Host_Putc);

   procedure Host_Putc (C : Interfaces.C.char) is
   begin
      Se_Hal.Hal_Console_Putc (Character'Val (Interfaces.C.char'Pos (C)));
   end Host_Putc;

   procedure Host_Print_Str (Str : System.Address);
   pragma Convention (C, Host_Print_Str);

   procedure Host_Print_Str (Str : System.Address) is
   begin
      if Str /= System.Null_Address then
         Se_Hal.Hal_Console_Puts (C_Str_To_Ada (Str, 4096));
      end if;
   end Host_Print_Str;

   function Host_Get_Key return Interfaces.C.int;
   pragma Convention (C, Host_Get_Key);

   function Host_Get_Key return Interfaces.C.int is
      K : constant Natural := Se_Hal.Hal_Keyboard_Get_Key;
   begin
      if K = 0 then
         return 0;
      elsif K = Se_Config.KEY_UP then
         return 256;
      elsif K = Se_Config.KEY_DOWN then
         return 257;
      elsif K = Se_Config.KEY_LEFT then
         return 258;
      elsif K = Se_Config.KEY_RIGHT then
         return 259;
      elsif K = Se_Config.KEY_HOME then
         return 260;
      elsif K = Se_Config.KEY_END then
         return 261;
      elsif K = Se_Config.KEY_PGUP then
         return 262;
      elsif K = Se_Config.KEY_PGDN then
         return 263;
      elsif K = Se_Config.KEY_INS then
         return 264;
      elsif K = Se_Config.KEY_DEL then
         return 127;
      else
         return Interfaces.C.int (K);
      end if;
   end Host_Get_Key;

   function Host_Check_Key return Interfaces.C.int;
   pragma Convention (C, Host_Check_Key);

   function Host_Check_Key return Interfaces.C.int is
   begin
      return Interfaces.C.int (Se_Hal.Hal_Keyboard_Check_Key);
   end Host_Check_Key;

   procedure Host_Locate
     (Row : Interfaces.Unsigned_8; Col : Interfaces.Unsigned_8);
   pragma Convention (C, Host_Locate);

   procedure Host_Locate
     (Row : Interfaces.Unsigned_8; Col : Interfaces.Unsigned_8)
   is
      R : Natural := Natural (Row);
      C : Natural := Natural (Col);
   begin
      if R < 1 then R := 1; end if;
      if C < 1 then C := 1; end if;
      Se_Hal.Hal_Console_Locate (R, C);
   end Host_Locate;

   procedure Host_Hide_Cursor;
   pragma Convention (C, Host_Hide_Cursor);

   procedure Host_Hide_Cursor is
   begin
      Se_Hal.Hal_Console_Set_Cursor_Vis (0);
   end Host_Hide_Cursor;

   procedure Host_Show_Cursor;
   pragma Convention (C, Host_Show_Cursor);

   procedure Host_Show_Cursor is
   begin
      Se_Hal.Hal_Console_Set_Cursor_Vis (1);
   end Host_Show_Cursor;

   procedure Host_Set_Status_Msg (Msg : System.Address);
   pragma Convention (C, Host_Set_Status_Msg);

   procedure Host_Set_Status_Msg (Msg : System.Address) is
      pragma Unreferenced (Msg);
   begin
      null;
   end Host_Set_Status_Msg;

   procedure Host_Redraw_Screen;
   pragma Convention (C, Host_Redraw_Screen);

   procedure Host_Redraw_Screen is
   begin
      Se_Ui_Render.Clear_Screen;
      Se_Ui_Render.Render_All_Lines;
   end Host_Redraw_Screen;

   procedure Host_Render_Status_Bar;
   pragma Convention (C, Host_Render_Status_Bar);

   procedure Host_Render_Status_Bar is
   begin
      Se_Ui_Render.Render_Status_Bar;
   end Host_Render_Status_Bar;

   procedure Host_Modal_Alert
     (Title : System.Address; Msg1 : System.Address; Msg2 : System.Address);
   pragma Convention (C, Host_Modal_Alert);

   procedure Host_Modal_Alert
     (Title : System.Address; Msg1 : System.Address; Msg2 : System.Address)
   is
      T_Str  : constant String := C_Str_To_Ada (Title, 80);
      M1_Str : constant String := C_Str_To_Ada (Msg1, 80);
      M2_Str : constant String := C_Str_To_Ada (Msg2, 80);
   begin
      Se_Ui_Modal.Modal_Alert (T_Str, M1_Str, M2_Str);
   end Host_Modal_Alert;

   function Host_Modal_Confirm
     (Title : System.Address;
      Msg   : System.Address;
      Btn1  : System.Address;
      Btn2  : System.Address) return Interfaces.C.int;
   pragma Convention (C, Host_Modal_Confirm);

   function Host_Modal_Confirm
     (Title : System.Address;
      Msg   : System.Address;
      Btn1  : System.Address;
      Btn2  : System.Address) return Interfaces.C.int
   is
      pragma Unreferenced (Btn1, Btn2);
      T_Str : constant String := C_Str_To_Ada (Title, 80);
      M_Str : constant String := C_Str_To_Ada (Msg, 80);
      Res   : constant Natural := Se_Ui_Modal.Modal_Confirm (T_Str, M_Str, "");
   begin
      if Res = Se_Ui_Modal.MODAL_RES_YES then
         return 1;
      else
         return 0;
      end if;
   end Host_Modal_Confirm;

   function Host_Get_Block_Bounds
     (R1, C1, R2, C2 : System.Address) return Interfaces.C.int;
   pragma Convention (C, Host_Get_Block_Bounds);

   function Host_Get_Block_Bounds
     (R1, C1, R2, C2 : System.Address) return Interfaces.C.int
   is
      SR, SC, ER, EC : Natural;
   begin
      if Se_Block.Get_Block_Mode = Se_Block.BLOCK_MODE_OFF then
         return 0;
      end if;
      Se_Block.Get_Norm_Bounds (SR, SC, ER, EC);
      Write_U16 (R1, Interfaces.Unsigned_16 (SR));
      Write_U16 (C1, Interfaces.Unsigned_16 (SC));
      Write_U16 (R2, Interfaces.Unsigned_16 (ER));
      Write_U16 (C2, Interfaces.Unsigned_16 (EC));
      return 1;
   end Host_Get_Block_Bounds;

   function Host_Get_Doc_Filename return System.Address;
   pragma Convention (C, Host_Get_Doc_Filename);

   function Host_Get_Doc_Filename return System.Address is
      Fname : constant String := Se_Buffer.Get_Current_Filename;
   begin
      Ada_To_C_Buffer
        (Fname, G_Doc_Filename_Buf'Address,
         Interfaces.C.size_t (G_Doc_Filename_Buf'Length));
      return G_Doc_Filename_Buf (0)'Address;
   end Host_Get_Doc_Filename;

   function Host_Save_File_Dialog
     (Dest : System.Address; Max_Len : Interfaces.C.size_t)
      return Interfaces.C.int;
   pragma Convention (C, Host_Save_File_Dialog);

   function Host_Save_File_Dialog
     (Dest : System.Address; Max_Len : Interfaces.C.size_t)
      return Interfaces.C.int
   is
      Prefill : constant String :=
        (if Dest = System.Null_Address then "" else C_Str_To_Ada (Dest));
      Fname   : constant String :=
        Se_Ui_Browser.Ui_Browser_Save_Dialog (Prefill);
   begin
      if Dest = System.Null_Address or else Max_Len = 0 then
         return 0;
      end if;
      if Fname'Length = 0 then
         Ada_To_C_Buffer ("", Dest, Max_Len);
         return 0;
      else
         Ada_To_C_Buffer (Fname, Dest, Max_Len);
         return 1;
      end if;
   end Host_Save_File_Dialog;

   G_Host_Api : aliased Se_Host_Api_T :=
     (Struct_Size       => 240,
      Abi_Version       => SE_PLUGIN_ABI_VERSION,
      Reserved          => 0,
      Fetch_Line        => Host_Fetch_Line'Access,
      Store_Line        => Host_Store_Line'Access,
      Insert_Line       => Host_Insert_Line'Access,
      Delete_Line       => Host_Delete_Line'Access,
      Clear_Document    => Host_Clear_Document'Access,
      Get_Total_Lines   => Host_Get_Total_Lines'Access,
      Active_Line_Buf   => G_Host_Line_Buf (0)'Address,
      Active_Line_Len   => G_Host_Line_Len'Address,
      Cur_Doc_Row       => G_Host_Cur_Row'Address,
      Cur_Col           => G_Host_Cur_Col'Address,
      Doc_Modified      => G_Host_Doc_Mod'Address,
      Get_Cursor        => Host_Get_Cursor'Access,
      Set_Cursor        => Host_Set_Cursor'Access,
      Get_Geometry      => Host_Get_Geometry'Access,
      Putc              => Host_Putc'Access,
      Print_Str         => Host_Print_Str'Access,
      Get_Key           => Host_Get_Key'Access,
      Check_Key         => Host_Check_Key'Access,
      Locate            => Host_Locate'Access,
      Hide_Cursor       => Host_Hide_Cursor'Access,
      Show_Cursor       => Host_Show_Cursor'Access,
      Set_Status_Msg    => Host_Set_Status_Msg'Access,
      Redraw_Screen     => Host_Redraw_Screen'Access,
      Render_Status_Bar => Host_Render_Status_Bar'Access,
      Modal_Alert       => Host_Modal_Alert'Access,
      Modal_Confirm     => Host_Modal_Confirm'Access,
      Get_Block_Bounds  => Host_Get_Block_Bounds'Access,
      Get_Doc_Filename  => Host_Get_Doc_Filename'Access,
      Save_File_Dialog  => Host_Save_File_Dialog'Access);

   procedure Ensure_Initialized is
   begin
      if not G_Registry_Initialized then
         Plugin_Init_Registry;
      end if;
   end Ensure_Initialized;

   procedure Sync_Host_Workspace is
      Cur_Line : constant String :=
        Se_Buffer.Get_Line_Str (Se_Buffer.G_Cur_Row);
      Len      : constant Natural :=
        Natural'Min (Cur_Line'Length, 255);
   begin
      Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);
      Se_Buffer.Unpack_Line (Se_Buffer.G_Cur_Row);

      G_Host_Cur_Row := Interfaces.Unsigned_16 (Se_Buffer.G_Cur_Row);
      G_Host_Cur_Col := Interfaces.Unsigned_16 (Se_Buffer.G_Cur_Col);
      G_Host_Doc_Mod := Interfaces.Unsigned_8 (Se_Buffer.G_File_Modified);

      for I in 1 .. Len loop
         G_Host_Line_Buf (I - 1) :=
           Interfaces.C.char'Val
             (Character'Pos (Cur_Line (Cur_Line'First + I - 1)));
      end loop;
      G_Host_Line_Buf (Len) := Interfaces.C.char'Val (0);
      G_Host_Line_Len := Interfaces.Unsigned_16 (Len);
   end Sync_Host_Workspace;

   procedure Sync_Back_Host_Workspace
     (Slot : Natural; Res : Interfaces.C.int)
   is
   begin
      if not G_Slots (Slot).Is_Builtin then
         if Res = SE_PLUGIN_LINE_MOD then
            declare
               Len : constant Natural := Natural (G_Host_Line_Len);
            begin
               Se_Buffer.G_Active_Line_Len :=
                 Natural'Min (Len, Se_Config.MAX_LINE_CHARS);
               for I in 1 .. Se_Buffer.G_Active_Line_Len loop
                  Se_Buffer.G_Active_Line_Buf (I) :=
                    Character'Val
                      (Interfaces.C.char'Pos (G_Host_Line_Buf (I - 1)));
               end loop;
               Se_Buffer.G_Active_Line_Dirty := 1;
               Se_Buffer.G_File_Modified := 1;
               Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);
               Se_Buffer.Unpack_Line (Se_Buffer.G_Cur_Row);
            end;
         elsif Res = SE_PLUGIN_DOC_MOD then
            Se_Buffer.G_File_Modified := 1;
            Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);
            Se_Buffer.Unpack_Line (Se_Buffer.G_Cur_Row);
         elsif G_Host_Doc_Mod /= 0 and then Se_Buffer.G_File_Modified = 0 then
            Se_Buffer.G_File_Modified := 1;
         end if;
      end if;
   end Sync_Back_Host_Workspace;

   procedure Plugin_Init_Registry is
   begin
      if G_Registry_Initialized then
         return;
      end if;
      G_Registry_Initialized := True;

      for I in 0 .. PLUGIN_MAX_SLOTS - 1 loop
         G_Slots (I).Active := False;
         G_Slots (I).Is_Builtin := False;
         G_Slots (I).Dl_Handle := System.Null_Address;
         G_Slots (I).Desc := null;
         G_Slots (I).So_Path_Len := 0;
         G_Slots (I).Name_Len := 0;
         G_Slots (I).Capabilities := 0;
      end loop;
   end Plugin_Init_Registry;

   function Plugin_Load_So_Into_Slot
     (Slot : Natural; Path : String) return Integer
   is
      H        : System.Address;
      Sym_Addr : System.Address;
      Desc     : Se_Plugin_Desc_Ptr;
      Dum      : Interfaces.C.int;
      pragma Unreferenced (Dum);
      C_Path   : constant String := Path & Character'Val (0);
      C_Sym    : constant String :=
        "se_plugin_get_descriptor" & Character'Val (0);
      P_Name   : String (1 .. 16);
      P_Nlen   : Natural := 0;
   begin
      Ensure_Initialized;
      if Slot >= PLUGIN_MAX_SLOTS or else Path'Length = 0 then
         return -1;
      end if;

      if not Se_Hal.Hal_Storage_File_Exists (Path) then
         return -1;
      end if;

      H := dlopen (C_Path (C_Path'First)'Address, RTLD_NOW);
      if H = System.Null_Address then
         return -1;
      end if;

      Sym_Addr := dlsym (H, C_Sym (C_Sym'First)'Address);
      if Sym_Addr = System.Null_Address then
         Dum := dlclose (H);
         return -1;
      end if;

      declare
         function To_Get_Desc_Fn is new Ada.Unchecked_Conversion
           (System.Address, Get_Desc_Fn);
         Fn : constant Get_Desc_Fn := To_Get_Desc_Fn (Sym_Addr);
      begin
         Desc := Fn.all;
      end;

      if Desc = null
        or else Desc.Magic /= SE_PLUGIN_MAGIC
        or else Desc.Abi_Version /= SE_PLUGIN_ABI_VERSION
        or else Desc.Execute = null
      then
         Dum := dlclose (H);
         return -1;
      end if;

      if G_Slots (Slot).Active
        and then G_Slots (Slot).Dl_Handle /= System.Null_Address
      then
         Dum := dlclose (G_Slots (Slot).Dl_Handle);
         G_Slots (Slot).Dl_Handle := System.Null_Address;
      end if;

      declare
         Raw_Name : constant String :=
           C_Str_To_Ada (Desc.Name (0)'Address, 16);
      begin
         P_Nlen := Raw_Name'Length;
         if P_Nlen > 0 then
            P_Name (1 .. P_Nlen) := Raw_Name;
         end if;
      end;

      G_Slots (Slot).Active := True;
      G_Slots (Slot).Is_Builtin := False;
      G_Slots (Slot).Dl_Handle := H;
      G_Slots (Slot).Desc := Desc;
      G_Slots (Slot).So_Path_Len := Natural'Min (Path'Length, 256);
      G_Slots (Slot).So_Path (1 .. G_Slots (Slot).So_Path_Len) :=
        Path (Path'First .. Path'First + G_Slots (Slot).So_Path_Len - 1);
      G_Slots (Slot).Name_Len := Natural'Min (P_Nlen, 16);
      if G_Slots (Slot).Name_Len > 0 then
         G_Slots (Slot).Name (1 .. G_Slots (Slot).Name_Len) :=
           P_Name (1 .. G_Slots (Slot).Name_Len);
      end if;
      G_Slots (Slot).Version (1 .. 2) := "--";
      G_Slots (Slot).Version_Len := 2;
      declare
         C_VSym   : constant Interfaces.C.char_array :=
           Interfaces.C.To_C ("se_plugin_get_version");
         VSym     : System.Address;
         function To_Get_Ver_Fn is new Ada.Unchecked_Conversion
           (System.Address, Get_Ver_Fn);
      begin
         VSym := dlsym (H, C_VSym (C_VSym'First)'Address);
         if VSym /= System.Null_Address then
            declare
               VFn   : constant Get_Ver_Fn := To_Get_Ver_Fn (VSym);
               VAddr : constant System.Address := VFn.all;
            begin
               if VAddr /= System.Null_Address then
                  declare
                     Raw_V : constant String := C_Str_To_Ada (VAddr, 16);
                     VLen  : constant Natural :=
                       Natural'Min (Raw_V'Length, 16);
                  begin
                     if VLen > 0 then
                        G_Slots (Slot).Version (1 .. VLen) :=
                          Raw_V (Raw_V'First .. Raw_V'First + VLen - 1);
                        G_Slots (Slot).Version_Len := VLen;
                     end if;
                  end;
               end if;
            end;
         end if;
      end;
      G_Slots (Slot).Capabilities := Desc.Capabilities;

      if Ada.Directories.Exists (Path) then
         G_Slots (Slot).File_Size := Natural (Ada.Directories.Size (Path));
      else
         G_Slots (Slot).File_Size := 0;
      end if;

      return Slot;
   end Plugin_Load_So_Into_Slot;

   function Plugin_Load_So (Path : String) return Integer is
   begin
      Ensure_Initialized;
      if Path'Length = 0 then
         return -1;
      end if;
      for I in 0 .. PLUGIN_MAX_SLOTS - 1 loop
         if not G_Slots (I).Active then
            return Plugin_Load_So_Into_Slot (I, Path);
         end if;
      end loop;
      return -1;
   end Plugin_Load_So;

   procedure Plugin_Unload_Slot (Slot : Natural) is
      Dum : Interfaces.C.int;
      pragma Unreferenced (Dum);
   begin
      Ensure_Initialized;
      if Slot < PLUGIN_MAX_SLOTS and then G_Slots (Slot).Active then
         if G_Slots (Slot).Dl_Handle /= System.Null_Address then
            Dum := dlclose (G_Slots (Slot).Dl_Handle);
            G_Slots (Slot).Dl_Handle := System.Null_Address;
         end if;
         G_Slots (Slot).Active := False;
         G_Slots (Slot).Is_Builtin := False;
         G_Slots (Slot).Desc := null;
         G_Slots (Slot).So_Path_Len := 0;
         G_Slots (Slot).Name_Len := 0;
         G_Slots (Slot).Capabilities := 0;
         G_Slots (Slot).File_Size := 0;
      end if;
   end Plugin_Unload_Slot;

   procedure Plugin_Cleanup is
   begin
      for I in 0 .. PLUGIN_MAX_SLOTS - 1 loop
         Plugin_Unload_Slot (I);
      end loop;
   end Plugin_Cleanup;

   procedure Plugin_Autoload_Mgr is
      Cfg_File : Ada.Text_IO.File_Type;
      Has_Cfg  : Boolean := False;
      Dum      : Integer;
      pragma Unreferenced (Dum);
   begin
      Ensure_Initialized;
      if Se_Hal.Hal_Storage_File_Exists ("plugins/PLUGIN.CFG") then
         Ada.Text_IO.Open
           (Cfg_File, Ada.Text_IO.In_File, "plugins/PLUGIN.CFG");
         Has_Cfg := True;
      elsif Se_Hal.Hal_Storage_File_Exists ("PLUGIN.CFG") then
         Ada.Text_IO.Open
           (Cfg_File, Ada.Text_IO.In_File, "PLUGIN.CFG");
         Has_Cfg := True;
      end if;

      if not Has_Cfg then
         return;
      end if;

      while not Ada.Text_IO.End_Of_File (Cfg_File) loop
            declare
               Raw_Line : constant String := Ada.Text_IO.Get_Line (Cfg_File);
               Line     : constant String := Trim (Raw_Line, Ada.Strings.Both);
            begin
               if Line'Length = 0 or else Line (Line'First) = '#'
                 or else Line (Line'First) = ';'
               then
                  null;
               elsif Line'Length >= 12
                 and then Line (Line'First .. Line'First + 11) = "SEARCH_PATH="
               then
                  declare
                     Val : constant String :=
                       Trim (Line (Line'First + 12 .. Line'Last),
                             Ada.Strings.Both);
                  begin
                     if Val = "default" or else Val'Length = 0 then
                        G_Plugin_Search_Path (1 .. 19) := "plugins:./plugins:.";
                        G_Plugin_Search_Path_Len := 19;
                     else
                        G_Plugin_Search_Path_Len :=
                          Natural'Min (Val'Length, G_Plugin_Search_Path'Length);
                        G_Plugin_Search_Path (1 .. G_Plugin_Search_Path_Len) :=
                          Val (Val'First ..
                               Val'First + G_Plugin_Search_Path_Len - 1);
                     end if;
                  end;
               elsif Line'Length >= 11
                 and then Line (Line'First .. Line'First + 10) = "AUTO_PROBE="
               then
                  declare
                     Val : constant String :=
                       Trim (Line (Line'First + 11 .. Line'Last),
                             Ada.Strings.Both);
                  begin
                     G_Plugin_Auto_Probe :=
                       (Val'Length > 0 and then
                        (Val (Val'First) = '1' or else
                         Val (Val'First) = 'y' or else
                         Val (Val'First) = 'Y'));
                  end;
               elsif Line'Length >= 6
                 and then Line (Line'First .. Line'First + 3) = "SLOT"
                 and then Line (Line'First + 4) in '0' .. '9'
               then
                  declare
                     Slot_Idx  : Natural :=
                       Character'Pos (Line (Line'First + 4)) -
                       Character'Pos ('0');
                     Val_Start : Natural := 0;
                     Probe_Buf : String (1 .. 256) := (others => ' ');
                     Probe_Len : Natural := 0;
                  begin
                     if Line (Line'First + 5) = '=' then
                        Val_Start := Line'First + 6;
                     elsif Line'Length >= 7
                       and then Line (Line'First + 5) in '0' .. '9'
                       and then Line (Line'First + 6) = '='
                     then
                        Slot_Idx := Slot_Idx * 10 +
                          (Character'Pos (Line (Line'First + 5)) -
                           Character'Pos ('0'));
                        Val_Start := Line'First + 7;
                     end if;
                     if Val_Start > 0 and then Slot_Idx < PLUGIN_MAX_SLOTS then
                        declare
                           Raw_Val : constant String :=
                             Line (Val_Start .. Line'Last);
                           Comma_Pos : Natural :=
                             Ada.Strings.Fixed.Index (Raw_Val, ",");
                           Cut_End : constant Natural :=
                             (if Comma_Pos > 0 then Comma_Pos - 1
                              else Raw_Val'Last);
                           Val : constant String :=
                             Trim (Raw_Val (Raw_Val'First .. Cut_End),
                                   Ada.Strings.Both);
                        begin
                           if Val'Length > 0 then
                              if Resolve_So_Path (Val, Probe_Buf, Probe_Len)
                              then
                                 Dum := Plugin_Load_So_Into_Slot
                                   (Slot_Idx, Probe_Buf (1 .. Probe_Len));
                              end if;
                           end if;
                        end;
                     end if;
                  end;
               end if;
            end;
         end loop;
         Ada.Text_IO.Close (Cfg_File);

      if G_Plugin_Auto_Probe then
         declare
            Probe_Buf : String (1 .. 256) := (others => ' ');
            Probe_Len : Natural := 0;
         begin
            if not G_Slots (0).Active and then
               Resolve_So_Path ("wordcnt.so", Probe_Buf, Probe_Len)
            then
               Dum := Plugin_Load_So_Into_Slot
                 (0, Probe_Buf (1 .. Probe_Len));
            end if;

            if not G_Slots (1).Active and then
               Resolve_So_Path ("rot13.so", Probe_Buf, Probe_Len)
            then
               Dum := Plugin_Load_So_Into_Slot
                 (1, Probe_Buf (1 .. Probe_Len));
            end if;

            if not G_Slots (2).Active and then
               Resolve_So_Path ("beautify.so", Probe_Buf, Probe_Len)
            then
               Dum := Plugin_Load_So_Into_Slot
                 (2, Probe_Buf (1 .. Probe_Len));
            end if;

            if not G_Slots (3).Active and then
               Resolve_So_Path ("markdown.so", Probe_Buf, Probe_Len)
            then
               Dum := Plugin_Load_So_Into_Slot
                 (3, Probe_Buf (1 .. Probe_Len));
            end if;
         end;
      end if;
   end Plugin_Autoload_Mgr;

   function Plugin_Exec_Slot
     (Slot : Natural; Action : Natural) return Integer
   is
      Res       : Interfaces.C.int := 0;
      Slot_Desc : Se_Plugin_Desc_Ptr;
   begin
      Ensure_Initialized;
      if Slot >= PLUGIN_MAX_SLOTS
        or else not G_Slots (Slot).Active
        or else G_Slots (Slot).Desc = null
      then
         return -1;
      end if;

      Slot_Desc := G_Slots (Slot).Desc;
      Sync_Host_Workspace;

      if Action = 0 then
         if Slot_Desc.Execute /= null then
            Res := Slot_Desc.Execute (G_Host_Api'Address, System.Null_Address);
         end if;
      elsif Action = 1 then
         if Slot_Desc.About /= null then
            Res := Slot_Desc.About (G_Host_Api'Address, System.Null_Address);
         else
            declare
               N : constant String :=
                 C_Str_To_Ada (Slot_Desc.Name (0)'Address, 16);
               D : constant String :=
                 C_Str_To_Ada (Slot_Desc.Description (0)'Address, 48);
            begin
               Se_Ui_Modal.Modal_Alert
                 ("About " & N, D, "Native Linux Dynamic Shared Object");
            end;
         end if;
      elsif Action = 2 then
         if Slot_Desc.Config /= null then
            Res := Slot_Desc.Config (G_Host_Api'Address, System.Null_Address);
         else
            Se_Ui_Modal.Modal_Alert
              ("Configuration",
               "This plugin has no configurable settings.",
               "Default parameters are active.");
         end if;
      end if;

      Sync_Back_Host_Workspace (Slot, Res);

      if Res = SE_PLUGIN_DOC_MOD or else Res = SE_PLUGIN_LINE_MOD then
         Se_Ui_Render.Clear_Screen;
         Se_Ui_Render.Render_All_Lines;
      end if;

      return Integer (Res);
   end Plugin_Exec_Slot;

   procedure Show_Plugin_Palette is
      Active_Indices : array (0 .. PLUGIN_MAX_SLOTS - 1) of Natural;
      Num_Items      : Natural := 0;
      Max_Vis        : Natural;
      Vis_Rows       : Natural;
      Scroll_Top     : Natural := 0;
      Active_Rows    : Natural;
      Active_Cols    : Natural;
      Top, Left      : Natural;
      Width          : constant := 50;
      Height         : Natural;
      Prev_Splash    : constant Natural := Se_Ui_Render.Get_Is_Splash_Screen;
      Selected       : Natural := 0;
      K              : Natural;
      Res            : Integer;
      Target_Slot    : Natural;
   begin
      Ensure_Initialized;
      for I in 0 .. PLUGIN_MAX_SLOTS - 1 loop
         if G_Slots (I).Active and then G_Slots (I).Desc /= null then
            Active_Indices (Num_Items) := I;
            Num_Items := Num_Items + 1;
         end if;
      end loop;

      if Num_Items = 0 then
         Se_Ui_Modal.Modal_Alert
           ("Plugin Palette", "No plugins are currently loaded.",
            "Use Ctrl+Z to load dynamic plugins.");
         return;
      end if;

      Se_Ui_Render.Set_Is_Splash_Screen (1);
      Se_Hal.Hal_Console_Get_Size (Active_Rows, Active_Cols);
      Max_Vis := (if Active_Rows >= 32 then PLUGIN_MAX_SLOTS else 8);
      Vis_Rows := Natural'Min (Num_Items, Max_Vis);
      Height := Vis_Rows + 6;
      if Active_Rows - 1 > Height then
         Top := ((Active_Rows - 1 - Height) / 2) + 1;
      else
         Top := 1;
      end if;
      if Active_Cols > Width then
         Left := ((Active_Cols - Width) / 2) + 1;
      else
         Left := 1;
      end if;

      Se_Hal.Hal_Console_Set_Cursor_Vis (0);

      loop
         if Selected < Scroll_Top then
            Scroll_Top := Selected;
         elsif Selected >= Scroll_Top + Vis_Rows then
            Scroll_Top := Selected - Vis_Rows + 1;
         end if;

         declare
            Title : constant String :=
              (if Prev_Splash /= 0
               then "          All Available Installed Plugins       "
               else "        Plugins for Editor (Run Plugin)         ");
         begin
            Se_Ui_Modal.Modal_Draw_Frame (Top, Left, Width, Height, Title);

            for Row in 0 .. Vis_Rows - 1 loop
               declare
                  Item_Idx : constant Natural := Scroll_Top + Row;
                  Slot_Idx : constant Natural := Active_Indices (Item_Idx);
                  Marker   : constant Character :=
                    (if Item_Idx = Selected then '>' else ' ');
                  N_Str    : constant String :=
                    C_Str_To_Ada (G_Slots (Slot_Idx).Desc.Name (0)'Address, 16);
                  D_Str    : constant String :=
                    C_Str_To_Ada
                      (G_Slots (Slot_Idx).Desc.Description (0)'Address, 48);
                  P_Name   : String (1 .. 12) := (others => ' ');
                  P_Desc   : String (1 .. 30) := (others => ' ');
                  D_Tens   : constant Character :=
                    Character'Val (Character'Pos ('0') + (Slot_Idx / 10));
                  D_Ones   : constant Character :=
                    Character'Val (Character'Pos ('0') + (Slot_Idx mod 10));
                  N_Len    : constant Natural :=
                    Natural'Min (N_Str'Length, 12);
                  D_Len    : constant Natural :=
                    Natural'Min (D_Str'Length, 30);
                  Line_Buf : String (1 .. 48);
               begin
                  if N_Len > 0 then
                     P_Name (1 .. N_Len) :=
                       N_Str (N_Str'First .. N_Str'First + N_Len - 1);
                  end if;
                  if D_Len > 0 then
                     P_Desc (1 .. D_Len) :=
                       D_Str (D_Str'First .. D_Str'First + D_Len - 1);
                  end if;

                  Line_Buf (1) := Marker;
                  Line_Buf (2) := '[';
                  Line_Buf (3) := D_Tens;
                  Line_Buf (4) := D_Ones;
                  Line_Buf (5 .. 6) := "] ";
                  Line_Buf (7 .. 18) := P_Name;
                  Line_Buf (19 .. 48) := P_Desc;

                  Se_Ui_Modal.Modal_Draw_Row_Left
                    (Top + 3 + Row, Left, Width, Line_Buf);
               end;
            end loop;

            Se_Ui_Modal.Modal_Draw_Horiz_Border
              (Top + 3 + Vis_Rows, Left, Width);
            Se_Ui_Modal.Modal_Draw_Row_Centered
              (Top + 4 + Vis_Rows, Left, Width,
               " [Up]   [Down]=Select  [Enter]=Exec  [ESC]=Exit ");
            Se_Hal.Hal_Console_Flush;

            loop
               K := Se_Hal.Hal_Keyboard_Get_Key;
               exit when K /= 0;
               delay 0.01;
            end loop;

            if K = Se_Config.KEY_ESC
              or else K = Se_Config.KEY_CTRL_P
              or else K = Character'Pos ('q')
              or else K = Character'Pos ('Q')
            then
               Se_Ui_Render.Set_Is_Splash_Screen (Prev_Splash);
               if Prev_Splash = 0 then
                  Se_Hal.Hal_Console_Set_Cursor_Vis (1);
                  Se_Ui_Render.Render_All_Lines;
               end if;
               return;
            end if;

            if K in Character'Pos ('0') .. Character'Pos ('9') then
               Target_Slot := K - Character'Pos ('0');
               for I in 0 .. Num_Items - 1 loop
                  if Active_Indices (I) = Target_Slot then
                     Selected := I;
                     K := Se_Config.KEY_ENTER;
                     exit;
                  end if;
               end loop;
            end if;

            if K = Se_Config.KEY_ENTER or else K = 10 or else K = 13 then
               declare
                  Exec_Slot : constant Natural := Active_Indices (Selected);
               begin
                  loop
                     exit when Se_Hal.Hal_Keyboard_Check_Key = 0;
                     declare
                        Discard : constant Natural :=
                          Se_Hal.Hal_Keyboard_Get_Key;
                        pragma Unreferenced (Discard);
                     begin
                        null;
                     end;
                  end loop;

                  Se_Ui_Render.Set_Is_Splash_Screen (Prev_Splash);
                  Res := Plugin_Exec_Slot (Exec_Slot, 0);
                  if Res = Se_Config.KEY_CTRL_Q or else Res = 17 then
                     if Se_Ui_Modal.Modal_Confirm_Save_Changes /=
                        Se_Ui_Modal.MODAL_RES_CANCEL
                     then
                        Se_Ui_Render.Set_Exit_Flag (1);
                     end if;
                  end if;
                  Se_Hal.Hal_Console_Clear;
                  if Prev_Splash = 0 then
                     Se_Hal.Hal_Console_Set_Cursor_Vis (1);
                     Se_Ui_Render.Render_All_Lines;
                  end if;
                  return;
               end;
            end if;

            if K = Se_Config.KEY_UP then
               if Selected = 0 then
                  Selected := Num_Items - 1;
               else
                  Selected := Selected - 1;
               end if;
            elsif K = Se_Config.KEY_DOWN
              or else K = Se_Config.KEY_TAB
            then
               Selected := (Selected + 1) mod Num_Items;
            end if;
         end;
      end loop;
   end Show_Plugin_Palette;

   function Pad_Right (S : String; W : Natural) return String is
      Res : String (1 .. W) := (others => ' ');
      Len : constant Natural := Natural'Min (S'Length, W);
   begin
      if Len > 0 then
         Res (1 .. Len) := S (S'First .. S'First + Len - 1);
      end if;
      return Res;
   end Pad_Right;

   procedure Plugin_Manager_Ui is
      Prev_Splash : constant Natural := Se_Ui_Render.Get_Is_Splash_Screen;
      Selected    : Natural := 0;
      Scroll_Top  : Natural := 0;
      Vis_Rows    : Natural := 8;
      Active_Rows : Natural;
      Active_Cols : Natural;
      K           : Natural;
      Dum         : Integer;
      pragma Unreferenced (Dum);
      T_Lines     : Se_Ui_Render.Text_Block_Array (1 .. 24) :=
        (others => (others => ' '));
      T_Lens      : Se_Ui_Render.Text_Block_Lens (1 .. 24) := (others => 0);
   begin
      Ensure_Initialized;
      Se_Ui_Render.Set_Is_Splash_Screen (1);
      Se_Hal.Hal_Console_Set_Cursor_Vis (0);

      loop
         Se_Hal.Hal_Console_Get_Size (Active_Rows, Active_Cols);
         if Active_Rows >= 32 then
            Vis_Rows := PLUGIN_MAX_SLOTS;
         else
            Vis_Rows := 8;
         end if;
         if Vis_Rows >= PLUGIN_MAX_SLOTS then
            Scroll_Top := 0;
         elsif Selected < Scroll_Top then
            Scroll_Top := Selected;
         elsif Selected >= Scroll_Top + Vis_Rows then
            Scroll_Top := Selected - Vis_Rows + 1;
         end if;

         declare
            S : constant String :=
              "              SE - Plugin Manager " &
              "(64-Bit Dynamic Shared Objects)";
         begin
            T_Lines (1) (1 .. S'Length) := S;
            T_Lens (1) := S'Length;
         end;
         T_Lens (2) := 0;

         declare
            Active_Count : Natural := 0;
         begin
            for I in 0 .. PLUGIN_MAX_SLOTS - 1 loop
               if G_Slots (I).Active then
                  Active_Count := Active_Count + 1;
               end if;
            end loop;
            declare
               Act_Str : constant String :=
                 Trim (Natural'Image (Active_Count), Ada.Strings.Both);
               Sp : constant String :=
                 Pad_Right
                   (G_Plugin_Search_Path (1 .. G_Plugin_Search_Path_Len), 32);
               Row3 : constant String :=
                 "   Search: [" & Sp & "]               Loaded: [" &
                 Act_Str & "/16]";
            begin
               T_Lines (3) (1 .. Row3'Length) := Row3;
               T_Lens (3) := Row3'Length;
            end;
         end;
         T_Lens (4) := 0;

         declare
            Hdr : constant String :=
              "  Slot  Plugin Name  Ver    Type Size    Exec Mode  " &
              "Capabilities  Status  ";
            Div : constant String :=
              "  -----+------------+------+----+-------+----------+" &
              "-------------+--------";
         begin
            T_Lines (5) (1 .. Hdr'Length) := Hdr;
            T_Lens (5) := Hdr'Length;
            T_Lines (6) (1 .. Div'Length) := Div;
            T_Lens (6) := Div'Length;
         end;

         for Row in 0 .. Vis_Rows - 1 loop
            declare
               I         : constant Natural := Scroll_Top + Row;
               Marker    : constant Character :=
                 (if I = Selected then '>' else ' ');
               D_Tens    : constant Character :=
                 Character'Val (Character'Pos ('0') + (I / 10));
               D_Ones    : constant Character :=
                 Character'Val (Character'Pos ('0') + (I mod 10));
               Ver_S     : constant String :=
                 (if G_Slots (I).Version_Len > 0 then
                    G_Slots (I).Version (1 .. G_Slots (I).Version_Len)
                  else "--");
               Row_Str   : constant String :=
                 (if G_Slots (I).Active then
                    "  " & Marker & "[" & D_Tens & D_Ones & "] " &
                    Pad_Right
                      (G_Slots (I).Name (1 .. G_Slots (I).Name_Len), 12) &
                    " " &
                    Pad_Right (Ver_S, 6) &
                    " " &
                    Pad_Right
                      ((if G_Slots (I).Is_Builtin then "BLTN"
                        else "SO"), 4) &
                    " " &
                    Pad_Right
                      ((if G_Slots (I).File_Size > 0 then
                          Trim (Natural'Image (G_Slots (I).File_Size),
                                Ada.Strings.Both) & "B"
                        else "--"), 7) &
                    " " &
                    Pad_Right
                      ((if G_Slots (I).Is_Builtin then "BUILTIN"
                        else "SHARED LIB"), 10) &
                    " " &
                    Pad_Right
                      ((if (G_Slots (I).Capabilities and 16#0004#) /= 0 and then
                           (G_Slots (I).Capabilities and 16#0008#) /= 0 then
                          "Doc, Modal"
                        elsif (G_Slots (I).Capabilities and 16#0004#) /= 0 then
                          "Doc Mutate"
                        elsif (G_Slots (I).Capabilities and 16#0008#) /= 0 then
                          "Modal UI"
                        elsif (G_Slots (I).Capabilities and 16#0001#) /= 0 then
                          "Filter"
                        elsif (G_Slots (I).Capabilities and 16#0002#) /= 0 then
                          "Read Only"
                        else "Standard"), 13) &
                    " [Ready] "
                  else
                    "  " & Marker & "[" & D_Tens & D_Ones & "] " &
                    Pad_Right ("(empty slot)", 12) & " " &
                    Pad_Right ("--", 6) & " " &
                    Pad_Right ("--", 4) & " " &
                    Pad_Right ("--", 7) & " " &
                    Pad_Right ("--", 10) & " " &
                    Pad_Right ("--", 13) & " [Free]  ");
            begin
               T_Lines (7 + Row) (1 .. Row_Str'Length) := Row_Str;
               T_Lens (7 + Row) := Row_Str'Length;
            end;
         end loop;

         T_Lens (7 + Vis_Rows) := 0;

         declare
            Foot : constant String :=
              " [Up/Dn]=Sel   [L]=Load   [U]=Unload   [P]=Path   " &
              "[S]=Save Config   [Q]=Exit";
         begin
            T_Lines (8 + Vis_Rows) (1 .. Foot'Length) := Foot;
            T_Lens (8 + Vis_Rows) := Foot'Length;
         end;

         Se_Ui_Render.Render_Centered_Block (T_Lines, T_Lens, 8 + Vis_Rows, 75);
         Se_Hal.Hal_Console_Flush;

         loop
            K := Se_Hal.Hal_Keyboard_Get_Key;
            exit when K /= 0;
            delay 0.01;
         end loop;

         if K = Se_Config.KEY_ESC
           or else K = Character'Pos ('q')
           or else K = Character'Pos ('Q')
         then
            exit;
         end if;

         if K = Se_Config.KEY_UP then
            if Selected = 0 then
               Selected := PLUGIN_MAX_SLOTS - 1;
            else
               Selected := Selected - 1;
            end if;
         elsif K = Se_Config.KEY_DOWN or else K = Se_Config.KEY_TAB then
            Selected := (Selected + 1) mod PLUGIN_MAX_SLOTS;
         elsif K in Character'Pos ('0') .. Character'Pos ('9') then
            Selected := K - Character'Pos ('0');
         elsif K = Character'Pos ('p') or else K = Character'Pos ('P') then
            declare
               Sp_Buf : String (1 .. 128) := (others => ' ');
               Sp_Len : Natural := Natural'Min (G_Plugin_Search_Path_Len, 128);
               K_Res  : Natural;
            begin
               if Sp_Len > 0 then
                  Sp_Buf (1 .. Sp_Len) :=
                    G_Plugin_Search_Path (1 .. Sp_Len);
               end if;
               K_Res :=
                 Se_Ui_Modal.Modal_Prompt_Text
                   ("Plugin Search Path", "Path (colon-separated):",
                    Sp_Buf, Sp_Len);
               if K_Res = Se_Config.KEY_ENTER and then Sp_Len > 0 then
                  G_Plugin_Search_Path_Len :=
                    Natural'Min (Sp_Len, G_Plugin_Search_Path'Length);
                  G_Plugin_Search_Path (1 .. G_Plugin_Search_Path_Len) :=
                    Sp_Buf (1 .. G_Plugin_Search_Path_Len);
               end if;
            end;
         elsif K = Character'Pos ('s') or else K = Character'Pos ('S') then
            if Save_Plugin_Cfg then
               Se_Ui_Modal.Modal_Alert
                 ("Save Plugin Configuration",
                  "[Saved to PLUGIN.CFG]",
                  "Press any key to continue");
            else
               Se_Ui_Modal.Modal_Alert
                 ("Save Failed",
                  "Could not write to PLUGIN.CFG",
                  "Press any key to continue");
            end if;
         elsif K = Character'Pos ('u') or else K = Character'Pos ('U') then
            if G_Slots (Selected).Is_Builtin then
               Se_Ui_Modal.Modal_Alert
                 ("Protected Slot",
                  "Built-in plugins cannot be unloaded.", "");
            else
               Plugin_Unload_Slot (Selected);
            end if;
         elsif K = Character'Pos ('l') or else K = Character'Pos ('L') then
            declare
               Target : constant String :=
                 Se_Ui_Browser.Ui_Browser_Load_Plugin_Dialog;
               Probe_Buf : String (1 .. 256) := (others => ' ');
               Probe_Len : Natural := 0;
            begin
               if Target'Length > 0 then
                  if Resolve_So_Path (Target, Probe_Buf, Probe_Len) then
                     if Plugin_Load_So_Into_Slot
                          (Selected, Probe_Buf (1 .. Probe_Len)) < 0
                     then
                        Se_Ui_Modal.Modal_Alert
                          ("Load Failed",
                           "Could not load shared object.",
                           "Invalid plugin or symbol missing.");
                     end if;
                  elsif Plugin_Load_So_Into_Slot (Selected, Target) < 0 then
                     Se_Ui_Modal.Modal_Alert
                       ("Load Failed",
                        "Could not load shared object.",
                        "Invalid plugin or file not found.");
                  end if;
               end if;
            end;
         elsif K = Character'Pos ('a') or else K = Character'Pos ('A') then
            if G_Slots (Selected).Active then
               Dum := Plugin_Exec_Slot (Selected, 1);
            end if;
         elsif K = Se_Config.KEY_ENTER or else K = 10 or else K = 13 then
            if G_Slots (Selected).Active then
               Se_Ui_Render.Set_Is_Splash_Screen (Prev_Splash);
               Dum := Plugin_Exec_Slot (Selected, 0);
               exit;
            else
               declare
                  Target : constant String :=
                    Se_Ui_Browser.Ui_Browser_Load_Plugin_Dialog;
                  Probe_Buf : String (1 .. 256) := (others => ' ');
                  Probe_Len : Natural := 0;
               begin
                  if Target'Length > 0 then
                     if Resolve_So_Path (Target, Probe_Buf, Probe_Len) then
                        if Plugin_Load_So_Into_Slot
                             (Selected, Probe_Buf (1 .. Probe_Len)) < 0
                        then
                           Se_Ui_Modal.Modal_Alert
                             ("Load Failed",
                              "Could not load shared object.",
                              "Invalid plugin or symbol missing.");
                        end if;
                     elsif Plugin_Load_So_Into_Slot (Selected, Target) < 0 then
                        Se_Ui_Modal.Modal_Alert
                          ("Load Failed",
                           "Could not load shared object.",
                           "Invalid plugin or file not found.");
                     end if;
                  end if;
               end;
            end if;
         end if;
      end loop;

      Se_Ui_Render.Set_Is_Splash_Screen (Prev_Splash);
      if Prev_Splash = 0 then
         Se_Hal.Hal_Console_Set_Cursor_Vis (1);
         Se_Ui_Render.Clear_Screen;
         Se_Ui_Render.Render_All_Lines;
      end if;
   end Plugin_Manager_Ui;

end Se_Plugin_Mgr;
