// Beautify.java - Text & assembly beautifier plugin for SE Java
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

package se;

import java.util.HashSet;
import java.util.Set;

public final class Beautify {
    private static final Set<String> OPCODES = new HashSet<>();

    static {
        String[] ops = {
            "adc", "add", "and", "bit", "call", "ccf", "cp", "cpd", "cpdr",
            "cpi", "cpir", "cpl", "daa", "dec", "di", "djnz", "ei", "ex",
            "exx", "halt", "im", "in", "inc", "ind", "indr", "ini", "inir",
            "jp", "jr", "ld", "ldd", "lddr", "ldi", "ldir", "neg", "nop",
            "or", "otdr", "otir", "out", "outd", "outi", "pop", "push",
            "res", "ret", "reti", "retn", "rl", "rla", "rlc", "rlca",
            "rld", "rr", "rra", "rrc", "rrca", "rrd", "rst", "sbc",
            "scf", "set", "sla", "sll", "sra", "srl", "sub", "xor"
        };
        for (String op : ops) {
            OPCODES.add(op);
        }
    }

    private Beautify() {}

    public static String beautifyLine(String line) {
        if (line == null || line.trim().isEmpty()) {
            return line;
        }
        String trimmed = line.trim();
        if (trimmed.startsWith(";") || trimmed.startsWith("#")) {
            return line;
        }

        // Split into tokens
        String[] tokens = line.split("\\s+");
        StringBuilder sb = new StringBuilder();
        int idx = 0;
        for (String tok : tokens) {
            if (tok.isEmpty()) continue;
            String lower = tok.toLowerCase();
            if (OPCODES.contains(lower)) {
                sb.append(tok.toUpperCase());
            } else {
                sb.append(tok);
            }
            if (++idx < tokens.length) {
                sb.append(" ");
            }
        }
        return sb.toString();
    }

    public static void beautifyBuffer() {
        Buffer b = Buffer.get();
        b.packLine(b.curRow);

        int sr = 0;
        int er = b.lines.size() - 1;
        if (Block.getMode() != Constants.BLOCK_OFF) {
            int[] n = Block.getNormBounds();
            sr = n[0];
            er = n[2];
        }

        for (int r = sr; r <= er && r < b.lines.size(); ++r) {
            String orig = b.getLineText(r);
            String beautified = beautifyLine(orig);
            if (!orig.equals(beautified)) {
                b.lines.set(r, beautified);
                b.fileModified = 1;
            }
        }
        b.unpackLine(b.curRow);
    }
}
