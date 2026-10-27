with Ada.Characters.Handling;
with Ada.Strings.Fixed;
with Se_Config;
with Se_Buffer;
with Se_Ui_Render;
with Se_Ui_Modal;

package body Se_Beautify is

   use Ada.Characters.Handling;
   use Ada.Strings.Fixed;

   type String_Lookup is array (Positive range <>) of String (1 .. 7);

   Z80_MNEMONICS : constant String_Lookup (1 .. 74) :=
     ("LD     ", "ADD    ", "ADC    ", "SUB    ", "SBC    ", "AND    ",
      "OR     ", "XOR    ", "CP     ", "INC    ", "DEC    ", "JP     ",
      "JR     ", "CALL   ", "RET    ", "RETI   ", "RETN   ", "RST    ",
      "DJNZ   ", "PUSH   ", "POP    ", "EX     ", "EXX    ", "LDI    ",
      "LDIR   ", "LDD    ", "LDDR   ", "CPI    ", "CPIR   ", "CPD    ",
      "CPDR   ", "INI    ", "INIR   ", "IND    ", "INDR   ", "OUTI   ",
      "OTIR   ", "OUTD   ", "OTDR   ", "IN     ", "OUT    ", "RLCA   ",
      "RLA    ", "RRCA   ", "RRA    ", "RLC    ", "RL     ", "RRC    ",
      "RR     ", "SLA    ", "SRA    ", "SRL    ", "BIT    ", "SET    ",
      "RES    ", "DAA    ", "CPL    ", "NEG    ", "CCF    ", "SCF    ",
      "NOP    ", "HALT   ", "DI     ", "EI     ", "IM     ", "DB     ",
      "DW     ", "DS     ", "EQU    ", "ORG    ", "INCLUDE", "ALIGN  ",
      "PUBLIC ", "EXTERN ");

   function Is_Z80_Mnemonic (Word : String) return Boolean is
      U : constant String := To_Upper (Word);
   begin
      for I in Z80_MNEMONICS'Range loop
         declare
            M : constant String :=
              Trim (Z80_MNEMONICS (I), Ada.Strings.Right);
         begin
            if U = M then
               return True;
            end if;
         end;
      end loop;
      return False;
   end Is_Z80_Mnemonic;

   function Beautify_Z80_Line (Src : String) return String is
      S : constant String := Trim (Src, Ada.Strings.Right);
      Trimmed : constant String := Trim (S, Ada.Strings.Left);
      Sp_Pos  : Natural;
      Tab_Pos : Natural;
      Split_Pos : Natural := 0;
      Label_Str : String (1 .. 80) := (others => ' ');
      L_Len     : Natural := 0;
      Rest_Str  : String (1 .. 1000) := (others => ' ');
      R_Len     : Natural := 0;
   begin
      if Trimmed'Length = 0 or else Trimmed (Trimmed'First) = ';' then
         return S;
      end if;

      Sp_Pos := Index (Trimmed, " ");
      Tab_Pos := Index (Trimmed, "" & Character'Val (9));

      if Sp_Pos > 0 and then Tab_Pos > 0 then
         Split_Pos := Natural'Min (Sp_Pos, Tab_Pos);
      elsif Sp_Pos > 0 then
         Split_Pos := Sp_Pos;
      elsif Tab_Pos > 0 then
         Split_Pos := Tab_Pos;
      end if;

      if Split_Pos > 0 then
         declare
            Tok : constant String :=
              Trimmed (Trimmed'First .. Split_Pos - 1);
         begin
            if Tok'Length > 0 and then
              (Tok (Tok'Last) = ':' or else not Is_Z80_Mnemonic (Tok))
            then
               L_Len := Natural'Min (Tok'Length, 80);
               Label_Str (1 .. L_Len) :=
                 Tok (Tok'First .. Tok'First + L_Len - 1);
               declare
                  R : constant String :=
                    Trim (Trimmed (Split_Pos + 1 .. Trimmed'Last),
                          Ada.Strings.Left);
               begin
                  R_Len := Natural'Min (R'Length, 1000);
                  if R_Len > 0 then
                     Rest_Str (1 .. R_Len) :=
                       R (R'First .. R'First + R_Len - 1);
                  end if;
               end;
            else
               R_Len := Natural'Min (Trimmed'Length, 1000);
               Rest_Str (1 .. R_Len) :=
                 Trimmed (Trimmed'First .. Trimmed'First + R_Len - 1);
            end if;
         end;
      elsif Trimmed'Length > 0 and then Trimmed (Trimmed'Last) = ':' then
         return Trimmed;
      else
         R_Len := Natural'Min (Trimmed'Length, 1000);
         Rest_Str (1 .. R_Len) :=
           Trimmed (Trimmed'First .. Trimmed'First + R_Len - 1);
      end if;

      if L_Len > 0 then
         return Label_Str (1 .. L_Len) & Character'Val (9) &
                Rest_Str (1 .. R_Len);
      else
         return Character'Val (9) & Rest_Str (1 .. R_Len);
      end if;
   end Beautify_Z80_Line;

   procedure Beautify_Buffer is
      Tot      : Natural;
      Name     : constant String :=
        To_Lower (Se_Buffer.Get_Current_Filename);
      Is_Asm   : Boolean;
      Changed  : Natural := 0;
   begin
      Se_Buffer.Pack_Line (Se_Buffer.G_Cur_Row);
      Is_Asm := Index (Name, ".asm") > 0 or else Index (Name, ".inc") > 0
                or else Index (Name, ".z80") > 0;
      Tot := Se_Buffer.Get_Total_Lines;

      for R in 0 .. Tot - 1 loop
         declare
            Orig      : constant String := Se_Buffer.Get_Line_Str (R);
            Formatted : constant String :=
              (if Is_Asm then Beautify_Z80_Line (Orig)
               else Trim (Orig, Ada.Strings.Right));
         begin
            if Orig /= Formatted then
               Se_Buffer.Set_Line_Str (R, Formatted);
               Changed := Changed + 1;
            end if;
         end;
      end loop;

      if Changed > 0 then
         Se_Buffer.G_File_Modified := 1;
         Se_Buffer.Unpack_Line (Se_Buffer.G_Cur_Row);
         Se_Ui_Render.Render_All_Lines;
         Se_Ui_Modal.Modal_Notify_Status
           ("Beautify Complete", "Document source lines formatted.");
      else
         Se_Ui_Modal.Modal_Notify_Status
           ("Beautify Complete", "No formatting changes needed.");
      end if;
   end Beautify_Buffer;

end Se_Beautify;
