// Config.java - Configuration state and SE.CFG management for SE Java
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

package se;

import java.io.BufferedReader;
import java.io.BufferedWriter;
import java.io.File;
import java.io.FileReader;
import java.io.FileWriter;
import java.io.IOException;

public final class Config {
    public int tabWidth = 8;
    public boolean wordWrap = false;
    public boolean autoIndent = true;
    public boolean stripCR = true;
    public boolean syntaxHighlight = false;
    public boolean lineNumbers = false;
    public int screenMode = Constants.MODE_80X24;
    public int fileFormat = Constants.FMT_LINUX;
    public int ramdriveMode = Constants.RAMDRV_OVERWRITE;
    public int pluginMode = Constants.PLUGIN_AUTOLOAD;
    public int linesMode = 0; // 0 = 16K, 1 = 32K
    public boolean configLoaded = false;
    public String currentConfigPath = "";

    private static final Config INSTANCE = new Config();

    public static Config get() {
        return INSTANCE;
    }

    public void initDefaults() {
        tabWidth = 8;
        wordWrap = false;
        autoIndent = true;
        stripCR = true;
        syntaxHighlight = false;
        lineNumbers = false;
        screenMode = Constants.MODE_80X24;
        fileFormat = Constants.FMT_LINUX;
        ramdriveMode = Constants.RAMDRV_OVERWRITE;
        pluginMode = Constants.PLUGIN_AUTOLOAD;
        linesMode = 0;
        configLoaded = false;
        currentConfigPath = "";
    }

    public boolean loadFile(String path) {
        File f = new File(path);
        if (!f.exists() || !f.isFile()) {
            return false;
        }
        try (BufferedReader br = new BufferedReader(new FileReader(f))) {
            String line;
            while ((line = br.readLine()) != null) {
                line = line.trim();
                if (line.isEmpty() || line.startsWith("#") ||
                    line.startsWith(";")) {
                    continue;
                }
                int eq = line.indexOf('=');
                if (eq < 0) continue;
                String k = line.substring(0, eq).trim().toUpperCase();
                String v = line.substring(eq + 1).trim().toUpperCase();

                if ("TAB".equals(k)) {
                    try {
                        tabWidth = Integer.parseInt(v);
                    } catch (Exception e) {}
                } else if ("WRAP".equals(k)) {
                    wordWrap = "1".equals(v) || "ON".equals(v) ||
                               "TRUE".equals(v) || "YES".equals(v);
                } else if ("INDENT".equals(k)) {
                    autoIndent = "1".equals(v) || "ON".equals(v) ||
                                 "TRUE".equals(v) || "YES".equals(v);
                } else if ("STRIPCR".equals(k)) {
                    stripCR = "1".equals(v) || "ON".equals(v) ||
                              "TRUE".equals(v) || "YES".equals(v);
                } else if ("SCREEN".equals(k)) {
                    if ("120X40".equals(v)) {
                        screenMode = Constants.MODE_120X40;
                    } else if ("NATIVE".equals(v)) {
                        screenMode = Constants.MODE_NATIVE;
                    } else {
                        screenMode = Constants.MODE_80X24;
                    }
                } else if ("FORMAT".equals(k)) {
                    if ("CPM".equals(v) || "CRLF".equals(v)) {
                        fileFormat = Constants.FMT_CPM;
                    } else {
                        fileFormat = Constants.FMT_LINUX;
                    }
                } else if ("RAMDRV".equals(k)) {
                    if ("PROTECTED".equals(v)) {
                        ramdriveMode = Constants.RAMDRV_PROTECTED;
                    } else if ("HIBERNATE".equals(v)) {
                        ramdriveMode = Constants.RAMDRV_HIBERNATE;
                    } else {
                        ramdriveMode = Constants.RAMDRV_OVERWRITE;
                    }
                } else if ("LINES".equals(k)) {
                    linesMode = "32K".equals(v) ? 1 : 0;
                }
            }
            configLoaded = true;
            currentConfigPath = path;
            return true;
        } catch (IOException e) {
            return false;
        }
    }

    public boolean load() {
        if (loadFile(Constants.CONFIG_FILENAME)) {
            return true;
        }
        String home = System.getProperty("user.home", "");
        if (!home.isEmpty()) {
            String homePath = home + File.separator + Constants.CONFIG_FILENAME;
            if (loadFile(homePath)) {
                return true;
            }
        }
        return false;
    }

    public boolean saveFile(String path) {
        File f = new File(path);
        try (BufferedWriter bw = new BufferedWriter(new FileWriter(f))) {
            bw.write("# SE Configuration File\r\n");
            bw.write("TAB=" + tabWidth + "\r\n");
            bw.write("WRAP=" + (wordWrap ? "1" : "0") + "\r\n");
            bw.write("INDENT=" + (autoIndent ? "1" : "0") + "\r\n");
            bw.write("STRIPCR=" + (stripCR ? "1" : "0") + "\r\n");
            bw.write("SCREEN=" + (screenMode == Constants.MODE_120X40
                ? "120X40" : (screenMode == Constants.MODE_NATIVE
                ? "NATIVE" : "80X24")) + "\r\n");
            bw.write("FORMAT=" + (fileFormat == Constants.FMT_CPM
                ? "CPM" : "LINUX") + "\r\n");
            bw.write("RAMDRV=" + (ramdriveMode == Constants.RAMDRV_PROTECTED
                ? "PROTECTED" : (ramdriveMode == Constants.RAMDRV_HIBERNATE
                ? "HIBERNATE" : "OVERWRITE")) + "\r\n");
            bw.write("LINES=" + (linesMode != 0 ? "32K" : "16K") + "\r\n");
            configLoaded = true;
            currentConfigPath = path;
            return true;
        } catch (IOException e) {
            return false;
        }
    }

    public boolean save() {
        String path = currentConfigPath.isEmpty() ?
                      Constants.CONFIG_FILENAME : currentConfigPath;
        return saveFile(path);
    }
}
