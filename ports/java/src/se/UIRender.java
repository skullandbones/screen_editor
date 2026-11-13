// UIRender.java - Viewport, Status Bar, and Screen Renderers for SE Java
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

package se;

import java.util.ArrayList;
import java.util.List;

public final class UIRender {
    public static int activeRows = Constants.ROWS_24;
    public static int activeCols = Constants.COLS_80;
    public static int activeTextRows = Constants.TEXT_ROWS_24;
    public static int isSplashScreen = 1;
    public static int exitFlag = 0;

    private UIRender() {}

    public static void setDims(int rows, int cols) {
        activeRows = rows;
        activeCols = cols;
        activeTextRows = (rows > 1) ? rows - 1 : 1;
    }

    public static void syncGeometry() {
        int[] d = HAL.getSize();
        int r = (d[0] >= 10) ? d[0] : Constants.ROWS_24;
        int c = (d[1] >= 40) ? d[1] : Constants.COLS_80;
        setDims(r, c);
    }

    public static void clearScreen() {
        HAL.consoleSetAttr(Constants.ATTR_NORMAL);
        HAL.consoleClear();
    }

    public static void locateCursor() {
        if (isSplashScreen != 0) return;
        Buffer b = Buffer.get();

        int screenRow = 1 + b.curRow - b.viewTopRow;
        if (screenRow < 1) screenRow = 1;
        if (screenRow > activeTextRows) screenRow = activeTextRows;

        int visCol = b.calcVisualCol();
        int screenCol = 1 + visCol - b.viewLeftCol;
        if (screenCol < 1) screenCol = 1;
        if (screenCol > activeCols) screenCol = activeCols;

        HAL.consoleLocate(screenRow, screenCol);
    }

    public static void renderLine(int docRow) {
        Buffer b = Buffer.get();
        if (docRow < b.viewTopRow) return;

        int rel = docRow - b.viewTopRow;
        if (rel >= activeTextRows) return;

        int screenRow = rel + 1;
        if (docRow >= b.lines.size()) {
            HAL.consoleSetAttr(Constants.ATTR_NORMAL);
            HAL.consoleLocate(screenRow, 1);
            HAL.consolePutc('~');
            HAL.consoleClearEol();
            return;
        }

        HAL.consoleLocate(screenRow, 1);
        String text = b.getLineText(docRow);
        int tabW = Config.get().tabWidth;
        if (tabW <= 0) tabW = 8;

        int maxVis = activeCols;
        int panLeft = b.viewLeftCol;
        int visCol = 0;
        int printed = 0;
        boolean inInv = false;
        boolean rowInBlk = Block.isLineInBlock(docRow);

        int lineLen = text.length();
        boolean blkOff = (Block.getMode() == Constants.BLOCK_OFF);
        for (int i = 0; i < lineLen; ++i) {
            if (printed >= maxVis) break;
            char ch = text.charAt(i);
            boolean wantInv = !blkOff && rowInBlk &&
                              Block.isCharInBlock(docRow, i);

            if (ch == '\t') {
                int spaces = tabW - (visCol % tabW);
                for (int sp = 0; sp < spaces; ++sp) {
                    if (visCol >= panLeft && printed < maxVis) {
                        boolean mf = (sp + 1 < spaces) || (i + 1 < lineLen);
                        boolean edgeInv = blkOff &&
                            ((panLeft > 0 && printed == 0) ||
                             (printed + 1 == maxVis && mf));
                        boolean charInv = wantInv || edgeInv;
                        if (charInv != inInv) {
                            HAL.consoleSetAttr(charInv ?
                                Constants.ATTR_INVERSE :
                                Constants.ATTR_NORMAL);
                            inInv = charInv;
                        }
                        HAL.consolePutc(' ');
                        printed++;
                    }
                    visCol++;
                }
            } else {
                if (visCol >= panLeft && printed < maxVis) {
                    boolean mf = (i + 1) < lineLen;
                    boolean edgeInv = blkOff &&
                        ((panLeft > 0 && printed == 0) ||
                         (printed + 1 == maxVis && mf));
                    boolean charInv = wantInv || edgeInv;
                    if (charInv != inInv) {
                        HAL.consoleSetAttr(charInv ?
                            Constants.ATTR_INVERSE :
                            Constants.ATTR_NORMAL);
                        inInv = charInv;
                    }
                    HAL.consolePutc(ch);
                    printed++;
                }
                visCol++;
            }
        }

        if (inInv) {
            HAL.consoleSetAttr(Constants.ATTR_NORMAL);
        }
        if (printed < maxVis) {
            HAL.consoleClearEol();
        }
    }

    public static void renderAllLines() {
        if (isSplashScreen != 0) return;
        Buffer b = Buffer.get();
        for (int r = 0; r < activeTextRows; ++r) {
            renderLine(b.viewTopRow + r);
        }
        renderStatusBar();
        locateCursor();
    }

    private static String pad(String s, int len) {
        if (s == null) s = "";
        if (s.length() >= len) {
            return s.substring(0, len);
        }
        StringBuilder sb = new StringBuilder(s);
        while (sb.length() < len) {
            sb.append(' ');
        }
        return sb.toString();
    }

    public static void renderStatusBar() {
        Buffer b = Buffer.get();
        String baseName;
        if (b.currentFilename.isEmpty()) {
            baseName = "(Untitled)";
        } else {
            int slash = b.currentFilename.lastIndexOf('/');
            if (slash >= 0 && slash + 1 < b.currentFilename.length()) {
                baseName = b.currentFilename.substring(slash + 1);
            } else {
                baseName = b.currentFilename;
            }
        }

        String rawName = baseName;
        if (b.fileModified != 0) {
            if (rawName.length() > 13) rawName = rawName.substring(0, 13);
            rawName += "*";
        } else if (rawName.length() > 14) {
            rawName = rawName.substring(0, 14);
        }

        String geomStr;
        if (activeCols == Constants.COLS_120 &&
            activeRows == Constants.ROWS_40) {
            geomStr = "120x40";
        } else if (activeCols == Constants.COLS_80 &&
                   activeRows == Constants.ROWS_24) {
            geomStr = " 80x24";
        } else {
            geomStr = String.format("%3dx%-2d", activeCols, activeRows);
        }

        String fmtStr;
        if (b.isLoadingFile != 0) {
            fmtStr = "     ";
        } else if (b.fileFormat == Constants.FMT_CPM) {
            fmtStr = "CP/M ";
        } else {
            fmtStr = "Linux";
        }

        int blkMode = Block.getMode();
        String field4;
        if (isSplashScreen != 0) {
            field4 = "";
        } else if (blkMode == Constants.BLOCK_SELECTING) {
            int[] n = Block.getNormBounds();
            if (n[0] == n[2]) {
                int chars = Math.max(0, n[3] - n[1]);
                field4 = "Sel: " + chars + (chars == 1 ? " char" : " chars");
            } else {
                int lines = Math.max(0, n[2] - n[0]);
                if (n[3] > 0) lines++;
                else if (lines == 0) lines = 1;
                field4 = "Sel: " + lines + (lines == 1 ? " line" : " lines");
            }
        } else if (blkMode == Constants.BLOCK_SOLIDIFIED) {
            int[] n = Block.getNormBounds();
            if (n[0] == n[2]) {
                int chars = Math.max(0, n[3] - n[1]);
                if (chars == 1) {
                    field4 = "Block: 1 char";
                } else if (chars >= 100) {
                    field4 = "Block: " + chars + "c";
                } else {
                    field4 = "Block: " + chars + " chars";
                }
            } else {
                int lines = Math.max(0, n[2] - n[0]);
                if (n[3] > 0) lines++;
                else if (lines == 0) lines = 1;
                if (lines == 1) {
                    field4 = "Block: 1 line";
                } else if (lines >= 100) {
                    field4 = "Block: " + lines + "L";
                } else {
                    field4 = "Block: " + lines + " lines";
                }
            }
        } else if (b.viewLeftCol > 0) {
            field4 = "[Pan +" + b.viewLeftCol + "]";
        } else if (b.insertMode == 0) {
            field4 = "Overwrite mode";
        } else {
            field4 = "^K: Editor keys";
        }

        int visCol = Math.min(b.calcVisualCol(), 999);
        int curLine = Math.min(b.curRow + 1, 9999);
        int totDisp = Math.min(Math.max(b.lines.size(), 1), 9999);

        String field5;
        if (b.isLoadingFile != 0) {
            field5 = "Line    1/---- Col   0";
        } else {
            field5 = String.format("Line %4d/%-4d Col %-3d",
                                   curLine, totDisp, visCol);
        }

        String core = "| " + pad(rawName, 14) + " | " +
                      pad(geomStr, 6) + " | " +
                      pad(fmtStr, 5) + " | " +
                      pad(field4, 15) + " | " +
                      pad(field5, 22) + " |";

        int cols = activeCols;
        int leftPad = (cols > core.length()) ? (cols - core.length()) / 2 : 0;
        int rightPad = (cols > core.length() + leftPad) ?
                       cols - core.length() - leftPad : 0;

        StringBuilder fullBar = new StringBuilder();
        for (int i = 0; i < leftPad; ++i) fullBar.append(' ');
        if (core.length() <= cols) {
            fullBar.append(core);
        } else {
            fullBar.append(core.substring(0, cols));
        }
        for (int i = 0; i < rightPad; ++i) fullBar.append(' ');

        HAL.consoleLocate(activeRows, 1);
        HAL.consoleSetAttr(Constants.ATTR_INVERSE);
        HAL.consolePuts(fullBar.toString());
        HAL.consoleSetAttr(Constants.ATTR_NORMAL);
    }

    public static void renderCenteredTextBlock(List<String> lines,
                                               int blockWidth) {
        int availRows = (activeRows > 1) ? activeRows - 1 : 23;
        int lineCount = lines.size();
        int topRow = (availRows > lineCount) ?
                     ((availRows - lineCount) / 2) + 1 : 1;
        int leftCol = (activeCols > blockWidth) ?
                      ((activeCols - blockWidth) / 2) + 1 : 2;
        if (leftCol < 2) leftCol = 2;

        clearScreen();
        for (int r = 1; r <= availRows; ++r) {
            HAL.consoleLocate(r, 1);
            HAL.consolePutc('~');
            if (r >= topRow && r < topRow + lineCount) {
                String line = lines.get(r - topRow);
                if ("=".equals(line) || "-".equals(line)) {
                    char ch = line.charAt(0);
                    for (int c = 1; c < activeCols; ++c) {
                        HAL.consolePutc(ch);
                    }
                } else if (!line.isEmpty()) {
                    HAL.consoleLocate(r, leftCol);
                    HAL.consolePuts(line);
                }
            }
            HAL.consoleClearEol();
        }
        renderStatusBar();
    }

    public static void showAboutScreen() {
        int prevSplash = isSplashScreen;
        isSplashScreen = 1;
        HAL.consoleSetCursorVis(false);

        List<String> aboutLines = List.of(
            "               SE - Screen Editor",
            "       version 1.2.1 (2026-11-04) (Java)",
            "                 by Dean Jenkins",
            "",
            "  Google Antigravity 2.26.0 & Gemini 3.8 FLASH",
            "",
            "   Open source software under the MIT License",
            "",
            "            Press any key to continue"
        );

        while (true) {
            renderCenteredTextBlock(aboutLines, 48);
            int k = HAL.keyboardWaitKey();
            if (k == Constants.KEY_CTRL_P) {
                PluginManager.showPluginPalette();
                continue;
            }
            break;
        }

        clearScreen();
        isSplashScreen = prevSplash;
        if (prevSplash == 0) {
            HAL.consoleSetCursorVis(true);
            renderAllLines();
        }
    }

    public static void showMemInfoScreen() {
        int prevSplash = isSplashScreen;
        isSplashScreen = 1;
        HAL.consoleSetCursorVis(false);

        long maxMem = Runtime.getRuntime().maxMemory() / 1024;
        long totalMem = Runtime.getRuntime().totalMemory() / 1024;
        long freeMem = Runtime.getRuntime().freeMemory() / 1024;

        List<String> memLines = List.of(
            "          SE - Extended Memory Map",
            "",
            "       JVM Heap Max:   " + maxMem + " KB",
            "       JVM Heap Total: " + totalMem + " KB",
            "       JVM Heap Free:  " + freeMem + " KB",
            "",
            "          Press any key to continue"
        );

        while (true) {
            renderCenteredTextBlock(memLines, 46);
            int k = HAL.keyboardWaitKey();
            if (k == Constants.KEY_CTRL_P) {
                PluginManager.showPluginPaletteCtx(3);
                continue;
            }
            break;
        }

        clearScreen();
        isSplashScreen = prevSplash;
        if (prevSplash == 0) {
            HAL.consoleSetCursorVis(true);
            renderAllLines();
        }
    }

    public static void showHelpScreen() {
        int prevSplash = isSplashScreen;
        isSplashScreen = 1;
        HAL.consoleSetCursorVis(false);

        List<String> helpLines = List.of(
            "=",
            "                               EDITOR MODE KEYS",
            "=",
            "  FILE & SYSTEM:",
            "    Ctrl+O           Open file screen        " +
            "Ctrl+S          Save file screen",
            "    Ctrl+W           Close file to splash    " +
            "Ctrl+Q          Quit to OS",
            "    Ctrl+K           Help / Solidify block   " +
            "Ctrl+P          Plugins pop-up",
            "    Ctrl+Y           Beautify text",
            "  NAVIGATION & SEARCH:",
            "    Arrow Keys       Move Up/Down/Left/Right " +
            "Ctrl+A / Home   Start of line",
            "    Ctrl+U / PgUp    Page Up                 " +
            "Ctrl+E / End    End of line",
            "    Ctrl+V / PgDn    Page Down               " +
            "Ctrl+T / ^Home  Top of file",
            "    Ctrl+L           Goto line number        " +
            "Ctrl+G / ^End   Bottom of file",
            "    Ctrl+F           Find text               " +
            "Ctrl+N          Find next",
            "    Ctrl+R           Search and Replace      " +
            "Ctrl+I / Tab    Toggle find case",
            "  EDITING & BLOCK:",
            "    Insert           Toggle Insert/Overwrite " +
            "Enter           New line / Lock",
            "    ASCII 32..126    Insert/Overwrite text   " +
            "Backspace       Delete left / join",
            "    Delete / Ctrl+D  Delete char or block    " +
            "Ctrl+B          Start/Toggle block",
            "    Ctrl+C / Ctrl+X  Copy / Move block       " +
            "ESC             Clear block",
            "-",
            "                          Press any key to continue"
        );

        while (true) {
            renderCenteredTextBlock(helpLines, 78);
            int k = HAL.keyboardWaitKey();
            if (k == Constants.KEY_CTRL_P) {
                PluginManager.showPluginPalette();
                continue;
            }
            break;
        }

        clearScreen();
        isSplashScreen = prevSplash;
        if (prevSplash == 0) {
            HAL.consoleSetCursorVis(true);
            renderAllLines();
        }
    }

    public static void showConfigScreen() {
        int prevSplash = isSplashScreen;
        isSplashScreen = 1;
        HAL.consoleSetCursorVis(false);
        boolean cfgSaved = false;

        while (true) {
            int cols = activeCols;
            int titlePad = Math.max(1, (cols - 1 - 32) / 2);
            int optPad = Math.max(1, (cols - 59) / 2);
            int footPad = Math.max(1, ((cols - 1 - 49) / 2) - 1);

            Config cfg = Config.get();
            String statusVal;
            if (cfgSaved) {
                statusVal = "[Saved to local drive (SE.CFG)]";
            } else if (cfg.configLoaded) {
                statusVal = "[Loaded from local drive (SE.CFG)]";
            } else {
                statusVal = "[Default (No SE.CFG found)]";
            }

            String geomVal = (cfg.screenMode == Constants.MODE_120X40)
                ? "[120x40 (Modern Default)]"
                : (cfg.screenMode == Constants.MODE_NATIVE)
                    ? "[Native (Dynamic Console)]"
                    : "[80x24 (Classic Terminal)]";

            String ramVal = (cfg.ramdriveMode == Constants.RAMDRV_OVERWRITE)
                ? "[Overwrite]"
                : (cfg.ramdriveMode == Constants.RAMDRV_HIBERNATE)
                    ? "[Hibernate]" : "[Protected]";

            String linesVal = (cfg.linesMode != 0)
                ? "[32K (32,768 Lines)]" : "[16K (16,384 Lines)]";

            String tabVal = (cfg.tabWidth == 8)
                ? "[8 Spaces (Default)]" : "[4 Spaces]";

            String plugVal = "[Builtin]";

            StringBuilder sbTitle = new StringBuilder();
            for (int i = 0; i < titlePad; ++i) sbTitle.append(' ');
            sbTitle.append("SE - Screen Editor Configuration");

            StringBuilder sbOpt = new StringBuilder();
            for (int i = 0; i < optPad; ++i) sbOpt.append(' ');
            String optPrefix = sbOpt.toString();

            StringBuilder sbFoot = new StringBuilder();
            for (int i = 0; i < footPad; ++i) sbFoot.append(' ');
            sbFoot.append("[1-5]=Toggle Option   [S]=Save Config   [ESC]=Exit");

            List<String> cfgLines = List.of(
                sbTitle.toString(),
                "",
                optPrefix + "Config Status      : " + statusVal,
                "",
                optPrefix + "1. Screen Geometry : " + geomVal,
                optPrefix + "2. RAM Drive Mode   : " + ramVal,
                optPrefix + "3. Max Doc Lines   : " + linesVal,
                optPrefix + "4. Tab Width       : " + tabVal,
                optPrefix + "5. Plugin Manager  : " + plugVal,
                "",
                sbFoot.toString()
            );

            int bw = (activeCols > 2) ? activeCols - 2 : 78;
            renderCenteredTextBlock(cfgLines, bw);

            int k = HAL.keyboardWaitKey();
            if (k == Constants.KEY_ESC || k == Constants.KEY_ENTER ||
                k == 'q' || k == 'Q') {
                break;
            }
            if (k == Constants.KEY_CTRL_P) {
                PluginManager.showPluginPaletteCtx(2);
                continue;
            }
            if (k == '1') {
                clearScreen();
                cfg.screenMode = (cfg.screenMode == Constants.MODE_80X24) ?
                    Constants.MODE_120X40 : Constants.MODE_80X24;
                Editor.syncGeometry();
            } else if (k == '2') {
                if (cfg.ramdriveMode == Constants.RAMDRV_PROTECTED) {
                    cfg.ramdriveMode = Constants.RAMDRV_HIBERNATE;
                } else if (cfg.ramdriveMode == Constants.RAMDRV_HIBERNATE) {
                    cfg.ramdriveMode = Constants.RAMDRV_OVERWRITE;
                } else {
                    cfg.ramdriveMode = Constants.RAMDRV_PROTECTED;
                }
            } else if (k == '3') {
                cfg.linesMode = (cfg.linesMode != 0) ? 0 : 1;
            } else if (k == '4') {
                cfg.tabWidth = (cfg.tabWidth == 4) ? 8 : 4;
            } else if (k == 's' || k == 'S') {
                cfg.save();
                cfgSaved = true;
            }
        }

        clearScreen();
        isSplashScreen = prevSplash;
        if (prevSplash == 0) {
            HAL.consoleSetCursorVis(true);
            renderAllLines();
        }
    }

    public static void showSplashScreen() {
        isSplashScreen = 1;
        HAL.consoleSetCursorVis(false);
        boolean needRender = true;

        while (exitFlag == 0) {
            if (HAL.getResizePending()) {
                HAL.clearResizePending();
                clearScreen();
                Editor.applyWinch();
                needRender = true;
            }

            if (needRender) {
                Config cfg = Config.get();
                String screenLine = (cfg.screenMode == Constants.MODE_120X40)
                    ? "Active Screen : [120x40 (Modern Default)]"
                    : (cfg.screenMode == Constants.MODE_NATIVE)
                        ? "Active Screen : [Native (Dynamic Console)]"
                        : "Active Screen : [80x24 (Classic Terminal)]";

                String ramLine = "RAM Drive     : [None Detected]";
                String plugLine = "Plugin System : [Builtin]";
                String linesLine = (cfg.linesMode != 0)
                    ? "Max Lines     : [32,768 lines]"
                    : "Max Lines     : [16,384 lines]";

                List<String> splashLines = List.of(
                    "           SE - Screen Editor",
                    "",
                    "  type   [E]  or  [Enter] to edit",
                    "  type   [N]              to new file",
                    "  type   [O]  or  [^O]    to open file",
                    "  type   [S]  or  [^S]    to save file",
                    "  type   [W]  or  [^W]    to close file",
                    "  type   [L]  or  [^L]    to goto line",
                    "  type   [A]              for about",
                    "  type   [M]              for memory info",
                    "  type   [P]              for plugins",
                    "  type   [^P]             for context plugin menu",
                    "  type   [C]              to configure",
                    "  type   [1]              set 80x24",
                    "  type   [2]              set 120x40",
                    "  type   [3]              set native",
                    "  type   [Q]  or  [^Q]    to exit",
                    "",
                    screenLine,
                    ramLine,
                    plugLine,
                    linesLine
                );

                renderCenteredTextBlock(splashLines, 40);
                needRender = false;
            }

            int k = HAL.keyboardWaitKey();
            if (k == 'e' || k == 'E' || k == Constants.KEY_ENTER) {
                Editor.constrainCursorViewport();
                clearScreen();
                HAL.consoleSetCursorVis(true);
                isSplashScreen = 0;
                renderAllLines();
                return;
            } else if (k == 'n' || k == 'N') {
                Buffer.get().resetEmpty();
                clearScreen();
                HAL.consoleSetCursorVis(true);
                isSplashScreen = 0;
                renderAllLines();
                return;
            } else if (k == 'w' || k == 'W' || k == Constants.KEY_CTRL_W) {
                if (UIModal.confirmSaveChanges() !=
                    Constants.MODAL_RES_CANCEL) {
                    Buffer.get().resetEmpty();
                }
                isSplashScreen = 1;
                HAL.consoleSetCursorVis(false);
                needRender = true;
            } else if (k == 'l' || k == 'L' || k == Constants.KEY_CTRL_L) {
                int line = UIModal.promptGotoLine();
                if (line > 0) {
                    Editor.jumpToLine(line);
                    clearScreen();
                    HAL.consoleSetCursorVis(true);
                    isSplashScreen = 0;
                    renderAllLines();
                    return;
                }
                isSplashScreen = 1;
                HAL.consoleSetCursorVis(false);
                needRender = true;
            } else if (k == '1') {
                clearScreen();
                Config.get().screenMode = Constants.MODE_80X24;
                setDims(Constants.ROWS_24, Constants.COLS_80);
                Editor.constrainCursorViewport();
                needRender = true;
            } else if (k == '2') {
                clearScreen();
                Config.get().screenMode = Constants.MODE_120X40;
                setDims(Constants.ROWS_40, Constants.COLS_120);
                Editor.constrainCursorViewport();
                needRender = true;
            } else if (k == '3') {
                clearScreen();
                Config.get().screenMode = Constants.MODE_NATIVE;
                Editor.applyWinch();
                needRender = true;
            } else if (k == 'q' || k == 'Q' || k == Constants.KEY_CTRL_Q) {
                Buffer b = Buffer.get();
                if (b.fileModified != 0) {
                    Editor.constrainCursorViewport();
                    clearScreen();
                    isSplashScreen = 0;
                    HAL.consoleSetCursorVis(true);
                    renderAllLines();
                    if (UIModal.confirmSaveChanges() !=
                        Constants.MODAL_RES_CANCEL) {
                        exitFlag = 1;
                        return;
                    }
                    renderAllLines();
                    return;
                } else {
                    exitFlag = 1;
                    return;
                }
            } else if (k == 'm' || k == 'M') {
                showMemInfoScreen();
                isSplashScreen = 1;
                HAL.consoleSetCursorVis(false);
                needRender = true;
            } else if (k == 'a' || k == 'A') {
                showAboutScreen();
                isSplashScreen = 1;
                HAL.consoleSetCursorVis(false);
                needRender = true;
            } else if (k == 'p' || k == 'P' || k == Constants.KEY_CTRL_Z) {
                PluginManager.pluginManagerUI();
                isSplashScreen = 1;
                HAL.consoleSetCursorVis(false);
                needRender = true;
            } else if (k == Constants.KEY_CTRL_P) {
                PluginManager.showPluginPaletteCtx(1);
                isSplashScreen = 1;
                HAL.consoleSetCursorVis(false);
                needRender = true;
            } else if (k == 'c' || k == 'C') {
                showConfigScreen();
                isSplashScreen = 1;
                HAL.consoleSetCursorVis(false);
                needRender = true;
            } else if (k == 'o' || k == 'O' || k == Constants.KEY_CTRL_O) {
                int res = UIModal.confirmSaveChanges();
                if (res != Constants.MODAL_RES_CANCEL) {
                    String fname = UIBrowser.openDialog();
                    if (fname != null && !fname.isEmpty()) {
                        FileIO.load(fname);
                        int tgt = UIBrowser.targetLine;
                        if (tgt > 0) {
                            UIBrowser.targetLine = 0;
                            Editor.jumpToLine(tgt);
                        }
                        clearScreen();
                        HAL.consoleSetCursorVis(true);
                        isSplashScreen = 0;
                        renderAllLines();
                        return;
                    }
                }
                isSplashScreen = 1;
                HAL.consoleSetCursorVis(false);
                needRender = true;
            } else if (k == 's' || k == 'S' || k == Constants.KEY_CTRL_S) {
                String fname = UIBrowser.saveDialog();
                if (fname != null && !fname.isEmpty()) {
                    FileIO.save(fname, Buffer.get().fileFormat);
                    UIModal.alert("Save Complete",
                                  "Document saved to disk.", "");
                }
                isSplashScreen = 1;
                HAL.consoleSetCursorVis(false);
                needRender = true;
            }
        }
    }
}
