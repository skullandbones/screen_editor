package Se_Ui_Render is

   G_Is_Splash_Screen : Natural := 1;
   G_Exit_Flag        : Natural := 0;

   function Get_Is_Splash_Screen return Natural;
   procedure Set_Is_Splash_Screen (Val : Natural);
   function Get_Exit_Flag return Natural;
   procedure Set_Exit_Flag (Val : Natural);

   procedure Clear_Screen;
   procedure Locate_Cursor;
   procedure Render_Line (Row : Natural);
   procedure Render_All_Lines;
   procedure Render_Status_Bar;

   procedure Show_Splash_Screen;
   procedure Show_Help_Screen;
   procedure Show_About_Screen;
   procedure Show_Mem_Info_Screen;
   procedure Show_Config_Screen;

end Se_Ui_Render;
