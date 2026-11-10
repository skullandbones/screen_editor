// PluginManager.java - Built-in plugins and plugin palette for SE Java
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

package se;

public final class PluginManager {
    public static final int PLUG_CTX_EDITOR = 0;
    public static final int PLUG_CTX_SPLASH = 1;
    public static final int PLUG_CTX_CONFIG = 2;
    public static final int PLUG_CTX_MEM_INFO = 3;
    public static final int PLUG_CTX_PLUGIN_MGR = 4;
    public static final int PLUG_CTX_HELP = 5;

    private static final String[][] PALETTE_ITEMS = {
        {"WORDCNT", "Modal Dialog Summary"},
        {"ROT13", "Mutates Active Document"},
        {"BEAUTIFY", "Mutates Active Document"}
    };

    private PluginManager() {}

    public static void runRot13Line() {
        Buffer b = Buffer.get();
        b.unpackLine(b.curRow);
        for (int i = 0; i < b.activeLineBuf.length(); ++i) {
            char ch = b.activeLineBuf.charAt(i);
            if (ch >= 'a' && ch <= 'z') {
                b.activeLineBuf.setCharAt(
                    i, (char) ('a' + (ch - 'a' + 13) % 26));
            } else if (ch >= 'A' && ch <= 'Z') {
                b.activeLineBuf.setCharAt(
                    i, (char) ('A' + (ch - 'A' + 13) % 26));
            }
        }
        b.activeLineDirty = true;
        b.fileModified = 1;
        b.packLine(b.curRow);
    }

    public static void runWordCount() {
        Buffer b = Buffer.get();
        b.packLine(b.curRow);
        int tot = b.lines.size();
        int words = 0;
        int chars = 0;

        for (int r = 0; r < tot; ++r) {
            String line = b.getLineText(r);
            chars += line.length();
            boolean inWord = false;
            for (int i = 0; i < line.length(); ++i) {
                char c = line.charAt(i);
                if (c == ' ' || c == '\t') {
                    inWord = false;
                } else if (!inWord) {
                    inWord = true;
                    words++;
                }
            }
        }

        String msg = String.format("Lines: %d  Words: %d  Chars: %d",
                                   tot, words, chars);
        UIModal.alert("Document Statistics", msg, "");
    }

    public static void showPluginPalette() {
        int ctx = (UIRender.isSplashScreen != 0) ?
                  PLUG_CTX_SPLASH : PLUG_CTX_EDITOR;
        showPluginPaletteCtx(ctx);
    }

    public static void showPluginPaletteCtx(int ctx) {
        int[] dims = HAL.getSize();
        int activeRows = dims[0], activeCols = dims[1];

        int width = Constants.MODAL_BOX_WIDTH;
        int height = 9;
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
        HAL.consoleSetCursorVis(false);

        while (true) {
            UIModal.drawFrame(top, left, width, height, title);

            for (int i = 0; i < 3; ++i) {
                char marker = (i == sel) ? '>' : ' ';
                String lineStr = String.format("%c[%d] %-13s%-30s",
                    marker, i, PALETTE_ITEMS[i][0], PALETTE_ITEMS[i][1]);
                UIModal.drawRowLeft(top + 3 + i, left, width, lineStr);
            }

            UIModal.drawHorizBorder(top + 6, left, width);
            UIModal.drawRowCentered(
                top + 7, left, width,
                " [Up]   [Down]=Select  [Enter]=Exec  [ESC]=Exit ");
            HAL.consoleFlush();

            int k = HAL.keyboardWaitKey();
            if (k == Constants.KEY_ESC || k == Constants.KEY_CTRL_P ||
                k == 'q' || k == 'Q') {
                if (UIRender.isSplashScreen == 0) {
                    HAL.consoleSetCursorVis(true);
                    UIRender.renderAllLines();
                }
                return;
            }
            if (k == Constants.KEY_UP) {
                sel = (sel > 0) ? sel - 1 : 2;
                continue;
            }
            if (k == Constants.KEY_DOWN || k == Constants.KEY_TAB) {
                sel = (sel + 1) % 3;
                continue;
            }
            if (k >= '0' && k <= '2') {
                sel = k - '0';
                break;
            }
            if (k == Constants.KEY_ENTER) {
                break;
            }
        }

        if (UIRender.isSplashScreen == 0) {
            HAL.consoleSetCursorVis(true);
        }
        if (sel == 0) {
            if (UIRender.isSplashScreen == 0) {
                UIRender.renderAllLines();
            }
            runWordCount();
        } else if (sel == 1) {
            runRot13Line();
            if (UIRender.isSplashScreen == 0) {
                UIRender.renderAllLines();
            }
        } else if (sel == 2) {
            Beautify.beautifyBuffer();
        }
    }
}
