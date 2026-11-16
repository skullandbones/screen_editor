package Se_Search is

   G_Search_Query          : String (1 .. 100) := (others => ' ');
   G_Search_Query_Len      : Natural := 0;
   G_Replace_Str           : String (1 .. 100) := (others => ' ');
   G_Replace_Str_Len       : Natural := 0;
   G_Search_Case_Sensitive : Boolean := True;
   G_Had_Previous_Match    : Boolean := False;

   procedure Do_Ctrl_F_Find;
   procedure Do_Ctrl_N_Next;
   procedure Do_Ctrl_P_Prev;
   procedure Do_Ctrl_R_Replace;

end Se_Search;
