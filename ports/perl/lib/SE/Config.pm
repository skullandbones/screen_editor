# ports/perl/lib/SE/Config.pm - Configuration state and SE.CFG persistence
# Strictly adheres to docs/UI_UX_DESIGN.md Section 13 and line width <= 80.
package SE::Config;

use strict;
use warnings;

# Geometry and mode constants
use constant {
    MODE_80X24  => 1,
    MODE_120X40 => 2,
    MODE_NATIVE => 3,

    RAMDRV_MODE_OVERWRITE => 0,
    RAMDRV_MODE_PROTECTED => 1,
    RAMDRV_MODE_HIBERNATE => 2,
    RAMDRV_MODE_DISABLED  => 3,

    FMT_LINUX => 0,
    FMT_CPM   => 1,
};

our $screen_mode   = MODE_80X24;
our $tab_width     = 8;
our $lines_mode    = 0;  # 0 = 16k, 1 = 32k
our $ramdrive_mode = RAMDRV_MODE_PROTECTED;
our $plugin_mode   = 0;  # 0 = autoload
our $auto_indent   = 1;  # 1 = on, 0 = off
our $save_format   = FMT_LINUX;
our $config_loaded = 0;

sub init_defaults {
    $screen_mode   = MODE_80X24;
    $tab_width     = 8;
    $lines_mode    = 0;
    $ramdrive_mode = RAMDRV_MODE_PROTECTED;
    $plugin_mode   = 0;
    $auto_indent   = 1;
    $save_format   = FMT_LINUX;
    $config_loaded = 0;
}

sub trim {
    my ($s) = @_;
    return '' unless defined $s;
    $s =~ s/^\s+//;
    $s =~ s/\s+$//;
    return $s;
}

sub parse_line {
    my ($line) = @_;
    $line = trim($line);
    return if $line eq '' || $line =~ /^[#;]/;
    my ($k, $v) = split(/=/, $line, 2);
    return unless defined $v;
    $k = uc(trim($k));
    $v = uc(trim($v));

    if ($k eq 'SCREEN' || $k eq 'GEOMETRY') {
        if ($v eq '80X24' || $v eq '0') {
            $screen_mode = MODE_80X24;
        } elsif ($v eq '120X40' || $v eq '1') {
            $screen_mode = MODE_120X40;
        } elsif ($v eq 'NATIVE' || $v eq '2') {
            $screen_mode = MODE_NATIVE;
        }
    } elsif ($k eq 'TAB' || $k eq 'TABS' || $k eq 'TAB_WIDTH') {
        my ($n) = ($v =~ /(\d+)/);
        if (defined $n) {
            $tab_width = ($n <= 4) ? 4 : 8;
        }
    } elsif ($k eq 'LINES' || $k eq 'MAX_LINES') {
        if ($v eq '32K' || $v eq '32768' || $v eq '1') {
            $lines_mode = 1;
        } else {
            $lines_mode = 0;
        }
    } elsif ($k eq 'RAMDRIVE') {
        if ($v =~ /^(OVERWRITE|OVR|0)$/) {
            $ramdrive_mode = RAMDRV_MODE_OVERWRITE;
        } elsif ($v =~ /^(PROTECT|PROTECTED|PRESERVE|PROT|1)$/) {
            $ramdrive_mode = RAMDRV_MODE_PROTECTED;
        } elsif ($v =~ /^(HIBERNATE|HIB|2)$/) {
            $ramdrive_mode = RAMDRV_MODE_HIBERNATE;
        } elsif ($v =~ /^(DISABLE|DISABLED|NONE|OFF|3)$/) {
            $ramdrive_mode = RAMDRV_MODE_DISABLED;
        }
    } elsif ($k eq 'PLUGIN' || $k eq 'PLUGINS') {
        if ($v =~ /^(DEMAND|1)$/) {
            $plugin_mode = 0; # builtin / autoload
        } elsif ($v =~ /^(DISABLE|DISABLED|OFF|2)$/) {
            $plugin_mode = 0;
        } else {
            $plugin_mode = 0;
        }
    } elsif ($k eq 'AUTO_INDENT' || $k eq 'AUTOINDENT') {
        if ($v =~ /^(0|OFF|NO|FALSE)$/) {
            $auto_indent = 0;
        } else {
            $auto_indent = 1;
        }
    }
}

sub load_file {
    my ($path) = @_;
    return 1 unless defined $path && -f $path;
    open(my $fh, '<:raw', $path) or return 1;
    while (my $line = <$fh>) {
        $line =~ s/\r?\n$//;
        parse_line($line);
    }
    close($fh);
    $config_loaded = 1;
    return 0;
}

sub save_file {
    my ($path) = @_;
    return 1 unless defined $path;
    open(my $fh, '>:raw', $path) or return 1;

    my $scr = '80X24';
    if ($screen_mode == MODE_120X40) {
        $scr = '120X40';
    } elsif ($screen_mode == MODE_NATIVE) {
        $scr = 'NATIVE';
    }

    my $lines = ($lines_mode != 0) ? '32K' : '16K';

    my $ram = 'PROT';
    if ($ramdrive_mode == RAMDRV_MODE_OVERWRITE) {
        $ram = 'OVR';
    } elsif ($ramdrive_mode == RAMDRV_MODE_HIBERNATE) {
        $ram = 'HIB';
    } elsif ($ramdrive_mode == RAMDRV_MODE_DISABLED) {
        $ram = 'OFF';
    }

    my $ai = $auto_indent ? '1' : '0';

    print $fh "# Canonical SE.CFG Configuration File\r\n";
    print $fh "SCREEN=$scr\r\n";
    print $fh "TAB=$tab_width\r\n";
    print $fh "LINES=$lines\r\n";
    print $fh "RAMDRIVE=$ram\r\n";
    print $fh "PLUGIN=AUTOLOAD\r\n";
    print $fh "AUTO_INDENT=$ai\r\n";
    close($fh);
    return 0;
}

sub discover_and_load {
    if (-f 'SE.CFG') {
        load_file('SE.CFG');
    } elsif (defined $ENV{HOME} && -f "$ENV{HOME}/.se.cfg") {
        load_file("$ENV{HOME}/.se.cfg");
    }
}

1;
