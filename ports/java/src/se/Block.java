// Block.java - Block selection state and manipulation for SE Java
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

package se;

import java.util.ArrayList;
import java.util.List;

public final class Block {
    private static int blockMode = Constants.BLOCK_OFF;
    private static int startRow = 0;
    private static int startCol = 0;
    private static int endRow = 0;
    private static int endCol = 0;

    private static final List<String> clipboard = new ArrayList<>();
    private static boolean clipboardIsMultiLine = false;

    private Block() {}

    public static int getMode() {
        return blockMode;
    }

    public static void setMode(int mode) {
        blockMode = mode;
    }

    public static void startNewBlockAtCursor() {
        Buffer b = Buffer.get();
        blockMode = Constants.BLOCK_SELECTING;
        startRow = b.curRow;
        startCol = b.curCol;
        endRow = b.curRow;
        endCol = b.curCol;
    }

    public static void updateSelectionEndpoint() {
        if (blockMode == Constants.BLOCK_SELECTING) {
            Buffer b = Buffer.get();
            endRow = b.curRow;
            endCol = b.curCol;
        }
    }

    public static void solidifyBlock() {
        if (blockMode == Constants.BLOCK_SELECTING) {
            blockMode = Constants.BLOCK_SOLIDIFIED;
        }
    }

    public static void cancelBlock() {
        blockMode = Constants.BLOCK_OFF;
    }

    public static void toggleMode() {
        if (blockMode == Constants.BLOCK_OFF) {
            startNewBlockAtCursor();
        } else {
            cancelBlock();
        }
    }

    // Normalized bounds: returns [sr, sc, er, ec]
    // Normalized backwards bounds with +1 offset per Section 2.13.4
    public static int[] getNormBounds() {
        if (startRow < endRow || (startRow == endRow && startCol <= endCol)) {
            return new int[]{startRow, startCol, endRow, endCol};
        } else {
            return new int[]{endRow, endCol + 1, startRow, startCol + 1};
        }
    }

    public static boolean isLineInBlock(int row) {
        if (blockMode == Constants.BLOCK_OFF) return false;
        int[] n = getNormBounds();
        return row >= n[0] && row <= n[2];
    }

    public static boolean isCharInBlock(int row, int col) {
        if (blockMode == Constants.BLOCK_OFF) return false;
        int[] n = getNormBounds();
        if (row < n[0] || row > n[2]) return false;
        if (n[0] == n[2]) {
            return col >= n[1] && col < n[3];
        }
        if (row == n[0]) {
            return col >= n[1];
        }
        if (row == n[2]) {
            return col < n[3];
        }
        return true;
    }

    public static String getSelectedText() {
        if (blockMode == Constants.BLOCK_OFF) return "";
        Buffer b = Buffer.get();
        int[] n = getNormBounds();
        int sr = n[0], sc = n[1], er = n[2], ec = n[3];
        int cr = b.curRow, cc = b.curCol;
        if (cr < sr || cr > er || (cr == sr && cc < sc) ||
            (cr == er && cc > ec)) {
            cancelBlock();
            return "";
        }
        b.packLine(cr);
        String line = b.getLineText(sr);
        int s0 = Math.min(sc, line.length());
        int e0 = (sr != er) ? line.length() : Math.min(ec, line.length());
        if (e0 <= s0) return "";
        int len = Math.min(63, e0 - s0);
        return line.substring(s0, s0 + len);
    }

    public static void copySelectedText() {
        if (blockMode == Constants.BLOCK_OFF) return;
        clipboard.clear();
        Buffer b = Buffer.get();
        b.packLine(b.curRow);

        int[] n = getNormBounds();
        int sr = n[0], sc = n[1], er = n[2], ec = n[3];

        if (sr == er) {
            String line = b.getLineText(sr);
            int start = Math.min(sc, line.length());
            int end = Math.min(ec, line.length());
            if (start <= end) {
                clipboard.add(line.substring(start, end));
            } else {
                clipboard.add("");
            }
            clipboardIsMultiLine = false;
        } else {
            String first = b.getLineText(sr);
            int s1 = Math.min(sc, first.length());
            clipboard.add(first.substring(s1));

            for (int r = sr + 1; r < er; ++r) {
                clipboard.add(b.getLineText(r));
            }

            String last = b.getLineText(er);
            int e1 = Math.min(ec, last.length());
            clipboard.add(last.substring(0, e1));
            clipboardIsMultiLine = true;
        }
    }

    public static void deleteSelectedText() {
        if (blockMode == Constants.BLOCK_OFF) return;
        Buffer b = Buffer.get();
        b.packLine(b.curRow);

        int[] n = getNormBounds();
        int sr = n[0], sc = n[1], er = n[2], ec = n[3];

        if (sr == er) {
            String line = b.getLineText(sr);
            int start = Math.min(sc, line.length());
            int end = Math.min(ec, line.length());
            String newLine = line.substring(0, start) + line.substring(end);
            b.lines.set(sr, newLine);
            b.curRow = sr;
            b.curCol = start;
        } else {
            String first = b.getLineText(sr);
            String last = b.getLineText(er);
            int s1 = Math.min(sc, first.length());
            int e1 = Math.min(ec, last.length());
            String merged = first.substring(0, s1) + last.substring(e1);

            for (int r = er; r > sr; --r) {
                b.lines.remove(r);
            }
            b.lines.set(sr, merged);
            b.curRow = sr;
            b.curCol = s1;
        }
        b.unpackLine(b.curRow);
        b.fileModified = 1;
        cancelBlock();
    }

    public static void cutSelectedText() {
        copySelectedText();
        deleteSelectedText();
    }

    public static void pasteText() {
        if (clipboard.isEmpty()) return;
        Buffer b = Buffer.get();
        b.packLine(b.curRow);

        int cr = b.curRow;
        int cc = b.curCol;
        String curText = b.getLineText(cr);
        int pos = Math.min(cc, curText.length());

        if (!clipboardIsMultiLine && clipboard.size() == 1) {
            String clip = clipboard.get(0);
            String newLine = curText.substring(0, pos) + clip +
                             curText.substring(pos);
            b.lines.set(cr, newLine);
            b.curCol = pos + clip.length();
        } else {
            String head = curText.substring(0, pos);
            String tail = curText.substring(pos);

            String first = head + clipboard.get(0);
            b.lines.set(cr, first);

            int insertRow = cr + 1;
            for (int i = 1; i < clipboard.size() - 1; ++i) {
                b.lines.add(insertRow++, clipboard.get(i));
            }

            String lastClip = clipboard.get(clipboard.size() - 1);
            String last = lastClip + tail;
            b.lines.add(insertRow, last);

            b.curRow = insertRow;
            b.curCol = lastClip.length();
        }
        b.unpackLine(b.curRow);
        b.fileModified = 1;
    }

    public static void setBlockBounds(int mode, int sr, int sc,
                                      int er, int ec) {
        blockMode = mode;
        startRow = sr;
        startCol = sc;
        endRow = er;
        endCol = ec;
    }

    public static boolean isCursorInBlock() {
        Buffer b = Buffer.get();
        return isCharInBlock(b.curRow, b.curCol);
    }

    public static void copyBlock() {
        if (blockMode == Constants.BLOCK_OFF) return;
        if (blockMode == Constants.BLOCK_SELECTING) {
            solidifyBlock();
            if (blockMode == Constants.BLOCK_OFF) return;
        }
        if (isCursorInBlock()) return;

        Buffer b = Buffer.get();
        b.packLine(b.curRow);

        int[] n = getNormBounds();
        int sr = n[0], sc = n[1], er = n[2], ec = n[3];

        StringBuilder extracted = new StringBuilder();
        for (int r = sr; r <= er; ++r) {
            String line = b.getLineText(r);
            int cStart = (r == sr) ? Math.min(sc, line.length()) : 0;
            int cEnd = (r == er) ? Math.min(ec, line.length()) : line.length();
            if (cEnd > cStart) {
                extracted.append(line.substring(cStart, cEnd));
            }
            if (r < er) {
                extracted.append('\n');
            }
        }
        if (extracted.length() == 0) return;

        for (int i = 0; i < extracted.length(); ++i) {
            char ch = extracted.charAt(i);
            if (ch == '\n') {
                int row = b.curRow;
                int col = b.curCol;
                b.packLine(row);
                String line = b.getLineText(row);
                int cl = Math.min(col, line.length());
                String left = line.substring(0, cl);
                String right = line.substring(cl);
                if (b.insertLineAt(row + 1, right) == 0) {
                    b.lines.set(row, left);
                    b.curRow = row + 1;
                    b.curCol = 0;
                    b.fileModified = 1;
                    b.unpackLine(row + 1);
                }
            } else {
                Editor.insertChar(ch);
            }
        }
        b.packLine(b.curRow);
        b.targetVisCol = b.calcVisualCol();
    }

    // Move block: cut selection, paste at cursor, position cursor at insertion
    public static void moveBlock() {
        if (blockMode == Constants.BLOCK_OFF) return;
        if (blockMode == Constants.BLOCK_SELECTING) {
            solidifyBlock();
            if (blockMode == Constants.BLOCK_OFF) return;
        }
        if (isCursorInBlock()) return;

        Buffer b = Buffer.get();
        int origCr = b.curRow;
        int origCc = b.curCol;
        b.packLine(origCr);

        int[] n = getNormBounds();
        int sr = n[0], sc = n[1], er = n[2], ec = n[3];

        StringBuilder extracted = new StringBuilder();
        for (int r = sr; r <= er; ++r) {
            String line = b.getLineText(r);
            int cStart = (r == sr) ? Math.min(sc, line.length()) : 0;
            int cEnd = (r == er) ? Math.min(ec, line.length()) : line.length();
            if (cEnd > cStart) {
                extracted.append(line.substring(cStart, cEnd));
            }
            if (r < er) {
                extracted.append('\n');
            }
        }
        if (extracted.length() == 0) return;

        int targetRow = origCr;
        int targetCol = origCc;
        if (origCr > er || (origCr == er && origCc >= ec)) {
            if (origCr == er) {
                if (sr == er) {
                    targetCol = origCc - (ec - sc);
                } else {
                    targetRow = sr;
                    targetCol = sc + (origCc - ec);
                }
            } else {
                targetRow = origCr - (er - sr);
            }
        }

        deleteSelectedText();

        int tot = b.lines.size();
        if (targetRow >= tot) {
            targetRow = (tot > 0) ? tot - 1 : 0;
        }
        b.curRow = targetRow;
        b.unpackLine(targetRow);

        if (targetCol > b.activeLineBuf.length()) {
            targetCol = b.activeLineBuf.length();
        }
        b.curCol = targetCol;

        int newSr = targetRow;
        int newSc = targetCol;

        for (int i = 0; i < extracted.length(); ++i) {
            char ch = extracted.charAt(i);
            if (ch == '\n') {
                int row = b.curRow;
                int col = b.curCol;
                b.packLine(row);
                String line = b.getLineText(row);
                int cl = Math.min(col, line.length());
                String left = line.substring(0, cl);
                String right = line.substring(cl);
                if (b.insertLineAt(row + 1, right) == 0) {
                    b.lines.set(row, left);
                    b.curRow = row + 1;
                    b.curCol = 0;
                    b.fileModified = 1;
                    b.unpackLine(row + 1);
                }
            } else {
                Editor.insertChar(ch);
            }
        }

        int endR = b.curRow;
        int endC = b.curCol;
        b.packLine(endR);
        setBlockBounds(Constants.BLOCK_SOLIDIFIED, newSr, newSc, endR, endC);

        // Position cursor at insertion start (Rule 2.13.6)
        b.curRow = newSr;
        b.curCol = newSc;
        b.unpackLine(b.curRow);
        b.targetVisCol = b.calcVisualCol();
    }
}
