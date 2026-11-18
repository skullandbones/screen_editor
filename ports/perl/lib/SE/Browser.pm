# ports/perl/lib/SE/Browser.pm - Tier 1 Directory Browser & File Management
# Strictly adheres to docs/UI_UX_DESIGN.md and line width <= 80.
package SE::Browser;

use strict;
use warnings;
use Cwd qw(getcwd abs_path);
use File::Basename qw(basename dirname);
use SE::HAL;
use SE::Config;
use SE::Buffer;
use SE::Modal;
use SE::Render;

use constant {
    MODE_OPEN        => 0,
    MODE_SAVE        => 1,
    MODE_INSERT      => 2,
    MODE_SAVE_BLOCK  => 3,
    MODE_LOAD_PLUGIN => 4,
};

our $target_line = 0;

sub match_wildcard {
    my ($pat, $text) = @_;
    return 1 if !defined $pat || $pat eq "" || $pat eq "*.*" || $pat eq "*";
    my $regex = quotemeta($pat);
    $regex =~ s/\\\*/.*/g;
    $regex =~ s/\\\?/./g;
    return ($text =~ /^$regex$/i) ? 1 : 0;
}

sub scan_filtered_files {
    my ($dir_path, $filter_spec) = @_;
    my $dir = (defined $dir_path && length($dir_path) > 0) ? $dir_path : ".";
    my @dirs;
    my @files;
    my @entries;

    if (opendir(my $dh, $dir)) {
        while (my $e = readdir($dh)) {
            next if $e =~ /^\./;
            my $full = ($dir eq "/" || $dir eq ".") ? $e : "$dir/$e";
            if (-d $full) {
                push @dirs, "$e/";
            } else {
                push @files, $e;
            }
        }
        closedir($dh);
    }

    my $real = eval { abs_path($dir) } // $dir;
    if ($real ne "/") {
        push @entries, "../";
    }

    @dirs = sort { lc($a) cmp lc($b) } @dirs;
    push @entries, @dirs;

    my @matched;
    for my $f (@files) {
        if (match_wildcard($filter_spec, $f)) {
            push @matched, $f;
        }
    }
    @matched = sort { lc($a) cmp lc($b) } @matched;
    push @entries, @matched;

    return @entries;
}

sub reposition_hl_on {
    my ($target_name, $files_ref, $page_items) = @_;
    my $found = -1;
    my $n = scalar(@$files_ref);
    if (defined $target_name && length($target_name) > 0) {
        for (my $i = 0; $i < $n; $i++) {
            if ($files_ref->[$i] eq $target_name) {
                $found = $i;
                last;
            }
        }
    }
    my $new_sel = ($found >= 0) ? $found :
                  (($n > 0) ? (($n > 0) ? ($n - 1) : 0) : 0);
    $new_sel = 0 if $new_sel < 0;
    my $new_page = ($page_items > 0) ? int($new_sel / $page_items) : 0;
    return ($new_sel, $new_page);
}

sub browser_delete {
    my ($cur_dir, $filt, $files_ref, $sel, $cur_page, $p_items) = @_;
    return ($files_ref, $sel, $cur_page) if $sel >= scalar(@$files_ref);
    my $name = $files_ref->[$sel];
    return ($files_ref, $sel, $cur_page) if $name eq "../";

    if (substr($name, -1) eq "/") {
        my $clean = substr($name, 0, length($name) - 1);
        my $msg = " Delete directory: $name?";
        my $res = SE::Modal::confirm(
            "Delete Directory", $msg,
            "Directory must be empty. Cannot be undone."
        );
        return ($files_ref, $sel, $cur_page)
            if $res != SE::Modal::MODAL_RES_YES;
        my $full = "$cur_dir/$clean";
        if (!SE::HAL::fs_delete_dir($full)) {
            SE::Modal::alert(
                "Directory Deletion Failed",
                "Directory is not empty or access denied.", ""
            );
            return ($files_ref, $sel, $cur_page);
        }
    } else {
        my $msg = " Delete file: $name?";
        my $res = SE::Modal::confirm(
            "Delete File", $msg,
            "This action is permanent and cannot be undone."
        );
        return ($files_ref, $sel, $cur_page)
            if $res != SE::Modal::MODAL_RES_YES;
        my $full = "$cur_dir/$name";
        if (!SE::HAL::fs_delete_file($full)) {
            SE::Modal::alert(
                "File Deletion Failed",
                "File is read-only or access denied.", ""
            );
            return ($files_ref, $sel, $cur_page);
        }
    }

    my @new_files = scan_filtered_files($cur_dir, $filt);
    my ($ns, $np) = reposition_hl_on("", \@new_files, $p_items);
    return (\@new_files, $ns, $np);
}

sub browser_rename {
    my ($cur_dir, $filt, $files_ref, $sel, $cur_page, $p_items) = @_;
    return ($files_ref, $sel, $cur_page) if $sel >= scalar(@$files_ref);
    my $name = $files_ref->[$sel];
    return ($files_ref, $sel, $cur_page) if $name eq "../";

    if (substr($name, -1) eq "/") {
        my $clean = substr($name, 0, length($name) - 1);
        my $desc = " Enter new name for directory '$clean'";
        my ($res, $new_name) = SE::Modal::prompt_input_50x7(
            "Rename Directory", $desc,
            "| New name: [",
            "| [Enter]=Rename                [ESC]=Cancel     |",
            $clean, 256
        );
        return ($files_ref, $sel, $cur_page)
            if $res != SE::Modal::MODAL_RES_YES ||
               length($new_name) == 0 || $new_name eq $clean;

        my $old_p = "$cur_dir/$clean";
        my $new_p = "$cur_dir/$new_name";
        if (-e $new_p) {
            my $cres = SE::Modal::confirm(
                "Overwrite Directory",
                " Directory already exists. Overwrite?",
                "Existing contents will be replaced."
            );
            return ($files_ref, $sel, $cur_page)
                if $cres != SE::Modal::MODAL_RES_YES;
        }
        if (!SE::HAL::fs_rename($old_p, $new_p)) {
            SE::Modal::alert(
                "Directory Rename Failed",
                "Target exists, read-only, or access denied.", ""
            );
            return ($files_ref, $sel, $cur_page);
        }
        my $final_entry = "$new_name/";
        my @new_files = scan_filtered_files($cur_dir, $filt);
        my ($ns, $np) = reposition_hl_on($final_entry, \@new_files, $p_items);
        return (\@new_files, $ns, $np);
    } else {
        my $desc = " Enter new filename for '$name'";
        my ($res, $new_name) = SE::Modal::prompt_input_50x7(
            "Rename File", $desc,
            "| New name: [",
            "| [Enter]=Rename                [ESC]=Cancel     |",
            $name, 256
        );
        return ($files_ref, $sel, $cur_page)
            if $res != SE::Modal::MODAL_RES_YES ||
               length($new_name) == 0 || $new_name eq $name;

        my $old_p = "$cur_dir/$name";
        my $new_p = "$cur_dir/$new_name";
        if (-e $new_p) {
            my $cres = SE::Modal::confirm(
                "Overwrite File",
                " File already exists. Overwrite?",
                "Existing contents will be replaced."
            );
            return ($files_ref, $sel, $cur_page)
                if $cres != SE::Modal::MODAL_RES_YES;
        }
        if (!SE::HAL::fs_rename($old_p, $new_p)) {
            SE::Modal::alert(
                "File Rename Failed",
                "Target exists, read-only, or access denied.", ""
            );
            return ($files_ref, $sel, $cur_page);
        }
        my @new_files = scan_filtered_files($cur_dir, $filt);
        my ($ns, $np) = reposition_hl_on($new_name, \@new_files, $p_items);
        return (\@new_files, $ns, $np);
    }
}

sub browser_copy {
    my ($cur_dir, $filt, $files_ref, $sel, $cur_page, $p_items) = @_;
    return ($files_ref, $sel, $cur_page) if $sel >= scalar(@$files_ref);
    my $name = $files_ref->[$sel];
    return ($files_ref, $sel, $cur_page)
        if $name eq "../" || substr($name, -1) eq "/";

    my $default_dest = $name;
    if ((my $dot = rindex($name, ".")) > 0) {
        $default_dest = substr($name, 0, $dot) . ".BAK";
    } else {
        $default_dest = $name . ".BAK";
    }

    my ($res, $dst_name) = SE::Modal::prompt_input_50x7(
        "Copy File",
        " Enter destination copy filename",
        "| Copy to:  [",
        "| [Enter]=Copy                  [ESC]=Cancel     |",
        $default_dest, 256
    );
    return ($files_ref, $sel, $cur_page)
        if $res != SE::Modal::MODAL_RES_YES || length($dst_name) == 0;

    my $src_p = "$cur_dir/$name";
    my $dst_p = "$cur_dir/$dst_name";
    return ($files_ref, $sel, $cur_page) if $src_p eq $dst_p;

    if (-e $dst_p) {
        my $cres = SE::Modal::confirm(
            "Overwrite File",
            " File already exists. Overwrite?",
            "Existing contents will be replaced."
        );
        return ($files_ref, $sel, $cur_page)
            if $cres != SE::Modal::MODAL_RES_YES;
    }
    if (!SE::HAL::fs_copy_file($src_p, $dst_p)) {
        SE::Modal::alert(
            "File Copy Failed",
            "Disk full, read-only, or access denied.", ""
        );
        return ($files_ref, $sel, $cur_page);
    }
    my @new_files = scan_filtered_files($cur_dir, $filt);
    my ($ns, $np) = reposition_hl_on($dst_name, \@new_files, $p_items);
    return (\@new_files, $ns, $np);
}

sub browser_new_dir {
    my ($cur_dir, $filt, $files_ref, $sel, $cur_page, $p_items) = @_;
    my ($res, $dir_buf) = SE::Modal::prompt_input_50x7(
        "Create Directory",
        " Enter new directory name to create",
        "| Directory: [",
        "| [Enter]=Create                [ESC]=Cancel     |",
        "", 256
    );
    return ($files_ref, $sel, $cur_page)
        if $res != SE::Modal::MODAL_RES_YES || length($dir_buf) == 0;

    my $full = "$cur_dir/$dir_buf";
    if (!SE::HAL::fs_create_dir($full)) {
        SE::Modal::alert(
            "Create Directory Failed",
            "Directory exists, invalid name, or access denied.", ""
        );
        return ($files_ref, $sel, $cur_page);
    }
    my $final_entry = "$dir_buf/";
    my @new_files = scan_filtered_files($cur_dir, $filt);
    my ($ns, $np) = reposition_hl_on($final_entry, \@new_files, $p_items);
    return (\@new_files, $ns, $np);
}

sub render_grid_row {
    my ($row, $left_pad, $page_start, $page_count, $grid_r,
        $num_cols, $col_width, $files_ref, $focus_grid, $grid_sel) = @_;

    SE::HAL::locate($row, 1);
    SE::HAL::putc("~");
    SE::HAL::puts(" " x $left_pad);

    for (my $c = 0; $c < $num_cols; $c++) {
        my $idx = $page_start + ($grid_r * $num_cols) + $c;
        if ($idx < $page_start + $page_count && $idx < scalar(@$files_ref)) {
            my $name = $files_ref->[$idx];
            my $max_text = ($col_width > 2) ? ($col_width - 2) : 1;
            my $trunc;
            if (length($name) > $max_text) {
                if (substr($name, -1) eq "/" && $max_text > 1) {
                    $trunc = substr($name, 0, $max_text - 1) . "/";
                } else {
                    $trunc = substr($name, 0, $max_text);
                }
            } else {
                $trunc = $name;
            }
            my $is_sel = ($focus_grid && $idx == $grid_sel);

            if ($is_sel) {
                SE::HAL::set_attr(SE::HAL::ATTR_INVERSE);
            }
            SE::HAL::puts($trunc);
            if (length($trunc) < $max_text) {
                SE::HAL::puts(" " x ($max_text - length($trunc)));
            }
            if ($is_sel) {
                SE::HAL::set_attr(SE::HAL::ATTR_NORMAL);
            }
            my $inter_pad = $col_width - $max_text;
            $inter_pad = 2 if $inter_pad < 2;
            SE::HAL::puts(" " x $inter_pad);
        } else {
            SE::HAL::puts(" " x $col_width);
        }
    }
    SE::HAL::clear_eol();
}

sub render_browser_prompt {
    my ($prompt_row, $left_pad, $box_width, $mode,
        $input_buf, $input_pos, $focus_grid) = @_;

    my $prompt_txt = "Enter filename to open:";
    if ($mode == MODE_LOAD_PLUGIN) {
        $prompt_txt = "Load Plugin (.so):";
    } elsif ($mode == MODE_SAVE || $mode == MODE_SAVE_BLOCK) {
        $prompt_txt = "Enter filename to save:";
    } elsif ($mode == MODE_INSERT) {
        $prompt_txt = "Enter filename to insert:";
    }

    my $scroll_off = 0;
    if ($input_pos >= $box_width) {
        $scroll_off = $input_pos - $box_width + 1;
    }

    my $box_str = "";
    for (my $i = 0; $i < $box_width; $i++) {
        my $idx = $scroll_off + $i;
        if ($idx < length($input_buf)) {
            $box_str .= substr($input_buf, $idx, 1);
        } else {
            $box_str .= " ";
        }
    }

    my $mode_hint = "]  [TAB]=Select File          ";
    if ($focus_grid) {
        $mode_hint = "]  [TAB]=Edit Name  [Enter]=OK";
    }

    SE::HAL::locate($prompt_row, 1);
    SE::HAL::putc("~");
    SE::HAL::puts(" " x $left_pad);
    SE::HAL::set_attr(SE::HAL::ATTR_INVERSE);
    SE::HAL::puts($prompt_txt);
    SE::HAL::set_attr(SE::HAL::ATTR_NORMAL);
    SE::HAL::puts(" [");
    SE::HAL::puts($box_str);
    SE::HAL::puts($mode_hint);
    SE::HAL::clear_eol();

    if ($focus_grid) {
        SE::HAL::set_cursor_vis(0);
    } else {
        my $prompt_col = $left_pad + length($prompt_txt) + 4 +
                         ($input_pos - $scroll_off);
        SE::HAL::locate($prompt_row, $prompt_col);
        SE::HAL::set_cursor_vis(1);
    }
}

sub run_browser_dialog {
    my ($mode, $default_name) = @_;
    my $prev_splash = $SE::Render::is_splash_screen;
    $SE::Render::is_splash_screen = 1;

    my $current_dir = eval { getcwd() } // ".";
    my $filter_spec = ($mode == MODE_LOAD_PLUGIN) ? "*.so" : "*.*";
    my @files = scan_filtered_files($current_dir, $filter_spec);
    $target_line = 0;

    my $input_buf = "";
    if ($mode == MODE_SAVE && defined $default_name) {
        $input_buf = $default_name;
    } elsif ($mode == MODE_SAVE && length($SE::Buffer::current_filename) > 0) {
        $input_buf = $SE::Buffer::current_filename;
    }
    my $input_pos = length($input_buf);

    my $cur_page = 0;
    my $grid_sel = 0;
    my $focus_grid = 0;
    my $need_full_render = 1;

    my $saved_prompt_row = 20;
    my $saved_left_pad   = 2;
    my $saved_box_width  = 20;

    my $title_prefix = "OPEN FILE";
    if ($mode == MODE_LOAD_PLUGIN) {
        $title_prefix = "LOAD PLUGIN";
    } elsif ($mode == MODE_SAVE) {
        $title_prefix = "SAVE FILE";
    } elsif ($mode == MODE_SAVE_BLOCK) {
        $title_prefix = "SAVE BLOCK";
    } elsif ($mode == MODE_INSERT) {
        $title_prefix = "INSERT FILE";
    }

    while (1) {
        my $active_rows = $SE::HAL::active_rows;
        my $active_cols = $SE::HAL::active_cols;
        my $rule_width  = $active_cols - 2;
        $rule_width = 78 if $rule_width < 78;

        my $num_cols = 5;
        my $col_width = 15;
        if ($active_cols >= 160) {
            $num_cols = int(($rule_width - 2) / 20);
            $num_cols = 10 if $num_cols > 10;
            $num_cols = 5 if $num_cols < 5;
            $col_width = int(($rule_width - 2) / $num_cols);
        } elsif ($active_cols >= 120) {
            $num_cols = 7;
            $col_width = int(($rule_width - 2) / 7);
            $col_width = 16 if $col_width < 16;
        } elsif ($active_cols >= 100) {
            $num_cols = 5;
            $col_width = int(($rule_width - 2) / 5);
        }

        my $grid_w = $num_cols * $col_width;
        my $left_pad = 2;
        if ($rule_width > $grid_w) {
            $left_pad = int(($rule_width - $grid_w) / 2);
            $left_pad = 2 if $left_pad < 2;
        }

        my $max_rows = 12;
        $max_rows = $active_rows - 12 if $active_rows > 26;
        my $grid_rows = $max_rows;
        $grid_rows = 28 if $active_rows >= 40 && $max_rows < 28;
        my $page_items = $num_cols * $grid_rows;

        my $total_pages = 1;
        if (scalar(@files) > 0 && $page_items > 0) {
            my $tot_cnt = scalar(@files);
            $total_pages = int(($tot_cnt + $page_items - 1) / $page_items);
        }
        $cur_page = $total_pages - 1 if $cur_page >= $total_pages;

        my $prompt_txt = "Enter filename to open:";
        if ($mode == MODE_LOAD_PLUGIN) {
            $prompt_txt = "Load Plugin (.so):";
        } elsif ($mode == MODE_SAVE || $mode == MODE_SAVE_BLOCK) {
            $prompt_txt = "Enter filename to save:";
        } elsif ($mode == MODE_INSERT) {
            $prompt_txt = "Enter filename to insert:";
        }
        my $box_col = $left_pad + length($prompt_txt) + 4;
        my $avail_box = $active_cols - ($box_col + 32);
        my $box_width = $avail_box;
        $box_width = 20 if $box_width < 20;
        $box_width = 45 if $box_width > 45;

        my $double_rule = "=" x $rule_width;
        my $single_rule = "-" x $rule_width;

        if ($need_full_render) {
            for (my $r = 1; $r < $active_rows; $r++) {
                SE::HAL::locate($r, 1);
                SE::HAL::putc("~");
                SE::HAL::clear_eol();
            }

            my $page_start = $cur_page * $page_items;
            my $page_files_count = scalar(@files) - $page_start;
            $page_files_count = 0 if $page_files_count < 0;
            $page_files_count = $page_items if $page_files_count > $page_items;

            my $actual_grid_rows = 0;
            if ($page_files_count > 0) {
                $actual_grid_rows = int(
                    ($page_files_count + $num_cols - 1) / $num_cols
                );
            }
            my $file_area_rows = ($page_files_count > 0) ?
                ($actual_grid_rows + 1) : 2;

            my $is_save = ($mode == MODE_SAVE || $mode == MODE_SAVE_BLOCK);
            my $prompt_rows = 3;
            $prompt_rows++ if $total_pages >= 2;
            $prompt_rows++ if $is_save;

            my $body_rows = $file_area_rows + $prompt_rows;
            my $avail_r = $active_rows - (4 + $body_rows);
            $avail_r = 0 if $avail_r < 0;
            my $top_pad = int($avail_r / 2);

            for (my $r = 1; $r <= $top_pad; $r++) {
                SE::HAL::locate($r, 1);
                SE::HAL::putc("~");
                SE::HAL::clear_eol();
            }

            my $cur_r = $top_pad + 1;
            SE::HAL::locate($cur_r, 1);
            SE::HAL::putc("~");
            SE::HAL::puts($double_rule);
            SE::HAL::clear_eol();
            $cur_r++;

            SE::HAL::locate($cur_r, 1);
            SE::HAL::putc("~");
            my $title_full = "$title_prefix (DIRECTORY - $current_dir)";
            my $title = $title_full;
            if (length($title_full) > $rule_width - 4) {
                $title = substr($title_full, 0, $rule_width - 8) . "...)";
            }
            my $title_spaces = 1;
            if ($active_cols > length($title) + 2) {
                $title_spaces = int(($active_cols - length($title)) / 2) - 1;
                $title_spaces = 1 if $title_spaces < 1;
            }
            SE::HAL::puts(" " x $title_spaces);
            SE::HAL::puts($title);
            SE::HAL::clear_eol();
            $cur_r++;

            SE::HAL::locate($cur_r, 1);
            SE::HAL::putc("~");
            SE::HAL::puts($double_rule);
            SE::HAL::clear_eol();
            $cur_r++;

            if ($page_files_count == 0) {
                SE::HAL::locate($cur_r, 1);
                SE::HAL::putc("~");
                SE::HAL::puts(" " x $left_pad);
                SE::HAL::puts("[No files found in directory]");
                SE::HAL::clear_eol();
                $cur_r++;
            } else {
                for (my $gr = 0; $gr < $actual_grid_rows; $gr++) {
                    render_grid_row(
                        $cur_r, $left_pad, $page_start, $page_files_count,
                        $gr, $num_cols, $col_width, \@files, $focus_grid,
                        $grid_sel
                    );
                    $cur_r++;
                }
            }

            SE::HAL::locate($cur_r, 1);
            SE::HAL::putc("~");
            SE::HAL::clear_eol();
            $cur_r++;

            SE::HAL::locate($cur_r, 1);
            SE::HAL::putc("~");
            SE::HAL::puts($single_rule);
            SE::HAL::clear_eol();
            $cur_r++;

            if ($total_pages >= 2) {
                SE::HAL::locate($cur_r, 1);
                SE::HAL::putc("~");
                SE::HAL::puts(" " x $left_pad);
                my $page_str = sprintf(
                    "[Page %d/%d]  <PgUp>/<PgDn>=Page",
                    $cur_page + 1, $total_pages
                );
                SE::HAL::puts($page_str);
                SE::HAL::clear_eol();
                $cur_r++;
            }

            if ($is_save) {
                SE::HAL::locate($cur_r, 1);
                SE::HAL::putc("~");
                SE::HAL::puts(" " x $left_pad);
                my $is_cpm =
                    ($SE::Buffer::file_format == SE::Config::FMT_CPM);
                my $fmt_lbl = $is_cpm ? "CP/M" : "Linux";
                my $guide = "Format: [$fmt_lbl]   [^F]=Toggle Format";
                SE::HAL::puts($guide);
                SE::HAL::clear_eol();
                $cur_r++;
            }

            SE::HAL::locate($cur_r, 1);
            SE::HAL::putc("~");
            SE::HAL::puts(" " x $left_pad);
            if ($focus_grid) {
                SE::HAL::puts(
                    "[ESC]=Cancel [D]=Del [R]=Ren [C]=Copy [N]=NewDir "
                );
                if ($total_pages >= 2) {
                    SE::HAL::puts("<PgUp>/<PgDn>");
                } else {
                    SE::HAL::puts("Enter [path/]");
                }
            } else {
                SE::HAL::puts(
                    "[ESC]=Cancel  " .
                    "Enter [path/][pattern] to list (e.g. src/, *.c, *.txt)"
                );
            }
            SE::HAL::clear_eol();
            $cur_r++;

            $saved_prompt_row = $cur_r;
            $saved_left_pad   = $left_pad;
            $saved_box_width  = $box_width;

            render_browser_prompt(
                $saved_prompt_row, $saved_left_pad, $saved_box_width,
                $mode, $input_buf, $input_pos, $focus_grid
            );

            my $bot_limit = $active_rows;
            for (my $r = $saved_prompt_row + 1; $r < $bot_limit; $r++) {
                SE::HAL::locate($r, 1);
                SE::HAL::putc("~");
                SE::HAL::clear_eol();
            }

            SE::Render::render_status_bar();
            SE::HAL::flush();
            $need_full_render = 0;
        }

        my $k = SE::HAL::wait_key();
        next if $k == 0;

        if ($k == SE::HAL::KEY_ESC) {
            SE::HAL::set_cursor_vis(1);
            $SE::Render::is_splash_screen = $prev_splash;
            return "";
        }

        my $is_save = ($mode == MODE_SAVE || $mode == MODE_SAVE_BLOCK);
        if ($is_save && $k == SE::HAL::KEY_CTRL_F) {
            $SE::Buffer::file_format =
                ($SE::Buffer::file_format == SE::Config::FMT_CPM) ?
                SE::Config::FMT_LINUX : SE::Config::FMT_CPM;
            $need_full_render = 1;
            next;
        }

        if ($k == SE::HAL::KEY_TAB) {
            $focus_grid = $focus_grid ? 0 : 1;
            $need_full_render = 1;
            next;
        }

        if ($focus_grid) {
            if ($k == ord('d') || $k == ord('D') ||
                $k == SE::HAL::KEY_DELETE) {
                my ($nf, $ns, $np) = browser_delete(
                    $current_dir, $filter_spec, \@files, $grid_sel,
                    $cur_page, $page_items
                );
                @files = @$nf;
                $grid_sel = $ns;
                $cur_page = $np;
                $need_full_render = 1;
                next;
            } elsif ($k == ord('r') || $k == ord('R')) {
                my ($nf, $ns, $np) = browser_rename(
                    $current_dir, $filter_spec, \@files, $grid_sel,
                    $cur_page, $page_items
                );
                @files = @$nf;
                $grid_sel = $ns;
                $cur_page = $np;
                $need_full_render = 1;
                next;
            } elsif ($k == ord('c') || $k == ord('C')) {
                my ($nf, $ns, $np) = browser_copy(
                    $current_dir, $filter_spec, \@files, $grid_sel,
                    $cur_page, $page_items
                );
                @files = @$nf;
                $grid_sel = $ns;
                $cur_page = $np;
                $need_full_render = 1;
                next;
            } elsif ($k == ord('n') || $k == ord('N')) {
                my ($nf, $ns, $np) = browser_new_dir(
                    $current_dir, $filter_spec, \@files, $grid_sel,
                    $cur_page, $page_items
                );
                @files = @$nf;
                $grid_sel = $ns;
                $cur_page = $np;
                $need_full_render = 1;
                next;
            } elsif ($k == SE::HAL::KEY_UP || $k == ord('k')) {
                if ($grid_sel >= $num_cols) {
                    $grid_sel -= $num_cols;
                } elsif ($cur_page > 0) {
                    $cur_page--;
                    $grid_sel = ($cur_page * $page_items);
                }
                $cur_page = int($grid_sel / $page_items) if $page_items > 0;
                $need_full_render = 1;
                next;
            } elsif ($k == SE::HAL::KEY_DOWN || $k == ord('j')) {
                if ($grid_sel + $num_cols < scalar(@files)) {
                    $grid_sel += $num_cols;
                } elsif ($cur_page < $total_pages - 1) {
                    $cur_page++;
                    $grid_sel = ($cur_page * $page_items);
                }
                $cur_page = int($grid_sel / $page_items) if $page_items > 0;
                $need_full_render = 1;
                next;
            } elsif ($k == SE::HAL::KEY_LEFT || $k == ord('h')) {
                $grid_sel-- if $grid_sel > 0;
                $cur_page = int($grid_sel / $page_items) if $page_items > 0;
                $need_full_render = 1;
                next;
            } elsif ($k == SE::HAL::KEY_RIGHT || $k == ord('l')) {
                $grid_sel++ if $grid_sel < scalar(@files) - 1;
                $cur_page = int($grid_sel / $page_items) if $page_items > 0;
                $need_full_render = 1;
                next;
            } elsif ($k == SE::HAL::KEY_PGUP || $k == SE::HAL::KEY_CTRL_U) {
                if ($cur_page > 0) {
                    $cur_page--;
                    $grid_sel = $cur_page * $page_items;
                }
                $need_full_render = 1;
                next;
            } elsif ($k == SE::HAL::KEY_PGDN || $k == SE::HAL::KEY_CTRL_V) {
                if ($cur_page < $total_pages - 1) {
                    $cur_page++;
                    $grid_sel = $cur_page * $page_items;
                }
                $need_full_render = 1;
                next;
            } elsif ($k == SE::HAL::KEY_ENTER) {
                if ($grid_sel < scalar(@files)) {
                    my $selected = $files[$grid_sel];
                    if (substr($selected, -1) eq "/") {
                        # Directory navigation
                        my $new_dir = $selected;
                        $new_dir = substr($new_dir, 0, length($new_dir) - 1)
                            unless $new_dir eq "../";
                        chdir($new_dir);
                        $current_dir = eval { getcwd() } // ".";
                        my $f_spec = $filter_spec;
                        @files = scan_filtered_files($current_dir, $f_spec);
                        $grid_sel = 0;
                        $cur_page = 0;
                        $input_buf = "";
                        $input_pos = 0;
                        $need_full_render = 1;
                        next;
                    } else {
                        if ($mode == MODE_OPEN || $mode == MODE_INSERT ||
                            $mode == MODE_LOAD_PLUGIN) {
                            if (! -e $selected) {
                                SE::Modal::file_not_found($selected);
                                $need_full_render = 1;
                                next;
                            }
                        } elsif ($is_save && -e $selected) {
                            my $cres = SE::Modal::confirm_overwrite();
                            if ($cres != SE::Modal::MODAL_RES_YES) {
                                $need_full_render = 1;
                                next;
                            }
                        }
                        SE::HAL::set_cursor_vis(1);
                        $SE::Render::is_splash_screen = $prev_splash;
                        return $selected;
                    }
                }
            }
        } else {
            # Focus is in text input box
            if ($k == SE::HAL::KEY_ENTER) {
                if (length($input_buf) == 0) {
                    # Empty input
                } elsif (substr($input_buf, -1) eq "/" || -d $input_buf) {
                    chdir($input_buf);
                    $current_dir = eval { getcwd() } // ".";
                    @files = scan_filtered_files($current_dir, $filter_spec);
                    $grid_sel = 0;
                    $cur_page = 0;
                    $input_buf = "";
                    $input_pos = 0;
                    $need_full_render = 1;
                    next;
                } elsif ($input_buf =~ /[\*\?]/) {
                    $filter_spec = $input_buf;
                    @files = scan_filtered_files($current_dir, $filter_spec);
                    $grid_sel = 0;
                    $cur_page = 0;
                    $need_full_render = 1;
                    next;
                } else {
                    if ($mode == MODE_OPEN || $mode == MODE_INSERT ||
                        $mode == MODE_LOAD_PLUGIN) {
                        my $check_name = $input_buf;
                        if ($check_name =~ /^(.*?):(\d+)$/) {
                            $check_name = $1;
                        }
                        if ($check_name =~ /^[A-Za-z]:(.*)$/ &&
                            !-e $check_name) {
                            $check_name = $1;
                        }
                        if (! -e $check_name) {
                            SE::Modal::file_not_found($input_buf);
                            $need_full_render = 1;
                            next;
                        }
                    } elsif ($is_save && -e $input_buf) {
                        my $cres = SE::Modal::confirm_overwrite();
                        if ($cres != SE::Modal::MODAL_RES_YES) {
                            $need_full_render = 1;
                            next;
                        }
                    }
                    SE::HAL::set_cursor_vis(1);
                    $SE::Render::is_splash_screen = $prev_splash;
                    return $input_buf;
                }
            } elsif ($k == SE::HAL::KEY_BACKSPACE || $k == 8 || $k == 127) {
                if ($input_pos > 0) {
                    substr($input_buf, $input_pos - 1, 1, "");
                    $input_pos--;
                    render_browser_prompt(
                        $saved_prompt_row, $saved_left_pad, $saved_box_width,
                        $mode, $input_buf, $input_pos, $focus_grid
                    );
                }
            } elsif ($k == SE::HAL::KEY_DELETE || $k == SE::HAL::KEY_CTRL_D) {
                if ($input_pos < length($input_buf)) {
                    substr($input_buf, $input_pos, 1, "");
                    render_browser_prompt(
                        $saved_prompt_row, $saved_left_pad, $saved_box_width,
                        $mode, $input_buf, $input_pos, $focus_grid
                    );
                }
            } elsif ($k == SE::HAL::KEY_LEFT) {
                if ($input_pos > 0) {
                    $input_pos--;
                    render_browser_prompt(
                        $saved_prompt_row, $saved_left_pad, $saved_box_width,
                        $mode, $input_buf, $input_pos, $focus_grid
                    );
                }
            } elsif ($k == SE::HAL::KEY_RIGHT) {
                if ($input_pos < length($input_buf)) {
                    $input_pos++;
                    render_browser_prompt(
                        $saved_prompt_row, $saved_left_pad, $saved_box_width,
                        $mode, $input_buf, $input_pos, $focus_grid
                    );
                }
            } elsif ($k == SE::HAL::KEY_HOME || $k == SE::HAL::KEY_CTRL_A) {
                $input_pos = 0;
                render_browser_prompt(
                    $saved_prompt_row, $saved_left_pad, $saved_box_width,
                    $mode, $input_buf, $input_pos, $focus_grid
                );
            } elsif ($k == SE::HAL::KEY_END || $k == SE::HAL::KEY_CTRL_E) {
                $input_pos = length($input_buf);
                render_browser_prompt(
                    $saved_prompt_row, $saved_left_pad, $saved_box_width,
                    $mode, $input_buf, $input_pos, $focus_grid
                );
            } elsif ($k >= 32 && $k <= 126) {
                substr($input_buf, $input_pos, 0, chr($k));
                $input_pos++;
                render_browser_prompt(
                    $saved_prompt_row, $saved_left_pad, $saved_box_width,
                    $mode, $input_buf, $input_pos, $focus_grid
                );
            }
        }
    }
}

sub open_dialog {
    return run_browser_dialog(MODE_OPEN, "");
}

sub save_dialog {
    my ($prefill) = @_;
    my $def = (defined $prefill && length($prefill)) ? $prefill :
              $SE::Buffer::current_filename;
    return run_browser_dialog(MODE_SAVE, $def);
}

sub insert_dialog {
    return run_browser_dialog(MODE_INSERT, "");
}

sub save_block_dialog {
    return run_browser_dialog(MODE_SAVE_BLOCK, "");
}

sub load_plugin_dialog {
    return run_browser_dialog(MODE_LOAD_PLUGIN, "");
}

1;
