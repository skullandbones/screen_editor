with Ada.Streams.Stream_IO;
with Ada.Directories;
with Se_Config;
with Se_Buffer;

package body Se_File_Io is

   use Ada.Streams.Stream_IO;

   function Clean_Path (Path : String) return String is
   begin
      if Path'Length >= 2 and then Path (Path'First + 1) = ':' then
         if Path'Length >= 3 and then (Path (Path'First + 2) = '/'
           or Path (Path'First + 2) = '\')
         then
            return Path (Path'First + 3 .. Path'Last);
         else
            return Path (Path'First + 2 .. Path'Last);
         end if;
      end if;
      return Path;
   end Clean_Path;

   function Resolve_Real_Path (Path : String) return String is
      C_Path : constant String := Clean_Path (Path);
   begin
      if Path'Length = 0 or else Ada.Directories.Exists (Path) then
         return Path;
      end if;
      if C_Path'Length > 0 and then Ada.Directories.Exists (C_Path) then
         return C_Path;
      end if;
      return Path;
   exception
      when others =>
         return Path;
   end Resolve_Real_Path;

   function Resolve_Save_Path (Path : String) return String is
      C_Path : constant String := Clean_Path (Path);
   begin
      if Path'Length = 0 then
         return Path;
      end if;
      if Path'Length >= 2 and then Path (Path'First + 1) = ':'
        and then not Ada.Directories.Exists (Path)
      then
         return C_Path;
      end if;
      return Path;
   exception
      when others =>
         return Path;
   end Resolve_Save_Path;

   function File_Load (Filename : String) return Integer is
      File      : Ada.Streams.Stream_IO.File_Type;
      Real_Path : constant String := Resolve_Real_Path (Filename);
      Byte_Val  : Character;
      Cur_Line  : String (1 .. Se_Config.MAX_INPUT_LINE_CHARS) :=
        (others => ' ');
      Cur_Len   : Natural := 0;
      Saw_CRLF  : Boolean := False;
      Saw_LF    : Boolean := False;
      Prev_CR   : Boolean := False;
      Line_Idx  : Natural := 0;
      Res       : Integer;
      pragma Unreferenced (Res);
   begin
      if Filename'Length = 0 then
         return -1;
      end if;

      if not Ada.Directories.Exists (Real_Path) then
         Se_Buffer.Buffer_Reset_Empty;
         Se_Buffer.Set_Current_Filename (Filename);
         Se_Buffer.G_File_Format := Se_Config.FMT_LINUX;
         return 0;
      end if;

      begin
         Open (File, In_File, Real_Path);
      exception
         when others =>
            Se_Buffer.Buffer_Reset_Empty;
            Se_Buffer.Set_Current_Filename (Filename);
            Se_Buffer.G_File_Format := Se_Config.FMT_LINUX;
            return 0;
      end;

      Se_Buffer.Buffer_Reset_Empty;
      Se_Buffer.Set_Current_Filename (Filename);
      Se_Buffer.G_Is_Loading_File := 1;

      while not End_Of_File (File) loop
         Character'Read (Stream (File), Byte_Val);
         if Character'Pos (Byte_Val) = 16#1A# then
            exit;
         end if;

         if Byte_Val = Character'Val (13) then
            Prev_CR := True;
            if Line_Idx = 0 then
               Se_Buffer.Set_Line_Str (0, Cur_Line (1 .. Cur_Len));
            else
               Res := Se_Buffer.Insert_Line_At
                 (Line_Idx, Cur_Line (1 .. Cur_Len));
            end if;
            Line_Idx := Line_Idx + 1;
            Cur_Len := 0;
         elsif Byte_Val = Character'Val (10) then
            if Prev_CR then
               Saw_CRLF := True;
               Prev_CR := False;
            else
               Saw_LF := True;
               if Line_Idx = 0 then
                  Se_Buffer.Set_Line_Str (0, Cur_Line (1 .. Cur_Len));
               else
                  Res := Se_Buffer.Insert_Line_At
                    (Line_Idx, Cur_Line (1 .. Cur_Len));
               end if;
               Line_Idx := Line_Idx + 1;
               Cur_Len := 0;
            end if;
         else
            Prev_CR := False;
            if Cur_Len < Se_Config.MAX_INPUT_LINE_CHARS then
               Cur_Len := Cur_Len + 1;
               Cur_Line (Cur_Len) := Byte_Val;
            end if;
         end if;
      end loop;

      Close (File);

      if Cur_Len > 0 or else Line_Idx = 0 then
         if Line_Idx = 0 then
            Se_Buffer.Set_Line_Str (0, Cur_Line (1 .. Cur_Len));
         else
            Res := Se_Buffer.Insert_Line_At
              (Line_Idx, Cur_Line (1 .. Cur_Len));
         end if;
      end if;

      if Saw_CRLF then
         Se_Buffer.G_File_Format := Se_Config.FMT_CPM;
      else
         Se_Buffer.G_File_Format := Se_Config.FMT_LINUX;
      end if;

      Se_Buffer.G_Is_Loading_File := 0;
      Se_Buffer.G_File_Modified := 0;
      Se_Buffer.G_Cur_Row := 0;
      Se_Buffer.G_Cur_Col := 0;
      Se_Buffer.G_View_Top_Row := 0;
      Se_Buffer.G_View_Left_Col := 0;
      Se_Buffer.G_Target_Vis_Col := 0;
      Se_Buffer.Unpack_Line (0);
      return 0;
   end File_Load;

   function File_Insert (Filename : String) return Integer is
      File      : Ada.Streams.Stream_IO.File_Type;
      Real_Path : constant String := Resolve_Real_Path (Filename);
      Byte_Val  : Character;
      Cur_Line  : String (1 .. Se_Config.MAX_INPUT_LINE_CHARS) :=
        (others => ' ');
      Cur_Len   : Natural := 0;
      Prev_CR   : Boolean := False;
      Ins_Count : Natural := 0;
      Base_Row  : constant Natural := Se_Buffer.G_Cur_Row;
      Res       : Integer;
      pragma Unreferenced (Res);
   begin
      if Filename'Length = 0 or else not Ada.Directories.Exists (Real_Path)
      then
         return -1;
      end if;

      begin
         Open (File, In_File, Real_Path);
      exception
         when others =>
            return -1;
      end;

      Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);

      while not End_Of_File (File) loop
         Character'Read (Stream (File), Byte_Val);
         if Character'Pos (Byte_Val) = 16#1A# then
            exit;
         end if;

         if Byte_Val = Character'Val (13) then
            Prev_CR := True;
            Res := Se_Buffer.Insert_Line_At
              (Base_Row + 1 + Ins_Count, Cur_Line (1 .. Cur_Len));
            Ins_Count := Ins_Count + 1;
            Cur_Len := 0;
         elsif Byte_Val = Character'Val (10) then
            if Prev_CR then
               Prev_CR := False;
            else
               Res := Se_Buffer.Insert_Line_At
                 (Base_Row + 1 + Ins_Count, Cur_Line (1 .. Cur_Len));
               Ins_Count := Ins_Count + 1;
               Cur_Len := 0;
            end if;
         else
            Prev_CR := False;
            if Cur_Len < Se_Config.MAX_INPUT_LINE_CHARS then
               Cur_Len := Cur_Len + 1;
               Cur_Line (Cur_Len) := Byte_Val;
            end if;
         end if;
      end loop;

      Close (File);

      if Cur_Len > 0 or else Ins_Count = 0 then
         Res := Se_Buffer.Insert_Line_At
           (Base_Row + 1 + Ins_Count, Cur_Line (1 .. Cur_Len));
      end if;

      Se_Buffer.G_File_Modified := 1;
      Se_Buffer.Unpack_Line (Se_Buffer.G_Cur_Row);
      return 0;
   end File_Insert;

   function File_Save (Filename : String; Format : Natural) return Integer is
      File        : Ada.Streams.Stream_IO.File_Type;
      Target_Path : constant String :=
        (if Filename'Length > 0 then Filename
         else Se_Buffer.Get_Current_Filename);
      Real_Path   : constant String := Resolve_Save_Path (Target_Path);
      Tot         : Natural;
      CRLF        : constant String :=
        Character'Val (13) & Character'Val (10);
      LF          : constant String := (1 => Character'Val (10));
   begin
      if Target_Path'Length = 0 then
         return -1;
      end if;

      Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);

      begin
         Create (File, Out_File, Real_Path);
      exception
         when others =>
            return -1;
      end;

      Tot := Se_Buffer.Get_Total_Lines;
      for R in 0 .. Tot - 1 loop
         declare
            Line : constant String := Se_Buffer.Get_Line_Str (R);
         begin
            String'Write (Stream (File), Line);
            if Format = Se_Config.FMT_CPM then
               String'Write (Stream (File), CRLF);
            else
               String'Write (Stream (File), LF);
            end if;
         end;
      end loop;

      Close (File);

      Se_Buffer.Set_Current_Filename (Target_Path);
      Se_Buffer.G_File_Format := Format;
      Se_Buffer.G_File_Modified := 0;
      return 0;
   end File_Save;

   function File_Save_Block
     (Filename  : String;
      Start_Row : Natural;
      End_Row   : Natural;
      Format    : Natural) return Integer
   is
      File      : Ada.Streams.Stream_IO.File_Type;
      Real_Path : constant String := Resolve_Save_Path (Filename);
      Tot       : Natural;
      L_End_Row : Natural := End_Row;
      CRLF      : constant String :=
        Character'Val (13) & Character'Val (10);
      LF        : constant String := (1 => Character'Val (10));
   begin
      if Filename'Length = 0 then
         return -1;
      end if;

      Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);
      Tot := Se_Buffer.Get_Total_Lines;
      if Tot > 0 then
         if L_End_Row >= Tot then
            L_End_Row := Tot - 1;
         end if;
      else
         L_End_Row := 0;
      end if;

      begin
         Create (File, Out_File, Real_Path);
      exception
         when others =>
            return -1;
      end;

      for R in Start_Row .. L_End_Row loop
         declare
            Line : constant String := Se_Buffer.Get_Line_Str (R);
         begin
            String'Write (Stream (File), Line);
            if Format = Se_Config.FMT_CPM then
               String'Write (Stream (File), CRLF);
            else
               String'Write (Stream (File), LF);
            end if;
         end;
      end loop;

      Close (File);
      return 0;
   end File_Save_Block;

end Se_File_Io;
