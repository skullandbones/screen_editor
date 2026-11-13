// Main.java - Linux Native Java Profile entry point for SE (se-java)
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

package se;

public final class Main {
    private Main() {}

    private static void printUsage(String prog) {
        System.out.printf(
            "SE.COM (%s) - Screen Editor (Linux Native Profile)\n",
            Constants.VERSION_STR);
        System.out.printf("Usage: %s [options] [filename]\n", prog);
        System.out.println("Options:");
        System.out.println(
            "  --config <file>   Load configuration from specified file");
        System.out.println(
            "  --help, -h        Display this help message");
        System.out.println(
            "  --version, -v     Display version information");
        System.out.println(
            "  -l, --line <num>  Jump to specific line number");
    }

    public static void main(String[] args) {
        String prog = "se-java";
        String cfgPath = "";
        String filePath = "";
        int targetLine = 0;

        for (int i = 0; i < args.length; ++i) {
            String arg = args[i];
            if ("--help".equals(arg) || "-h".equals(arg)) {
                printUsage(prog);
                System.exit(0);
            } else if ("--version".equals(arg) || "-v".equals(arg)) {
                System.out.printf(
                    "SE Screen Editor - Linux Native Profile (%s)\n",
                    Constants.VERSION_STR);
                System.exit(0);
            } else if ("--config".equals(arg) && i + 1 < args.length) {
                cfgPath = args[++i];
            } else if (("-l".equals(arg) || "--line".equals(arg)) &&
                       i + 1 < args.length) {
                try {
                    targetLine = Integer.parseInt(args[++i]);
                } catch (Exception e) {}
            } else if (!arg.isEmpty() && !arg.startsWith("-")) {
                int colon = arg.lastIndexOf(':');
                if (colon > 0 && colon + 1 < arg.length()) {
                    try {
                        int num = Integer.parseInt(arg.substring(colon + 1));
                        filePath = arg.substring(0, colon);
                        targetLine = num;
                        continue;
                    } catch (Exception e) {}
                }
                filePath = arg;
            }
        }

        Config.get().initDefaults();
        if (!cfgPath.isEmpty()) {
            Config.get().loadFile(cfgPath);
        } else {
            Config.get().load();
        }

        Buffer.get().resetEmpty();
        HAL.consoleInit();
        Editor.syncGeometry();
        PluginManager.initRegistry();
        PluginManager.autoload();

        if (!filePath.isEmpty()) {
            FileIO.load(filePath);
            if (targetLine > 0) {
                Editor.jumpToLine(targetLine);
            }
            UIRender.isSplashScreen = 0;
            UIRender.clearScreen();
            UIRender.renderAllLines();
        } else {
            UIRender.clearScreen();
            UIRender.showSplashScreen();
        }

        while (UIRender.exitFlag == 0) {
            if (HAL.getResizePending()) {
                HAL.clearResizePending();
                UIRender.clearScreen();
                Editor.applyWinch();
                if (UIRender.isSplashScreen != 0) {
                    UIRender.showSplashScreen();
                } else {
                    UIRender.renderAllLines();
                }
            }

            int k = HAL.keyboardGetKey();
            if (k != 0) {
                Editor.handleKey(k);
            }
        }

        PluginManager.cleanup();
        HAL.consoleCleanup();
        System.exit(0);
    }
}
