# ports/perl/lib/SE/Plugin.pm - Built-in Plugin Engine & Palette Modal
# Adheres strictly to docs/UI_UX_DESIGN.md and line width <= 80.
package SE::Plugin;

use strict;
use warnings;
use SE::HAL;
use SE::Buffer;
use SE::Modal;

my %z80_mnemonics = map { $_ => 1 } (
    "LD", "ADD", "ADC", "SUB", "SBC", "AND", "OR", "XOR", "CP", "INC",
    "DEC", "JP", "JR", "CALL", "RET", "RETI", "RETN", "RST", "DJNZ", "PUSH",
    "POP", "EX", "EXX", "LDI", "LDIR", "LDD", "LDDR", "CPI", "CPIR", "CPD",
    "CPDR", "INI", "INIR", "IND", "INDR", "OUTI", "OTIR", "OUTD", "OTDR", "IN",
    "OUT", "RLCA", "RLA", "RRCA", "RRA", "RLC", "RL", "RRC", "RR", "SLA",
    "SRA", "SRL", "BIT", "SET", "RES", "DAA", "CPL", "NEG", "CCF", "SCF",
    "NOP", "HALT", "DI", "EI", "IM", "DB", "DW", "DS", "EQU",
    "ORG", "INCLUDE", "ALIGN", "PUBLIC", "EXTERN"
);

sub run_rot13 {
    my $r = $SE::Buffer::cur_row;
    my $line = $SE::Buffer::lines[$r] // "";
    $line =~ tr/a-zA-Z/n-za-mN-ZA-M/;
    $SE::Buffer::lines[$r] = $line;
    $SE::Buffer::file_modified = 1;
}

sub run_word_count {
    my $tot = scalar(@SE::Buffer::lines);
    my $words = 0;
    my $chars = 0;

    for my $line (@SE::Buffer::lines) {
        $chars += length($line);
        my @w = split(/\s+/, $line);
        shift @w if scalar(@w) > 0 && $w[0] eq '';
        $words += scalar(@w);
    }
    my $msg = sprintf("Lines: %d  Words: %d  Chars: %d", $tot, $words, $chars);
    SE::Modal::alert("Document Statistics", $msg, "");
}

sub beautify_z80_line {
    my ($src) = @_;
    my $s = $src // "";
    $s =~ s/\s+$//;
    my $trimmed = $s;
    $trimmed =~ s/^\s+//;
    return $s if $trimmed eq "" || substr($trimmed, 0, 1) eq ";";

    my $label = "";
    my $rest = $trimmed;
    if ($trimmed =~ /^(\S+)\s*(.*)$/) {
        my ($tok, $after) = ($1, $2);
        if (substr($tok, -1) eq ":" || !$z80_mnemonics{uc($tok)}) {
            $label = $tok;
            $rest = $after;
        } elsif (substr($trimmed, -1) eq ":") {
            return $trimmed;
        }
    }

    my $comment = "";
    my $instruction = $rest;
    if ((my $idx = index($rest, ";")) >= 0) {
        $instruction = substr($rest, 0, $idx);
        $instruction =~ s/\s+$//;
        $comment = substr($rest, $idx);
    }

    my $op = "";
    my $operands = "";
    if ($instruction =~ /^(\S+)\s*(.*)$/) {
        $op = $1;
        $operands = $2;
    } else {
        $op = $instruction;
    }

    my $out = "";
    if (length($label) > 0) {
        $out .= $label . "\t";
    } else {
        $out .= "\t";
    }

    if (length($op) > 0) {
        $out .= $op;
        if (length($operands) > 0) {
            $out .= "\t" . $operands;
        }
    } elsif (length($operands) > 0) {
        $out .= $operands;
    }

    if (length($comment) > 0) {
        if (length($out) < 40) {
            $out .= " " x (40 - length($out));
        } else {
            $out .= "  ";
        }
        $out .= $comment;
    }
    return $out;
}

sub run_beautify {
    my $tot = scalar(@SE::Buffer::lines);
    for (my $r = 0; $r < $tot; $r++) {
        my $orig = $SE::Buffer::lines[$r] // "";
        $SE::Buffer::lines[$r] = beautify_z80_line($orig);
    }
    $SE::Buffer::file_modified = 1;
    SE::Modal::notify_status(
        "Beautifier Complete", "Assembly lines reformatted."
    );
}

sub show_palette {
    my @items = (
        ["ROT13",    "Rotate letters by 13"],
        ["WORDCNT",  "Document word, line, count"],
        ["BEAUTIFY", "Align Z80 assembly labels"],
    );
    my $width  = 50;
    my $height = scalar(@items) + 6;
    my $top = ($SE::HAL::active_rows > $height) ?
        int(($SE::HAL::active_rows - $height) / 2) + 1 : 1;
    my $left = ($SE::HAL::active_cols > $width) ?
        int(($SE::HAL::active_cols - $width) / 2) + 1 : 1;

    my $selected_idx = 0;
    SE::HAL::set_cursor_vis(0);

    while (1) {
        SE::Modal::draw_frame($top, $left, $width, $height, "Plugin Palette");
        SE::Modal::draw_row_centered(
            $top + 3, $left, $width, "Select a plugin to execute:"
        );

        for (my $i = 0; $i < scalar(@items); $i++) {
            my ($name, $desc) = @{$items[$i]};
            my $prefix = ($i == $selected_idx) ? "> " : "  ";
            my $entry = sprintf("%s%d. %-8s - %s",
                $prefix, $i + 1, $name, $desc);
            SE::Modal::draw_row_left(
                $top + 4 + $i, $left, $width, "  " . $entry
            );
        }
        SE::Modal::draw_row_centered(
            $top + 4 + scalar(@items), $left, $width,
            "[Up/Down]=Select [Enter]=Run [ESC]=Cancel"
        );
        SE::HAL::flush();

        my $k = SE::HAL::wait_key();
        if ($k == SE::HAL::KEY_ESC || $k == SE::HAL::KEY_CTRL_P ||
            $k == ord('q') || $k == ord('Q')) {
            return;
        } elsif ($k == SE::HAL::KEY_UP) {
            $selected_idx = ($selected_idx - 1) % scalar(@items);
        } elsif ($k == SE::HAL::KEY_DOWN) {
            $selected_idx = ($selected_idx + 1) % scalar(@items);
        } elsif ($k == SE::HAL::KEY_ENTER) {
            execute_idx($selected_idx);
            return;
        } elsif ($k == ord('1')) {
            execute_idx(0);
            return;
        } elsif ($k == ord('2')) {
            execute_idx(1);
            return;
        } elsif ($k == ord('3')) {
            execute_idx(2);
            return;
        }
    }
}

sub execute_idx {
    my ($idx) = @_;
    if ($idx == 0) {
        run_rot13();
    } elsif ($idx == 1) {
        run_word_count();
    } elsif ($idx == 2) {
        run_beautify();
    }
}

sub manager_ui {
    SE::Modal::alert(
        "Plugin Manager",
        "Builtin plugins active: ROT13, WORDCNT, BEAUTIFY",
        "Loadable binary plugins not required on native Linux."
    );
}

1;
