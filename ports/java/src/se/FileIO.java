// FileIO.java - File loading, saving, and format handling for SE Java
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

package se;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;

public final class FileIO {
    private FileIO() {}

    public static int load(String path) {
        File f = new File(path);
        if (!f.exists() || !f.isFile()) {
            // Non-existent file: start an empty document bound to the name
            Buffer nb = Buffer.get();
            nb.resetEmpty();
            nb.currentFilename = path;
            nb.fileFormat = Constants.FMT_LINUX;
            return 0;
        }

        Buffer b = Buffer.get();
        b.isLoadingFile = 1;
        b.lines.clear();

        byte[] data;
        try {
            data = Files.readAllBytes(f.toPath());
        } catch (IOException e) {
            b.isLoadingFile = 0;
            UIModal.alert("Read Error", "Error reading file: " + path, "");
            return -1;
        }

        boolean sawCRLF = false;
        boolean sawLF = false;
        StringBuilder cur = new StringBuilder();
        int i = 0;
        while (i < data.length) {
            byte ch = data[i];
            if (ch == 0x1A) {
                break;
            }
            if (ch == '\r') {
                if (i + 1 < data.length && data[i + 1] == '\n') {
                    sawCRLF = true;
                    i++;
                }
                b.lines.add(cur.toString());
                cur.setLength(0);
            } else if (ch == '\n') {
                sawLF = true;
                b.lines.add(cur.toString());
                cur.setLength(0);
            } else {
                cur.append((char) (ch & 0xFF));
            }
            i++;
            if (b.lines.size() >= Constants.DEFAULT_MAX_LINES) {
                break;
            }
        }
        if (cur.length() > 0 || b.lines.isEmpty()) {
            b.lines.add(cur.toString());
        }

        b.isLoadingFile = 0;
        b.currentFilename = path;
        b.fileModified = 0;
        b.fileFormat = sawCRLF ? Constants.FMT_CPM : Constants.FMT_LINUX;
        b.curRow = 0;
        b.curCol = 0;
        b.targetVisCol = 0;
        b.viewTopRow = 0;
        b.viewLeftCol = 0;
        b.unpackLine(0);
        return 0;
    }

    public static int save(String path, int format) {
        Buffer b = Buffer.get();
        b.packLine(b.curRow);

        File f = new File(path);
        byte[] lineEnding = (format == Constants.FMT_CPM) ?
            new byte[]{'\r', '\n'} : new byte[]{'\n'};

        try (FileOutputStream fos = new FileOutputStream(f)) {
            int tot = b.lines.size();
            for (int i = 0; i < tot; ++i) {
                fos.write(b.getLineText(i).getBytes(
                    StandardCharsets.ISO_8859_1));
                fos.write(lineEnding);
            }
        } catch (IOException e) {
            UIModal.alert("Save Error", "Error writing file: " + path, "");
            return -1;
        }

        b.currentFilename = path;
        b.fileModified = 0;
        b.fileFormat = format;
        return 0;
    }

    public static int insert(String path) {
        File f = new File(path);
        if (!f.exists() || !f.isFile()) {
            UIModal.alert("File Not Found", "'" + path + "' was not found.",
                          "");
            return -1;
        }

        Buffer b = Buffer.get();
        b.packLine(b.curRow);
        int insertRow = b.curRow;

        byte[] data;
        try {
            data = Files.readAllBytes(f.toPath());
        } catch (IOException e) {
            UIModal.alert("Read Error", "Error reading insert file.", "");
            return -1;
        }

        StringBuilder cur = new StringBuilder();
        int i = 0;
        while (i < data.length) {
            byte ch = data[i];
            if (ch == 0x1A) {
                break;
            }
            if (ch == '\r') {
                if (i + 1 < data.length && data[i + 1] == '\n') {
                    i++;
                }
                b.lines.add(insertRow++, cur.toString());
                cur.setLength(0);
            } else if (ch == '\n') {
                b.lines.add(insertRow++, cur.toString());
                cur.setLength(0);
            } else {
                cur.append((char) (ch & 0xFF));
            }
            i++;
            if (b.lines.size() >= Constants.DEFAULT_MAX_LINES) {
                break;
            }
        }
        if (cur.length() > 0) {
            b.lines.add(insertRow++, cur.toString());
        }

        b.fileModified = 1;
        b.unpackLine(b.curRow);
        return 0;
    }

    public static int saveBlock(String path, int sr, int er, int format) {
        Buffer b = Buffer.get();
        b.packLine(b.curRow);

        File f = new File(path);
        byte[] lineEnding = (format == Constants.FMT_CPM) ?
            new byte[]{'\r', '\n'} : new byte[]{'\n'};

        try (FileOutputStream fos = new FileOutputStream(f)) {
            for (int r = sr; r <= er && r < b.lines.size(); ++r) {
                fos.write(b.getLineText(r).getBytes(
                    StandardCharsets.ISO_8859_1));
                fos.write(lineEnding);
            }
        } catch (IOException e) {
            UIModal.alert("Save Error", "Error writing block file.", "");
            return -1;
        }
        return 0;
    }
}
