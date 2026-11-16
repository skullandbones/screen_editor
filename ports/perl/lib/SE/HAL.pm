# ports/perl/lib/SE/HAL.pm - Linux POSIX Terminal HAL and ANSI VT100 Driver
# Adheres strictly to docs/UI_UX_DESIGN.md and line width <= 80.
package SE::HAL;

use strict;
use warnings;
use POSIX qw(:termios_h);
use IO::Select;
use File::Copy ();
use SE::Config;

use constant {
    KEY_CTRL_A    => 1,
    KEY_CTRL_B    => 2,
    KEY_CTRL_C    => 3,
    KEY_CTRL_D    => 4,
    KEY_CTRL_E    => 5,
    KEY_CTRL_F    => 6,
    KEY_CTRL_G    => 7,
    KEY_BACKSPACE => 8,
    KEY_TAB       => 9,
    KEY_ENTER     => 10,
    KEY_CTRL_K    => 11,
    KEY_CTRL_L    => 12,
    KEY_CTRL_N    => 14,
    KEY_CTRL_O    => 15,
    KEY_CTRL_P    => 16,
    KEY_CTRL_Q    => 17,
    KEY_CTRL_R    => 18,
    KEY_CTRL_S    => 19,
    KEY_CTRL_T    => 20,
    KEY_CTRL_U    => 21,
    KEY_CTRL_V    => 22,
    KEY_CTRL_W    => 23,
    KEY_CTRL_X    => 24,
    KEY_CTRL_Y    => 25,
    KEY_CTRL_Z    => 26,
    KEY_ESC       => 27,

    KEY_UP        => 1001,
    KEY_DOWN      => 1002,
    KEY_RIGHT     => 1003,
    KEY_LEFT      => 1004,
    KEY_HOME      => 1005,
    KEY_END       => 1006,
    KEY_PGUP      => 1007,
    KEY_PGDN      => 1008,
    KEY_INSERT    => 1009,
    KEY_DELETE    => 1010,
    KEY_CTRL_HOME   => 1011,
    KEY_CTRL_END    => 1012,
    KEY_SHIFT_UP    => 1013,
    KEY_SHIFT_DOWN  => 1014,
    KEY_SHIFT_LEFT  => 1015,
    KEY_SHIFT_RIGHT => 1016,

    ATTR_NORMAL   => 0,
    ATTR_INVERSE  => 1,
    ATTR_BOLD     => 2,
};

our $active_rows    = 24;
our $active_cols    = 80;
our $resize_pending = 0;
our $orig_termios   = undef;
our $is_raw         = 0;
our $io_select      = undef;

sub init_terminal {
    return if $is_raw;
    select((select(STDOUT), $| = 1)[0]);
    $io_select = IO::Select->new(\*STDIN);

    if (-t STDIN) {
        my $t = POSIX::Termios->new;
        $t->getattr(0);
        $orig_termios = $t;

        my $raw = POSIX::Termios->new;
        $raw->getattr(0);

        my $iflag = $raw->getiflag;
        $raw->setiflag($iflag & ~(BRKINT | ICRNL | INPCK | ISTRIP | IXON));

        my $oflag = $raw->getoflag;
        $raw->setoflag($oflag & ~(OPOST));

        my $cflag = $raw->getcflag;
        $raw->setcflag($cflag | CS8);

        my $lflag = $raw->getlflag;
        $raw->setlflag($lflag & ~(ECHO | ICANON | IEXTEN | ISIG));

        $raw->setcc(VMIN, 1);
        $raw->setcc(VTIME, 0);

        $raw->setattr(0, TCSADRAIN);
        $is_raw = 1;
    }

    $SIG{WINCH} = \&sigwinch_handler;
    $SIG{INT}   = \&signal_exit_handler;
    $SIG{TERM}  = \&signal_exit_handler;
    $SIG{HUP}   = \&signal_exit_handler;

    update_geometry();
    print STDOUT "\x1b[0m\x1b[?25h\x1b[2J\x1b[H";
    flush();
}

sub restore_terminal {
    return unless $is_raw;
    set_cursor_vis(1);
    set_attr(ATTR_NORMAL);
    clear_screen();
    print STDOUT "\r\nExiting SE. Returned to OS prompt.\r\n";
    flush();
    if (defined $orig_termios && -t STDIN) {
        $orig_termios->setattr(0, TCSAFLUSH);
    }
    $is_raw = 0;
}

sub signal_exit_handler {
    restore_terminal();
    exit(0);
}

sub sigwinch_handler {
    $resize_pending = 1;
}

sub update_geometry {
    if ($SE::Config::screen_mode == SE::Config::MODE_80X24) {
        $active_rows = 24;
        $active_cols = 80;
        return;
    }
    if ($SE::Config::screen_mode == SE::Config::MODE_120X40) {
        $active_rows = 40;
        $active_cols = 120;
        return;
    }

    # Native mode: query TIOCGWINSZ
    my $ws = '';
    if (ioctl(STDOUT, 0x5413, $ws)) {
        my ($r, $c) = unpack('S2', $ws);
        if ($r >= 24 && $c >= 80) {
            $active_rows = ($r > 255) ? 255 : $r;
            $active_cols = ($c > 255) ? 255 : $c;
            return;
        }
    }
    $active_rows = 24;
    $active_cols = 80;
}

sub locate {
    my ($row, $col) = @_;
    print STDOUT "\x1b[${row};${col}H";
}

sub putc {
    my ($ch) = @_;
    print STDOUT $ch;
}

sub puts {
    my ($str) = @_;
    print STDOUT $str if defined $str;
}

sub clear_screen {
    print STDOUT "\x1b[2J\x1b[H";
}

sub clear_eol {
    print STDOUT "\x1b[K";
}

sub set_attr {
    my ($attr) = @_;
    if ($attr == ATTR_INVERSE) {
        print STDOUT "\x1b[7m";
    } elsif ($attr == ATTR_BOLD) {
        print STDOUT "\x1b[1m";
    } else {
        print STDOUT "\x1b[0m";
    }
}

sub set_cursor_vis {
    my ($vis) = @_;
    print STDOUT $vis ? "\x1b[?25h" : "\x1b[?25l";
}

sub flush {
    STDOUT->flush();
}

sub read_byte_timeout {
    my ($timeout_sec) = @_;
    return -1 unless defined $io_select;
    if ($io_select->can_read($timeout_sec)) {
        my $b = '';
        my $n = sysread(STDIN, $b, 1);
        return ord($b) if defined $n && $n > 0;
    }
    return -1;
}

sub check_key {
    return (defined $io_select && $io_select->can_read(0)) ? 1 : 0;
}

sub wait_key {
    while (1) {
        if ($resize_pending) {
            return -2; # Resize event indicator
        }
        my $k = get_key(0.05);
        return $k if defined $k && $k != -1;
    }
}

sub drain_csi_sequence {
    my ($b) = @_;
    while ($b >= 0 && ($b < 0x40 || $b > 0x7E)) {
        $b = read_byte_timeout(0.03);
    }
}

sub get_key {
    my ($timeout) = @_;
    $timeout = 0.05 unless defined $timeout;
    my $b0 = read_byte_timeout($timeout);
    return -1 if $b0 < 0;

    if ($b0 == 27) {
        # Escape sequence or lone ESC
        my $b1 = read_byte_timeout(0.05);
        if ($b1 < 0) {
            return KEY_ESC;
        }
        if ($b1 == ord('<') || $b1 == ord('t') || $b1 == ord('T')) {
            return KEY_CTRL_HOME;
        }
        if ($b1 == ord('>') || $b1 == ord('b') || $b1 == ord('B')) {
            return KEY_CTRL_END;
        }
        if ($b1 == ord('[')) {
            my $b2 = read_byte_timeout(0.05);
            return KEY_ESC if $b2 < 0;
            if ($b2 == ord('A')) { return KEY_UP; }
            if ($b2 == ord('a')) { return KEY_SHIFT_UP; }
            if ($b2 == ord('B')) { return KEY_DOWN; }
            if ($b2 == ord('b')) { return KEY_SHIFT_DOWN; }
            if ($b2 == ord('C')) { return KEY_RIGHT; }
            if ($b2 == ord('c')) { return KEY_SHIFT_RIGHT; }
            if ($b2 == ord('D')) { return KEY_LEFT; }
            if ($b2 == ord('d')) { return KEY_SHIFT_LEFT; }
            if ($b2 == ord('H')) { return KEY_HOME; }
            if ($b2 == ord('F')) { return KEY_END; }
            if ($b2 == ord('L') || $b2 == ord('@')) { return KEY_INSERT; }

            my $prefix = 0;
            my $modifier = 0;
            my $in_modifier = 0;
            my $b = $b2;

            while ($b >= 0 && ($b == ord(';') ||
                              ($b >= ord('0') && $b <= ord('9')))) {
                if ($b == ord(';')) {
                    $in_modifier = 1;
                } elsif (!$in_modifier) {
                    $prefix = $prefix * 10 + ($b - ord('0'));
                } else {
                    $modifier = $modifier * 10 + ($b - ord('0'));
                }
                $b = read_byte_timeout(0.03);
            }

            if ($b == ord('A') || $b == ord('a')) {
                return ($modifier == 2 || $prefix == 2) ?
                    KEY_SHIFT_UP : KEY_UP;
            }
            if ($b == ord('B') || $b == ord('b')) {
                return ($modifier == 2 || $prefix == 2) ?
                    KEY_SHIFT_DOWN : KEY_DOWN;
            }
            if ($b == ord('C') || $b == ord('c')) {
                return ($modifier == 2 || $prefix == 2) ?
                    KEY_SHIFT_RIGHT : KEY_RIGHT;
            }
            if ($b == ord('D') || $b == ord('d')) {
                return ($modifier == 2 || $prefix == 2) ?
                    KEY_SHIFT_LEFT : KEY_LEFT;
            }
            if ($b == ord('H')) {
                return ($modifier == 5) ? KEY_CTRL_HOME : KEY_HOME;
            }
            if ($b == ord('F')) {
                return ($modifier == 5) ? KEY_CTRL_END : KEY_END;
            }

            if ($b == ord('~')) {
                if ($prefix == 1) {
                    return ($modifier == 5) ? KEY_CTRL_HOME : KEY_HOME;
                }
                if ($prefix == 2) { return KEY_INSERT; }
                if ($prefix == 3) { return KEY_DELETE; }
                if ($prefix == 4) {
                    return ($modifier == 5) ? KEY_CTRL_END : KEY_END;
                }
                if ($prefix == 5) { return KEY_PGUP; }
                if ($prefix == 6) { return KEY_PGDN; }
                if ($prefix == 7) { return KEY_HOME; }
                if ($prefix == 8) { return KEY_END; }
                return -1;
            }

            drain_csi_sequence($b);
            return -1;
        } elsif ($b1 == ord('O')) {
            my $b2 = read_byte_timeout(0.05);
            return KEY_ESC if $b2 < 0;
            if ($b2 == ord('A')) { return KEY_UP; }
            if ($b2 == ord('B')) { return KEY_DOWN; }
            if ($b2 == ord('C')) { return KEY_RIGHT; }
            if ($b2 == ord('D')) { return KEY_LEFT; }
            if ($b2 == ord('H')) { return KEY_HOME; }
            if ($b2 == ord('F')) { return KEY_END; }
            if ($b2 == ord('L') || $b2 == ord('@')) { return KEY_INSERT; }
            return -1;
        }
        return KEY_ESC;
    }

    if ($b0 == 127 || $b0 == 8) {
        return KEY_BACKSPACE;
    }
    if ($b0 == 13 || $b0 == 10) {
        return KEY_ENTER;
    }

    return $b0;
}

sub fs_delete_file {
    my ($path) = @_;
    return 0 unless defined $path && -e $path;
    return (unlink($path) ? 1 : 0);
}

sub fs_delete_dir {
    my ($path) = @_;
    return 0 unless defined $path && -d $path;
    return (rmdir($path) ? 1 : 0);
}

sub fs_rename {
    my ($old, $new) = @_;
    return 0 unless defined $old && defined $new && -e $old;
    return (rename($old, $new) ? 1 : 0);
}

sub fs_copy_file {
    my ($src, $dst) = @_;
    return 0 unless defined $src && defined $dst && -f $src;
    return (File::Copy::copy($src, $dst) ? 1 : 0);
}

sub fs_create_dir {
    my ($path) = @_;
    return 0 unless defined $path;
    return (mkdir($path) ? 1 : 0);
}

END {
    restore_terminal();
}

1;
