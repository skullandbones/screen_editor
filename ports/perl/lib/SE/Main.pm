# ports/perl/lib/SE/Main.pm - Command-line Interface & Application Entry
# Strictly adheres to docs/UI_UX_DESIGN.md and line width <= 80.
package SE::Main;

use strict;
use warnings;
use SE::HAL;
use SE::Config;
use SE::Buffer;
use SE::Plugin;
use SE::Editor;
use SE::Render;

sub print_help {
    print STDOUT "SE - Screen Editor (v1.4.0)\n";
    print STDOUT "Linux Native Profile (Perl 5)\n\n";
    print STDOUT "Usage: se-pl [options] [filename]\n\n";
    print STDOUT "Options:\n";
    print STDOUT "  -h, --help     Show this help message and exit\n";
    print STDOUT "  -v, --version  Show version information and exit\n\n";
    print STDOUT "Keybindings:\n";
    print STDOUT "  Ctrl+O         Open file screen\n";
    print STDOUT "  Ctrl+S         Save current file\n";
    print STDOUT "  Ctrl+Q         Quit editor\n";
    print STDOUT "  Ctrl+K         Help / Editor keybindings\n";
}

sub print_version {
    print STDOUT "SE - Screen Editor v1.4.0 (2026-12-05) (Perl)\n";
}

sub run {
    my (@args) = @_;

    my $target_file = undef;
    my $target_line = undef;
    my $i = 0;
    while ($i < scalar(@args)) {
        my $arg = $args[$i];
        if ($arg eq '--help' || $arg eq '-h') {
            print_help();
            return 0;
        } elsif ($arg eq '--version' || $arg eq '-v') {
            print_version();
            return 0;
        } elsif ($arg eq '-l' || $arg eq '--line') {
            $i++;
            $target_line = int($args[$i]) if $i < scalar(@args);
        } elsif (!defined $target_file && $arg !~ /^-/) {
            $target_file = $arg;
        }
        $i++;
    }

    SE::Config::init_defaults();
    SE::Config::discover_and_load();
    SE::Buffer::init();
    SE::Plugin::init();

    if (defined $target_file) {
        if ($target_file =~ /^(.*?):(\d+)$/) {
            $target_file = $1;
            $target_line //= int($2);
        }
        if ($target_file =~ /^[A-Za-z]:(.*)$/ && !-e $target_file) {
            $target_file = $1;
        }
        if (-f $target_file) {
            SE::Buffer::load_file($target_file);
        } else {
            $SE::Buffer::current_filename = $target_file;
            $SE::Buffer::file_modified = 0;
        }
        if (defined $target_line && $target_line > 0) {
            my $tot = scalar(@SE::Buffer::lines);
            $target_line = $tot if $target_line > $tot;
            $SE::Buffer::cur_row = $target_line - 1;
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
        }
        $SE::Render::is_splash_screen = 0;
    } else {
        $SE::Render::is_splash_screen = 1;
    }

    my $exit_code = SE::Editor::run_editor_loop();
    SE::Plugin::cleanup();
    return $exit_code;
}

1;
