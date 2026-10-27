package Se_Editor is

   procedure Editor_Sync_Geometry;
   procedure Editor_Apply_Winch;
   procedure Constrain_Cursor_Viewport;
   procedure Editor_Init;
   function Calc_Visual_Col return Natural;
   procedure Adjust_Col_To_Target;
   function Update_Horizontal_Pan return Natural;
   procedure Move_Up;
   procedure Move_Down;
   procedure Move_Left;
   procedure Move_Right;
   procedure Page_Up;
   procedure Page_Down;
   procedure Do_Ctrl_A_Home;
   procedure Do_Ctrl_E_End;
   procedure Do_Ctrl_T_Top;
   procedure Do_Ctrl_G_Bottom;
   procedure Editor_Jump_To_Line (Target : Natural);
   procedure Insert_Char (C : Character);
   procedure Do_Enter_Split;
   procedure Do_Backspace;
   procedure Do_Delete;
   procedure Editor_Handle_Key (K : Natural);

end Se_Editor;
