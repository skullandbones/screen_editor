# ports/perl/lib/SE/Render.pm - Viewport, Universal Status Bar & Workspaces
# Strictly adheres to docs/UI_UX_DESIGN.md and line width <= 80.
package SE::Render;

use strict;
use warnings;
use SE::HAL;
use SE::Config;
use SE::Buffer;
use SE::Block;
use SE::Modal;
use SE::Plugin;

our $is_splash_screen = 1;
our $exit_flag        = 0;

sub calc_visual_col {
    my $line = $SE::Buffer::lines[$SE::Buffer::cur_row] // "";
    my $tab_w = $SE::Config::tab_width;
    my $vcol = 0;
    my $limit = $SE::Buffer::cur_col;
    $limit = length($line) if $limit > length($line);

    for (my $i = 0; $i < $limit; $i++) {
        my $ch = substr($line, $i, 1);
        if ($ch eq "\t") {
            $vcol += ($tab_w - ($vcol % $tab_w));
        } else {
            $vcol++;
        }
    }
    return $vcol;
}

sub locate_cursor {
    return if $is_splash_screen;
    my $r = 1 + ($SE::Buffer::cur_row - $SE::Buffer::view_top_row);
    my $vcol = calc_visual_col();
    my $c = 1 + ($vcol - $SE::Buffer::view_left_col);
    if ($r >= 1 && $r < $SE::HAL::active_rows &&
        $c >= 1 && $c <= $SE::HAL::active_cols) {
        SE::HAL::locate($r, $c);
        SE::HAL::set_cursor_vis(1);
    } else {
        SE::HAL::set_cursor_vis(0);
    }
}

sub render_status_bar {
    my $cur_name = $SE::Buffer::current_filename;
    my $base_name = "(Untitled)";
    if ($cur_name ne "") {
        my @parts = split(/\//, $cur_name);
        $base_name = $parts[-1];
    }
    my $raw_name = $base_name;
    if ($SE::Buffer::file_modified) {
        $raw_name = substr($raw_name, 0, 13) if length($raw_name) > 13;
        $raw_name .= "*";
    } elsif (length($raw_name) > 14) {
        $raw_name = substr($raw_name, 0, 14);
    }

    my $geom_str = " 80x24";
    if ($SE::HAL::active_cols == 120 && $SE::HAL::active_rows == 40) {
        $geom_str = "120x40";
    } elsif ($SE::HAL::active_cols != 80 || $SE::HAL::active_rows != 24) {
        $geom_str = sprintf("%3dx%-2d",
            $SE::HAL::active_cols, $SE::HAL::active_rows);
    }

    my $fmt_str = "Linux";
    if ($SE::Buffer::is_loading_file) {
        $fmt_str = "     ";
    } elsif ($SE::Buffer::file_format == SE::Config::FMT_CPM) {
        $fmt_str = "CP/M ";
    }

    my $field4 = "";
    if ($is_splash_screen) {
        $field4 = "";
    } elsif ($SE::Block::block_mode == SE::Block::BLOCK_MODE_SELECTING) {
        SE::Block::normalize_bounds();
        my ($sr, $sc, $er, $ec) = (
            $SE::Block::norm_start_row, $SE::Block::norm_start_col,
            $SE::Block::norm_end_row,   $SE::Block::norm_end_col
        );
        if ($sr == $er) {
            my $chars = $ec - $sc;
            $chars = 0 if $chars < 0;
            my $unit = ($chars == 1) ? "char" : "chars";
            $field4 = sprintf("Sel: %d %s", $chars, $unit);
        } else {
            my $lines = $er - $sr;
            if ($ec > 0) {
                $lines++;
            } elsif ($lines == 0) {
                $lines = 1;
            }
            my $unit = ($lines == 1) ? "line" : "lines";
            $field4 = sprintf("Sel: %d %s", $lines, $unit);
        }
    } elsif ($SE::Block::block_mode == SE::Block::BLOCK_MODE_SOLIDIFIED) {
        SE::Block::normalize_bounds();
        my ($sr, $sc, $er, $ec) = (
            $SE::Block::norm_start_row, $SE::Block::norm_start_col,
            $SE::Block::norm_end_row,   $SE::Block::norm_end_col
        );
        if ($sr == $er) {
            my $chars = $ec - $sc;
            $chars = 0 if $chars < 0;
            if ($chars == 1) {
                $field4 = "Block: 1 char";
            } elsif ($chars >= 100) {
                $field4 = sprintf("Block: %dc", $chars);
            } else {
                $field4 = sprintf("Block: %d chars", $chars);
            }
        } else {
            my $lines = $er - $sr;
            if ($ec > 0) {
                $lines++;
            } elsif ($lines == 0) {
                $lines = 1;
            }
            if ($lines == 1) {
                $field4 = "Block: 1 line";
            } elsif ($lines >= 100) {
                $field4 = sprintf("Block: %dL", $lines);
            } else {
                $field4 = sprintf("Block: %d lines", $lines);
            }
        }
    } elsif ($SE::Buffer::view_left_col > 0) {
        $field4 = sprintf("[Pan +%d]", $SE::Buffer::view_left_col);
    } elsif (!$SE::Buffer::insert_mode) {
        $field4 = "Overwrite mode";
    } else {
        $field4 = "^K: Editor keys";
    }

    my $vis_col = calc_visual_col();
    $vis_col = 999 if $vis_col > 999;
    my $cur_line = $SE::Buffer::cur_row + 1;
    $cur_line = 9999 if $cur_line > 9999;
    my $tot_disp = scalar(@SE::Buffer::lines);
    $tot_disp = 1 if $tot_disp < 1;
    $tot_disp = 9999 if $tot_disp > 9999;

    my $field5 = sprintf(
        "Line %4d/%-4d Col %-3d", $cur_line, $tot_disp, $vis_col
    );
    if ($SE::Buffer::is_loading_file) {
        $field5 = "Line    1/---- Col   0";
    }

    my $core = sprintf(
        "| %-14.14s | %-6.6s | %s | %-15.15s | %-22.22s |",
        $raw_name, $geom_str, $fmt_str, $field4, $field5
    );

    my $cols = $SE::HAL::active_cols;
    my $core_len = length($core);
    my $left_pad = ($cols > $core_len) ? int(($cols - $core_len) / 2) : 0;
    my $right_pad = $cols - ($core_len + $left_pad);
    $right_pad = 0 if $right_pad < 0;

    my $bar_str = (" " x $left_pad) . $core . (" " x $right_pad);
    $bar_str = substr($bar_str, 0, $cols) if length($bar_str) > $cols;

    SE::HAL::locate($SE::HAL::active_rows, 1);
    SE::HAL::set_attr(SE::HAL::ATTR_INVERSE);
    SE::HAL::puts($bar_str);
    SE::HAL::set_attr(SE::HAL::ATTR_NORMAL);
}

sub render_line {
    my ($doc_row) = @_;
    my $text_rows = $SE::HAL::active_rows - 1;
    my $screen_row = 1 + ($doc_row - $SE::Buffer::view_top_row);
    return if $screen_row < 1 || $screen_row > $text_rows;

    SE::HAL::locate($screen_row, 1);
    if ($doc_row >= scalar(@SE::Buffer::lines)) {
        SE::HAL::putc("~");
        SE::HAL::clear_eol();
        return;
    }

    my $line = $SE::Buffer::lines[$doc_row] // "";
    my $vcol = 0;
    my $tab_w = $SE::Config::tab_width;
    my $max_vis = $SE::HAL::active_cols;
    my $vleft = $SE::Buffer::view_left_col;
    my $vright = $vleft + $max_vis;
    my $printed = 0;
    my $in_inv = 0;
    my $blk_off = ($SE::Block::block_mode == SE::Block::BLOCK_MODE_OFF);

    for (my $c = 0; $c < length($line); $c++) {
        last if $printed >= $max_vis;
        my $ch = substr($line, $c, 1);
        my $base_inv = SE::Block::is_char_in_block($doc_row, $c);

        if ($ch eq "\t") {
            my $span = $tab_w - ($vcol % $tab_w);
            for (my $t = 0; $t < $span; $t++) {
                if ($vcol >= $vleft && $printed < $max_vis) {
                    my $more_follow = ($t + 1 < $span) ||
                        ($c + 1 < length($line));
                    my $edge_inv = $blk_off &&
                        (($vleft > 0 && $printed == 0) ||
                         ($printed + 1 == $max_vis && $more_follow));
                    my $char_inv = $base_inv || $edge_inv;

                    if ($char_inv && !$in_inv) {
                        SE::HAL::set_attr(SE::HAL::ATTR_INVERSE);
                        $in_inv = 1;
                    } elsif (!$char_inv && $in_inv) {
                        SE::HAL::set_attr(SE::HAL::ATTR_NORMAL);
                        $in_inv = 0;
                    }
                    SE::HAL::putc(" ");
                    $printed++;
                }
                $vcol++;
            }
        } else {
            if ($vcol >= $vleft && $printed < $max_vis) {
                my $more_follow = ($c + 1 < length($line));
                my $edge_inv = $blk_off &&
                    (($vleft > 0 && $printed == 0) ||
                     ($printed + 1 == $max_vis && $more_follow));
                my $char_inv = $base_inv || $edge_inv;

                if ($char_inv && !$in_inv) {
                    SE::HAL::set_attr(SE::HAL::ATTR_INVERSE);
                    $in_inv = 1;
                } elsif (!$char_inv && $in_inv) {
                    SE::HAL::set_attr(SE::HAL::ATTR_NORMAL);
                    $in_inv = 0;
                }
                SE::HAL::putc($ch);
                $printed++;
            }
            $vcol++;
        }
    }

    if ($in_inv) {
        SE::HAL::set_attr(SE::HAL::ATTR_NORMAL);
    }
    if ($printed < $max_vis) {
        SE::HAL::clear_eol();
    }
}

sub render_all_lines {
    my $text_rows = $SE::HAL::active_rows - 1;
    for (my $r = 0; $r < $text_rows; $r++) {
        render_line($SE::Buffer::view_top_row + $r);
    }
    render_status_bar();
    locate_cursor();
}

sub render_centered_text_block {
    my ($lines_ref, $block_width) = @_;
    my $avail_rows = $SE::HAL::active_rows - 1;
    $avail_rows = 23 if $avail_rows < 1;
    my $line_count = scalar(@$lines_ref);

    my $top_row = 1;
    if ($avail_rows > $line_count) {
        $top_row = int(($avail_rows - $line_count) / 2) + 1;
    }

    my $bw = $block_width;
    my $left_col = 2;
    if ($SE::HAL::active_cols > $bw) {
        $left_col = int(($SE::HAL::active_cols - $bw) / 2) + 1;
        $left_col = 2 if $left_col < 2;
    }

    SE::HAL::clear_screen();
    for (my $r = 1; $r <= $avail_rows; $r++) {
        SE::HAL::locate($r, 1);
        SE::HAL::putc("~");
        if ($r >= $top_row && $r < $top_row + $line_count) {
            my $line = $lines_ref->[$r - $top_row] // "";
            if ($line eq "=" || $line eq "-") {
                my $ch = substr($line, 0, 1);
                for (my $i = 1; $i < $SE::HAL::active_cols; $i++) {
                    SE::HAL::putc($ch);
                }
            } elsif ($line ne "") {
                SE::HAL::locate($r, $left_col);
                SE::HAL::puts($line);
            }
        }
        SE::HAL::clear_eol();
    }
    render_status_bar();
}

sub get_splash_lines {
    my $scr_desc = "[80x24 (Classic Terminal)]";
    if ($SE::Config::screen_mode == SE::Config::MODE_120X40) {
        $scr_desc = "[120x40 (Modern Default)]";
    } elsif ($SE::Config::screen_mode == SE::Config::MODE_NATIVE) {
        $scr_desc = "[Native (Dynamic Console)]";
    }

    my $ram_desc = "[None Detected]";
    my $plug_desc = "[Builtin]";
    my $lines_desc = ($SE::Config::lines_mode != 0) ?
        "[32,768 lines]" : "[16,384 lines]";

    return [
        "           SE - Screen Editor",
        "",
        "  type   [E]  or  [Enter] to edit",
        "  type   [N]              to new file",
        "  type   [O]  or  [^O]    to open file",
        "  type   [S]  or  [^S]    to save file",
        "  type   [W]  or  [^W]    to close file",
        "  type   [L]  or  [^L]    to goto line",
        "  type   [A]              for about",
        "  type   [M]              for memory info",
        "  type   [P]              for plugins",
        "  type   [^P]             for context plugin menu",
        "  type   [C]              to configure",
        "  type   [1]              set 80x24",
        "  type   [2]              set 120x40",
        "  type   [3]              set native",
        "  type   [Q]  or  [^Q]    to exit",
        "",
        "Active Screen : $scr_desc",
        "RAM Drive     : $ram_desc",
        "Plugin System : $plug_desc",
        "Max Lines     : $lines_desc",
    ];
}

sub show_about_screen {
    my $prev_splash = $is_splash_screen;
    $is_splash_screen = 1;
    SE::HAL::set_cursor_vis(0);

    my @about_lines = (
        "               SE - Screen Editor",
        "       version 1.2.1 (2026-11-04) (Perl)",
        "                 by Dean Jenkins",
        "",
        "  Google Antigravity 2.26.0 & Gemini 3.8 FLASH",
        "",
        "   Open source software under the MIT License",
        "",
        "            Press any key to continue",
    );

    while (1) {
        render_centered_text_block(\@about_lines, 48);
        my $k = SE::HAL::wait_key();
        if ($k == SE::HAL::KEY_CTRL_P) {
            SE::Plugin::show_palette();
            next;
        }
        last;
    }

    SE::HAL::clear_screen();
    $is_splash_screen = $prev_splash;
    if ($prev_splash == 0) {
        SE::HAL::set_cursor_vis(1);
        render_all_lines();
    }
}

sub show_mem_info_screen {
    my $prev_splash = $is_splash_screen;
    $is_splash_screen = 1;
    SE::HAL::set_cursor_vis(0);

    my $tot_lines = scalar(@SE::Buffer::lines);
    my $doc_bytes = 0;
    for my $l (@SE::Buffer::lines) {
        $doc_bytes += length($l);
    }

    my @lines = (
        "              SE - Extended Memory Map",
        "",
        "  Host Platform       : Linux 64-bit (Perl)",
        "  Target Architecture : x86_64 / Native",
        sprintf("  Document Lines      : %d lines", $tot_lines),
        sprintf("  Document Text Size  : %d bytes", $doc_bytes),
        "  Line Slot Capacity  : Dynamic (Virtual Heap)",
        "  Active Line Buffer  : 1,000 bytes max",
        "  Plugin Architecture : 64-Bit Builtin System",
        "",
        "            Press any key to continue",
    );

    while (1) {
        render_centered_text_block(\@lines, 48);
        my $k = SE::HAL::wait_key();
        if ($k == SE::HAL::KEY_CTRL_P) {
            SE::Plugin::show_palette();
            next;
        }
        last;
    }

    SE::HAL::clear_screen();
    $is_splash_screen = $prev_splash;
    if ($prev_splash == 0) {
        SE::HAL::set_cursor_vis(1);
        render_all_lines();
    }
}

sub show_help_screen {
    my $prev_splash = $is_splash_screen;
    $is_splash_screen = 1;
    SE::HAL::set_cursor_vis(0);

    my @help_lines = (
        "=",
        "                               EDITOR MODE KEYS",
        "=",
        "  FILE & SYSTEM:",
        "    Ctrl+O           Open file screen        " .
            "Ctrl+S          Save file screen",
        "    Ctrl+W           Close file to splash    " .
            "Ctrl+Q          Quit to OS",
        "    Ctrl+K           Help / Solidify block   " .
            "Ctrl+P          Plugins pop-up",
        "    Ctrl+Y           Beautify text",
        "  NAVIGATION & SEARCH:",
        "    Arrow Keys       Move Up/Down/Left/Right " .
            "Ctrl+A / Home   Start of line",
        "    Ctrl+U / PgUp    Page Up                 " .
            "Ctrl+E / End    End of line",
        "    Ctrl+V / PgDn    Page Down               " .
            "Ctrl+T / ^Home  Top of file",
        "    Ctrl+L           Goto line number        " .
            "Ctrl+G / ^End   Bottom of file",
        "    Ctrl+F           Find text               " .
            "Ctrl+N          Find next",
        "    Ctrl+R           Search and Replace      " .
            "Ctrl+I / Tab    Toggle find case",
        "  EDITING & BLOCK:",
        "    Insert           Toggle Insert/Overwrite " .
            "Enter           New line / Lock",
        "    ASCII 32..126    Insert/Overwrite text   " .
            "Backspace       Delete left / join",
        "    Delete / Ctrl+D  Delete char or block    " .
            "Ctrl+B          Start/Toggle block",
        "    Ctrl+C / Ctrl+X  Copy / Move block       " .
            "ESC             Clear block",
        "-",
        "                          Press any key to continue",
    );

    while (1) {
        render_centered_text_block(\@help_lines, 78);
        my $k = SE::HAL::wait_key();
        if ($k == SE::HAL::KEY_CTRL_P) {
            SE::Plugin::show_palette();
            next;
        }
        last;
    }

    SE::HAL::clear_screen();
    $is_splash_screen = $prev_splash;
    if ($prev_splash == 0) {
        SE::HAL::set_cursor_vis(1);
        render_all_lines();
    }
}

sub get_config_lines {
    my $scr_desc = "[80x24 (Classic Terminal)]";
    if ($SE::Config::screen_mode == SE::Config::MODE_120X40) {
        $scr_desc = "[120x40 (Modern Default)]";
    } elsif ($SE::Config::screen_mode == SE::Config::MODE_NATIVE) {
        $scr_desc = "[Native (Dynamic Console)]";
    }

    my $lines_desc = ($SE::Config::lines_mode != 0) ? "32K" : "16K";
    my $tab_desc   = "$SE::Config::tab_width";

    my $ram_desc = "Protected";
    if ($SE::Config::ramdrive_mode == SE::Config::RAMDRV_MODE_OVERWRITE) {
        $ram_desc = "Overwrite";
    } elsif ($SE::Config::ramdrive_mode == SE::Config::RAMDRV_MODE_HIBERNATE) {
        $ram_desc = "Hibernate";
    } elsif ($SE::Config::ramdrive_mode == SE::Config::RAMDRV_MODE_DISABLED) {
        $ram_desc = "Disabled";
    }

    my $status_val = $SE::Config::config_loaded ?
        "Loaded from local drive (SE.CFG)" :
        "Defaults (No SE.CFG found)";

    return [
        "            SE - Configuration Manager",
        "",
        "  Config Status       : [$status_val]",
        "",
        "  1. Screen Geometry  : $scr_desc",
        "  2. RAM Drive Mode   : [$ram_desc]",
        "  3. Max Doc Lines    : [$lines_desc]",
        "  4. Tab Width        : [$tab_desc]",
        "  5. Plugin Manager   : [Builtin]",
        "",
        "  [1-5]=Toggle Option  [S]=Save Config  [ESC]=Exit",
    ];
}

sub show_config_screen {
    my $prev_splash = $is_splash_screen;
    $is_splash_screen = 1;
    SE::HAL::set_cursor_vis(0);

    while (1) {
        my $clines = get_config_lines();
        render_centered_text_block($clines, 56);
        my $k = SE::HAL::wait_key();

        if ($k == SE::HAL::KEY_ESC || $k == ord('q') || $k == ord('Q')) {
            last;
        } elsif ($k == ord('1')) {
            if ($SE::Config::screen_mode == SE::Config::MODE_80X24) {
                $SE::Config::screen_mode = SE::Config::MODE_120X40;
            } elsif ($SE::Config::screen_mode == SE::Config::MODE_120X40) {
                $SE::Config::screen_mode = SE::Config::MODE_NATIVE;
            } else {
                $SE::Config::screen_mode = SE::Config::MODE_80X24;
            }
            SE::HAL::update_geometry();
        } elsif ($k == ord('2')) {
            $SE::Config::ramdrive_mode =
                ($SE::Config::ramdrive_mode + 1) % 4;
        } elsif ($k == ord('3')) {
            $SE::Config::lines_mode = $SE::Config::lines_mode ? 0 : 1;
        } elsif ($k == ord('4')) {
            $SE::Config::tab_width = ($SE::Config::tab_width == 8) ? 4 : 8;
        } elsif ($k == ord('5')) {
            # Plugin system is permanently builtin
        } elsif ($k == ord('s') || $k == ord('S')) {
            SE::Config::save_file("SE.CFG");
        } elsif ($k == SE::HAL::KEY_CTRL_P) {
            SE::Plugin::show_palette();
        }
    }

    SE::HAL::clear_screen();
    $is_splash_screen = $prev_splash;
    if ($prev_splash == 0) {
        SE::HAL::set_cursor_vis(1);
        render_all_lines();
    }
}

1;
