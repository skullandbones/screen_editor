# ports/perl/lib/SE/Modal.pm - Tier 2 Centered Framed Modal Dialogs
# Adheres strictly to docs/UI_UX_DESIGN.md Section 8 and line width <= 80.
package SE::Modal;

use strict;
use warnings;
use SE::HAL;

use constant {
    MODAL_BOX_WIDTH  => 50,
    MODAL_BOX_HEIGHT => 7,
    MODAL_RES_CANCEL => 0,
    MODAL_RES_YES    => 1,
    MODAL_RES_NO     => 2,
};

sub draw_horiz_border {
    my ($row, $left, $width) = @_;
    my $inner = ($width > 2) ? ($width - 2) : 0;
    SE::HAL::locate($row, $left);
    SE::HAL::puts("+" . ("-" x $inner) . "+");
}

sub draw_row_centered {
    my ($row, $left, $width, $str) = @_;
    my $inner = ($width > 2) ? ($width - 2) : 0;
    $str = "" unless defined $str;
    $str = substr($str, 0, $inner) if length($str) > $inner;
    my $pad = int(($inner - length($str)) / 2);
    my $rpad = $inner - $pad - length($str);
    SE::HAL::locate($row, $left);
    SE::HAL::puts("|" . (" " x $pad) . $str . (" " x $rpad) . "|");
}

sub draw_row_left {
    my ($row, $left, $width, $str) = @_;
    my $inner = ($width > 2) ? ($width - 2) : 0;
    $str = "" unless defined $str;
    $str = substr($str, 0, $inner) if length($str) > $inner;
    my $rpad = $inner - length($str);
    SE::HAL::locate($row, $left);
    SE::HAL::puts("|" . $str . (" " x $rpad) . "|");
}

sub draw_frame {
    my ($top, $left, $width, $height, $title) = @_;
    draw_horiz_border($top, $left, $width);
    draw_row_centered($top + 1, $left, $width, $title);
    draw_horiz_border($top + 2, $left, $width);
    for (my $r = 3; $r < $height - 1; $r++) {
        draw_row_centered($top + $r, $left, $width, "");
    }
    draw_horiz_border($top + $height - 1, $left, $width);
}

sub alert {
    my ($title, $line1, $line2) = @_;
    my $width  = MODAL_BOX_WIDTH;
    my $height = MODAL_BOX_HEIGHT;
    my $top = ($SE::HAL::active_rows > $height) ?
        int(($SE::HAL::active_rows - $height) / 2) + 1 : 1;
    my $left = ($SE::HAL::active_cols > $width) ?
        int(($SE::HAL::active_cols - $width) / 2) + 1 : 1;

    SE::HAL::set_cursor_vis(0);
    draw_frame($top, $left, $width, $height, $title);
    draw_row_centered($top + 3, $left, $width, $line1 // "");
    draw_row_centered($top + 4, $left, $width, $line2 // "");
    draw_row_centered($top + 5, $left, $width, "Press any key to continue");
    SE::HAL::flush();
    SE::HAL::wait_key();
}

sub notify_status {
    my ($title, $msg) = @_;
    alert($title, $msg, "");
}

sub file_not_found {
    my ($filename) = @_;
    alert("File Not Found", "File '$filename' not found.", "");
}

sub confirm {
    my ($title, $desc, $question) = @_;
    my $width  = MODAL_BOX_WIDTH;
    my $height = MODAL_BOX_HEIGHT;
    my $top = ($SE::HAL::active_rows > $height) ?
        int(($SE::HAL::active_rows - $height) / 2) + 1 : 1;
    my $left = ($SE::HAL::active_cols > $width) ?
        int(($SE::HAL::active_cols - $width) / 2) + 1 : 1;

    SE::HAL::set_cursor_vis(0);
    draw_frame($top, $left, $width, $height, $title);
    draw_row_centered($top + 3, $left, $width, $desc // "");
    draw_row_centered($top + 4, $left, $width, $question // "");
    draw_row_centered(
        $top + 5, $left, $width, "[Y]es      [N]o      [ESC]=Cancel"
    );
    SE::HAL::flush();

    while (1) {
        my $k = SE::HAL::wait_key();
        if ($k == ord('y') || $k == ord('Y')) {
            return MODAL_RES_YES;
        } elsif ($k == ord('n') || $k == ord('N')) {
            return MODAL_RES_NO;
        } elsif ($k == SE::HAL::KEY_ESC || $k == SE::HAL::KEY_CTRL_U) {
            return MODAL_RES_CANCEL;
        }
    }
}

sub prompt_input_50x7 {
    my ($title, $desc, $box_prompt, $keys, $buf_str, $max_len) = @_;
    my $width  = MODAL_BOX_WIDTH;
    my $height = MODAL_BOX_HEIGHT;
    my $top = ($SE::HAL::active_rows > $height) ?
        int(($SE::HAL::active_rows - $height) / 2) + 1 : 1;
    my $left = ($SE::HAL::active_cols > $width) ?
        int(($SE::HAL::active_cols - $width) / 2) + 1 : 1;

    my $buf = $buf_str // "";
    $buf = substr($buf, 0, 24) if length($buf) > 24;
    my $pos = length($buf);

    SE::HAL::set_cursor_vis(0);
    draw_frame($top, $left, $width, $height, $title);
    draw_row_left($top + 3, $left, $width, $desc // "");

    my $clean_keys = $keys // "";
    $clean_keys =~ s/^\|\s*//;
    $clean_keys =~ s/\s*\|$//;
    draw_row_centered($top + 5, $left, $width, $clean_keys);

    while (1) {
        SE::HAL::locate($top + 4, $left);
        SE::HAL::puts($box_prompt);
        for (my $i = 0; $i < 24; $i++) {
            if ($i < length($buf)) {
                SE::HAL::putc(substr($buf, $i, 1));
            } else {
                SE::HAL::putc(" ");
            }
        }
        my $suffix_pad = $width - (length($box_prompt) + 24 + 2);
        $suffix_pad = 0 if $suffix_pad < 0;
        SE::HAL::putc("]");
        SE::HAL::puts(" " x $suffix_pad);
        SE::HAL::putc("|");

        my $cursor_col = $left + length($box_prompt) + $pos;
        SE::HAL::locate($top + 4, $cursor_col);
        SE::HAL::set_cursor_vis(1);
        SE::HAL::flush();

        my $k = SE::HAL::wait_key();
        if ($k == SE::HAL::KEY_ENTER) {
            SE::HAL::set_cursor_vis(0);
            return (MODAL_RES_YES, $buf) if length($buf) > 0;
        } elsif ($k == SE::HAL::KEY_ESC) {
            SE::HAL::set_cursor_vis(0);
            return (MODAL_RES_CANCEL, $buf_str // "");
        } elsif ($k == SE::HAL::KEY_LEFT) {
            $pos-- if $pos > 0;
        } elsif ($k == SE::HAL::KEY_RIGHT) {
            $pos++ if $pos < length($buf);
        } elsif ($k == SE::HAL::KEY_HOME || $k == SE::HAL::KEY_CTRL_A) {
            $pos = 0;
        } elsif ($k == SE::HAL::KEY_END || $k == SE::HAL::KEY_CTRL_E) {
            $pos = length($buf);
        } elsif ($k == SE::HAL::KEY_BACKSPACE || $k == 8 || $k == 127) {
            if ($pos > 0) {
                substr($buf, $pos - 1, 1, "");
                $pos--;
            }
        } elsif ($k == SE::HAL::KEY_DELETE || $k == SE::HAL::KEY_CTRL_D) {
            if ($pos < length($buf)) {
                substr($buf, $pos, 1, "");
            }
        } elsif ($k >= 32 && $k <= 126 && length($buf) < 24) {
            substr($buf, $pos, 0, chr($k));
            $pos++;
        }
    }
}

sub confirm_overwrite {
    return confirm(
        "Overwrite File",
        "Existing file contents will be lost",
        "File already exists. Overwrite?"
    );
}

sub confirm_save_changes {
    if (!$SE::Buffer::file_modified) {
        return MODAL_RES_NO;
    }
    return confirm(
        "Unsaved Modifications",
        "Any unsaved edits will be lost if discarded.",
        "Save changes?"
    );
}

sub modal_goto_line {
    my $tot = scalar(@SE::Buffer::lines);
    my $desc = "Enter line number to jump to";
    my ($res, $num_str) = prompt_input_50x7(
        "Goto Line",
        $desc,
        "| Goto line: [",
        "| [Enter]=Goto Line             [ESC]=Cancel     |",
        "", 256
    );
    if ($res == MODAL_RES_YES && $num_str =~ /(\d+)/) {
        my $target = int($1);
        if ($target > 0) {
            $target = $tot if $target > $tot;
            $SE::Buffer::cur_row = $target - 1;
            $SE::Buffer::cur_col = 0;
            $SE::Buffer::target_col = 0;
            $SE::Buffer::view_left_col = 0;
            my $t_rows = $SE::HAL::active_rows - 1;
            if ($SE::Buffer::cur_row < $SE::Buffer::view_top_row ||
                $SE::Buffer::cur_row >= $SE::Buffer::view_top_row + $t_rows) {
                my $half = int($t_rows / 2);
                my $top = $SE::Buffer::cur_row - $half;
                $top = 0 if $top < 0;
                $SE::Buffer::view_top_row = $top;
            }
            return 1;
        }
    }
    return 0;
}

sub prompt_text {
    my ($title, $prompt, $initial_text, $max_len) = @_;
    $initial_text //= "";
    $max_len //= 64;
    my $width  = MODAL_BOX_WIDTH;
    my $height = MODAL_BOX_HEIGHT;
    my $top = ($SE::HAL::active_rows > $height) ?
        int(($SE::HAL::active_rows - $height) / 2) + 1 : 1;
    my $left = ($SE::HAL::active_cols > $width) ?
        int(($SE::HAL::active_cols - $width) / 2) + 1 : 1;
    my $field_len = 30;
    my @buf = split(//, substr($initial_text, 0, $max_len));
    my $cursor_pos = scalar(@buf);
    my $input_left = $left + int(($width - ($field_len + 4)) / 2);

    SE::HAL::set_cursor_vis(0);
    while (1) {
        draw_horiz_border($top, $left, $width);
        draw_row_centered($top + 1, $left, $width, $title);
        draw_horiz_border($top + 2, $left, $width);
        draw_row_centered($top + 3, $left, $width, $prompt);
        draw_row_centered(
            $top + 5, $left, $width,
            "[Enter]=Confirm      [ESC]=Cancel"
        );
        draw_horiz_border($top + 6, $left, $width);

        SE::HAL::locate($top + 4, $input_left);
        SE::HAL::puts("[ ");
        SE::HAL::set_attr(SE::HAL::ATTR_INVERSE);
        my $text_str = join("", @buf);
        my $disp = substr($text_str, 0, $field_len);
        if (length($disp) < $field_len) {
            $disp .= " " x ($field_len - length($disp));
        }
        SE::HAL::puts($disp);
        SE::HAL::set_attr(SE::HAL::ATTR_NORMAL);
        SE::HAL::puts(" ]");

        my $c_pos = ($cursor_pos > $field_len) ? $field_len : $cursor_pos;
        SE::HAL::locate($top + 4, $input_left + 2 + $c_pos);
        SE::HAL::set_cursor_vis(1);
        SE::HAL::flush();

        my $k = SE::HAL::wait_key();
        if ($k == SE::HAL::KEY_ESC) {
            SE::HAL::set_cursor_vis(0);
            return undef;
        } elsif ($k == SE::HAL::KEY_ENTER || $k == 10 || $k == 13) {
            SE::HAL::set_cursor_vis(0);
            return join("", @buf);
        } elsif ($k == SE::HAL::KEY_BACKSPACE || $k == 8 || $k == 127) {
            if ($cursor_pos > 0) {
                $cursor_pos--;
                splice(@buf, $cursor_pos, 1);
            }
        } elsif ($k == SE::HAL::KEY_DELETE || $k == SE::HAL::KEY_CTRL_D) {
            if ($cursor_pos < scalar(@buf)) {
                splice(@buf, $cursor_pos, 1);
            }
        } elsif ($k == SE::HAL::KEY_LEFT) {
            $cursor_pos-- if $cursor_pos > 0;
        } elsif ($k == SE::HAL::KEY_RIGHT) {
            $cursor_pos++ if $cursor_pos < scalar(@buf);
        } elsif ($k == SE::HAL::KEY_HOME || $k == SE::HAL::KEY_CTRL_A) {
            $cursor_pos = 0;
        } elsif ($k == SE::HAL::KEY_END || $k == SE::HAL::KEY_CTRL_E) {
            $cursor_pos = scalar(@buf);
        } elsif ($k >= 32 && $k <= 126) {
            if (scalar(@buf) < $max_len) {
                splice(@buf, $cursor_pos, 0, chr($k));
                $cursor_pos++;
            }
        }
    }
}

1;
