with Interfaces.C; use Interfaces.C;
with System;
with Ada.Directories;
with Ada.Characters.Handling;
with Ada.Strings.Fixed;

package body Se_Hal is

   use Ada.Characters.Handling;
   use Ada.Strings.Fixed;

   type tcflag_t is mod 2 ** 32;
   type cc_t is mod 256;
   type speed_t is mod 2 ** 32;

   type cc_array is array (0 .. 31) of cc_t;

   type Termios is record
      c_iflag  : tcflag_t;
      c_oflag  : tcflag_t;
      c_cflag  : tcflag_t;
      c_lflag  : tcflag_t;
      c_line   : cc_t;
      c_cc     : cc_array;
      c_ispeed : speed_t;
      c_ospeed : speed_t;
   end record;
   pragma Convention (C, Termios);

   type Winsize is record
      ws_row    : unsigned_short;
      ws_col    : unsigned_short;
      ws_xpixel : unsigned_short;
      ws_ypixel : unsigned_short;
   end record;
   pragma Convention (C, Winsize);

   type Pollfd is record
      fd      : int;
      events  : unsigned_short;
      revents : unsigned_short;
   end record;
   pragma Convention (C, Pollfd);

   function C_Tcgetattr (Fd : int; Termios_P : System.Address) return int;
   pragma Import (C, C_Tcgetattr, "tcgetattr");

   function C_Tcsetattr
     (Fd : int; Action : int; Termios_P : System.Address) return int;
   pragma Import (C, C_Tcsetattr, "tcsetattr");

   function C_Ioctl
     (Fd : int; Request : unsigned_long; Argp : System.Address) return int;
   pragma Import (C, C_Ioctl, "ioctl");

   function C_Poll (Fds : System.Address; Nfds : unsigned_long;
                    Timeout : int) return int;
   pragma Import (C, C_Poll, "poll");

   function C_Read
     (Fd : int; Buf : System.Address; Count : size_t) return ptrdiff_t;
   pragma Import (C, C_Read, "read");

   function C_Write
     (Fd : int; Buf : System.Address; Count : size_t) return ptrdiff_t;
   pragma Import (C, C_Write, "write");

   procedure Signal_Handler (Sig : int);
   pragma Convention (C, Signal_Handler);

   function C_Signal
     (Sig : int; Handler : System.Address) return System.Address;
   pragma Import (C, C_Signal, "signal");

   TIOCGWINSZ : constant unsigned_long := 16#5413#;
   POLLIN     : constant unsigned_short := 1;
   SIGWINCH   : constant int := 28;

   Orig_Termios    : Termios;
   Raw_Mode_Active : Boolean := False;

   Out_Buf     : String (1 .. 8192);
   Out_Buf_Len : Natural := 0;

   Key_Buf  : array (0 .. 511) of Se_Config.Byte;
   Key_Head : Natural := 0;
   Key_Tail : Natural := 0;

   procedure Signal_Handler (Sig : int) is
      pragma Unreferenced (Sig);
   begin
      G_Resize_Pending := True;
   end Signal_Handler;

   procedure Hal_Console_Flush is
      Written : ptrdiff_t;
   begin
      if Out_Buf_Len > 0 then
         Written := C_Write (1, Out_Buf (1)'Address, size_t (Out_Buf_Len));
         pragma Unreferenced (Written);
         Out_Buf_Len := 0;
      end if;
   end Hal_Console_Flush;

   procedure Hal_Console_Putc (C : Character) is
   begin
      if Out_Buf_Len >= Out_Buf'Last then
         Hal_Console_Flush;
      end if;
      Out_Buf_Len := Out_Buf_Len + 1;
      Out_Buf (Out_Buf_Len) := C;
   end Hal_Console_Putc;

   procedure Hal_Console_Puts (S : String) is
   begin
      for I in S'Range loop
         Hal_Console_Putc (S (I));
      end loop;
   end Hal_Console_Puts;

   procedure Hal_Console_Init is
      Raw : Termios;
      Res : int;
      Old : System.Address;
   begin
      if Raw_Mode_Active then
         return;
      end if;

      Res := C_Tcgetattr (0, Orig_Termios'Address);
      if Res /= 0 then
         return;
      end if;

      Raw := Orig_Termios;
      -- input flags: ~(IGNBRK | BRKINT | PARMRK | ISTRIP | INLCR |
      --                IGNCR | ICRNL | IXON)
      Raw.c_iflag := Raw.c_iflag and not 16#53B#;
      -- output flags: ~OPOST
      Raw.c_oflag := Raw.c_oflag and not 16#1#;
      -- local flags: ~(ECHO | ECHONL | ICANON | ISIG | IEXTEN)
      Raw.c_lflag := Raw.c_lflag and not 16#804B#;
      -- control flags: ~(CSIZE | PARENB) | CS8
      Raw.c_cflag := (Raw.c_cflag and not 16#130#) or 16#30#;

      Raw.c_cc (6) := 1;  -- VMIN = 1
      Raw.c_cc (5) := 0;  -- VTIME = 0

      Res := C_Tcsetattr (0, 0, Raw'Address);
      if Res = 0 then
         Raw_Mode_Active := True;
      end if;

      Old := C_Signal (SIGWINCH, Signal_Handler'Address);
      pragma Unreferenced (Old);

      -- Emit canonical TERM_INIT: reset attributes, show cursor, clear & home
      Hal_Console_Puts (Character'Val (27) & "[0m" &
                        Character'Val (27) & "[?25h" &
                        Character'Val (27) & "[2J" &
                        Character'Val (27) & "[H");
      Hal_Console_Flush;
   end Hal_Console_Init;

   procedure Hal_Console_Cleanup is
      Res : int;
   begin
      if Raw_Mode_Active then
         Hal_Console_Puts
           (Character'Val (27) & "[0m" &
            Character'Val (27) & "[?25h" &
            Character'Val (27) & "[2J" &
            Character'Val (27) & "[H" &
            Character'Val (13) & Character'Val (10) &
            "Exiting SE. Returned to OS prompt." &
            Character'Val (13) & Character'Val (10));
         Hal_Console_Flush;
         Res := C_Tcsetattr (0, 0, Orig_Termios'Address);
         pragma Unreferenced (Res);
         Raw_Mode_Active := False;
      end if;
   end Hal_Console_Cleanup;

   procedure Hal_Console_Clear is
   begin
      Hal_Console_Puts (Character'Val (27) & "[2J" &
                        Character'Val (27) & "[H");
   end Hal_Console_Clear;

   procedure Hal_Console_Clear_Eol is
   begin
      Hal_Console_Puts (Character'Val (27) & "[K");
   end Hal_Console_Clear_Eol;

   procedure Hal_Console_Locate (Row, Col : Positive) is
      R_Str : constant String :=
        Trim (Positive'Image (Row), Ada.Strings.Both);
      C_Str : constant String :=
        Trim (Positive'Image (Col), Ada.Strings.Both);
   begin
      Hal_Console_Puts (Character'Val (27) & "[" & R_Str & ";" & C_Str & "H");
   end Hal_Console_Locate;

   procedure Hal_Console_Set_Attr (Attr : Natural) is
   begin
      case Attr is
         when ATTR_INVERSE =>
            Hal_Console_Puts (Character'Val (27) & "[7m");
         when ATTR_DIM =>
            Hal_Console_Puts (Character'Val (27) & "[2m");
         when ATTR_BOLD =>
            Hal_Console_Puts (Character'Val (27) & "[1m");
         when others =>
            Hal_Console_Puts (Character'Val (27) & "[0m");
      end case;
   end Hal_Console_Set_Attr;

   procedure Hal_Console_Set_Cursor_Vis (Vis : Natural) is
   begin
      if Vis /= 0 then
         Hal_Console_Puts (Character'Val (27) & "[?25h");
      else
         Hal_Console_Puts (Character'Val (27) & "[?25l");
      end if;
   end Hal_Console_Set_Cursor_Vis;

   procedure Hal_Console_Get_Native_Size (Rows, Cols : out Natural) is
      Ws  : Winsize;
      Res : int;
      R, C : Natural;
   begin
      Rows := Se_Config.ROWS_24;
      Cols := Se_Config.COLS_80;
      Res := C_Ioctl (1, TIOCGWINSZ, Ws'Address);
      if Res = 0 and then Ws.ws_col >= 40 then
         C := Natural (Ws.ws_col);
         R := Natural (Ws.ws_row);
         if C > 240 then C := 240; end if;
         if R > 100 then R := 100;
         elsif R < 10 then R := Se_Config.ROWS_24; end if;
         Rows := R;
         Cols := C;
      end if;
   end Hal_Console_Get_Native_Size;

   procedure Hal_Console_Get_Size (Rows, Cols : out Natural) is
   begin
      if Se_Config.G_Config.Screen_Mode = Se_Config.MODE_80X24 then
         Rows := Se_Config.ROWS_24;
         Cols := Se_Config.COLS_80;
      elsif Se_Config.G_Config.Screen_Mode = Se_Config.MODE_120X40 then
         Rows := Se_Config.ROWS_40;
         Cols := Se_Config.COLS_120;
      else
         Hal_Console_Get_Native_Size (Rows, Cols);
      end if;
   end Hal_Console_Get_Size;

   function Fill_Raw_Buf (Timeout_Ms : Integer) return Integer is
      Pfd  : Pollfd;
      Ret  : int;
      Temp : array (0 .. 255) of Se_Config.Byte;
      N    : ptrdiff_t;
   begin
      if Key_Head < Key_Tail then
         return Key_Tail - Key_Head;
      end if;

      Pfd.fd      := 0;
      Pfd.events  := POLLIN;
      Pfd.revents := 0;

      Ret := C_Poll (Pfd'Address, 1, int (Timeout_Ms));
      if Ret <= 0 or (Pfd.revents and POLLIN) = 0 then
         return 0;
      end if;

      N := C_Read (0, Temp (0)'Address, Temp'Length);
      if N <= 0 then
         return 0;
      end if;

      for I in 0 .. Natural (N - 1) loop
         Key_Buf (I) := Temp (I);
      end loop;
      Key_Head := 0;
      Key_Tail := Natural (N);
      return Natural (N);
   end Fill_Raw_Buf;

   function Get_Raw_Byte (Timeout_Ms : Integer) return Integer is
   begin
      if Key_Head < Key_Tail then
         declare
            B : constant Integer := Integer (Key_Buf (Key_Head));
         begin
            Key_Head := Key_Head + 1;
            return B;
         end;
      end if;

      if Fill_Raw_Buf (Timeout_Ms) > 0 then
         if Key_Head < Key_Tail then
            declare
               B : constant Integer := Integer (Key_Buf (Key_Head));
            begin
               Key_Head := Key_Head + 1;
               return B;
            end;
         end if;
      end if;
      return -1;
   end Get_Raw_Byte;

   procedure Unget_Raw_Byte (B : Integer) is
   begin
      if B < 0 then
         return;
      end if;

      if Key_Head > 0 then
         Key_Head := Key_Head - 1;
         Key_Buf (Key_Head) := Se_Config.Byte (B mod 256);
      elsif Key_Tail < Key_Buf'Length then
         for I in reverse 1 .. Key_Tail loop
            Key_Buf (I) := Key_Buf (I - 1);
         end loop;
         Key_Buf (0) := Se_Config.Byte (B mod 256);
         Key_Tail := Key_Tail + 1;
      end if;
   end Unget_Raw_Byte;

   procedure Drain_Csi_Sequence is
      B : Integer;
   begin
      for I in 1 .. 32 loop
         B := Get_Raw_Byte (25);
         if B < 0 then
            exit;
         end if;
         if B = 16#1B# then
            Unget_Raw_Byte (B);
            exit;
         end if;
         if B >= 16#40# and B <= 16#7E# then
            exit;
         end if;
      end loop;
   end Drain_Csi_Sequence;

   function Hal_Keyboard_Get_Key return Natural is
      B0, B1, B2       : Integer;
      Prefix, Modifier : Natural;
      In_Modifier      : Boolean;
      C                : Natural;
   begin
      Hal_Console_Flush;
      B0 := Get_Raw_Byte (50);
      if B0 < 0 then
         return 0;
      end if;

      C := Natural (B0);
      if C = Se_Config.KEY_BS_ALT then
         return Se_Config.KEY_BS;
      elsif C = 10 then
         return Se_Config.KEY_ENTER;
      elsif C /= Se_Config.KEY_ESC then
         return C;
      end if;

      B1 := Get_Raw_Byte (50);
      if B1 < 0 then
         return Se_Config.KEY_ESC;
      end if;

      if B1 = Character'Pos ('<') or B1 = Character'Pos ('t')
        or B1 = Character'Pos ('T')
      then
         return Se_Config.KEY_CTRL_T;
      end if;
      if B1 = Character'Pos ('>') or B1 = Character'Pos ('b')
        or B1 = Character'Pos ('B')
      then
         return Se_Config.KEY_CTRL_G;
      end if;

      if B1 = Character'Pos ('[') then
         B2 := Get_Raw_Byte (50);
         if B2 < 0 then
            return 0;
         end if;

         case Character'Val (B2) is
            when 'A' => return Se_Config.KEY_UP;
            when 'B' => return Se_Config.KEY_DOWN;
            when 'C' => return Se_Config.KEY_RIGHT;
            when 'D' => return Se_Config.KEY_LEFT;
            when 'a' => return Se_Config.KEY_SHIFT_UP;
            when 'b' => return Se_Config.KEY_SHIFT_DOWN;
            when 'c' => return Se_Config.KEY_SHIFT_RIGHT;
            when 'd' => return Se_Config.KEY_SHIFT_LEFT;
            when 'H' => return Se_Config.KEY_HOME;
            when 'F' => return Se_Config.KEY_END;
            when 'L' | '@' => return Se_Config.KEY_INS;
            when '0' .. '9' | ';' =>
               Prefix := 0;
               Modifier := 0;
               In_Modifier := False;
               while B2 in Character'Pos ('0') .. Character'Pos ('9')
                 or B2 = Character'Pos (';')
               loop
                  if B2 = Character'Pos (';') then
                     In_Modifier := True;
                  elsif not In_Modifier then
                     Prefix := Prefix * 10 + (B2 - Character'Pos ('0'));
                  else
                     Modifier := Modifier * 10 + (B2 - Character'Pos ('0'));
                  end if;
                  B2 := Get_Raw_Byte (50);
                  if B2 < 0 then return 0; end if;
               end loop;

               case Character'Val (B2) is
                  when '~' =>
                     case Prefix is
                        when 1 | 7 => return Se_Config.KEY_HOME;
                        when 2     => return Se_Config.KEY_INS;
                        when 3     => return Se_Config.KEY_DEL;
                        when 4 | 8 => return Se_Config.KEY_END;
                        when 5     => return Se_Config.KEY_PGUP;
                        when 6     => return Se_Config.KEY_PGDN;
                        when others => return 0;
                     end case;
                  when 'A' | 'a' =>
                     if Modifier = 2 or else Prefix = 2
                       or else B2 = Character'Pos ('a')
                     then
                        return Se_Config.KEY_SHIFT_UP;
                     end if;
                     return Se_Config.KEY_UP;
                  when 'B' | 'b' =>
                     if Modifier = 2 or else Prefix = 2
                       or else B2 = Character'Pos ('b')
                     then
                        return Se_Config.KEY_SHIFT_DOWN;
                     end if;
                     return Se_Config.KEY_DOWN;
                  when 'C' | 'c' =>
                     if Modifier = 2 or else Prefix = 2
                       or else B2 = Character'Pos ('c')
                     then
                        return Se_Config.KEY_SHIFT_RIGHT;
                     end if;
                     return Se_Config.KEY_RIGHT;
                  when 'D' | 'd' =>
                     if Modifier = 2 or else Prefix = 2
                       or else B2 = Character'Pos ('d')
                     then
                        return Se_Config.KEY_SHIFT_LEFT;
                     end if;
                     return Se_Config.KEY_LEFT;
                  when 'L' | '@' => return Se_Config.KEY_INS;
                  when 'H' =>
                     if Modifier = 5 then
                        return Se_Config.KEY_CTRL_T;
                     else
                        return Se_Config.KEY_HOME;
                     end if;
                  when 'F' =>
                     if Modifier = 5 then
                        return Se_Config.KEY_CTRL_G;
                     else
                        return Se_Config.KEY_END;
                     end if;
                  when others =>
                     if not (B2 >= 16#40# and B2 <= 16#7E#) then
                        Drain_Csi_Sequence;
                     end if;
                     return 0;
               end case;
            when others =>
               if not (B2 >= 16#40# and B2 <= 16#7E#) then
                  Drain_Csi_Sequence;
               end if;
               return 0;
         end case;
      elsif B1 = Character'Pos ('O') then
         B2 := Get_Raw_Byte (50);
         if B2 < 0 then
            return 0;
         end if;
         case Character'Val (B2) is
            when 'H' => return Se_Config.KEY_HOME;
            when 'F' => return Se_Config.KEY_END;
            when 'A' => return Se_Config.KEY_UP;
            when 'B' => return Se_Config.KEY_DOWN;
            when 'C' => return Se_Config.KEY_RIGHT;
            when 'D' => return Se_Config.KEY_LEFT;
            when others => return 0;
         end case;
      end if;

      Unget_Raw_Byte (B1);
      return Se_Config.KEY_ESC;
   end Hal_Keyboard_Get_Key;

   function Hal_Keyboard_Check_Key return Natural is
      Pfd : Pollfd;
      Ret : int;
   begin
      if Key_Head < Key_Tail then
         return 1;
      end if;
      Pfd.fd      := 0;
      Pfd.events  := POLLIN;
      Pfd.revents := 0;
      Ret := C_Poll (Pfd'Address, 1, 0);
      if Ret > 0 and then (Pfd.revents and POLLIN) /= 0 then
         return 1;
      else
         return 0;
      end if;
   end Hal_Keyboard_Check_Key;

   function Hal_Storage_Get_Free_Kb return Natural is
   begin
      return 32;
   end Hal_Storage_Get_Free_Kb;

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

   function Hal_Storage_File_Exists (Filename : String) return Boolean is
      C_Path : constant String := Clean_Path (Filename);
   begin
      if Filename'Length = 0 then
         return False;
      end if;
      if Ada.Directories.Exists (Filename) then
         return True;
      end if;
      if C_Path'Length > 0 and then Ada.Directories.Exists (C_Path) then
         return True;
      end if;
      return False;
   exception
      when others =>
         return False;
   end Hal_Storage_File_Exists;

   function Hal_Storage_Delete_File (Path : String) return Boolean is
      C_Path : constant String := Clean_Path (Path);
   begin
      if Ada.Directories.Exists (Path) then
         Ada.Directories.Delete_File (Path);
         return True;
      elsif C_Path'Length > 0 and then Ada.Directories.Exists (C_Path) then
         Ada.Directories.Delete_File (C_Path);
         return True;
      else
         Ada.Directories.Delete_File (Path);
         return True;
      end if;
   exception
      when others =>
         return False;
   end Hal_Storage_Delete_File;

   function Hal_Storage_Delete_Dir (Path : String) return Boolean is
      C_Path : constant String := Clean_Path (Path);
   begin
      if Ada.Directories.Exists (Path) then
         Ada.Directories.Delete_Directory (Path);
         return True;
      elsif C_Path'Length > 0 and then Ada.Directories.Exists (C_Path) then
         Ada.Directories.Delete_Directory (C_Path);
         return True;
      else
         Ada.Directories.Delete_Directory (Path);
         return True;
      end if;
   exception
      when others =>
         return False;
   end Hal_Storage_Delete_Dir;

   function Hal_Storage_Rename (Old_Path, New_Path : String) return Boolean is
      C_Old : constant String := Clean_Path (Old_Path);
      C_New : constant String := Clean_Path (New_Path);
      O_Use : constant String :=
        (if Ada.Directories.Exists (Old_Path) then Old_Path else C_Old);
   begin
      Ada.Directories.Rename (O_Use, C_New);
      return True;
   exception
      when others =>
         return False;
   end Hal_Storage_Rename;

   function Hal_Storage_Copy_File
     (Src_Path, Dst_Path : String) return Boolean
   is
      C_Src : constant String := Clean_Path (Src_Path);
      C_Dst : constant String := Clean_Path (Dst_Path);
      S_Use : constant String :=
        (if Ada.Directories.Exists (Src_Path) then Src_Path else C_Src);
   begin
      Ada.Directories.Copy_File (S_Use, C_Dst);
      return True;
   exception
      when others =>
         return False;
   end Hal_Storage_Copy_File;

   function Hal_Storage_Create_Dir (Path : String) return Boolean is
      C_Path : constant String := Clean_Path (Path);
   begin
      Ada.Directories.Create_Directory (C_Path);
      return True;
   exception
      when others =>
         return False;
   end Hal_Storage_Create_Dir;

   procedure Hal_Storage_List_Dir
     (Path  : String;
      Names : out String_Array;
      Lens  : out String_Array_Lens;
      Count : out Natural)
   is
      use Ada.Directories;
      Search  : Search_Type;
      Dir_Ent : Directory_Entry_Type;
      C_Path  : constant String := Clean_Path (Path);
      T_Path  : constant String := (if C_Path'Length = 0 then "." else C_Path);
      Full_P  : constant String := Full_Name (T_Path);

      Dir_Names : String_Array;
      Dir_Lens  : String_Array_Lens;
      Dir_Total : Natural := 0;

      File_Names : String_Array;
      File_Lens  : String_Array_Lens;
      File_Total : Natural := 0;

      Total : Natural := 0;
   begin
      Count := 0;

      -- Add parent directory "../" when not at root
      if Full_P'Length > 1 and then Full_P /= "/" then
         Dir_Total := Dir_Total + 1;
         Dir_Names (Dir_Total) := (others => ' ');
         Dir_Names (Dir_Total) (1 .. 3) := "../";
         Dir_Lens (Dir_Total) := 3;
      end if;

      begin
         Start_Search (Search, T_Path, "*",
                       (Directory => True, Ordinary_File => True,
                        others => False));
         while More_Entries (Search) loop
            Get_Next_Entry (Search, Dir_Ent);
            declare
               Nm : constant String := Simple_Name (Dir_Ent);
               K  : constant File_Kind := Kind (Dir_Ent);
            begin
               if Nm'Length > 0 and then Nm (Nm'First) /= '.' then
                  if K = Directory then
                     if Dir_Total < MAX_DIR_FILES then
                        Dir_Total := Dir_Total + 1;
                        declare
                           Suf_Len : constant Natural :=
                             Natural'Min (Nm'Length + 1, 64);
                        begin
                           Dir_Lens (Dir_Total) := Suf_Len;
                           Dir_Names (Dir_Total) := (others => ' ');
                           Dir_Names (Dir_Total) (1 .. Suf_Len - 1) :=
                             Nm (Nm'First .. Nm'First + Suf_Len - 2);
                           Dir_Names (Dir_Total) (Suf_Len) := '/';
                        end;
                     end if;
                  else
                     if File_Total < MAX_DIR_FILES then
                        File_Total := File_Total + 1;
                        File_Lens (File_Total) :=
                          Natural'Min (Nm'Length, 64);
                        File_Names (File_Total) := (others => ' ');
                        File_Names (File_Total) (1 .. File_Lens (File_Total)) :=
                          Nm (Nm'First ..
                              Nm'First + File_Lens (File_Total) - 1);
                     end if;
                  end if;
               end if;
            end;
         end loop;
         End_Search (Search);
      exception
         when others =>
            null;
      end;

      -- Sort subdirectories alphabetically (skipping index 1 if it is "../")
      declare
         Start_D : constant Positive :=
           (if Dir_Total > 0 and then Dir_Lens (1) = 3 and then
               Dir_Names (1) (1 .. 3) = "../" then 2 else 1);
      begin
         if Dir_Total > Start_D then
            for I in Start_D .. Dir_Total - 1 loop
               for J in I + 1 .. Dir_Total loop
                  declare
                     S1 : constant String :=
                       To_Upper (Dir_Names (I) (1 .. Dir_Lens (I)));
                     S2 : constant String :=
                       To_Upper (Dir_Names (J) (1 .. Dir_Lens (J)));
                  begin
                     if S1 > S2 then
                        declare
                           Tmp_N : constant String (1 .. 64) := Dir_Names (I);
                           Tmp_L : constant Natural := Dir_Lens (I);
                        begin
                           Dir_Names (I) := Dir_Names (J);
                           Dir_Lens (I)  := Dir_Lens (J);
                           Dir_Names (J) := Tmp_N;
                           Dir_Lens (J)  := Tmp_L;
                        end;
                     end if;
                  end;
               end loop;
            end loop;
         end if;
      end;

      -- Sort regular files alphabetically
      if File_Total > 1 then
         for I in 1 .. File_Total - 1 loop
            for J in I + 1 .. File_Total loop
               declare
                  S1 : constant String :=
                    To_Upper (File_Names (I) (1 .. File_Lens (I)));
                  S2 : constant String :=
                    To_Upper (File_Names (J) (1 .. File_Lens (J)));
               begin
                  if S1 > S2 then
                     declare
                        Tmp_N : constant String (1 .. 64) := File_Names (I);
                        Tmp_L : constant Natural := File_Lens (I);
                     begin
                        File_Names (I) := File_Names (J);
                        File_Lens (I)  := File_Lens (J);
                        File_Names (J) := Tmp_N;
                        File_Lens (J)  := Tmp_L;
                     end;
                  end if;
               end;
            end loop;
         end loop;
      end if;

      -- Merge directories first, followed by regular files
      for I in 1 .. Dir_Total loop
         if Total < MAX_DIR_FILES then
            Total := Total + 1;
            Names (Total) := Dir_Names (I);
            Lens (Total)  := Dir_Lens (I);
         end if;
      end loop;

      for I in 1 .. File_Total loop
         if Total < MAX_DIR_FILES then
            Total := Total + 1;
            Names (Total) := File_Names (I);
            Lens (Total)  := File_Lens (I);
         end if;
      end loop;

      Count := Total;
   end Hal_Storage_List_Dir;

end Se_Hal;
