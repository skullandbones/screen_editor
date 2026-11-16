with Se_Config;

package Se_Block is

   BLOCK_MODE_OFF        : constant := 0;
   BLOCK_MODE_SELECTING  : constant := 1;
   BLOCK_MODE_SOLIDIFIED : constant := 2;

   type Block_State is record
      Block_Mode     : Natural := BLOCK_MODE_OFF;
      Start_Row      : Natural := 0;
      Start_Col      : Natural := 0;
      End_Row        : Natural := 0;
      End_Col        : Natural := 0;
      Norm_Start_Row : Natural := 0;
      Norm_Start_Col : Natural := 0;
      Norm_End_Row   : Natural := 0;
      Norm_End_Col   : Natural := 0;
   end record;

   G_Block : Block_State;

   function Get_Block_Mode return Natural;
   procedure Set_Block_Bounds
     (Mode, S_Row, S_Col, E_Row, E_Col : Natural);
   procedure Normalize_Block_Bounds;
   procedure Get_Norm_Bounds
     (S_Row, S_Col, E_Row, E_Col : out Natural);
   procedure Start_New_Block_At_Cursor;
   procedure Toggle_Block_Mode;
   procedure Cancel_Block;
   procedure Solidify_Block;
   function Is_Char_In_Block (Row, Col : Natural) return Boolean;
   procedure Do_Delete_Block;
   procedure Do_Copy_Block;
   procedure Do_Move_Block;
   procedure Do_Block_Menu_Popup;
   function Get_Selected_Block_Text return String;

end Se_Block;
