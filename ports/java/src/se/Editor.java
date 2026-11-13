// Editor.java - Core navigation, text mutation, and key dispatch for SE Java
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

package se;

public final class Editor {
    private Editor() {}

    public static void syncGeometry() {
        UIRender.syncGeometry();
    }

    public static void constrainCursorViewport() {
        int rows = UIRender.activeRows;
        int cols = UIRender.activeCols;
        int tRows = Math.max(1, UIRender.activeTextRows);

        Buffer b = Buffer.get();
        int tot = b.lines.size();
        if (tot == 0) return;

        boolean changed = false;
        if (b.curRow >= tot) {
            b.curRow = tot - 1;
            changed = true;
        }
        if (b.curRow < b.viewTopRow) {
            b.curRow = Math.min(b.viewTopRow, tot - 1);
            changed = true;
        } else if (b.curRow >= b.viewTopRow + tRows) {
            b.curRow = Math.min(b.viewTopRow + tRows - 1, tot - 1);
            changed = true;
        }

        if (changed) {
            b.unpackLine(b.curRow);
            b.adjustColToTarget();
        }
        updateHorizontalPan(cols);
    }

    public static void applyWinch() {
        Config cfg = Config.get();
        int[] nd = HAL.getNativeSize();
        int nr = nd[0], nc = nd[1];

        if (cfg.screenMode == Constants.MODE_NATIVE) {
            int r = (nr >= Constants.ROWS_24) ? nr : Constants.ROWS_24;
            int c = (nc >= Constants.COLS_80) ? nc : Constants.COLS_80;
            UIRender.setDims(r, c);
        } else if (cfg.screenMode == Constants.MODE_120X40) {
            UIRender.setDims(Constants.ROWS_40, Constants.COLS_120);
        } else {
            UIRender.setDims(Constants.ROWS_24, Constants.COLS_80);
        }
        constrainCursorViewport();
    }

    public static void jumpToLine(int target) {
        if (target <= 0) return;
        Buffer b = Buffer.get();
        b.packLine(b.curRow);

        int tRows = Math.max(1, UIRender.activeTextRows);
        int tot = Math.max(1, b.lines.size());
        int clamped = Math.min(target, tot);
        int newRow = clamped - 1;

        b.curRow = newRow;
        b.curCol = 0;
        b.targetVisCol = 0;
        b.viewLeftCol = 0;

        if (newRow < b.viewTopRow || newRow >= b.viewTopRow + tRows) {
            b.viewTopRow = Math.max(0, newRow - (tRows / 2));
        }
        b.unpackLine(newRow);
        UIRender.renderAllLines();
    }

    public static int updateHorizontalPan(int cols) {
        Buffer b = Buffer.get();
        int visCol = b.calcVisualCol();
        int panStep = 40;
        int oldPan = b.viewLeftCol;
        int viewRight = b.viewLeftCol + cols;

        if (viewRight > 0 && visCol == viewRight - 1 &&
            b.curCol < b.activeLineBuf.length() &&
            (b.curCol + 1) < b.activeLineBuf.length()) {
            b.viewLeftCol += panStep;
            viewRight = b.viewLeftCol + cols;
        }

        while (visCol >= viewRight) {
            b.viewLeftCol += panStep;
            viewRight = b.viewLeftCol + cols;
        }

        if (b.viewLeftCol + cols > Constants.MAX_LINE_CHARS) {
            if (Constants.MAX_LINE_CHARS > cols) {
                b.viewLeftCol = Constants.MAX_LINE_CHARS - cols;
            } else {
                b.viewLeftCol = 0;
            }
        }

        if (b.viewLeftCol > 0 && visCol <= b.viewLeftCol) {
            if (visCol > 0) {
                b.viewLeftCol = ((visCol - 1) / panStep) * panStep;
            } else {
                b.viewLeftCol = 0;
            }
        }

        return (b.viewLeftCol != oldPan) ? 1 : 0;
    }

    public static void moveUp() {
        Buffer b = Buffer.get();
        if (b.curRow > 0) {
            b.packLine(b.curRow);
            b.curRow--;
            if (b.curRow < b.viewTopRow) {
                b.viewTopRow = b.curRow;
            }
            b.unpackLine(b.curRow);
            b.adjustColToTarget();
            Block.updateSelectionEndpoint();
            UIRender.renderAllLines();
        }
    }

    public static void moveDown() {
        Buffer b = Buffer.get();
        if (b.curRow + 1 < b.lines.size()) {
            b.packLine(b.curRow);
            b.curRow++;
            int tRows = UIRender.activeTextRows;
            if (b.curRow >= b.viewTopRow + tRows) {
                b.viewTopRow = b.curRow + 1 - tRows;
            }
            b.unpackLine(b.curRow);
            b.adjustColToTarget();
            Block.updateSelectionEndpoint();
            UIRender.renderAllLines();
        } else {
            UIRender.renderStatusBar();
            UIRender.locateCursor();
        }
    }

    public static void moveLeft() {
        Buffer b = Buffer.get();
        if (b.curCol > 0) {
            b.curCol--;
            b.targetVisCol = b.calcVisualCol();
            Block.updateSelectionEndpoint();
            if (updateHorizontalPan(UIRender.activeCols) != 0 ||
                Block.getMode() == Constants.BLOCK_SELECTING) {
                UIRender.renderAllLines();
            } else {
                UIRender.renderStatusBar();
                UIRender.locateCursor();
            }
        } else if (b.curRow > 0) {
            b.packLine(b.curRow);
            int newRow = b.curRow - 1;
            boolean scrolled = false;
            b.curRow = newRow;
            if (newRow < b.viewTopRow) {
                b.viewTopRow = newRow;
                scrolled = true;
            }
            b.unpackLine(newRow);
            b.curCol = b.activeLineBuf.length();
            b.targetVisCol = b.calcVisualCol();
            Block.updateSelectionEndpoint();
            if (updateHorizontalPan(UIRender.activeCols) != 0 || scrolled ||
                Block.getMode() == Constants.BLOCK_SELECTING) {
                UIRender.renderAllLines();
            } else {
                UIRender.renderStatusBar();
                UIRender.locateCursor();
            }
        } else {
            UIRender.renderStatusBar();
            UIRender.locateCursor();
        }
    }

    public static void moveRight() {
        Buffer b = Buffer.get();
        int lineLen = b.activeLineBuf.length();
        int tot = b.lines.size();
        if (b.curCol < lineLen) {
            b.curCol++;
            b.targetVisCol = b.calcVisualCol();
            Block.updateSelectionEndpoint();
            if (updateHorizontalPan(UIRender.activeCols) != 0 ||
                Block.getMode() == Constants.BLOCK_SELECTING) {
                UIRender.renderAllLines();
            } else {
                UIRender.renderStatusBar();
                UIRender.locateCursor();
            }
        } else if (b.curRow + 1 < tot) {
            b.packLine(b.curRow);
            int newRow = b.curRow + 1;
            int tRows = Math.max(1, UIRender.activeTextRows);
            boolean scrolled = false;
            b.curRow = newRow;
            b.curCol = 0;
            b.targetVisCol = 0;
            if (newRow >= b.viewTopRow + tRows) {
                b.viewTopRow = newRow + 1 - tRows;
                scrolled = true;
            }
            b.unpackLine(newRow);
            Block.updateSelectionEndpoint();
            if (updateHorizontalPan(UIRender.activeCols) != 0 || scrolled ||
                Block.getMode() == Constants.BLOCK_SELECTING) {
                UIRender.renderAllLines();
            } else {
                UIRender.renderStatusBar();
                UIRender.locateCursor();
            }
        } else {
            UIRender.renderStatusBar();
            UIRender.locateCursor();
        }
    }

    public static void pageUp() {
        Buffer b = Buffer.get();
        int tRows = Math.max(1, UIRender.activeTextRows);
        int jump = Math.max(1, tRows - 1);
        b.packLine(b.curRow);
        b.curRow = Math.max(0, b.curRow - jump);
        b.viewTopRow = Math.max(0, b.viewTopRow - jump);
        b.unpackLine(b.curRow);
        b.adjustColToTarget();
        Block.updateSelectionEndpoint();
        UIRender.renderAllLines();
    }

    public static void pageDown() {
        Buffer b = Buffer.get();
        int tRows = Math.max(1, UIRender.activeTextRows);
        int jump = Math.max(1, tRows - 1);
        int maxRow = Math.max(0, b.lines.size() - 1);
        b.packLine(b.curRow);
        b.curRow = Math.min(maxRow, b.curRow + jump);
        b.viewTopRow = Math.min(maxRow, b.viewTopRow + jump);
        b.unpackLine(b.curRow);
        b.adjustColToTarget();
        Block.updateSelectionEndpoint();
        UIRender.renderAllLines();
    }

    public static void doCtrlAHome() {
        Buffer b = Buffer.get();
        b.curCol = 0;
        b.targetVisCol = 0;
        Block.updateSelectionEndpoint();
        if (updateHorizontalPan(UIRender.activeCols) != 0) {
            UIRender.renderAllLines();
        } else {
            UIRender.renderStatusBar();
            UIRender.locateCursor();
        }
    }

    public static void doCtrlEEnd() {
        Buffer b = Buffer.get();
        String line = b.getLineText(b.curRow);
        b.curCol = line.length();
        b.targetVisCol = b.calcVisualCol();
        Block.updateSelectionEndpoint();
        if (updateHorizontalPan(UIRender.activeCols) != 0) {
            UIRender.renderAllLines();
        } else {
            UIRender.renderStatusBar();
            UIRender.locateCursor();
        }
    }

    public static void doCtrlTTop() {
        jumpToLine(1);
    }

    public static void doCtrlGBottom() {
        Buffer b = Buffer.get();
        jumpToLine(b.lines.size());
    }

    public static void insertChar(char c) {
        Buffer b = Buffer.get();
        int row = b.curRow;
        if (b.insertMode != 0) {
            if (b.activeLineBuf.length() >= Constants.MAX_INPUT_CHARS) {
                return;
            }
            int col = Math.min(b.curCol, b.activeLineBuf.length());
            b.activeLineBuf.insert(col, c);
            b.curCol = col + 1;
        } else {
            int col = b.curCol;
            if (col >= Constants.MAX_INPUT_CHARS) {
                return;
            }
            if (col == b.activeLineBuf.length()) {
                b.activeLineBuf.append(c);
            } else if (col < b.activeLineBuf.length()) {
                b.activeLineBuf.setCharAt(col, c);
            }
            b.curCol = col + 1;
        }
        b.activeLineDirty = true;
        b.fileModified = 1;
        b.targetVisCol = b.calcVisualCol();

        int cols = UIRender.activeCols;
        if (updateHorizontalPan(cols) != 0) {
            UIRender.renderAllLines();
        } else {
            UIRender.renderLine(row);
            UIRender.renderStatusBar();
            UIRender.locateCursor();
        }
    }

    public static void doEnterSplit() {
        Config cfg = Config.get();
        Buffer b = Buffer.get();
        int cr = b.curRow;
        int cc = b.curCol;
        String line = b.activeLineBuf.toString();

        StringBuilder indent = new StringBuilder();
        if (cfg.autoIndent) {
            int limit = Math.min(cc, line.length());
            for (int i = 0; i < limit; ++i) {
                char ch = line.charAt(i);
                if (ch == ' ' || ch == '\t') {
                    indent.append(ch);
                } else {
                    break;
                }
            }
        }

        String tail = (cc < line.length()) ? line.substring(cc) : "";
        String nextLine = indent.toString() + tail;

        int col = Math.min(cc, b.activeLineBuf.length());
        b.activeLineBuf.setLength(col);
        b.activeLineDirty = true;
        b.packLine(cr);

        if (b.insertLineAt(cr + 1, nextLine) == 0) {
            int tRows = UIRender.activeTextRows;
            int newRow = cr + 1;
            b.curRow = newRow;
            if (newRow >= b.viewTopRow + tRows) {
                b.viewTopRow = newRow + 1 - tRows;
            }
            b.curCol = indent.length();
            b.fileModified = 1;
            b.unpackLine(newRow);
            b.targetVisCol = b.calcVisualCol();
            updateHorizontalPan(UIRender.activeCols);
            UIRender.renderAllLines();
        }
    }

    public static void doBackspace() {
        Buffer b = Buffer.get();
        int cr = b.curRow;
        int cc = b.curCol;
        int cols = UIRender.activeCols;

        if (cc > 0) {
            int col = Math.min(cc, b.activeLineBuf.length());
            if (col > 0) {
                b.activeLineBuf.deleteCharAt(col - 1);
                b.curCol = col - 1;
                b.activeLineDirty = true;
                b.fileModified = 1;
                b.targetVisCol = b.calcVisualCol();
                if (updateHorizontalPan(cols) != 0) {
                    UIRender.renderAllLines();
                } else {
                    UIRender.renderLine(cr);
                    UIRender.renderStatusBar();
                    UIRender.locateCursor();
                }
            }
        } else if (cr > 0) {
            // Join with previous line
            b.packLine(cr);
            String prevText = b.getLineText(cr - 1);
            String curText = b.getLineText(cr);
            int prevLen = prevText.length();
            String joined = prevText + curText;

            b.lines.set(cr - 1, joined);
            b.deleteLineAt(cr);
            b.curRow = cr - 1;
            b.curCol = prevLen;
            if (b.curRow < b.viewTopRow) {
                b.viewTopRow = b.curRow;
            }
            b.fileModified = 1;
            b.unpackLine(b.curRow);
            b.targetVisCol = b.calcVisualCol();
            updateHorizontalPan(cols);
            UIRender.renderAllLines();
        }
    }

    public static void doDelete() {
        Buffer b = Buffer.get();
        int cr = b.curRow;
        int cc = b.curCol;
        int cols = UIRender.activeCols;

        if (cc < b.activeLineBuf.length()) {
            b.activeLineBuf.deleteCharAt(cc);
            b.activeLineDirty = true;
            b.fileModified = 1;
            b.targetVisCol = b.calcVisualCol();
            UIRender.renderLine(cr);
            UIRender.renderStatusBar();
            UIRender.locateCursor();
        } else if (cr + 1 < b.lines.size()) {
            // Join with next line
            b.packLine(cr);
            String curText = b.getLineText(cr);
            String nextText = b.getLineText(cr + 1);
            String joined = curText + nextText;

            b.lines.set(cr, joined);
            b.deleteLineAt(cr + 1);
            b.fileModified = 1;
            b.unpackLine(cr);
            b.targetVisCol = b.calcVisualCol();
            updateHorizontalPan(cols);
            UIRender.renderAllLines();
        }
    }

    private static void jumpAndHighlightMatch(int mRow, int mCol, int qlen) {
        Buffer b = Buffer.get();
        int tRows = Math.max(1, UIRender.activeTextRows);
        b.curRow = mRow;
        b.curCol = mCol + qlen;
        if (b.curRow < b.viewTopRow || b.curRow >= b.viewTopRow + tRows) {
            int half = tRows / 2;
            b.viewTopRow = (mRow > half) ? (mRow - half) : 0;
        }
        b.unpackLine(mRow);
        Block.setBlockBounds(Constants.BLOCK_SOLIDIFIED, mRow, mCol,
                             mRow, mCol + qlen);
        b.targetVisCol = b.calcVisualCol();
        updateHorizontalPan(UIRender.activeCols);
    }

    public static boolean doCtrlFFind() {
        String prefill = Block.getSelectedText();
        if (prefill.length() > 28) prefill = prefill.substring(0, 28);
        String entered = Search.promptSearch(false, prefill);
        if (entered == null) {
            UIRender.renderAllLines();
            return false;
        }
        String query;
        if (entered.isEmpty()) {
            query = Search.getLastQuery();
        } else {
            Search.setLastQuery(entered);
            Search.setHadPreviousMatch(false);
            query = entered;
        }
        if (query.isEmpty()) {
            UIRender.renderAllLines();
            return false;
        }
        Buffer b = Buffer.get();
        int[] f = Search.findNextBounded(query, b.curRow, b.curCol,
                                         b.curRow, b.curCol);
        if (f != null) {
            Search.setHadPreviousMatch(true);
            jumpAndHighlightMatch(f[0], f[1], query.length());
            UIRender.renderAllLines();
            return true;
        }
        if (Search.getHadPreviousMatch()) {
            UIModal.alert("Search Completed", "Search completed.", "");
            UIRender.renderAllLines();
            return false;
        }
        Block.cancelBlock();
        UIRender.renderAllLines();
        UIModal.alert("Pattern Not Found", "Pattern not found.", "");
        UIRender.renderAllLines();
        return false;
    }

    public static void doCtrlNNext() {
        String q = Search.getLastQuery();
        if (q.isEmpty()) {
            doCtrlFFind();
            return;
        }
        Buffer b = Buffer.get();
        int startCol = b.curCol + 1;
        int stopRow = b.curRow;
        int stopCol = b.curCol;
        if (Block.getMode() == Constants.BLOCK_SOLIDIFIED) {
            int[] n = Block.getNormBounds();
            if (b.curRow == n[0]) {
                stopRow = n[0];
                stopCol = n[1];
                startCol = n[1] + 1;
            }
        }
        int[] f = Search.findNextBounded(q, b.curRow, startCol,
                                         stopRow, stopCol);
        if (f != null) {
            Search.setHadPreviousMatch(true);
            jumpAndHighlightMatch(f[0], f[1], q.length());
            UIRender.renderAllLines();
        } else if (Search.getHadPreviousMatch()) {
            UIModal.alert("Search Completed", "Search completed.", "");
            UIRender.renderAllLines();
        } else {
            Block.cancelBlock();
            UIRender.renderAllLines();
            UIModal.alert("Pattern Not Found", "Pattern not found.", "");
            UIRender.renderAllLines();
        }
    }

    public static void doCtrlPPrev() {
        String q = Search.getLastQuery();
        if (q.isEmpty()) {
            doCtrlFFind();
            return;
        }
        Buffer b = Buffer.get();
        int startRow = b.curRow;
        int startCol = b.curCol - 1;
        int stopRow = b.curRow;
        int stopCol = b.curCol;
        if (Block.getMode() == Constants.BLOCK_SOLIDIFIED) {
            int[] n = Block.getNormBounds();
            if (b.curRow == n[0]) {
                stopRow = n[0];
                stopCol = n[1];
                startCol = n[1] - 1;
            }
        }
        int tot = b.lines.size();
        if (startCol < 0) {
            if (startRow > 0) {
                startRow--;
            } else {
                startRow = (tot > 0) ? tot - 1 : 0;
            }
            startCol = 9999;
        }
        int[] f = Search.findPrevBounded(q, startRow, startCol,
                                         stopRow, stopCol);
        if (f != null) {
            Search.setHadPreviousMatch(true);
            jumpAndHighlightMatch(f[0], f[1], q.length());
            UIRender.renderAllLines();
        } else if (Search.getHadPreviousMatch()) {
            UIModal.alert("Search Completed", "Search completed.", "");
            UIRender.renderAllLines();
        } else {
            Block.cancelBlock();
            UIRender.renderAllLines();
            UIModal.alert("Pattern Not Found", "Pattern not found.", "");
            UIRender.renderAllLines();
        }
    }

    private static void replaceDoneAlert(int count) {
        UIModal.alert("Replace Done",
                      "Replace done: " + count + " replacement(s).", "");
        UIRender.renderAllLines();
    }

    public static void doCtrlRReplace() {
        if (!doCtrlFFind()) return;
        String rep = Search.promptSearch(true, "");
        if (rep == null) {
            UIRender.renderAllLines();
            return;
        }
        Search.setLastReplace(rep);

        String q = Search.getLastQuery();
        int qlen = q.length();
        int rlen = rep.length();
        boolean replaceAll = false;
        boolean forward = true;
        int count = 0;
        Buffer b = Buffer.get();

        int curR = b.curRow;
        int curC = b.curCol;
        if (Block.getMode() == Constants.BLOCK_SOLIDIFIED) {
            int[] n = Block.getNormBounds();
            curR = n[0];
            curC = n[1];
        } else {
            curC = (curC >= qlen) ? curC - qlen : 0;
        }
        int origR = curR;
        int origC = curC;

        while (true) {
            int[] m = forward
                ? Search.findNextBounded(q, curR, curC, origR, origC)
                : Search.findPrevBounded(q, curR, curC, origR, origC);
            if (m == null) break;
            int mr = m[0];
            int mc = m[1];
            jumpAndHighlightMatch(mr, mc, qlen);
            UIRender.renderAllLines();

            boolean doRep = true;
            boolean skipAdvance = false;
            if (!replaceAll) {
                int[] dims = HAL.getSize();
                int width = 50;
                int height = 7;
                int top = (dims[0] > height) ?
                          ((dims[0] - height) / 2) + 1 : 1;
                int left = (dims[1] > width) ?
                           ((dims[1] - width) / 2) + 1 : 1;
                HAL.consoleSetCursorVis(false);
                UIModal.drawFrame(top, left, width, height,
                                  "Replace Confirmation");
                UIModal.drawRowCentered(top + 3, left, width,
                                        "Pattern matched");
                UIModal.drawRowCentered(top + 4, left, width,
                                        "Replace this occurrence?");
                UIModal.drawRowCentered(top + 5, left, width,
                    "[Y]es  [N]o  [A]ll  [R]everse   [ESC]=Cancel");
                HAL.consoleLocate(top + 4, left + 36);
                HAL.consoleSetCursorVis(true);
                HAL.consoleFlush();
                while (true) {
                    int k = HAL.keyboardWaitKey();
                    if (k == 'y' || k == 'Y' || k == Constants.KEY_ENTER) {
                        doRep = true;
                        break;
                    } else if (k == 'n' || k == 'N') {
                        doRep = false;
                        break;
                    } else if (k == 'a' || k == 'A') {
                        replaceAll = true;
                        doRep = true;
                        forward = true;
                        break;
                    } else if (k == 'r' || k == 'R' || k == 'p' ||
                               k == 'P') {
                        forward = !forward;
                        curR = mr;
                        curC = forward ? mc + 1 : (mc > 0 ? mc - 1 : 0);
                        doRep = false;
                        skipAdvance = true;
                        break;
                    } else if (k == Constants.KEY_ESC || k == 'q' ||
                               k == 'Q') {
                        Block.cancelBlock();
                        UIRender.renderAllLines();
                        replaceDoneAlert(count);
                        return;
                    }
                }
            }

            if (doRep) {
                String line = b.getLineText(mr);
                if (line.length() - qlen + rlen <= Constants.MAX_INPUT_CHARS) {
                    String newLine = line.substring(0, mc) + rep +
                                     line.substring(mc + qlen);
                    b.lines.set(mr, newLine);
                    b.unpackLine(mr);
                    b.fileModified = 1;
                    count++;
                    curR = mr;
                    curC = forward ? mc + rlen : (mc > 0 ? mc - 1 : 0);
                } else {
                    curR = mr;
                    curC = forward ? mc + 1 : (mc > 0 ? mc - 1 : 0);
                }
            } else if (!skipAdvance) {
                curR = mr;
                curC = forward ? mc + 1 : (mc > 0 ? mc - 1 : 0);
            }
            if (count > 10000) break;
        }

        Block.cancelBlock();
        UIRender.renderAllLines();
        replaceDoneAlert(count);
    }

    public static void doBlockMenuPopup() {
        int mode = Block.getMode();
        if (mode == Constants.BLOCK_OFF) {
            UIRender.showHelpScreen();
            return;
        }

        int[] n = Block.getNormBounds();
        int sr = n[0], sc = n[1], er = n[2], ec = n[3];

        int width = Constants.MODAL_BOX_WIDTH;
        int height = 7;
        int[] dims = HAL.getSize();
        int activeRows = dims[0], activeCols = dims[1];
        int top = (activeRows > height) ?
                  ((activeRows - height) / 2) + 1 : 1;
        int left = (activeCols > width) ?
                   ((activeCols - width) / 2) + 1 : 1;

        UIModal.drawFrame(top, left, width, height, "Block Operations");

        String prefix = (mode == Constants.BLOCK_SOLIDIFIED) ?
                        "Marked Block:" : "Selection:";
        String line4;
        if (sr == er) {
            int chars = Math.max(0, ec - sc);
            line4 = "  " + prefix + " " + chars +
                    (chars == 1 ? " char" : " chars");
        } else {
            int lines = (er - sr) + 1;
            line4 = "  " + prefix + " " + lines +
                    (lines == 1 ? " line" : " lines");
        }

        String line5 = (mode == Constants.BLOCK_SOLIDIFIED) ?
            "  [^C]=Copy Block  [^X]=Move  [^D]=Del" :
            "  [Enter]=Lock/Set  [^X]=Move  [^D]=Del";
        String line6 = "  [^S]=Save  [^B]=Clear  [ESC]=Close";

        UIModal.drawRowLeft(top + 3, left, width, line4);
        UIModal.drawRowLeft(top + 4, left, width, line5);
        UIModal.drawRowLeft(top + 5, left, width, line6);
        HAL.consoleSetCursorVis(false);
        HAL.consoleFlush();

        while (true) {
            int k = HAL.keyboardWaitKey();
            if (k == Constants.KEY_ESC) {
                HAL.consoleSetCursorVis(true);
                UIRender.renderAllLines();
                return;
            }
            if (k == Constants.KEY_ENTER &&
                mode == Constants.BLOCK_SELECTING) {
                HAL.consoleSetCursorVis(true);
                Block.solidifyBlock();
                UIRender.renderAllLines();
                return;
            }
            if (k == Constants.KEY_CTRL_B || k == 'b' || k == 'B') {
                HAL.consoleSetCursorVis(true);
                Block.cancelBlock();
                UIRender.renderAllLines();
                return;
            }
            if (k == Constants.KEY_CTRL_C || k == 'c' || k == 'C') {
                HAL.consoleSetCursorVis(true);
                if (mode == Constants.BLOCK_SELECTING) {
                    Block.solidifyBlock();
                }
                if (Block.getMode() != Constants.BLOCK_OFF) {
                    Block.copyBlock();
                } else {
                    UIRender.renderAllLines();
                }
                return;
            }
            if (k == Constants.KEY_CTRL_X || k == 'x' || k == 'X' ||
                k == 'm' || k == 'M') {
                HAL.consoleSetCursorVis(true);
                if (mode == Constants.BLOCK_SELECTING) {
                    Block.solidifyBlock();
                }
                if (Block.getMode() != Constants.BLOCK_OFF) {
                    Block.moveBlock();
                } else {
                    UIRender.renderAllLines();
                }
                return;
            }
            if (k == Constants.KEY_CTRL_D || k == Constants.KEY_DEL ||
                k == 'd' || k == 'D') {
                HAL.consoleSetCursorVis(true);
                Block.deleteSelectedText();
                UIRender.renderAllLines();
                return;
            }
            if (k == Constants.KEY_CTRL_S || k == 's' || k == 'S') {
                HAL.consoleSetCursorVis(true);
                if (mode == Constants.BLOCK_SELECTING) {
                    Block.solidifyBlock();
                }
                if (Block.getMode() != Constants.BLOCK_OFF) {
                    String sbName = UIBrowser.saveBlockDialog();
                    if (sbName != null && !sbName.isEmpty()) {
                        Buffer b = Buffer.get();
                        b.packLine(b.curRow);
                        int[] bnds = Block.getNormBounds();
                        if (FileIO.saveBlock(sbName, bnds[0], bnds[2],
                                            b.fileFormat) == 0) {
                            UIRender.renderAllLines();
                            UIModal.alert("Save Complete",
                                          "Block saved to disk.", "");
                        }
                    }
                }
                UIRender.renderAllLines();
                return;
            }
            if (k == Constants.KEY_CTRL_O || k == 'r' || k == 'R') {
                HAL.consoleSetCursorVis(true);
                String insName = UIBrowser.insertDialog();
                if (insName != null && !insName.isEmpty()) {
                    Block.cancelBlock();
                    Buffer b = Buffer.get();
                    b.packLine(b.curRow);
                    FileIO.insert(insName);
                }
                UIRender.renderAllLines();
                return;
            }
        }
    }

    public static void handleKey(int k) {
        Buffer b = Buffer.get();

        switch (k) {
            case Constants.KEY_UP:
                moveUp();
                break;
            case Constants.KEY_DOWN:
                moveDown();
                break;
            case Constants.KEY_LEFT:
                moveLeft();
                break;
            case Constants.KEY_RIGHT:
                moveRight();
                break;

            case Constants.KEY_SHIFT_UP:
                if (Block.getMode() == Constants.BLOCK_OFF) {
                    Block.startNewBlockAtCursor();
                } else if (Block.getMode() == Constants.BLOCK_SOLIDIFIED) {
                    Block.cancelBlock();
                    Block.startNewBlockAtCursor();
                }
                moveUp();
                break;
            case Constants.KEY_SHIFT_DOWN:
                if (Block.getMode() == Constants.BLOCK_OFF) {
                    Block.startNewBlockAtCursor();
                } else if (Block.getMode() == Constants.BLOCK_SOLIDIFIED) {
                    Block.cancelBlock();
                    Block.startNewBlockAtCursor();
                }
                moveDown();
                break;
            case Constants.KEY_SHIFT_LEFT:
                if (Block.getMode() == Constants.BLOCK_OFF) {
                    Block.startNewBlockAtCursor();
                } else if (Block.getMode() == Constants.BLOCK_SOLIDIFIED) {
                    Block.cancelBlock();
                    Block.startNewBlockAtCursor();
                }
                moveLeft();
                break;
            case Constants.KEY_SHIFT_RIGHT:
                if (Block.getMode() == Constants.BLOCK_OFF) {
                    Block.startNewBlockAtCursor();
                } else if (Block.getMode() == Constants.BLOCK_SOLIDIFIED) {
                    Block.cancelBlock();
                    Block.startNewBlockAtCursor();
                }
                moveRight();
                break;

            case Constants.KEY_PGUP:
            case Constants.KEY_CTRL_U:
                pageUp();
                break;
            case Constants.KEY_PGDN:
            case Constants.KEY_CTRL_V:
                pageDown();
                break;

            case Constants.KEY_HOME:
            case Constants.KEY_CTRL_A:
                doCtrlAHome();
                break;
            case Constants.KEY_END:
            case Constants.KEY_CTRL_E:
                doCtrlEEnd();
                break;

            case Constants.KEY_CTRL_T:
                doCtrlTTop();
                break;
            case Constants.KEY_CTRL_G:
                doCtrlGBottom();
                break;

            case Constants.KEY_ENTER:
                if (Block.getMode() == Constants.BLOCK_SELECTING) {
                    Block.solidifyBlock();
                    UIRender.renderStatusBar();
                    UIRender.locateCursor();
                } else {
                    if (Block.getMode() == Constants.BLOCK_SOLIDIFIED) {
                        Block.cancelBlock();
                    }
                    doEnterSplit();
                }
                break;

            case Constants.KEY_BS:
            case Constants.KEY_BS_ALT:
                if (Block.getMode() == Constants.BLOCK_SELECTING) {
                    Block.cancelBlock();
                } else {
                    if (Block.getMode() == Constants.BLOCK_SOLIDIFIED) {
                        Block.cancelBlock();
                    }
                    doBackspace();
                }
                break;

            case Constants.KEY_DEL:
            case Constants.KEY_CTRL_D:
                if (Block.getMode() != Constants.BLOCK_OFF) {
                    Block.deleteSelectedText();
                    UIRender.renderAllLines();
                } else {
                    doDelete();
                }
                break;

            case Constants.KEY_INS:
                b.insertMode = (b.insertMode != 0) ? 0 : 1;
                UIRender.renderStatusBar();
                UIRender.locateCursor();
                break;

            case Constants.KEY_CTRL_B:
                Block.toggleMode();
                UIRender.renderAllLines();
                break;
            case Constants.KEY_CTRL_C:
                if (Block.getMode() != Constants.BLOCK_OFF &&
                    !Block.isCursorInBlock()) {
                    Block.copyBlock();
                    UIRender.renderAllLines();
                }
                break;
            case Constants.KEY_CTRL_X:
                if (Block.getMode() != Constants.BLOCK_OFF &&
                    !Block.isCursorInBlock()) {
                    Block.moveBlock();
                    UIRender.renderAllLines();
                }
                break;
            case Constants.KEY_CTRL_Y:
                Beautify.beautifyBuffer();
                UIRender.renderAllLines();
                break;

            case Constants.KEY_CTRL_F:
                doCtrlFFind();
                break;
            case Constants.KEY_CTRL_N:
                doCtrlNNext();
                break;
            case Constants.KEY_CTRL_R:
                doCtrlRReplace();
                break;
            case Constants.KEY_CTRL_P:
                if (!Search.getLastQuery().isEmpty()) {
                    doCtrlPPrev();
                } else {
                    PluginManager.showPluginPalette();
                }
                break;

            case Constants.KEY_CTRL_L:
                int target = UIModal.promptGotoLine();
                if (target > 0) {
                    jumpToLine(target);
                } else {
                    UIRender.renderAllLines();
                }
                break;

            case Constants.KEY_CTRL_O:
                if (Block.getMode() != Constants.BLOCK_OFF) {
                    if (Block.getMode() == Constants.BLOCK_SELECTING) {
                        Block.solidifyBlock();
                    }
                    String insName = UIBrowser.insertDialog();
                    if (insName != null && !insName.isEmpty()) {
                        Block.cancelBlock();
                        b.packLine(b.curRow);
                        FileIO.insert(insName);
                    }
                    UIRender.renderAllLines();
                } else {
                    int res = UIModal.confirmSaveChanges();
                    if (res != Constants.MODAL_RES_CANCEL) {
                        String oName = UIBrowser.openDialog();
                        if (oName != null && !oName.isEmpty()) {
                            Block.cancelBlock();
                            FileIO.load(oName);
                            int tgt = UIBrowser.targetLine;
                            if (tgt > 0) {
                                UIBrowser.targetLine = 0;
                                jumpToLine(tgt);
                            }
                        }
                        UIRender.renderAllLines();
                    } else {
                        UIRender.renderAllLines();
                    }
                }
                break;

            case Constants.KEY_CTRL_S:
                if (Block.getMode() != Constants.BLOCK_OFF) {
                    if (Block.getMode() == Constants.BLOCK_SELECTING) {
                        Block.solidifyBlock();
                    }
                    String sbName = UIBrowser.saveBlockDialog();
                    if (sbName != null && !sbName.isEmpty()) {
                        b.packLine(b.curRow);
                        int[] n = Block.getNormBounds();
                        if (FileIO.saveBlock(sbName, n[0], n[2],
                                            b.fileFormat) == 0) {
                            UIRender.renderAllLines();
                            UIModal.alert("Save Complete",
                                          "Block saved to disk.", "");
                        }
                    }
                    UIRender.renderAllLines();
                } else {
                    b.packLine(b.curRow);
                    String sName = UIBrowser.saveDialog();
                    if (sName != null && !sName.isEmpty()) {
                        if (FileIO.save(sName, b.fileFormat) == 0) {
                            UIRender.renderAllLines();
                            UIModal.alert("Save Complete",
                                          "Document saved to disk.", "");
                        }
                    }
                    UIRender.renderAllLines();
                }
                break;

            case Constants.KEY_CTRL_W:
                if (UIModal.confirmSaveChanges() !=
                    Constants.MODAL_RES_CANCEL) {
                    Block.cancelBlock();
                    b.resetEmpty();
                    UIRender.showSplashScreen();
                } else {
                    UIRender.renderAllLines();
                }
                break;

            case Constants.KEY_CTRL_K:
                if (Block.getMode() != Constants.BLOCK_OFF) {
                    doBlockMenuPopup();
                } else {
                    UIRender.showHelpScreen();
                }
                break;

            case Constants.KEY_CTRL_Q:
                if (b.fileModified != 0) {
                    int res = UIModal.confirmSaveChanges();
                    if (res != Constants.MODAL_RES_CANCEL) {
                        UIRender.exitFlag = 1;
                    } else {
                        UIRender.renderAllLines();
                    }
                } else {
                    UIRender.exitFlag = 1;
                }
                break;

            case Constants.KEY_ESC:
                if (Block.getMode() != Constants.BLOCK_OFF) {
                    Block.cancelBlock();
                    UIRender.renderAllLines();
                } else {
                    UIRender.showSplashScreen();
                }
                break;

            default:
                if (k == Constants.KEY_TAB) {
                    if (Block.getMode() == Constants.BLOCK_SELECTING) {
                        Block.cancelBlock();
                        UIRender.renderAllLines();
                    } else {
                        if (Block.getMode() == Constants.BLOCK_SOLIDIFIED) {
                            Block.cancelBlock();
                        }
                        insertChar('\t');
                    }
                } else if (k >= 32 && k <= 126) {
                    if (Block.getMode() == Constants.BLOCK_SELECTING) {
                        Block.cancelBlock();
                        UIRender.renderAllLines();
                    } else {
                        if (Block.getMode() == Constants.BLOCK_SOLIDIFIED) {
                            Block.cancelBlock();
                        }
                        insertChar((char) k);
                    }
                }
                break;
        }
    }
}
