# ports/perl/lib/SE/Block.pm - Block Selection Model & Direct In-Place Ops
# Adheres strictly to docs/UI_UX_DESIGN.md Section 9 and line width <= 80.
package SE::Block;

use strict;
use warnings;
use SE::Buffer;

use constant {
    BLOCK_MODE_OFF        => 0,
    BLOCK_MODE_SELECTING  => 1,
    BLOCK_MODE_SOLIDIFIED => 2,
};

our $block_mode      = BLOCK_MODE_OFF;
our $block_start_row = 0;
our $block_start_col = 0;
our $block_end_row   = 0;
our $block_end_col   = 0;

our $norm_start_row = 0;
our $norm_start_col = 0;
our $norm_end_row   = 0;
our $norm_end_col   = 0;

sub normalize_bounds {
    if ($block_mode == BLOCK_MODE_OFF) {
        $norm_start_row = 0;
        $norm_start_col = 0;
        $norm_end_row   = 0;
        $norm_end_col   = 0;
        return;
    }
    my ($sr, $sc) = ($block_start_row, $block_start_col);
    my ($er, $ec) = ($block_end_row, $block_end_col);
    if ($sr < $er || ($sr == $er && $sc <= $ec)) {
        $norm_start_row = $sr;
        $norm_start_col = $sc;
        $norm_end_row   = $er;
        $norm_end_col   = $ec;
    } else {
        $norm_start_row = $er;
        $norm_start_col = $ec + 1;
        $norm_end_row   = $sr;
        $norm_end_col   = $sc + 1;
    }
}

sub cancel_block {
    $block_mode = BLOCK_MODE_OFF;
    normalize_bounds();
}

sub toggle_block_mode {
    if ($block_mode == BLOCK_MODE_OFF) {
        $block_mode      = BLOCK_MODE_SELECTING;
        $block_start_row = $SE::Buffer::cur_row;
        $block_start_col = $SE::Buffer::cur_col;
        $block_end_row   = $SE::Buffer::cur_row;
        $block_end_col   = $SE::Buffer::cur_col;
        normalize_bounds();
    } else {
        cancel_block();
    }
}

sub solidify_block {
    if ($block_mode == BLOCK_MODE_SELECTING) {
        $block_end_row = $SE::Buffer::cur_row;
        $block_end_col = $SE::Buffer::cur_col;
        normalize_bounds();
        $block_start_row = $norm_start_row;
        $block_start_col = $norm_start_col;
        $block_end_row   = $norm_end_row;
        $block_end_col   = $norm_end_col;
        $block_mode      = BLOCK_MODE_SOLIDIFIED;
    }
}

sub update_selecting_cursor {
    if ($block_mode == BLOCK_MODE_SELECTING) {
        $block_end_row = $SE::Buffer::cur_row;
        $block_end_col = $SE::Buffer::cur_col;
        normalize_bounds();
    }
}

sub is_char_in_block {
    my ($row, $col) = @_;
    return 0 if $block_mode == BLOCK_MODE_OFF;
    normalize_bounds();
    my ($sr, $sc, $er, $ec) = (
        $norm_start_row, $norm_start_col, $norm_end_row, $norm_end_col
    );

    if ($sr == $er) {
        return ($row == $sr && $col >= $sc && $col < $ec) ? 1 : 0;
    }
    if ($row == $sr) {
        return ($col >= $sc) ? 1 : 0;
    }
    if ($row == $er) {
        return ($col < $ec) ? 1 : 0;
    }
    if ($row > $sr && $row < $er) {
        return 1;
    }
    return 0;
}

sub extract_block_lines {
    normalize_bounds();
    my ($sr, $sc, $er, $ec) = (
        $norm_start_row, $norm_start_col, $norm_end_row, $norm_end_col
    );
    my @result;

    if ($sr == $er) {
        my $line = $SE::Buffer::lines[$sr] // "";
        my $len = length($line);
        my $st = ($sc < $len) ? $sc : $len;
        my $en = ($ec < $len) ? $ec : $len;
        if ($st < $en) {
            push @result, substr($line, $st, $en - $st);
        } else {
            push @result, "";
        }
    } else {
        my $first = $SE::Buffer::lines[$sr] // "";
        my $flen = length($first);
        my $fst = ($sc < $flen) ? $sc : $flen;
        push @result, substr($first, $fst);

        for (my $r = $sr + 1; $r < $er; $r++) {
            push @result, $SE::Buffer::lines[$r] // "";
        }

        my $last = $SE::Buffer::lines[$er] // "";
        my $llen = length($last);
        my $len_end = ($ec < $llen) ? $ec : $llen;
        push @result, substr($last, 0, $len_end);
    }
    return @result;
}

sub delete_block {
    return if $block_mode == BLOCK_MODE_OFF;
    normalize_bounds();
    my ($sr, $sc, $er, $ec) = (
        $norm_start_row, $norm_start_col, $norm_end_row, $norm_end_col
    );

    if ($sr == $er) {
        my $line = $SE::Buffer::lines[$sr] // "";
        my $len = length($line);
        my $c1 = ($sc < $len) ? $sc : $len;
        my $c2 = ($ec < $len) ? $ec : $len;
        my $new_str = substr($line, 0, $c1) . substr($line, $c2);
        $SE::Buffer::lines[$sr] = $new_str;
        $SE::Buffer::cur_row = $sr;
        $SE::Buffer::cur_col = $c1;
    } else {
        my $first = $SE::Buffer::lines[$sr] // "";
        my $last  = $SE::Buffer::lines[$er] // "";
        my $c1 = ($sc < length($first)) ? $sc : length($first);
        my $c2 = ($ec < length($last)) ? $ec : length($last);
        my $merged = substr($first, 0, $c1) . substr($last, $c2);

        my @new_lines;
        for (my $r = 0; $r < $sr; $r++) {
            push @new_lines, $SE::Buffer::lines[$r];
        }
        push @new_lines, $merged;
        for (my $r = $er + 1; $r < scalar(@SE::Buffer::lines); $r++) {
            push @new_lines, $SE::Buffer::lines[$r];
        }
        @SE::Buffer::lines = @new_lines;
        $SE::Buffer::cur_row = $sr;
        $SE::Buffer::cur_col = $c1;
    }
    $SE::Buffer::file_modified = 1;
    cancel_block();
}

sub active_outside_cursor {
    return 0 if $block_mode == BLOCK_MODE_OFF;
    solidify_block() if $block_mode == BLOCK_MODE_SELECTING;
    normalize_bounds();
    return is_char_in_block(
        $SE::Buffer::cur_row, $SE::Buffer::cur_col
    ) ? 0 : 1;
}

sub copy_block {
    return if $block_mode == BLOCK_MODE_OFF;
    solidify_block() if $block_mode == BLOCK_MODE_SELECTING;
    normalize_bounds();
    return if is_char_in_block($SE::Buffer::cur_row, $SE::Buffer::cur_col);

    my @blines = extract_block_lines();
    return if scalar(@blines) == 0;

    my $orig_row = $SE::Buffer::cur_row;
    my $orig_col = $SE::Buffer::cur_col;

    if (scalar(@blines) == 1) {
        my $cur = $SE::Buffer::lines[$orig_row] // "";
        my $c = ($orig_col < length($cur)) ? $orig_col : length($cur);
        my $ins = $blines[0];
        $SE::Buffer::lines[$orig_row] =
            substr($cur, 0, $c) . $ins . substr($cur, $c);
        $SE::Buffer::cur_col = $c + length($ins);
    } else {
        my $cur = $SE::Buffer::lines[$orig_row] // "";
        my $c = ($orig_col < length($cur)) ? $orig_col : length($cur);
        my $prefix = substr($cur, 0, $c);
        my $suffix = substr($cur, $c);

        my @new_lines;
        for (my $r = 0; $r < $orig_row; $r++) {
            push @new_lines, $SE::Buffer::lines[$r];
        }
        push @new_lines, $prefix . $blines[0];
        for (my $i = 1; $i < scalar(@blines) - 1; $i++) {
            push @new_lines, $blines[$i];
        }
        push @new_lines, $blines[-1] . $suffix;
        for (my $r = $orig_row + 1; $r < scalar(@SE::Buffer::lines); $r++) {
            push @new_lines, $SE::Buffer::lines[$r];
        }
        @SE::Buffer::lines = @new_lines;
        $SE::Buffer::cur_row = $orig_row + scalar(@blines) - 1;
        $SE::Buffer::cur_col = length($blines[-1]);
    }

    if (scalar(@blines) > 1) {
        my $added = scalar(@blines) - 1;
        if ($orig_row < $block_start_row) {
            $block_start_row += $added;
            $block_end_row   += $added;
            normalize_bounds();
        }
    } else {
        my $blen = length($blines[0]);
        if ($orig_row == $block_start_row && $orig_col <= $block_start_col) {
            $block_start_col += $blen;
            $block_end_col   += $blen;
            normalize_bounds();
        }
    }
    $SE::Buffer::file_modified = 1;
}

sub move_block {
    return if $block_mode == BLOCK_MODE_OFF;
    solidify_block() if $block_mode == BLOCK_MODE_SELECTING;
    normalize_bounds();
    my ($sr, $sc, $er, $ec) = (
        $norm_start_row, $norm_start_col, $norm_end_row, $norm_end_col
    );
    return if is_char_in_block($SE::Buffer::cur_row, $SE::Buffer::cur_col);

    my $orig_row = $SE::Buffer::cur_row;
    my $orig_col = $SE::Buffer::cur_col;
    my $dest_is_before =
        ($orig_row < $sr || ($orig_row == $sr && $orig_col < $sc));

    copy_block();

    if ($dest_is_before) {
        delete_block();
        $SE::Buffer::cur_row = $orig_row;
        $SE::Buffer::cur_col = $orig_col;
    } else {
        $norm_start_row = $sr;
        $norm_start_col = $sc;
        $norm_end_row   = $er;
        $norm_end_col   = $ec;
        $block_start_row = $sr;
        $block_start_col = $sc;
        $block_end_row   = $er;
        $block_end_col   = $ec;
        $block_mode = BLOCK_MODE_SOLIDIFIED;
        delete_block();

        if ($sr == $er) {
            if ($orig_row == $sr) {
                my $blk_len = $ec - $sc;
                $SE::Buffer::cur_row = $orig_row;
                my $new_c = $orig_col - $blk_len;
                $new_c = 0 if $new_c < 0;
                $SE::Buffer::cur_col = $new_c;
            } else {
                $SE::Buffer::cur_row = $orig_row;
                $SE::Buffer::cur_col = $orig_col;
            }
        } else {
            my $k = $er - $sr;
            my $new_r = $orig_row - $k;
            $new_r = 0 if $new_r < 0;
            $SE::Buffer::cur_row = $new_r;
            $SE::Buffer::cur_col = $orig_col;
        }
    }

    $block_mode = BLOCK_MODE_SOLIDIFIED;
    $block_start_row = $SE::Buffer::cur_row;
    $block_start_col = $SE::Buffer::cur_col;
    if ($sr == $er) {
        $block_end_row = $SE::Buffer::cur_row;
        $block_end_col = $SE::Buffer::cur_col + ($ec - $sc);
    } else {
        my $k = $er - $sr;
        $block_end_row = $SE::Buffer::cur_row + $k;
        $block_end_col = $ec;
    }
    normalize_bounds();
    $SE::Buffer::file_modified = 1;
}

1;
