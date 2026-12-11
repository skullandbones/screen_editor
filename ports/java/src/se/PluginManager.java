// PluginManager.java - Dynamic .so plugin loader, Host API, and Manager
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

package se;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileReader;
import java.util.ArrayList;
import java.util.List;

public final class PluginManager {
    public static final int PLUG_CTX_EDITOR = 0;
    public static final int PLUG_CTX_SPLASH = 1;
    public static final int PLUG_CTX_CONFIG = 2;
    public static final int PLUG_CTX_MEM_INFO = 3;
    public static final int PLUG_CTX_PLUGIN_MGR = 4;
    public static final int PLUG_CTX_HELP = 5;

    public static final int SE_CAP_DOC_MUTATE = 0x0004;
    public static final int SE_CAP_MODAL_UI   = 0x0008;
    public static final int SE_CAP_HAS_ABOUT  = 0x0010;
    public static final int SE_CAP_HAS_CONFIG = 0x0020;
    public static final int SE_CAP_HAS_VFS    = 0x0100;

    public static final int SE_PLUGIN_OK       = 0;
    public static final int SE_PLUGIN_LINE_MOD = 1;
    public static final int SE_PLUGIN_DOC_MOD  = 2;
    public static final int SE_PLUGIN_ERR      = -1;

    public static class Slot {
        public boolean active = false;
        public boolean isBuiltin = false;
        public String name = "--------";
        public String version = "--";
        public String description = "";
        public int capabilities = 0;
        public String soPath = "";
        public long fileSize = 0;
    }

    public static final int PLUGIN_MAX_SLOTS = 16;
    private static final Slot[] slots = new Slot[PLUGIN_MAX_SLOTS];
    public static String searchPath = "plugins:./plugins:.";
    public static boolean autoProbe = false;
    private static boolean jniLoaded = false;

    static {
        try {
            System.loadLibrary("se_plugin_jni");
            jniLoaded = true;
        } catch (UnsatisfiedLinkError e) {
            try {
                File f = new File("ports/java/build/libse_plugin_jni.so");
                if (f.exists()) {
                    System.load(f.getAbsolutePath());
                    jniLoaded = true;
                }
            } catch (Throwable t) {
                jniLoaded = false;
            }
        }
    }

    private static native int nativeInit();
    private static native int nativeLoadSo(int slot, String path);
    private static native void nativeUnloadSlot(int slot);
    private static native int nativeExecSlot(int slot, int action);
    private static native String nativeGetSlotName(int slot);
    private static native String nativeGetSlotVersion(int slot);
    private static native String nativeGetSlotDesc(int slot);
    private static native int nativeGetSlotCaps(int slot);
    private static native String nativeGetActiveLineBuf();
    private static native String nativeDlError();

    private PluginManager() {}

    public static void initRegistry() {
        for (int i = 0; i < PLUGIN_MAX_SLOTS; ++i) {
            slots[i] = new Slot();
        }

        if (jniLoaded) {
            try {
                nativeInit();
            } catch (Throwable t) {}
        }
    }

    public static int loadSoIntoSlot(int slot, String path) {
        if (slot < 0 || slot >= PLUGIN_MAX_SLOTS ||
            path == null || path.isEmpty()) {
            return -1;
        }
        if (!jniLoaded) {
            return -1;
        }
        int res = nativeLoadSo(slot, path);
        if (res < 0) {
            return -1;
        }

        slots[slot].active = true;
        slots[slot].isBuiltin = false;
        slots[slot].soPath = path;
        slots[slot].name = nativeGetSlotName(slot);
        String ver = nativeGetSlotVersion(slot);
        slots[slot].version = (ver != null && !ver.isEmpty()) ? ver : "--";
        slots[slot].description = nativeGetSlotDesc(slot);
        slots[slot].capabilities = nativeGetSlotCaps(slot);
        try {
            File f = new File(path);
            slots[slot].fileSize = f.exists() ? f.length() : 0;
        } catch (Throwable t) {
            slots[slot].fileSize = 0;
        }
        return slot;
    }

    public static int loadSo(String path) {
        if (path == null || path.isEmpty()) return -1;
        for (int i = 0; i < PLUGIN_MAX_SLOTS; ++i) {
            if (!slots[i].active) {
                return loadSoIntoSlot(i, path);
            }
        }
        return -1;
    }

    public static void unloadSlot(int slot) {
        if (slot >= 0 && slot < PLUGIN_MAX_SLOTS && slots[slot].active) {
            if (!slots[slot].isBuiltin && jniLoaded) {
                nativeUnloadSlot(slot);
            }
            slots[slot].active = false;
            slots[slot].isBuiltin = false;
            slots[slot].name = "--------";
            slots[slot].description = "";
            slots[slot].capabilities = 0;
            slots[slot].soPath = "";
            slots[slot].fileSize = 0;
        }
    }

    public static void cleanup() {
        for (int i = 0; i < PLUGIN_MAX_SLOTS; ++i) {
            unloadSlot(i);
        }
    }

    public static int execSlot(int slot, int action) {
        if (slot < 0 || slot >= PLUGIN_MAX_SLOTS || !slots[slot].active) {
            return -1;
        }

        Buffer b = Buffer.get();
        b.packLine(b.curRow);
        b.unpackLine(b.curRow);

        if (slots[slot].isBuiltin) {
            if (action == 0) {
                if (slot == 2) {
                    Beautify.beautifyBuffer();
                    return SE_PLUGIN_DOC_MOD;
                }
            } else if (action == 1) {
                String title = "About " + slots[slot].name;
                UIModal.alert(title, slots[slot].description,
                              "Built-in Editor Plugin");
                return SE_PLUGIN_OK;
            } else if (action == 2) {
                UIModal.alert("Configuration",
                              "This plugin has no configurable settings.",
                              "Default parameters are active.");
                return SE_PLUGIN_OK;
            }
            return SE_PLUGIN_OK;
        }

        if (!jniLoaded) {
            return -1;
        }

        int res = nativeExecSlot(slot, action);

        if (res == SE_PLUGIN_LINE_MOD) {
            String modLine = nativeGetActiveLineBuf();
            b.activeLineBuf.setLength(0);
            b.activeLineBuf.append(modLine);
            b.activeLineDirty = true;
            b.fileModified = 1;
            b.packLine(b.curRow);
            UIRender.renderLine(b.curRow);
            UIRender.renderStatusBar();
        } else if (res == SE_PLUGIN_DOC_MOD) {
            b.fileModified = 1;
            b.packLine(b.curRow);
            b.unpackLine(b.curRow);
            UIRender.clearScreen();
            UIRender.renderAllLines();
        }

        return res;
    }

    public static String resolveSoPath(String name) {
        if (name == null || name.isEmpty()) return null;
        if (name.contains("/")) {
            File f = new File(name);
            return f.exists() ? f.getPath() : null;
        }

        int dot = name.lastIndexOf('.');
        String base = (dot > 0) ? name.substring(0, dot) : name;
        String baseLower = base.toLowerCase();

        String[] dirs = searchPath.split(":");
        for (String d : dirs) {
            String dir = d.trim();
            if (dir.isEmpty()) continue;
            if (name.endsWith(".so")) {
                File probe = new File(dir, name);
                if (probe.exists()) return probe.getPath();
            }
            File probe = new File(dir, baseLower + ".so");
            if (probe.exists()) return probe.getPath();
        }
        return null;
    }

    public static boolean savePluginCfg() {
        File cfg = new File("plugins");
        File target = cfg.exists() ? new File("plugins/PLUGIN.CFG")
                                  : new File("PLUGIN.CFG");
        try (java.io.PrintWriter pw = new java.io.PrintWriter(
                new java.io.FileWriter(target))) {
            pw.println("# Linux Screen Editor (SE) Plugin Configuration");
            pw.println("SEARCH_PATH=" + searchPath);
            pw.println("AUTO_PROBE=" + (autoProbe ? "1" : "0"));
            pw.println();

            for (int i = 0; i < PLUGIN_MAX_SLOTS; ++i) {
                if (slots[i].active && slots[i].soPath != null &&
                    !slots[i].soPath.isEmpty()) {
                    File sf = new File(slots[i].soPath);
                    pw.println("SLOT" + i + "=" + sf.getName());
                } else {
                    pw.println("SLOT" + i + "=");
                }
            }
            return true;
        } catch (Exception e) {
            try (java.io.PrintWriter pw = new java.io.PrintWriter(
                    new java.io.FileWriter("PLUGIN.CFG"))) {
                pw.println("# Linux Screen Editor (SE) Plugin Configuration");
                pw.println("SEARCH_PATH=" + searchPath);
                pw.println("AUTO_PROBE=" + (autoProbe ? "1" : "0"));
                pw.println();

                for (int i = 0; i < PLUGIN_MAX_SLOTS; ++i) {
                    if (slots[i].active && slots[i].soPath != null &&
                        !slots[i].soPath.isEmpty()) {
                        File sf = new File(slots[i].soPath);
                        pw.println("SLOT" + i + "=" + sf.getName());
                    } else {
                        pw.println("SLOT" + i + "=");
                    }
                }
                return true;
            } catch (Exception e2) {
                return false;
            }
        }
    }

    public static void autoload() {
        File cfg = new File("plugins/PLUGIN.CFG");
        if (!cfg.exists()) {
            cfg = new File("PLUGIN.CFG");
        }
        if (!cfg.exists()) {
            return;
        }
        try (BufferedReader br = new BufferedReader(new FileReader(cfg))) {
            String line;
            while ((line = br.readLine()) != null) {
                    line = line.trim();
                    if (line.isEmpty() || line.startsWith("#") ||
                        line.startsWith(";")) {
                        continue;
                    }
                    if (line.startsWith("SEARCH_PATH=")) {
                        String sp = line.substring(12).trim();
                        if (sp.equals("default") || sp.isEmpty()) {
                            searchPath = "plugins:./plugins:.";
                        } else {
                            searchPath = sp;
                        }
                        continue;
                    }
                    if (line.startsWith("AUTO_PROBE=")) {
                        String v = line.substring(11).trim();
                        autoProbe = v.equals("1") ||
                                    v.equalsIgnoreCase("y");
                        continue;
                    }
                    if (line.startsWith("SLOT")) {
                        int eq = line.indexOf('=', 4);
                        if (eq > 4 && eq <= 6) {
                            try {
                                int slot = Integer.parseInt(
                                    line.substring(4, eq));
                                if (slot >= 0 && slot < PLUGIN_MAX_SLOTS) {
                                    String raw = line.substring(eq + 1);
                                    int comma = raw.indexOf(',');
                                    if (comma >= 0) {
                                        raw = raw.substring(0, comma);
                                    }
                                    String name = raw.trim();
                                    if (!name.isEmpty()) {
                                        String resolved = resolveSoPath(name);
                                        if (resolved != null) {
                                            loadSoIntoSlot(slot, resolved);
                                        }
                                    }
                                }
                            } catch (NumberFormatException nfe) {}
                        }
                    }
                }
            } catch (Exception e) {}

        if (autoProbe) {
            if (!slots[0].active) {
                String p = resolveSoPath("wordcnt.so");
                if (p != null) loadSoIntoSlot(0, p);
            }
            if (!slots[1].active) {
                String p = resolveSoPath("rot13.so");
                if (p != null) loadSoIntoSlot(1, p);
            }
            if (!slots[2].active) {
                String p = resolveSoPath("beautify.so");
                if (p != null) loadSoIntoSlot(2, p);
            }
            if (!slots[3].active) {
                String p = resolveSoPath("markdown.so");
                if (p != null) loadSoIntoSlot(3, p);
            }
        }
    }

    // Host API Callbacks invoked via JNI
    public static String hostFetchLine(int row) {
        Buffer b = Buffer.get();
        if (row < 0 || row >= b.lines.size()) return "";
        return b.getLineText(row);
    }

    public static int hostStoreLine(int row, String text) {
        Buffer b = Buffer.get();
        if (row < 0 || row >= b.lines.size()) return -1;
        b.packLine(b.curRow);
        if (text != null && text.length() > Constants.MAX_LINE_CHARS) {
            text = text.substring(0, Constants.MAX_LINE_CHARS);
        }
        b.lines.set(row, text != null ? text : "");
        b.fileModified = 1;
        if (row == b.curRow) {
            b.unpackLine(row);
        }
        return 0;
    }

    public static int hostInsertLine(int row, String text) {
        Buffer b = Buffer.get();
        if (row < 0 || row > b.lines.size()) return -1;
        b.packLine(b.curRow);
        if (text != null && text.length() > Constants.MAX_LINE_CHARS) {
            text = text.substring(0, Constants.MAX_LINE_CHARS);
        }
        if (b.insertLineAt(row, text) != 0) return -1;
        b.fileModified = 1;
        if (b.curRow >= row) {
            b.curRow++;
        }
        b.unpackLine(b.curRow);
        return 0;
    }

    public static int hostDeleteLine(int row) {
        Buffer b = Buffer.get();
        if (row < 0 || row >= b.lines.size()) return -1;
        b.packLine(b.curRow);
        if (b.deleteLineAt(row) != 0) return -1;
        b.fileModified = 1;
        if (b.curRow >= b.lines.size()) {
            b.curRow = b.lines.isEmpty() ? 0 : b.lines.size() - 1;
        }
        b.unpackLine(b.curRow);
        return 0;
    }

    public static void hostClearDocument() {
        Buffer.get().resetEmpty();
    }

    public static int hostGetTotalLines() {
        return Buffer.get().lines.size();
    }

    public static int hostGetCursorRow() {
        return Buffer.get().curRow;
    }

    public static int hostGetCursorCol() {
        return Buffer.get().curCol;
    }

    public static void hostSetCursor(int row, int col) {
        Buffer b = Buffer.get();
        b.packLine(b.curRow);
        if (row >= b.lines.size()) {
            row = b.lines.isEmpty() ? 0 : b.lines.size() - 1;
        }
        b.curRow = row;
        b.unpackLine(b.curRow);
        if (col > b.activeLineBuf.length()) {
            col = b.activeLineBuf.length();
        }
        b.curCol = col;
    }

    public static int hostGetRows() {
        return HAL.getSize()[0];
    }

    public static int hostGetCols() {
        return HAL.getSize()[1];
    }

    public static void hostPutc(char c) {
        HAL.consolePutc(c);
    }

    public static void hostPrintStr(String s) {
        HAL.consolePuts(s);
    }

    public static int hostGetKey() {
        int k = HAL.keyboardGetKey();
        if (k == 0) return 0;
        switch (k) {
            case Constants.KEY_UP: return 256;
            case Constants.KEY_DOWN: return 257;
            case Constants.KEY_LEFT: return 258;
            case Constants.KEY_RIGHT: return 259;
            case Constants.KEY_HOME: return 260;
            case Constants.KEY_END: return 261;
            case Constants.KEY_PGUP: return 262;
            case Constants.KEY_PGDN: return 263;
            case Constants.KEY_INS: return 264;
            case Constants.KEY_DEL: return 127;
            default: return k;
        }
    }

    public static void hostLocate(int row, int col) {
        HAL.consoleLocate(row, col);
    }

    public static void hostHideCursor() {
        HAL.consoleSetCursorVis(false);
    }

    public static void hostShowCursor() {
        HAL.consoleSetCursorVis(true);
    }

    public static void hostRedrawScreen() {
        UIRender.clearScreen();
        UIRender.renderAllLines();
    }

    public static void hostRenderStatusBar() {
        UIRender.renderStatusBar();
    }

    public static void hostModalAlert(String title, String m1, String m2) {
        UIModal.alert(title, m1, m2);
    }

    public static int hostModalConfirm(String title, String msg) {
        return UIModal.confirm(title, msg, "");
    }

    public static int[] hostGetBlockBounds() {
        if (Block.getMode() == Constants.BLOCK_OFF) return null;
        return Block.getNormBounds();
    }

    public static String hostGetDocFilename() {
        return Buffer.get().currentFilename;
    }

    public static String hostSaveFileDialog(String prefill) {
        String res = UIBrowser.saveDialog(prefill);
        return res != null ? res : "";
    }

    public static void showPluginPalette() {
        int ctx = (UIRender.isSplashScreen != 0) ?
                  PLUG_CTX_SPLASH : PLUG_CTX_EDITOR;
        showPluginPaletteCtx(ctx);
    }

    public static void showPluginPaletteCtx(int ctx) {
        int[] activeIndices = new int[PLUGIN_MAX_SLOTS];
        int numItems = 0;
        for (int i = 0; i < PLUGIN_MAX_SLOTS; ++i) {
            if (slots[i].active) {
                activeIndices[numItems++] = i;
            }
        }

        if (numItems == 0) {
            UIModal.alert("Plugin Palette", "No plugins are currently loaded.",
                          "Use Ctrl+Z to load dynamic plugins.");
            return;
        }

        int[] dims = HAL.getSize();
        int activeRows = dims[0], activeCols = dims[1];

        int maxVis = (activeRows >= 32) ? PLUGIN_MAX_SLOTS : 8;
        int visRows = Math.min(numItems, maxVis);
        int width = 50;
        int height = visRows + 6;
        int top = (activeRows > height) ? ((activeRows - height) / 2) + 1 : 1;
        int left = (activeCols > width) ? ((activeCols - width) / 2) + 1 : 1;

        String title = "          All Available Installed Plugins       ";
        switch (ctx) {
            case PLUG_CTX_EDITOR:
                title = "        Plugins for Editor (Run Plugin)         ";
                break;
            case PLUG_CTX_SPLASH:
                title = "          All Available Installed Plugins       ";
                break;
            case PLUG_CTX_CONFIG:
                title = "       Plugins with Configurable Settings       ";
                break;
            case PLUG_CTX_MEM_INFO:
                title = "        Plugins with Far RAM Memory Usage       ";
                break;
            case PLUG_CTX_PLUGIN_MGR:
                title = "            Installed Plugin Catalog            ";
                break;
            case PLUG_CTX_HELP:
                title = "       Plugins with Embedded Documentation      ";
                break;
            default:
                break;
        }

        int sel = 0;
        int scrollTop = 0;
        HAL.consoleSetCursorVis(false);

        while (true) {
            if (sel < scrollTop) {
                scrollTop = sel;
            } else if (sel >= scrollTop + visRows) {
                scrollTop = sel - visRows + 1;
            }

            UIModal.drawFrame(top, left, width, height, title);

            for (int row = 0; row < visRows; ++row) {
                int idx = scrollTop + row;
                char marker = (idx == sel) ? '>' : ' ';
                int slotIdx = activeIndices[idx];
                String lineStr = String.format("%c[%02d] %-12.12s%-30.30s",
                    marker, slotIdx, slots[slotIdx].name,
                    slots[slotIdx].description);
                UIModal.drawRowLeft(top + 3 + row, left, width, lineStr);
            }

            UIModal.drawHorizBorder(top + 3 + visRows, left, width);
            UIModal.drawRowCentered(
                top + 4 + visRows, left, width,
                " [Up]   [Down]=Select  [Enter]=Exec  [ESC]=Exit ");
            HAL.consoleFlush();

            int k = HAL.keyboardWaitKey();
            if (k == Constants.KEY_ESC || k == Constants.KEY_CTRL_P ||
                k == 'q' || k == 'Q') {
                if (UIRender.isSplashScreen == 0) {
                    HAL.consoleSetCursorVis(true);
                    UIRender.clearScreen();
                    UIRender.renderAllLines();
                }
                return;
            }
            if (k == Constants.KEY_UP) {
                sel = (sel > 0) ? sel - 1 : numItems - 1;
                continue;
            }
            if (k == Constants.KEY_DOWN || k == Constants.KEY_TAB) {
                sel = (sel + 1) % numItems;
                continue;
            }
            if (k >= '0' && k <= '9') {
                int targetSlot = k - '0';
                for (int i = 0; i < numItems; ++i) {
                    if (activeIndices[i] == targetSlot) {
                        sel = i;
                        k = Constants.KEY_ENTER;
                        break;
                    }
                }
            }
            if (k == Constants.KEY_ENTER || k == 10 || k == 13) {
                while (HAL.keyboardCheckKey()) {
                    int dk = HAL.keyboardGetKey();
                    if (dk != 13 && dk != 10 &&
                        dk != Constants.KEY_ENTER && dk > 0) {
                        break;
                    }
                }
                int slotToExec = activeIndices[sel];
                if (UIRender.isSplashScreen == 0) {
                    HAL.consoleSetCursorVis(true);
                }
                int res = execSlot(slotToExec, 0);
                if (res == Constants.KEY_CTRL_Q || res == 17) {
                    if (UIModal.confirmSaveChanges() !=
                        Constants.MODAL_RES_CANCEL) {
                        UIRender.exitFlag = 1;
                    }
                }
                HAL.consoleClear();
                if (UIRender.isSplashScreen == 0) {
                    HAL.consoleSetCursorVis(true);
                    UIRender.clearScreen();
                    UIRender.renderAllLines();
                }
                return;
            }
        }
    }

    public static void pluginManagerUI() {
        int prevSplash = UIRender.isSplashScreen;
        UIRender.isSplashScreen = 1;
        int sel = 0;
        int scrollTop = 0;

        HAL.consoleSetCursorVis(false);

        while (true) {
            int[] dims = HAL.getSize();
            int visRows = (dims[0] >= 32) ? PLUGIN_MAX_SLOTS : 8;
            if (visRows >= PLUGIN_MAX_SLOTS) {
                scrollTop = 0;
            } else if (sel < scrollTop) {
                scrollTop = sel;
            } else if (sel >= scrollTop + visRows) {
                scrollTop = sel - visRows + 1;
            }

            int activeCount = 0;
            for (int i = 0; i < PLUGIN_MAX_SLOTS; ++i) {
                if (slots[i].active) {
                    activeCount++;
                }
            }

            String spDisp = (searchPath.length() > 32) ?
                searchPath.substring(0, 32) : searchPath;

            List<String> lines = new ArrayList<>(8 + visRows);
            lines.add("              SE - Plugin Manager " +
                      "(64-Bit Dynamic Shared Objects)");
            lines.add("");
            lines.add(String.format(
                "   Search: [%-32.32s]               Loaded: [%d/16]",
                spDisp, activeCount));
            lines.add("");
            lines.add("  Slot  Plugin Name  Ver    Type Size    Exec Mode  " +
                      "Capabilities  Status  ");
            lines.add("  -----+------------+------+----+-------+----------+" +
                      "-------------+--------");

            for (int row = 0; row < visRows; ++row) {
                int i = scrollTop + row;
                char marker = (i == sel) ? '>' : ' ';
                if (slots[i].active) {
                    String nameStr = slots[i].name;
                    String verStr = (slots[i].version != null &&
                                     !slots[i].version.isEmpty()) ?
                        slots[i].version : "--";
                    String typeStr = slots[i].isBuiltin ? "BLTN" : "SO";
                    String modeStr = slots[i].isBuiltin ?
                        "BUILTIN" : "SHARED LIB";
                    String sizeStr = (slots[i].fileSize > 0) ?
                        slots[i].fileSize + "B" : "--";
                    int caps = slots[i].capabilities;
                    String capStr = "Standard";
                    if ((caps & 0x0004) != 0 && (caps & 0x0008) != 0) {
                        capStr = "Doc, Modal";
                    } else if ((caps & 0x0004) != 0) {
                        capStr = "Doc Mutate";
                    } else if ((caps & 0x0008) != 0) {
                        capStr = "Modal UI";
                    } else if ((caps & 0x0001) != 0) {
                        capStr = "Filter";
                    } else if ((caps & 0x0002) != 0) {
                        capStr = "Read Only";
                    }

                    lines.add(String.format(
                        "  %c[%02d] %-12.12s %-6.6s %-4.4s %-7.7s %-10.10s " +
                        "%-13.13s [Ready] ",
                        marker, i, nameStr, verStr, typeStr, sizeStr,
                        modeStr, capStr));
                } else {
                    lines.add(String.format(
                        "  %c[%02d] %-12.12s %-6.6s %-4.4s %-7.7s %-10.10s " +
                        "%-13.13s [Free]  ",
                        marker, i, "(empty slot)", "--", "--", "--", "--",
                        "--"));
                }
            }

            lines.add("");
            lines.add(" [Up/Dn]=Sel   [L]=Load   [U]=Unload   [P]=Path   " +
                      "[S]=Save Config   [Q]=Exit");

            UIRender.renderCenteredTextBlock(lines, 75);
            HAL.consoleFlush();

            int k = HAL.keyboardWaitKey();
            if (k == Constants.KEY_ESC || k == 'q' || k == 'Q') {
                break;
            }
            if (k == Constants.KEY_UP) {
                sel = (sel > 0) ? sel - 1 : (PLUGIN_MAX_SLOTS - 1);
            } else if (k == Constants.KEY_DOWN || k == Constants.KEY_TAB) {
                sel = (sel + 1) % PLUGIN_MAX_SLOTS;
            } else if (k >= '0' && k <= '9') {
                sel = k - '0';
            } else if (k == 'p' || k == 'P') {
                StringBuilder spBuf = new StringBuilder();
                spBuf.append(searchPath);
                int res = UIModal.promptText("Plugin Search Path",
                                             "Path (colon-separated):",
                                             spBuf, 128);
                if (res == Constants.MODAL_RES_OK && spBuf.length() > 0) {
                    searchPath = spBuf.toString().trim();
                }
            } else if (k == 's' || k == 'S') {
                if (savePluginCfg()) {
                    UIModal.alert("Save Plugin Configuration",
                        "[Saved to PLUGIN.CFG]",
                        "Press any key to continue");
                } else {
                    UIModal.alert("Save Failed",
                        "Could not write to PLUGIN.CFG",
                        "Press any key to continue");
                }
            } else if (k == 'u' || k == 'U') {
                unloadSlot(sel);
            } else if (k == 'l' || k == 'L' ||
                       ((k == Constants.KEY_ENTER || k == 10 || k == 13) &&
                        !slots[sel].active)) {
                String path = UIBrowser.loadPluginDialog();
                if (path != null && !path.trim().isEmpty()) {
                    String raw = path.trim();
                    String resolved = resolveSoPath(raw);
                    String target = (resolved != null) ? resolved : raw;
                    if (loadSoIntoSlot(sel, target) < 0) {
                        String err = nativeDlError();
                        UIModal.alert("Load Failed",
                            "Could not load shared object.",
                            (err != null && !err.isEmpty()) ?
                            err : "Unknown error");
                    }
                }
            } else if (k == 'a' || k == 'A') {
                if (slots[sel].active) {
                    execSlot(sel, 1);
                }
            } else if (k == Constants.KEY_ENTER || k == 10 || k == 13) {
                if (slots[sel].active) {
                    execSlot(sel, 0);
                    break;
                }
            }
        }

        UIRender.isSplashScreen = prevSplash;
        UIRender.clearScreen();
        if (prevSplash == 0) {
            HAL.consoleSetCursorVis(true);
            UIRender.renderAllLines();
        }
    }
}
