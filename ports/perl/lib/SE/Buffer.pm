# ports/perl/lib/SE/Buffer.pm - Document Buffer and File I/O Management
# Adheres strictly to docs/UI_UX_DESIGN.md and line width <= 80.
package SE::Buffer;

use strict;
use warnings;
use SE::Config;

our @lines            = ("");
our $cur_row          = 0;
our $cur_col          = 0;
our $view_top_row     = 0;
our $view_left_col    = 0;
our $target_col       = 0;
our $current_filename = "";
our $file_modified    = 0;
our $is_loading_file  = 0;
our $file_format      = SE::Config::FMT_LINUX;
our $insert_mode      = 1;

sub max_capacity {
    return ($SE::Config::lines_mode != 0) ? 32768 : 16384;
}

sub init {
    @lines            = ("");
    $cur_row          = 0;
    $cur_col          = 0;
    $view_top_row     = 0;
    $view_left_col    = 0;
    $target_col       = 0;
    $current_filename = "";
    $file_modified    = 0;
    $is_loading_file  = 0;
    $file_format      = SE::Config::FMT_LINUX;
    $insert_mode      = 1;
}

sub total_lines {
    return scalar(@lines);
}

sub get_line {
    my ($row) = @_;
    return "" if $row < 0 || $row >= scalar(@lines);
    return $lines[$row] // "";
}

sub set_line {
    my ($row, $str) = @_;
    return if $row < 0 || $row >= scalar(@lines);
    $lines[$row] = $str // "";
    $file_modified = 1;
}

sub load_file {
    my ($filename) = @_;
    return -1 unless defined $filename && -f $filename;
    open(my $fh, '<:raw', $filename) or return -1;

    $is_loading_file = 1;
    my @new_lines;
    my $has_crlf = 0;
    my $has_lf = 0;
    my $limit = max_capacity();

    while (my $line = <$fh>) {
        if ($line =~ /\r\n$/) {
            $has_crlf = 1;
        } elsif ($line =~ /\n$/) {
            $has_lf = 1;
        }
        $line =~ s/\r?\n$//;
        # Check CP/M EOF (Ctrl+Z / \x1a)
        if ((my $idx = index($line, "\x1a")) >= 0) {
            $line = substr($line, 0, $idx);
            if (length($line) > 0 || scalar(@new_lines) == 0) {
                push @new_lines, $line;
            }
            last;
        }
        push @new_lines, $line;
        last if scalar(@new_lines) >= $limit;
    }
    close($fh);

    @new_lines = ("") if scalar(@new_lines) == 0;
    @lines = @new_lines;
    $cur_row = 0;
    $cur_col = 0;
    $view_top_row = 0;
    $view_left_col = 0;
    $target_col = 0;
    $current_filename = $filename;
    $file_modified = 0;
    $file_format = ($has_crlf && !$has_lf) ?
        SE::Config::FMT_CPM : SE::Config::FMT_LINUX;
    $is_loading_file = 0;
    return 0;
}

sub save_file {
    my ($filename, $fmt) = @_;
    $fmt = $file_format unless defined $fmt;
    open(my $fh, '>:raw', $filename) or return -1;
    my $eol = ($fmt == SE::Config::FMT_CPM) ? "\r\n" : "\n";

    for my $line (@lines) {
        print $fh $line, $eol;
    }
    close($fh);

    $current_filename = $filename;
    $file_format = $fmt;
    $file_modified = 0;
    return 0;
}

1;
