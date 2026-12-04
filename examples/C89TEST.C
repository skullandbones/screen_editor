/*
 * C89TEST.C - Standalone SECZ80 C89 & argc/argv Validation Suite
 *
 * Build on CP/M (RomWBW with B: RAM Drive):
 *   J>SECZ80 -O1 -T B: -O C89TEST.COM C89TEST.C
 *   J>C89TEST FOO BAR 123
 *
 * Build on Linux host (ground-truth reference):
 *   cc -x c -std=c89 -Wall -Wextra -Werror -O2 -o c89test examples/C89TEST.C
 */

#include <stdio.h>
#include <string.h>
#include <stdlib.h>

enum Color { COL_RED = 1, COL_GREEN = 5, COL_BLUE };

typedef struct {
    int x;
    int y;
    unsigned char tag;
} Point;

typedef union {
    unsigned int w;
    unsigned char b[2];
} WordBytes;

static int g_pass = 0;
static int g_fail = 0;

static void check(const char *name, int ok)
{
    if (ok) {
        g_pass++;
        printf("[PASS] %s\n", name);
    } else {
        g_fail++;
        printf("[FAIL] %s\n", name);
    }
}

static int fib(int n)
{
    if (n <= 1) return n;
    return fib(n - 1) + fib(n - 2);
}

static int add_fn(int a, int b) { return a + b; }
static int mul_fn(int a, int b) { return a * b; }

static int apply_op(int (*op)(int, int), int a, int b)
{
    return op(a, b);
}

static int test_arith_bits(void)
{
    int a = 17, b = 5, side = 0;
    unsigned int u = 60000U;
    int ok = 1;

    if (a + b != 22 || a - b != 12 || a * b != 85) ok = 0;
    if (a / b != 3 || a % b != 2 || (-a) / b != -3) ok = 0;
    if ((u / 1000U) != 60U) ok = 0;
    if (((0x0F0F & 0x00FF) != 0x000F) || ((0x0F00 | 0x00F0) != 0x0FF0)) ok = 0;
    if ((0x00AA ^ 0x00FF) != 0x0055) ok = 0;
    if ((1 << 5) != 32 || (64 >> 2) != 16) ok = 0;
    if ((0 && (++side)) || !(1 || (++side))) ok = 0;
    if (side != 0) ok = 0;
    if (((a > b) ? 99 : 11) != 99) ok = 0;
    if (sizeof(Point) < 5) ok = 0;
    return ok;
}

static int test_control_flow(void)
{
    int i, sum = 0, sw = 0, n = 0;
    int ok = 1;

    for (i = 1; i <= 10; i++) {
        if (i == 3) continue;
        if (i == 9) break;
        sum += i;
    }
    if (sum != 33) ok = 0;

    do {
        n++;
    } while (n < 4);
    if (n != 4) ok = 0;

    for (i = 0; i < 4; i++) {
        switch (i) {
        case 0:
            sw += 1;
            break;
        case 1:
        case 2:
            sw += 10;
            break;
        default:
            sw += 100;
            break;
        }
    }
    if (sw != 121) ok = 0;

    i = 0;
    goto skip_inc;
    i = 99;
skip_inc:
    if (i != 0) ok = 0;
    if (fib(10) != 55) ok = 0;
    return ok;
}

static int test_ptrs_arrays(void)
{
    int arr[5];
    int *p;
    int i, sum = 0;
    int ok = 1;

    for (i = 0; i < 5; i++) arr[i] = (i + 1) * 10;
    p = arr;
    if (*p != 10) ok = 0;
    p += 2;
    if (*p != 30) ok = 0;
    (*p)++;
    if (arr[2] != 31) ok = 0;
    for (i = 0; i < 5; i++) sum += arr[i];
    if (sum != 151) ok = 0;
    return ok;
}

static int test_aggregates(void)
{
    Point pt;
    Point *pp = &pt;
    WordBytes wb;
    int ok = 1;

    pt.x = -12;
    pt.y = 34;
    pp->tag = 0x5A;
    if (pp->x != -12 || pp->y != 34 || pt.tag != 0x5A) ok = 0;
    wb.w = 0x1234U;
    if (wb.b[0] != 0x34 || wb.b[1] != 0x12) ok = 0;
    if (COL_RED != 1 || COL_GREEN != 5 || COL_BLUE != 6) ok = 0;
    return ok;
}

static int test_fnptrs(void)
{
    int (*op)(int, int);
    op = add_fn;
    if (apply_op(op, 6, 7) != 13) return 0;
    op = mul_fn;
    if (apply_op(op, 6, 7) != 42) return 0;
    return 1;
}

static int test_long32(void)
{
    long a = 100000L;
    long b = -25000L;
    unsigned long u = 4000000000UL;
    int ok = 1;

    if (a + b != 75000L) ok = 0;
    if (a - b != 125000L) ok = 0;
    if ((a / 1000L) != 100L) ok = 0;
    if ((b * 4L) != -100000L) ok = 0;
    if ((u / 1000000UL) != 4000UL) ok = 0;
    if ((1L << 20) != 1048576L) ok = 0;
    if (!((a > b) && (b < 0L))) ok = 0;
    return ok;
}

static int test_libc(void)
{
    char buf[24];
    char dst[24];
    int ok = 1;

    strcpy(buf, "SECZ80");
    if (strlen(buf) != 6) ok = 0;
    if (strcmp(buf, "SECZ80") != 0) ok = 0;
    if (strcmp("ABC", "ABD") >= 0) ok = 0;
    memset(dst, 'X', 8);
    dst[8] = 0;
    memcpy(dst, buf, 6);
    if (memcmp(dst, "SECZ80XX", 8) != 0) ok = 0;
    if (abs(-42) != 42 || abs(19) != 19) ok = 0;
    if (atoi("-1234") != -1234 || atoi("567") != 567) ok = 0;
    return ok;
}

static int test_printf_ret(void)
{
    int n;
    n = printf("  printf check: %s=%d hex=%04X long=%ld pct=%%\n",
               "v", -7, 0x2AU, 123456L);
    return (n == 48);
}

int main(int argc, char *argv[])
{
    int i;
    int argv_ok = 1;

    printf("SECZ80 C89 Validation Suite\n");
    printf("===========================\n");

    check("1. Arithmetic, bitwise & sizeof", test_arith_bits());
    check("2. Control flow, switch, goto & fib", test_control_flow());
    check("3. Pointers & arrays", test_ptrs_arrays());
    check("4. struct, union, enum & typedef", test_aggregates());
    check("5. Function pointers", test_fnptrs());
    check("6. 32-bit long & unsigned long", test_long32());
    check("7. LIBC string, mem & stdlib", test_libc());
    check("8. Variadic printf & return count", test_printf_ret());

    if (argc < 1 || !argv || !argv[0] || argv[argc] != 0) {
        argv_ok = 0;
    }
    printf("  argc=%d", argc);
    for (i = 1; i < argc; i++) {
        if (!argv[i]) argv_ok = 0;
        else printf(" argv[%d]=%s", i, argv[i]);
    }
    printf("\n");
    check("9. Command-line argc/argv", argv_ok);

    printf("---------------------------\n");
    printf("C89TEST: %d/%d PASSED\n", g_pass, g_pass + g_fail);
    return (g_fail == 0) ? 0 : 1;
}
