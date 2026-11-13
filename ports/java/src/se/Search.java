// Search.java - Search and replace engine for SE Java
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

package se;

public final class Search {
    private static String lastSearchQuery = "";
    private static String lastReplaceQuery = "";
    private static boolean matchCase = true;
    private static boolean hadPreviousMatch = false;

    private Search() {}

    public static String getLastQuery() {
        return lastSearchQuery;
    }

    public static void setLastQuery(String q) {
        lastSearchQuery = (q != null) ? q : "";
    }

    public static String getLastReplace() {
        return lastReplaceQuery;
    }

    public static void setLastReplace(String r) {
        lastReplaceQuery = (r != null) ? r : "";
    }

    public static boolean getMatchCase() {
        return matchCase;
    }

    public static void setMatchCase(boolean mc) {
        matchCase = mc;
    }

    public static String promptSearch(boolean isRep, String initial) {
        int[] dims = HAL.getSize();
        int activeRows = dims[0], activeCols = dims[1];
        int width = Constants.MODAL_BOX_WIDTH;
        int height = 7;
        int flen = isRep ? 29 : 28;
        int top = (activeRows > height) ? ((activeRows - height) / 2) + 1 : 1;
        int left = (activeCols > width) ? ((activeCols - width) / 2) + 1 : 1;
        int col = left + (isRep ? 17 : 14);

        HAL.consoleSetCursorVis(false);
        UIModal.drawFrame(top, left, width, height,
                          isRep ? "Replace Text" : "Find Text");

        String findSensStr = "Search Pattern: [Case Sensitive  ]";
        String findInsensStr = "Search Pattern: [Case Insensitive]";
        String repDesc = "Enter replacement text to substitute for match";

        String patStr = isRep ? repDesc :
            (matchCase ? findSensStr : findInsensStr);
        UIModal.drawRowCentered(top + 3, left, width, patStr);

        StringBuilder buf = new StringBuilder(initial != null ? initial : "");
        if (buf.length() > 63) buf.setLength(63);
        int cursorPos = buf.length();

        int initOff = (cursorPos >= flen) ? (cursorPos - flen + 1) : 0;
        StringBuilder fieldStr = new StringBuilder();
        for (int i = 0; i < flen; ++i) {
            int idx = initOff + i;
            if (idx < buf.length()) {
                fieldStr.append(buf.charAt(idx));
            } else {
                fieldStr.append(' ');
            }
        }

        HAL.consoleLocate(top + 4, left);
        if (isRep) {
            HAL.consolePuts("|  Replace with: [" + fieldStr + "] |");
        } else {
            HAL.consolePuts("|      Find: [" + fieldStr + "]      |");
        }

        String repKeys = "[Enter]=Replace [Tab]=Toggle Case [ESC]=Cancel";
        String findKeys = "[Enter]=Find  [Tab]=Toggle Case   [ESC]=Cancel";
        UIModal.drawRowCentered(top + 5, left, width,
                                isRep ? repKeys : findKeys);

        int visPos = cursorPos - initOff;
        HAL.consoleLocate(top + 4, col + visPos);
        HAL.consoleSetCursorVis(true);
        HAL.consoleFlush();

        while (true) {
            int k = HAL.keyboardWaitKey();
            if (k == Constants.KEY_ESC) {
                HAL.consoleSetCursorVis(false);
                return null;
            }
            if (k == Constants.KEY_ENTER) {
                HAL.consoleSetCursorVis(false);
                return buf.toString();
            }
            if (k == Constants.KEY_TAB) {
                matchCase = !matchCase;
                if (!isRep) {
                    UIModal.drawRowCentered(
                        top + 3, left, width,
                        matchCase ? findSensStr : findInsensStr);
                    UIModal.drawRowCentered(top + 5, left, width, findKeys);
                }
            } else if (k == Constants.KEY_LEFT) {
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
            } else if (k >= 32 && k <= 126 && buf.length() < 63) {
                buf.insert(cursorPos, (char) k);
                cursorPos++;
            }

            initOff = (cursorPos >= flen) ? (cursorPos - flen + 1) : 0;
            HAL.consoleLocate(top + 4, col);
            for (int i = 0; i < flen; ++i) {
                int idx = initOff + i;
                if (idx < buf.length()) {
                    HAL.consolePutc(buf.charAt(idx));
                } else {
                    HAL.consolePutc(' ');
                }
            }
            visPos = cursorPos - initOff;
            HAL.consoleLocate(top + 4, col + visPos);
            HAL.consoleSetCursorVis(true);
            HAL.consoleFlush();
        }
    }

    public static boolean getHadPreviousMatch() {
        return hadPreviousMatch;
    }

    public static void setHadPreviousMatch(boolean v) {
        hadPreviousMatch = v;
    }

    public static int[] findNextBounded(String query, int startRow,
                                        int startCol, int stopRow,
                                        int stopCol) {
        if (query == null || query.isEmpty()) return null;
        Buffer b = Buffer.get();
        b.packLine(b.curRow);
        int total = b.lines.size();
        if (total == 0) return null;
        String target = matchCase ? query : query.toLowerCase();

        for (int r = startRow; r < total; ++r) {
            String line = b.getLineText(r);
            String cmp = matchCase ? line : line.toLowerCase();
            int from = (r == startRow) ? startCol : 0;
            int idx = (from <= cmp.length()) ? cmp.indexOf(target, from) : -1;
            if (idx >= 0) return new int[]{r, idx};
        }
        int endR = Math.min(stopRow, total - 1);
        for (int r = 0; r <= endR; ++r) {
            String line = b.getLineText(r);
            String cmp = matchCase ? line : line.toLowerCase();
            int idx = cmp.indexOf(target);
            if (idx >= 0 && (r < stopRow || idx < stopCol)) {
                return new int[]{r, idx};
            }
        }
        return null;
    }

    public static int[] findPrevBounded(String query, int startRow,
                                        int startCol, int stopRow,
                                        int stopCol) {
        if (query == null || query.isEmpty()) return null;
        Buffer b = Buffer.get();
        b.packLine(b.curRow);
        int total = b.lines.size();
        if (total == 0) return null;
        String target = matchCase ? query : query.toLowerCase();

        if (startRow < total) {
            for (int r = startRow; r >= 0; --r) {
                String line = b.getLineText(r);
                String cmp = matchCase ? line : line.toLowerCase();
                int maxCol = (r == startRow) ? startCol : line.length();
                int last = -1;
                int c = 0;
                while (c <= maxCol && c < line.length()) {
                    int found = cmp.indexOf(target, c);
                    if (found < 0 || found > maxCol) break;
                    last = found;
                    c = found + 1;
                }
                if (last >= 0) return new int[]{r, last};
            }
        }
        for (int r = total - 1; r >= stopRow; --r) {
            String line = b.getLineText(r);
            String cmp = matchCase ? line : line.toLowerCase();
            int last = -1;
            int c = 0;
            while (c < line.length()) {
                int found = cmp.indexOf(target, c);
                if (found < 0) break;
                if (r > stopRow || found > stopCol) last = found;
                c = found + 1;
            }
            if (last >= 0) return new int[]{r, last};
        }
        return null;
    }

    public static int[] findNext(String query, int startRow, int startCol,
                                 boolean forward) {
        if (query == null || query.isEmpty()) return null;
        Buffer b = Buffer.get();
        b.packLine(b.curRow);

        int total = b.lines.size();
        if (total == 0) return null;

        String target = matchCase ? query : query.toLowerCase();

        if (forward) {
            // Check remaining portion of current line
            String cur = b.getLineText(startRow);
            String curCmp = matchCase ? cur : cur.toLowerCase();
            int cPos = (startCol < cur.length()) ?
                       curCmp.indexOf(target, startCol) : -1;
            if (cPos >= 0) {
                return new int[]{startRow, cPos};
            }

            // Search subsequent lines
            for (int r = startRow + 1; r < total; ++r) {
                String line = b.getLineText(r);
                String cmp = matchCase ? line : line.toLowerCase();
                int idx = cmp.indexOf(target);
                if (idx >= 0) {
                    return new int[]{r, idx};
                }
            }

            // Wrap around: lines 0 to startRow
            for (int r = 0; r <= startRow; ++r) {
                String line = b.getLineText(r);
                String cmp = matchCase ? line : line.toLowerCase();
                int limit = (r == startRow) ? startCol : line.length();
                int idx = cmp.indexOf(target);
                if (idx >= 0 && (r < startRow || idx < limit)) {
                    return new int[]{r, idx};
                }
            }
        } else {
            // Reverse search (Ctrl+P)
            String cur = b.getLineText(startRow);
            String curCmp = matchCase ? cur : cur.toLowerCase();
            int maxIdx = Math.max(0, startCol - 1);
            int cPos = (startCol > 0) ?
                       curCmp.lastIndexOf(target, maxIdx) : -1;
            if (cPos >= 0) {
                return new int[]{startRow, cPos};
            }

            // Search preceding lines
            for (int r = startRow - 1; r >= 0; --r) {
                String line = b.getLineText(r);
                String cmp = matchCase ? line : line.toLowerCase();
                int idx = cmp.lastIndexOf(target);
                if (idx >= 0) {
                    return new int[]{r, idx};
                }
            }

            // Wrap around: lines total - 1 down to startRow
            for (int r = total - 1; r >= startRow; --r) {
                String line = b.getLineText(r);
                String cmp = matchCase ? line : line.toLowerCase();
                int minCol = (r == startRow) ? startCol : 0;
                int idx = cmp.lastIndexOf(target);
                if (idx >= minCol) {
                    return new int[]{r, idx};
                }
            }
        }

        return null;
    }
}
