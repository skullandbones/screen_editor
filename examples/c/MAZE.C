/* MAZE.C - Recursive DFS ASCII maze solver (11x7) for SECZ80. */

#include <stdio.h>

#define MW 11
#define MH 7

char maze[77];
int steps;
int solved;

int set_row(int r, char *s) {
    int c;
    for (c = 0; c < MW; c++) {
        maze[r * MW + c] = s[c];
    }
    return 0;
}

int dfs(int x, int y) {
    int idx;
    if (x < 0 || x >= MW || y < 0 || y >= MH) return 0;
    idx = y * MW + x;
    if (maze[idx] == '#' || maze[idx] == '*' || maze[idx] == '.') return 0;
    if (maze[idx] == 'E') {
        solved = 1;
        return 1;
    }
    maze[idx] = '*';
    steps++;
    if (dfs(x + 1, y) || dfs(x, y + 1) || dfs(x - 1, y) || dfs(x, y - 1)) {
        return 1;
    }
    maze[idx] = '.';
    steps--;
    return 0;
}

int main(void) {
    int r;
    int c;
    int stars;
    set_row(0, "###########");
    set_row(1, "#S  #     #");
    set_row(2, "### # ### #");
    set_row(3, "#   # #   #");
    set_row(4, "# ### # ###");
    set_row(5, "#       #E#");
    set_row(6, "###########");
    /* Open passage between (7,5) and exit (9,5) */
    maze[5 * MW + 8] = ' ';
    steps = 0;
    solved = 0;
    dfs(1, 1);
    stars = 0;
    for (r = 0; r < MH; r++) {
        for (c = 0; c < MW; c++) {
            putchar(maze[r * MW + c]);
            if (maze[r * MW + c] == '*') stars++;
        }
        putchar(10);
    }
    puts("MAZE_OK");
    print_int(solved);
    putchar(' ');
    print_int(steps);
    putchar(' ');
    print_int(stars);
    putchar(10);
    return 0;
}
