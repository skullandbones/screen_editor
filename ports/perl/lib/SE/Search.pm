# ports/perl/lib/SE/Search.pm - Find and Replace Engine with Modal Input
# Adheres strictly to docs/UI_UX_DESIGN.md and line width <= 80.
package SE::Search;

use strict;
use warnings;
use SE::HAL;
use SE::Buffer;
use SE::Modal;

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
    my ($start_row, $start_col, $query) = @_;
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
    my $wrap_limit = ($start_row < $tot) ? $start_row : ($tot - 1);
    for (my $r = 0; $r <= $wrap_limit; $r++) {
        my $line = $SE::Buffer::lines[$r] // "";
        my $limit = ($r == $start_row) ? $start_col : length($line);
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

sub do_find {
    my ($query, $ok) = prompt_search_box(0, "");
    return unless $ok;
    if (length($query) > 0) {
        $search_query = $query;
    }
    return if length($search_query) == 0;

    my ($row, $col, $found) = find_next_from(
        $SE::Buffer::cur_row, $SE::Buffer::cur_col, $search_query
    );
    if ($found) {
        $SE::Buffer::cur_row = $row;
        $SE::Buffer::cur_col = $col;
        $SE::Buffer::target_col = $col;
        my $t_rows = $SE::HAL::active_rows - 1;
        if ($SE::Buffer::cur_row < $SE::Buffer::view_top_row ||
            $SE::Buffer::cur_row >=
            $SE::Buffer::view_top_row + $t_rows) {
            my $half = int($t_rows / 2);
            my $top = $SE::Buffer::cur_row - $half;
            $top = 0 if $top < 0;
            $SE::Buffer::view_top_row = $top;
        }
        my $t_cols = $SE::HAL::active_cols;
        if ($col < $SE::Buffer::view_left_col ||
            $col >= $SE::Buffer::view_left_col + $t_cols) {
            $SE::Buffer::view_left_col = int($col / 40) * 40;
        }
    } else {
        SE::Modal::alert("Pattern Not Found", "Pattern not found.", "");
    }
}

sub do_find_next {
    return if length($search_query) == 0;
    my $start_col = $SE::Buffer::cur_col + 1;
    my $start_row = $SE::Buffer::cur_row;
    my $line_len = length($SE::Buffer::lines[$start_row] // "");
    if ($start_col >= $line_len) {
        $start_row++;
        $start_col = 0;
        $start_row = 0 if $start_row >= scalar(@SE::Buffer::lines);
    }

    my ($row, $col, $found) = find_next_from(
        $start_row, $start_col, $search_query
    );
    if ($found) {
        $SE::Buffer::cur_row = $row;
        $SE::Buffer::cur_col = $col;
        $SE::Buffer::target_col = $col;
        my $t_rows = $SE::HAL::active_rows - 1;
        if ($SE::Buffer::cur_row < $SE::Buffer::view_top_row ||
            $SE::Buffer::cur_row >=
            $SE::Buffer::view_top_row + $t_rows) {
            my $half = int($t_rows / 2);
            my $top = $SE::Buffer::cur_row - $half;
            $top = 0 if $top < 0;
            $SE::Buffer::view_top_row = $top;
        }
        my $t_cols = $SE::HAL::active_cols;
        if ($col < $SE::Buffer::view_left_col ||
            $col >= $SE::Buffer::view_left_col + $t_cols) {
            $SE::Buffer::view_left_col = int($col / 40) * 40;
        }
    } else {
        SE::Modal::alert(
            "Pattern Not Found", "No further occurrences found.", ""
        );
    }
}

sub do_replace {
    my ($query, $ok1) = prompt_search_box(0, "");
    return unless $ok1;
    if (length($query) > 0) {
        $search_query = $query;
    }
    return if length($search_query) == 0;

    my ($rep, $ok2) = prompt_search_box(1, "");
    return unless $ok2;
    $search_replace = $rep;

    my ($row, $col, $found) = find_next_from(
        $SE::Buffer::cur_row, $SE::Buffer::cur_col, $search_query
    );
    if (!$found) {
        SE::Modal::alert(
            "Pattern Not Found", "Pattern not found.", ""
        );
        return;
    }

    $SE::Buffer::cur_row = $row;
    $SE::Buffer::cur_col = $col;
    $SE::Buffer::target_col = $col;
    my $t_rows = $SE::HAL::active_rows - 1;
    if ($SE::Buffer::cur_row < $SE::Buffer::view_top_row ||
        $SE::Buffer::cur_row >=
        $SE::Buffer::view_top_row + $t_rows) {
        my $half = int($t_rows / 2);
        my $top = $SE::Buffer::cur_row - $half;
        $top = 0 if $top < 0;
        $SE::Buffer::view_top_row = $top;
    }
    my $t_cols = $SE::HAL::active_cols;
    if ($col < $SE::Buffer::view_left_col ||
        $col >= $SE::Buffer::view_left_col + $t_cols) {
        $SE::Buffer::view_left_col = int($col / 40) * 40;
    }

    my $line = $SE::Buffer::lines[$row] // "";
    my $new_line = substr($line, 0, $col) . $rep .
                   substr($line, $col + length($search_query));
    $SE::Buffer::lines[$row] = $new_line;
    $SE::Buffer::cur_col = $col + length($rep);
    $SE::Buffer::file_modified = 1;
}

1;
