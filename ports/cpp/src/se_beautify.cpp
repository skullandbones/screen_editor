// se_beautify.cpp - Built-in Z80 assembly & C code beautifier engine
// Adheres strictly to docs/UI_UX_DESIGN.md. Line width <= 80 chars.

#include "se_beautify.hpp"
#include "se_buffer.hpp"
#include "se_constants.hpp"
#include "se_ui_modal.hpp"
#include "se_ui_render.hpp"
#include <algorithm>
#include <cctype>
#include <string>
#include <vector>

namespace se {

static const std::vector<std::string> Z80_MNEMONICS = {
    "LD", "ADD", "ADC", "SUB", "SBC", "AND", "OR", "XOR", "CP", "INC", "DEC",
    "JP", "JR", "CALL", "RET", "RETI", "RETN", "RST", "DJNZ", "PUSH", "POP",
    "EX", "EXX", "LDI", "LDIR", "LDD", "LDDR", "CPI", "CPIR", "CPD", "CPDR",
    "INI", "INIR", "IND", "INDR", "OUTI", "OTIR", "OUTD", "OTDR", "IN", "OUT",
    "RLCA", "RLA", "RRCA", "RRA", "RLC", "RL", "RRC", "RR", "SLA", "SRA",
    "SRL", "BIT", "SET", "RES", "DAA", "CPL", "NEG", "CCF", "SCF", "NOP",
    "HALT", "DI", "EI", "IM", "DB", "DW", "DS", "EQU", "ORG", "INCLUDE",
    "ALIGN", "PUBLIC", "EXTERN"
};

static bool is_z80_mnemonic(const std::string& word) {
    std::string upper = word;
    for (char& c : upper) {
        c = static_cast<char>(std::toupper(static_cast<unsigned char>(c)));
    }
    for (const auto& m : Z80_MNEMONICS) {
        if (m == upper) {
            return true;
        }
    }
    return false;
}

static std::string beautify_z80_line(const std::string& src) {
    std::string s = src;
    while (!s.empty() && (s.back() == ' ' || s.back() == '\t')) {
        s.pop_back();
    }
    size_t first = s.find_first_not_of(" \t");
    if (first == std::string::npos || s[first] == ';') {
        return s;
    }
    std::string trimmed = s.substr(first);
    std::string label;
    std::string rest = trimmed;

    size_t sep = trimmed.find_first_of(" \t");
    if (sep != std::string::npos) {
        std::string tok = trimmed.substr(0, sep);
        if (tok.back() == ':' || !is_z80_mnemonic(tok)) {
            label = tok;
            size_t after = trimmed.find_first_not_of(" \t", sep);
            if (after != std::string::npos) {
                rest = trimmed.substr(after);
            } else {
                rest.clear();
            }
        }
    } else if (trimmed.back() == ':') {
        return trimmed;
    }

    std::string out;
    if (!label.empty()) {
        out = label + "\t";
    } else {
        out = "\t";
    }
    out += rest;
    if (out.size() > MAX_LINE_CHARS) {
        out.resize(MAX_LINE_CHARS);
    }
    return out;
}

void beautify_buffer() {
    auto& b = get_buffer();
    size_t cr = b.cur_row;
    pack_line(cr);

    std::string fname = b.current_filename;
    for (char& c : fname) {
        c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    }
    bool is_asm = (fname.size() >= 4 && fname.substr(fname.size() - 4) ==
                   ".asm") ||
                  (fname.size() >= 4 && fname.substr(fname.size() - 4) ==
                   ".inc") ||
                  (fname.size() >= 4 && fname.substr(fname.size() - 4) ==
                   ".z80");

    size_t tot = get_total_lines();
    int changed = 0;
    for (size_t r = 0; r < tot; ++r) {
        std::string orig = get_line_text(r);
        std::string formatted;
        if (is_asm) {
            formatted = beautify_z80_line(orig);
        } else {
            formatted = orig;
            while (!formatted.empty() &&
                   (formatted.back() == ' ' || formatted.back() == '\t')) {
                formatted.pop_back();
            }
        }
        if (formatted != orig) {
            set_line_text(r, formatted);
            changed++;
        }
    }

    if (changed > 0) {
        b.file_modified = 1;
    }
    unpack_line(cr);
    render_all_lines();
    modal_notify_status("Beautify Complete", "Document formatting applied.");
}

} // namespace se
