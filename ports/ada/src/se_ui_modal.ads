with Se_Hal;

package Se_Ui_Modal is

   MODAL_RES_YES    : constant := 1;
   MODAL_RES_NO     : constant := 2;
   MODAL_RES_CANCEL : constant := 3;
   MODAL_RES_ALL    : constant := 4;
   MODAL_RES_REV    : constant := 5;
   MODAL_BOX_WIDTH  : constant := 50;

   procedure Modal_Draw_Frame
     (Top, Left, Width, Height : Natural;
      Title                    : String);
   procedure Modal_Draw_Horiz_Border (Row, Left, Width : Natural);
   procedure Modal_Draw_Row_Centered
     (Row, Left, Width : Natural;
      Str              : String;
      Attr             : Natural := Se_Hal.ATTR_NORMAL);
   procedure Modal_Draw_Row_Left
     (Row, Left, Width : Natural;
      Str              : String;
      Attr             : Natural := Se_Hal.ATTR_NORMAL);
   procedure Modal_Alert (Title, Line1, Line2 : String);
   procedure Modal_Notify_Status (Title, Msg : String);
   procedure Modal_File_Not_Found (Filename : String);
   function Modal_Confirm
     (Title, Desc, Question : String) return Natural;
   function Modal_Confirm_Overwrite return Natural;
   function Modal_Confirm_Save_Changes return Natural;
   function Modal_Confirm_Replace return Natural;
   function Modal_Confirm_50x7
     (Title, Msg1, Msg2 : String) return Natural;
   function Modal_Prompt_Input_50x7
     (Title, Desc, Box_Prompt, Keys : String;
      Buf_Str                       : in out String;
      Buf_Len                       : in out Natural;
      Max_Len                       : Natural) return Natural;
   function Modal_Prompt_Text
     (Title, Prompt_Label : String;
      Out_Str             : out String;
      Out_Len             : out Natural) return Natural;
   function Modal_Prompt_Replace_Text
     (Out_Str : out String;
      Out_Len : out Natural) return Natural;
   function Modal_Goto_Line return Boolean;

end Se_Ui_Modal;
