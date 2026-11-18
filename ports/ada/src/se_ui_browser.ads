package Se_Ui_Browser is

   G_Browser_Target_Line : Natural := 0;

   function Ui_Browser_Open_Dialog return String;
   function Ui_Browser_Save_Dialog (Prefill : String := "") return String;
   function Ui_Browser_Insert_Dialog return String;
   function Ui_Browser_Save_Block_Dialog return String;
   function Ui_Browser_Load_Plugin_Dialog return String;

end Se_Ui_Browser;
