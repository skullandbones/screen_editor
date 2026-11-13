// UIModal.java - Tier 2 centered modal pop-up dialogues for SE Java
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

package se;

public final class UIModal {
    private UIModal() {}

    public static void drawHorizBorder(int row, int left, int width) {
        int innerW = (width > 2) ? width - 2 : 0;
        HAL.consoleLocate(row, left);
        HAL.consolePutc('+');
        for (int i = 0; i < innerW; ++i) {
            HAL.consolePutc('-');
        }
        HAL.consolePutc('+');
    }

    public static void drawRowCentered(int row, int left, int width, String s) {
        int innerW = (width > 2) ? width - 2 : 0;
        String str = (s != null) ? s : "";
        int len = Math.min(str.length(), innerW);
        int pad = (innerW - len) / 2;
        int rpad = innerW - pad - len;

        HAL.consoleLocate(row, left);
        HAL.consolePutc('|');
        for (int i = 0; i < pad; ++i) HAL.consolePutc(' ');
        HAL.consolePuts(str.substring(0, len));
        for (int i = 0; i < rpad; ++i) HAL.consolePutc(' ');
        HAL.consolePutc('|');
    }

    public static void drawRowLeft(int row, int left, int width, String s) {
        int innerW = (width > 2) ? width - 2 : 0;
        String str = (s != null) ? s : "";
        int len = Math.min(str.length(), innerW);
        int rpad = innerW - len;

        HAL.consoleLocate(row, left);
        HAL.consolePutc('|');
        HAL.consolePuts(str.substring(0, len));
        for (int i = 0; i < rpad; ++i) HAL.consolePutc(' ');
        HAL.consolePutc('|');
    }

    public static void drawFrame(int top, int left, int width, int height,
                                 String title) {
        drawHorizBorder(top, left, width);
        drawRowCentered(top + 1, left, width, title);
        drawHorizBorder(top + 2, left, width);
        for (int r = 3; r < height - 1; ++r) {
            drawRowCentered(top + r, left, width, "");
        }
        drawHorizBorder(top + height - 1, left, width);
    }

    public static void alert(String title, String line1, String line2) {
        int[] dims = HAL.getSize();
        int activeRows = dims[0], activeCols = dims[1];
        int top = (activeRows > 7) ? ((activeRows - 7) / 2) + 1 : 1;
        int left = (activeCols > Constants.MODAL_BOX_WIDTH) ?
                   ((activeCols - Constants.MODAL_BOX_WIDTH) / 2) + 1 : 1;

        HAL.consoleSetCursorVis(false);
        drawFrame(top, left, Constants.MODAL_BOX_WIDTH, 7, title);
        if (line1 != null && !line1.isEmpty()) {
            drawRowCentered(top + 3, left, Constants.MODAL_BOX_WIDTH, line1);
        }
        if (line2 != null && !line2.isEmpty()) {
            drawRowCentered(top + 4, left, Constants.MODAL_BOX_WIDTH, line2);
        }
        drawRowCentered(top + 5, left, Constants.MODAL_BOX_WIDTH,
                        "Press any key to continue");
        HAL.consoleFlush();
        HAL.keyboardWaitKey();
    }

    public static int confirm(String title, String line1, String line2) {
        int[] dims = HAL.getSize();
        int activeRows = dims[0], activeCols = dims[1];
        int top = (activeRows > 7) ? ((activeRows - 7) / 2) + 1 : 1;
        int left = (activeCols > Constants.MODAL_BOX_WIDTH) ?
                   ((activeCols - Constants.MODAL_BOX_WIDTH) / 2) + 1 : 1;

        HAL.consoleSetCursorVis(false);
        drawFrame(top, left, Constants.MODAL_BOX_WIDTH, 7, title);
        if (line1 != null && !line1.isEmpty()) {
            drawRowCentered(top + 3, left, Constants.MODAL_BOX_WIDTH, line1);
        }
        if (line2 != null && !line2.isEmpty()) {
            drawRowCentered(top + 4, left, Constants.MODAL_BOX_WIDTH, line2);
        }
        drawRowCentered(top + 5, left, Constants.MODAL_BOX_WIDTH,
                        "[Y]es      [N]o      [ESC]=Cancel");
        HAL.consoleFlush();

        while (true) {
            int k = HAL.keyboardWaitKey();
            if (k == 'y' || k == 'Y' || k == Constants.KEY_ENTER) {
                HAL.consoleSetCursorVis(true);
                return Constants.MODAL_RES_YES;
            }
            if (k == 'n' || k == 'N') {
                HAL.consoleSetCursorVis(true);
                return Constants.MODAL_RES_NO;
            }
            if (k == Constants.KEY_ESC) {
                HAL.consoleSetCursorVis(true);
                return Constants.MODAL_RES_CANCEL;
            }
        }
    }

    public static int confirm50x7(String title, String msg1, String msg2) {
        return confirm(title, msg1, msg2);
    }

    public static int confirmOverwrite() {
        return confirm("Overwrite File",
                       "Existing file contents will be lost",
                       "File already exists. Overwrite?");
    }

    public static int confirmSaveChanges() {
        Buffer b = Buffer.get();
        if (b.fileModified == 0) {
            return Constants.MODAL_RES_NO;
        }

        int res = confirm("Unsaved Modifications",
                          "Any unsaved edits will be lost if discarded.",
                          "Save changes?");
        if (res == Constants.MODAL_RES_YES) {
            b.packLine(b.curRow);
            if (b.currentFilename.isEmpty()) {
                String fname = UIBrowser.saveDialog();
                if (fname == null || fname.isEmpty()) {
                    return Constants.MODAL_RES_CANCEL;
                }
                if (FileIO.save(fname, b.fileFormat) != 0) {
                    return Constants.MODAL_RES_CANCEL;
                }
            } else {
                if (FileIO.save(b.currentFilename, b.fileFormat) != 0) {
                    return Constants.MODAL_RES_CANCEL;
                }
            }
            return Constants.MODAL_RES_YES;
        }
        if (res == Constants.MODAL_RES_NO) {
            b.fileModified = 0;
            return Constants.MODAL_RES_NO;
        }
        return Constants.MODAL_RES_CANCEL;
    }

    public static int promptInput50x7(String title, String desc,
                                      String boxPrompt, String keys,
                                      StringBuilder inOutStr, int maxLen) {
        int[] dims = HAL.getSize();
        int activeRows = dims[0], activeCols = dims[1];
        int top = (activeRows > 7) ? ((activeRows - 7) / 2) + 1 : 1;
        int left = (activeCols > Constants.MODAL_BOX_WIDTH) ?
                   ((activeCols - Constants.MODAL_BOX_WIDTH) / 2) + 1 : 1;

        StringBuilder buf = new StringBuilder(inOutStr.toString());
        int effMax = Math.min(24, maxLen);
        if (effMax == 0) effMax = 24;
        if (buf.length() > effMax) buf.setLength(effMax);
        int cursorPos = buf.length();

        String cleanKeys = keys.trim();
        while (cleanKeys.startsWith("|")) cleanKeys = cleanKeys.substring(1);
        while (cleanKeys.endsWith("|")) {
            cleanKeys = cleanKeys.substring(0, cleanKeys.length() - 1);
        }
        cleanKeys = cleanKeys.trim();

        HAL.consoleSetCursorVis(false);
        drawFrame(top, left, Constants.MODAL_BOX_WIDTH, 7, title);
        drawRowLeft(top + 3, left, Constants.MODAL_BOX_WIDTH, desc);
        drawRowCentered(top + 5, left, Constants.MODAL_BOX_WIDTH, cleanKeys);

        while (true) {
            HAL.consoleLocate(top + 4, left);
            HAL.consolePuts(boxPrompt);
            for (int i = 0; i < 24; ++i) {
                if (i < buf.length()) {
                    HAL.consolePutc(buf.charAt(i));
                } else {
                    HAL.consolePutc(' ');
                }
            }
            HAL.consolePutc(']');
            int suffixPad = Constants.MODAL_BOX_WIDTH -
                            (boxPrompt.length() + 24 + 2);
            if (suffixPad < 0) suffixPad = 0;
            for (int i = 0; i < suffixPad; ++i) HAL.consolePutc(' ');
            HAL.consolePutc('|');

            HAL.consoleLocate(top + 4, left + boxPrompt.length() + cursorPos);
            HAL.consoleSetCursorVis(true);
            HAL.consoleFlush();

            int k = HAL.keyboardWaitKey();
            if (k == Constants.KEY_ENTER) {
                HAL.consoleSetCursorVis(false);
                if (buf.length() == 0) continue;
                inOutStr.setLength(0);
                inOutStr.append(buf);
                return Constants.MODAL_RES_YES;
            }
            if (k == Constants.KEY_ESC) {
                HAL.consoleSetCursorVis(false);
                return Constants.MODAL_RES_CANCEL;
            }
            if (k == Constants.KEY_LEFT) {
                if (cursorPos > 0) cursorPos--;
            } else if (k == Constants.KEY_RIGHT) {
                if (cursorPos < buf.length()) cursorPos++;
            } else if (k == Constants.KEY_HOME || k == Constants.KEY_CTRL_A) {
                cursorPos = 0;
            } else if (k == Constants.KEY_END || k == Constants.KEY_CTRL_E) {
                cursorPos = buf.length();
            } else if (k == Constants.KEY_BS || k == Constants.KEY_BS_ALT ||
                       k == 8 || k == 127) {
                if (cursorPos > 0) {
                    buf.deleteCharAt(cursorPos - 1);
                    cursorPos--;
                }
            } else if (k == Constants.KEY_DEL) {
                if (cursorPos < buf.length()) {
                    buf.deleteCharAt(cursorPos);
                }
            } else if (k >= 32 && k <= 126 && buf.length() < 24) {
                buf.insert(cursorPos, (char) k);
                cursorPos++;
            }
        }
    }

    public static int promptGotoLine() {
        int[] dims = HAL.getSize();
        int activeRows = dims[0], activeCols = dims[1];
        int top = (activeRows > 7) ? ((activeRows - 7) / 2) + 1 : 1;
        int left = (activeCols > Constants.MODAL_BOX_WIDTH) ?
                   ((activeCols - Constants.MODAL_BOX_WIDTH) / 2) + 1 : 1;
        int width = Constants.MODAL_BOX_WIDTH;

        HAL.consoleSetCursorVis(false);
        drawFrame(top, left, width, 7, "Goto Line");
        drawRowCentered(top + 3, left, width, "Enter line number to jump to");
        drawRowCentered(top + 4, left, width, "Goto line: [     ]");
        drawRowCentered(top + 5, left, width,
                        "[Enter]=Goto Line     [ESC]=Cancel");
        HAL.consoleLocate(top + 4, left + 28);
        HAL.consoleSetCursorVis(true);
        HAL.consoleFlush();

        StringBuilder buf = new StringBuilder();
        while (true) {
            int k = HAL.keyboardWaitKey();
            if (k == Constants.KEY_ENTER) {
                HAL.consoleSetCursorVis(false);
                if (buf.length() == 0) return 0;
                try {
                    int val = Integer.parseInt(buf.toString());
                    if (val > 0) return val;
                } catch (Exception e) {
                    // fall through to cancel result
                }
                return 0;
            }
            if (k == Constants.KEY_ESC) {
                HAL.consoleSetCursorVis(false);
                return 0;
            }
            if (k == Constants.KEY_BS || k == Constants.KEY_BS_ALT ||
                k == 8 || k == 127) {
                if (buf.length() > 0) {
                    buf.setLength(buf.length() - 1);
                    HAL.consolePuts("\b \b");
                    HAL.consoleFlush();
                }
            } else if (k >= '0' && k <= '9') {
                if (buf.length() < 5) {
                    buf.append((char) k);
                    HAL.consolePutc((char) k);
                    HAL.consoleFlush();
                }
            }
        }
    }

    public static int promptMenu50x7(String title, String l1, String l2,
                                     String l3, String footer) {
        int[] dims = HAL.getSize();
        int activeRows = dims[0], activeCols = dims[1];
        int top = (activeRows > 7) ? ((activeRows - 7) / 2) + 1 : 1;
        int left = (activeCols > Constants.MODAL_BOX_WIDTH) ?
                   ((activeCols - Constants.MODAL_BOX_WIDTH) / 2) + 1 : 1;

        HAL.consoleSetCursorVis(false);
        drawFrame(top, left, Constants.MODAL_BOX_WIDTH, 7, title);
        if (l1 != null) {
            drawRowLeft(top + 3, left, Constants.MODAL_BOX_WIDTH, "  " + l1);
        }
        if (l2 != null) {
            drawRowLeft(top + 4, left, Constants.MODAL_BOX_WIDTH, "  " + l2);
        }
        if (footer != null) {
            drawRowCentered(top + 5, left, Constants.MODAL_BOX_WIDTH, footer);
        }
        HAL.consoleFlush();

        while (true) {
            int k = HAL.keyboardWaitKey();
            if (k == Constants.KEY_ESC || k == 'q' || k == 'Q') {
                HAL.consoleSetCursorVis(true);
                return Constants.MODAL_RES_CANCEL;
            }
            if (k >= '1' && k <= '9') {
                HAL.consoleSetCursorVis(true);
                return k;
            }
        }
    }

    public static int promptText(String title, String prompt,
                                 StringBuilder buffer, int maxLen) {
        int[] dims = HAL.getSize();
        int activeRows = dims[0], activeCols = dims[1];
        int width = Constants.MODAL_BOX_WIDTH;
        int height = 7;
        int top = (activeRows > height) ? ((activeRows - height) / 2) + 1 : 1;
        int left = (activeCols > width) ? ((activeCols - width) / 2) + 1 : 1;
        int fieldLen = 30;
        int cursorPos = buffer.length();
        int inputLeft = left + (width - (fieldLen + 4)) / 2;

        drawFrame(top, left, width, height, title);
        if (prompt != null && !prompt.isEmpty()) {
            drawRowCentered(top + 3, left, width, prompt);
        }
        drawRowCentered(top + 5, left, width,
                        "[Enter]=Confirm      [ESC]=Cancel");

        while (true) {
            HAL.consoleLocate(top + 4, inputLeft);
            HAL.consolePuts("[ ");
            HAL.consoleSetAttr(Constants.ATTR_INVERSE);
            for (int i = 0; i < fieldLen; ++i) {
                if (i < buffer.length()) {
                    HAL.consolePutc(buffer.charAt(i));
                } else {
                    HAL.consolePutc(' ');
                }
            }
            HAL.consoleSetAttr(Constants.ATTR_NORMAL);
            HAL.consolePuts(" ]");

            HAL.consoleLocate(top + 4, inputLeft + 2 + cursorPos);
            HAL.consoleSetCursorVis(true);
            HAL.consoleFlush();

            int k = HAL.keyboardWaitKey();
            if (k == Constants.KEY_ENTER || k == 10 || k == 13) {
                HAL.consoleSetCursorVis(false);
                return Constants.MODAL_RES_OK;
            }
            if (k == Constants.KEY_ESC) {
                HAL.consoleSetCursorVis(false);
                return Constants.MODAL_RES_CANCEL;
            }
            if (k == Constants.KEY_LEFT) {
                if (cursorPos > 0) cursorPos--;
            } else if (k == Constants.KEY_RIGHT) {
                if (cursorPos < buffer.length()) cursorPos++;
            } else if (k == Constants.KEY_HOME || k == Constants.KEY_CTRL_A) {
                cursorPos = 0;
            } else if (k == Constants.KEY_END || k == Constants.KEY_CTRL_E) {
                cursorPos = buffer.length();
            } else if (k == Constants.KEY_BS || k == Constants.KEY_BS_ALT ||
                       k == 8 || k == 127) {
                if (cursorPos > 0) {
                    buffer.deleteCharAt(cursorPos - 1);
                    cursorPos--;
                }
            } else if (k == Constants.KEY_DEL || k == Constants.KEY_CTRL_D) {
                if (cursorPos < buffer.length()) {
                    buffer.deleteCharAt(cursorPos);
                }
            } else if (k >= 32 && k <= 126) {
                if (buffer.length() + 1 < maxLen &&
                    buffer.length() < fieldLen) {
                    buffer.insert(cursorPos, (char) k);
                    cursorPos++;
                }
            }
        }
    }
}
