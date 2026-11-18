// UIBrowser.java - Tier 1 Full-Screen File Browser for SE Java
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

package se;

import java.io.File;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardCopyOption;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

public final class UIBrowser {
    public static final int BROWSER_MODE_OPEN = 0;
    public static final int BROWSER_MODE_SAVE = 1;
    public static final int BROWSER_MODE_INSERT = 2;
    public static final int BROWSER_MODE_SAVE_BLOCK = 3;
    public static final int BROWSER_MODE_LOAD_PLUGIN = 4;

    public static int targetLine = 0;

    private UIBrowser() {}

    public static String openDialog() {
        return runWorkspace(BROWSER_MODE_OPEN, null);
    }

    public static String saveDialog() {
        return saveDialog(null);
    }

    public static String saveDialog(String prefill) {
        return runWorkspace(BROWSER_MODE_SAVE, prefill);
    }

    public static String insertDialog() {
        return runWorkspace(BROWSER_MODE_INSERT, null);
    }

    public static String saveBlockDialog() {
        return runWorkspace(BROWSER_MODE_SAVE_BLOCK, null);
    }

    public static String loadPluginDialog() {
        return runWorkspace(BROWSER_MODE_LOAD_PLUGIN, null);
    }

    private static boolean matchWildcard(String pattern, String text) {
        if (pattern == null || pattern.isEmpty() || "*.*".equals(pattern) ||
            "*".equals(pattern)) {
            return true;
        }
        String p = pattern.toLowerCase();
        String t = text.toLowerCase();
        int pi = 0, ti = 0;
        int starP = -1, starT = 0;

        while (ti < t.length()) {
            if (pi < p.length() && (p.charAt(pi) == '?' ||
                p.charAt(pi) == t.charAt(ti))) {
                pi++;
                ti++;
            } else if (pi < p.length() && p.charAt(pi) == '*') {
                starP = pi++;
                starT = ti;
            } else if (starP >= 0) {
                pi = starP + 1;
                starT++;
                ti = starT;
            } else {
                return false;
            }
        }
        while (pi < p.length() && p.charAt(pi) == '*') {
            pi++;
        }
        return pi == p.length();
    }

    private static List<String> scanFiles(String dirPath, String pattern) {
        List<String> dirs = new ArrayList<>();
        List<String> regular = new ArrayList<>();

        File dir = new File(dirPath);
        if (dir.getParent() != null) {
            dirs.add("../");
        }

        File[] files = dir.listFiles();
        if (files != null) {
            for (File f : files) {
                String name = f.getName();
                if (name.startsWith(".") && !name.equals("..")) {
                    continue;
                }
                if (f.isDirectory()) {
                    dirs.add(name + "/");
                } else if (f.isFile()) {
                    if (matchWildcard(pattern, name)) {
                        regular.add(name);
                    }
                }
            }
        }
        Collections.sort(dirs, (a, b) -> {
            if ("../".equals(a)) return -1;
            if ("../".equals(b)) return 1;
            return a.compareToIgnoreCase(b);
        });
        Collections.sort(regular, String.CASE_INSENSITIVE_ORDER);

        List<String> res = new ArrayList<>();
        res.addAll(dirs);
        res.addAll(regular);
        return res;
    }

    private static int repositionHlOn(String targetName, List<String> files,
                                      int currentSel) {
        if (files.isEmpty()) return 0;
        if (targetName != null && !targetName.isEmpty()) {
            for (int i = 0; i < files.size(); ++i) {
                if (files.get(i).equals(targetName)) {
                    return i;
                }
            }
        }
        if (currentSel >= files.size()) {
            return Math.max(0, files.size() - 1);
        }
        return Math.max(0, currentSel);
    }

    private static void renderBrowserPrompt(int promptRow, int leftPad,
                                            int boxWidth, int mode,
                                            String inputBuf, int inputPos,
                                            boolean focusGrid) {
        String promptTxt = (mode == BROWSER_MODE_LOAD_PLUGIN)
            ? "Load Plugin (.so):"
            : (mode == BROWSER_MODE_SAVE ||
               mode == BROWSER_MODE_SAVE_BLOCK)
                ? "Enter filename to save:"
                : (mode == BROWSER_MODE_INSERT)
                    ? "Enter filename to insert:"
                    : "Enter filename to open:";

        HAL.consoleLocate(promptRow, 1);
        HAL.consolePutc('~');
        for (int i = 0; i < leftPad; ++i) HAL.consolePutc(' ');

        if (!focusGrid) {
            HAL.consoleSetAttr(Constants.ATTR_INVERSE);
            HAL.consolePuts(promptTxt);
            HAL.consoleSetAttr(Constants.ATTR_NORMAL);
        } else {
            HAL.consolePuts(promptTxt);
        }

        String modeHint = focusGrid
            ? "]  [TAB]=Edit Name  [Enter]=OK"
            : "]  [TAB]=Select File          ";

        HAL.consolePuts(" [");
        for (int i = 0; i < boxWidth; ++i) {
            if (i < inputBuf.length()) {
                HAL.consolePutc(inputBuf.charAt(i));
            } else {
                HAL.consolePutc(' ');
            }
        }
        HAL.consolePuts(modeHint);
        HAL.consoleClearEol();

        if (!focusGrid) {
            int curCol = 1 + leftPad + promptTxt.length() + 3 + inputPos;
            HAL.consoleLocate(promptRow, curCol);
            HAL.consoleSetCursorVis(true);
        } else {
            HAL.consoleSetCursorVis(false);
        }
    }

    private static String runWorkspace(int mode, String prefill) {
        int prevSplash = UIRender.isSplashScreen;
        UIRender.isSplashScreen = 1;

        String currentDir = ".";
        try {
            currentDir = new File(".").getCanonicalPath();
        } catch (Exception e) {}

        String filterSpec = (mode == BROWSER_MODE_LOAD_PLUGIN) ? "*.so" : "*.*";
        List<String> files = scanFiles(currentDir, filterSpec);
        targetLine = 0;

        StringBuilder inputBuf = new StringBuilder();
        int inputPos = 0;

        if (mode == BROWSER_MODE_SAVE) {
            String cur = (prefill != null && !prefill.isEmpty()) ?
                prefill : Buffer.get().currentFilename;
            if (cur != null && !cur.isEmpty()) {
                inputBuf.append(cur);
                inputPos = inputBuf.length();
            }
        }

        int curPage = 0;
        int gridSel = 0;
        boolean focusGrid = false;
        boolean needFullRender = true;

        int savedPromptRow = 20;
        int savedLeftPad = 2;
        int savedBoxWidth = 20;

        String titlePrefix = (mode == BROWSER_MODE_LOAD_PLUGIN)
            ? "LOAD PLUGIN"
            : (mode == BROWSER_MODE_SAVE)
                ? "SAVE FILE"
                : (mode == BROWSER_MODE_SAVE_BLOCK)
                    ? "SAVE BLOCK"
                    : (mode == BROWSER_MODE_INSERT)
                        ? "INSERT FILE" : "OPEN FILE";

        while (true) {
            int activeRows = UIRender.activeRows;
            int activeCols = UIRender.activeCols;
            int ruleWidth = (activeCols > 2) ? activeCols - 2 : 78;
            if (ruleWidth < 78) ruleWidth = 78;

            int numCols = 5;
            int colWidth = 15;
            if (activeCols >= 160) {
                numCols = Math.max(5, Math.min(10, (ruleWidth - 2) / 20));
                colWidth = (ruleWidth - 2) / numCols;
            } else if (activeCols >= 120) {
                numCols = 7;
                colWidth = Math.max(16, (ruleWidth - 2) / 7);
            } else if (activeCols >= 100) {
                numCols = 5;
                colWidth = (ruleWidth - 2) / 5;
            }

            int gridW = numCols * colWidth;
            int leftPad = (ruleWidth > gridW) ?
                          Math.max(2, (ruleWidth - gridW) / 2) : 2;

            int maxRows = (activeRows > 26) ? (activeRows - 12) : 12;
            int gridRows = (activeRows >= 40 && maxRows < 28) ? 28 : maxRows;
            int pageItems = numCols * gridRows;

            int totalPages = files.isEmpty() ? 1 :
                             (files.size() + pageItems - 1) / pageItems;
            if (gridSel >= files.size()) {
                gridSel = Math.max(0, files.size() - 1);
            }
            curPage = (pageItems > 0) ? (gridSel / pageItems) : 0;
            if (curPage >= totalPages) curPage = totalPages - 1;

            String promptTxt = (mode == BROWSER_MODE_LOAD_PLUGIN)
                ? "Load Plugin (.so):"
                : (mode == BROWSER_MODE_SAVE ||
                   mode == BROWSER_MODE_SAVE_BLOCK)
                    ? "Enter filename to save:"
                    : (mode == BROWSER_MODE_INSERT)
                        ? "Enter filename to insert:"
                        : "Enter filename to open:";

            int boxCol = leftPad + promptTxt.length() + 4;
            int availBox = activeCols - (boxCol + 32);
            int boxWidth = Math.max(20, Math.min(availBox, 45));

            StringBuilder sbDouble = new StringBuilder();
            for (int i = 0; i < ruleWidth; ++i) sbDouble.append('=');
            String doubleRule = sbDouble.toString();

            if (needFullRender) {
                for (int r = 1; r < activeRows; ++r) {
                    HAL.consoleLocate(r, 1);
                    HAL.consolePutc('~');
                    HAL.consoleClearEol();
                }

                int pageStart = curPage * pageItems;
                int pageFilesCount = (files.size() > pageStart) ?
                    Math.min(files.size() - pageStart, pageItems) : 0;
                int actualGridRows = (pageFilesCount > 0) ?
                    (pageFilesCount + numCols - 1) / numCols : 0;
                int fileAreaRows = (pageFilesCount == 0) ? 2 :
                    actualGridRows + 1;
                boolean isSave = (mode == BROWSER_MODE_SAVE ||
                                  mode == BROWSER_MODE_SAVE_BLOCK);
                int promptRows = 3 + (totalPages >= 2 ? 1 : 0) +
                                 (isSave ? 1 : 0);
                int bodyRows = fileAreaRows + promptRows;
                int availRows = (activeRows > 4 + bodyRows) ?
                    activeRows - (4 + bodyRows) : 0;
                int topPad = availRows / 2;

                for (int r = 1; r <= topPad; ++r) {
                    HAL.consoleLocate(r, 1);
                    HAL.consolePutc('~');
                    HAL.consoleClearEol();
                }

                int curR = topPad + 1;
                HAL.consoleLocate(curR++, 1);
                HAL.consolePutc('~');
                HAL.consolePuts(doubleRule);
                HAL.consoleClearEol();

                HAL.consoleLocate(curR++, 1);
                HAL.consolePutc('~');
                String titleFull = titlePrefix + " (DIRECTORY - " +
                                   currentDir + ")";
                String title = (titleFull.length() > ruleWidth - 4) ?
                    titleFull.substring(0, ruleWidth - 8) + "...)" : titleFull;
                int titleSpaces = (activeCols > title.length() + 2) ?
                    Math.max(1, (activeCols - title.length()) / 2 - 1) : 1;
                for (int i = 0; i < titleSpaces; ++i) HAL.consolePutc(' ');
                HAL.consolePuts(title);
                HAL.consoleClearEol();

                HAL.consoleLocate(curR++, 1);
                HAL.consolePutc('~');
                HAL.consolePuts(doubleRule);
                HAL.consoleClearEol();

                // File grid
                for (int gr = 0; gr < actualGridRows; ++gr) {
                    HAL.consoleLocate(curR++, 1);
                    HAL.consolePutc('~');
                    for (int i = 0; i < leftPad; ++i) HAL.consolePutc(' ');

                    for (int gc = 0; gc < numCols; ++gc) {
                        int itemIdx = pageStart + gr * numCols + gc;
                        if (itemIdx < files.size()) {
                            String fName = files.get(itemIdx);
                            int maxText = (colWidth > 2) ? colWidth - 2 : 1;
                            String truncFn;
                            if (fName.length() > maxText) {
                                if (fName.endsWith("/")) {
                                    truncFn = fName.substring(
                                        0, maxText - 1) + "/";
                                } else {
                                    truncFn = fName.substring(0, maxText);
                                }
                            } else {
                                truncFn = fName;
                            }
                            boolean isSelected = focusGrid &&
                                                 (itemIdx == gridSel);
                            if (isSelected) {
                                HAL.consoleSetAttr(Constants.ATTR_INVERSE);
                            }
                            HAL.consolePuts(truncFn);
                            if (truncFn.length() < maxText) {
                                int diff = maxText - truncFn.length();
                                for (int p = 0; p < diff; ++p) {
                                    HAL.consolePutc(' ');
                                }
                            }
                            if (isSelected) {
                                HAL.consoleSetAttr(Constants.ATTR_NORMAL);
                            }
                            HAL.consolePuts("  ");
                        }
                    }
                    HAL.consoleClearEol();
                }

                if (totalPages >= 2) {
                    HAL.consoleLocate(curR++, 1);
                    HAL.consolePutc('~');
                    for (int i = 0; i < leftPad; ++i) HAL.consolePutc(' ');
                    HAL.consolePuts("[Page " + (curPage + 1) + "/" +
                                   totalPages + "]  <PgUp>/<PgDn>=Page");
                    HAL.consoleClearEol();
                }

                if (isSave) {
                    HAL.consoleLocate(curR++, 1);
                    HAL.consolePutc('~');
                    for (int i = 0; i < leftPad; ++i) HAL.consolePutc(' ');
                    int fmt = Buffer.get().fileFormat;
                    String fmtLbl = (fmt == Constants.FMT_LINUX) ?
                                    "Linux" : "CP/M";
                    HAL.consolePuts("Format: [" + fmtLbl +
                                   "]   [^F]=Toggle Format");
                    HAL.consoleClearEol();
                }

                // Footer hint
                HAL.consoleLocate(curR++, 1);
                HAL.consolePutc('~');
                for (int i = 0; i < leftPad; ++i) HAL.consolePutc(' ');
                if (focusGrid) {
                    HAL.consolePuts(
                        "[ESC]=Cancel [D]=Del [R]=Ren [C]=Copy [N]=NewDir ");
                    if (totalPages >= 2) {
                        HAL.consolePuts("<PgUp>/<PgDn>");
                    } else {
                        HAL.consolePuts("Enter [path/]");
                    }
                } else {
                    HAL.consolePuts(
                        "[ESC]=Cancel  Enter [path/][pattern] to list " +
                        "(e.g. src/, *.c, *.txt)");
                }
                HAL.consoleClearEol();

                savedPromptRow = curR++;
                savedLeftPad = leftPad;
                savedBoxWidth = boxWidth;

                renderBrowserPrompt(savedPromptRow, savedLeftPad, savedBoxWidth,
                                    mode, inputBuf.toString(), inputPos,
                                    focusGrid);

                for (int r = savedPromptRow + 1; r < activeRows; ++r) {
                    HAL.consoleLocate(r, 1);
                    HAL.consolePutc('~');
                    HAL.consoleClearEol();
                }

                UIRender.renderStatusBar();
                needFullRender = false;
            }

            int k = HAL.keyboardWaitKey();
            if (k == 0) continue;

            if (k == Constants.KEY_ESC) {
                UIRender.isSplashScreen = prevSplash;
                HAL.consoleSetCursorVis(true);
                return null;
            }

            if ((mode == BROWSER_MODE_SAVE ||
                 mode == BROWSER_MODE_SAVE_BLOCK) &&
                k == Constants.KEY_CTRL_F) {
                Buffer b = Buffer.get();
                b.fileFormat = (b.fileFormat == Constants.FMT_CPM) ?
                               Constants.FMT_LINUX : Constants.FMT_CPM;
                needFullRender = true;
                continue;
            }

            if (focusGrid) {
                if (k == Constants.KEY_TAB) {
                    focusGrid = false;
                    renderBrowserPrompt(savedPromptRow, savedLeftPad,
                                        savedBoxWidth, mode,
                                        inputBuf.toString(), inputPos,
                                        focusGrid);
                    needFullRender = true;
                    continue;
                }

                if (k == 'd' || k == 'D' || k == Constants.KEY_DEL) {
                    if (gridSel < files.size()) {
                        String name = files.get(gridSel);
                        if (!"../".equals(name)) {
                            if (name.endsWith("/")) {
                                String cleanName = name.substring(0,
                                    name.length() - 1);
                                int cf = UIModal.confirm(
                                    "Delete Directory",
                                    " Delete directory: " + name + "?",
                                    "Directory must be empty. " +
                                    "Cannot be undone.");
                                if (cf == Constants.MODAL_RES_YES) {
                                    File f = new File(currentDir, cleanName);
                                    String[] kids = f.list();
                                    if (kids != null && kids.length > 0) {
                                        UIModal.alert(
                                            "Directory Deletion Failed",
                                            "Directory is not empty or " +
                                            "access denied.", "");
                                    } else if (!f.delete()) {
                                        UIModal.alert(
                                            "Directory Deletion Failed",
                                            "Directory is not empty or " +
                                            "access denied.", "");
                                    } else {
                                        files = scanFiles(currentDir,
                                            filterSpec);
                                        gridSel = repositionHlOn("", files,
                                            gridSel);
                                        if (!files.isEmpty() &&
                                            gridSel < files.size()) {
                                            inputBuf.setLength(0);
                                            inputBuf.append(files.get(gridSel));
                                            inputPos = inputBuf.length();
                                        }
                                    }
                                }
                            } else {
                                int cf = UIModal.confirm(
                                    "Delete File",
                                    " Delete file: " + name + "?",
                                    "This action is permanent and " +
                                    "cannot be undone.");
                                if (cf == Constants.MODAL_RES_YES) {
                                    File f = new File(currentDir, name);
                                    if (!f.delete()) {
                                        UIModal.alert(
                                            "File Deletion Failed",
                                            "File is read-only or " +
                                            "access denied.", "");
                                    } else {
                                        files = scanFiles(currentDir,
                                            filterSpec);
                                        gridSel = repositionHlOn("", files,
                                            gridSel);
                                        if (!files.isEmpty() &&
                                            gridSel < files.size()) {
                                            inputBuf.setLength(0);
                                            inputBuf.append(files.get(gridSel));
                                            inputPos = inputBuf.length();
                                        }
                                    }
                                }
                            }
                        }
                    }
                    needFullRender = true;
                    continue;
                }
                if (k == 'r' || k == 'R') {
                    if (gridSel < files.size()) {
                        String name = files.get(gridSel);
                        if (!"../".equals(name)) {
                            boolean isDir = name.endsWith("/");
                            String origName = isDir ?
                                name.substring(0, name.length() - 1) : name;
                            StringBuilder renBuf = new StringBuilder(origName);
                            String title = isDir ?
                                "Rename Directory" : "Rename File";
                            String desc = isDir ?
                                (" Enter new name for directory '" +
                                 origName + "'") :
                                (" Enter new filename for '" + origName + "'");
                            int res = UIModal.promptInput50x7(
                                title, desc,
                                "| New name: [",
                                "[Enter]=Rename [ESC]=Cancel",
                                renBuf, 30);
                            if (res == Constants.MODAL_RES_YES &&
                                renBuf.length() > 0 &&
                                !renBuf.toString().equals(origName)) {
                                String newName = renBuf.toString();
                                File oldF = new File(currentDir, origName);
                                File newF = new File(currentDir, newName);
                                if (newF.exists()) {
                                    int cf = UIModal.confirm(
                                        isDir ? "Overwrite Directory" :
                                                "Overwrite File",
                                        " File already exists. Overwrite?",
                                        "Existing contents will be replaced.");
                                    if (cf != Constants.MODAL_RES_YES) {
                                        needFullRender = true;
                                        continue;
                                    }
                                    newF.delete();
                                }
                                if (!oldF.renameTo(newF)) {
                                    UIModal.alert(
                                        isDir ? "Directory Rename Failed" :
                                                "File Rename Failed",
                                        "Target exists, read-only, or " +
                                        "access denied.", "");
                                } else {
                                    String finalEntry = isDir ?
                                        (newName + "/") : newName;
                                    files = scanFiles(currentDir, filterSpec);
                                    gridSel = repositionHlOn(finalEntry,
                                        files, gridSel);
                                    if (!files.isEmpty() &&
                                        gridSel < files.size()) {
                                        inputBuf.setLength(0);
                                        inputBuf.append(files.get(gridSel));
                                        inputPos = inputBuf.length();
                                    }
                                }
                            }
                        }
                    }
                    needFullRender = true;
                    continue;
                }
                if (k == 'c' || k == 'C') {
                    if (gridSel < files.size()) {
                        String name = files.get(gridSel);
                        if (!name.endsWith("/") && !"../".equals(name)) {
                            String defDst = name;
                            int dot = defDst.lastIndexOf('.');
                            if (dot > 0) {
                                defDst = defDst.substring(0, dot) + ".BAK";
                            } else {
                                defDst += ".BAK";
                            }
                            StringBuilder cpBuf = new StringBuilder(defDst);
                            int res = UIModal.promptInput50x7(
                                "Copy File",
                                " Enter destination copy filename",
                                "| Copy to:  [",
                                "[Enter]=Copy   [ESC]=Cancel",
                                cpBuf, 30);
                            if (res == Constants.MODAL_RES_YES &&
                                cpBuf.length() > 0 &&
                                !cpBuf.toString().equals(name)) {
                                File srcF = new File(currentDir, name);
                                File dstF = new File(currentDir,
                                                     cpBuf.toString());
                                if (dstF.exists()) {
                                    int cf = UIModal.confirm(
                                        "Overwrite File",
                                        " File already exists. Overwrite?",
                                        "Existing contents will be replaced.");
                                    if (cf != Constants.MODAL_RES_YES) {
                                        needFullRender = true;
                                        continue;
                                    }
                                }
                                try {
                                    Files.copy(srcF.toPath(), dstF.toPath(),
                                        StandardCopyOption.REPLACE_EXISTING);
                                    files = scanFiles(currentDir, filterSpec);
                                    gridSel = repositionHlOn(cpBuf.toString(),
                                        files, gridSel);
                                    if (!files.isEmpty() &&
                                        gridSel < files.size()) {
                                        inputBuf.setLength(0);
                                        inputBuf.append(files.get(gridSel));
                                        inputPos = inputBuf.length();
                                    }
                                } catch (Exception e) {
                                    UIModal.alert(
                                        "File Copy Failed",
                                        "Disk full, read-only, or " +
                                        "access denied.", "");
                                }
                            }
                        }
                    }
                    needFullRender = true;
                    continue;
                }
                if (k == 'n' || k == 'N') {
                    StringBuilder newDirBuf = new StringBuilder();
                    int res = UIModal.promptInput50x7(
                        "Create Directory",
                        " Enter new directory name to create",
                        "| Directory: [", "[Enter]=Create [ESC]=Cancel",
                        newDirBuf, 30);
                    if (res == Constants.MODAL_RES_YES &&
                        newDirBuf.length() > 0) {
                        File nd = new File(currentDir, newDirBuf.toString());
                        if (!nd.mkdir()) {
                            UIModal.alert(
                                "Create Directory Failed",
                                "Directory exists, invalid name, or " +
                                "access denied.", "");
                        } else {
                            String finalEntry = newDirBuf.toString() + "/";
                            files = scanFiles(currentDir, filterSpec);
                            gridSel = repositionHlOn(finalEntry, files,
                                                     gridSel);
                            if (!files.isEmpty() && gridSel < files.size()) {
                                inputBuf.setLength(0);
                                inputBuf.append(files.get(gridSel));
                                inputPos = inputBuf.length();
                            }
                        }
                    }
                    needFullRender = true;
                    continue;
                }

                // Grid navigation
                if (k == Constants.KEY_LEFT) {
                    if (gridSel > 0) {
                        gridSel--;
                        if (!files.isEmpty() && gridSel < files.size()) {
                            inputBuf.setLength(0);
                            inputBuf.append(files.get(gridSel));
                            inputPos = inputBuf.length();
                        }
                    }
                    needFullRender = true;
                    continue;
                } else if (k == Constants.KEY_RIGHT) {
                    if (gridSel + 1 < files.size()) {
                        gridSel++;
                        if (!files.isEmpty() && gridSel < files.size()) {
                            inputBuf.setLength(0);
                            inputBuf.append(files.get(gridSel));
                            inputPos = inputBuf.length();
                        }
                    }
                    needFullRender = true;
                    continue;
                } else if (k == Constants.KEY_UP) {
                    if (gridSel >= numCols) {
                        gridSel -= numCols;
                        if (!files.isEmpty() && gridSel < files.size()) {
                            inputBuf.setLength(0);
                            inputBuf.append(files.get(gridSel));
                            inputPos = inputBuf.length();
                        }
                    }
                    needFullRender = true;
                    continue;
                } else if (k == Constants.KEY_DOWN) {
                    if (gridSel + numCols < files.size()) {
                        gridSel += numCols;
                        if (!files.isEmpty() && gridSel < files.size()) {
                            inputBuf.setLength(0);
                            inputBuf.append(files.get(gridSel));
                            inputPos = inputBuf.length();
                        }
                    }
                    needFullRender = true;
                    continue;
                } else if (k == Constants.KEY_PGUP ||
                           k == Constants.KEY_CTRL_U) {
                    int curP = (pageItems > 0) ? (gridSel / pageItems) : 0;
                    if (curP > 0) {
                        gridSel = (curP - 1) * pageItems;
                        if (!files.isEmpty() && gridSel < files.size()) {
                            inputBuf.setLength(0);
                            inputBuf.append(files.get(gridSel));
                            inputPos = inputBuf.length();
                        }
                    }
                    needFullRender = true;
                    continue;
                } else if (k == Constants.KEY_PGDN ||
                           k == Constants.KEY_CTRL_V) {
                    int totalP = files.isEmpty() ? 1 :
                        (files.size() + pageItems - 1) / pageItems;
                    int curP = (pageItems > 0) ? (gridSel / pageItems) : 0;
                    if (curP + 1 < totalP) {
                        gridSel = (curP + 1) * pageItems;
                        if (gridSel >= files.size()) {
                            gridSel = files.size() - 1;
                        }
                        if (!files.isEmpty() && gridSel < files.size()) {
                            inputBuf.setLength(0);
                            inputBuf.append(files.get(gridSel));
                            inputPos = inputBuf.length();
                        }
                    }
                    needFullRender = true;
                    continue;
                } else if (k == Constants.KEY_ENTER) {
                    if (gridSel < files.size()) {
                        String entry = files.get(gridSel);
                        if ("../".equals(entry)) {
                            File parent = new File(currentDir).getParentFile();
                            if (parent != null) {
                                currentDir = parent.getAbsolutePath();
                                files = scanFiles(currentDir, filterSpec);
                                gridSel = 0;
                                if (!files.isEmpty()) {
                                    inputBuf.setLength(0);
                                    inputBuf.append(files.get(gridSel));
                                    inputPos = inputBuf.length();
                                }
                            }
                            needFullRender = true;
                            continue;
                        } else if (entry.endsWith("/")) {
                            String subName = entry.substring(0,
                                entry.length() - 1);
                            File sub = new File(currentDir, subName);
                            currentDir = sub.getAbsolutePath();
                            files = scanFiles(currentDir, filterSpec);
                            gridSel = 0;
                            if (!files.isEmpty()) {
                                inputBuf.setLength(0);
                                inputBuf.append(files.get(gridSel));
                                inputPos = inputBuf.length();
                            }
                            needFullRender = true;
                            continue;
                        } else {
                            File directF = new File(currentDir, entry);
                            if (mode == BROWSER_MODE_SAVE ||
                                mode == BROWSER_MODE_SAVE_BLOCK) {
                                if (directF.exists()) {
                                    if (UIModal.confirmOverwrite() !=
                                        Constants.MODAL_RES_YES) {
                                        needFullRender = true;
                                        continue;
                                    }
                                }
                            }
                            UIRender.isSplashScreen = prevSplash;
                            HAL.consoleSetCursorVis(true);
                            return directF.getPath();
                        }
                    }
                }
            } else {
                // Input box focus
                if (k == Constants.KEY_TAB) {
                    focusGrid = true;
                    if (!files.isEmpty()) {
                        if (gridSel >= files.size()) gridSel = 0;
                        inputBuf.setLength(0);
                        inputBuf.append(files.get(gridSel));
                        inputPos = inputBuf.length();
                    }
                    renderBrowserPrompt(savedPromptRow, savedLeftPad,
                                        savedBoxWidth, mode,
                                        inputBuf.toString(), inputPos,
                                        focusGrid);
                    needFullRender = true;
                    continue;
                }
                if (k == Constants.KEY_ENTER) {
                    String val = inputBuf.toString().trim();
                    if (val.isEmpty()) continue;

                    // Handle line jump syntax filename:line
                    int colon = val.lastIndexOf(':');
                    if (colon > 0 && colon + 1 < val.length()) {
                        try {
                            int l = Integer.parseInt(val.substring(colon + 1));
                            targetLine = l;
                            val = val.substring(0, colon);
                        } catch (Exception e) {}
                    }

                    // Strip optional CP/M drive prefix (e.g. "C:30.TXT")
                    if (val.length() > 2 && val.charAt(1) == ':' &&
                        Character.isLetter(val.charAt(0))) {
                        val = val.substring(2);
                    }

                    if ("../".equals(val) || "..".equals(val)) {
                        File parent = new File(currentDir).getParentFile();
                        if (parent != null) {
                            currentDir = parent.getAbsolutePath();
                            files = scanFiles(currentDir, filterSpec);
                            inputBuf.setLength(0);
                            inputPos = 0;
                            gridSel = 0;
                        }
                        needFullRender = true;
                        continue;
                    }

                    if (val.endsWith("/")) {
                        String subName = val.substring(0, val.length() - 1);
                        File sub = new File(currentDir, subName);
                        if (sub.isDirectory()) {
                            currentDir = sub.getAbsolutePath();
                            files = scanFiles(currentDir, filterSpec);
                            inputBuf.setLength(0);
                            inputPos = 0;
                            gridSel = 0;
                            needFullRender = true;
                            continue;
                        }
                    }

                    File directF = new File(val).exists() ?
                        new File(val) :
                        (new File(val).isAbsolute() ?
                            new File(val) : new File(currentDir, val));
                    if (directF.isDirectory()) {
                        currentDir = directF.getAbsolutePath();
                        files = scanFiles(currentDir, filterSpec);
                        inputBuf.setLength(0);
                        inputPos = 0;
                        gridSel = 0;
                        needFullRender = true;
                        continue;
                    }

                    if (val.contains("*") || val.contains("?")) {
                        filterSpec = val;
                        files = scanFiles(currentDir, filterSpec);
                        gridSel = 0;
                        needFullRender = true;
                        continue;
                    }

                    if (mode == BROWSER_MODE_SAVE ||
                        mode == BROWSER_MODE_SAVE_BLOCK) {
                        if (directF.exists()) {
                            if (UIModal.confirmOverwrite() !=
                                Constants.MODAL_RES_YES) {
                                needFullRender = true;
                                continue;
                            }
                        }
                    } else {
                        if (!directF.exists()) {
                            UIModal.alert("File Not Found",
                                          "'" + val + "' was not found.",
                                          "Specified file not found on disk.");
                            needFullRender = true;
                            continue;
                        }
                    }

                    UIRender.isSplashScreen = prevSplash;
                    HAL.consoleSetCursorVis(true);
                    return directF.getPath();
                }
                if (k == Constants.KEY_LEFT) {
                    if (inputPos > 0) inputPos--;
                    renderBrowserPrompt(savedPromptRow, savedLeftPad,
                                        savedBoxWidth, mode,
                                        inputBuf.toString(), inputPos,
                                        focusGrid);
                    continue;
                }
                if (k == Constants.KEY_RIGHT) {
                    if (inputPos < inputBuf.length()) inputPos++;
                    renderBrowserPrompt(savedPromptRow, savedLeftPad,
                                        savedBoxWidth, mode,
                                        inputBuf.toString(), inputPos,
                                        focusGrid);
                    continue;
                }
                if (k == Constants.KEY_HOME || k == Constants.KEY_CTRL_A) {
                    inputPos = 0;
                    renderBrowserPrompt(savedPromptRow, savedLeftPad,
                                        savedBoxWidth, mode,
                                        inputBuf.toString(), inputPos,
                                        focusGrid);
                    continue;
                }
                if (k == Constants.KEY_END || k == Constants.KEY_CTRL_E) {
                    inputPos = inputBuf.length();
                    renderBrowserPrompt(savedPromptRow, savedLeftPad,
                                        savedBoxWidth, mode,
                                        inputBuf.toString(), inputPos,
                                        focusGrid);
                    continue;
                }
                if (k == Constants.KEY_BS || k == Constants.KEY_BS_ALT ||
                    k == 8 || k == 127) {
                    if (inputPos > 0) {
                        inputBuf.deleteCharAt(inputPos - 1);
                        inputPos--;
                        renderBrowserPrompt(savedPromptRow, savedLeftPad,
                                            savedBoxWidth, mode,
                                            inputBuf.toString(), inputPos,
                                            focusGrid);
                    }
                    continue;
                }
                if (k == Constants.KEY_DEL) {
                    if (inputPos < inputBuf.length()) {
                        inputBuf.deleteCharAt(inputPos);
                        renderBrowserPrompt(savedPromptRow, savedLeftPad,
                                            savedBoxWidth, mode,
                                            inputBuf.toString(), inputPos,
                                            focusGrid);
                    }
                    continue;
                }
                if (k >= 32 && k <= 126 && inputBuf.length() < 250) {
                    inputBuf.insert(inputPos, (char) k);
                    inputPos++;
                    renderBrowserPrompt(savedPromptRow, savedLeftPad,
                                        savedBoxWidth, mode,
                                        inputBuf.toString(), inputPos,
                                        focusGrid);
                    continue;
                }
            }
        }
    }
}
