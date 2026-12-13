/*
 * strings.h - POSIX case-insensitive string comparison API for SECZ80
 */
#ifndef _CZ80_STRINGS_H
#define _CZ80_STRINGS_H

#include <stddef.h>

int strcasecmp(const char *s1, const char *s2);
int strncasecmp(const char *s1, const char *s2, size_t n);

#endif
