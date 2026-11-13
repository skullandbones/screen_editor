# ports/perl/lib/SE/Editor.pm - Core Editor Navigation, Mutation & Event Loop
# Strictly adheres to docs/UI_UX_DESIGN.md and line width <= 80.
package SE::Editor;

use strict;
use warnings;
use SE::HAL;
use SE::Config;
use SE::Buffer;
use SE::Block;
use SE::Search;
use SE::Plugin;
use SE::Modal;
use SE::Browser;
use SE::Render;

use constant MAX_LINE_CHARS => 1000;

sub adjust_col_to_target {
    my $line = $SE::Buffer::lines[$SE::Buffer::cur_row] // "";
    my $tab_w = $SE::Config::tab_width;
    my $target = $SE::Buffer::target_col;
    my $vcol = 0;
    my $c = 0;

    while ($c < length($line) && $vcol < $target) {
        my $ch = substr($line, $c, 1);
        my $step = ($ch eq "\t") ? ($tab_w - ($vcol % $tab_w)) : 1;
        $vcol += $step;
        $c++;
    }
    $SE::Buffer::cur_col = $c;
}

sub update_horizontal_pan {
    my $vcol = SE::Render::calc_visual_col();
    my $cols = $SE::HAL::active_cols;
    my $pan_step = 40;
    my $old_pan = $SE::Buffer::view_left_col;
    my $view_right = $SE::Buffer::view_left_col + $cols;
    my $r = $SE::Buffer::cur_row;
    my $line = $SE::Buffer::lines[$r] // "";

    if ($vcol == $view_right - 1 &&
        $SE::Buffer::cur_col < length($line) &&
        ($SE::Buffer::cur_col + 1) < length($line)) {
        $SE::Buffer::view_left_col += $pan_step;
        $view_right = $SE::Buffer::view_left_col + $cols;
    }

    while ($vcol >= $view_right) {
        $SE::Buffer::view_left_col += $pan_step;
        $view_right = $SE::Buffer::view_left_col + $cols;
    }

    if ($SE::Buffer::view_left_col + $cols > MAX_LINE_CHARS) {
        my $max_pan = MAX_LINE_CHARS - $cols;
        $max_pan = 0 if $max_pan < 0;
        $SE::Buffer::view_left_col = $max_pan;
    }

    if ($SE::Buffer::view_left_col > 0 &&
        $vcol <= $SE::Buffer::view_left_col) {
        if ($vcol > 0) {
            $SE::Buffer::view_left_col =
                int(($vcol - 1) / $pan_step) * $pan_step;
        } else {
            $SE::Buffer::view_left_col = 0;
        }
    }

    return ($SE::Buffer::view_left_col != $old_pan) ? 1 : 0;
}

sub do_arrow_left {
    if ($SE::Buffer::cur_col > 0) {
        $SE::Buffer::cur_col--;
        $SE::Buffer::target_col = SE::Render::calc_visual_col();
        SE::Block::update_selecting_cursor();
        if (update_horizontal_pan() ||
            $SE::Block::block_mode == SE::Block::BLOCK_MODE_SELECTING) {
            SE::Render::render_all_lines();
        } else {
            SE::Render::render_status_bar();
            SE::Render::locate_cursor();
        }
    } elsif ($SE::Buffer::cur_row > 0) {
        my $new_row = $SE::Buffer::cur_row - 1;
        my $scrolled = 0;
        $SE::Buffer::cur_row = $new_row;
        if ($new_row < $SE::Buffer::view_top_row) {
            $SE::Buffer::view_top_row = $new_row;
            $scrolled = 1;
        }
        $SE::Buffer::cur_col = length($SE::Buffer::lines[$new_row] // "");
        $SE::Buffer::target_col = SE::Render::calc_visual_col();
        SE::Block::update_selecting_cursor();
        if (update_horizontal_pan() || $scrolled ||
            $SE::Block::block_mode == SE::Block::BLOCK_MODE_SELECTING) {
            SE::Render::render_all_lines();
        } else {
            SE::Render::render_status_bar();
            SE::Render::locate_cursor();
        }
    } else {
        SE::Render::render_status_bar();
        SE::Render::locate_cursor();
    }
}

sub do_arrow_right {
    my $line = $SE::Buffer::lines[$SE::Buffer::cur_row] // "";
    my $tot = scalar(@SE::Buffer::lines);
    if ($SE::Buffer::cur_col < length($line)) {
        $SE::Buffer::cur_col++;
        $SE::Buffer::target_col = SE::Render::calc_visual_col();
        SE::Block::update_selecting_cursor();
        if (update_horizontal_pan() ||
            $SE::Block::block_mode == SE::Block::BLOCK_MODE_SELECTING) {
            SE::Render::render_all_lines();
        } else {
            SE::Render::render_status_bar();
            SE::Render::locate_cursor();
        }
    } elsif ($SE::Buffer::cur_row + 1 < $tot) {
        my $new_row = $SE::Buffer::cur_row + 1;
        my $t_rows = $SE::Render::screen_text_rows || 22;
        my $scrolled = 0;
        $SE::Buffer::cur_row = $new_row;
        $SE::Buffer::cur_col = 0;
        $SE::Buffer::target_col = 0;
        if ($new_row >= $SE::Buffer::view_top_row + $t_rows) {
            $SE::Buffer::view_top_row = $new_row + 1 - $t_rows;
            $scrolled = 1;
        }
        SE::Block::update_selecting_cursor();
        if (update_horizontal_pan() || $scrolled ||
            $SE::Block::block_mode == SE::Block::BLOCK_MODE_SELECTING) {
            SE::Render::render_all_lines();
        } else {
            SE::Render::render_status_bar();
            SE::Render::locate_cursor();
        }
    } else {
        SE::Render::render_status_bar();
        SE::Render::locate_cursor();
    }
}

sub do_arrow_up {
    if ($SE::Buffer::cur_row == 0) {
        SE::Render::render_status_bar();
        SE::Render::locate_cursor();
        return;
    }
    $SE::Buffer::cur_row--;
    if ($SE::Buffer::cur_row < $SE::Buffer::view_top_row) {
        $SE::Buffer::view_top_row = $SE::Buffer::cur_row;
    }
    adjust_col_to_target();
    SE::Block::update_selecting_cursor();
    update_horizontal_pan();
    SE::Render::render_all_lines();
}

sub do_arrow_down {
    my $tot = scalar(@SE::Buffer::lines);
    if ($SE::Buffer::cur_row + 1 >= $tot) {
        SE::Render::render_status_bar();
        SE::Render::locate_cursor();
        return;
    }
    my $t_rows = $SE::HAL::active_rows - 1;
    $SE::Buffer::cur_row++;
    if ($SE::Buffer::cur_row >= $SE::Buffer::view_top_row + $t_rows) {
        $SE::Buffer::view_top_row = $SE::Buffer::cur_row - $t_rows + 1;
    }
    adjust_col_to_target();
    SE::Block::update_selecting_cursor();
    update_horizontal_pan();
    SE::Render::render_all_lines();
}

sub do_page_up {
    my $t_rows = $SE::HAL::active_rows - 1;
    my $step = ($t_rows > 1) ? ($t_rows - 1) : 1;
    my $new_row = $SE::Buffer::cur_row - $step;
    $new_row = 0 if $new_row < 0;

    $SE::Buffer::cur_row = $new_row;
    my $new_top = $SE::Buffer::view_top_row - $step;
    $new_top = 0 if $new_top < 0;
    $SE::Buffer::view_top_row = $new_top;
    if ($SE::Buffer::cur_row < $SE::Buffer::view_top_row) {
        $SE::Buffer::view_top_row = $SE::Buffer::cur_row;
    }
    adjust_col_to_target();
    SE::Block::update_selecting_cursor();
    update_horizontal_pan();
    SE::Render::render_all_lines();
}

sub do_page_down {
    my $t_rows = $SE::HAL::active_rows - 1;
    my $step = ($t_rows > 1) ? ($t_rows - 1) : 1;
    my $tot = scalar(@SE::Buffer::lines);
    my $new_row = $SE::Buffer::cur_row + $step;
    $new_row = $tot - 1 if $new_row >= $tot;
    $new_row = 0 if $new_row < 0;

    $SE::Buffer::cur_row = $new_row;
    $SE::Buffer::view_top_row += $step;
    if ($SE::Buffer::view_top_row + $t_rows > $tot) {
        $SE::Buffer::view_top_row = ($tot > $t_rows) ? ($tot - $t_rows) : 0;
    }
    if ($SE::Buffer::cur_row >= $SE::Buffer::view_top_row + $t_rows) {
        $SE::Buffer::view_top_row = $SE::Buffer::cur_row - $t_rows + 1;
    }
    adjust_col_to_target();
    SE::Block::update_selecting_cursor();
    update_horizontal_pan();
    SE::Render::render_all_lines();
}

sub do_home {
    $SE::Buffer::cur_col = 0;
    $SE::Buffer::target_col = 0;
    SE::Block::update_selecting_cursor();
    if (update_horizontal_pan() ||
        $SE::Block::block_mode == SE::Block::BLOCK_MODE_SELECTING) {
        SE::Render::render_all_lines();
    } else {
        SE::Render::render_status_bar();
        SE::Render::locate_cursor();
    }
}

sub do_end {
    my $line = $SE::Buffer::lines[$SE::Buffer::cur_row] // "";
    $SE::Buffer::cur_col = length($line);
    $SE::Buffer::target_col = SE::Render::calc_visual_col();
    SE::Block::update_selecting_cursor();
    if (update_horizontal_pan() ||
        $SE::Block::block_mode == SE::Block::BLOCK_MODE_SELECTING) {
        SE::Render::render_all_lines();
    } else {
        SE::Render::render_status_bar();
        SE::Render::locate_cursor();
    }
}

sub do_top {
    $SE::Buffer::cur_row = 0;
    $SE::Buffer::cur_col = 0;
    $SE::Buffer::target_col = 0;
    $SE::Buffer::view_top_row = 0;
    $SE::Buffer::view_left_col = 0;
    SE::Block::update_selecting_cursor();
    SE::Render::render_all_lines();
}

sub do_bottom {
    my $t_rows = $SE::HAL::active_rows - 1;
    my $tot = scalar(@SE::Buffer::lines);
    my $new_row = ($tot > 0) ? ($tot - 1) : 0;
    $SE::Buffer::cur_row = $new_row;
    $SE::Buffer::cur_col = 0;
    $SE::Buffer::target_col = 0;
    $SE::Buffer::view_left_col = 0;
    $SE::Buffer::view_top_row = ($tot > $t_rows) ? ($tot - $t_rows) : 0;
    SE::Block::update_selecting_cursor();
    SE::Render::render_all_lines();
}

sub insert_char {
    my ($k) = @_;
    my $r = $SE::Buffer::cur_row;
    my $line = $SE::Buffer::lines[$r] // "";
    return if length($line) >= MAX_LINE_CHARS;

    my $ch = chr($k);
    my $c = $SE::Buffer::cur_col;
    $c = length($line) if $c > length($line);

    if ($SE::Buffer::insert_mode) {
        $SE::Buffer::lines[$r] = substr($line, 0, $c) . $ch . substr($line, $c);
        $SE::Buffer::cur_col = $c + 1;
    } else {
        if ($c == length($line)) {
            $SE::Buffer::lines[$r] = $line . $ch;
        } else {
            $SE::Buffer::lines[$r] =
                substr($line, 0, $c) . $ch . substr($line, $c + 1);
        }
        $SE::Buffer::cur_col = $c + 1;
    }

    $SE::Buffer::file_modified = 1;
    $SE::Buffer::target_col = SE::Render::calc_visual_col();
    if (update_horizontal_pan()) {
        SE::Render::render_all_lines();
    } else {
        SE::Render::render_line($r);
        SE::Render::render_status_bar();
        SE::Render::locate_cursor();
    }
}

sub do_enter {
    if ($SE::Block::block_mode == SE::Block::BLOCK_MODE_SELECTING) {
        SE::Block::solidify_block();
        SE::Render::render_status_bar();
        SE::Render::locate_cursor();
        return;
    }
    my $r = $SE::Buffer::cur_row;
    my $line = $SE::Buffer::lines[$r] // "";
    my $c = $SE::Buffer::cur_col;
    $c = length($line) if $c > length($line);

    my $indent = "";
    if ($SE::Config::auto_indent) {
        if ($line =~ /^([ \t]+)/) {
            my $lead = $1;
            $indent = substr($lead, 0, $c);
        }
    }

    my $head = substr($line, 0, $c);
    my $tail = substr($line, $c);
    my $next_line = $indent . $tail;

    $SE::Buffer::lines[$r] = $head;
    splice(@SE::Buffer::lines, $r + 1, 0, $next_line);

    my $t_rows = $SE::HAL::active_rows - 1;
    $SE::Buffer::cur_row = $r + 1;
    if ($SE::Buffer::cur_row >= $SE::Buffer::view_top_row + $t_rows) {
        $SE::Buffer::view_top_row = $SE::Buffer::cur_row - $t_rows + 1;
    }
    $SE::Buffer::cur_col = length($indent);
    $SE::Buffer::file_modified = 1;
    $SE::Buffer::target_col = SE::Render::calc_visual_col();
    update_horizontal_pan();
    SE::Render::render_all_lines();
}

sub do_backspace {
    if ($SE::Block::block_mode == SE::Block::BLOCK_MODE_SELECTING) {
        SE::Block::cancel_block();
        SE::Render::render_all_lines();
        return;
    }
    my $r = $SE::Buffer::cur_row;
    my $c = $SE::Buffer::cur_col;
    my $line = $SE::Buffer::lines[$r] // "";

    if ($c > 0) {
        $c = length($line) if $c > length($line);
        $SE::Buffer::lines[$r] = substr($line, 0, $c - 1) . substr($line, $c);
        $SE::Buffer::cur_col = $c - 1;
        $SE::Buffer::file_modified = 1;
        $SE::Buffer::target_col = SE::Render::calc_visual_col();
        if (update_horizontal_pan()) {
            SE::Render::render_all_lines();
        } else {
            SE::Render::render_line($r);
            SE::Render::render_status_bar();
            SE::Render::locate_cursor();
        }
    } elsif ($r > 0) {
        my $prev_line = $SE::Buffer::lines[$r - 1] // "";
        return if length($prev_line) + length($line) > MAX_LINE_CHARS;

        my $prev_len = length($prev_line);
        $SE::Buffer::lines[$r - 1] = $prev_line . $line;
        splice(@SE::Buffer::lines, $r, 1);
        $SE::Buffer::cur_row = $r - 1;
        $SE::Buffer::cur_col = $prev_len;
        if ($SE::Buffer::cur_row < $SE::Buffer::view_top_row) {
            $SE::Buffer::view_top_row = $SE::Buffer::cur_row;
        }
        $SE::Buffer::file_modified = 1;
        $SE::Buffer::target_col = SE::Render::calc_visual_col();
        update_horizontal_pan();
        SE::Render::render_all_lines();
    }
}

sub do_delete {
    if ($SE::Block::block_mode != SE::Block::BLOCK_MODE_OFF) {
        SE::Block::delete_block();
        SE::Render::render_all_lines();
        return;
    }
    my $r = $SE::Buffer::cur_row;
    my $c = $SE::Buffer::cur_col;
    my $line = $SE::Buffer::lines[$r] // "";

    if ($c < length($line)) {
        $SE::Buffer::lines[$r] = substr($line, 0, $c) . substr($line, $c + 1);
        $SE::Buffer::file_modified = 1;
        SE::Render::render_line($r);
        SE::Render::render_status_bar();
        SE::Render::locate_cursor();
    } elsif ($r + 1 < scalar(@SE::Buffer::lines)) {
        my $next_line = $SE::Buffer::lines[$r + 1] // "";
        return if length($line) + length($next_line) > MAX_LINE_CHARS;

        $SE::Buffer::lines[$r] = $line . $next_line;
        splice(@SE::Buffer::lines, $r + 1, 1);
        $SE::Buffer::file_modified = 1;
        SE::Render::render_all_lines();
    }
}

sub do_block_menu_popup {
    return if $SE::Block::block_mode == SE::Block::BLOCK_MODE_OFF;
    SE::Block::normalize_bounds();
    my ($sr, $sc, $er, $ec) = (
        $SE::Block::norm_start_row, $SE::Block::norm_start_col,
        $SE::Block::norm_end_row,   $SE::Block::norm_end_col
    );
    my $width  = 50;
    my $height = 7;
    my $top = ($SE::HAL::active_rows > $height) ?
        int(($SE::HAL::active_rows - $height) / 2) + 1 : 1;
    my $left = ($SE::HAL::active_cols > $width) ?
        int(($SE::HAL::active_cols - $width) / 2) + 1 : 1;

    my $mode = $SE::Block::block_mode;
    my $prefix = ($mode == SE::Block::BLOCK_MODE_SOLIDIFIED) ?
        "Marked Block:" : "Selection:";

    my $line4;
    if ($sr == $er) {
        my $chars = $ec - $sc;
        $chars = 0 if $chars < 0;
        my $unit = ($chars == 1) ? "char" : "chars";
        $line4 = sprintf("  %s %d %s", $prefix, $chars, $unit);
    } else {
        my $lines = ($er - $sr) + 1;
        my $unit = ($lines == 1) ? "line" : "lines";
        $line4 = sprintf("  %s %d %s", $prefix, $lines, $unit);
    }

    my $line5 = ($mode == SE::Block::BLOCK_MODE_SOLIDIFIED) ?
        "  [^C]=Copy Block  [^X]=Move  [^D]=Del" :
        "  [Enter]=Lock/Set  [^X]=Move  [^D]=Del";
    my $line6 = "  [^S]=Save  [^B]=Clear  [ESC]=Close";

    SE::Modal::draw_frame($top, $left, $width, $height, "Block Operations");
    SE::Modal::draw_row_left($top + 3, $left, $width, $line4);
    SE::Modal::draw_row_left($top + 4, $left, $width, $line5);
    SE::Modal::draw_row_left($top + 5, $left, $width, $line6);
    SE::HAL::set_cursor_vis(0);
    SE::HAL::flush();

    while (1) {
        my $k = SE::HAL::wait_key();
        if ($k == SE::HAL::KEY_ESC) {
            SE::HAL::set_cursor_vis(1);
            SE::Render::render_all_lines();
            return;
        } elsif ($k == SE::HAL::KEY_ENTER &&
                 $mode == SE::Block::BLOCK_MODE_SELECTING) {
            SE::Block::solidify_block();
            SE::HAL::set_cursor_vis(1);
            SE::Render::render_all_lines();
            return;
        } elsif ($k == SE::HAL::KEY_CTRL_B ||
                 $k == ord('b') || $k == ord('B')) {
            SE::Block::cancel_block();
            SE::HAL::set_cursor_vis(1);
            SE::Render::render_all_lines();
            return;
        } elsif ($k == SE::HAL::KEY_CTRL_C ||
                 $k == ord('c') || $k == ord('C')) {
            SE::Block::solidify_block()
                if $mode == SE::Block::BLOCK_MODE_SELECTING;
            SE::Block::copy_block();
            SE::HAL::set_cursor_vis(1);
            SE::Render::render_all_lines();
            return;
        } elsif ($k == SE::HAL::KEY_CTRL_X || $k == ord('x') ||
                 $k == ord('X') || $k == ord('m') || $k == ord('M')) {
            SE::Block::solidify_block()
                if $mode == SE::Block::BLOCK_MODE_SELECTING;
            SE::Block::move_block();
            SE::HAL::set_cursor_vis(1);
            SE::Render::render_all_lines();
            return;
        } elsif ($k == SE::HAL::KEY_CTRL_D || $k == SE::HAL::KEY_DELETE ||
                 $k == ord('d') || $k == ord('D')) {
            SE::Block::delete_block();
            SE::HAL::set_cursor_vis(1);
            SE::Render::render_all_lines();
            return;
        } elsif ($k == SE::HAL::KEY_CTRL_S ||
                 $k == ord('s') || $k == ord('S')) {
            do_save_file();
            SE::HAL::set_cursor_vis(1);
            SE::Render::render_all_lines();
            return;
        }
    }
}

sub do_save_file {
    if ($SE::Block::block_mode != SE::Block::BLOCK_MODE_OFF) {
        # Save Block
        my $fname = SE::Browser::save_block_dialog();
        if (defined $fname && length($fname) > 0) {
            open(my $fh, '>:raw', $fname) or return;
            SE::Block::normalize_bounds();
            my $sr = $SE::Block::norm_start_row;
            my $er = $SE::Block::norm_end_row;
            my $eol = ($SE::Buffer::file_format == SE::Config::FMT_CPM) ?
                "\r\n" : "\n";
            for (my $r = $sr; $r <= $er; $r++) {
                my $line = $SE::Buffer::lines[$r] // "";
                print $fh $line, $eol;
            }
            close($fh);
            SE::Modal::notify_status(
                "Save Complete", "Document saved to disk."
            );
        }
        return;
    }

    my $target_name = SE::Browser::save_dialog();
    return unless defined $target_name && length($target_name) > 0;
    if (SE::Buffer::save_file($target_name) == 0) {
        SE::Modal::notify_status("Save Complete", "Document saved to disk.");
    }
}

sub do_open_file {
    if ($SE::Block::block_mode != SE::Block::BLOCK_MODE_OFF) {
        # Insert File
        my $fname = SE::Browser::insert_dialog();
        if (defined $fname && length($fname) > 0 && -f $fname) {
            open(my $fh, '<:raw', $fname) or return;
            my @new_lines;
            while (my $line = <$fh>) {
                $line =~ s/\r?\n$//;
                if ((my $idx = index($line, "\x1a")) >= 0) {
                    $line = substr($line, 0, $idx);
                    push @new_lines, $line;
                    last;
                }
                push @new_lines, $line;
            }
            close($fh);
            if (scalar(@new_lines) > 0) {
                my $r = $SE::Buffer::cur_row;
                splice(@SE::Buffer::lines, $r, 0, @new_lines);
                $SE::Buffer::file_modified = 1;
            }
        }
        return;
    }

    if ($SE::Buffer::file_modified) {
        my $cres = SE::Modal::confirm_save_changes();
        return if $cres == SE::Modal::MODAL_RES_CANCEL;
        if ($cres == SE::Modal::MODAL_RES_YES) {
            do_save_file();
        } elsif ($cres == SE::Modal::MODAL_RES_NO) {
            $SE::Buffer::file_modified = 0;
        }
    }

    my $fname = SE::Browser::open_dialog();
    if (defined $fname && length($fname) > 0) {
        my $target_line = undef;
        if ($fname =~ /^(.*?):(\d+)$/) {
            $fname = $1;
            $target_line = int($2);
        }
        if ($fname =~ /^[A-Za-z]:(.*)$/ && !-e $fname) {
            $fname = $1;
        }
        if (SE::Buffer::load_file($fname) == 0) {
            if (defined $target_line && $target_line > 0) {
                my $tot = scalar(@SE::Buffer::lines);
                $target_line = $tot if $target_line > $tot;
                $SE::Buffer::cur_row = $target_line - 1;
                $SE::Buffer::cur_col = 0;
                $SE::Buffer::target_col = 0;
                $SE::Buffer::view_left_col = 0;
                my $t_rows = $SE::HAL::active_rows - 1;
                if ($SE::Buffer::cur_row < $SE::Buffer::view_top_row ||
                    $SE::Buffer::cur_row >=
                    $SE::Buffer::view_top_row + $t_rows) {
                    my $half = int($t_rows / 2);
                    my $top = $SE::Buffer::cur_row - $half;
                    $top = 0 if $top < 0;
                    $SE::Buffer::view_top_row = $top;
                }
            }
            $SE::Render::is_splash_screen = 0;
            SE::HAL::clear_screen();
            SE::Render::render_all_lines();
        } else {
            SE::Modal::file_not_found($fname);
        }
    }
}

sub run_editor_loop {
    SE::HAL::init_terminal();
    SE::Config::discover_and_load();

    my $need_full_render = 1;
    my $need_splash_render = 1;
    my $skip_locate = 0;

    while (!$SE::Render::exit_flag) {
        if ($SE::HAL::resize_pending) {
            $SE::HAL::resize_pending = 0;
            SE::HAL::update_geometry();
            SE::HAL::clear_screen();
            $need_full_render = 1;
            $need_splash_render = 1;
        }

        if ($SE::Render::is_splash_screen) {
            if ($need_splash_render) {
                my $slines = SE::Render::get_splash_lines();
                SE::Render::render_centered_text_block($slines, 40);
                SE::HAL::set_cursor_vis(0);
                SE::HAL::flush();
                $need_splash_render = 0;
            }

            my $k = SE::HAL::wait_key();
            next if $k == -2 || $k == -1;

            if ($k == ord('e') || $k == ord('E') || $k == SE::HAL::KEY_ENTER) {
                $SE::Render::is_splash_screen = 0;
                SE::HAL::clear_screen();
                $need_full_render = 1;
            } elsif ($k == ord('n') || $k == ord('N')) {
                if ($SE::Buffer::file_modified) {
                    my $cres = SE::Modal::confirm_save_changes();
                    if ($cres == SE::Modal::MODAL_RES_CANCEL) {
                        $need_splash_render = 1;
                        next;
                    }
                    do_save_file() if $cres == SE::Modal::MODAL_RES_YES;
                }
                SE::Buffer::init();
                $SE::Render::is_splash_screen = 0;
                SE::HAL::clear_screen();
                $need_full_render = 1;
            } elsif ($k == ord('o') || $k == ord('O') ||
                     $k == SE::HAL::KEY_CTRL_O) {
                do_open_file();
                $need_splash_render = 1;
            } elsif ($k == ord('s') || $k == ord('S') ||
                     $k == SE::HAL::KEY_CTRL_S) {
                do_save_file();
                $need_splash_render = 1;
            } elsif ($k == ord('w') || $k == ord('W') ||
                     $k == SE::HAL::KEY_CTRL_W) {
                if ($SE::Buffer::file_modified) {
                    my $cres = SE::Modal::confirm_save_changes();
                    if ($cres == SE::Modal::MODAL_RES_CANCEL) {
                        $need_splash_render = 1;
                        next;
                    }
                    do_save_file() if $cres == SE::Modal::MODAL_RES_YES;
                }
                SE::Buffer::init();
                $SE::Render::is_splash_screen = 1;
                $need_splash_render = 1;
            } elsif ($k == ord('l') || $k == ord('L') ||
                     $k == SE::HAL::KEY_CTRL_L) {
                $SE::Render::is_splash_screen = 0;
                SE::HAL::clear_screen();
                SE::Render::render_all_lines();
                SE::Modal::modal_goto_line();
                SE::Render::render_all_lines();
            } elsif ($k == ord('a') || $k == ord('A')) {
                SE::Render::show_about_screen();
                $need_splash_render = 1;
            } elsif ($k == ord('m') || $k == ord('M')) {
                SE::Render::show_mem_info_screen();
                $need_splash_render = 1;
            } elsif ($k == ord('p') || $k == ord('P')) {
                SE::Plugin::manager_ui();
                $need_splash_render = 1;
            } elsif ($k == SE::HAL::KEY_CTRL_P) {
                SE::Plugin::show_palette();
                last if $SE::Render::exit_flag;
                $need_splash_render = 1;
            } elsif ($k == ord('c') || $k == ord('C')) {
                SE::Render::show_config_screen();
                $need_splash_render = 1;
            } elsif ($k == ord('1')) {
                $SE::Config::screen_mode = SE::Config::MODE_80X24;
                SE::HAL::update_geometry();
                my $t_rows = $SE::HAL::active_rows - 1;
                if ($SE::Buffer::cur_row >=
                    $SE::Buffer::view_top_row + $t_rows) {
                    $SE::Buffer::cur_row =
                        $SE::Buffer::view_top_row + $t_rows - 1;
                }
                SE::HAL::clear_screen();
                $need_splash_render = 1;
            } elsif ($k == ord('2')) {
                $SE::Config::screen_mode = SE::Config::MODE_120X40;
                SE::HAL::update_geometry();
                SE::HAL::clear_screen();
                $need_splash_render = 1;
            } elsif ($k == ord('3')) {
                $SE::Config::screen_mode = SE::Config::MODE_NATIVE;
                SE::HAL::update_geometry();
                SE::HAL::clear_screen();
                $need_splash_render = 1;
            } elsif ($k == ord('q') || $k == ord('Q') ||
                     $k == SE::HAL::KEY_CTRL_Q) {
                if ($SE::Buffer::file_modified) {
                    my $cres = SE::Modal::confirm_save_changes();
                    if ($cres == SE::Modal::MODAL_RES_CANCEL) {
                        $need_splash_render = 1;
                        next;
                    }
                    do_save_file() if $cres == SE::Modal::MODAL_RES_YES;
                }
                $SE::Render::exit_flag = 1;
            }
        } else {
            # In editor mode
            if ($need_full_render) {
                SE::HAL::set_cursor_vis(1);
                SE::Render::render_all_lines();
                $need_full_render = 0;
            }
            if (!$skip_locate) {
                SE::Render::locate_cursor();
                SE::HAL::flush();
            }
            $skip_locate = 0;

            my $k = SE::HAL::wait_key();
            next if $k == -2 || $k == -1;

            if ($k == SE::HAL::KEY_UP) {
                do_arrow_up();
            } elsif ($k == SE::HAL::KEY_DOWN) {
                do_arrow_down();
            } elsif ($k == SE::HAL::KEY_LEFT) {
                do_arrow_left();
            } elsif ($k == SE::HAL::KEY_RIGHT) {
                do_arrow_right();
            } elsif ($k == SE::HAL::KEY_SHIFT_UP) {
                if ($SE::Block::block_mode == SE::Block::BLOCK_MODE_OFF) {
                    SE::Block::toggle_block_mode();
                } elsif ($SE::Block::block_mode ==
                         SE::Block::BLOCK_MODE_SOLIDIFIED) {
                    SE::Block::cancel_block();
                    SE::Block::toggle_block_mode();
                }
                do_arrow_up();
            } elsif ($k == SE::HAL::KEY_SHIFT_DOWN) {
                if ($SE::Block::block_mode == SE::Block::BLOCK_MODE_OFF) {
                    SE::Block::toggle_block_mode();
                } elsif ($SE::Block::block_mode ==
                         SE::Block::BLOCK_MODE_SOLIDIFIED) {
                    SE::Block::cancel_block();
                    SE::Block::toggle_block_mode();
                }
                do_arrow_down();
            } elsif ($k == SE::HAL::KEY_SHIFT_LEFT) {
                if ($SE::Block::block_mode == SE::Block::BLOCK_MODE_OFF) {
                    SE::Block::toggle_block_mode();
                } elsif ($SE::Block::block_mode ==
                         SE::Block::BLOCK_MODE_SOLIDIFIED) {
                    SE::Block::cancel_block();
                    SE::Block::toggle_block_mode();
                }
                do_arrow_left();
            } elsif ($k == SE::HAL::KEY_SHIFT_RIGHT) {
                if ($SE::Block::block_mode == SE::Block::BLOCK_MODE_OFF) {
                    SE::Block::toggle_block_mode();
                } elsif ($SE::Block::block_mode ==
                         SE::Block::BLOCK_MODE_SOLIDIFIED) {
                    SE::Block::cancel_block();
                    SE::Block::toggle_block_mode();
                }
                do_arrow_right();
            } elsif ($k == SE::HAL::KEY_HOME || $k == SE::HAL::KEY_CTRL_A) {
                do_home();
            } elsif ($k == SE::HAL::KEY_END || $k == SE::HAL::KEY_CTRL_E) {
                do_end();
            } elsif ($k == SE::HAL::KEY_PGUP || $k == SE::HAL::KEY_CTRL_U) {
                do_page_up();
            } elsif ($k == SE::HAL::KEY_PGDN || $k == SE::HAL::KEY_CTRL_V) {
                do_page_down();
            } elsif ($k == SE::HAL::KEY_CTRL_T ||
                     $k == SE::HAL::KEY_CTRL_HOME) {
                do_top();
            } elsif ($k == SE::HAL::KEY_CTRL_G ||
                     $k == SE::HAL::KEY_CTRL_END) {
                do_bottom();
            } elsif ($k == SE::HAL::KEY_INSERT) {
                $SE::Buffer::insert_mode = $SE::Buffer::insert_mode ? 0 : 1;
                SE::Render::render_status_bar();
                SE::Render::locate_cursor();
            } elsif ($k == SE::HAL::KEY_ENTER) {
                do_enter();
            } elsif ($k == SE::HAL::KEY_BACKSPACE || $k == 8 || $k == 127) {
                do_backspace();
            } elsif ($k == SE::HAL::KEY_DELETE || $k == SE::HAL::KEY_CTRL_D) {
                do_delete();
            } elsif ($k == SE::HAL::KEY_CTRL_B) {
                SE::Block::toggle_block_mode();
                SE::Render::render_all_lines();
            } elsif ($k == SE::HAL::KEY_CTRL_C) {
                if (SE::Block::active_outside_cursor()) {
                    SE::Block::copy_block();
                    SE::Render::render_all_lines();
                } else {
                    $skip_locate = 1;
                }
            } elsif ($k == SE::HAL::KEY_CTRL_X) {
                if (SE::Block::active_outside_cursor()) {
                    SE::Block::move_block();
                    SE::Render::render_all_lines();
                } else {
                    $skip_locate = 1;
                }
            } elsif ($k == SE::HAL::KEY_CTRL_F) {
                SE::Search::do_find();
                SE::Render::render_all_lines();
            } elsif ($k == SE::HAL::KEY_CTRL_N) {
                SE::Search::do_find_next();
                SE::Render::render_all_lines();
            } elsif ($k == SE::HAL::KEY_CTRL_R) {
                SE::Search::do_replace();
                SE::Render::render_all_lines();
            } elsif ($k == SE::HAL::KEY_CTRL_O) {
                do_open_file();
                SE::Render::render_all_lines();
            } elsif ($k == SE::HAL::KEY_CTRL_S) {
                do_save_file();
                SE::Render::render_all_lines();
            } elsif ($k == SE::HAL::KEY_CTRL_K) {
                if ($SE::Block::block_mode != SE::Block::BLOCK_MODE_OFF) {
                    do_block_menu_popup();
                } else {
                    SE::Render::show_help_screen();
                }
            } elsif ($k == SE::HAL::KEY_CTRL_L) {
                SE::Modal::modal_goto_line();
                SE::Render::render_all_lines();
            } elsif ($k == SE::HAL::KEY_CTRL_W) {
                if ($SE::Buffer::file_modified) {
                    my $cres = SE::Modal::confirm_save_changes();
                    if ($cres == SE::Modal::MODAL_RES_CANCEL) {
                        SE::Render::render_all_lines();
                        next;
                    }
                    do_save_file() if $cres == SE::Modal::MODAL_RES_YES;
                }
                SE::Buffer::init();
                $SE::Render::is_splash_screen = 1;
                $need_splash_render = 1;
            } elsif ($k == SE::HAL::KEY_CTRL_Q) {
                if ($SE::Buffer::file_modified) {
                    my $cres = SE::Modal::confirm_save_changes();
                    if ($cres == SE::Modal::MODAL_RES_CANCEL) {
                        SE::Render::render_all_lines();
                        next;
                    }
                    do_save_file() if $cres == SE::Modal::MODAL_RES_YES;
                }
                $SE::Render::exit_flag = 1;
            } elsif ($k == SE::HAL::KEY_CTRL_P) {
                SE::Plugin::show_palette();
                last if $SE::Render::exit_flag;
                SE::Render::render_all_lines();
            } elsif ($k == SE::HAL::KEY_CTRL_Y) {
                SE::Plugin::run_beautify();
                SE::Render::render_all_lines();
            } elsif ($k == SE::HAL::KEY_ESC) {
                if ($SE::Block::block_mode != SE::Block::BLOCK_MODE_OFF) {
                    SE::Block::cancel_block();
                    SE::Render::render_all_lines();
                } else {
                    $SE::Render::is_splash_screen = 1;
                    $need_splash_render = 1;
                }
            } elsif ($k == 9) {
                if ($SE::Block::block_mode ==
                    SE::Block::BLOCK_MODE_SELECTING) {
                    SE::Block::cancel_block();
                    SE::Render::render_all_lines();
                } else {
                    if ($SE::Block::block_mode ==
                        SE::Block::BLOCK_MODE_SOLIDIFIED) {
                        SE::Block::cancel_block();
                    }
                    insert_char(9);
                }
            } elsif ($k >= 32 && $k <= 126) {
                if ($SE::Block::block_mode ==
                    SE::Block::BLOCK_MODE_SELECTING) {
                    SE::Block::cancel_block();
                    SE::Render::render_all_lines();
                } else {
                    if ($SE::Block::block_mode ==
                        SE::Block::BLOCK_MODE_SOLIDIFIED) {
                        SE::Block::cancel_block();
                    }
                    insert_char($k);
                }
            }
        }
    }

    SE::HAL::restore_terminal();
    return 0;
}

1;
