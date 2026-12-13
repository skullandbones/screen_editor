/*
 * stdarg.h - Variable Argument Lists for SECZ80 (Z80 left-to-right stack)
 */

#ifndef _CZ80_STDARG_H
#define _CZ80_STDARG_H

#ifndef _CZ80_VA_LIST_T
#define _CZ80_VA_LIST_T
typedef char *va_list;
#endif

char *__cz_va_base(void);

#define va_start(ap, last) ((ap) = __cz_va_base())
#define va_arg(ap, type)   (*((type *)((ap) -= sizeof(type))))
#define va_end(ap)         ((void)((ap) = (va_list)0))

#endif
