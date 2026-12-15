/*
 * hello.c - SECZ80 CP/M-80 ANSI C89 Quick-Start Sample
 *
 * Build on CP/M:
 *   SECZ80 -O2 -CPP -T A: -O HELLO.COM HELLO.C
 */
#include <stdio.h>

struct Vec2 {
    int x;
    int y;
};

static struct Vec2 add_vec(struct Vec2 a, struct Vec2 b)
{
    struct Vec2 r;
    r.x = a.x + b.x;
    r.y = a.y + b.y;
    return r;
}

int main(int argc, char *argv[])
{
    struct Vec2 u, v, s;
    long total;
    int i;

    u.x = 12;
    u.y = 34;
    v.x = 30;
    v.y = 8;
    s = add_vec(u, v);
    total = (long)s.x * 1000L + (long)s.y;

    printf("Hello from SECZ80! vec=(%d,%d) total=%ld\n", s.x, s.y, total);
    for (i = 1; i < argc; i++) {
        printf("  arg[%d]=%s\n", i, argv[i]);
    }
    return 0;
}
