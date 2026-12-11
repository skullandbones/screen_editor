# ports/perl/lib/SE/Plugin.pm - Dynamic Plugin Subsystem & Manager UI
# Adheres strictly to se_plugin_abi.h, docs/UI_UX_DESIGN.md and lines <= 80.
package SE::Plugin;

use strict;
use warnings;
use DynaLoader;
use FindBin;
use SE::HAL;
use SE::Buffer;
use SE::Modal;
use SE::Block;
use SE::Browser;

use constant {
    SE_PLUGIN_MAGIC       => 0x4C504553,
    SE_PLUGIN_ABI_VERSION => 0x0117,

    SE_CAP_DOC_MUTATE     => 0x0004,
    SE_CAP_MODAL_UI       => 0x0008,
    SE_CAP_HAS_ABOUT      => 0x0010,
    SE_CAP_HAS_CONFIG     => 0x0020,
    SE_CAP_HAS_VFS        => 0x0100,

    SE_PLUGIN_OK          => 0,
    SE_PLUGIN_LINE_MOD    => 1,
    SE_PLUGIN_DOC_MOD     => 2,
    SE_PLUGIN_ERR         => -1,

    PLUGIN_MAX_SLOTS      => 16,
};

our @slots = ();
our $bridge_loaded = 0;
our $initialized = 0;
our $search_path = "plugins:./plugins:.";
our $auto_probe = 0;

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
    return SE_PLUGIN_DOC_MOD;
}

# --- C Host Callbacks bridging into Perl Editor state ---

sub cb_fetch_line {
    my ($row) = @_;
    return undef unless defined $row;
    return undef if $row >= scalar(@SE::Buffer::lines);
    return $SE::Buffer::lines[$row] // "";
}

sub cb_store_line {
    my ($row, $src) = @_;
    return -1 unless defined $row;
    return -1 if $row >= scalar(@SE::Buffer::lines);
    $SE::Buffer::lines[$row] = $src // "";
    $SE::Buffer::file_modified = 1;
    return 0;
}

sub cb_insert_line {
    my ($row, $src) = @_;
    return -1 unless defined $row;
    return -1 if $row > scalar(@SE::Buffer::lines);
    splice(@SE::Buffer::lines, $row, 0, $src // "");
    $SE::Buffer::file_modified = 1;
    return 0;
}

sub cb_delete_line {
    my ($row) = @_;
    return -1 unless defined $row;
    return -1 if $row >= scalar(@SE::Buffer::lines);
    splice(@SE::Buffer::lines, $row, 1);
    if (scalar(@SE::Buffer::lines) == 0) {
        push @SE::Buffer::lines, "";
    }
    $SE::Buffer::file_modified = 1;
    return 0;
}

sub cb_clear_doc {
    @SE::Buffer::lines = ("");
    $SE::Buffer::cur_row = 0;
    $SE::Buffer::cur_col = 0;
    $SE::Buffer::target_col = 0;
    $SE::Buffer::file_modified = 0;
}

sub cb_get_total_lines {
    my $tot = scalar(@SE::Buffer::lines);
    return ($tot < 1) ? 1 : (($tot > 65535) ? 65535 : $tot);
}

sub cb_get_cursor {
    return ($SE::Buffer::cur_row, $SE::Buffer::cur_col);
}

sub cb_set_cursor {
    my ($r, $c) = @_;
    my $tot = scalar(@SE::Buffer::lines);
    $r = 0 if $r < 0;
    $r = $tot - 1 if $r >= $tot;
    $c = 0 if $c < 0;
    $SE::Buffer::cur_row = $r;
    $SE::Buffer::cur_col = $c;
    $SE::Buffer::target_col = $c;
}

sub cb_get_geometry {
    return ($SE::HAL::active_rows, $SE::HAL::active_cols);
}

sub cb_get_key {
    my $k = SE::HAL::get_key(0.0);
    return -1 if !defined $k || $k == -1;
    if ($k == SE::HAL::KEY_UP) {
        return 256;
    } elsif ($k == SE::HAL::KEY_DOWN) {
        return 257;
    } elsif ($k == SE::HAL::KEY_LEFT) {
        return 258;
    } elsif ($k == SE::HAL::KEY_RIGHT) {
        return 259;
    } elsif ($k == SE::HAL::KEY_HOME) {
        return 260;
    } elsif ($k == SE::HAL::KEY_END) {
        return 261;
    } elsif ($k == SE::HAL::KEY_PGUP) {
        return 262;
    } elsif ($k == SE::HAL::KEY_PGDN) {
        return 263;
    } elsif ($k == SE::HAL::KEY_INSERT) {
        return 264;
    } elsif ($k == SE::HAL::KEY_DELETE) {
        return 127;
    } elsif ($k == SE::HAL::KEY_CTRL_HOME) {
        return 20; # KEY_CTRL_T
    } elsif ($k == SE::HAL::KEY_CTRL_END) {
        return 7;  # KEY_CTRL_G
    } elsif ($k == SE::HAL::KEY_ENTER) {
        return 13;
    }
    return $k;
}

sub cb_check_key {
    return (defined $SE::HAL::io_select &&
            $SE::HAL::io_select->can_read(0)) ? 1 : 0;
}

sub cb_set_status_msg {
    my ($msg) = @_;
    $SE::Editor::status_msg = $msg // "";
}

sub cb_redraw_screen {
    SE::Render::render_all_lines();
    SE::HAL::flush();
}

sub cb_render_status_bar {
    SE::Render::render_status_bar();
    SE::HAL::flush();
}

sub cb_modal_alert {
    my ($title, $msg1, $msg2) = @_;
    SE::Modal::alert($title // "", $msg1 // "", $msg2 // "");
}

sub cb_modal_confirm {
    my ($title, $msg, $btn1, $btn2) = @_;
    my $res = SE::Modal::confirm($title // "", $msg // "", "");
    return ($res == SE::Modal::MODAL_RES_YES) ? 1 : 0;
}

sub cb_get_block_bounds {
    if ($SE::Block::block_mode != $SE::Block::BLOCK_MODE_OFF) {
        SE::Block::normalize_bounds();
        return (
            $SE::Block::norm_start_row,
            $SE::Block::norm_start_col,
            $SE::Block::norm_end_row,
            $SE::Block::norm_end_col
        );
    }
    return ();
}

sub cb_get_doc_filename {
    return $SE::Buffer::current_filename // "";
}

sub cb_save_file_dialog {
    my ($prefill, $max_len) = @_;
    require SE::Browser;
    my $fn = SE::Browser::save_dialog($prefill);
    return $fn // "";
}

# --- C Bridge Initialization & Shared Object Loader ---

sub load_bridge {
    return 1 if $bridge_loaded;
    my @candidates = (
        "$FindBin::Bin/ports/perl/lib/se_plugin_bridge.so",
        "$FindBin::Bin/../lib/se_plugin_bridge.so",
        "$FindBin::Bin/lib/se_plugin_bridge.so",
        "ports/perl/lib/se_plugin_bridge.so",
        "./se_plugin_bridge.so",
    );
    my $so_path;
    for my $p (@candidates) {
        if (-f $p) {
            $so_path = $p;
            last;
        }
    }
    return 0 unless defined $so_path;

    my $libref = DynaLoader::dl_load_file($so_path, 0);
    return 0 unless $libref;
    my $symref = DynaLoader::dl_find_symbol($libref, "boot_SE__PluginBridge");
    return 0 unless $symref;
    my $boot = DynaLoader::dl_install_xsub(
        "SE::PluginBridge::bootstrap", $symref, $so_path
    );
    &$boot();
    SE::PluginBridge::init();
    $bridge_loaded = 1;
    return 1;
}

sub init {
    return if $initialized;
    @slots = ();
    for (my $i = 0; $i < PLUGIN_MAX_SLOTS; $i++) {
        push @slots, {
            slot_id      => $i,
            active       => 0,
            is_builtin   => 0,
            name         => "--------",
            description  => "",
            capabilities => 0,
            so_path      => "",
            builtin_exec => undef,
        };
    }

    # Slot 0: Empty by default (loaded dynamically from wordcnt.so)
    $slots[0] = {
        slot_id      => 0,
        active       => 0,
        is_builtin   => 0,
        name         => "",
        description  => "",
        capabilities => 0,
        so_path      => "",
        builtin_exec => undef,
    };

    # Slot 1: Empty by default (loaded dynamically from rot13.so)
    $slots[1] = {
        slot_id      => 1,
        active       => 0,
        is_builtin   => 0,
        name         => "",
        description  => "",
        capabilities => 0,
        so_path      => "",
        builtin_exec => undef,
    };

    # Slot 2: Empty by default (loaded dynamically from beautify.so)
    $slots[2] = {
        slot_id      => 2,
        active       => 0,
        is_builtin   => 0,
        name         => "",
        description  => "",
        capabilities => 0,
        so_path      => "",
        builtin_exec => undef,
    };

    load_bridge();
    autoload_plugins();
    $initialized = 1;
}

sub cleanup {
    if ($bridge_loaded) {
        SE::PluginBridge::cleanup();
    }
}

sub load_so_into_slot {
    my ($slot_id, $so_path) = @_;
    return 0 unless defined $slot_id && $slot_id >= 0 &&
        $slot_id < PLUGIN_MAX_SLOTS;
    return 0 unless defined $so_path && -f $so_path;
    return 0 unless load_bridge();

    my @res = SE::PluginBridge::load_so($slot_id, $so_path);
    return 0 unless scalar(@res) >= 4 && $res[0];

    my ($ok, $raw_name, $raw_desc, $caps, $raw_ver) = @res;
    my $name = $raw_name;
    $name =~ s/\x00.*$//;
    my $desc = $raw_desc;
    $desc =~ s/\x00.*$//;
    my $ver = (defined $raw_ver && length($raw_ver) > 0) ? $raw_ver : "--";

    $slots[$slot_id] = {
        slot_id      => $slot_id,
        active       => 1,
        is_builtin   => 0,
        name         => $name,
        version      => $ver,
        description  => $desc,
        capabilities => $caps,
        file_size    => (-s $so_path // 0),
        so_path      => $so_path,
        builtin_exec => undef,
    };
    return 1;
}

sub unload_slot {
    my ($slot_id) = @_;
    return unless defined $slot_id && $slot_id >= 0 &&
        $slot_id < PLUGIN_MAX_SLOTS;
    if ($bridge_loaded) {
        SE::PluginBridge::unload_so($slot_id);
    }
    $slots[$slot_id] = {
        slot_id      => $slot_id,
        active       => 0,
        is_builtin   => 0,
        name         => "--------",
        description  => "",
        capabilities => 0,
        so_path      => "",
        builtin_exec => undef,
    };
}

sub resolve_so_path {
    my ($name) = @_;
    return "" unless defined $name && length($name) > 0;

    if ($name =~ /\//) {
        return $name if -f $name;
        return "";
    }

    my $base = $name;
    $base =~ s/\.[^.]+$//;
    my $base_lower = lc($base);

    my @dirs = split(/:/, $search_path);
    for my $d (@dirs) {
        $d =~ s/^\s+//;
        $d =~ s/\s+$//;
        next if $d eq "";
        if ($name =~ /\.so$/i) {
            my $p = "$d/$name";
            return $p if -f $p;
        }
        my $p = "$d/$base_lower.so";
        return $p if -f $p;
    }
    return "";
}

sub save_plugin_cfg {
    my $cfg_path = "plugins/PLUGIN.CFG";
    $cfg_path = "PLUGIN.CFG" unless -d "plugins";

    my $fh;
    if (!open($fh, ">", $cfg_path)) {
        if (!open($fh, ">", "PLUGIN.CFG")) {
            return 0;
        }
    }

    print $fh "# Linux Screen Editor (SE) Plugin Configuration\n";
    print $fh "SEARCH_PATH=$search_path\n";
    my $pb = $auto_probe ? 1 : 0;
    print $fh "AUTO_PROBE=$pb\n\n";

    for (my $i = 0; $i < PLUGIN_MAX_SLOTS; $i++) {
        my $slot = $slots[$i];
        if ($slot->{active} && defined $slot->{so_path} &&
            $slot->{so_path} ne "") {
            my $fname = $slot->{so_path};
            $fname =~ s{^.*/}{};
            print $fh "SLOT$i=$fname\n";
        } else {
            print $fh "SLOT$i=\n";
        }
    }
    close($fh);
    return 1;
}

sub autoload_plugins {
    my @cfg_paths = (
        "plugins/PLUGIN.CFG",
        "PLUGIN.CFG",
        "$FindBin::Bin/plugins/PLUGIN.CFG",
        "$FindBin::Bin/../plugins/PLUGIN.CFG",
    );

    my $found_cfg = 0;
    for my $cfg (@cfg_paths) {
        if (-f $cfg && open(my $fh, "<", $cfg)) {
            $found_cfg = 1;
            while (my $line = <$fh>) {
                $line =~ s/^\s+//;
                $line =~ s/\s+$//;
                next if $line eq "" || $line =~ /^[#;]/;
                if ($line =~ /^SEARCH_PATH=(.*)$/i) {
                    my $sp = $1;
                    $sp =~ s/^\s+//;
                    $sp =~ s/\s+$//;
                    if ($sp eq "default" || $sp eq "") {
                        $search_path = "plugins:./plugins:.";
                    } else {
                        $search_path = $sp;
                    }
                    next;
                }
                if ($line =~ /^AUTO_PROBE=(.*)$/i) {
                    my $v = $1;
                    $v =~ s/^\s+//;
                    $v =~ s/\s+$//;
                    $auto_probe = ($v eq "1" || lc($v) eq "y") ? 1 : 0;
                    next;
                }
                if ($line =~ /^SLOT(\d{1,2})=(.*)$/i) {
                    my $slot_id = int($1);
                    my $target = $2;
                    $target =~ s/,.*$//;
                    $target =~ s/^\s+//;
                    $target =~ s/\s+$//;
                    if ($target ne "" && $slot_id >= 0 &&
                        $slot_id < PLUGIN_MAX_SLOTS) {
                        my $resolved = resolve_so_path($target);
                        if ($resolved ne "") {
                            load_so_into_slot($slot_id, $resolved);
                        }
                    }
                }
            }
            close($fh);
            last;
        }
    }

    return unless $found_cfg;

    if ($auto_probe) {
        if (!$slots[0]->{active}) {
            my $p = resolve_so_path("wordcnt.so");
            load_so_into_slot(0, $p) if $p ne "";
        }
        if (!$slots[1]->{active}) {
            my $p = resolve_so_path("rot13.so");
            load_so_into_slot(1, $p) if $p ne "";
        }
        if (!$slots[2]->{active}) {
            my $p = resolve_so_path("beautify.so");
            load_so_into_slot(2, $p) if $p ne "";
        }
        if (!$slots[3]->{active}) {
            my $p = resolve_so_path("markdown.so");
            load_so_into_slot(3, $p) if $p ne "";
        }
    }
}

sub exec_slot {
    my ($slot_id, $action) = @_;
    $action //= 0;
    return SE_PLUGIN_ERR unless defined $slot_id && $slot_id >= 0 &&
        $slot_id < PLUGIN_MAX_SLOTS;

    my $slot = $slots[$slot_id];
    return SE_PLUGIN_ERR unless $slot && $slot->{active};

    if ($slot->{is_builtin}) {
        if ($action == 0 && defined $slot->{builtin_exec}) {
            return $slot->{builtin_exec}->();
        } elsif ($action == 1) {
            SE::Modal::alert(
                "About " . $slot->{name},
                $slot->{description},
                "Builtin Native Subsystem Plugin"
            );
            return SE_PLUGIN_OK;
        }
        return SE_PLUGIN_OK;
    }

    return SE_PLUGIN_ERR unless $bridge_loaded;

    my $r = $SE::Buffer::cur_row;
    my $line = $SE::Buffer::lines[$r] // "";
    my $col = $SE::Buffer::cur_col;
    my $mod = $SE::Buffer::file_modified ? 1 : 0;
    SE::PluginBridge::sync_active_line($line, $r, $col, $mod);
    SE::HAL::flush();

    my $res = SE::PluginBridge::exec_so($slot_id, $action);
    if (SE::PluginBridge::get_active_line_modified()) {
        $SE::Buffer::file_modified = 1;
    }
    return $res;
}

sub show_palette {
    init() unless $initialized;
    my @active = ();
    for (my $i = 0; $i < PLUGIN_MAX_SLOTS; $i++) {
        push @active, $slots[$i] if $slots[$i]->{active};
    }

    if (!@active) {
        SE::Modal::alert(
            "Plugin Palette",
            "No plugins are currently loaded.",
            "Use Ctrl+Z to load dynamic plugins."
        );
        return;
    }

    my $width = 50;
    my $num_items = scalar(@active);
    my $max_vis = ($SE::HAL::active_rows >= 32) ? PLUGIN_MAX_SLOTS : 8;
    my $vis_rows = ($num_items > $max_vis) ? $max_vis : $num_items;
    my $height = $vis_rows + 6;
    my $top = ($SE::HAL::active_rows > $height) ?
        int(($SE::HAL::active_rows - $height) / 2) + 1 : 1;
    my $left = ($SE::HAL::active_cols > $width) ?
        int(($SE::HAL::active_cols - $width) / 2) + 1 : 1;

    my $selected = 0;
    my $scroll_top = 0;
    SE::HAL::set_cursor_vis(0);
    my $title = "        Plugins for Editor (Run Plugin)         ";
    my $footer = " [Up]   [Down]=Select  [Enter]=Exec  [ESC]=Exit ";

    while (1) {
        if ($selected < $scroll_top) {
            $scroll_top = $selected;
        } elsif ($selected >= $scroll_top + $vis_rows) {
            $scroll_top = $selected - $vis_rows + 1;
        }

        SE::Modal::draw_frame($top, $left, $width, $height, $title);

        for (my $row = 0; $row < $vis_rows; $row++) {
            my $idx = $scroll_top + $row;
            my $slot = $active[$idx];
            my $marker = ($idx == $selected) ? ">" : " ";
            my $entry = sprintf(
                "%s[%02d] %-12.12s%-30.30s",
                $marker, $slot->{slot_id}, $slot->{name}, $slot->{description}
            );
            SE::Modal::draw_row_left($top + 3 + $row, $left, $width, $entry);
        }

        SE::Modal::draw_horiz_border($top + 3 + $vis_rows, $left, $width);
        SE::Modal::draw_row_centered(
            $top + 4 + $vis_rows, $left, $width, $footer
        );
        SE::Modal::draw_horiz_border($top + 5 + $vis_rows, $left, $width);
        SE::HAL::flush();

        my $k = SE::HAL::wait_key();
        if ($k == SE::HAL::KEY_ESC || $k == SE::HAL::KEY_CTRL_P ||
            $k == ord('q') || $k == ord('Q')) {
            if (!$SE::Render::is_splash_screen) {
                SE::HAL::set_cursor_vis(1);
                SE::Render::render_all_lines();
            }
            return;
        } elsif ($k == SE::HAL::KEY_UP) {
            $selected = ($selected > 0) ? $selected - 1 : $num_items - 1;
        } elsif ($k == SE::HAL::KEY_DOWN || $k == 9) {
            $selected = ($selected + 1) % $num_items;
        } elsif ($k >= ord('0') && $k <= ord('9')) {
            my $target_slot = $k - ord('0');
            for (my $i = 0; $i < $num_items; $i++) {
                if ($active[$i]->{slot_id} == $target_slot) {
                    $selected = $i;
                    my $slot_to_exec = $active[$selected]->{slot_id};
                    while (SE::HAL::check_key()) {
                        my $dk = SE::HAL::get_key(0.0);
                        if (defined $dk && $dk != 13 && $dk != 10 &&
                            $dk != SE::HAL::KEY_ENTER && $dk > 0) {
                            last;
                        }
                    }
                    if (!$SE::Render::is_splash_screen) {
                        SE::HAL::set_cursor_vis(1);
                    }
                    my $res = exec_slot($slot_to_exec, 0);
                    if ($res == 17 || $res == SE::HAL::KEY_CTRL_Q) {
                        if (SE::Modal::confirm_save_changes() !=
                            SE::Modal::MODAL_RES_CANCEL) {
                            $SE::Render::exit_flag = 1;
                            return;
                        }
                    }
                    SE::HAL::clear_screen();
                    if (!$SE::Render::is_splash_screen) {
                        SE::HAL::set_cursor_vis(1);
                        SE::Render::render_all_lines();
                    }
                    return;
                }
            }
        } elsif ($k == SE::HAL::KEY_ENTER || $k == 10 || $k == 13) {
            my $slot_to_exec = $active[$selected]->{slot_id};
            while (SE::HAL::check_key()) {
                my $dk = SE::HAL::get_key(0.0);
                if (defined $dk && $dk != 13 && $dk != 10 &&
                    $dk != SE::HAL::KEY_ENTER && $dk > 0) {
                    last;
                }
            }
            if (!$SE::Render::is_splash_screen) {
                SE::HAL::set_cursor_vis(1);
            }
            my $res = exec_slot($slot_to_exec, 0);
            if ($res == 17 || $res == SE::HAL::KEY_CTRL_Q) {
                if (SE::Modal::confirm_save_changes() !=
                    SE::Modal::MODAL_RES_CANCEL) {
                    $SE::Render::exit_flag = 1;
                    return;
                }
            }
            SE::HAL::clear_screen();
            if (!$SE::Render::is_splash_screen) {
                SE::HAL::set_cursor_vis(1);
                SE::Render::render_all_lines();
            }
            return;
        }
    }
}

sub manager_ui {
    init() unless $initialized;
    my $prev_splash = $SE::Render::is_splash_screen;
    $SE::Render::is_splash_screen = 1;
    my $selected = 0;
    my $scroll_top = 0;
    SE::HAL::set_cursor_vis(0);

    while (1) {
        my $vis_rows = ($SE::HAL::active_rows >= 32) ? PLUGIN_MAX_SLOTS : 8;
        if ($vis_rows >= PLUGIN_MAX_SLOTS) {
            $scroll_top = 0;
        } elsif ($selected < $scroll_top) {
            $scroll_top = $selected;
        } elsif ($selected >= $scroll_top + $vis_rows) {
            $scroll_top = $selected - $vis_rows + 1;
        }

        my $active_count = 0;
        for (my $i = 0; $i < PLUGIN_MAX_SLOTS; $i++) {
            $active_count++ if $slots[$i]->{active};
        }

        my $sp_disp = substr($search_path, 0, 32);

        my @lines;
        $lines[0] = "              SE - Plugin Manager " .
            "(64-Bit Dynamic Shared Objects)";
        $lines[1] = "";
        $lines[2] = sprintf(
            "   Search: [%-32.32s]               Loaded: [%d/16]",
            $sp_disp, $active_count
        );
        $lines[3] = "";
        $lines[4] = "  Slot  Plugin Name  Ver    Type Size    Exec Mode  " .
            "Capabilities  Status  ";
        $lines[5] = "  -----+------------+------+----+-------+----------+" .
            "-------------+--------";

        for (my $row = 0; $row < $vis_rows; $row++) {
            my $i = $scroll_top + $row;
            my $slot = $slots[$i];
            my $marker = ($i == $selected) ? ">" : " ";

            if ($slot->{active}) {
                my $name_str = $slot->{name} // "";
                my $ver_str = $slot->{version} // "--";
                my $type_str = $slot->{is_builtin} ? "BLTN" : "SO";
                my $mode_str = $slot->{is_builtin} ?
                    "BUILTIN" : "SHARED LIB";
                my $fsize = $slot->{file_size} // 0;
                my $size_str = ($fsize > 0) ? "${fsize}B" : "--";
                my $caps = $slot->{capabilities} // 0;
                my $cap_str = "Standard";
                if (($caps & 0x0004) && ($caps & 0x0008)) {
                    $cap_str = "Doc, Modal";
                } elsif ($caps & 0x0004) {
                    $cap_str = "Doc Mutate";
                } elsif ($caps & 0x0008) {
                    $cap_str = "Modal UI";
                } elsif ($caps & 0x0001) {
                    $cap_str = "Filter";
                } elsif ($caps & 0x0002) {
                    $cap_str = "Read Only";
                }

                $lines[6 + $row] = sprintf(
                    "  %s[%02d] %-12.12s %-6.6s %-4.4s %-7.7s %-10.10s " .
                    "%-13.13s [Ready] ",
                    $marker, $i, $name_str, $ver_str, $type_str, $size_str,
                    $mode_str, $cap_str
                );
            } else {
                $lines[6 + $row] = sprintf(
                    "  %s[%02d] %-12.12s %-6.6s %-4.4s %-7.7s %-10.10s " .
                    "%-13.13s [Free]  ",
                    $marker, $i, "(empty slot)", "--", "--", "--", "--", "--"
                );
            }
        }

        $lines[6 + $vis_rows] = "";
        $lines[7 + $vis_rows] = " [Up/Dn]=Sel   [L]=Load   [U]=Unload   " .
            "[P]=Path   [S]=Save Config   [Q]=Exit";

        SE::Render::render_centered_text_block(\@lines, 75);
        SE::HAL::flush();

        my $k = SE::HAL::wait_key();
        if ($k == SE::HAL::KEY_ESC || $k == ord('q') || $k == ord('Q')) {
            last;
        } elsif ($k == SE::HAL::KEY_UP) {
            $selected = ($selected > 0) ?
                $selected - 1 : (PLUGIN_MAX_SLOTS - 1);
        } elsif ($k == SE::HAL::KEY_DOWN || $k == 9) {
            $selected = ($selected + 1) % PLUGIN_MAX_SLOTS;
        } elsif ($k >= ord('0') && $k <= ord('9')) {
            $selected = $k - ord('0');
        } elsif ($k == ord('p') || $k == ord('P')) {
            my $sp = SE::Modal::prompt_text(
                "Plugin Search Path", "Path (colon-separated):",
                $search_path, 128
            );
            if (defined $sp && $sp =~ /\S/) {
                $sp =~ s/^\s+//;
                $sp =~ s/\s+$//;
                $search_path = $sp;
            }
        } elsif ($k == ord('s') || $k == ord('S')) {
            if (save_plugin_cfg()) {
                SE::Modal::alert(
                    "Save Plugin Configuration",
                    "[Saved to PLUGIN.CFG]",
                    "Press any key to continue"
                );
            } else {
                SE::Modal::alert(
                    "Save Failed",
                    "Could not write to PLUGIN.CFG",
                    "Press any key to continue"
                );
            }
        } elsif ($k == ord('u') || $k == ord('U')) {
            unload_slot($selected);
        } elsif ($k == ord('l') || $k == ord('L')) {
            my $path = SE::Browser::load_plugin_dialog();
            if (defined $path && $path =~ /\S/) {
                $path =~ s/^\s+//;
                $path =~ s/\s+$//;
                my $resolved = resolve_so_path($path);
                my $target = ($resolved ne "") ? $resolved : $path;
                if (!load_so_into_slot($selected, $target)) {
                    SE::Modal::alert(
                        "Load Failed",
                        "Could not load shared object.",
                        $path
                    );
                }
            }
        } elsif ($k == ord('a') || $k == ord('A')) {
            if ($slots[$selected]->{active}) {
                exec_slot($selected, 1);
            }
        } elsif ($k == SE::HAL::KEY_ENTER || $k == 10 || $k == 13) {
            if ($slots[$selected]->{active}) {
                if (!$prev_splash) {
                    SE::HAL::set_cursor_vis(1);
                    SE::HAL::clear_screen();
                    SE::Render::render_all_lines();
                }
                my $res = exec_slot($selected, 0);
                if ($res == 17 || $res == SE::HAL::KEY_CTRL_Q) {
                    $SE::Render::exit_flag = 1;
                }
                last;
            } else {
                my $path = SE::Browser::load_plugin_dialog();
                if (defined $path && $path =~ /\S/) {
                    $path =~ s/^\s+//;
                    $path =~ s/\s+$//;
                    my $resolved = resolve_so_path($path);
                    my $target = ($resolved ne "") ? $resolved : $path;
                    if (!load_so_into_slot($selected, $target)) {
                        SE::Modal::alert(
                            "Load Failed",
                            "Could not load shared object.",
                            $path
                        );
                    }
                }
            }
        }
    }

    $SE::Render::is_splash_screen = $prev_splash;
    SE::HAL::clear_screen();
    if (!$prev_splash) {
        SE::HAL::set_cursor_vis(1);
        SE::Render::render_all_lines();
    }
}

1;
