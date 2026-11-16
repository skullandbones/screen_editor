package Se_Plugin_Mgr is

   procedure Plugin_Init_Registry;
   procedure Plugin_Autoload_Mgr;
   procedure Plugin_Cleanup;
   function Plugin_Load_So (Path : String) return Integer;
   function Plugin_Load_So_Into_Slot
     (Slot : Natural; Path : String) return Integer;
   procedure Plugin_Unload_Slot (Slot : Natural);
   function Plugin_Exec_Slot
     (Slot : Natural; Action : Natural) return Integer;
   procedure Show_Plugin_Palette;
   procedure Plugin_Manager_Ui;
   function Save_Plugin_Cfg return Boolean;

end Se_Plugin_Mgr;
