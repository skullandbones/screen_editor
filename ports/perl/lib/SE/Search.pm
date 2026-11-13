# ports/perl/lib/SE/Search.pm - Find and Replace Engine with Modal Input
# Adheres strictly to docs/UI_UX_DESIGN.md and line width <= 80.
package SE::Search;

use strict;
use warnings;
use SE::HAL;
use SE::Buffer;
use SE::Modal;
use SE::Block;
use SE::Render;

our $search_query          = "";
our $search_replace        = "";
our $search_case_sensitive = 1;

use constant {
    FIND_MODE_SENS   => "Search Pattern: [Case Sensitive  ]",
    FIND_MODE_INSENS => "Search Pattern: [Case Insensitive]",
};

sub find_subslice {
    my ($haystack, $needle, $start_idx, $case_sens) = @_;
    my $hlen = length($haystack);
    my $nlen = length($needle);
    return (-1, 0) if $nlen == 0 || ($start_idx + $nlen) > $hlen;

    if ($case_sens) {
        my $pos = index($haystack, $needle, $start_idx);
        return ($pos >= 0) ? ($pos, 1) : (-1, 0);
    } else {
        my $pos = index(lc($haystack), lc($needle), $start_idx);
        return ($pos >= 0) ? ($pos, 1) : (-1, 0);
    }
}

sub find_next_from {
    my ($start_row, $start_col, $query, $stop_row, $stop_col) = @_;
    $stop_row = $start_row unless defined $stop_row;
    $stop_col = $start_col unless defined $stop_col;
    return (-1, -1, 0) if length($query) == 0;
    my $tot = scalar(@SE::Buffer::lines);

    # Search from start_row/start_col forward to end
    for (my $r = $start_row; $r < $tot; $r++) {
        my $line = $SE::Buffer::lines[$r] // "";
        my $c_start = ($r == $start_row) ? $start_col : 0;
        my ($col, $found) = find_subslice(
            $line, $query, $c_start, $search_case_sensitive
        );
        return ($r, $col, 1) if $found;
    }

    # Wrap around to start of document
    my $wrap_limit = ($stop_row < $tot) ? $stop_row : ($tot - 1);
    for (my $r = 0; $r <= $wrap_limit; $r++) {
        my $line = $SE::Buffer::lines[$r] // "";
        my $limit = ($r == $stop_row) ? $stop_col : length($line);
        my ($col, $found) = find_subslice(
            $line, $query, 0, $search_case_sensitive
        );
        return ($r, $col, 1) if $found && $col < $limit;
    }

    return (-1, -1, 0);
}

sub draw_search_input_chars {
    my ($row, $col, $buf, $cursor_pos, $flen) = @_;
    my $init_off = ($cursor_pos >= $flen) ? ($cursor_pos - $flen + 1) : 0;
    SE::HAL::locate($row, $col);
    for (my $i = 0; $i < $flen; $i++) {
        my $idx = $init_off + $i;
        if ($idx < length($buf)) {
            SE::HAL::putc(substr($buf, $idx, 1));
        } else {
            SE::HAL::putc(" ");
        }
    }
    my $disp_col = $col + ($cursor_pos - $init_off);
    SE::HAL::locate($row, $disp_col);
    SE::HAL::set_cursor_vis(1);
    SE::HAL::flush();
}

sub prompt_search_box {
    my ($is_rep, $initial) = @_;
    my $width  = SE::Modal::MODAL_BOX_WIDTH;
    my $height = SE::Modal::MODAL_BOX_HEIGHT;
    my $top = ($SE::HAL::active_rows > $height) ?
        int(($SE::HAL::active_rows - $height) / 2) + 1 : 1;
    my $left = ($SE::HAL::active_cols > $width) ?
        int(($SE::HAL::active_cols - $width) / 2) + 1 : 1;

    my $flen  = 24;
    my $col   = $is_rep ? ($left + 18) : ($left + 14);
    my $title = $is_rep ? "Replace Text" : "Find Text";
    my $desc  = $is_rep ?
        "Enter replacement text to substitute for match" :
        ($search_case_sensitive ? FIND_MODE_SENS : FIND_MODE_INSENS);
    my $footer = $is_rep ?
        "[Enter]=Replace [Tab]=Toggle Case [ESC]=Cancel" :
        "[Enter]=Find  [Tab]=Toggle Case   [ESC]=Cancel";

    SE::HAL::set_cursor_vis(0);
    SE::Modal::draw_frame($top, $left, $width, $height, $title);
    SE::Modal::draw_row_centered($top + 3, $left, $width, $desc);

    my $field_str = substr($initial . (" " x $flen), 0, $flen);
    SE::HAL::locate($top + 4, $left);
    if ($is_rep) {
        SE::HAL::puts("|  Replace with: [" . $field_str . "] |");
    } else {
        SE::HAL::puts("|      Find: [" . $field_str . "]      |");
    }
    SE::Modal::draw_row_centered($top + 5, $left, $width, $footer);

    my $buf = $initial // "";
    my $cursor_pos = length($buf);
    draw_search_input_chars($top + 4, $col, $buf, $cursor_pos, $flen);

    while (1) {
        my $k = SE::HAL::wait_key();
        if ($k == SE::HAL::KEY_ESC) {
            SE::HAL::set_cursor_vis(0);
            return ("", 0);
        } elsif ($k == SE::HAL::KEY_ENTER) {
            SE::HAL::set_cursor_vis(0);
            return ($buf, 1);
        } elsif ($k == SE::HAL::KEY_TAB) {
            $search_case_sensitive = $search_case_sensitive ? 0 : 1;
            unless ($is_rep) {
                my $nd = $search_case_sensitive ?
                    FIND_MODE_SENS : FIND_MODE_INSENS;
                SE::Modal::draw_row_centered($top + 3, $left, $width, $nd);
            }
            draw_search_input_chars($top + 4, $col, $buf, $cursor_pos, $flen);
        } elsif ($k == SE::HAL::KEY_LEFT) {
            $cursor_pos-- if $cursor_pos > 0;
            draw_search_input_chars($top + 4, $col, $buf, $cursor_pos, $flen);
        } elsif ($k == SE::HAL::KEY_RIGHT) {
            $cursor_pos++ if $cursor_pos < length($buf);
            draw_search_input_chars($top + 4, $col, $buf, $cursor_pos, $flen);
        } elsif ($k == SE::HAL::KEY_HOME || $k == SE::HAL::KEY_CTRL_A) {
            $cursor_pos = 0;
            draw_search_input_chars($top + 4, $col, $buf, $cursor_pos, $flen);
        } elsif ($k == SE::HAL::KEY_END || $k == SE::HAL::KEY_CTRL_E) {
            $cursor_pos = length($buf);
            draw_search_input_chars($top + 4, $col, $buf, $cursor_pos, $flen);
        } elsif ($k == SE::HAL::KEY_BACKSPACE || $k == 8 || $k == 127) {
            if ($cursor_pos > 0) {
                substr($buf, $cursor_pos - 1, 1, "");
                $cursor_pos--;
                draw_search_input_chars(
                    $top + 4, $col, $buf, $cursor_pos, $flen
                );
            }
        } elsif ($k == SE::HAL::KEY_DELETE || $k == SE::HAL::KEY_CTRL_D) {
            if ($cursor_pos < length($buf)) {
                substr($buf, $cursor_pos, 1, "");
                draw_search_input_chars(
                    $top + 4, $col, $buf, $cursor_pos, $flen
                );
            }
        } elsif ($k >= 32 && $k <= 126 && length($buf) < 63) {
            substr($buf, $cursor_pos, 0, chr($k));
            $cursor_pos++;
            draw_search_input_chars($top + 4, $col, $buf, $cursor_pos, $flen);
        }
    }
}

our $had_previous_match = 0;

sub get_selected_text {
    return "" if $SE::Block::block_mode == SE::Block::BLOCK_MODE_OFF;
    SE::Block::normalize_bounds();
    my ($sr, $sc, $er, $ec) = (
        $SE::Block::norm_start_row, $SE::Block::norm_start_col,
        $SE::Block::norm_end_row, $SE::Block::norm_end_col
    );
    my ($cr, $cc) = ($SE::Buffer::cur_row, $SE::Buffer::cur_col);
    if ($cr < $sr || $cr > $er ||
        ($cr == $sr && $cc < $sc) || ($cr == $er && $cc > $ec)) {
        SE::Block::cancel_block();
        return "";
    }
    my $line = $SE::Buffer::lines[$sr] // "";
    my $s = ($sc > length($line)) ? length($line) : $sc;
    my $e = ($sr != $er || $ec > length($line)) ? length($line) : $ec;
    return "" if $e <= $s;
    my $len = $e - $s;
    $len = 63 if $len > 63;
    return substr($line, $s, $len);
}

sub jump_and_highlight_match {
    my ($m_row, $m_col, $qlen) = @_;
    my $t_rows = $SE::HAL::active_rows - 1;
    $SE::Buffer::cur_row = $m_row;
    $SE::Buffer::cur_col = $m_col + $qlen;
    if ($SE::Buffer::cur_row < $SE::Buffer::view_top_row ||
        $SE::Buffer::cur_row >= $SE::Buffer::view_top_row + $t_rows) {
        my $half = int($t_rows / 2);
        my $top = $m_row - $half;
        $top = 0 if $top < 0;
        $SE::Buffer::view_top_row = $top;
    }
    $SE::Buffer::target_col = $SE::Buffer::cur_col;
    my $t_cols = $SE::HAL::active_cols;
    my $cc = $SE::Buffer::cur_col;
    if ($cc < $SE::Buffer::view_left_col ||
        $cc >= $SE::Buffer::view_left_col + $t_cols) {
        $SE::Buffer::view_left_col = int($cc / 40) * 40;
    }
    $SE::Block::block_mode = SE::Block::BLOCK_MODE_SOLIDIFIED;
    $SE::Block::block_start_row = $m_row;
    $SE::Block::block_start_col = $m_col;
    $SE::Block::block_end_row   = $m_row;
    $SE::Block::block_end_col   = $m_col + $qlen;
    SE::Block::normalize_bounds();
}

sub do_find {
    my $prefill = get_selected_text();
    $prefill = substr($prefill, 0, 28) if length($prefill) > 28;
    my ($entered, $ok) = prompt_search_box(0, $prefill);
    return 0 unless $ok;
    if (length($entered) > 0) {
        $search_query = $entered;
        $had_previous_match = 0;
    }
    if (length($search_query) == 0) {
        return 0;
    }
    my ($row, $col, $found) = find_next_from(
        $SE::Buffer::cur_row, $SE::Buffer::cur_col, $search_query
    );
    if ($found) {
        $had_previous_match = 1;
        jump_and_highlight_match($row, $col, length($search_query));
        return 1;
    }
    if ($had_previous_match) {
        SE::Modal::alert("Search Completed", "Search completed.", "");
        return 0;
    }
    SE::Block::cancel_block();
    SE::Render::render_all_lines();
    SE::Modal::alert("Pattern Not Found", "Pattern not found.", "");
    return 0;
}

sub do_find_next {
    if (length($search_query) == 0) {
        do_find();
        return;
    }
    my ($cr, $cc) = ($SE::Buffer::cur_row, $SE::Buffer::cur_col);
    my ($start_col, $stop_row, $stop_col) = ($cc + 1, $cr, $cc);
    if ($SE::Block::block_mode == SE::Block::BLOCK_MODE_SOLIDIFIED) {
        SE::Block::normalize_bounds();
        if ($cr == $SE::Block::norm_start_row) {
            $stop_row = $cr;
            $stop_col = $SE::Block::norm_start_col;
            $start_col = $stop_col + 1;
        }
    }
    my ($row, $col, $found) = find_next_from(
        $cr, $start_col, $search_query, $stop_row, $stop_col
    );
    if ($found) {
        $had_previous_match = 1;
        jump_and_highlight_match($row, $col, length($search_query));
        SE::Render::render_all_lines();
    } elsif ($had_previous_match) {
        SE::Modal::alert("Search Completed", "Search completed.", "");
    } else {
        SE::Block::cancel_block();
        SE::Render::render_all_lines();
        SE::Modal::alert("Pattern Not Found", "Pattern not found.", "");
    }
}

sub do_replace {
    return unless do_find();
    my ($rep, $ok2) = prompt_search_box(1, "");
    return unless $ok2;
    $search_replace = $rep;
    my $q    = $search_query;
    my $qlen = length($q);
    my $rlen = length($rep);
    my $replace_all = 0;
    my $count = 0;

    my $cur_r = $SE::Buffer::cur_row;
    my $cur_c = $SE::Buffer::cur_col;
    if ($SE::Block::block_mode == SE::Block::BLOCK_MODE_SOLIDIFIED) {
        SE::Block::normalize_bounds();
        $cur_r = $SE::Block::norm_start_row;
        $cur_c = $SE::Block::norm_start_col;
    } else {
        $cur_c = ($cur_c >= $qlen) ? $cur_c - $qlen : 0;
    }
    my ($orig_r, $orig_c) = ($cur_r, $cur_c);

    while (1) {
        my ($mr, $mc, $found) = find_next_from(
            $cur_r, $cur_c, $q, $orig_r, $orig_c
        );
        last unless $found;
        jump_and_highlight_match($mr, $mc, $qlen);
        SE::Render::render_all_lines();

        my $do_rep = 1;
        if (!$replace_all) {
            my $width = 50;
            my $height = 7;
            my $top = ($SE::HAL::active_rows > $height) ?
                int(($SE::HAL::active_rows - $height) / 2) + 1 : 1;
            my $left = ($SE::HAL::active_cols > $width) ?
                int(($SE::HAL::active_cols - $width) / 2) + 1 : 1;
            SE::HAL::set_cursor_vis(0);
            SE::Modal::draw_frame(
                $top, $left, $width, $height, "Replace Confirmation"
            );
            SE::Modal::draw_row_centered(
                $top + 3, $left, $width, "Pattern matched"
            );
            SE::Modal::draw_row_centered(
                $top + 4, $left, $width, "Replace this occurrence?"
            );
            SE::Modal::draw_row_centered(
                $top + 5, $left, $width,
                "[Y]es  [N]o  [A]ll  [R]everse   [ESC]=Cancel"
            );
            SE::HAL::locate($top + 4, $left + 36);
            SE::HAL::set_cursor_vis(1);
            SE::HAL::flush();
            while (1) {
                my $k = SE::HAL::wait_key();
                if ($k == ord('y') || $k == ord('Y') ||
                    $k == SE::HAL::KEY_ENTER) {
                    $do_rep = 1;
                    last;
                } elsif ($k == ord('n') || $k == ord('N')) {
                    $do_rep = 0;
                    last;
                } elsif ($k == ord('a') || $k == ord('A')) {
                    $replace_all = 1;
                    $do_rep = 1;
                    last;
                } elsif ($k == SE::HAL::KEY_ESC || $k == ord('q') ||
                         $k == ord('Q')) {
                    SE::Block::cancel_block();
                    SE::Render::render_all_lines();
                    SE::Modal::alert(
                        "Replace Done",
                        "Replace done: $count replacement(s).", ""
                    );
                    return;
                }
            }
        }

        if ($do_rep) {
            my $line = $SE::Buffer::lines[$mr] // "";
            if (length($line) - $qlen + $rlen <= 120) {
                substr($line, $mc, $qlen, $rep);
                $SE::Buffer::lines[$mr] = $line;
                $SE::Buffer::file_modified = 1;
                $count++;
                $cur_r = $mr;
                $cur_c = $mc + $rlen;
            } else {
                $cur_r = $mr;
                $cur_c = $mc + 1;
            }
        } else {
            $cur_r = $mr;
            $cur_c = $mc + 1;
        }
        last if $count > 10000;
    }
    SE::Block::cancel_block();
    SE::Render::render_all_lines();
    SE::Modal::alert(
        "Replace Done", "Replace done: $count replacement(s).", ""
    );
}

1;
