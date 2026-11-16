// Buffer.java - Document buffer management and line manipulation for SE Java
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

package se;

import java.util.ArrayList;
import java.util.List;

public final class Buffer {
    public final List<String> lines = new ArrayList<>();
    public int curRow = 0;
    public int curCol = 0;
    public int viewTopRow = 0;
    public int viewLeftCol = 0;
    public int targetVisCol = 0;

    public StringBuilder activeLineBuf = new StringBuilder();
    public boolean activeLineDirty = false;
    public int fileModified = 0;
    public String currentFilename = "";
    public int fileFormat = Constants.FMT_LINUX;
    public int insertMode = 1; // 1 = INS, 0 = OVR
    public int isLoadingFile = 0;

    private static final Buffer INSTANCE = new Buffer();

    public static Buffer get() {
        return INSTANCE;
    }

    private Buffer() {
        resetEmpty();
    }

    public void resetEmpty() {
        lines.clear();
        lines.add("");
        curRow = 0;
        curCol = 0;
        viewTopRow = 0;
        viewLeftCol = 0;
        targetVisCol = 0;
        activeLineBuf.setLength(0);
        activeLineDirty = false;
        fileModified = 0;
        currentFilename = "";
        fileFormat = Constants.FMT_LINUX;
        insertMode = 1;
        isLoadingFile = 0;
    }

    public void unpackLine(int row) {
        if (row < 0 || row >= lines.size()) {
            activeLineBuf.setLength(0);
        } else {
            activeLineBuf.setLength(0);
            activeLineBuf.append(lines.get(row));
        }
        activeLineDirty = false;
    }

    public void packLine(int row) {
        if (!activeLineDirty) return;
        if (row >= 0 && row < lines.size()) {
            lines.set(row, activeLineBuf.toString());
        }
        activeLineDirty = false;
    }

    public String getLineText(int row) {
        if (row == curRow && activeLineDirty) {
            return activeLineBuf.toString();
        }
        if (row >= 0 && row < lines.size()) {
            return lines.get(row);
        }
        return "";
    }

    public int insertLineAt(int row, String text) {
        if (lines.size() >= Constants.DEFAULT_MAX_LINES) {
            return -1;
        }
        if (row < 0) row = 0;
        if (row > lines.size()) row = lines.size();
        lines.add(row, text != null ? text : "");
        return 0;
    }

    public int deleteLineAt(int row) {
        if (lines.size() <= 1) {
            lines.set(0, "");
            return 0;
        }
        if (row >= 0 && row < lines.size()) {
            lines.remove(row);
            return 0;
        }
        return -1;
    }

    public int calcVisualCol() {
        String line = (activeLineDirty) ? activeLineBuf.toString() :
                      getLineText(curRow);
        int tabW = Config.get().tabWidth;
        if (tabW <= 0) tabW = 8;
        int vis = 0;
        int limit = Math.min(curCol, line.length());
        for (int i = 0; i < limit; ++i) {
            char ch = line.charAt(i);
            if (ch == '\t') {
                vis += tabW - (vis % tabW);
            } else {
                vis++;
            }
        }
        return vis;
    }

    public void adjustColToTarget() {
        int tabW = Config.get().tabWidth;
        if (tabW <= 0) tabW = 8;

        int target = targetVisCol;
        int visAcc = 0;
        int charIdx = 0;
        int lineLen = activeLineBuf.length();

        while (charIdx < lineLen && visAcc < target) {
            if (activeLineBuf.charAt(charIdx) == '\t') {
                int spaces = tabW - (visAcc % tabW);
                visAcc += spaces;
                charIdx += 1;
            } else {
                visAcc += 1;
                charIdx += 1;
            }
        }
        curCol = charIdx;
    }
}
