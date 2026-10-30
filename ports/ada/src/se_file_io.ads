package Se_File_Io is

   function File_Load (Filename : String) return Integer;
   function File_Insert (Filename : String) return Integer;
   function File_Save (Filename : String; Format : Natural) return Integer;
   function File_Save_Block
     (Filename  : String;
      Start_Row : Natural;
      End_Row   : Natural;
      Format    : Natural) return Integer;

end Se_File_Io;
