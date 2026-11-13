// HAL.java - Terminal driver and Hardware Abstraction Layer for SE Java
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

package se;

import java.io.BufferedReader;
import java.io.FileDescriptor;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStreamReader;

public final class HAL {
    private static String origStty = null;
    private static boolean rawModeActive = false;
    private static boolean resizePending = false;

    private static final int OUT_BUF_CAP = 8192;
    private static final byte[] outBuf = new byte[OUT_BUF_CAP];
    private static int outBufLen = 0;

    private static final int KEY_BUF_CAP = 512;
    private static final int[] keyBuf = new int[KEY_BUF_CAP];
    private static int keyHead = 0;
    private static int keyTail = 0;

    static {
        Runtime.getRuntime().addShutdownHook(new Thread(() -> {
            disableRawMode();
        }));
    }

    private HAL() {}

    private static String exec(String cmd) {
        try {
            Process p = new ProcessBuilder("/bin/sh", "-c", cmd)
                .redirectInput(ProcessBuilder.Redirect.INHERIT)
                .start();
            try (BufferedReader r = new BufferedReader(
                    new InputStreamReader(p.getInputStream()))) {
                String line = r.readLine();
                p.waitFor();
                return line;
            }
        } catch (Exception e) {
            return null;
        }
    }

    public static boolean getResizePending() {
        return resizePending;
    }

    public static void clearResizePending() {
        resizePending = false;
    }

    public static boolean enableRawMode() {
        if (rawModeActive) return true;

        origStty = exec("stty -g 2>/dev/null");
        exec("stty raw -echo min 0 time 1 2>/dev/null");

        rawModeActive = true;
        return true;
    }

    public static void disableRawMode() {
        if (!rawModeActive) return;
        if (origStty != null && !origStty.isEmpty()) {
            exec("stty " + origStty + " 2>/dev/null");
        } else {
            exec("stty sane 2>/dev/null");
        }
        rawModeActive = false;
    }

    public static void consoleFlush() {
        if (outBufLen == 0) return;
        try {
            System.out.write(outBuf, 0, outBufLen);
            System.out.flush();
        } catch (Exception e) {}
        outBufLen = 0;
    }

    public static void consolePutc(char c) {
        if (outBufLen >= OUT_BUF_CAP) {
            consoleFlush();
        }
        outBuf[outBufLen++] = (byte) c;
    }

    public static void consolePuts(String s) {
        if (s == null) return;
        int len = s.length();
        for (int i = 0; i < len; ++i) {
            consolePutc(s.charAt(i));
        }
    }

    public static void consoleClear() {
        consolePuts("\033[2J\033[H");
    }

    public static void consoleClearEol() {
        consolePuts("\033[K");
    }

    public static void consoleLocate(int row, int col) {
        consolePuts("\033[" + row + ";" + col + "H");
    }

    public static void consoleSetAttr(int attr) {
        switch (attr) {
            case Constants.ATTR_INVERSE:
                consolePuts("\033[7m");
                break;
            case Constants.ATTR_DIM:
                consolePuts("\033[2m");
                break;
            case Constants.ATTR_BOLD:
                consolePuts("\033[1m");
                break;
            case Constants.ATTR_NORMAL:
            default:
                consolePuts("\033[0m");
                break;
        }
    }

    public static void consoleSetCursorVis(boolean visible) {
        if (visible) {
            consolePuts("\033[?25h");
        } else {
            consolePuts("\033[?25l");
        }
    }

    public static int[] getNativeSize() {
        String out = exec("stty size 2>/dev/null");
        if (out != null) {
            String[] parts = out.trim().split("\\s+");
            if (parts.length >= 2) {
                try {
                    int r = Integer.parseInt(parts[0]);
                    int c = Integer.parseInt(parts[1]);
                    if (r > 0 && c > 0) {
                        return new int[]{r, c};
                    }
                } catch (Exception e) {}
            }
        }
        return new int[]{Constants.ROWS_24, Constants.COLS_80};
    }

    public static int[] getSize() {
        Config cfg = Config.get();
        if (cfg.screenMode == Constants.MODE_80X24) {
            return new int[]{Constants.ROWS_24, Constants.COLS_80};
        } else if (cfg.screenMode == Constants.MODE_120X40) {
            return new int[]{Constants.ROWS_40, Constants.COLS_120};
        } else {
            return getNativeSize();
        }
    }

    public static void consoleInit() {
        enableRawMode();
        consoleFlush();
        consoleSetAttr(Constants.ATTR_NORMAL);
        consoleSetCursorVis(true);
        consoleClear();
    }

    public static void consoleShutdown() {
        consoleSetAttr(Constants.ATTR_NORMAL);
        consoleSetCursorVis(true);
        consoleClear();
        consoleFlush();
        String exitMsg = "\r\nExiting SE. Returned to OS prompt.\r\n";
        System.out.print(exitMsg);
        System.out.flush();
        disableRawMode();
    }

    public static void consoleCleanup() {
        consoleShutdown();
    }

    private static int fillRawBuf(int timeoutMs) {
        if (keyHead < keyTail) {
            return keyTail - keyHead;
        }
        keyHead = 0;
        keyTail = 0;

        long deadline = System.currentTimeMillis() + timeoutMs;
        while (System.currentTimeMillis() <= deadline) {
            try {
                int avail = System.in.available();
                if (avail > 0) {
                    while (avail > 0 && keyTail < KEY_BUF_CAP) {
                        int b = System.in.read();
                        if (b < 0) break;
                        keyBuf[keyTail++] = b;
                        avail--;
                    }
                    return keyTail;
                }
            } catch (Exception e) {
                return 0;
            }
            try { Thread.sleep(5); } catch (InterruptedException ie) {}
        }
        return 0;
    }

    private static int getRawByte(int timeoutMs) {
        if (keyHead < keyTail) {
            return keyBuf[keyHead++];
        }
        if (fillRawBuf(timeoutMs) > 0) {
            return keyBuf[keyHead++];
        }
        return -1;
    }

    private static void ungetRawByte(int b) {
        if (b < 0) return;
        if (keyHead > 0) {
            keyBuf[--keyHead] = b;
        } else if (keyTail < KEY_BUF_CAP) {
            System.arraycopy(keyBuf, 0, keyBuf, 1, keyTail);
            keyBuf[0] = b;
            keyTail++;
        }
    }

    private static void drainCsiSequence() {
        for (int i = 0; i < 32; ++i) {
            int b = getRawByte(25);
            if (b < 0) break;
            if (b == 27) {
                ungetRawByte(b);
                break;
            }
            if (b >= 64 && b <= 126) break;
        }
    }

    public static int keyboardGetKey() {
        consoleFlush();
        int b0 = getRawByte(50);
        if (b0 < 0) return 0;

        if (b0 == Constants.KEY_BS_ALT) return Constants.KEY_BS;
        if (b0 == 10) return Constants.KEY_ENTER;
        if (b0 != Constants.KEY_ESC) return b0;

        // Standalone ESC disambiguation (25-50ms peeking window)
        int b1 = getRawByte(35);
        if (b1 < 0) return Constants.KEY_ESC;

        if (b1 == '<' || b1 == 't' || b1 == 'T') return Constants.KEY_CTRL_T;
        if (b1 == '>' || b1 == 'b' || b1 == 'B') return Constants.KEY_CTRL_G;

        if (b1 == '[') {
            int b2 = getRawByte(25);
            if (b2 < 0) return 0;

            switch (b2) {
                case 'A': return Constants.KEY_UP;
                case 'B': return Constants.KEY_DOWN;
                case 'C': return Constants.KEY_RIGHT;
                case 'D': return Constants.KEY_LEFT;
                case 'a': return Constants.KEY_SHIFT_UP;
                case 'b': return Constants.KEY_SHIFT_DOWN;
                case 'c': return Constants.KEY_SHIFT_RIGHT;
                case 'd': return Constants.KEY_SHIFT_LEFT;
                case 'H': return Constants.KEY_HOME;
                case 'F': return Constants.KEY_END;
                case 'L':
                case '@': return Constants.KEY_INS;
                case 'I': return Constants.KEY_PGUP;
                case 'G': return Constants.KEY_PGDN;
                default:
                    if ((b2 >= '0' && b2 <= '9') || b2 == ';') {
                        int prefix = 0;
                        int modifier = 0;
                        boolean inMod = false;
                        while (b2 >= 0 && ((b2 >= '0' && b2 <= '9') ||
                                           b2 == ';')) {
                            if (b2 == ';') {
                                inMod = true;
                            } else if (!inMod) {
                                prefix = prefix * 10 + (b2 - '0');
                            } else {
                                modifier = modifier * 10 + (b2 - '0');
                            }
                            b2 = getRawByte(25);
                        }
                        if (b2 < 0) return 0;
                        if (b2 == '~') {
                            switch (prefix) {
                                case 1:
                                    return (modifier == 5) ?
                                        Constants.KEY_CTRL_T :
                                        Constants.KEY_HOME;
                                case 2: return Constants.KEY_INS;
                                case 3: return Constants.KEY_DEL;
                                case 4:
                                    return (modifier == 5) ?
                                        Constants.KEY_CTRL_G :
                                        Constants.KEY_END;
                                case 5: return Constants.KEY_PGUP;
                                case 6: return Constants.KEY_PGDN;
                                case 7: return Constants.KEY_HOME;
                                case 8: return Constants.KEY_END;
                                default: return 0;
                            }
                        } else if (b2 == '^') {
                            if (prefix == 7) return Constants.KEY_CTRL_T;
                            if (prefix == 8) return Constants.KEY_CTRL_G;
                            return 0;
                        } else if (b2 == 'A' || b2 == 'a') {
                            return (modifier == 2 || prefix == 2) ?
                                Constants.KEY_SHIFT_UP : Constants.KEY_UP;
                        } else if (b2 == 'B' || b2 == 'b') {
                            return (modifier == 2 || prefix == 2) ?
                                Constants.KEY_SHIFT_DOWN : Constants.KEY_DOWN;
                        } else if (b2 == 'C' || b2 == 'c') {
                            return (modifier == 2 || prefix == 2) ?
                                Constants.KEY_SHIFT_RIGHT : Constants.KEY_RIGHT;
                        } else if (b2 == 'D' || b2 == 'd') {
                            return (modifier == 2 || prefix == 2) ?
                                Constants.KEY_SHIFT_LEFT : Constants.KEY_LEFT;
                        } else if (b2 == 'H') {
                            return (modifier == 5) ?
                                Constants.KEY_CTRL_T : Constants.KEY_HOME;
                        } else if (b2 == 'F') {
                            return (modifier == 5) ?
                                Constants.KEY_CTRL_G : Constants.KEY_END;
                        } else {
                            if (b2 < 64 || b2 > 126) drainCsiSequence();
                            return 0;
                        }
                    } else {
                        if (b2 < 64 || b2 > 126) drainCsiSequence();
                        return 0;
                    }
            }
        } else if (b1 == 'O') {
            int b2 = getRawByte(25);
            if (b2 < 0) return 0;
            switch (b2) {
                case 'A': return Constants.KEY_UP;
                case 'B': return Constants.KEY_DOWN;
                case 'C': return Constants.KEY_RIGHT;
                case 'D': return Constants.KEY_LEFT;
                case 'a': return Constants.KEY_SHIFT_UP;
                case 'b': return Constants.KEY_SHIFT_DOWN;
                case 'c': return Constants.KEY_SHIFT_RIGHT;
                case 'd': return Constants.KEY_SHIFT_LEFT;
                case 'H': return Constants.KEY_HOME;
                case 'F': return Constants.KEY_END;
                default:
                    drainCsiSequence();
                    return 0;
            }
        }

        ungetRawByte(b1);
        return Constants.KEY_ESC;
    }

    public static boolean keyboardCheckKey() {
        if (keyHead < keyTail) return true;
        try {
            return System.in.available() > 0;
        } catch (Exception e) {
            return false;
        }
    }

    public static int keyboardWaitKey() {
        while (true) {
            int k = keyboardGetKey();
            if (k != 0) return k;
            try { Thread.sleep(10); } catch (InterruptedException e) {}
        }
    }
}
