# ports/perl/lib/SE/Main.pm - Command-line Interface & Application Entry
# Strictly adheres to docs/UI_UX_DESIGN.md and line width <= 80.
package SE::Main;

use strict;
use warnings;
use SE::HAL;
use SE::Config;
use SE::Buffer;
use SE::Editor;
use SE::Render;

sub print_help {
    print STDOUT "SE - Screen Editor (v1.2.1)\n";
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
    print STDOUT "SE - Screen Editor v1.2.1 (2026-11-04) (Perl)\n";
}

sub run {
    my (@args) = @_;

    my $target_file = undef;
    for my $arg (@args) {
        if ($arg eq '--help' || $arg eq '-h') {
            print_help();
            return 0;
        } elsif ($arg eq '--version' || $arg eq '-v') {
            print_version();
            return 0;
        } elsif (!defined $target_file && $arg !~ /^-/) {
            $target_file = $arg;
        }
    }

    SE::Config::init_defaults();
    SE::Config::discover_and_load();
    SE::Buffer::init();

    if (defined $target_file) {
        if (-f $target_file) {
            SE::Buffer::load_file($target_file);
        } else {
            $SE::Buffer::current_filename = $target_file;
            $SE::Buffer::file_modified = 0;
        }
        $SE::Render::is_splash_screen = 0;
    } else {
        $SE::Render::is_splash_screen = 1;
    }

    return SE::Editor::run_editor_loop();
}

1;
